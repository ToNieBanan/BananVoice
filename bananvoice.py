#!/usr/bin/env python3
"""BananVoice — modulator głosu na żywo (Windows exe).

Wybierasz mikrofon i wyjście, klikasz START i mówisz, a głos wychodzi
wybranym głosem: hacker, dziecko, bardzo niski, wysoki, robot, demon,
wiewiórka, radio, kosmita albo normalny. Echo ustawiasz suwakiem.

Do Discorda i gier potrzebny jest wirtualny kabel VB-CABLE:
w BananVoice jako wyjście wybierz „CABLE Input”, a w Discordzie jako
mikrofon wybierz „CABLE Output”. Bez kabla głos słychać tylko
w słuchawkach/głośnikach wybranych jako wyjście.

Uruchomienie:  python bananvoice.py
Self-test DSP: python bananvoice.py --self-test   (bez mikrofonu)
"""
import copy
import os
import sys
import threading
import time
import wave
import webbrowser

import numpy as np

APP_NAME = "BananVoice"
SAMPLE_RATE = 44100
BLOCK = 512  # mały blok = płynnie, bez zacinania

EFFECTS = [
    ("hacker", "🕶️ Hacker"),
    ("dziecko", "👶 Dziecko"),
    ("bardzo_niski", "🔊 Bardzo niski"),
    ("wysoki", "🎈 Wysoki"),
    ("robot", "🤖 Robot"),
    ("demon", "😈 Demon"),
    ("wiewiorka", "🐿️ Wiewiórka"),
    ("radio", "📻 Radio"),
    ("kosmita", "👽 Kosmita"),
    ("normalny", "🙂 Normalny"),
]
EFFECT_KEYS = [k for k, _ in EFFECTS]

# Bazowa zmiana wysokości głosu dla efektu (mnożnik częstotliwości).
BASE_PITCH = {
    # Dopasowane do analizy filmu Astka/Hakersona: w grze głos hackera
    # ma medianę ok. 125-145 Hz przy ciemnym widmie, więc obniżamy
    # o 5,5 półtonu (dziecięcy głos ok. 200 Hz ląduje wtedy ok. 145 Hz).
    "hacker": 2.0 ** (-5.5 / 12.0),
    "dziecko": 1.45,
    "bardzo_niski": 0.38,
    "wysoki": 1.35,
    "robot": 1.0,
    "demon": 0.55,
    "wiewiorka": 1.9,
    "radio": 1.0,
    "kosmita": 1.25,
    "normalny": 1.0,
}


def icon_path():
    """Ścieżka do bananvoice.ico obok skryptu albo w paczce PyInstallera."""
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(os.path.join(meipass, "bananvoice.ico"))
    here = os.path.dirname(os.path.abspath(__file__))
    candidates.append(os.path.join(here, "bananvoice.ico"))
    candidates.append(os.path.join(os.getcwd(), "bananvoice.ico"))
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


