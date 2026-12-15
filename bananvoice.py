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
TEST_SECONDS = 4.0  # ile sekund nagrywa TEST GŁOSU
TEST_DELAY = 1.5    # pauza przed odtworzeniem testu (1-2 s)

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



def process_test_voice(samples, effect_key, pitch_semitones=0.0,
                       echo_amount=0.35, sample_rate=SAMPLE_RATE):
    """Przetwarza nagranie testowe wybranym głosem (jak na żywo)."""
    fx = VoiceEffect(sample_rate)
    fx.set_effect(effect_key)
    fx.set_pitch_semitones(pitch_semitones)
    fx.set_echo_amount(echo_amount)
    x = np.asarray(samples, dtype=np.float32).reshape(-1)
    # Krótki ogon ciszy, żeby echo zdążyło wybrzmieć.
    x = np.concatenate([x, np.zeros(int(sample_rate * 0.5),
                                    dtype=np.float32)])
    out = [fx.process(x[i:i + BLOCK]) for i in range(0, len(x), BLOCK)]
    return np.concatenate(out) if out else np.zeros(0, dtype=np.float32)

# --------------------------------------------------------------------------
# Silnik audio na żywo
# --------------------------------------------------------------------------
class AudioEngine:
    """Strumień mikrofon -> efekt -> wyjście (+ nagrywanie)."""

    def __init__(self, on_level=None, on_error=None):
        self.effect = VoiceEffect()
        self.on_level = on_level
        self.on_error = on_error
        self.stream = None
        self.running = False
        self.recording = False
        self._recorded = []
        self.sample_rate = SAMPLE_RATE

    def start(self, input_device, output_device):
        sd = load_sounddevice()
        if sd is None:
            raise RuntimeError(
                "Brak biblioteki audio (sounddevice). "
                "Zainstaluj ją albo użyj gotowego BananVoice.exe.")
        self.stop()
        errors = []

        def callback(indata, outdata, frames, time_info, status):
            try:
                mono = indata[:, 0].astype(np.float32)
                processed = self.effect.process(mono)
                outdata[:, 0] = processed
                if outdata.shape[1] > 1:
                    outdata[:, 1] = processed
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

    def test_voice(self, input_device, output_device, on_status=None):
        """Nagrywa kilka sekund, przetwarza głosem i odtwarza po pauzie."""
        sd = load_sounddevice()
        if sd is None:
            raise RuntimeError(
                "Brak biblioteki audio (sounddevice). "
                "Zainstaluj ją albo użyj gotowego BananVoice.exe.")
        if on_status is not None:
            on_status("🎙️ Mów teraz do mikrofonu…")
        frames = int(TEST_SECONDS * self.sample_rate)
        recorded = sd.rec(frames, samplerate=self.sample_rate, channels=1,
                          dtype="float32", device=input_device)
        sd.wait()
        processed = process_test_voice(
            recorded[:, 0], self.effect.effect,
            self.effect.pitch_semitones, self.effect.echo_amount,
            self.sample_rate)
        if on_status is not None:
            on_status("⏳ Zaraz usłyszysz swój głos…")
        time.sleep(TEST_DELAY)
        if on_status is not None:
            on_status("🔊 Słuchaj — to Twój zmieniony głos!")
        stereo = np.column_stack([processed, processed]).astype(np.float32)
        sd.play(stereo, samplerate=self.sample_rate, device=output_device)
        sd.wait()
        if on_status is not None:
            on_status("✅ Test gotowy — możesz mówić dalej")

    def stop(self):
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
        self.stream = None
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
# GUI — nowoczesny ciemny wygląd, zaokrąglone przyciski i suwaki
# --------------------------------------------------------------------------
def run_gui():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    # Paleta: głęboki granat, fioletowe karty, bananowa żółć i mięta.
    BG = "#0d1026"
    BG2 = "#171b3d"
    CARD = "#1d2147"
    CARD_EDGE = "#343a75"
    BUTTON = "#2b3168"
    BUTTON_HOVER = "#394184"
    FG = "#ffffff"
    MUTED = "#b9bdf0"
    ACCENT = "#ffd21f"
    GREEN = "#2fe08a"
    GREEN_DARK = "#07351d"
    RED = "#ff5a6e"
    FONT = "Segoe UI"

    engine = AudioEngine()
    root = tk.Tk()
    root.title(APP_NAME + " — modulator głosu")
    root.geometry("640x940")
    root.minsize(600, 820)
    root.configure(bg=BG)
    ico = icon_path()
    if ico:
        try:
            root.iconbitmap(ico)
        except Exception:
            pass

    # Ciemny styl list wyboru urządzeń.
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass
    style.configure(
        "Dark.TCombobox", fieldbackground="#12163a", background="#12163a",
        foreground=FG, arrowcolor=ACCENT, bordercolor=CARD_EDGE,
        lightcolor=CARD_EDGE, darkcolor=CARD_EDGE, padding=7,
        font=(FONT, 11))
    style.map(
        "Dark.TCombobox",
        fieldbackground=[("readonly", "#12163a")],
        foreground=[("readonly", FG)],
        selectbackground=[("readonly", "#12163a")],
        selectforeground=[("readonly", FG)])

    def rounded_rect(canvas, x1, y1, x2, y2, radius, **kwargs):
        """Zaokrąglony prostokąt na Canvas (tkinter nie ma go wprost)."""
        radius = max(0, min(radius, (x2 - x1) / 2, (y2 - y1) / 2))
        points = [
            x1 + radius, y1, x2 - radius, y1, x2, y1, x2, y1 + radius,
            x2, y2 - radius, x2, y2, x2 - radius, y2, x1 + radius, y2,
            x1, y2, x1, y2 - radius, x1, y1 + radius, x1, y1,
        ]
        return canvas.create_polygon(points, smooth=True, **kwargs)

    class RoundedButton(tk.Canvas):
        """Duży, zaokrąglony i łatwy do kliknięcia przycisk."""

        def __init__(self, parent, text, command, fill=BUTTON,
                     hover=BUTTON_HOVER, fg=FG, font_size=13, height=56,
                     outline=CARD_EDGE, selected_fill=GREEN,
                     selected_fg=GREEN_DARK):
            super().__init__(parent, height=height, bg=BG,
                             highlightthickness=0, cursor="hand2")
            self.text = text
            self.command = command
            self.fill = fill
            self.hover = hover
            self.fg = fg
            self.font = (FONT, font_size, "bold")
            self.outline = outline
            self.selected_fill = selected_fill
            self.selected_fg = selected_fg
            self.selected = False
            self._hovering = False
            self.bind("<Configure>", lambda _e: self._draw())
            self.bind("<Enter>", self._on_enter)
            self.bind("<Leave>", self._on_leave)
            self.bind("<Button-1>", lambda _e: self.command())
            self.bind("<ButtonPress-1>", lambda _e: self._draw(pressed=True))
            self.bind("<ButtonRelease-1>", lambda _e: self._draw())

        def _on_enter(self, _event):
            self._hovering = True
            self._draw()

        def _on_leave(self, _event):
            self._hovering = False
            self._draw()

        def set_selected(self, selected):
            self.selected = bool(selected)
            self._draw()

        def set_text(self, text):
            self.text = text
            self._draw()

        def set_colors(self, fill, fg=None, hover=None):
            self.fill = fill
            if fg is not None:
                self.fg = fg
            if hover is not None:
                self.hover = hover
            self._draw()

        def _draw(self, pressed=False):
            self.delete("all")
            width = max(10, self.winfo_width())
            height = max(10, self.winfo_height())
            if self.selected:
                fill, fg, edge = self.selected_fill, self.selected_fg, ACCENT
                edge_width = 3
            else:
                fill = self.hover if self._hovering else self.fill
                fg, edge, edge_width = self.fg, self.outline, 1
            inset = 3 if pressed else 1
            rounded_rect(self, inset, inset, width - inset, height - inset,
                         18, fill=fill, outline=edge, width=edge_width)
            self.create_text(width / 2, height / 2 + (1 if pressed else 0),
                             text=self.text, fill=fg, font=self.font)

    class PrettySlider(tk.Canvas):
        """Suwak z grubą ścieżką, kolorowym wypełnieniem i dużą gałką."""

        def __init__(self, parent, variable, minimum, maximum, command,
                     min_label, max_label):
            super().__init__(parent, height=48, bg=CARD,
                             highlightthickness=0, cursor="hand2")
            self.variable = variable
            self.minimum = float(minimum)
            self.maximum = float(maximum)
            self.command = command
            self.min_label = min_label
            self.max_label = max_label
            self.bind("<Configure>", lambda _e: self._draw())
            self.bind("<Button-1>", self._on_drag)
            self.bind("<B1-Motion>", self._on_drag)

        def _geometry(self):
            width = max(80, self.winfo_width())
            return 18, width - 18, 20

        def _on_drag(self, event):
            left, right, _y = self._geometry()
            ratio = (event.x - left) / max(1, right - left)
            ratio = max(0.0, min(1.0, ratio))
            value = self.minimum + ratio * (self.maximum - self.minimum)
            # Wysokość ustawiamy co cały półton, echo płynnie.
            if self.maximum - self.minimum > 5:
                value = round(value)
            self.variable.set(value)
            self._draw()
            self.command()

        def refresh(self):
            self._draw()

        def _draw(self):
            self.delete("all")
            left, right, y = self._geometry()
            value = max(self.minimum, min(self.maximum, self.variable.get()))
            ratio = (value - self.minimum) / (self.maximum - self.minimum)
            knob_x = left + ratio * (right - left)
            rounded_rect(self, left, y - 6, right, y + 6, 6, fill="#11163a",
                         outline="")
            if knob_x > left:
                rounded_rect(self, left, y - 6, knob_x, y + 6, 6,
                             fill=GREEN, outline="")
            self.create_oval(knob_x - 13, y - 13, knob_x + 13, y + 13,
                             fill="#ffffff", outline=ACCENT, width=3)
            self.create_oval(knob_x - 4, y - 4, knob_x + 4, y + 4,
                             fill=GREEN, outline="")
            self.create_text(left, y + 22, text=self.min_label, fill=MUTED,
                             font=(FONT, 9), anchor="w")
            self.create_text(right, y + 22, text=self.max_label, fill=MUTED,
                             font=(FONT, 9), anchor="e")

    def card(parent, pady=(0, 12)):
        frame = tk.Frame(parent, bg=CARD, highlightbackground=CARD_EDGE,
                         highlightthickness=1)
        frame.pack(fill="x", padx=20, pady=pady)
        return frame

    # --- Nagłówek z gradientem, ikoną mikrofonu i banana -------------------
    header = tk.Canvas(root, height=112, bg=BG, highlightthickness=0)
    header.pack(fill="x")

    def draw_header(_event=None):
        header.delete("all")
        width = max(600, header.winfo_width())
        # Gradient granat -> fiolet.
        steps = 64
        for i in range(steps):
            ratio = i / (steps - 1)
            r = int(0x13 + (0x35 - 0x13) * ratio)
            g = int(0x16 + (0x1d - 0x16) * ratio)
            b = int(0x45 + (0x6b - 0x45) * ratio)
            x1 = width * i / steps
            x2 = width * (i + 1) / steps + 1
            header.create_rectangle(x1, 0, x2, 112, outline="",
                                    fill=f"#{r:02x}{g:02x}{b:02x}")
        # Delikatne fale dźwięku po prawej.
        for i, radius in enumerate((18, 32, 46, 60)):
            alpha_color = ("#4a4f9e", "#3d428c", "#323778", "#2a2f66")[i]
            header.create_oval(width - 92 - radius, 56 - radius,
                               width - 92 + radius, 56 + radius,
                               outline=alpha_color, width=3)
        # Zaokrąglony kafelek ikony.
        rounded_rect(header, 22, 18, 98, 94, 20, fill="#0d1026",
                     outline=ACCENT, width=2)
        # Mikrofon.
        rounded_rect(header, 48, 28, 68, 62, 10, fill="#eef1ff", outline="")
        for yy in (38, 46, 54):
            header.create_line(51, yy, 65, yy, fill="#5960a8", width=2)
        header.create_arc(40, 42, 76, 76, start=180, extent=180,
                          style="arc", outline=GREEN, width=4)
        header.create_line(58, 74, 58, 86, fill=GREEN, width=4)
        header.create_line(46, 87, 70, 87, fill=GREEN, width=4,
                           capstyle="round")
        # Banan obok mikrofonu.
        header.create_arc(58, 48, 96, 96, start=205, extent=125,
                          style="arc", outline=ACCENT, width=9)
        header.create_arc(64, 52, 94, 92, start=205, extent=125,
                          style="arc", outline="#fff3a6", width=3)
        header.create_line(88, 62, 93, 54, fill="#69d66f", width=4,
                           capstyle="round")
        header.create_text(116, 34, text="BananVoice", anchor="w",
                           fill=FG, font=(FONT, 29, "bold"))
        header.create_text(118, 72, text="Modulator głosu na żywo  🎙️🍌",
                           anchor="w", fill=MUTED, font=(FONT, 13))
        header.create_text(width - 92, 56, text="🎙️", fill=FG,
                           font=("Segoe UI Emoji", 25))

    header.bind("<Configure>", draw_header)

    # Przewijana treść pod nagłówkiem — nic nie ucina się na mniejszym ekranie.
    scroll_canvas = tk.Canvas(root, bg=BG, highlightthickness=0)
    scrollbar = ttk.Scrollbar(root, orient="vertical",
                              command=scroll_canvas.yview)
    scroll_canvas.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right", fill="y")
    scroll_canvas.pack(side="left", fill="both", expand=True)
    content = tk.Frame(scroll_canvas, bg=BG)
    content_window = scroll_canvas.create_window((0, 0), window=content,
                                                 anchor="nw")
    content.bind("<Configure>", lambda _e: scroll_canvas.configure(
        scrollregion=scroll_canvas.bbox("all")))
    scroll_canvas.bind("<Configure>", lambda e: scroll_canvas.itemconfigure(
        content_window, width=e.width))
    root.bind_all("<MouseWheel>", lambda e: scroll_canvas.yview_scroll(
        int(-e.delta / 120), "units"))

    # --- Status i poziom głosu ---------------------------------------------
    status_card = card(content, pady=(14, 12))
    status_canvas = tk.Canvas(status_card, height=48, bg=CARD,
                              highlightthickness=0)
    status_canvas.pack(fill="x", padx=12, pady=(10, 4))
    status_state = {"text": "WYŁĄCZONY — wybierz mikrofon i kliknij START",
                    "on": False}

    def draw_status():
        status_canvas.delete("all")
        width = max(200, status_canvas.winfo_width())
        fill = "#0d3d24" if status_state["on"] else "#451b2c"
        edge = GREEN if status_state["on"] else "#8a3550"
        rounded_rect(status_canvas, 1, 3, width - 1, 45, 21, fill=fill,
                     outline=edge, width=1)
        status_canvas.create_oval(18, 17, 32, 31,
                                  fill=GREEN if status_state["on"] else RED,
                                  outline="")
        status_canvas.create_text(44, 24, text=status_state["text"],
                                  anchor="w", fill=FG,
                                  font=(FONT, 12, "bold"))

    def set_status(text, on=False):
        status_state["text"] = text
        status_state["on"] = bool(on)
        draw_status()

    status_canvas.bind("<Configure>", lambda _e: draw_status())
    meter = tk.Canvas(status_card, height=22, bg=CARD,
                      highlightthickness=0)
    meter.pack(fill="x", padx=12, pady=(0, 10))
    meter_level = {"value": 0.0}

    def draw_meter():
        meter.delete("all")
        width = max(200, meter.winfo_width())
        rounded_rect(meter, 1, 5, width - 1, 17, 6, fill="#11163a",
                     outline="")
        fill_width = int((width - 4) * max(0.0, min(1.0,
                                                    meter_level["value"])))
        if fill_width > 8:
            color = GREEN if meter_level["value"] < 0.82 else ACCENT
            rounded_rect(meter, 2, 5, 2 + fill_width, 17, 6, fill=color,
                         outline="")

    meter.bind("<Configure>", lambda _e: draw_meter())

    def on_level(level):
        def draw():
            meter_level["value"] = level
            draw_meter()
        root.after(0, draw)

    def on_error(message):
        root.after(0, lambda: messagebox.showwarning(
            APP_NAME, "Błąd audio:\n" + message))

    engine.on_level = on_level
    engine.on_error = on_error

    # --- Urządzenia ----------------------------------------------------------
    dev_frame = card(content)
    tk.Label(dev_frame, text="🎙️  Mikrofon", bg=CARD, fg=FG,
             font=(FONT, 11, "bold")).grid(row=0, column=0, sticky="w",
                                           padx=14, pady=(12, 5))
    tk.Label(dev_frame, text="🔊  Wyjście", bg=CARD, fg=FG,
             font=(FONT, 11, "bold")).grid(row=1, column=0, sticky="w",
                                           padx=14, pady=5)
    input_box = ttk.Combobox(dev_frame, state="readonly", width=42,
                             style="Dark.TCombobox", font=(FONT, 11))
    output_box = ttk.Combobox(dev_frame, state="readonly", width=42,
                              style="Dark.TCombobox", font=(FONT, 11))
    input_box.grid(row=0, column=1, padx=14, pady=(12, 5), sticky="ew")
    output_box.grid(row=1, column=1, padx=14, pady=5, sticky="ew")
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
            set_status("Brak biblioteki audio — użyj gotowego exe")
        elif not inputs:
            set_status("Nie znaleziono mikrofonu — podłącz i odśwież")

    refresh_btn = RoundedButton(dev_frame, "↻  Odśwież urządzenia",
                                refresh_devices, font_size=10, height=38)
    refresh_btn.grid(row=2, column=1, padx=14, pady=(4, 12), sticky="e")
    refresh_btn.configure(width=210)

    # --- Głosy ---------------------------------------------------------------
    tk.Label(content, text="Wybierz głos", bg=BG, fg=FG,
             font=(FONT, 15, "bold")).pack(anchor="w", padx=20)
    tk.Label(content, text="Kliknij duży przycisk — zmiana jest płynna.",
             bg=BG, fg=MUTED, font=(FONT, 10)).pack(anchor="w", padx=20,
                                                     pady=(1, 7))
    effect_var = tk.StringVar(value="normalny")
    effect_frame = tk.Frame(content, bg=BG)
    effect_frame.pack(fill="x", padx=20, pady=(0, 12))
    effect_buttons = {}

    def choose_effect(key):
        effect_var.set(key)
        engine.effect.set_effect(key)
        for name, btn in effect_buttons.items():
            btn.set_selected(name == key)

    for i, (key, label) in enumerate(EFFECTS):
        btn = RoundedButton(effect_frame, label,
                            lambda k=key: choose_effect(k),
                            font_size=13, height=58)
        btn.grid(row=i // 3, column=i % 3, padx=4, pady=4, sticky="ew")
        effect_buttons[key] = btn
    for col in range(3):
        effect_frame.columnconfigure(col, weight=1, uniform="voices")
    choose_effect("normalny")

    # --- Suwaki --------------------------------------------------------------
    slider_card = card(content)
    pitch_var = tk.DoubleVar(value=0.0)
    echo_var = tk.DoubleVar(value=0.35)
    pitch_label = tk.Label(slider_card, text="Wysokość głosu: +0 półtonów",
                           bg=CARD, fg=FG, font=(FONT, 11, "bold"))
    pitch_label.pack(anchor="w", padx=16, pady=(12, 0))
    echo_label = tk.Label(slider_card, text="Echo: 35%", bg=CARD, fg=FG,
                          font=(FONT, 11, "bold"))

    def on_pitch():
        engine.effect.set_pitch_semitones(pitch_var.get())
        pitch_label.configure(
            text=f"🎚️  Wysokość głosu: {pitch_var.get():+.0f} półtonów")

    def on_echo():
        engine.effect.set_echo_amount(echo_var.get())
        echo_label.configure(text=f"🔁  Echo: {int(echo_var.get() * 100)}%")

    pitch_slider = PrettySlider(slider_card, pitch_var, -12, 12, on_pitch,
                                "niżej  −12", "+12  wyżej")
    pitch_slider.pack(fill="x", padx=10)
    echo_label.pack(anchor="w", padx=16, pady=(2, 0))
    echo_slider = PrettySlider(slider_card, echo_var, 0, 0.85, on_echo,
                               "bez echa", "dużo echa")
    echo_slider.pack(fill="x", padx=10, pady=(0, 8))

    # --- START / nagrywanie --------------------------------------------------
    buttons = tk.Frame(content, bg=BG)
    buttons.pack(fill="x", padx=20, pady=(0, 12))
    start_btn = RoundedButton(buttons, "▶   START", lambda: None,
                              fill=GREEN, hover="#54ef9f", fg=GREEN_DARK,
                              font_size=18, height=66, outline=ACCENT)
    record_btn = RoundedButton(buttons, "●  Nagrywaj WAV", lambda: None,
                               font_size=12, height=66)
    start_btn.pack(side="left", expand=True, fill="x", padx=(0, 6))
    record_btn.pack(side="left", expand=True, fill="x", padx=(6, 0))
    test_row = tk.Frame(content, bg=BG)
    test_row.pack(fill="x", padx=20, pady=(0, 12))
    test_btn = RoundedButton(test_row, "🎧  TESTUJ GŁOS — mów, a usłyszysz siebie",
                             lambda: None, fill=ACCENT, hover="#ffe45c",
                             fg="#3a2d00", font_size=13, height=58)
    test_btn.pack(fill="x")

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
            start_btn.set_text("▶   START")
            start_btn.set_colors(GREEN, GREEN_DARK, "#54ef9f")
            set_status("WYŁĄCZONY")
            meter_level["value"] = 0.0
            draw_meter()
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
        try:
            engine.start(input_dev, output_dev)
        except Exception as exc:
            messagebox.showerror(
                APP_NAME,
                "Nie udało się uruchomić audio:\n" + str(exc) +
                "\n\nSpróbuj innego mikrofonu/wyjścia. Jeśli wyjściem jest "
                "CABLE Input, upewnij się, że VB-CABLE jest zainstalowany "
                "i zrestartuj komputer po instalacji.")
            return
        start_btn.set_text("■   STOP")
        start_btn.set_colors(RED, "#ffffff", "#ff7b8b")
        out_name = output_box.get()
        if "CABLE" in out_name.upper():
            set_status("WŁĄCZONY — głos idzie do wirtualnego kabla", on=True)
        else:
            set_status("WŁĄCZONY — mów do mikrofonu 🎙️", on=True)

    def toggle_test():
        if engine.running:
            messagebox.showwarning(
                APP_NAME, "Najpierw kliknij STOP, potem TESTUJ GŁOS.")
            return
        input_dev = selected_device(input_box, inputs)
        output_dev = selected_device(output_box, outputs)
        if input_dev is None or output_dev is None:
            messagebox.showwarning(
                APP_NAME, "Wybierz mikrofon i wyjście (słuchawki).")
            return
        test_btn.set_text("🎙️  Mów teraz…")
        set_status("🎙️ TEST: mów do mikrofonu przez kilka sekund", on=True)

        def work():
            try:
                engine.test_voice(
                    input_dev, output_dev,
                    on_status=lambda text: root.after(
                        0, lambda: set_status(text, on=True)))
            except Exception as exc:
                root.after(0, lambda: messagebox.showerror(
                    APP_NAME, "Test głosu nie zadziałał:\n" + str(exc)))
                root.after(0, lambda: set_status("WYŁĄCZONY"))
            finally:
                root.after(0, lambda: test_btn.set_text(
                    "🎧  TESTUJ GŁOS — mów, a usłyszysz siebie"))

        threading.Thread(target=work, daemon=True).start()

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
            record_btn.set_text("●  Nagrywaj WAV")
            record_btn.set_colors(BUTTON, FG, BUTTON_HOVER)
            messagebox.showinfo(
                APP_NAME, f"Zapisano nagranie ({seconds:.1f} s):\n{path}")
            return
        if not engine.running:
            messagebox.showwarning(
                APP_NAME, "Najpierw kliknij START, potem nagrywaj.")
            return
        engine.start_recording()
        record_btn.set_text("■  Zatrzymaj nagrywanie")
        record_btn.set_colors(RED, "#ffffff", "#ff7b8b")

    start_btn.command = toggle_start
    record_btn.command = toggle_record
    test_btn.command = toggle_test

    # --- Instrukcja Discord / gry --------------------------------------------
    info_frame = card(content, pady=(0, 14))
    tk.Label(info_frame, text="🎧  Discord i gry — VB-CABLE", bg=CARD,
             fg=ACCENT, font=(FONT, 11, "bold")).pack(anchor="w", padx=14,
                                                      pady=(10, 3))
    info = (
        "1. Zainstaluj darmowy VB-CABLE i zrestartuj komputer.\n"
        "2. W BananVoice jako Wyjście wybierz „CABLE Input” i kliknij START.\n"
        "3. W Discordzie jako mikrofon wybierz „CABLE Output”.\n"
        "Używaj słuchawek, żeby nie było sprzężenia."
    )
    tk.Label(info_frame, text=info, bg=CARD, fg="#e8eaff", justify="left",
             font=(FONT, 10), wraplength=560).pack(anchor="w", padx=14)
    cable_btn = RoundedButton(
        info_frame, "Pobierz VB-CABLE  ↗",
        lambda: webbrowser.open("https://vb-audio.com/Cable/"),
        font_size=10, height=38)
    cable_btn.pack(anchor="e", padx=14, pady=(7, 12))
    cable_btn.configure(width=220)

    def on_close():
        engine.stop()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    refresh_devices()
    on_pitch()
    on_echo()
    root.after(50, lambda: (draw_header(), draw_status(), draw_meter(),
                            pitch_slider.refresh(), echo_slider.refresh()))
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

    # TEST GŁOSU: nagranie przetworzone wybranym głosem + ogon echa.
    assert 1.0 <= TEST_DELAY <= 2.0
    assert TEST_SECONDS >= 3.0
    tested = process_test_voice(voice, "hacker", 0.0, 0.4, sr)
    assert len(tested) == len(voice) + sr // 2
    assert np.all(np.isfinite(tested))
    assert float(np.max(np.abs(tested))) <= 1.0
    assert float(np.mean(np.abs(tested[:sr] - voice))) > 0.05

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
