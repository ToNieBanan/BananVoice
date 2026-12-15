#!/usr/bin/env python3
"""BananVoice — modulator głosu na żywo (Windows exe).

Wybierasz mikrofon i głos, klikasz START i mówisz, a zmieniony głos
wychodzi wybranym głosem: hacker, dziecko, bardzo niski, wysoki,
robot, demon, wiewiórka, radio, kosmita albo normalny. Echo ustawiasz
suwakiem.

Do Discorda i gier potrzebny jest wirtualny kabel VB-CABLE. Jeśli go
brakuje, przycisk „ZAINSTALUJ WSZYSTKO” pobiera oficjalną paczkę
VB-CABLE ze strony vb-audio.com, wypakowuje ją do folderu tymczasowego
i uruchamia instalator jako administrator. Sterownik nie jest dołączony
do repozytorium. Po instalacji trzeba uruchomić komputer ponownie;
BananVoice zapisuje znacznik, a po restarcie sam wykrywa „CABLE Input”,
ustawia je jako jedyne wyjście na żywo i przypomina o „CABLE Output”
w Discordzie. Bez kabla START jest blokowany, bo inaczej Discord dalej
słyszałby normalny mikrofon.

Uruchomienie:  python bananvoice.py
Self-test DSP: python bananvoice.py --self-test   (bez mikrofonu)
"""
import copy
import ctypes
import datetime
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import wave
import zipfile

import numpy as np

APP_NAME = "BananVoice"
SAMPLE_RATE = 44100
BLOCK = 512  # mały blok = płynnie, bez zacinania
TEST_SECONDS = 4.0  # ile sekund nagrywa TEST GŁOSU
TEST_DELAY = 1.5    # pauza przed odtworzeniem testu (1-2 s)
VB_CABLE_URL = "https://vb-audio.com/Cable/"
# Oficjalna paczka sterownika. Celowo NIE dołączamy jej do repozytorium
# ani do exe — kreator zawsze pobiera ją prosto z vb-audio.com.
VB_CABLE_DOWNLOAD_URL = (
    "https://download.vb-audio.com/Download_CABLE/"
    "VBCABLE_Driver_Pack45.zip")
VB_CABLE_ZIP_NAME = "VBCABLE_Driver_Pack45.zip"
VB_CABLE_SETUP_NAME = "VBCABLE_Setup_x64.exe"
INSTALL_PENDING_STAGES = (
    "pobieranie", "instalator_uruchomiony", "oczekuje_restartu")
DISCORD_SETUP_TEXT = (
    "1. Jeśli brakuje kabla, kliknij „ZAINSTALUJ WSZYSTKO”. BananVoice "
    "pobierze oficjalny VB-CABLE z vb-audio.com i uruchomi instalator "
    "jako administrator. W instalatorze kliknij „Install Driver”, "
    "a potem uruchom komputer ponownie.\n"
    "2. Po restarcie otwórz BananVoice. Sam wykryje kabel i przy START "
    "ustawi Wyjście = CABLE Input.\n"
    "3. W Discordzie otwórz: Ustawienia użytkownika → Głos i wideo → "
    "Urządzenie wejściowe (mikrofon) i wybierz CABLE Output.\n"
    "4. Nie wybieraj w Discordzie mikrofonu Realtek — wtedy kolega "
    "usłyszy Twój normalny głos.\n"
    "5. Jeśli efekt jest słaby albo znika, wyłącz w Discordzie "
    "redukcję szumów Krisp oraz anulowanie echa.\n"
    "6. W BananVoice kliknij START. Zmieniony głos idzie tylko do "
    "kabla, więc nie słyszysz siebie na głośnikach."
)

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


def log_path():
    """Plik logu obok exe (albo obok skryptu), z bezpiecznym fallbackiem."""
    override = os.environ.get("BANANVOICE_LOG")
    if override:
        return override
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(os.path.dirname(os.path.abspath(sys.executable)))
    candidates.append(os.path.dirname(os.path.abspath(__file__)))
    candidates.append(os.getcwd())
    candidates.append(tempfile.gettempdir())
    for folder in candidates:
        try:
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, "bananvoice-log.txt")
            with open(path, "a", encoding="utf-8"):
                pass
            return path
        except Exception:
            continue
    return os.path.join(tempfile.gettempdir(), "bananvoice-log.txt")


def log_error(context, exc=None, details=None):
    """Dopisuje błąd i szczegóły do logu; zwraca ścieżkę logu."""
    path = log_path()
    try:
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        lines = [f"\n[{stamp}] {context}"]
        if details:
            lines.append(str(details))
        if exc is not None:
            lines.append("".join(traceback.format_exception(
                type(exc), exc, exc.__traceback__)).rstrip())
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
    except Exception:
        pass
    return path


def friendly_audio_error(exc, action="uruchomić audio"):
    """Tłumaczy typowe błędy PortAudio/Windows na zrozumiały polski."""
    raw = str(exc).strip() or exc.__class__.__name__
    low = raw.lower()
    hints = []
    if any(word in low for word in (
            "permission", "access denied", "unauthorized", "privacy")):
        hints.append(
            "Windows mógł zablokować mikrofon. Sprawdź: Ustawienia → "
            "Prywatność i zabezpieczenia → Mikrofon → zezwól aplikacjom "
            "na dostęp do mikrofonu.")
    if any(word in low for word in (
            "busy", "in use", "already", "exclusive", "unanticipated host")):
        hints.append(
            "Mikrofon albo wyjście może być zajęte przez inną aplikację "
            "(Discord, grę, przeglądarkę). Zamknij ją albo wybierz inne "
            "urządzenie i spróbuj ponownie.")
    if any(word in low for word in (
            "invalid device", "no device", "device unavailable",
            "not found", "disconnected")):
        hints.append(
            "Urządzenie mogło zniknąć albo zostać odłączone. Kliknij "
            "„Odśwież urządzenia”, wybierz mikrofon i wyjście jeszcze raz.")
    if any(word in low for word in (
            "sample rate", "samplerate", "invalid sample", "channels",
            "format", "painvalid")):
        hints.append(
            "Urządzenie nie przyjęło próbowanych częstotliwości, kanałów "
            "ani formatów. Spróbuj innego mikrofonu/wyjścia albo ustaw "
            "w Windows format 48000 Hz.")
    if not hints:
        hints.append(
            "Spróbuj innego mikrofonu/wyjścia, odłącz i podłącz słuchawki, "
            "zamknij Discord/grę używającą mikrofonu i kliknij jeszcze raz.")
    return (f"Nie udało się {action}.\n\n" + "\n".join(hints) +
            f"\n\nSzczegóły techniczne: {raw}\n"
            f"Log zapisano w pliku:\n{log_path()}")


class AudioStartError(RuntimeError):
    """Błąd audio z gotowym polskim komunikatem dla użytkownika."""


class CableInstallError(RuntimeError):
    """Błąd kreatora VB-CABLE z gotowym polskim komunikatem."""


# --------------------------------------------------------------------------
# Kreator VB-CABLE: pobranie z oficjalnej strony, instalator jako
# administrator, znacznik restartu i wykrycie kabla po restarcie.
# Sterownik nie jest częścią repozytorium ani exe.
# --------------------------------------------------------------------------
def app_state_path():
    """Plik znacznika instalacji w danych aplikacji użytkownika."""
    override = os.environ.get("BANANVOICE_STATE")
    if override:
        return override
    base = (os.environ.get("LOCALAPPDATA")
            or os.environ.get("APPDATA"))
    if base:
        return os.path.join(base, APP_NAME, "vb-cable-install.json")
    return os.path.join(os.path.expanduser("~"), ".bananvoice",
                        "vb-cable-install.json")


def read_install_marker(path=None):
    """Czyta znacznik instalacji; brak/uszkodzony plik daje pusty słownik."""
    path = path or app_state_path()
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def write_install_marker(stage, path=None, details=None):
    """Zapisuje etap instalacji atomowo, żeby przetrwał restart komputera."""
    path = path or app_state_path()
    data = {
        "stage": stage,
        "updated_at": datetime.datetime.now().astimezone().isoformat(
            timespec="seconds"),
    }
    if details:
        data["details"] = details
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)
    return data


def install_wizard_action(cable_present, marker):
    """Co ma zrobić kreator przy starcie aplikacji?

    Zwraca: „gotowe” (kabel pojawił się po restarcie), „ponow”
    (instalacja była zaczęta, ale kabla dalej nie ma), „zapytaj”
    (pierwsze uruchomienie bez kabla) albo „nic”.
    """
    stage = str((marker or {}).get("stage") or "")
    if cable_present:
        return "gotowe" if stage in INSTALL_PENDING_STAGES else "nic"
    if stage == "pominieto":
        return "nic"
    if stage in INSTALL_PENDING_STAGES:
        return "ponow"
    return "zapytaj"


def _is_official_vb_cable_url(url):
    parsed = urllib.parse.urlparse(url)
    return (parsed.scheme == "https"
            and parsed.hostname in ("vb-audio.com", "www.vb-audio.com",
                                    "download.vb-audio.com")
            and parsed.path.endswith("/" + VB_CABLE_ZIP_NAME))


def download_vb_cable(destination_dir, on_progress=None, opener=None,
                      url=VB_CABLE_DOWNLOAD_URL):
    """Pobiera oficjalną paczkę VB-CABLE i raportuje postęp.

    on_progress(pobrane_bajty, calkowite_bajty_albo_None, procent_albo_None)
    """
    if not _is_official_vb_cable_url(url):
        raise CableInstallError(
            "Nie pobieram VB-CABLE z nieoficjalnego adresu.\n"
            "Kreator może pobierać sterownik tylko z vb-audio.com.")
    os.makedirs(destination_dir, exist_ok=True)
    final_path = os.path.join(destination_dir, VB_CABLE_ZIP_NAME)
    part_path = final_path + ".part"
    request = urllib.request.Request(
        url, headers={"User-Agent": "BananVoice/1.0 (+https://vb-audio.com/Cable/)"})
    open_url = opener or (lambda req: urllib.request.urlopen(req, timeout=30))
    downloaded = 0
    try:
        with open_url(request) as response:
            headers = getattr(response, "headers", None)
            total = None
            if headers is not None:
                try:
                    total = int(headers.get("Content-Length") or 0) or None
                except (TypeError, ValueError):
                    total = None
            with open(part_path, "wb") as handle:
                while True:
                    chunk = response.read(64 * 1024)
                    if not chunk:
                        break
                    handle.write(chunk)
                    downloaded += len(chunk)
                    if on_progress is not None:
                        percent = (min(100.0, downloaded * 100.0 / total)
                                   if total else None)
                        on_progress(downloaded, total, percent)
        if total and downloaded != total:
            raise CableInstallError(
                "Pobieranie VB-CABLE urwało się w połowie "
                f"({downloaded} z {total} bajtów).\n"
                "Sprawdź internet i kliknij „ZAINSTALUJ WSZYSTKO” "
                "jeszcze raz.")
        if not zipfile.is_zipfile(part_path):
            raise CableInstallError(
                "Pobrany plik VB-CABLE nie jest poprawną paczką ZIP.\n"
                "Może strona vb-audio.com chwilowo nie działa. "
                "Spróbuj ponownie za chwilę.")
        with zipfile.ZipFile(part_path) as archive:
            names = [os.path.basename(name).casefold()
                     for name in archive.namelist()]
        if VB_CABLE_SETUP_NAME.casefold() not in names:
            raise CableInstallError(
                "W pobranej paczce VB-CABLE brakuje instalatora "
                f"{VB_CABLE_SETUP_NAME}.\n"
                "Nie uruchamiam nieznanych plików. Spróbuj pobrać "
                "jeszcze raz z oficjalnej strony vb-audio.com.")
        os.replace(part_path, final_path)
    except CableInstallError:
        try:
            os.remove(part_path)
        except OSError:
            pass
        raise
    except urllib.error.HTTPError as exc:
        raise CableInstallError(
            "Nie udało się pobrać VB-CABLE z vb-audio.com "
            f"(serwer odpowiedział błędem {exc.code}).\n"
            "Sprawdź internet i spróbuj ponownie za chwilę.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise CableInstallError(
            "Nie udało się pobrać VB-CABLE z vb-audio.com.\n"
            "Sprawdź, czy komputer ma internet, i kliknij "
            "„ZAINSTALUJ WSZYSTKO” jeszcze raz.\n\n"
            f"Szczegóły techniczne: {exc}") from exc
    if on_progress is not None:
        on_progress(downloaded, total or downloaded, 100.0)
    return final_path


