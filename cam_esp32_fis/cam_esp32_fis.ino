#include <esp_camera.h>
#include <WiFi.h>
#include <esp_http_server.h>
#include <Preferences.h>
#include <ESPmDNS.h>
#include <lwip/sockets.h>

#define FW_VERSION       "1.2"
#define AP_SSID          "CAM1"
#define AP_PASS          "12345678"
#define CAM_PASSWORD     "babycam123"
#define TCP_PORT         8888

#define MDNS_NAME        "babycam"
#define STA_TIMEOUT_MS   15000
#define STA_RETRY_MS     60000

#define SOUND_PIN        13
#define SOUND_ACTIVE     HIGH
#define SOUND_HOLD_MS    600
#define SOUND_PERIOD_MS  250

#define FLASH_PIN        4
#define FLASH_LEDC_CH    7
#define FRAME_MIN_MS     66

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

const uint8_t MAGIC0 = 0xAA, MAGIC1 = 0x55;
const uint8_t MSG_AUTH = 0x01, MSG_HELLO = 0x02, MSG_FRAME = 0x03, MSG_SOUND = 0x04,
              MSG_ACK = 0x05, MSG_FLASH = 0x06, MSG_STREAM = 0x07, MSG_PING = 0x09, MSG_PONG = 0x0A;
const uint32_t MAX_RX_PAYLOAD = 256;

camera_config_t cam;
bool cameraOk = false;
String camSerial;
httpd_handle_t controller = NULL;

WiFiServer tcpServer(TCP_PORT);
WiFiClient app;
bool authenticated = false;
bool streaming = false;

uint8_t rxBuf[7 + MAX_RX_PAYLOAD];
size_t rxLen = 0;

uint32_t lastSoundSent = 0;
uint32_t lastSoundTrigger = 0;
uint32_t lastFrameSent = 0;

int lencOn = 1;
int wbMode = 0;
int saturation = -1;
uint8_t flashLevel = 0;
#define FLASH_TEST_LEVEL 220

void setFlash(uint8_t level) {
  flashLevel = level;
  ledcWrite(FLASH_PIN, level);
}

Preferences prefs;
String staSsid, staPass;
wl_status_t lastStaStatus = WL_IDLE_STATUS;
bool staTrying = false;
uint32_t staTryStart = 0;
uint32_t lastStaRetry = 0;

String staIp() {
  return (WiFi.status() == WL_CONNECTED) ? WiFi.localIP().toString() : String("");
}

void loadWifiConfig() {
  prefs.begin("wifi", true);
  staSsid = prefs.getString("ssid", "");
  staPass = prefs.getString("pass", "");
  prefs.end();
}

void saveWifiConfig(const String &ssid, const String &pass) {
  prefs.begin("wifi", false);
  prefs.putString("ssid", ssid);
  prefs.putString("pass", pass);
  prefs.end();
}

void startWifi() {
  WiFi.mode(WIFI_AP_STA);
  WiFi.setSleep(false);
  if (WiFi.softAP(AP_SSID, AP_PASS)) Serial.println("merje");
  else Serial.println("nu merje");
  Serial.println(WiFi.softAPIP());

  loadWifiConfig();
  if (staSsid.length() == 0) {
    Serial.println("[WIFI] nicio retea de acasa salvata: doar CAM1 (setare: http://192.168.4.1/wifi)");
  } else {
    Serial.printf("[WIFI] ma conectez la \"%s\" ", staSsid.c_str());
    WiFi.begin(staSsid.c_str(), staPass.c_str());
    uint32_t start = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - start < STA_TIMEOUT_MS) {
      delay(500);
      Serial.print(".");
    }
    Serial.println();
    if (WiFi.status() == WL_CONNECTED) {
      WiFi.setAutoReconnect(true);
      Serial.printf("[WIFI] conectat: IP %s, semnal %d dBm\n", WiFi.localIP().toString().c_str(), WiFi.RSSI());
    } else {
      WiFi.setAutoReconnect(false);
      WiFi.disconnect(false);
      lastStaRetry = millis();
      Serial.println("[WIFI] nu m-am putut conecta: raman pe CAM1, reincerc peste 60 s");
    }
  }
  lastStaStatus = WiFi.status();

  if (MDNS.begin(MDNS_NAME)) {
    MDNS.addService("babycam", "tcp", TCP_PORT);
    Serial.printf("[WIFI] nume in retea: %s.local\n", MDNS_NAME);
  }
}