# --------------------------------------------------------------------------
# DSP — efekty głosu (czysty numpy, działa też w self-teście bez mikrofonu)
# --------------------------------------------------------------------------
class VoiceEffect:
    """Stanowy procesor efektów. process(block) -> block tej samej długości.

    block: numpy float32 mono w zakresie mniej więcej -1..1.
    """

    def __init__(self, sample_rate=SAMPLE_RATE):
        self.sr = int(sample_rate)
        self.effect = "normalny"
        self.pitch_semitones = 0.0      # suwak wysokości: -12..+12
        self.echo_amount = 0.35         # suwak echa: 0..0.85
        self._phase = 0.0               # faza modulatora (robot/kosmita)
        self._history = np.zeros(0, dtype=np.float32)  # historia do pitcha
        self._pitch_pos = 0.0
        self._echo_buf = np.zeros(int(self.sr * 0.32), dtype=np.float32)
        self._echo_idx = 0
        self._short_echo_buf = np.zeros(int(self.sr * 0.08), dtype=np.float32)
        self._short_echo_idx = 0
        self._lp = 0.0                  # stan filtru dolnoprzepustowego
        self._hp = 0.0                  # stan filtru górnoprzepustowego
        self._hp_in = 0.0
        self._rng = np.random.default_rng(12345)
        self._smooth_factor = 1.0   # wygładzona wysokość (bez trzasków)
        self._smooth_echo = self.echo_amount
        self._fade_from = None      # poprzedni efekt do crossfade
        self._fade_left = 0
        self._fade_total = 8192     # ok. 186 ms płynnego przejścia
        self._heard_audio = False

    # -- ustawienia ---------------------------------------------------------
    def set_effect(self, effect):
        if effect in EFFECT_KEYS and effect != self.effect:
            if self._heard_audio:
                # Crossfade: zachowaj kopię starego brzmienia i wymieszaj
                # je z nowym przez ok. 93 ms — bez kliknięcia/trzasku.
                snapshot = copy.deepcopy(self)
                snapshot._fade_from = None
                snapshot._fade_left = 0
                self._fade_from = snapshot
                self._fade_left = self._fade_total
            self.effect = effect
            if not self._heard_audio:
                self._smooth_factor = self.pitch_factor()
                self._smooth_echo = self.echo_amount

    def set_pitch_semitones(self, semitones):
        self.pitch_semitones = float(max(-12.0, min(12.0, semitones)))

    def set_echo_amount(self, amount):
        self.echo_amount = float(max(0.0, min(0.85, amount)))

    def pitch_factor(self):
        base = BASE_PITCH.get(self.effect, 1.0)
        return base * (2.0 ** (self.pitch_semitones / 12.0))

    # -- klocki DSP ---------------------------------------------------------
    def _pitch_shift(self, x, factor):
        """Zmiana wysokości linią opóźniającą z dwoma odczepami i crossfade.

        Działa na żywo bez dryfu czasu: opóźnienie piłuje w oknie, a dwa
        odczepy przesunięte o pół okna są mieszane trójkątną wagą, więc
        nie słychać klików na zawinięciu.
        """
        if abs(factor - 1.0) < 0.01:
            self._history = np.concatenate([self._history, x])[-16384:]
            return x
        window = 4096.0
        self._history = np.concatenate([self._history, x])
        hist = self._history
        n = len(x)
        # Pozycja w oknie rośnie o (1 - factor) na próbkę.
        steps = (1.0 - factor)
        pos = self._pitch_pos + steps * np.arange(n, dtype=np.float64)
        self._pitch_pos = float(pos[-1] + steps) % window
        pos = np.mod(pos, window)
        base = len(hist) - n  # indeks pierwszej nowej próbki w historii
        idx1 = base + np.arange(n) - pos
        idx2 = base + np.arange(n) - np.mod(pos + window / 2.0, window)
        # Waga trójkątna: odczep 1 gaśnie przy zawinięciu okna.
        w1 = 1.0 - np.abs(pos / window - 0.5) * 2.0
        w1 = np.clip(w1, 0.0, 1.0)
        y = w1 * self._read(hist, idx1) + (1.0 - w1) * self._read(hist, idx2)
        self._history = hist[-16384:]
        return y.astype(np.float32)

    @staticmethod
    def _read(hist, idx):
        idx = np.clip(idx, 0.0, max(0.0, len(hist) - 1.001))
        lo = np.floor(idx).astype(np.int64)
        frac = (idx - lo).astype(np.float32)
        return hist[lo] * (1.0 - frac) + hist[lo + 1] * frac

    def _echo(self, x, feedback, mix=0.55, short=False):
        """Echo z bufora kołowego (0,32 s, a krótkie 0,08 s dla hackera)."""
        if short:
            buf = self._short_echo_buf
            start = self._short_echo_idx
        else:
            buf = self._echo_buf
            start = self._echo_idx
        size = len(buf)
        idx = (start + np.arange(len(x))) % size
        delayed = buf[idx].copy()
        buf[idx] = x + delayed * feedback
        if short:
            self._short_echo_idx = int((start + len(x)) % size)
        else:
            self._echo_idx = int((start + len(x)) % size)
        return (x + delayed * mix).astype(np.float32)

    def _lowpass(self, x, alpha):
        y = np.empty_like(x)
        state = self._lp
        for i in range(len(x)):
            state += alpha * (float(x[i]) - state)
            y[i] = state
        self._lp = state
        return y

    def _highpass(self, x, alpha=0.92):
        y = np.empty_like(x)
        state, prev_in = self._hp, self._hp_in
        for i in range(len(x)):
            state = alpha * (state + float(x[i]) - prev_in)
            prev_in = float(x[i])
            y[i] = state
        self._hp, self._hp_in = state, prev_in
        return y

    def _ring_mod(self, x, freq_hz):
        t = (self._phase + np.arange(len(x))) / self.sr
        self._phase = float((self._phase + len(x)) % self.sr)
        carrier = np.sin(2.0 * np.pi * freq_hz * t).astype(np.float32)
        return x * carrier

    def _alien_mod(self, x):
        t = (self._phase + np.arange(len(x))) / self.sr
        self._phase = float((self._phase + len(x)) % self.sr)
        freq = 320.0 + 220.0 * np.sin(2.0 * np.pi * 0.7 * t)
        phase = getattr(self, "_alien_phase", 0.0) + np.cumsum(freq) / self.sr
        self._alien_phase = float(phase[-1] % 1.0)
        carrier = np.sin(2.0 * np.pi * phase).astype(np.float32)
        return x * carrier

    @staticmethod
    def _drive(x, amount):
        return np.tanh(x * amount).astype(np.float32)

    # -- główne przetwarzanie ------------------------------------------------
    def process(self, block):
        x = np.asarray(block, dtype=np.float32).reshape(-1).copy()
        if len(x) == 0:
            return x
        # Bramka szumu: cisza z mikrofonu nie ma buczeć.
        if float(np.max(np.abs(x))) < 0.004:
            x = x * 0.25

        # Płynne dochodzenie do docelowej wysokości i echa (bez skoków).
        self._smooth_factor += (self.pitch_factor() - self._smooth_factor) * 0.35
        self._smooth_echo += (self.echo_amount - self._smooth_echo) * 0.25
        y = self._pitch_shift(x, self._smooth_factor)
        eff = self.effect

        if eff == "hacker":
            # Zamaskowany głos jak u Hakersona w grze: analiza filmu
            # pokazała ciemne widmo (centroid ok. 1,6-1,9 kHz, mało
            # wysokich tonów), więc mocniej przycinamy górę filtrem
            # dolnoprzepustowym. Metaliczność jest subtelna (modulacja
            # 45 Hz, mały udział), a echo bardzo krótkie (0,08 s),
            # bo w filmie nie ma długiego pogłosu — mowa ma być
            # zrozumiała i szybka jak w oryginale.
            metallic = self._ring_mod(y, 45.0)
            y = self._lowpass(self._drive((y * 0.88 + metallic * 0.22) * 1.3,
                                          1.5), 0.30)
            y = self._echo(y, feedback=max(0.08, self._smooth_echo * 0.25),
                           mix=0.12, short=True)
        elif eff == "robot":
            y = self._drive(self._ring_mod(y, 82.0) * 1.6, 1.6)
        elif eff == "demon":
            y = self._lowpass(self._drive(y * 1.5, 2.0), 0.28)
            y = self._echo(y, feedback=max(0.18, self._smooth_echo * 0.6),
                           mix=0.30)
        elif eff == "wiewiorka":
            y = self._highpass(y, 0.92) * 1.25
        elif eff == "radio":
            y = self._lowpass(self._highpass(y, 0.94), 0.35)
            y = self._drive(y * 2.2, 2.4)
            noise = self._rng.standard_normal(len(y)).astype(np.float32)
            y = y + noise * 0.012
        elif eff == "kosmita":
            y = self._alien_mod(y) * 1.5
            y = self._echo(y, feedback=max(0.15, self._smooth_echo * 0.7),
                           mix=0.40)
        elif eff == "dziecko":
            y = self._highpass(y, 0.88) * 1.35
        elif eff == "bardzo_niski":
            y = self._lowpass(self._drive(y * 1.4, 1.7), 0.22)
        elif eff == "wysoki":
            y = self._highpass(y, 0.90) * 1.25
        # Echo z suwaka działa na każdy głos (poza tymi z własnym echem).
        if eff not in ("hacker", "demon", "kosmita") and self._smooth_echo > 0.03:
            y = self._echo(y, feedback=self._smooth_echo * 0.85, mix=0.5)

        # Miękkie ograniczenie, żeby nie trzaskało na wyjściu.
        y = np.tanh(y * 1.15).astype(np.float32)
        y = np.clip(y, -1.0, 1.0)
        self._heard_audio = True
        # Crossfade ze starym efektem po zmianie głosu.
        fade = self._fade_from
        if fade is not None and self._fade_left > 0:
            old = fade.process(x)
            n = len(y)
            done = self._fade_total - self._fade_left
            ramp = np.clip((done + np.arange(n)) / self._fade_total, 0.0, 1.0)
            ramp = (0.5 - 0.5 * np.cos(np.pi * ramp)).astype(np.float32)
            y = (old * (1.0 - ramp) + y * ramp).astype(np.float32)
            self._fade_left -= n
            if self._fade_left <= 0:
                self._fade_from = None
        return y


