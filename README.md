# 🍌🎙️ BananVoice — modulator głosu

Modulator głosu na żywo na Windows. Mówisz do mikrofonu, a głos wychodzi
zmieniony — płynnie, bez zacinania i trzasków.

![Ikona BananVoice](bananvoice.png)

![Nowoczesne ciemne GUI BananVoice](podglad-gui.png)

## Pobieranie

Pobierz **BananVoice.exe** z Releases v1.0 i uruchom. Nie trzeba nic instalować.

## Jak używać

1. Wybierz **mikrofon** i **wyjście** (słuchawki/głośniki albo wirtualny kabel).
2. Kliknij duży przycisk **▶ START**.
3. Wybierz głos dużym przyciskiem:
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
4. Suwakami ustaw **wysokość głosu** (−12…+12 półtonów) i **echo**.
5. Przycisk **🎧 TESTUJ GŁOS** — mówisz do mikrofonu przez kilka sekund,
   a po 1–2 sekundach słyszysz w słuchawkach to, co powiedziałeś,
   wybranym głosem i z ustawionym echem. Najpierw kliknij STOP,
   jeśli modulator działa na żywo.
6. Przycisk **● Nagrywaj WAV** nagrywa zmieniony głos do pliku `.wav`.

Zmiana głosu jest płynna (crossfade), a małe bloki audio sprawiają,
że głos słychać od razu, bez zacinania. Głos (np. **Hacker**) możesz
wybrać jeszcze przed START — przycisk od razu się zaznacza i świeci.

## Gdy START albo TEST GŁOSU zgłosi błąd

BananVoice sam próbuje różnych ustawień karty dźwiękowej: częstotliwości
48000, 44100, 32000, 22050 i 16000 Hz, różnych kanałów i formatów,
a na końcu domyślnych urządzeń Windows. Status zawsze pokazuje postęp
albo błąd po polsku, a szczegóły zapisują się do pliku
**`bananvoice-log.txt`** obok `BananVoice.exe`.

Jeśli dalej nie działa:

1. Zamknij Discord/grę/przeglądarkę, które mogą trzymać mikrofon.
2. Sprawdź w Windows: **Ustawienia → Prywatność i zabezpieczenia →
   Mikrofon** — aplikacje muszą mieć dostęp do mikrofonu.
3. Kliknij **Odśwież urządzenia** i wybierz mikrofon/wyjście jeszcze raz
   (ten sam Realtek może występować kilka razy, np. WASAPI i MME —
   spróbuj innego wariantu z listy).
4. Wyślij plik `bananvoice-log.txt` osobie, która pomaga Ci naprawić błąd.

## Discord i gry — potrzebny VB-CABLE

Sam BananVoice zmienia głos i wysyła go na wybrane wyjście. Żeby Discord
albo gra słyszały zmieniony głos, potrzebny jest darmowy wirtualny kabel
**VB-CABLE**:

1. Zainstaluj VB-CABLE ze strony <https://vb-audio.com/Cable/>
   i zrestartuj komputer.
2. W BananVoice jako **Wyjście** wybierz **CABLE Input** i kliknij **START**.
3. W Discordzie: **Ustawienia → Głos i wideo → Urządzenie wejściowe**
   wybierz **CABLE Output**.
4. Mów do mikrofonu — znajomi usłyszą zmieniony głos. 🎉

Bez VB-CABLE głos słychać tylko w słuchawkach/głośnikach wybranych
jako wyjście (np. do nagrywania albo zabawy).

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