def extract_vb_cable(zip_path, destination_dir):
    """Wypakowuje paczkę bezpiecznie i zwraca ścieżkę instalatora x64."""
    os.makedirs(destination_dir, exist_ok=True)
    destination = os.path.abspath(destination_dir)
    setup_path = None
    try:
        with zipfile.ZipFile(zip_path) as archive:
            for member in archive.infolist():
                target = os.path.abspath(
                    os.path.join(destination, member.filename))
                if os.path.commonpath([destination, target]) != destination:
                    raise CableInstallError(
                        "Paczka VB-CABLE zawiera niebezpieczną ścieżkę "
                        "pliku, więc jej nie wypakowuję.\n"
                        "Pobierz ją jeszcze raz z vb-audio.com.")
                archive.extract(member, destination)
                if os.path.basename(member.filename).casefold() == \
                        VB_CABLE_SETUP_NAME.casefold():
                    setup_path = target
    except CableInstallError:
        raise
    except (zipfile.BadZipFile, OSError) as exc:
        raise CableInstallError(
            "Nie udało się wypakować paczki VB-CABLE.\n"
            "Pobierz ją jeszcze raz przyciskiem „ZAINSTALUJ WSZYSTKO”.\n\n"
            f"Szczegóły techniczne: {exc}") from exc
    if not setup_path or not os.path.isfile(setup_path):
        raise CableInstallError(
            "Po wypakowaniu VB-CABLE brakuje instalatora "
            f"{VB_CABLE_SETUP_NAME}.\n"
            "Nie uruchamiam innych plików z paczki.")
    return setup_path


def launch_setup_as_admin(setup_path, shell_execute=None, wait=True):
    """Uruchamia instalator VB-CABLE jako administrator (okno UAC).

    Domyślnie czeka, aż okno instalatora zostanie zamknięte, żeby
    BananVoice mógł dopiero potem kazać uruchomić komputer ponownie.
    """
    if not os.path.isfile(setup_path):
        raise CableInstallError(
            "Nie znaleziono instalatora VB-CABLE:\n" + str(setup_path))
    if shell_execute is not None:
        result = shell_execute(setup_path)
        if isinstance(result, dict):
            return result
        if result is True:
            return {"exit_code": 0}
        if isinstance(result, int) and result > 32:
            return {"exit_code": 0}
        raise CableInstallError(
            "Windows nie uruchomił instalatora VB-CABLE jako "
            "administrator. Najczęściej znaczy to, że w oknie UAC "
            "kliknięto „Nie”.\n"
            "Kliknij „ZAINSTALUJ WSZYSTKO” jeszcze raz i w oknie "
            "Windows wybierz „Tak”.")
    if os.name != "nt":
        raise CableInstallError(
            "Instalator VB-CABLE działa tylko w Windows.\n"
            "Na tym komputerze nie mogę go uruchomić jako administrator.")

    from ctypes import wintypes

    class ShellExecuteInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("fMask", ctypes.c_ulong),
            ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR),
            ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD),
            ("hIconOrMonitor", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        ]

    info = ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
    info.hwnd = None
    info.lpVerb = "runas"    # uruchom jako administrator (UAC)
    info.lpFile = os.path.abspath(setup_path)
    info.lpParameters = None
    info.lpDirectory = os.path.dirname(os.path.abspath(setup_path))
    info.nShow = 1           # SW_SHOWNORMAL
    shell32 = ctypes.windll.shell32
    kernel32 = ctypes.windll.kernel32
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        error_code = kernel32.GetLastError()
        if error_code == 1223:  # ERROR_CANCELLED — odmowa w UAC
            raise CableInstallError(
                "Anulowano zgodę administratora w oknie Windows (UAC), "
                "więc VB-CABLE się nie zainstalował.\n"
                "Kliknij „ZAINSTALUJ WSZYSTKO” jeszcze raz i w oknie "
                "Windows wybierz „Tak”.")
        raise CableInstallError(
            "Windows nie uruchomił instalatora VB-CABLE jako "
            f"administrator (błąd {error_code}).\n"
            "Spróbuj jeszcze raz. Jeśli błąd wraca, pobierz VB-CABLE "
            "ręcznie ze strony vb-audio.com/Cable i uruchom "
            f"{VB_CABLE_SETUP_NAME} jako administrator.")
    exit_code = None
    if info.hProcess:
        try:
            if wait:
                kernel32.WaitForSingleObject(info.hProcess, 0xFFFFFFFF)
                code = wintypes.DWORD()
                if kernel32.GetExitCodeProcess(
                        info.hProcess, ctypes.byref(code)):
                    exit_code = int(code.value)
        finally:
            kernel32.CloseHandle(info.hProcess)
    return {"exit_code": exit_code}


def build_restart_command():
    """Polecenie restartu Windows po instalacji sterownika."""
    return ["shutdown.exe", "/r", "/t", "5", "/c",
            "BananVoice: restart po instalacji VB-CABLE"]


def restart_windows(runner=None):
    """Uruchamia komputer ponownie — tylko po zgodzie użytkownika w GUI."""
    if runner is not None:
        return runner(build_restart_command())
    if os.name != "nt":
        raise CableInstallError(
            "Automatyczny restart działa tylko w Windows. "
            "Uruchom komputer ponownie ręcznie.")
    return subprocess.Popen(build_restart_command(), shell=False)


def run_vb_cable_installer(on_status=None, on_progress=None, opener=None,
                           shell_execute=None, marker_path=None,
                           base_dir=None):
    """Cały kreator: pobierz -> wypakuj -> instalator admin -> restart.

    Zwraca słownik z etapem „oczekuje_restartu”. GUI po powrocie pyta,
    czy w instalatorze kliknięto „Install Driver”, i każe zrestartować.
    """
    def status(text):
        if on_status is not None:
            on_status(text)

    work_dir = tempfile.mkdtemp(prefix="bananvoice-vbcable-", dir=base_dir)
    try:
        write_install_marker("pobieranie", marker_path,
                             {"folder": work_dir})
        status("⬇ Pobieram oficjalny VB-CABLE z vb-audio.com…")
        zip_path = download_vb_cable(work_dir, on_progress=on_progress,
                                     opener=opener)
        status("📦 Wypakowuję VB-CABLE…")
        setup_path = extract_vb_cable(
            zip_path, os.path.join(work_dir, "wypakowane"))
        write_install_marker(
            "instalator_uruchomiony", marker_path,
            {"folder": work_dir, "instalator": setup_path})
        status("🛡️ Uruchamiam instalator jako administrator — "
               "w oknie Windows kliknij „Tak”, a w instalatorze "
               "„Install Driver”.")
        result = launch_setup_as_admin(setup_path,
                                       shell_execute=shell_execute,
                                       wait=True)
        write_install_marker(
            "oczekuje_restartu", marker_path,
            {"folder": work_dir, "instalator": setup_path,
             "kod_wyjscia_instalatora": result.get("exit_code")})
        status("🔄 VB-CABLE zainstalowany — uruchom komputer ponownie, "
               "potem otwórz BananVoice.")
        log_error("Kreator VB-CABLE: instalator zakończony, czeka restart",
                  details=f"Folder: {work_dir}\nInstalator: {setup_path}\n"
                          f"Wynik: {result}")
        return {"stage": "oczekuje_restartu", "folder": work_dir,
                "zip": zip_path, "setup": setup_path, "result": result}
    except CableInstallError as exc:
        try:
            write_install_marker("blad", marker_path,
                                 {"folder": work_dir, "blad": str(exc)})
        except Exception:
            pass
        log_error("Kreator VB-CABLE nie zadziałał", exc,
                  details=f"Folder roboczy: {work_dir}")
        raise
    except Exception as exc:
        message = (
            "Kreator VB-CABLE zatrzymał się z nieoczekiwanym błędem.\n"
            "Spróbuj jeszcze raz. Jeśli błąd wraca, zainstaluj VB-CABLE "
            "ręcznie ze strony vb-audio.com/Cable i uruchom komputer "
            f"ponownie.\n\nSzczegóły techniczne: {exc}\n"
            f"Log zapisano w pliku:\n{log_path()}")
        try:
            write_install_marker("blad", marker_path,
                                 {"folder": work_dir, "blad": message})
        except Exception:
            pass
        log_error("Kreator VB-CABLE: nieoczekiwany błąd", exc)
        raise CableInstallError(message) from exc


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
    except Exception as exc:
        log_error("Nie udało się załadować biblioteki sounddevice", exc)
        return None


def _device_info(sd, device):
    """Informacje o urządzeniu albo pusty słownik (None = domyślne)."""
    if sd is None:
        return {}
    try:
        if device is None:
            return {}
        info = sd.query_devices(device)
        return dict(info) if isinstance(info, dict) else {}
    except Exception:
        return {}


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
            # Dopisz host API, bo Windows pokazuje ten sam Realtek kilka razy
            # (MME / DirectSound / WASAPI) i tylko część wariantów działa.
            try:
                host = sd.query_hostapis(int(dev.get("hostapi", -1)))
                host_name = str(host.get("name", "")).strip()
            except Exception:
                host_name = ""
            label = f"{name} [{host_name}]" if host_name else name
            if int(dev.get("max_input_channels", 0)) > 0:
                inputs.append((i, label))
            if int(dev.get("max_output_channels", 0)) > 0:
                outputs.append((i, label))
    except Exception as exc:
        log_error("Nie udało się pobrać listy urządzeń audio", exc)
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
        values = []
        for value in (default[0], default[1]):
            value = int(value)
            values.append(value if value >= 0 else None)
        return values[0], values[1]
    except Exception as exc:
        log_error("Nie udało się ustalić domyślnych urządzeń audio", exc)
        return None, None


def _normalized_device_name(name):
    """Nazwa urządzenia do porównań, bez znaczenia wielkości liter."""
    return " ".join(str(name or "").lower().replace("_", " ").split())