void checkWifi() {
  uint32_t now = millis();
  wl_status_t st = WiFi.status();
  if (st != lastStaStatus) {
    wl_status_t prev = lastStaStatus;
    lastStaStatus = st;
    if (st == WL_CONNECTED) {
      WiFi.setAutoReconnect(true);
      staTrying = false;
      Serial.printf("[WIFI] conectat: IP %s\n", WiFi.localIP().toString().c_str());
    } else if (prev == WL_CONNECTED) {
      Serial.println("[WIFI] retea de acasa pierduta, placa se reconecteaza singura");
    }
  }
  if (staSsid.length() == 0 || st == WL_CONNECTED || WiFi.getAutoReconnect()) return;

  if (staTrying && now - staTryStart > STA_TIMEOUT_MS) {
    WiFi.disconnect(false);
    staTrying = false;
    lastStaRetry = now;
    Serial.println("[WIFI] tot nu merge, reincerc peste 60 s");
  } else if (!staTrying && now - lastStaRetry > STA_RETRY_MS && WiFi.softAPgetStationNum() == 0) {
    staTrying = true;
    staTryStart = now;
    WiFi.begin(staSsid.c_str(), staPass.c_str());
    Serial.printf("[WIFI] reincerc \"%s\"\n", staSsid.c_str());
  }
}

bool fromCam1(httpd_req_t *req) {
  struct sockaddr_storage peer;
  socklen_t len = sizeof(peer);
  if (getpeername(httpd_req_to_sockfd(req), (struct sockaddr *)&peer, &len) != 0) return false;
  uint8_t ip[4];
  if (peer.ss_family == AF_INET6) {
    memcpy(ip, &((struct sockaddr_in6 *)&peer)->sin6_addr.s6_addr[12], 4);
  } else {
    memcpy(ip, &((struct sockaddr_in *)&peer)->sin_addr.s_addr, 4);
  }
  IPAddress ap = WiFi.softAPIP();
  return ip[0] == ap[0] && ip[1] == ap[1] && ip[2] == ap[2];
}

esp_err_t refuse(httpd_req_t *req) {
  httpd_resp_send_err(req, HTTPD_403_FORBIDDEN, "Doar din reteaua CAM1");
  return ESP_OK;
}

String htmlEscape(const String &s) {
  String o;
  for (size_t i = 0; i < s.length(); i++) {
    char c = s[i];
    if (c == '&') o += "&amp;";
    else if (c == '<') o += "&lt;";
    else if (c == '>') o += "&gt;";
    else if (c == '"') o += "&quot;";
    else if (c == '\'') o += "&#39;";
    else o += c;
  }
  return o;
}

String urlDecode(const char *s) {
  String o;
  for (; *s; s++) {
    if (*s == '+') {
      o += ' ';
    } else if (*s == '%' && isxdigit((unsigned char)s[1]) && isxdigit((unsigned char)s[2])) {
      char h[3] = { s[1], s[2], 0 };
      o += (char)strtol(h, NULL, 16);
      s += 2;
    } else {
      o += *s;
    }
  }
  return o;
}

esp_err_t wifiPage(httpd_req_t *req) {
  if (!fromCam1(req)) return refuse(req);
  String state;
  if (WiFi.status() == WL_CONNECTED)
    state = "Conectată la <b>" + htmlEscape(staSsid) + "</b>, IP <b>" + staIp() + "</b>";
  else if (staSsid.length() > 0)
    state = "Salvată: <b>" + htmlEscape(staSsid) + "</b>, dar neconectată";
  else
    state = "Nicio rețea de acasă salvată";

  String html =
    "<!DOCTYPE html><html><head><meta charset='utf-8'>"
    "<meta name='viewport' content='width=device-width,initial-scale=1'><title>BabyCam Wi-Fi</title>"
    "<style>body{font:17px sans-serif;margin:24px auto;max-width:420px;padding:0 16px}"
    "label{display:block;margin-top:14px}input,button{font:inherit;width:100%;padding:10px;margin-top:6px}"
    "button{margin-top:20px}</style></head><body>"
    "<h2>BabyCam " + camSerial + "</h2><p>" + state + "</p>"
    "<form method='post' action='/wifi'>"
    "<label>Rețea (SSID)<input name='ssid' maxlength='32' value='" + htmlEscape(staSsid) + "'></label>"
    "<label>Parolă<input name='pass' type='password' maxlength='63'"
    + String(staPass.length() > 0 ? " placeholder='neschimbată dacă o lași goală'" : "") + "></label>"
    "<button>Salvează și repornește</button></form>"
    "<p>Doar rețele de 2,4 GHz cu parolă simplă (WPA2-Personal). "
    "Lasă rețeaua goală ca să rămână doar CAM1.</p></body></html>";
  httpd_resp_set_type(req, "text/html; charset=utf-8");
  return httpd_resp_send(req, html.c_str(), html.length());
}

