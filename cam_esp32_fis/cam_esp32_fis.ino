// ============================================================
//  BabyCam ESP32-CAM (AI Thinker + OV5640)
//  Server TCP pe portul 8888 care vorbeste protocolul din protocol.py:
//  MAGIC (AA 55) + TIP (1 B) + LUNGIME (4 B little-endian) + DATE
// ============================================================
#include <esp_camera.h>
#include <WiFi.h>
#include <esp_http_server.h>

// --- configurare ---
#define FW_VERSION       "1.1"
#define AP_SSID          "CAM1"
#define AP_PASS          "12345678"     // minim 8 caractere
#define CAM_PASSWORD     "babycam123"   // aceeasi ca in backend.py (pana la imperechere, T8)
#define TCP_PORT         8888

#define SOUND_PIN        13             // KY-037 D0 (senzorul alimentat la 3V3)
#define SOUND_ACTIVE     HIGH           // nivelul lui D0 cand LED-ul senzorului e aprins
#define SOUND_HOLD_MS    600            // tine "sunet" activ 600 ms dupa ultimul impuls
#define SOUND_PERIOD_MS  250            // un pachet SOUND la 250 ms

#define FLASH_PIN        4              // LED-ul alb de pe placa
#define FLASH_LEDC_CH    7              // canal PWM separat de cel al camerei (0)
#define FRAME_MIN_MS     66             // maxim ~15 cadre/s

// --- pinii camerei (AI Thinker) ---
#define PWDN_GPIO_NUM  32
#define RESET_GPIO_NUM -1
#define XCLK_GPIO_NUM  0
#define SIOD_GPIO_NUM  26
#define SIOC_GPIO_NUM  27
#define Y9_GPIO_NUM    35
#define Y8_GPIO_NUM    34
#define Y7_GPIO_NUM    39
#define Y6_GPIO_NUM    36
#define Y5_GPIO_NUM    21
#define Y4_GPIO_NUM    19
#define Y3_GPIO_NUM    18
#define Y2_GPIO_NUM    5
#define VSYNC_GPIO_NUM 25
#define HREF_GPIO_NUM  23
#define PCLK_GPIO_NUM  22

// --- protocol (identic cu protocol.py) ---
const uint8_t MAGIC0 = 0xAA, MAGIC1 = 0x55;
const uint8_t MSG_AUTH = 0x01, MSG_HELLO = 0x02, MSG_FRAME = 0x03, MSG_SOUND = 0x04,
              MSG_ACK = 0x05, MSG_FLASH = 0x06, MSG_STREAM = 0x07, MSG_PING = 0x09, MSG_PONG = 0x0A;
const uint32_t MAX_RX_PAYLOAD = 256;    // comenzile primite sunt mici

// --- stare globala ---
camera_config_t cam;                    // global -> pus automat pe zero
bool cameraOk = false;
String camSerial;
httpd_handle_t controller = NULL;

WiFiServer tcpServer(TCP_PORT);
WiFiClient app;                         // aplicatia conectata (una singura)
bool authenticated = false;
bool streaming = false;

uint8_t rxBuf[7 + MAX_RX_PAYLOAD];
size_t rxLen = 0;

uint32_t lastSoundSent = 0;
uint32_t lastSoundTrigger = 0;
uint32_t lastFrameSent = 0;

// --- setari imagine (se pot schimba din Serial Monitor: L, W, +, -) ---
int lencOn = 1;        // corectia de umbrire a lentilei: 1 pornita, 0 oprita
int wbMode = 0;        // balans de alb: 0 auto, 1 soare, 2 innorat, 3 birou, 4 acasa
int saturation = -1;   // saturatie -2..2 (-1 = culori putin mai stinse)
uint8_t flashLevel = 0;               // 0 = stins, altfel intensitatea blitzului (0..255)
#define FLASH_TEST_LEVEL 220          // intensitatea pentru comanda F din Serial Monitor

void setFlash(uint8_t level) {
  flashLevel = level;
  ledcWrite(FLASH_PIN, level);
}

