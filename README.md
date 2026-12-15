# 🍌🎙️ BananVoice — modulator głosu

Modulator głosu na żywo na Windows. Mówisz do mikrofonu, a zmieniony głos
idzie przez wirtualny kabel VB-CABLE prosto do Discorda — płynnie, bez
zacinania i trzasków. Nie słyszysz siebie na głośnikach.

![Ikona BananVoice](bananvoice.png)

![Nowoczesne ciemne GUI BananVoice](podglad-gui.png)

## Pobieranie

Pobierz **BananVoice.exe** z Releases v1.0 i uruchom. Nie trzeba nic instalować.

## Jak używać

1. Otwórz BananVoice. Jeśli brakuje kabla, kreator pierwszego
   uruchomienia sam zaproponuje instalację. Możesz też kliknąć duży
   przycisk **🚀 ZAINSTALUJ WSZYSTKO**. BananVoice:
   - pobiera oficjalną paczkę **VBCABLE_Driver_Pack45.zip** prosto
     z <https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack45.zip>
     i pokazuje pasek postępu pobierania,
   - wypakowuje ją do folderu tymczasowego,
   - uruchamia **VBCABLE_Setup_x64.exe** jako administrator — w oknie
     Windows (UAC) kliknij **Tak**, a w instalatorze **Install Driver**,
   - po zamknięciu instalatora każe uruchomić komputer ponownie
     (może też zrestartować go od razu po Twojej zgodzie) i zapisuje
     znacznik instalacji.
   
   Sterownik VB-CABLE **nie jest dołączony** do repozytorium ani do
   `BananVoice.exe` — zawsze pobiera się z oficjalnej strony
   vb-audio.com. Ręczna strona producenta:
   <https://vb-audio.com/Cable/>.
2. Po restarcie otwórz BananVoice. Sam wykryje kabel, ustawi wyjście
   na **CABLE Input** i przypomni o ustawieniu Discorda. Duży status
   u góry ma pokazywać **✅ WYJŚCIE NA DISCORD: CABLE Input**.
   Jeśli dalej pokazuje **❌ BRAK KABLA**, kreator zaproponuje
   instalację jeszcze raz — najczęstsza przyczyna to pominięte
   **Install Driver** albo brak restartu.
3. Wybierz prawdziwy **mikrofon** (np. Realtek). Nie wybieraj
   **CABLE Output** jako mikrofonu w BananVoice — to wirtualny mikrofon
   dla Discorda.
4. W Discordzie otwórz **Ustawienia użytkownika → Głos i wideo →
   Urządzenie wejściowe (mikrofon)** i wybierz **CABLE Output**.
   Nie wybieraj mikrofonu Realtek, bo kolega usłyszy normalny głos.
5. Jeśli efekt jest słaby albo znika, wyłącz w Discordzie
   **redukcję szumów Krisp** oraz **anulowanie echa**.
6. W BananVoice wybierz głos dużym przyciskiem:
   - 🕶️ **Hacker** — zamaskowany głos dopasowany do filmu Astka
     (kiedyś Hakersona) z Robloxa: mocno obniżony i ciemny,
     lekko metaliczny, z bardzo krótkim echem, a mowa dalej
     zrozumiała. Jak brzmi za nisko albo za wysoko, popraw suwakiem
     wysokości głosu
   - 👶 **Dziecko** — bardzo dziecięcy głos
   - 🔊 **Bardzo niski** — mega głęboki głos
   - 🎈 **Wysoki**
   - 🤖 **Robot**
   - 😈 **Demon**
   - 🐿️ **Wiewiórka**
   - 📻 **Radio**
   - 👽 **Kosmita**
   - 🙂 **Normalny**
7. Kliknij duży przycisk **▶ START**. START jeszcze raz sprawdza
   urządzenia i sam przełącza wyjście na **CABLE Input**, nawet jeśli
   wcześniej były wybrane głośniki. Bez kabla START się nie uruchomi
   na głośnikach.
8. Suwakami ustaw **wysokość głosu** (−12…+12 półtonów) i **echo**.
9. Przycisk **🎧 TESTUJ GŁOS** — mówisz do mikrofonu przez kilka sekund,
   a po 1–2 sekundach słyszysz w słuchawkach to, co powiedziałeś,
   wybranym głosem i z ustawionym echem. Test celowo nie idzie do
   CABLE Input/Discorda. Najpierw kliknij STOP, jeśli modulator działa
   na żywo.
10. Przycisk **● Nagrywaj WAV** nagrywa zmieniony głos do pliku `.wav`.

Zmiana głosu jest płynna (crossfade), a małe bloki audio sprawiają,
że głos słychać od razu, bez zacinania. Głos (np. **Hacker**) możesz
wybrać jeszcze przed START — przycisk od razu się zaznacza i świeci.

### Kolega na Discordzie słyszy normalny głos?

To prawie zawsze znaczy, że Discord bierze prawdziwy mikrofon zamiast
kabla. Sprawdź po kolei:

1. W BananVoice status pokazuje **WYJŚCIE NA DISCORD: CABLE Input**
   i modulator jest włączony przyciskiem START.
2. W Discordzie **Głos i wideo → Urządzenie wejściowe** jest ustawione
   na **CABLE Output**, a nie Realtek/Microphone Array.
3. W Discordzie wyłącz **Krisp** i **anulowanie echa**, jeśli efekt
   jest słaby.
4. Jeśli BananVoice pokazuje **BRAK KABLA**, kliknij
   **🚀 ZAINSTALUJ WSZYSTKO**, w instalatorze wybierz **Install Driver**
   i uruchom komputer ponownie.

## Gdy START albo TEST GŁOSU zgłosi błąd

BananVoice sam próbuje różnych ustawień karty dźwiękowej: częstotliwości
48000, 44100, 32000, 22050 i 16000 Hz, różnych kanałów i formatów,
i kolejnych wariantów CABLE Input, ale nigdy nie przełącza głosu na
głośniki. Status zawsze pokazuje postęp
albo błąd po polsku, a szczegóły zapisują się do pliku
**`bananvoice-log.txt`** obok `BananVoice.exe`.

Jeśli dalej nie działa:

1. Zamknij Discord/grę/przeglądarkę, które mogą trzymać mikrofon.
2. Sprawdź w Windows: **Ustawienia → Prywatność i zabezpieczenia →
   Mikrofon** — aplikacje muszą mieć dostęp do mikrofonu.
3. Kliknij **Odśwież urządzenia**. BananVoice sam ustawi
   **CABLE Input**; prawdziwy mikrofon Realtek może występować kilka
   razy, np. WASAPI i MME — spróbuj innego wariantu mikrofonu z listy.
4. Wyślij plik `bananvoice-log.txt` osobie, która pomaga Ci naprawić błąd.

## Budowanie ze źródeł

Wymagania: Python 3.11, `numpy`, `sounddevice`, `pyinstaller`.

```powershell
pip install pyinstaller==6.11.1 "numpy==1.26.4" "sounddevice==0.5.1"
python bananvoice.py --self-test
pyinstaller --onefile --windowed --name BananVoice --icon bananvoice.ico --add-data "bananvoice.ico;." --collect-all sounddevice bananvoice.py
```

Gotowy `BananVoice.exe` buduje też GitHub Actions
(`.github/workflows/build-exe.yml`) i publikuje do Releases v1.0.
Self-test sprawdza efekty DSP bez mikrofonu.