# --------------------------------------------------------------------------
# Urządzenia audio (sounddevice ładowany leniwie — self-test go nie wymaga)
# --------------------------------------------------------------------------
def load_sounddevice():
    """Zwraca moduł sounddevice albo None, gdy niedostępny."""
    try:
        import sounddevice
        return sounddevice
    except Exception:
        return None


def list_devices(sd=None):
    """(wejścia, wyjścia): listy (indeks, nazwa). Puste, gdy brak audio."""
    if sd is None:
        sd = load_sounddevice()
    if sd is None:
        return [], []
    inputs, outputs = [], []
    try:
        for i, dev in enumerate(sd.query_devices()):
            name = str(dev.get("name", f"Urządzenie {i}"))
            if int(dev.get("max_input_channels", 0)) > 0:
                inputs.append((i, name))
            if int(dev.get("max_output_channels", 0)) > 0:
                outputs.append((i, name))
    except Exception:
        return [], []
    return inputs, outputs


def default_devices(sd=None):
    """(indeks wejścia, indeks wyjścia) domyślnych urządzeń albo (None, None)."""
    if sd is None:
        sd = load_sounddevice()
    if sd is None:
        return None, None
    try:
        default = sd.default.device
        return int(default[0]), int(default[1])
    except Exception:
        return None, None