// ============================================================
//  HTTP /capture (pastrat pentru depanare din browser)
// ============================================================
esp_err_t handler(httpd_req_t *req) {
  camera_fb_t *fb = esp_camera_fb_get();
  if (fb == NULL) {
    httpd_resp_send_500(req);
    return ESP_FAIL;
  }
  httpd_resp_set_type(req, "image/jpeg");
  esp_err_t by = httpd_resp_send(req, (const char *)fb->buf, fb->len);
  esp_camera_fb_return(fb);
  return by;
}

// ============================================================
//  Protocol TCP
// ============================================================
bool sendPacket(uint8_t type, const uint8_t *payload, uint32_t len) {
  if (!app || !app.connected()) return false;
  uint8_t h[7] = { MAGIC0, MAGIC1, type,
                   (uint8_t)(len & 0xFF), (uint8_t)((len >> 8) & 0xFF),
                   (uint8_t)((len >> 16) & 0xFF), (uint8_t)((len >> 24) & 0xFF) };
  if (app.write(h, 7) != 7) return false;
  if (len > 0 && app.write(payload, len) != len) return false;
  return true;
}

void dropClient(const char *why) {
  if (app) app.stop();
  authenticated = false;
  streaming = false;
  rxLen = 0;
  setFlash(0);
  Serial.printf("[TCP] client deconectat: %s\n", why);
}

void handlePacket(uint8_t type, const uint8_t *p, uint32_t len) {
  // Pana la AUTH corect nu acceptam nimic altceva
  if (!authenticated) {
    if (type != MSG_AUTH) return;
    size_t pwLen = strlen(CAM_PASSWORD);
    if (len == pwLen && memcmp(p, CAM_PASSWORD, pwLen) == 0) {
      authenticated = true;
      String hello = String("v") + FW_VERSION + ";" + camSerial;   // ex: "v1.1;CAM-3F1A"
      sendPacket(MSG_HELLO, (const uint8_t *)hello.c_str(), hello.length());
      Serial.println("[TCP] AUTH corect -> HELLO trimis");
    } else {
      dropClient("parola gresita");
    }
    return;
  }

  switch (type) {
    case MSG_STREAM:
      streaming = (len >= 1 && p[0] == 1);
      Serial.printf("[TCP] stream %s\n", streaming ? "PORNIT" : "OPRIT");
      break;
    case MSG_FLASH: {
      uint8_t on = (len >= 1) ? p[0] : 0;
      uint8_t intensity = (len >= 2) ? p[1] : 200;
      setFlash(on ? intensity : 0);
      sendPacket(MSG_ACK, NULL, 0);
      Serial.printf("[TCP] blitz %s (%u)\n", on ? "ON" : "OFF", intensity);
      break;
    }
    case MSG_PING:
      sendPacket(MSG_PONG, NULL, 0);
      break;
    default:
      break;   // PONG, CONFIG sau tipuri necunoscute: ignorate
  }
}

// Taie bufferul in pachete, la fel ca _parse_buffer din backend.py
void parseRx() {
  while (true) {
    size_t start = 0;
    bool found = false;
    for (start = 0; start + 1 < rxLen; start++) {
      if (rxBuf[start] == MAGIC0 && rxBuf[start + 1] == MAGIC1) { found = true; break; }
    }
    if (!found) {
      // pastram ultimul byte daca poate fi inceputul lui AA 55
      if (rxLen > 0 && rxBuf[rxLen - 1] == MAGIC0) { rxBuf[0] = MAGIC0; rxLen = 1; }
      else rxLen = 0;
      return;
    }
    if (start > 0) { memmove(rxBuf, rxBuf + start, rxLen - start); rxLen -= start; }
    if (rxLen < 7) return;

    uint8_t type = rxBuf[2];
    uint32_t len = (uint32_t)rxBuf[3] | ((uint32_t)rxBuf[4] << 8) |
                   ((uint32_t)rxBuf[5] << 16) | ((uint32_t)rxBuf[6] << 24);
    if (len > MAX_RX_PAYLOAD) {             // antet corupt: sarim peste AA 55
      memmove(rxBuf, rxBuf + 2, rxLen - 2);
      rxLen -= 2;
      continue;
    }
    size_t total = 7 + len;
    if (rxLen < total) return;              // pachet incomplet: asteptam

    handlePacket(type, rxBuf + 7, len);
    if (rxLen < total) { rxLen = 0; return; }   // clientul a fost deconectat in handlePacket
    memmove(rxBuf, rxBuf + total, rxLen - total);
    rxLen -= total;
  }
}

