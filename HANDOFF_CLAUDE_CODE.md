# BabyCam ESP32-CAM — context pentru Claude Code

Monitor video-audio pe baterie: o cameră ESP32-CAM își face propria rețea Wi-Fi, iar aplicația Kivy (Python) se conectează **direct** la ea prin **TCP pe portul 8888**, cu un protocol binar propriu. Nu există server separat: `backend.py` e un modul **din aplicație**, care rulează pe un fir de execuție separat.

Autor: Andrei. Limba de lucru: română. Data: 20 decembrie 2026.

---

## 1. Problema curentă (de reparat întâi)

**Simptom:** aplicația afișează „Error23” peste tot, adică `backend.connected` rămâne `False` (nu sosește `HELLO`).

**Ce e sigur:**
- Firmware-ul nou se compilează (1 014 229 bytes) și a fost încărcat pe placă.
- Aplicația + simulatorul (`simulator_camera.py`) funcționează împreună: conectare, HELLO cu serial, cadre JPEG valide, sunet, blitz cu ACK — testat.
- Parsarea în Python a pachetelor în formatul trimis de firmware (HELLO `"v1.1;CAM-3F1A"`, SOUND de 1 byte) a fost testată.

**Ce NU e verificat încă:** firmware-ul pe placă reală vorbind cu aplicația.

**Cauza găsită (20 decembrie):** în repo (`~/.fis/Aplicatii_FIS`, branch `main`), `main.py` era varianta **HTTP** (cerea `http://192.168.4.1/status` JSON, stream MJPEG pe portul 81 și `/flash`), pe care firmware-ul nu le are. Varianta cu `backend.py` (TCP 8888) a fost copiată în repo, împreună cu firmware-ul nou, simulatorul și `buildozer.spec`. Modificările nu sunt încă commit-uite.

**Ipoteze inițiale, în ordinea probabilității:**
1. Se rulează **altă copie** a aplicației. Proiectul de lucru pare să fie în `C:\Users\andre\.fis\Aplicatii_FIS\`, iar modificările sunt în `Downloads\Aplicatii_FIS-main\`. În copia veche `ESP32_HOST = "127.0.0.1"` (simulatorul). Verifică: `main.py` trebuie să aibă `ESP32_HOST = os.environ.get("BABYCAM_HOST", "192.168.4.1")`, iar variabila de mediu `BABYCAM_HOST` să NU fie setată la `127.0.0.1`.
2. Laptopul nu e conectat la rețeaua `CAM1` (parolă `12345678`) sau Windows a revenit singur pe altă rețea fără internet. `ipconfig` trebuie să arate `192.168.4.x`.
3. Placa rulează încă firmware-ul vechi (HTTP). Serial Monitor (921600, după RST) trebuie să arate `Server TCP pe portul 8888`.
4. AUTH respins: parola din firmware (`CAM_PASSWORD "babycam123"`) trebuie să fie identică cu `BabyCamBackend(password=...)`.

**Instrumente de diagnostic deja adăugate:**
- `backend.py` afișează acum în terminal: `[backend] ma conectez la socket://...`, `conexiune TCP deschisa`, `HELLO primit: ...` sau `conexiune pierduta: <eroare>`.
- Firmware-ul afișează în Serial Monitor: `[TCP] client conectat`, `[TCP] AUTH corect -> HELLO trimis`, `[TCP] stream PORNIT/OPRIT`, `[TCP] blitz ON/OFF`, `[TCP] client deconectat: <motiv>`.
- Test rapid de rețea, fără aplicație: `python -c "import socket; socket.create_connection(('192.168.4.1',8888),3); print('ok')"`.

Interpretare: dacă terminalul arată `ma conectez la socket://127.0.0.1:8888` → ipoteza 1. Dacă arată timeout la `192.168.4.1` → ipoteza 2 sau 3. Dacă placa arată `client conectat` dar nu `AUTH corect` → ipoteza 4.

---

## 2. Hardware

| Componentă | Detalii |
|---|---|
| Placă | ESP32-CAM **AI Thinker** pe placa de programare cu USB (CH340G), port COM3 |
| Senzor | **OV5640** (PID 0x5640), probabil fără filtru IR (imagine cu tentă mov) |
| Sunet | KY-037, **doar ieșirea digitală D0** pe **GPIO 13**, alimentat la **3V3** (nu 5V). Încă nemontat |
| Blitz | LED-ul alb de pe placă, **GPIO 4** |
| Alimentare | 18650 → TP4056 → întrerupător → MT3608 reglat la **5,0 V** → pin 5V. Condensator 470–1000 µF pe 5V. Nemontat încă |