def write_wav(path, samples, sample_rate=SAMPLE_RATE):
    """Zapisuje mono float32 -1..1 jako WAV 16-bit."""
    data = np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0)
    pcm = (data * 32767.0).astype("<i2")
    with wave.open(path, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(int(sample_rate))
        wav.writeframes(pcm.tobytes())
    return path


# --------------------------------------------------------------------------
# Silnik audio na żywo
# --------------------------------------------------------------------------
class AudioEngine:
    """Strumień mikrofon -> efekt -> wyjście (+ odsłuch i nagrywanie)."""

    def __init__(self, on_level=None, on_error=None):
        self.effect = VoiceEffect()
        self.on_level = on_level
        self.on_error = on_error
        self.stream = None
        self.monitor_stream = None
        self.running = False
        self.monitor = True
        self._monitor_queue = []
        self._lock = threading.Lock()
        self.recording = False
        self._recorded = []
        self.sample_rate = SAMPLE_RATE

    def start(self, input_device, output_device, monitor_device=None):
        sd = load_sounddevice()
        if sd is None:
            raise RuntimeError(
                "Brak biblioteki audio (sounddevice). "
                "Zainstaluj ją albo użyj gotowego BananVoice.exe.")
        self.stop()
        self._monitor_queue = []
        errors = []

        def callback(indata, outdata, frames, time_info, status):
            try:
                mono = indata[:, 0].astype(np.float32)
                processed = self.effect.process(mono)
                outdata[:, 0] = processed
                if outdata.shape[1] > 1:
                    outdata[:, 1] = processed
                if self.monitor and self.monitor_stream is not None:
                    with self._lock:
                        self._monitor_queue.append(processed.copy())
                        if len(self._monitor_queue) > 48:
                            self._monitor_queue.pop(0)
                if self.recording:
                    self._recorded.append(processed.copy())
                if self.on_level is not None:
                    level = float(np.sqrt(np.mean(processed ** 2)))
                    self.on_level(min(1.0, level * 3.0))
            except Exception as exc:  # nie wywalaj strumienia audio
                outdata[:] = 0
                if not errors:
                    errors.append(exc)
                    if self.on_error is not None:
                        self.on_error(str(exc))

        def monitor_callback(outdata, frames, time_info, status):
            block = None
            with self._lock:
                if self._monitor_queue:
                    block = self._monitor_queue.pop(0)
            if block is None or len(block) != frames:
                outdata[:] = 0
                return
            outdata[:, 0] = block
            if outdata.shape[1] > 1:
                outdata[:, 1] = block

        # Najpierw odsłuch (słuchawki), potem główny strumień.
        if self.monitor and monitor_device is not None \
                and monitor_device != output_device:
            try:
                self.monitor_stream = sd.OutputStream(
                    device=monitor_device, samplerate=self.sample_rate,
                    blocksize=BLOCK, channels=2, dtype="float32",
                    callback=monitor_callback)
                self.monitor_stream.start()
            except Exception:
                self.monitor_stream = None

        try:
            self.stream = sd.Stream(
                device=(input_device, output_device),
                samplerate=self.sample_rate, blocksize=BLOCK,
                channels=(1, 2), dtype="float32", callback=callback)
            self.stream.start()
        except Exception:
            self.stop()
            raise
        self.running = True

    def stop(self):
        for stream in (self.stream, self.monitor_stream):
            if stream is not None:
                try:
                    stream.stop()
                    stream.close()
                except Exception:
                    pass
        self.stream = None
        self.monitor_stream = None
        self.running = False

    def start_recording(self):
        self._recorded = []
        self.recording = True

    def stop_recording(self, path):
        self.recording = False
        if self._recorded:
            samples = np.concatenate(self._recorded)
        else:
            samples = np.zeros(0, dtype=np.float32)
        self._recorded = []
        write_wav(path, samples, self.sample_rate)
        return len(samples) / float(self.sample_rate)


# --------------------------------------------------------------------------
# GUI
# --------------------------------------------------------------------------
def run_gui():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    engine = AudioEngine()
    root = tk.Tk()
    root.title(APP_NAME + " — modulator głosu")
    root.geometry("580x840")
    root.minsize(540, 780)
    root.configure(bg="#1b1e3a")
    ico = icon_path()
    if ico:
        try:
            root.iconbitmap(ico)
        except Exception:
            pass

    fg, accent, panel = "#ffffff", "#ffd21f", "#262a52"
    tk.Label(root, text="🍌🎙️ BananVoice", font=("Segoe UI", 24, "bold"),
             bg="#1b1e3a", fg=accent).pack(pady=(14, 2))
    tk.Label(root, text="Modulator głosu na żywo",
             font=("Segoe UI", 12), bg="#1b1e3a", fg="#c9cdf5").pack()

    status_var = tk.StringVar(value="WYŁĄCZONY — wybierz mikrofon i kliknij START")
    status = tk.Label(root, textvariable=status_var,
                      font=("Segoe UI", 13, "bold"), bg="#5a1f2e", fg=fg,
                      pady=8)
    status.pack(fill="x", padx=18, pady=12)

    # Poziom głosu
    meter = tk.Canvas(root, height=16, bg="#11132a", highlightthickness=0)
    meter.pack(fill="x", padx=18)
    meter_bar = meter.create_rectangle(0, 0, 0, 16, fill="#37d67a", width=0)

    def on_level(level):
        def draw():
            width = max(1, meter.winfo_width())
            meter.coords(meter_bar, 0, 0, int(width * level), 16)
        root.after(0, draw)

    def on_error(message):
        root.after(0, lambda: messagebox.showwarning(
            APP_NAME, "Błąd audio:\n" + message))

    engine.on_level = on_level
    engine.on_error = on_error

    # Urządzenia
    dev_frame = tk.Frame(root, bg=panel)
    dev_frame.pack(fill="x", padx=18, pady=12)
    tk.Label(dev_frame, text="Mikrofon:", bg=panel, fg=fg,
             font=("Segoe UI", 11, "bold")).grid(row=0, column=0,
                                                 sticky="w", padx=10, pady=6)
    tk.Label(dev_frame, text="Wyjście:", bg=panel, fg=fg,
             font=("Segoe UI", 11, "bold")).grid(row=1, column=0,
                                                 sticky="w", padx=10, pady=6)
    input_box = ttk.Combobox(dev_frame, state="readonly", width=44)
    output_box = ttk.Combobox(dev_frame, state="readonly", width=44)
    input_box.grid(row=0, column=1, padx=10, pady=6, sticky="ew")
    output_box.grid(row=1, column=1, padx=10, pady=6, sticky="ew")
    dev_frame.columnconfigure(1, weight=1)

    inputs, outputs = [], []

    def refresh_devices():
        nonlocal inputs, outputs
        sd = load_sounddevice()
        inputs, outputs = list_devices(sd)
        def_in, def_out = default_devices(sd)
        input_box["values"] = [name for _, name in inputs] or \
            ["(nie znaleziono mikrofonu)"]
        output_box["values"] = [name for _, name in outputs] or \
            ["(nie znaleziono wyjścia)"]
        for box, devices, default in ((input_box, inputs, def_in),
                                      (output_box, outputs, def_out)):
            index = 0
            for pos, (dev_id, _name) in enumerate(devices):
                if dev_id == default:
                    index = pos
                    break
            if devices:
                box.current(index)
        if sd is None:
            status_var.set("Brak biblioteki audio — użyj gotowego exe")
        elif not inputs:
            status_var.set("Nie znaleziono mikrofonu — podłącz i odśwież")

    tk.Button(dev_frame, text="Odśwież urządzenia", command=refresh_devices,
              bg="#3a3f7a", fg=fg, relief="flat",
              font=("Segoe UI", 10)).grid(row=2, column=1, padx=10, pady=8,
                                          sticky="e")

    # Efekty
    tk.Label(root, text="Wybierz głos:", bg="#1b1e3a", fg=fg,
             font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=18)
    effect_var = tk.StringVar(value="normalny")
    effect_frame = tk.Frame(root, bg="#1b1e3a")
    effect_frame.pack(fill="x", padx=18, pady=6)
    effect_buttons = {}

    def choose_effect(key):
        effect_var.set(key)
        engine.effect.set_effect(key)
        for name, btn in effect_buttons.items():
            btn.configure(bg="#37d67a" if name == key else "#3a3f7a",
                          fg="#10240f" if name == key else fg)

    for i, (key, label) in enumerate(EFFECTS):
        btn = tk.Button(effect_frame, text=label,
                        command=lambda k=key: choose_effect(k),
                        bg="#3a3f7a", fg=fg, relief="flat",
                        font=("Segoe UI", 13, "bold"), padx=10, pady=14)
        btn.grid(row=i // 3, column=i % 3, padx=4, pady=4, sticky="ew")
        effect_buttons[key] = btn
    for col in range(3):
        effect_frame.columnconfigure(col, weight=1)
    choose_effect("normalny")

    # Suwaki
    pitch_var = tk.DoubleVar(value=0.0)
    echo_var = tk.DoubleVar(value=0.35)

    def on_pitch(_value=None):
        engine.effect.set_pitch_semitones(pitch_var.get())
        pitch_label.configure(
            text=f"Wysokość głosu: {pitch_var.get():+.0f} półtonów")

    def on_echo(_value=None):
        engine.effect.set_echo_amount(echo_var.get())
        echo_label.configure(text=f"Echo: {int(echo_var.get() * 100)}%")

    pitch_label = tk.Label(root, text="Wysokość głosu: +0 półtonów",
                           bg="#1b1e3a", fg=fg, font=("Segoe UI", 11))
    pitch_label.pack(anchor="w", padx=18, pady=(8, 0))
    tk.Scale(root, from_=-12, to=12, resolution=1, orient="horizontal",
             variable=pitch_var, command=on_pitch, bg="#1b1e3a", fg=fg,
             highlightthickness=0, troughcolor="#3a3f7a").pack(fill="x",
                                                               padx=18)
    echo_label = tk.Label(root, text="Echo: 35%", bg="#1b1e3a", fg=fg,
                          font=("Segoe UI", 11))
    echo_label.pack(anchor="w", padx=18)
    tk.Scale(root, from_=0, to=0.85, resolution=0.01, orient="horizontal",
             variable=echo_var, command=on_echo, bg="#1b1e3a", fg=fg,
             highlightthickness=0, troughcolor="#3a3f7a").pack(fill="x",
                                                               padx=18)

    monitor_var = tk.BooleanVar(value=True)
    tk.Checkbutton(
        root, text="Słyszę siebie w słuchawkach (odsłuch)",
        variable=monitor_var, bg="#1b1e3a", fg=fg, selectcolor="#3a3f7a",
        activebackground="#1b1e3a", activeforeground=fg,
        font=("Segoe UI", 11)).pack(anchor="w", padx=18, pady=6)

    # Start / stop / nagrywanie
    buttons = tk.Frame(root, bg="#1b1e3a")
    buttons.pack(fill="x", padx=18, pady=8)
    start_btn = tk.Button(buttons, text="▶ START", bg="#37d67a",
                          fg="#10240f", relief="flat",
                          font=("Segoe UI", 15, "bold"), padx=22, pady=10)
    record_btn = tk.Button(buttons, text="● Nagrywaj WAV", bg="#3a3f7a",
                           fg=fg, relief="flat",
                           font=("Segoe UI", 12, "bold"), padx=16, pady=10)
    start_btn.pack(side="left", expand=True, fill="x", padx=(0, 6))
    record_btn.pack(side="left", expand=True, fill="x", padx=(6, 0))

    def selected_device(box, devices):
        pos = box.current()
        if 0 <= pos < len(devices):
            return devices[pos][0]
        return None

    def toggle_start():
        if engine.running:
            if engine.recording:
                toggle_record()
            engine.stop()
            start_btn.configure(text="▶ START", bg="#37d67a")
            status.configure(bg="#5a1f2e")
            status_var.set("WYŁĄCZONY")
            meter.coords(meter_bar, 0, 0, 0, 16)
            return
        input_dev = selected_device(input_box, inputs)
        output_dev = selected_device(output_box, outputs)
        if input_dev is None:
            messagebox.showwarning(
                APP_NAME, "Nie wybrano mikrofonu.\n"
                "Podłącz mikrofon i kliknij „Odśwież urządzenia”.")
            return
        if output_dev is None:
            messagebox.showwarning(APP_NAME, "Nie wybrano wyjścia dźwięku.")
            return
        engine.monitor = bool(monitor_var.get())
        _def_in, def_out = default_devices()
        try:
            engine.start(input_dev, output_dev, monitor_device=def_out)
        except Exception as exc:
            messagebox.showerror(
                APP_NAME,
                "Nie udało się uruchomić audio:\n" + str(exc) +
                "\n\nSpróbuj innego mikrofonu/wyjścia. Jeśli wyjściem jest "
                "CABLE Input, upewnij się, że VB-CABLE jest zainstalowany "
                "i zrestartuj komputer po instalacji.")
            return
        start_btn.configure(text="■ STOP", bg="#ff5a5a")
        status.configure(bg="#14532d")
        out_name = output_box.get()
        if "CABLE" in out_name.upper():
            status_var.set("WŁĄCZONY — głos idzie do wirtualnego kabla")
        else:
            status_var.set("WŁĄCZONY — mów do mikrofonu 🎙️")

    def toggle_record():
        if engine.recording:
            default_name = time.strftime("bananvoice-%Y%m%d-%H%M%S.wav")
            path = filedialog.asksaveasfilename(
                title="Zapisz nagranie WAV", defaultextension=".wav",
                initialfile=default_name,
                filetypes=[("Plik WAV", "*.wav")])
            if not path:
                return
            seconds = engine.stop_recording(path)
            record_btn.configure(text="● Nagrywaj WAV", bg="#3a3f7a")
            messagebox.showinfo(
                APP_NAME, f"Zapisano nagranie ({seconds:.1f} s):\n{path}")
            return
        if not engine.running:
            messagebox.showwarning(
                APP_NAME, "Najpierw kliknij START, potem nagrywaj.")
            return
        engine.start_recording()
        record_btn.configure(text="■ Zatrzymaj nagrywanie", bg="#ff5a5a")

    start_btn.configure(command=toggle_start)
    record_btn.configure(command=toggle_record)

    # Instrukcja Discord / gry
    info = (
        "Do Discorda i gier potrzebny jest darmowy wirtualny kabel VB-CABLE:\n"
        "1. Zainstaluj VB-CABLE ze strony vb-audio.com/Cable i zrestartuj komputer.\n"
        "2. W BananVoice jako Wyjście wybierz „CABLE Input” i kliknij START.\n"
        "3. W Discordzie: Ustawienia → Głos i wideo → Urządzenie wejściowe "
        "wybierz „CABLE Output”.\n"
        "4. Używaj słuchawek, żeby mikrofon nie łapał głośników (echo/sprzężenie)."
    )
    tk.Label(root, text=info, bg=panel, fg="#e8eaff", justify="left",
             font=("Segoe UI", 10), padx=12, pady=10,
             wraplength=500).pack(fill="x", padx=18, pady=8)
    tk.Button(root, text="Pobierz VB-CABLE (vb-audio.com/Cable)",
              command=lambda: webbrowser.open("https://vb-audio.com/Cable/"),
              bg="#3a3f7a", fg=fg, relief="flat",
              font=("Segoe UI", 10)).pack(pady=(0, 14))

    def on_close():
        engine.stop()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    refresh_devices()
    on_pitch()
    on_echo()
    root.mainloop()
    return 0


# --------------------------------------------------------------------------
# Self-test DSP bez mikrofonu
# --------------------------------------------------------------------------
def _zero_crossings(x):
    return int(np.sum(np.diff(np.signbit(x))))


def self_test():
    sr = SAMPLE_RATE
    t = np.arange(sr) / sr
    voice = (0.5 * np.sin(2 * np.pi * 180 * t)
             + 0.25 * np.sin(2 * np.pi * 360 * t)).astype(np.float32)

    results = {}
    for key in EFFECT_KEYS:
        fx = VoiceEffect(sr)
        fx.set_effect(key)
        fx.set_echo_amount(0.4)
        out = []
        for start in range(0, len(voice), BLOCK):
            out.append(fx.process(voice[start:start + BLOCK]))
        y = np.concatenate(out)
        assert len(y) == len(voice), key
        assert np.all(np.isfinite(y)), key
        assert float(np.max(np.abs(y))) <= 1.0, key
        rms = float(np.sqrt(np.mean(y ** 2)))
        assert rms > 0.01, (key, rms)
        results[key] = y

    # Normalny ma być podobny do wejścia, robot wyraźnie inny.
    corr = float(np.corrcoef(results["normalny"], voice)[0, 1])
    assert corr > 0.8, corr
    assert float(np.mean(np.abs(results["robot"] - voice))) > 0.05

    # Wiewiórka wyżej, demon niżej (więcej/mniej przejść przez zero).
    base_zc = _zero_crossings(voice[sr // 2:])
    assert _zero_crossings(results["wiewiorka"][sr // 2:]) > base_zc * 1.25
    assert _zero_crossings(results["demon"][sr // 2:]) < base_zc * 0.85
    assert _zero_crossings(results["dziecko"][sr // 2:]) > base_zc * 1.15
    assert _zero_crossings(results["wysoki"][sr // 2:]) > base_zc * 1.1
    assert _zero_crossings(results["bardzo_niski"][sr // 2:]) < \
        _zero_crossings(results["demon"][sr // 2:])

    # Hacker: obniżenie o 5-6 półtonów (jak zmierzono w filmie),
    # wyraźnie inny niż wejście, ale płynny (bez trzasków).
    assert 2.0 ** (-6.0 / 12.0) <= BASE_PITCH["hacker"] <= 2.0 ** (-5.0 / 12.0)
    assert float(np.mean(np.abs(results["hacker"] - voice))) > 0.05
    assert float(np.max(np.abs(np.diff(results["hacker"])))) < 0.35
    assert _zero_crossings(results["hacker"][sr // 2:]) < base_zc

    # Suwak wysokości działa też na normalnym.
    fx = VoiceEffect(sr)
    fx.set_pitch_semitones(12)
    up = np.concatenate([fx.process(voice[s:s + BLOCK])
                         for s in range(0, len(voice), BLOCK)])
    assert _zero_crossings(up[sr // 2:]) > base_zc * 1.3

    # Echo z suwaka: po impulsie słychać ogon w ciszy.
    fx = VoiceEffect(sr)
    fx.set_effect("normalny")
    fx.set_echo_amount(0.6)
    impulse = np.zeros(sr, dtype=np.float32)
    impulse[100] = 0.9
    tail = np.concatenate([fx.process(impulse[s:s + BLOCK])
                           for s in range(0, len(impulse), BLOCK)])
    assert float(np.max(np.abs(tail[int(sr * 0.30):int(sr * 0.36)]))) > 0.05

    # Radio odcina składową stałą (DC).
    fx = VoiceEffect(sr)
    fx.set_effect("radio")
    dc = np.full(sr // 2, 0.5, dtype=np.float32)
    radio_dc = np.concatenate([fx.process(dc[s:s + BLOCK])
                               for s in range(0, len(dc), BLOCK)])
    assert abs(float(np.mean(radio_dc[-4000:]))) < 0.05

    # Cisza na wejściu = cisza na wyjściu (bez buczenia), poza szumem radia.
    for key in ("normalny", "hacker", "robot", "demon", "wiewiorka",
                "dziecko", "kosmita"):
        fx = VoiceEffect(sr)
        fx.set_effect(key)
        silence = np.zeros(BLOCK * 4, dtype=np.float32)
        out = np.concatenate([fx.process(silence[s:s + BLOCK])
                              for s in range(0, len(silence), BLOCK)])
        assert float(np.max(np.abs(out))) < 0.02, key

    # Zapis WAV i odczyt nagłówka.
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "test.wav")
        write_wav(path, results["normalny"][:sr // 2], sr)
        with wave.open(path, "rb") as wav:
            assert wav.getnchannels() == 1
            assert wav.getframerate() == sr
            assert wav.getnframes() == sr // 2

    # Crossfade przy zmianie głosu: bez dużego skoku próbki (trzasku).
    fx = VoiceEffect(sr)
    fx.set_effect("normalny")
    split = (sr // 2 // BLOCK) * BLOCK
    before = np.concatenate([fx.process(voice[s:s + BLOCK])
                             for s in range(0, split, BLOCK)])
    fx.set_effect("demon")
    after = np.concatenate([fx.process(voice[s:s + BLOCK])
                            for s in range(split, sr, BLOCK)])
    joined = np.concatenate([before, after])
    assert float(np.max(np.abs(np.diff(joined)))) < 0.35

    # Lista urządzeń nie może crashować bez sounddevice/mikrofonu.
    inputs, outputs = list_devices()
    assert isinstance(inputs, list) and isinstance(outputs, list)
    icon_path()  # może być None lokalnie, nie może crashować

    print("BananVoice self-test: OK efekty=" + ",".join(EFFECT_KEYS))
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--self-test" in argv:
        return self_test()
    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