void readFromApp() {
  while (app && app.available() > 0) {
    int c = app.read();
    if (c < 0) break;
    rxBuf[rxLen++] = (uint8_t)c;
    if (rxLen == sizeof(rxBuf)) parseRx();
  }
  parseRx();
}

void handleTcp() {
  // conexiune noua -> inlocuieste clientul vechi (ex. aplicatia s-a reconectat)
  WiFiClient incoming = tcpServer.accept();
  if (incoming) {
    if (app) { app.stop(); Serial.println("[TCP] client vechi inlocuit"); }
    app = incoming;
    app.setNoDelay(true);
    authenticated = false;
    streaming = false;
    rxLen = 0;
    Serial.printf("[TCP] client conectat: %s\n", app.remoteIP().toString().c_str());
  }

  if (!app) return;
  if (!app.connected()) { dropClient("conexiune inchisa"); return; }

  readFromApp();
  if (!app || !authenticated) return;

  uint32_t now = millis();

  // SOUND: 100 daca senzorul a declansat in ultimele SOUND_HOLD_MS, altfel 0
  if (now - lastSoundSent >= SOUND_PERIOD_MS) {
    lastSoundSent = now;
    uint8_t level = (lastSoundTrigger != 0 && now - lastSoundTrigger < SOUND_HOLD_MS) ? 100 : 0;
    if (!sendPacket(MSG_SOUND, &level, 1)) { dropClient("trimitere SOUND esuata"); return; }
  }

  // FRAME: doar cat timp ecranul Camera e deschis
  if (streaming && cameraOk && now - lastFrameSent >= FRAME_MIN_MS) {
    lastFrameSent = now;
    camera_fb_t *fb = esp_camera_fb_get();
    if (fb != NULL) {
      bool ok = sendPacket(MSG_FRAME, fb->buf, fb->len);
      esp_camera_fb_return(fb);
      if (!ok) dropClient("trimitere FRAME esuata");
    }
  }
}