**Limitări hardware importante:**
- Cu Wi-Fi pornit, ESP32-CAM **nu are pin analogic liber** (ADC2 e ocupat de Wi-Fi, ADC1 de cameră). Deci: sunetul e doar 0/100 și **bateria nu poate fi măsurată** fără modificare hardware. Aplicația nu trebuie să afișeze valori inventate.
- Nu folosi GPIO 12 pentru senzor (pin de boot). GPIO 12–15 și 4 sunt și pe cardul microSD: nu folosi card.

## 3. Setări Arduino

- Pachet: **esp32 by Espressif Systems** 3.3.x (nu „Arduino ESP32 Boards”).
- Placă: **AI Thinker ESP32-CAM**. Partition Scheme: **Huge APP (3MB No OTA/1MB SPIFFS)**. PSRAM: Enabled. **Core Debug Level: None** (logurile ar strica protocolul serial). Upload Speed 460800 (115200 dacă dă erori).
- Upload: dacă apare `Wrong boot mode` → ține IO0, apasă RST, eliberează IO0, apoi Upload. După upload: RST fără IO0.
- Alternativă la IDE lent: `arduino-cli compile --fqbn esp32:esp32:esp32cam:PartitionScheme=huge_app,DebugLevel=none cam_esp32_fis` și `arduino-cli upload --fqbn esp32:esp32:esp32cam -p COM3 cam_esp32_fis`.

## 4. Fișierele proiectului

| Fișier | Rol |
|---|---|
| `cam_esp32_fis/cam_esp32_fis.ino` | Firmware nou (v1.1): SoftAP `CAM1`, server TCP 8888, protocolul de mai jos, `/capture` HTTP pe portul 80 și protocolul serial `C` păstrate pentru depanare |
| `cam_esp32_fis_http_backup.txt` | Firmware-ul vechi (doar HTTP), copie de siguranță |
| `protocol.py` | Constantele protocolului și `pack_message` |
| `backend.py` | `BabyCamBackend`: conectare `socket://IP:8888` prin pyserial, AUTH, citire, parsare, dispecer, PING la 2 s de liniște, timeout 6 s, reconectare după 1,5 s; `CryDetector` (prag 65, 2 s, pauză 10 s) |
| `main.py` | Aplicația Kivy (design din Figma): Start, Home (sunet, baterie, grafice), Camera (video, blitz) |
| `simulator_camera.py` | Server TCP care imită placa, pe 127.0.0.1:8888, parola `babycam123` |
| `buildozer.spec` | Build APK (reparat: `pillow`, `pyserial`, extensia `ttf`) |
| `cam_esp32_fis/scrip_py` | Scriptul vechi: o poză prin USB serial (`C` → `IMG:<len>\n` + JPEG) |

Pentru simulator: setează `BABYCAM_HOST=127.0.0.1` înainte de `python main.py`.

## 5. Protocolul TCP (sursa de adevăr: `protocol.py`)

Pachet: `AA 55` (2 B) + tip (1 B) + lungime (4 B, **little-endian**) + date. Antet = 7 bytes.

| Tip | Direcție | Date |
|---|---|---|
| `0x01` AUTH | app → cameră | parola (UTF-8). Greșită → camera închide conexiunea |
| `0x02` HELLO | cameră → app | `"v<fw>;<serial>"`, ex. `"v1.1;CAM-3F1A"` (serial din MAC) |
| `0x03` FRAME | cameră → app | un JPEG complet (`FF D8 … FF D9`), doar cât STREAM e pornit, max ~15/s |
| `0x04` SOUND | cameră → app | 1 B nivel (0 sau 100), la 250 ms; opțional baterie % + tensiune×100 (uint16 LE) — placa reală NU le trimite |
| `0x05` ACK | cameră → app | gol, confirmă FLASH |
| `0x06` FLASH | app → cameră | on/off (1 B) + intensitate (1 B) |
| `0x07` STREAM | app → cameră | 1 = start, 0 = stop |
| `0x08` CONFIG | app → cameră | definit, neimplementat |
| `0x09`/`0x0A` PING/PONG | ambele | gol |

Firmware-ul ține „sunet = 100” încă 600 ms după ultimul impuls al senzorului; altfel `CryDetector` se resetează între impulsuri și nu dă alertă niciodată.

## 6. Lecții învățate (capcane reale întâlnite)