esp_err_t wifiSave(httpd_req_t *req) {
  if (!fromCam1(req)) return refuse(req);
  char body[400];
  int len = req->content_len;
  if (len <= 0 || len >= (int)sizeof(body)) {
    httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Date lipsa sau prea lungi");
    return ESP_OK;
  }
  int got = 0;
  while (got < len) {
    int r = httpd_req_recv(req, body + got, len - got);
    if (r <= 0) break;
    got += r;
  }
  body[got] = 0;

  char ssidRaw[100] = "", passRaw[200] = "";
  httpd_query_key_value(body, "ssid", ssidRaw, sizeof(ssidRaw));
  httpd_query_key_value(body, "pass", passRaw, sizeof(passRaw));
  String ssid = urlDecode(ssidRaw);
  String pass = urlDecode(passRaw);
  ssid.trim();
  if (pass.length() == 0 && ssid == staSsid) pass = staPass;
  saveWifiConfig(ssid, pass);
  Serial.printf("[WIFI] retea salvata: \"%s\", repornesc\n", ssid.c_str());

  const char *msg = "<!DOCTYPE html><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
                    "<p style='font:17px sans-serif;margin:24px'>Salvat. Camera repornește "
                    "și încearcă rețeaua nouă. CAM1 rămâne disponibilă.</p>";
  httpd_resp_set_type(req, "text/html; charset=utf-8");
  httpd_resp_send(req, msg, HTTPD_RESP_USE_STRLEN);
  delay(1000);
  ESP.restart();
  return ESP_OK;
}

void registerRoute(const char *uri, httpd_method_t method, esp_err_t (*fn)(httpd_req_t *)) {
  httpd_uri_t r = {};
  r.uri      = uri;
  r.method   = method;
  r.handler  = fn;
  r.user_ctx = NULL;
  if (httpd_register_uri_handler(controller, &r) == ESP_OK) Serial.printf("ruta %s ok\n", uri);
}