// ============================================================
//  setup / loop
// ============================================================
void setup() {
  Serial.begin(921600);
  delay(1000);
  Serial.println("=== START ===");
  Serial.printf("PSRAM: %d\n", psramFound());

  // serial unic din adresa MAC, ex. CAM-3F1A
  uint64_t mac = ESP.getEfuseMac();
  char s[16];
  snprintf(s, sizeof(s), "CAM-%02X%02X", (uint8_t)(mac >> 32), (uint8_t)(mac >> 40));
  camSerial = s;
  Serial.printf("Serial camera: %s, firmware v%s\n", camSerial.c_str(), FW_VERSION);

  // --- senzor de sunet si blitz ---
  pinMode(SOUND_PIN, INPUT_PULLDOWN);   // fara senzor montat citeste LOW (fara alarme false)
  if (!ledcAttachChannel(FLASH_PIN, 5000, 8, FLASH_LEDC_CH)) Serial.println("Blitz: PWM nu a pornit");
  ledcWrite(FLASH_PIN, 0);

  // --- pinii de date (D0..D7 = Y2..Y9) ---
  cam.pin_d0 = Y2_GPIO_NUM;
  cam.pin_d1 = Y3_GPIO_NUM;
  cam.pin_d2 = Y4_GPIO_NUM;
  cam.pin_d3 = Y5_GPIO_NUM;
  cam.pin_d4 = Y6_GPIO_NUM;
  cam.pin_d5 = Y7_GPIO_NUM;
  cam.pin_d6 = Y8_GPIO_NUM;
  cam.pin_d7 = Y9_GPIO_NUM;
  // --- pinii de control ---
  cam.pin_xclk     = XCLK_GPIO_NUM;
  cam.pin_pclk     = PCLK_GPIO_NUM;
  cam.pin_vsync    = VSYNC_GPIO_NUM;
  cam.pin_href     = HREF_GPIO_NUM;
  cam.pin_sccb_sda = SIOD_GPIO_NUM;
  cam.pin_sccb_scl = SIOC_GPIO_NUM;
  cam.pin_pwdn     = PWDN_GPIO_NUM;
  cam.pin_reset    = RESET_GPIO_NUM;
  // --- ceas, format, memorie ---
  cam.xclk_freq_hz = 20000000;
  cam.ledc_timer   = LEDC_TIMER_0;
  cam.ledc_channel = LEDC_CHANNEL_0;
  cam.pixel_format = PIXFORMAT_JPEG;
  cam.frame_size   = FRAMESIZE_VGA;
  cam.jpeg_quality = 12;
  cam.fb_count     = 2;
  cam.fb_location  = CAMERA_FB_IN_PSRAM;
  cam.grab_mode    = CAMERA_GRAB_LATEST;

  esp_err_t err = esp_camera_init(&cam);
  if (err != ESP_OK) {
    // continuam fara camera: aplicatia primeste tot HELLO si SOUND
    Serial.printf("Eroare camera: 0x%x\n", err);
  } else {
    cameraOk = true;
    Serial.println("Camera e brici");
    sensor_t *sen = esp_camera_sensor_get();
    sen->set_lenc(sen, lencOn);
    sen->set_whitebal(sen, 1);
    sen->set_awb_gain(sen, 1);
    sen->set_wb_mode(sen, wbMode);
    sen->set_saturation(sen, saturation);
    Serial.printf("PID: 0x%x\n", sen->id.PID);
    for (int i = 0; i < 15; i++) {            // aruncam primele cadre: balansul de alb se aseaza
      camera_fb_t *fb = esp_camera_fb_get();
      if (fb != NULL) esp_camera_fb_return(fb);
      delay(50);
    }
  }

  // --- reteaua Wi-Fi proprie ---
  if (WiFi.softAP(AP_SSID, AP_PASS)) Serial.println("merje");
  else Serial.println("nu merje");
  Serial.println(WiFi.softAPIP());

  // --- server TCP pentru aplicatie ---
  tcpServer.begin();
  Serial.printf("Server TCP pe portul %d\n", TCP_PORT);

  // --- server HTTP /capture (depanare) ---
  if (cameraOk) {
    httpd_config_t config = HTTPD_DEFAULT_CONFIG();
    if (httpd_start(&controller, &config) == ESP_OK) {
      httpd_uri_t ruta = {};
      ruta.uri      = "/capture";
      ruta.method   = HTTP_GET;
      ruta.handler  = handler;
      ruta.user_ctx = NULL;
      if (httpd_register_uri_handler(controller, &ruta) == ESP_OK) Serial.println("ruta /capture ok");
    }
  }
}

void loop() {
  // senzorul de sunet da impulsuri scurte: il citim la fiecare tura
  if (digitalRead(SOUND_PIN) == SOUND_ACTIVE) lastSoundTrigger = millis();

  handleTcp();

  // protocolul serial vechi (Python trimite 'C') ramane pentru depanare
  if (Serial.available() > 0) {
    char caract = Serial.read();
    if (caract == 'C' && cameraOk) {
      camera_fb_t *fb = esp_camera_fb_get();
      if (fb != NULL) {
        Serial.printf("IMG:%u\n", fb->len);
        Serial.write(fb->buf, fb->len);
        esp_camera_fb_return(fb);
      }
    }

    // test blitz din Serial Monitor, fara aplicatie
    if (caract == 'F') {
      setFlash(flashLevel ? 0 : FLASH_TEST_LEVEL);
      Serial.printf("[IMG] blitz %s (%u)\n", flashLevel ? "ON" : "OFF", flashLevel);
    }

    // reglaj imagine din Serial Monitor, fara re-upload
    sensor_t *sen = cameraOk ? esp_camera_sensor_get() : NULL;
    if (sen != NULL) {
      if (caract == 'L') { lencOn = !lencOn; sen->set_lenc(sen, lencOn); }
      else if (caract == 'W') { wbMode = (wbMode + 1) % 5; sen->set_wb_mode(sen, wbMode); }
      else if (caract == '+' && saturation < 2) sen->set_saturation(sen, ++saturation);
      else if (caract == '-' && saturation > -2) sen->set_saturation(sen, --saturation);
      if (caract == 'L' || caract == 'W' || caract == '+' || caract == '-')
        Serial.printf("[IMG] lenc=%d wb_mode=%d saturatie=%d\n", lencOn, wbMode, saturation);
    }
  }
}