def is_cable_input_name(name):
    """Czy to wyjście VB-CABLE, na które BananVoice ma wysyłać głos?"""
    normalized = _normalized_device_name(name)
    return any(marker in normalized for marker in (
        "cable input", "cable-a input", "cable-b input",
        "cable-c input", "cable-d input"))


def is_cable_output_name(name):
    """Czy to wirtualny mikrofon VB-CABLE (nieprawdziwy mikrofon)?"""
    normalized = _normalized_device_name(name)
    return any(marker in normalized for marker in (
        "cable output", "cable-a output", "cable-b output",
        "cable-c output", "cable-d output"))


def is_speaker_output_name(name):
    """Czy wyjście wygląda na głośniki/słuchawki, a nie wirtualny kabel?"""
    if is_cable_input_name(name):
        return False
    normalized = _normalized_device_name(name)
    return any(marker in normalized for marker in (
        "speaker", "speakers", "headphone", "headphones", "głośnik",
        "glosnik", "słuchawk", "sluchawk", "realtek", "hdmi",
        "display audio", "monitor audio"))


def _cable_input_score(name):
    """Kolejność prób CABLE Input: dokładna nazwa i stabilny host API."""
    normalized = _normalized_device_name(name)
    if normalized.startswith("cable input"):
        variant = 0
    elif "cable input" in normalized:
        variant = 1
    else:
        variant = 2  # CABLE-A/B/C/D Input
    if "wasapi" in normalized:
        host = 0
    elif "directsound" in normalized:
        host = 1
    elif "mme" in normalized:
        host = 2
    elif "wdm-ks" in normalized:
        host = 3
    else:
        host = 4
    return variant, host, normalized


def cable_input_candidates(outputs):
    """Wszystkie warianty CABLE Input z listy wyjść, najlepszy pierwszy."""
    candidates = [(dev_id, name) for dev_id, name in (outputs or [])
                  if is_cable_input_name(name)]
    return sorted(candidates, key=lambda item: _cable_input_score(item[1]))


def find_cable_input(outputs):
    """Najlepsze CABLE Input albo None, gdy VB-CABLE nie jest zainstalowany."""
    candidates = cable_input_candidates(outputs)
    return candidates[0] if candidates else None


def choose_test_output(outputs, default_id=None):
    """Wyjście tylko do TESTU GŁOSU: słuchawki/głośniki, nigdy kabel.

    Na żywo głos idzie wyłącznie do CABLE Input. Test jest jedynym
    miejscem, w którym Mateusz ma usłyszeć siebie po pauzie, więc
    odtwarzamy go na prawdziwym wyjściu, a nie do Discorda.
    """
    real_outputs = [(dev_id, name) for dev_id, name in (outputs or [])
                    if not is_cable_input_name(name)]
    if not real_outputs:
        return None
    for dev_id, name in real_outputs:
        if dev_id == default_id:
            return dev_id, name
    for marker in ("headphone", "słuchawk", "sluchawk", "speaker",
                   "głośnik", "glosnik"):
        for dev_id, name in real_outputs:
            if marker in _normalized_device_name(name):
                return dev_id, name
    return real_outputs[0]


def discord_routing_status(outputs, selected_name=""):
    """Krótki status routingu pokazywany zawsze w GUI."""
    if find_cable_input(outputs) is None:
        return "BRAK KABLA — zainstaluj VB-CABLE"
    if selected_name and not is_cable_input_name(selected_name):
        if is_speaker_output_name(selected_name):
            return ("WYJŚCIE NA DISCORD: CABLE Input "
                    "(START przełączy z głośników)")
        return "WYJŚCIE NA DISCORD: CABLE Input (START ustawi sam)"
    return "WYJŚCIE NA DISCORD: CABLE Input"


def candidate_sample_rates(sd, input_device, output_device):
    """Częstotliwości do prób: domyślne urządzeń, potem typowe Windows."""
    rates = []
    for device in (input_device, output_device):
        rate = _device_info(sd, device).get("default_samplerate")
        try:
            if rate:
                rates.append(int(round(float(rate))))
        except Exception:
            pass
    rates.extend([48000, 44100, 32000, 22050, 16000])
    unique = []
    for rate in rates:
        if rate > 0 and rate not in unique:
            unique.append(rate)
    return unique


def candidate_channels(sd, input_device, output_device):
    """Pary kanałów (wejście, wyjście) od najprostszej do zapasowych."""
    in_info = _device_info(sd, input_device)
    out_info = _device_info(sd, output_device)
    max_in = int(in_info.get("max_input_channels", 2) or 2)
    max_out = int(out_info.get("max_output_channels", 2) or 2)
    pairs = [(1, 1), (1, 2), (2, 2), (2, 1)]
    result = [(i, o) for i, o in pairs if i <= max_in and o <= max_out]
    return result or [(max(1, min(2, max_in)), max(1, min(2, max_out)))]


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


def _to_mono_float(block):
    """Dowolny blok wejściowy (mono/stereo, float/int) -> mono float32."""
    data = np.asarray(block)
    if data.dtype == np.int16:
        data = data.astype(np.float32) / 32768.0
    elif data.dtype == np.int32:
        data = data.astype(np.float32) / 2147483648.0
    else:
        data = data.astype(np.float32)
    if data.ndim == 1:
        return data.reshape(-1)
    if data.shape[1] == 1:
        return data[:, 0]
    return np.mean(data, axis=1).astype(np.float32)


def _resample(samples, from_rate, to_rate):
    """Proste przesamplowanie liniowe do odtwarzania testu."""
    data = np.asarray(samples, dtype=np.float32).reshape(-1)
    if int(from_rate) == int(to_rate) or len(data) == 0:
        return data
    new_len = max(1, int(round(len(data) * float(to_rate) / from_rate)))
    positions = np.linspace(0, len(data) - 1, new_len)
    return np.interp(positions, np.arange(len(data)), data).astype(
        np.float32)


def _fill_output(outdata, processed):
    """Wpisuje mono do wyjścia 1/2-kanałowego, float albo int16."""
    frames = outdata.shape[0]
    data = np.asarray(processed, dtype=np.float32).reshape(-1)
    if len(data) < frames:
        data = np.pad(data, (0, frames - len(data)))
    data = np.clip(data[:frames], -1.0, 1.0)
    if outdata.dtype == np.int16:
        values = (data * 32767.0).astype(np.int16)
    elif outdata.dtype == np.int32:
        values = (data * 2147483647.0).astype(np.int32)
    else:
        values = data
    for channel in range(outdata.shape[1]):
        outdata[:, channel] = values