**ESP32 / C++**
- Structurile **locale** (`httpd_uri_t`, `wifi_config_t`) se inițializează cu `= {}`. Fără asta: crash cu `EXCVADDR: 0xffffffff` (câmpurile ascunse pentru WebSocket conțin gunoi). Structurile globale sunt deja zero.
- În afara funcțiilor doar declari; un apel global (ex. `esp_err_t t = esp_camera_init(&cam);`) rulează **înainte** de `setup()`.
- Nu da unui `#define` numele unui câmp de structură (`#define xclk_freq_hz ...` strică `cam.xclk_freq_hz`).
- Fiecare `esp_camera_fb_get()` reușit cere `esp_camera_fb_return()`, apelat **după** ce ai terminat de trimis datele. Lipsa lui → `fb` NULL după exact `fb_count` poze.
- `fb_count = 2` cu `CAMERA_GRAB_LATEST` (sau 1 cu `WHEN_EMPTY`).
- **XCLK 20 MHz** pentru OV5640. La 10 MHz imaginile ies corupte (bandă sus, bloc plat).
- Mesajul repetat `probe device timeout ... xfer_timeout_ms and pull-ups` = senzorul nu răspunde pe I2C (panglică sau init apelat cu config gol).
- `loop()` nu trebuie să aibă `return` timpuriu (ex. `if (Serial.available()==0) return;`) dacă după el urmează alt cod.
- `Serial.read()` întoarce -1 când nu e nimic; verifică `Serial.available() > 0` (niciodată `< 0`).
- Parola SoftAP: minim 8 caractere, altfel `WiFi.softAP` eșuează. Numele rețelei trebuie să fie unic (nu cel al rețelei clădirii).
- Placa repornește (`Brownout`) la vârfurile de curent Wi-Fi dacă alimentarea e slabă.
- Canalul LEDC 0 / timer 0 e folosit de camera (XCLK); blitzul folosește `ledcAttachChannel(4, 5000, 8, 7)`.

**Python / pyserial**
- Pachetul se numește `pyserial` (nu `serial`). JWT: `pyjwt` (nu `jwt`).
- La placa cu CH340, setează `dtr=False`, `rts=False` **înainte** de `open()`, altfel placa se resetează.
- `readline()` doar pentru antete text; datele binare se citesc cu `read(lungime)`.
- Un port COM poate fi deschis de un singur program (închide Serial Monitor).
- Serial Monitor din Arduino IDE se blochează la date binare.

**Rețea**
- Pe telefon, cu datele mobile pornite, cererile către rețeaua camerei (fără internet) pot pleca pe rețeaua mobilă.
- ESP32 se conectează doar la Wi-Fi de 2,4 GHz.

## 7. Probleme cunoscute rămase

- Rezolvat (20 dec.): decodarea cadrelor se face pe un fir separat (`CameraScreen._decode_worker`, cu `draft` + BILINEAR, ~35 ms/cadru); interfața doar copiază pixelii.
- Rezolvat (20 dec.): alertele de plâns sunt citite centralizat (`ESPCameraApp._poll_alerts` → `app.alert_text`), rămân afișate 10 s și apar pe ambele ecrane; înainte erau suprascrise de nivelul de sunet după 250 ms.
- Rezolvat (20 dec.): timeout ACK blitz 1,5 s (placa poate fi ocupată cu trimiterea unui cadru).
- Graficul de sunet presupune niveluri 0–100 continue; senzorul dă doar 0/100 („Moderate” nu apare).
- `buildozer.spec`: titlul „My Application”, pachetul `myapp`.
- Imagine cu tentă mov (probabil modul fără filtru IR); setări aplicate: `set_lenc`, `set_whitebal`, `set_awb_gain` pe 1, `set_wb_mode` 0.
- Netestat pe placa reală: lanțul complet firmware ↔ aplicație (testat doar cu simulatorul).

## 8. Ce urmează

1. **Repară conexiunea** (secțiunea 1) și testează pe placa reală: Home „Active”, video pe ecranul Camera, blitz.
2. **T8 — o cameră nominală pentru fiecare client (împerechere):**
   - pe placă: serial (deja din MAC) + parolă Wi-Fi și secret unice, generate o dată și salvate în NVS (`Preferences`); SSID unic, ex. `BabyCam-3F1A`;
   - în aplicație: ecran de împerechere (serial + secret, eventual QR), salvare locală (`JsonStore`), AUTH cu secretul camerei, **verificarea serialului din HELLO** (alt serial → deconectare);
   - resetare împerechere (buton lung pe cameră sau comandă din aplicație);
   - simulator cu serial și secret configurabile.
4. APK cu Buildozer (WSL/Linux) și test pe telefon.

**Restricții:** păstrează arhitectura directă (fără server separat) și compatibilitatea dintre `protocol.py`, `backend.py`, `simulator_camera.py` și firmware. Orice câmp nou de protocol se schimbă în toate patru.