esp_err_t handler(httpd_req_t *req) {
  if (!fromCam1(req)) return refuse(req);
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
  if (!authenticated) {
    if (type != MSG_AUTH) return;
    size_t pwLen = strlen(CAM_PASSWORD);
    if (len == pwLen && memcmp(p, CAM_PASSWORD, pwLen) == 0) {
      authenticated = true;
      String hello = String("v") + FW_VERSION + ";" + camSerial + ";" + staIp();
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
      break;
  }
}

void parseRx() {
  while (true) {
    size_t start = 0;
    bool found = false;
    for (start = 0; start + 1 < rxLen; start++) {
      if (rxBuf[start] == MAGIC0 && rxBuf[start + 1] == MAGIC1) { found = true; break; }
    }
    if (!found) {
      if (rxLen > 0 && rxBuf[rxLen - 1] == MAGIC0) { rxBuf[0] = MAGIC0; rxLen = 1; }
      else rxLen = 0;
      return;
    }
    if (start > 0) { memmove(rxBuf, rxBuf + start, rxLen - start); rxLen -= start; }
    if (rxLen < 7) return;

    uint8_t type = rxBuf[2];
    uint32_t len = (uint32_t)rxBuf[3] | ((uint32_t)rxBuf[4] << 8) |
                   ((uint32_t)rxBuf[5] << 16) | ((uint32_t)rxBuf[6] << 24);
    if (len > MAX_RX_PAYLOAD) {
      memmove(rxBuf, rxBuf + 2, rxLen - 2);
      rxLen -= 2;
      continue;
    }
    size_t total = 7 + len;
    if (rxLen < total) return;

    handlePacket(type, rxBuf + 7, len);
    if (rxLen < total) { rxLen = 0; return; }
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

  if (now - lastSoundSent >= SOUND_PERIOD_MS) {
    lastSoundSent = now;
    uint8_t level = (lastSoundTrigger != 0 && now - lastSoundTrigger < SOUND_HOLD_MS) ? 100 : 0;
    if (!sendPacket(MSG_SOUND, &level, 1)) { dropClient("trimitere SOUND esuata"); return; }
  }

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

void setup() {
  Serial.begin(921600);
  delay(1000);
  Serial.println("=== START ===");
  Serial.printf("PSRAM: %d\n", psramFound());

  uint64_t mac = ESP.getEfuseMac();
  char s[16];
  snprintf(s, sizeof(s), "CAM-%02X%02X", (uint8_t)(mac >> 32), (uint8_t)(mac >> 40));
  camSerial = s;
  Serial.printf("Serial camera: %s, firmware v%s\n", camSerial.c_str(), FW_VERSION);

  pinMode(SOUND_PIN, INPUT_PULLDOWN);
  if (!ledcAttachChannel(FLASH_PIN, 5000, 8, FLASH_LEDC_CH)) Serial.println("Blitz: PWM nu a pornit");
  ledcWrite(FLASH_PIN, 0);

  cam.pin_d0 = Y2_GPIO_NUM;
  cam.pin_d1 = Y3_GPIO_NUM;
  cam.pin_d2 = Y4_GPIO_NUM;
  cam.pin_d3 = Y5_GPIO_NUM;
  cam.pin_d4 = Y6_GPIO_NUM;
  cam.pin_d5 = Y7_GPIO_NUM;
  cam.pin_d6 = Y8_GPIO_NUM;
  cam.pin_d7 = Y9_GPIO_NUM;
  cam.pin_xclk     = XCLK_GPIO_NUM;
  cam.pin_pclk     = PCLK_GPIO_NUM;
  cam.pin_vsync    = VSYNC_GPIO_NUM;
  cam.pin_href     = HREF_GPIO_NUM;
  cam.pin_sccb_sda = SIOD_GPIO_NUM;
  cam.pin_sccb_scl = SIOC_GPIO_NUM;
  cam.pin_pwdn     = PWDN_GPIO_NUM;
  cam.pin_reset    = RESET_GPIO_NUM;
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
    for (int i = 0; i < 15; i++) {
      camera_fb_t *fb = esp_camera_fb_get();
      if (fb != NULL) esp_camera_fb_return(fb);
      delay(50);
    }
  }

  startWifi();

  tcpServer.begin();
  Serial.printf("Server TCP pe portul %d\n", TCP_PORT);

  httpd_config_t config = HTTPD_DEFAULT_CONFIG();
  if (httpd_start(&controller, &config) == ESP_OK) {
    registerRoute("/wifi", HTTP_GET, wifiPage);
    registerRoute("/wifi", HTTP_POST, wifiSave);
    if (cameraOk) registerRoute("/capture", HTTP_GET, handler);
  }
}

void loop() {
  if (digitalRead(SOUND_PIN) == SOUND_ACTIVE) lastSoundTrigger = millis();

  checkWifi();
  handleTcp();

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

    if (caract == 'I') {
      Serial.printf("[WIFI] CAM1 %s, dispozitive conectate: %d\n",
                    WiFi.softAPIP().toString().c_str(), WiFi.softAPgetStationNum());
      if (staSsid.length() > 0)
        Serial.printf("[WIFI] acasa \"%s\": %s %s\n", staSsid.c_str(),
                      WiFi.status() == WL_CONNECTED ? "conectat, IP" : "neconectat", staIp().c_str());
      else
        Serial.println("[WIFI] nicio retea de acasa salvata (http://192.168.4.1/wifi)");
    }

    if (caract == 'F') {
      setFlash(flashLevel ? 0 : FLASH_TEST_LEVEL);
      Serial.printf("[IMG] blitz %s (%u)\n", flashLevel ? "ON" : "OFF", flashLevel);
    }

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