# --------------------------------------------------------------------------
# Silnik audio na żywo
# --------------------------------------------------------------------------
class AudioEngine:
    """Strumień mikrofon -> efekt -> wyjście (+ nagrywanie).

    Realtek i inne karty Windows często odrzucają sztywne 44100 Hz
    albo parę kanałów (1, 2). Dlatego START próbuje po kolei:
    domyślne częstotliwości urządzeń, 48000, 44100, 32000, 22050,
    16000 Hz, różne kanały i formaty float32/int16, a na końcu
    urządzenia domyślne Windows (None), gdy wybrane zniknęło.
    """

    def __init__(self, on_level=None, on_error=None):
        self.effect = VoiceEffect()
        self.on_level = on_level
        self.on_error = on_error
        self.stream = None
        self.running = False
        self.recording = False
        self._recorded = []
        self.sample_rate = SAMPLE_RATE
        self.last_attempts = []
        self.active_input_device = None
        self.active_output_device = None
        self.active_output_name = ""

    @staticmethod
    def _notify(on_status, text):
        """Status GUI nigdy nie może ubić wątku audio/START."""
        if on_status is None:
            return
        try:
            on_status(text)
        except Exception as exc:
            log_error("Nie udało się odświeżyć statusu GUI", exc)

    def _set_sample_rate(self, sample_rate):
        sample_rate = int(sample_rate)
        if sample_rate == self.sample_rate and \
                self.effect.sr == sample_rate:
            return
        old = self.effect
        self.effect = VoiceEffect(sample_rate)
        self.effect.set_effect(old.effect)
        self.effect.set_pitch_semitones(old.pitch_semitones)
        self.effect.set_echo_amount(old.echo_amount)
        self.sample_rate = sample_rate

    def _callback(self, indata, outdata, frames, time_info, status):
        try:
            mono = _to_mono_float(indata)
            processed = self.effect.process(mono)
            _fill_output(outdata, processed)
            if self.recording:
                self._recorded.append(processed.copy())
            if self.on_level is not None:
                level = float(np.sqrt(np.mean(processed ** 2)))
                self.on_level(min(1.0, level * 3.0))
        except Exception as exc:  # nie wywalaj strumienia audio
            try:
                outdata[:] = 0
            except Exception:
                pass
            if not getattr(self, "_callback_error_seen", False):
                self._callback_error_seen = True
                log_error("Błąd podczas przetwarzania głosu na żywo", exc)
                if self.on_error is not None:
                    self.on_error(friendly_audio_error(
                        exc, "przetwarzać głosu na żywo"))

    def _try_stream(self, sd, input_device, output_device, sample_rate,
                    channels, dtype):
        stream = sd.Stream(
            device=(input_device, output_device),
            samplerate=sample_rate, blocksize=BLOCK,
            channels=channels, dtype=dtype, callback=self._callback)
        try:
            stream.start()
            # Krótka weryfikacja: część sterowników otwiera strumień,
            # a dopiero potem go zamyka z błędem.
            time.sleep(0.12)
            active = getattr(stream, "active", True)
            if active is False:
                raise RuntimeError(
                    "Strumień audio otworzył się, ale od razu się zatrzymał.")
        except Exception:
            try:
                stream.stop()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass
            raise
        return stream

    def start(self, input_device, output_device, on_status=None, sd=None,
              output_name="", output_candidates=None, require_cable=False,
              allow_input_fallback=True):
        if sd is None:
            sd = load_sounddevice()
        if sd is None:
            exc = RuntimeError("Brak biblioteki audio (sounddevice).")
            log_error("START bez biblioteki sounddevice", exc)
            raise AudioStartError(friendly_audio_error(
                exc, "uruchomić audio — użyj gotowego BananVoice.exe"))
        self.stop()
        self._callback_error_seen = False
        attempts = []
        errors = []

        # Kandydaci wyjścia: najpierw wybrane, potem pozostałe warianty
        # tego samego CABLE Input (WASAPI/MME itd.). W trybie Discorda
        # każdy kandydat MUSI być kablem — nigdy głośnikami ani
        # domyślnym wyjściem Windows, bo wtedy Mateusz słyszałby siebie,
        # a Discord dalej brałby normalny mikrofon.
        candidates = []
        seen = set()
        raw_candidates = [(output_device, output_name)]
        raw_candidates.extend(output_candidates or [])
        for dev_id, name in raw_candidates:
            key = (dev_id, str(name or ""))
            if key not in seen:
                seen.add(key)
                candidates.append((dev_id, str(name or "")))
        if require_cable:
            invalid = [(dev_id, name) for dev_id, name in candidates
                       if not is_cable_input_name(name)]
            if invalid or not candidates:
                message = (
                    "BRAK KABLA — nie uruchamiam głosu na głośnikach.\n\n"
                    "Discord usłyszałby Twój normalny głos, a Ty słyszałbyś "
                    "siebie. Zainstaluj VB-CABLE, zrestartuj komputer, "
                    "kliknij „Odśwież urządzenia” i START jeszcze raz.\n\n"
                    + DISCORD_SETUP_TEXT)
                log_error("START zablokowany: brak CABLE Input",
                          details=f"Kandydaci wyjścia: {candidates}")
                raise AudioStartError(message)
            device_pairs = [(input_device, dev_id, name)
                            for dev_id, name in candidates]
            if allow_input_fallback and input_device is not None:
                device_pairs.extend(
                    (None, dev_id, name) for dev_id, name in candidates)
        else:
            # Tryb zgodności dla self-testu/starego użycia. GUI zawsze
            # wywołuje START z require_cable=True.
            device_pairs = [(input_device, output_device, output_name)]
            if output_device is not None:
                device_pairs.append((input_device, None, "domyślne wyjście"))
            if input_device is not None:
                device_pairs.append((None, output_device, output_name))
            device_pairs.append((None, None, "domyślne wyjście"))

        for in_dev, out_dev, out_name in device_pairs:
            rates = candidate_sample_rates(sd, in_dev, out_dev)
            channel_pairs = candidate_channels(sd, in_dev, out_dev)
            for sample_rate in rates:
                for channels in channel_pairs:
                    for dtype in ("float32", "int16"):
                        label = (f"wejście={in_dev}, wyjście={out_dev} "
                                 f"({out_name}), {sample_rate} Hz, "
                                 f"kanały={channels}, format={dtype}")
                        attempts.append(label)
                        if on_status is not None:
                            if require_cable:
                                self._notify(on_status, 
                                    "⏳ URUCHAMIAM… WYJŚCIE NA DISCORD: "
                                    f"CABLE Input, próbuję {sample_rate} Hz")
                            else:
                                self._notify(on_status, 
                                    f"⏳ URUCHAMIAM… próbuję {sample_rate} Hz")
                        # Szybkie sprawdzenie ustawień, jeśli dostępne.
                        try:
                            if hasattr(sd, "check_input_settings"):
                                sd.check_input_settings(
                                    device=in_dev, channels=channels[0],
                                    dtype=dtype, samplerate=sample_rate)
                            if hasattr(sd, "check_output_settings"):
                                sd.check_output_settings(
                                    device=out_dev, channels=channels[1],
                                    dtype=dtype, samplerate=sample_rate)
                        except Exception as exc:
                            errors.append(f"{label}: {exc}")
                            continue
                        try:
                            self._set_sample_rate(sample_rate)
                            self.stream = self._try_stream(
                                sd, in_dev, out_dev, sample_rate,
                                channels, dtype)
                        except Exception as exc:
                            errors.append(f"{label}: {exc}")
                            self.stream = None
                            continue
                        self.running = True
                        self.active_input_device = in_dev
                        self.active_output_device = out_dev
                        self.active_output_name = out_name
                        self.last_attempts = attempts
                        log_error(
                            "START audio OK",
                            details=(f"Działa: {label}\n"
                                     f"Prób przed sukcesem: "
                                     f"{len(attempts) - 1}"))
                        if on_status is not None:
                            if require_cable:
                                self._notify(on_status, 
                                    "✅ WYJŚCIE NA DISCORD: CABLE Input "
                                    f"({sample_rate} Hz)")
                            else:
                                self._notify(on_status, 
                                    f"✅ Audio działa: {sample_rate} Hz")
                        return label
        self.running = False
        self.stream = None
        self.active_input_device = None
        self.active_output_device = None
        self.active_output_name = ""
        self.last_attempts = attempts
        details = "\n".join(errors[-30:]) or "Brak szczegółów."
        exc = RuntimeError(
            "Żadna kombinacja urządzeń nie zadziałała. Ostatnie błędy:\n"
            + details)
        log_error("START audio nie zadziałał po wszystkich próbach", exc,
                  details=f"Próby ({len(attempts)}):\n" +
                  "\n".join(attempts))
        message = friendly_audio_error(exc, "uruchomić audio")
        if require_cable:
            message += (
                "\n\nNie przełączyłem głosu na głośniki, żebyś nie "
                "słyszał siebie i żeby Discord nie wziął normalnego "
                "mikrofonu. Sprawdź CABLE Input i ustawienia Discorda:\n"
                + DISCORD_SETUP_TEXT)
        raise AudioStartError(message)

    def _record_once(self, sd, input_device, on_status=None,
                     allow_device_fallback=True):
        """Nagrywa test, próbując częstotliwości/kanałów/formatów."""
        errors = []
        device_options = [input_device]
        if allow_device_fallback and input_device is not None:
            device_options.append(None)
        for in_dev in device_options:
            for sample_rate in candidate_sample_rates(sd, in_dev, None):
                max_in = int(_device_info(sd, in_dev).get(
                    "max_input_channels", 2) or 2)
                for channels in [c for c in (1, 2) if c <= max_in] or [1]:
                    for dtype in ("float32", "int16"):
                        self._notify(
                            on_status,
                            "🎙️ TEST: mów do mikrofonu przez "
                            f"kilka sekund ({sample_rate} Hz)")
                        try:
                            if hasattr(sd, "check_input_settings"):
                                sd.check_input_settings(
                                    device=in_dev, channels=channels,
                                    dtype=dtype, samplerate=sample_rate)
                            frames = int(TEST_SECONDS * sample_rate)
                            recorded = sd.rec(
                                frames, samplerate=sample_rate,
                                channels=channels, dtype=dtype,
                                device=in_dev)
                            sd.wait()
                            mono = _to_mono_float(recorded)
                            if len(mono) == 0:
                                raise RuntimeError(
                                    "Mikrofon zwrócił puste nagranie.")
                            return mono, sample_rate
                        except Exception as exc:
                            errors.append(
                                f"wejście={in_dev}, {sample_rate} Hz, "
                                f"kanały={channels}, {dtype}: {exc}")
        exc = RuntimeError(
            "Nie udało się nagrać z mikrofonu. Ostatnie błędy:\n" +
            "\n".join(errors[-20:]))
        log_error("TEST GŁOSU: nagrywanie nie zadziałało", exc)
        raise AudioStartError(friendly_audio_error(
            exc, "nagrać głosu z mikrofonu"))

    def _play_once(self, sd, processed, sample_rate, output_device,
                   on_status=None, allow_device_fallback=True):
        """Odtwarza test na słuchawkach, próbując kanałów i formatów."""
        errors = []
        device_options = [output_device]
        if allow_device_fallback and output_device is not None:
            device_options.append(None)
        for out_dev in device_options:
            max_out = int(_device_info(sd, out_dev).get(
                "max_output_channels", 2) or 2)
            play_rates = candidate_sample_rates(sd, None, out_dev)
            if sample_rate in play_rates:
                play_rates.remove(sample_rate)
            play_rates.insert(0, sample_rate)
            for play_rate in play_rates:
             resampled = _resample(processed, sample_rate, play_rate)
             for channels in [c for c in (2, 1) if c <= max_out] or [1]:
                for dtype in ("float32", "int16"):
                    if channels == 2:
                        data = np.column_stack(
                            [resampled, resampled]).astype(np.float32)
                    else:
                        data = np.asarray(
                            resampled, dtype=np.float32).reshape(-1, 1)
                    if dtype == "int16":
                        data = (np.clip(data, -1.0, 1.0) *
                                32767.0).astype(np.int16)
                    try:
                        if hasattr(sd, "check_output_settings"):
                            sd.check_output_settings(
                                device=out_dev, channels=channels,
                                dtype=dtype, samplerate=play_rate)
                        sd.play(data, samplerate=play_rate,
                                device=out_dev)
                        sd.wait()
                        return
                    except Exception as exc:
                        errors.append(
                            f"wyjście={out_dev}, {play_rate} Hz, "
                            f"kanały={channels}, {dtype}: {exc}")
                        try:
                            sd.stop()
                        except Exception:
                            pass
        exc = RuntimeError(
            "Nie udało się odtworzyć testu. Ostatnie błędy:\n" +
            "\n".join(errors[-20:]))
        log_error("TEST GŁOSU: odtwarzanie nie zadziałało", exc)
        raise AudioStartError(friendly_audio_error(
            exc, "odtworzyć testu głosu w słuchawkach"))

    def test_voice(self, input_device, output_device, on_status=None,
                   sd=None, output_name="", allow_device_fallback=True):
        """Nagrywa kilka sekund, przetwarza głosem i odtwarza po pauzie.

        Odtwarzanie testu celowo idzie na słuchawki/głośniki, nigdy do
        CABLE Input — inaczej Mateusz nie usłyszałby testu, a kolega
        na Discordzie usłyszałby nagranie.
        """
        if is_cable_input_name(output_name):
            raise AudioStartError(
                "TEST GŁOSU nie może iść do CABLE Input, bo wtedy Ty go "
                "nie usłyszysz. Podłącz słuchawki i spróbuj jeszcze raz.")
        if sd is None:
            sd = load_sounddevice()
        if sd is None:
            exc = RuntimeError("Brak biblioteki audio (sounddevice).")
            log_error("TEST GŁOSU bez biblioteki sounddevice", exc)
            raise AudioStartError(friendly_audio_error(
                exc, "przetestować głosu — użyj gotowego BananVoice.exe"))
        self._notify(on_status, "🎙️ TEST: mów do mikrofonu przez kilka sekund")
        recorded, sample_rate = self._record_once(
            sd, input_device, on_status=on_status,
            allow_device_fallback=allow_device_fallback)
        self._set_sample_rate(sample_rate)
        self._notify(on_status, "⏳ Zmieniam głos… zaraz usłyszysz siebie")
        processed = process_test_voice(
            recorded, self.effect.effect,
            self.effect.pitch_semitones, self.effect.echo_amount,
            sample_rate)
        time.sleep(TEST_DELAY)
        self._notify(on_status, "🔊 Słuchaj — to Twój zmieniony głos!")
        self._play_once(sd, processed, sample_rate, output_device,
                        on_status=on_status,
                        allow_device_fallback=allow_device_fallback)
        self._notify(on_status, "✅ Test gotowy — możesz mówić dalej")

    def stop(self):
        if self.stream is not None:
            try:
                self.stream.stop()
            except Exception as exc:
                log_error("Błąd przy zatrzymywaniu strumienia audio", exc)
            try:
                self.stream.close()
            except Exception:
                pass
        self.stream = None
        self.running = False
        self.active_input_device = None
        self.active_output_device = None
        self.active_output_name = ""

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
    root.geometry("640x1010")
    root.minsize(600, 860)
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
            self._pressed = False
            self.configure(takefocus=1)
            self.bind("<Configure>", lambda _e: self._draw())
            self.bind("<Enter>", self._on_enter)
            self.bind("<Leave>", self._on_leave)
            # UWAGA: <Button-1> i <ButtonPress-1> to w Tk ten sam event.
            # Wcześniej drugie bind() nadpisywało pierwsze, więc klik
            # tylko rysował przycisk i komenda nigdy się nie wykonywała
            # (START, TESTUJ GŁOS i głosy „nie reagowały”).
            self.bind("<ButtonPress-1>", self._on_press)
            self.bind("<ButtonRelease-1>", self._on_release)
            self.bind("<Return>", lambda _e: self._invoke())
            self.bind("<space>", lambda _e: self._invoke())

        def _on_press(self, _event):
            self._pressed = True
            self.focus_set()
            self._draw(pressed=True)

        def _on_release(self, event):
            was_pressed = self._pressed
            self._pressed = False
            self._draw()
            inside = (0 <= event.x <= self.winfo_width() and
                      0 <= event.y <= self.winfo_height())
            if was_pressed and inside:
                self._invoke()

        def _invoke(self):
            try:
                self.command()
            except Exception as exc:
                log_error(f"Błąd przycisku „{self.text}”", exc)
                handler = getattr(self, "on_command_error", None)
                if handler is not None:
                    handler(self.text, exc)
                else:
                    raise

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
    def on_mousewheel(event):
        # Nie przewijaj strony, gdy kółko działa nad listą urządzeń —
        # inaczej wybór mikrofonu/wyjścia ucieka spod kursora.
        try:
            widget_class = event.widget.winfo_class()
        except Exception:
            widget_class = ""
        if widget_class in ("TCombobox", "Listbox", "TScrollbar"):
            return
        if event.delta:
            scroll_canvas.yview_scroll(
                int(-event.delta / 120) or (1 if event.delta < 0 else -1),
                "units")

    root.bind_all("<MouseWheel>", on_mousewheel)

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
        text = status_state["text"]
        # Długie komunikaty błędów zmniejszamy, żeby zawsze było je widać.
        size = 12
        while size > 8 and len(text) > max(24, (width - 70) // 8):
            size -= 1
            if len(text) <= max(24, (width - 70) // max(6, size - 4)):
                break
        status_canvas.create_text(44, 24, text=text,
                                  anchor="w", fill=FG,
                                  font=(FONT, size, "bold"))

    def set_status(text, on=False):
        status_state["text"] = text
        status_state["on"] = bool(on)
        draw_status()
        root.update_idletasks()

    def show_audio_error(title, message):
        """Błąd zawsze widać w statusie i w oknie — nigdy po cichu."""
        first = str(message).strip().splitlines()[0] if str(message).strip() \
            else "Nieznany błąd audio"
        set_status("❌ " + first[:110], on=False)
        messagebox.showerror(title, str(message))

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
        root.after(0, lambda msg=message: show_audio_error(
            APP_NAME, msg))

    engine.on_level = on_level
    engine.on_error = on_error

    # --- Duży status routingu na Discord ------------------------------------
    # To najważniejsza informacja w aplikacji: bez kabla Discord bierze
    # normalny mikrofon, a głos na głośnikach tylko przeszkadza.
    routing_card = card(content)
    routing_title = tk.Label(
        routing_card, text="⏳ Sprawdzam VB-CABLE…", bg=CARD, fg=ACCENT,
        font=(FONT, 14, "bold"), justify="left", wraplength=390)
    routing_title.grid(row=0, column=0, sticky="w", padx=14,
                       pady=(12, 2))
    routing_detail = tk.Label(
        routing_card,
        text="START sam ustawi CABLE Input. Nie będziesz słyszał siebie.",
        bg=CARD, fg="#e8eaff", font=(FONT, 10), justify="left",
        wraplength=390)
    routing_detail.grid(row=1, column=0, sticky="w", padx=14,
                        pady=(0, 12))
    routing_btn = RoundedButton(
        routing_card, "🚀  ZAINSTALUJ WSZYSTKO",
        lambda: None,
        fill=ACCENT, hover="#ffe45c", fg="#3a2d00",
        font_size=11, height=52)
    routing_btn.grid(row=0, column=1, rowspan=2, sticky="ew",
                     padx=(8, 14), pady=12)
    routing_card.columnconfigure(0, weight=3)
    routing_card.columnconfigure(1, weight=2)
    # Pasek postępu pobierania VB-CABLE (widoczny tylko w kreatorze).
    install_state = {"busy": False, "percent": None}
    install_progress = tk.Canvas(routing_card, height=34, bg=CARD,
                                 highlightthickness=0)
    install_progress.grid(row=2, column=0, columnspan=2, sticky="ew",
                          padx=14, pady=(0, 12))
    install_progress.grid_remove()

    def draw_install_progress():
        install_progress.delete("all")
        width = max(200, install_progress.winfo_width())
        percent = install_state["percent"]
        rounded_rect(install_progress, 1, 14, width - 1, 28, 7,
                     fill="#11163a", outline="")
        if percent is not None and percent > 0:
            fill_width = int((width - 4) * max(0.0, min(100.0, percent))
                             / 100.0)
            if fill_width > 8:
                rounded_rect(install_progress, 2, 14, 2 + fill_width, 28,
                             7, fill=GREEN, outline="")
        label = ("Pobieranie VB-CABLE…"
                 if percent is None else
                 f"Pobieranie VB-CABLE: {percent:.0f}%")
        install_progress.create_text(2, 2, text=label, anchor="nw",
                                     fill=FG, font=(FONT, 9, "bold"))

    install_progress.bind("<Configure>",
                          lambda _e: draw_install_progress())

    def show_install_progress(percent=None):
        install_state["percent"] = percent
        install_progress.grid()
        draw_install_progress()
        root.update_idletasks()

    def hide_install_progress():
        install_state["percent"] = None
        install_progress.grid_remove()
        root.update_idletasks()

    # --- Urządzenia ----------------------------------------------------------
    dev_frame = card(content)
    tk.Label(dev_frame, text="🎙️  Mikrofon", bg=CARD, fg=FG,
             font=(FONT, 11, "bold")).grid(row=0, column=0, sticky="w",
                                           padx=14, pady=(12, 5))
    tk.Label(dev_frame, text="🎧  Wyjście na Discord", bg=CARD, fg=FG,
             font=(FONT, 11, "bold")).grid(row=1, column=0, sticky="w",
                                           padx=14, pady=5)
    input_box = ttk.Combobox(dev_frame, state="readonly", width=42,
                             style="Dark.TCombobox", font=(FONT, 11))
    output_box = ttk.Combobox(dev_frame, state="readonly", width=42,
                              style="Dark.TCombobox", font=(FONT, 11))
    input_box.grid(row=0, column=1, padx=14, pady=(12, 5), sticky="ew")
    output_box.grid(row=1, column=1, padx=14, pady=5, sticky="ew")
    tk.Label(
        dev_frame,
        text=("START sam ustawi CABLE Input. Głośniki/słuchawki są tylko "
              "do TESTU GŁOSU, nie do mówienia na żywo."),
        bg=CARD, fg=MUTED, font=(FONT, 9), justify="left",
        wraplength=430).grid(row=2, column=1, sticky="w", padx=14,
                             pady=(1, 2))
    dev_frame.columnconfigure(1, weight=1)
    inputs, outputs = [], []
    default_input_id = None
    default_output_id = None

    def selected_device(box, devices):
        pos = box.current()
        if 0 <= pos < len(devices):
            return devices[pos][0]
        return None

    def select_device_by_id(box, devices, dev_id):
        for pos, (candidate_id, _name) in enumerate(devices):
            if candidate_id == dev_id:
                box.current(pos)
                return True
        return False

    def update_routing_banner():
        """Duży status: kabel gotowy albo BRAK KABLA, zawsze widoczny."""
        cable = find_cable_input(outputs)
        selected_name = output_box.get()
        if engine.running and is_cable_input_name(
                engine.active_output_name):
            title = "✅ WYJŚCIE NA DISCORD: CABLE Input"
            detail = ("Działa. Zmieniony głos idzie tylko do kabla, "
                      "nie słyszysz siebie na głośnikach. W Discordzie "
                      "mikrofon ma być CABLE Output.")
            bg, fg = "#0d3d24", GREEN
        elif cable is not None:
            title = "✅ WYJŚCIE NA DISCORD: CABLE Input"
            if selected_name and not is_cable_input_name(selected_name):
                if is_speaker_output_name(selected_name):
                    detail = ("⚠️ Wybrane są głośniki/słuchawki. START sam "
                              "przełączy na CABLE Input, żebyś nie słyszał "
                              "siebie, a kolega słyszał zmieniony głos.")
                else:
                    detail = ("START sam przełączy wyjście na CABLE Input. "
                              "W Discordzie mikrofon ustaw na CABLE Output.")
            else:
                detail = ("Gotowe. START wyśle zmieniony głos tylko do "
                          "kabla. W Discordzie mikrofon ustaw na "
                          "CABLE Output i wyłącz Krisp/echo, jeśli psują "
                          "efekt.")
            bg, fg = "#0d3d24", GREEN
        else:
            title = "❌ BRAK KABLA — Discord usłyszy normalny głos!"
            detail = ("Kliknij „ZAINSTALUJ WSZYSTKO”: pobiorę oficjalny "
                      "VB-CABLE z vb-audio.com i uruchomię instalator "
                      "jako administrator. Potem restart komputera, "
                      "a w Discordzie Mikrofon = CABLE Output.")
            bg, fg = "#451b2c", "#ff8fa0"
        routing_card.configure(bg=bg, highlightbackground=fg)
        routing_title.configure(text=title, bg=bg, fg=fg)
        routing_detail.configure(text=detail, bg=bg)
        install_progress.configure(bg=bg)
        if not install_state["busy"]:
            if cable is not None:
                routing_btn.set_text("✅  VB-CABLE gotowy")
                routing_btn.set_colors(GREEN, GREEN_DARK, "#54ef9f")
            else:
                routing_btn.set_text("🚀  ZAINSTALUJ WSZYSTKO")
                routing_btn.set_colors(ACCENT, "#3a2d00", "#ffe45c")
        root.update_idletasks()
        return cable

    def auto_select_cable():
        """Ustawia najlepsze CABLE Input w liście wyjść. Zwraca je albo None."""
        cable = find_cable_input(outputs)
        if cable is not None:
            select_device_by_id(output_box, outputs, cable[0])
        update_routing_banner()
        return cable

    def auto_select_real_microphone():
        """Wybiera prawdziwy mikrofon, nigdy CABLE Output."""
        real_inputs = [(dev_id, name) for dev_id, name in inputs
                       if not is_cable_output_name(name)]
        if not real_inputs:
            return None
        chosen = None
        for dev_id, name in real_inputs:
            if dev_id == default_input_id:
                chosen = (dev_id, name)
                break
        if chosen is None:
            chosen = real_inputs[0]
        select_device_by_id(input_box, inputs, chosen[0])
        return chosen

    def refresh_devices():
        nonlocal inputs, outputs, default_input_id, default_output_id
        old_in = input_box.get()
        set_status("⏳ Szukam mikrofonu i CABLE Input…")
        try:
            sd = load_sounddevice()
            inputs, outputs = list_devices(sd)
            default_input_id, default_output_id = default_devices(sd)
        except Exception as exc:
            log_error("Odświeżanie urządzeń nie zadziałało", exc)
            update_routing_banner()
            show_audio_error(APP_NAME, friendly_audio_error(
                exc, "znaleźć urządzeń audio"))
            return
        input_box["values"] = [name for _, name in inputs] or \
            ["(nie znaleziono mikrofonu)"]
        output_box["values"] = [name for _, name in outputs] or \
            ["(nie znaleziono wyjścia)"]

        # Mikrofon: zachowaj prawdziwy wybór, ale CABLE Output nigdy nie
        # jest mikrofonem Mateusza — to wirtualne wejście dla Discorda.
        input_index = None
        for pos, (dev_id, name) in enumerate(inputs):
            if name == old_in and not is_cable_output_name(name):
                input_index = pos
                break
        if input_index is None:
            for pos, (dev_id, name) in enumerate(inputs):
                if dev_id == default_input_id and \
                        not is_cable_output_name(name):
                    input_index = pos
                    break
        if input_index is None:
            for pos, (_dev_id, name) in enumerate(inputs):
                if not is_cable_output_name(name):
                    input_index = pos
                    break
        if inputs:
            input_box.current(input_index if input_index is not None else 0)

        # Wyjście na żywo: zawsze automatycznie CABLE Input, jeśli jest.
        # Domyślne głośniki Windows celowo ignorujemy.
        cable = auto_select_cable()
        if cable is None and outputs:
            output_index = 0
            for pos, (dev_id, _name) in enumerate(outputs):
                if dev_id == default_output_id:
                    output_index = pos
                    break
            output_box.current(output_index)
            update_routing_banner()

        log_error("Urządzenia audio", details=(
            f"Wejścia: {inputs}\nWyjścia: {outputs}\n"
            f"Domyślne: wejście={default_input_id}, "
            f"wyjście={default_output_id}\n"
            f"CABLE Input: {cable_input_candidates(outputs)}\n"
            f"Status routingu: {discord_routing_status(outputs, output_box.get())}"))
        if sd is None:
            set_status("❌ Brak biblioteki audio — użyj gotowego exe")
        elif not inputs:
            set_status("❌ Nie znaleziono mikrofonu — podłącz i odśwież")
        elif cable is None:
            set_status("❌ BRAK KABLA — kliknij ZAINSTALUJ WSZYSTKO")
        elif engine.running:
            set_status("WŁĄCZONY — WYJŚCIE NA DISCORD: CABLE Input",
                       on=True)
        else:
            label = dict(EFFECTS).get(effect_var.get(), effect_var.get())
            set_status(
                f"WYŁĄCZONY — {label}; WYJŚCIE NA DISCORD: CABLE Input")

    def on_output_selected(_event=None):
        update_routing_banner()
        if engine.running:
            return
        selected_name = output_box.get()
        if find_cable_input(outputs) is None:
            set_status("❌ BRAK KABLA — kliknij ZAINSTALUJ WSZYSTKO")
        elif is_speaker_output_name(selected_name):
            set_status("⚠️ Głośniki wybrane — START przełączy na kabel")
        elif is_cable_input_name(selected_name):
            set_status("✅ WYJŚCIE NA DISCORD: CABLE Input")

    def on_input_selected(_event=None):
        if is_cable_output_name(input_box.get()):
            set_status("⚠️ CABLE Output to mikrofon dla Discorda, "
                       "wybierz prawdziwy mikrofon")

    input_box.bind("<<ComboboxSelected>>", on_input_selected)
    output_box.bind("<<ComboboxSelected>>", on_output_selected)

    # --- Kreator VB-CABLE: pobierz, zainstaluj, restart, wykryj kabel ------
    def start_install_wizard(confirmed=False):
        """ZAINSTALUJ WSZYSTKO: oficjalny VB-CABLE + instalator admin."""
        if install_state["busy"]:
            set_status("⏳ Kreator VB-CABLE już działa — poczekaj chwilę")
            return
        if engine.running:
            messagebox.showwarning(
                APP_NAME,
                "Najpierw kliknij STOP, potem instaluj VB-CABLE.")
            return
        refresh_devices()
        if find_cable_input(outputs) is not None:
            auto_select_cable()
            if read_install_marker().get("stage") in \
                    INSTALL_PENDING_STAGES:
                write_install_marker("gotowe")
            set_status("✅ VB-CABLE gotowy — WYJŚCIE NA DISCORD: "
                       "CABLE Input", on=True)
            messagebox.showinfo(
                "VB-CABLE gotowy",
                "Kabel już działa. BananVoice sam ustawił wyjście na "
                "CABLE Input.\n\nPamiętaj w Discordzie: Ustawienia "
                "użytkownika → Głos i wideo → Mikrofon = CABLE Output. "
                "Wyłącz Krisp i anulowanie echa, jeśli efekt znika.\n\n"
                "Potem w BananVoice wybierz głos i kliknij START.")
            return
        if not confirmed and not messagebox.askyesno(
                "Zainstalować VB-CABLE automatycznie?",
                "Brak wirtualnego kabla, więc Discord słyszy Twój "
                "normalny głos.\n\nZrobię wszystko sam:\n"
                "1. Pobierzę oficjalny VB-CABLE z vb-audio.com "
                "(sterownik nie jest dołączony do BananVoice).\n"
                "2. Wypakuję go i uruchomię instalator jako "
                "administrator — w oknie Windows klikniesz „Tak”.\n"
                "3. W instalatorze klikniesz „Install Driver”.\n"
                "4. Potem uruchomisz komputer ponownie, a BananVoice "
                "sam wykryje kabel.\n\nZaczynamy?"):
            set_status("❌ BRAK KABLA — kliknij ZAINSTALUJ WSZYSTKO, "
                       "gdy będziesz gotowy")
            return

        install_state["busy"] = True
        routing_btn.set_text("⏳  INSTALUJĘ VB-CABLE…")
        routing_btn.set_colors(ACCENT, "#3a2d00", "#ffe45c")
        show_install_progress(0.0)
        set_status("⬇ Pobieram oficjalny VB-CABLE z vb-audio.com…")
        log_error("Kliknięto ZAINSTALUJ WSZYSTKO")

        def progress(downloaded, total, percent):
            def draw():
                show_install_progress(percent)
                if percent is not None:
                    set_status(
                        f"⬇ Pobieram VB-CABLE: {percent:.0f}% "
                        f"({downloaded // 1024} KB)")
            root.after(0, draw)

        def wizard_status(text):
            root.after(0, lambda msg=text: set_status(msg, on=True))

        def finish_error(message):
            install_state["busy"] = False
            hide_install_progress()
            refresh_devices()
            show_audio_error("Kreator VB-CABLE", message)

        def finish_ok(_result):
            install_state["busy"] = False
            hide_install_progress()
            refresh_devices()
            if find_cable_input(outputs) is not None:
                # Rzadkie, ale czasem kabel widać bez restartu.
                write_install_marker("gotowe")
                auto_select_cable()
                messagebox.showinfo(
                    "VB-CABLE działa",
                    "Kabel już jest widoczny i BananVoice ustawił "
                    "CABLE Input.\n\nW Discordzie ustaw Mikrofon = "
                    "CABLE Output, potem wybierz głos i kliknij START.")
                return
            if not messagebox.askyesno(
                    "Czy VB-CABLE się zainstalował?",
                    "Instalator został zamknięty.\n\nCzy kliknąłeś "
                    "w nim „Install Driver” i pokazała się informacja, "
                    "że sterownik został zainstalowany?"):
                write_install_marker("blad", details={
                    "blad": "Użytkownik nie potwierdził Install Driver"})
                set_status("❌ VB-CABLE niepotwierdzony — kliknij "
                           "ZAINSTALUJ WSZYSTKO jeszcze raz")
                update_routing_banner()
                return
            # Znacznik już jest zapisany jako oczekuje_restartu.
            set_status("🔄 Uruchom komputer ponownie, potem otwórz "
                       "BananVoice — sam wykryję kabel", on=True)
            if messagebox.askyesno(
                    "Uruchomić komputer ponownie teraz?",
                    "VB-CABLE potrzebuje restartu komputera, żeby "
                    "Discord go zobaczył.\n\nZapisz otwarte rzeczy. "
                    "Uruchomić komputer ponownie teraz?\n\n"
                    "Po restarcie otwórz BananVoice — sam wykryję "
                    "CABLE Input i przypomnę o CABLE Output "
                    "w Discordzie."):
                try:
                    restart_windows()
                    set_status("🔄 Komputer uruchomi się ponownie za "
                               "5 sekund…", on=True)
                except Exception as exc:
                    show_audio_error(
                        "Restart komputera",
                        "Nie udało się samemu zrestartować komputera. "
                        "Uruchom go ponownie ręcznie z menu Start, "
                        f"potem otwórz BananVoice.\n\n{exc}")
            else:
                messagebox.showinfo(
                    "Pamiętaj o restarcie",
                    "Uruchom komputer ponownie ręcznie. Bez restartu "
                    "Discord może nie zobaczyć kabla.\n\nPo restarcie "
                    "otwórz BananVoice — sam wykryję CABLE Input.")

        def work():
            try:
                result = run_vb_cable_installer(
                    on_status=wizard_status, on_progress=progress)
            except Exception as exc:
                message = str(exc)
                root.after(0, lambda msg=message: finish_error(msg))
                return
            root.after(0, lambda res=result: finish_ok(res))

        threading.Thread(target=work, daemon=True).start()

    routing_btn.command = start_install_wizard

    def first_run_wizard_check():
        """Kreator pierwszego uruchomienia i powrót po restarcie."""
        cable = find_cable_input(outputs)
        marker = read_install_marker()
        action = install_wizard_action(cable is not None, marker)
        log_error("Kreator pierwszego uruchomienia",
                  details=f"Kabel: {cable}\nZnacznik: {marker}\n"
                          f"Akcja: {action}")
        if action == "gotowe":
            # Po restarcie kabel jest: zaznacz koniec i przypomnij Discord.
            write_install_marker("gotowe")
            auto_select_cable()
            set_status("✅ Kabel wykryty po restarcie — WYJŚCIE NA "
                       "DISCORD: CABLE Input", on=True)
            messagebox.showinfo(
                "VB-CABLE działa po restarcie 🎉",
                "Wykryłem kabel i sam ustawiłem wyjście na CABLE Input. "
                "Nie będziesz słyszał siebie na głośnikach.\n\n"
                "Ostatni krok w Discordzie:\n"
                "Ustawienia użytkownika → Głos i wideo → Mikrofon = "
                "CABLE Output.\n"
                "Wyłącz Krisp i anulowanie echa, jeśli efekt znika.\n\n"
                "Potem w BananVoice wybierz Hacker i kliknij START.")
        elif action == "ponow":
            if messagebox.askyesno(
                    "VB-CABLE dalej nie widać",
                    "Instalacja była już zaczęta, ale po restarcie "
                    "dalej nie widzę CABLE Input. Może w instalatorze "
                    "nie kliknięto „Install Driver” albo komputer nie "
                    "został uruchomiony ponownie.\n\n"
                    "Zainstalować VB-CABLE jeszcze raz automatycznie?"):
                start_install_wizard(confirmed=True)
            else:
                set_status("❌ BRAK KABLA — kliknij ZAINSTALUJ "
                           "WSZYSTKO, gdy będziesz gotowy")
        elif action == "zapytaj":
            if messagebox.askyesno(
                    "Pierwsze uruchomienie BananVoice",
                    "Brakuje wirtualnego kabla VB-CABLE, bez którego "
                    "kolega na Discordzie usłyszy Twój normalny głos.\n\n"
                    "Zainstalować wszystko automatycznie?\n"
                    "Pobierzę oficjalny VB-CABLE z vb-audio.com, "
                    "uruchomię instalator jako administrator, klikniesz "
                    "„Install Driver”, a potem uruchomisz komputer "
                    "ponownie."):
                start_install_wizard(confirmed=True)
            else:
                write_install_marker("pominieto")
                set_status("❌ BRAK KABLA — instalator czeka pod "
                           "przyciskiem ZAINSTALUJ WSZYSTKO")

    refresh_btn = RoundedButton(dev_frame, "↻  Odśwież urządzenia",
                                refresh_devices, font_size=10, height=38)
    refresh_btn.grid(row=3, column=1, padx=14, pady=(4, 12), sticky="e")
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
        label = dict(EFFECTS).get(key, key)
        if engine.running:
            set_status(
                f"WŁĄCZONY — {label}; WYJŚCIE NA DISCORD: CABLE Input",
                on=True)
        elif outputs and find_cable_input(outputs) is None:
            set_status(f"WYŁĄCZONY — {label}; BRAK KABLA")
        elif outputs:
            set_status(
                f"WYŁĄCZONY — {label}; WYJŚCIE NA DISCORD: CABLE Input")
        else:
            set_status(f"WYŁĄCZONY — wybrano głos: {label}, kliknij START")
        update_routing_banner()
        root.update_idletasks()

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

    busy = {"start": False, "test": False}

    def show_missing_cable():
        """Duży komunikat, gdy Discord słyszałby normalny głos."""
        update_routing_banner()
        set_status("❌ BRAK KABLA — kliknij ZAINSTALUJ WSZYSTKO")
        message = (
            "BRAK KABLA — Discord usłyszy Twój normalny głos!\n\n"
            "Nie uruchamiam modulatora na głośnikach, bo wtedy Ty "
            "słyszałbyś siebie, a kolega na Discordzie dalej słyszałby "
            "normalny mikrofon.\n\n" + DISCORD_SETUP_TEXT +
            "\n\nZainstalować teraz wszystko automatycznie?")
        log_error("START zablokowany w GUI: brak VB-CABLE",
                  details=message)
        if messagebox.askyesno(
                "BRAK KABLA — zainstaluj VB-CABLE", message):
            start_install_wizard(confirmed=True)

    def ensure_real_microphone(action):
        """Zwraca (id, nazwa) prawdziwego mikrofonu albo None po błędzie."""
        input_dev = selected_device(input_box, inputs)
        input_name = input_box.get()
        if input_dev is not None and is_cable_output_name(input_name):
            chosen = auto_select_real_microphone()
            if chosen is not None:
                log_error(
                    f"{action}: przełączono mikrofon z CABLE Output",
                    details=f"Nowy mikrofon: {chosen}")
                return chosen
            msg = ("Wybrany mikrofon to CABLE Output. To jest wirtualny "
                   "mikrofon dla Discorda, a nie Twój prawdziwy mikrofon.\n"
                   "Podłącz/wybierz prawdziwy mikrofon, np. Realtek, "
                   "i kliknij „Odśwież urządzenia”.")
            log_error(f"{action} bez prawdziwego mikrofonu", details=msg)
            show_audio_error(APP_NAME, msg)
            return None
        if input_dev is None:
            chosen = auto_select_real_microphone()
            if chosen is not None:
                return chosen
            msg = ("Nie wybrano mikrofonu.\nPodłącz mikrofon i kliknij "
                   "„Odśwież urządzenia”.")
            log_error(f"{action} bez mikrofonu", details=msg)
            show_audio_error(APP_NAME, msg)
            return None
        return input_dev, input_name

    def toggle_start():
        # Klik ZAWSZE coś robi. START najpierw odświeża urządzenia i sam
        # ustawia CABLE Input; bez kabla nie startuje na głośnikach.
        if busy["start"]:
            set_status("⏳ URUCHAMIAM… poczekaj chwilę")
            return
        if engine.running:
            if engine.recording:
                toggle_record()
            engine.stop()
            start_btn.set_text("▶   START")
            start_btn.set_colors(GREEN, GREEN_DARK, "#54ef9f")
            label = dict(EFFECTS).get(effect_var.get(), effect_var.get())
            if find_cable_input(outputs) is None:
                set_status(f"WYŁĄCZONY — {label}; BRAK KABLA")
            else:
                set_status(
                    f"WYŁĄCZONY — {label}; "
                    "WYJŚCIE NA DISCORD: CABLE Input")
            update_routing_banner()
            meter_level["value"] = 0.0
            draw_meter()
            return

        selected_before = output_box.get()
        refresh_devices()
        cable_candidates = cable_input_candidates(outputs)
        if not cable_candidates:
            show_missing_cable()
            return
        cable = auto_select_cable()
        output_dev, out_name = cable
        microphone = ensure_real_microphone("START")
        if microphone is None:
            return
        input_dev, in_name = microphone
        if selected_before and not is_cable_input_name(selected_before):
            log_error(
                "START automatycznie przełączył wyjście na CABLE Input",
                details=(f"Było wybrane: {selected_before}\n"
                         f"Ustawiono: {out_name}"))
        busy["start"] = True
        start_btn.set_text("⏳  URUCHAMIAM…")
        start_btn.set_colors(ACCENT, "#3a2d00", "#ffe45c")
        set_status("⏳ URUCHAMIAM… WYJŚCIE NA DISCORD: CABLE Input")
        update_routing_banner()
        log_error("Kliknięto START", details=(
            f"Mikrofon: {input_dev} {in_name}\n"
            f"Wyjście na Discord: {output_dev} {out_name}\n"
            f"Wszystkie CABLE Input: {cable_candidates}\n"
            f"Głos: {effect_var.get()}"))

        def progress(text):
            root.after(0, lambda msg=text: set_status(msg, on=True))

        def work():
            try:
                engine.start(
                    input_dev, output_dev, on_status=progress,
                    output_name=out_name,
                    output_candidates=cable_candidates,
                    require_cable=True, allow_input_fallback=False)
            except Exception as exc:
                message = str(exc)
                log_error("START nie zadziałał", exc)
                def fail(msg=message):
                    busy["start"] = False
                    start_btn.set_text("▶   START")
                    start_btn.set_colors(GREEN, GREEN_DARK, "#54ef9f")
                    update_routing_banner()
                    show_audio_error(APP_NAME, msg)
                root.after(0, fail)
                return
            def ok():
                busy["start"] = False
                start_btn.set_text("■   STOP")
                start_btn.set_colors(RED, "#ffffff", "#ff7b8b")
                if engine.active_output_device is not None:
                    select_device_by_id(
                        output_box, outputs, engine.active_output_device)
                label = dict(EFFECTS).get(
                    effect_var.get(), effect_var.get())
                set_status(
                    f"WŁĄCZONY — {label}; "
                    "WYJŚCIE NA DISCORD: CABLE Input", on=True)
                update_routing_banner()
            root.after(0, ok)

        threading.Thread(target=work, daemon=True).start()

    def toggle_test():
        if busy["test"]:
            set_status("⏳ TEST trwa… mów albo poczekaj na odtworzenie",
                       on=True)
            return
        if engine.running or busy["start"]:
            msg = "Najpierw kliknij STOP, potem TESTUJ GŁOS."
            set_status("⚠️ " + msg, on=True)
            messagebox.showwarning(APP_NAME, msg)
            return
        refresh_devices()
        microphone = ensure_real_microphone("TEST GŁOSU")
        if microphone is None:
            return
        input_dev, in_name = microphone
        # Test ma być słyszalny tylko dla Mateusza, więc odtwarzamy go
        # na słuchawkach/głośnikach, nigdy do CABLE Input/Discorda.
        test_output = choose_test_output(outputs, default_output_id)
        if test_output is None:
            msg = ("Nie znaleziono słuchawek ani głośników do TESTU "
                   "GŁOSU.\nPodłącz słuchawki i kliknij „Odśwież "
                   "urządzenia”. Test celowo nie idzie do CABLE Input, "
                   "żeby kolega na Discordzie go nie słyszał.")
            log_error("TEST GŁOSU bez słuchawek", details=msg)
            show_audio_error(APP_NAME, msg)
            return
        output_dev, out_name = test_output
        busy["test"] = True
        test_btn.set_text("🎙️  Mów teraz…")
        label = dict(EFFECTS).get(effect_var.get(), effect_var.get())
        set_status(
            f"🎙️ TEST ({label}): mów do mikrofonu przez kilka sekund",
            on=True)
        log_error("Kliknięto TESTUJ GŁOS", details=(
            f"Mikrofon: {input_dev} {in_name}\n"
            f"Wyjście testu (słuchawki): {output_dev} {out_name}\n"
            f"Głos: {effect_var.get()}"))

        def work():
            try:
                engine.test_voice(
                    input_dev, output_dev,
                    on_status=lambda text: root.after(
                        0, lambda msg=text: set_status(msg, on=True)),
                    output_name=out_name, allow_device_fallback=False)
            except Exception as exc:
                message = str(exc)
                log_error("TEST GŁOSU nie zadziałał", exc)
                root.after(0, lambda msg=message: show_audio_error(
                    APP_NAME, msg))
            finally:
                def done():
                    busy["test"] = False
                    test_btn.set_text(
                        "🎧  TESTUJ GŁOS — mów, a usłyszysz siebie")
                    update_routing_banner()
                root.after(0, done)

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
    info = DISCORD_SETUP_TEXT
    tk.Label(info_frame, text=info, bg=CARD, fg="#e8eaff", justify="left",
             font=(FONT, 10), wraplength=560).pack(anchor="w", padx=14)
    cable_btn = RoundedButton(
        info_frame, "🚀  ZAINSTALUJ WSZYSTKO",
        start_install_wizard,
        fill=ACCENT, hover="#ffe45c", fg="#3a2d00",
        font_size=11, height=42)
    cable_btn.pack(anchor="e", padx=14, pady=(7, 12))
    cable_btn.configure(width=300)

    # Każdy przycisk zgłasza błąd w statusie i oknie, nigdy po cichu.
    def button_error(text, exc):
        show_audio_error(APP_NAME, friendly_audio_error(
            exc, f"wykonać akcji „{text}”"))

    for btn in ([refresh_btn, start_btn, record_btn, test_btn, cable_btn,
                 routing_btn] +
                list(effect_buttons.values())):
        btn.on_command_error = button_error
        tk.Misc.lift(btn)

    def on_close():
        engine.stop()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    refresh_devices()
    on_pitch()
    on_echo()
    root.after(50, lambda: (draw_header(), draw_status(), draw_meter(),
                            pitch_slider.refresh(), echo_slider.refresh()))
    # Kreator pierwszego uruchomienia / powrót po restarcie z kablem.
    root.after(450, first_run_wizard_check)
    root.mainloop()
    return 0


# --------------------------------------------------------------------------
# Self-test DSP bez mikrofonu
# --------------------------------------------------------------------------
def _zero_crossings(x):
    return int(np.sum(np.diff(np.signbit(x))))


def self_test():
    # Log self-testu idzie do pliku tymczasowego, nie obok aplikacji.
    os.environ.setdefault(
        "BANANVOICE_LOG",
        os.path.join(tempfile.gettempdir(), "bananvoice-selftest-log.txt"))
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

    # Silnik audio: Realtek odrzuca 44100 Hz, przyjmuje 48000 Hz.
    # START ma sam spróbować kolejnych ustawień i zadziałać.
    class FakeStream:
        active = True

        def __init__(self, **kwargs):
            self.kwargs = kwargs
            if kwargs.get("samplerate") != 48000:
                raise RuntimeError("Invalid sample rate")
            if kwargs.get("channels") == (2, 1):
                raise RuntimeError("Invalid channels")

        def start(self):
            self.active = True

        def stop(self):
            self.active = False

        def close(self):
            pass

    class FakeSD:
        Stream = FakeStream

        @staticmethod
        def query_devices(device=None):
            devices = [
                {"name": "Microphone Array (Realtek Audio)",
                 "max_input_channels": 2, "max_output_channels": 0,
                 "default_samplerate": 48000, "hostapi": 0},
                {"name": "Speakers/Headphones (Realtek)",
                 "max_input_channels": 0, "max_output_channels": 2,
                 "default_samplerate": 48000, "hostapi": 0},
            ]
            return devices if device is None else devices[device]

        @staticmethod
        def query_hostapis(_index):
            return {"name": "Windows WASAPI"}

        @staticmethod
        def check_input_settings(**kwargs):
            if kwargs.get("samplerate") != 48000:
                raise RuntimeError("Invalid sample rate")

        @staticmethod
        def check_output_settings(**kwargs):
            if kwargs.get("samplerate") != 48000:
                raise RuntimeError("Invalid sample rate")

        @staticmethod
        def rec(frames, samplerate, channels, dtype, device):
            if samplerate != 48000:
                raise RuntimeError("Invalid sample rate")
            base = np.resize(voice, frames)
            data = np.tile(base.reshape(-1, 1), (1, channels))
            if dtype == "int16":
                return (data * 32767).astype(np.int16)
            return data.astype(np.float32)

        @staticmethod
        def play(data, samplerate, device):
            assert samplerate == 48000
            assert len(data) > 0

        @staticmethod
        def wait():
            pass

        @staticmethod
        def stop():
            pass

    fake = FakeSD()
    rates = candidate_sample_rates(fake, 0, 1)
    assert rates[:3] == [48000, 44100, 32000], rates
    assert 16000 in rates
    engine = AudioEngine()
    engine.effect.set_effect("hacker")
    label = engine.start(0, 1, sd=fake)
    assert engine.running and engine.sample_rate == 48000, label
    assert engine.effect.effect == "hacker"
    engine.stop()
    assert not engine.running
    # TEST GŁOSU na fałszywym Realteku też ma przejść.
    statuses = []
    engine.test_voice(0, 1, on_status=statuses.append, sd=fake)
    assert any("TEST" in text for text in statuses), statuses
    assert any("Test gotowy" in text for text in statuses), statuses

    # Gdy wszystko pada, błąd ma być po polsku i wskazywać log.
    class BrokenSD(FakeSD):
        @staticmethod
        def check_input_settings(**kwargs):
            raise RuntimeError("Device unavailable: microphone busy")

    try:
        AudioEngine().start(0, 1, sd=BrokenSD())
        raise AssertionError("START powinien zgłosić błąd")
    except AudioStartError as exc:
        message = str(exc)
        assert "Nie udało się uruchomić audio" in message
        assert "log" in message.lower() and ".txt" in message
    assert "Mikrofon" in friendly_audio_error(
        RuntimeError("Permission denied"), "uruchomić audio")

    # Routing na Discord: CABLE Input wykrywane automatycznie,
    # głośniki nigdy nie są wyjściem na żywo.
    routing_outputs = [
        (1, "Speakers/Headphones (Realtek) [Windows WASAPI]"),
        (5, "CABLE Input (VB-Audio Virtual Cable) [MME]"),
        (3, "CABLE Input (VB-Audio Virtual Cable) [Windows WASAPI]"),
        (4, "CABLE-A Input (VB-Audio Cable A) [Windows WASAPI]"),
    ]
    assert is_cable_input_name(routing_outputs[2][1])
    assert is_cable_output_name("CABLE Output (VB-Audio Virtual Cable)")
    assert is_speaker_output_name(routing_outputs[0][1])
    assert not is_speaker_output_name(routing_outputs[2][1])
    assert find_cable_input(routing_outputs)[0] == 3
    assert [dev_id for dev_id, _ in
            cable_input_candidates(routing_outputs)] == [3, 5, 4]
    assert discord_routing_status(routing_outputs) == \
        "WYJŚCIE NA DISCORD: CABLE Input"
    assert "przełączy z głośników" in discord_routing_status(
        routing_outputs, routing_outputs[0][1])
    assert discord_routing_status([routing_outputs[0]]).startswith(
        "BRAK KABLA")
    # TEST GŁOSU odtwarza tylko na słuchawkach/głośnikach, nie do kabla,
    # nawet gdyby Windows miał kabel jako domyślne wyjście.
    assert choose_test_output(routing_outputs, default_id=3)[0] == 1
    assert choose_test_output(routing_outputs[1:], default_id=3) is None
    assert "CABLE Output" in DISCORD_SETUP_TEXT
    assert "Krisp" in DISCORD_SETUP_TEXT
    assert "anulowanie echa" in DISCORD_SETUP_TEXT

    # START w trybie Discorda odrzuca głośniki i w ogóle nie otwiera
    # strumienia, zamiast po cichu wysyłać głos Mateuszowi na głośniki.
    try:
        AudioEngine().start(
            0, 1, sd=fake, output_name=routing_outputs[0][1],
            require_cable=True, allow_input_fallback=False)
        raise AssertionError("START na głośnikach powinien być zablokowany")
    except AudioStartError as exc:
        assert "BRAK KABLA" in str(exc)
        assert "CABLE Output" in str(exc)

    # START na kablu używa wyłącznie CABLE Input, bez fallbacku na
    # domyślne wyjście/głośniki.
    cable_engine = AudioEngine()
    cable_engine.start(
        0, 3, sd=fake, output_name=routing_outputs[2][1],
        output_candidates=cable_input_candidates(routing_outputs),
        require_cable=True, allow_input_fallback=False)
    assert cable_engine.running
    assert cable_engine.active_output_device == 3
    assert is_cable_input_name(cable_engine.active_output_name)
    assert all("wyjście=3" in attempt
               for attempt in cable_engine.last_attempts)
    cable_engine.stop()

    # Gdy pierwszy wariant CABLE Input padnie, próbujemy kolejny wariant
    # kabla (np. MME), nadal nigdy głośników.
    class FlakyCableSD(FakeSD):
        @staticmethod
        def check_output_settings(**kwargs):
            if kwargs.get("device") == 3:
                raise RuntimeError("CABLE Input WASAPI unavailable")
            return FakeSD.check_output_settings(**kwargs)

    flaky_engine = AudioEngine()
    flaky_engine.start(
        0, 3, sd=FlakyCableSD(), output_name=routing_outputs[2][1],
        output_candidates=cable_input_candidates(routing_outputs),
        require_cable=True, allow_input_fallback=False)
    assert flaky_engine.active_output_device == 5
    assert all(("wyjście=3" in attempt or "wyjście=5" in attempt)
               for attempt in flaky_engine.last_attempts)
    flaky_engine.stop()

    # TEST GŁOSU nie może odtwarzać do kabla/Discorda.
    try:
        AudioEngine().test_voice(
            0, 3, sd=fake, output_name=routing_outputs[2][1],
            allow_device_fallback=False)
        raise AssertionError("TEST do CABLE Input powinien być zablokowany")
    except AudioStartError as exc:
        assert "nie może iść do CABLE Input" in str(exc)

    # Kreator VB-CABLE: oficjalny adres, znacznik restartu, pobieranie
    # z postępem, bezpieczne wypakowanie i instalator jako administrator.
    # Sterownik nie jest w repo — test używa fałszywej paczki w pamięci.
    import io
    assert _is_official_vb_cable_url(VB_CABLE_DOWNLOAD_URL)
    assert not _is_official_vb_cable_url(
        "https://example.com/VBCABLE_Driver_Pack45.zip")
    assert install_wizard_action(False, {}) == "zapytaj"
    assert install_wizard_action(False, {"stage": "pominieto"}) == "nic"
    assert install_wizard_action(
        False, {"stage": "oczekuje_restartu"}) == "ponow"
    assert install_wizard_action(
        True, {"stage": "oczekuje_restartu"}) == "gotowe"
    assert install_wizard_action(True, {"stage": "gotowe"}) == "nic"
    assert build_restart_command()[:3] == ["shutdown.exe", "/r", "/t"]

    fake_zip_buffer = io.BytesIO()
    with zipfile.ZipFile(fake_zip_buffer, "w") as archive:
        archive.writestr(VB_CABLE_SETUP_NAME, b"fake installer")
        archive.writestr("vbaudio_cable64_win10.sys", b"fake driver")
    fake_zip_bytes = fake_zip_buffer.getvalue()

    class FakeResponse:
        headers = {"Content-Length": str(len(fake_zip_bytes))}

        def __init__(self):
            self._buffer = io.BytesIO(fake_zip_bytes)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, size=-1):
            return self._buffer.read(size)

    with tempfile.TemporaryDirectory() as tmp:
        marker = os.path.join(tmp, "stan", "vb-cable-install.json")
        write_install_marker("oczekuje_restartu", marker)
        assert read_install_marker(marker)["stage"] == \
            "oczekuje_restartu"

        progress_values = []
        launched = []
        statuses = []
        result = run_vb_cable_installer(
            on_status=statuses.append,
            on_progress=lambda done, total, percent:
                progress_values.append(percent),
            opener=lambda _request: FakeResponse(),
            shell_execute=lambda path: launched.append(path) or 42,
            marker_path=marker, base_dir=tmp)
        assert result["stage"] == "oczekuje_restartu"
        assert os.path.basename(result["setup"]) == VB_CABLE_SETUP_NAME
        assert launched == [result["setup"]]
        assert progress_values and progress_values[-1] == 100.0
        assert any("Install Driver" in text for text in statuses)
        assert any("ponownie" in text for text in statuses)
        assert read_install_marker(marker)["stage"] == \
            "oczekuje_restartu"
        # Po restarcie z kablem kreator ma zakończyć i przypomnieć Discord.
        assert install_wizard_action(
            True, read_install_marker(marker)) == "gotowe"

        # Odmowa UAC daje polski komunikat, a nie cichy błąd.
        try:
            launch_setup_as_admin(result["setup"],
                                  shell_execute=lambda _path: 5)
            raise AssertionError("Odmowa UAC powinna zgłosić błąd")
        except CableInstallError as exc:
            assert "administrator" in str(exc)
            assert "Tak" in str(exc)

        # Niebezpieczna ścieżka w ZIP nie może wyjść poza folder.
        evil_zip = os.path.join(tmp, "evil.zip")
        with zipfile.ZipFile(evil_zip, "w") as archive:
            archive.writestr("../evil.txt", "evil")
            archive.writestr(VB_CABLE_SETUP_NAME, b"fake")
        try:
            extract_vb_cable(evil_zip, os.path.join(tmp, "wypakowane"))
            raise AssertionError("ZIP slip powinien być zablokowany")
        except CableInstallError as exc:
            assert "niebezpieczną" in str(exc)
        assert not os.path.exists(os.path.join(tmp, "evil.txt"))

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
