#include <esp_camera.h>
#include <WiFi.h>
#include <esp_http_server.h>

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

camera_config_t cam;              // global -> pus automat pe zero
esp_err_t test;
httpd_handle_t controller = NULL;

// --- handler pentru /capture ---
esp_err_t handler(httpd_req_t *req) {
  camera_fb_t *fb = esp_camera_fb_get();
  esp_err_t by;

  if (fb == NULL) {
    httpd_resp_send_500(req);
    return ESP_FAIL;
  }

  httpd_resp_set_type(req, "image/jpeg");
  by = httpd_resp_send(req, (const char *)fb->buf, fb->len);  // intai trimiti
  esp_camera_fb_return(fb);                                    // apoi returnezi
  return by;
}

void setup() {
  Serial.begin(921600);
  delay(1000);
  Serial.println("=== START ===");
  Serial.println(psramFound());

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

  // --- ceasul senzorului (20 MHz, la 10 MHz pozele ieseau stricate) ---
  cam.xclk_freq_hz = 20000000;
  cam.ledc_timer   = LEDC_TIMER_0;
  cam.ledc_channel = LEDC_CHANNEL_0;

  // --- formatul imaginii ---
  cam.pixel_format = PIXFORMAT_JPEG;
  cam.frame_size   = FRAMESIZE_VGA;
  cam.jpeg_quality = 12;

  // --- memoria ---
  cam.fb_count    = 2;
  cam.fb_location = CAMERA_FB_IN_PSRAM;
  cam.grab_mode   = CAMERA_GRAB_LATEST;

  // --- pornirea camerei ---
  test = esp_camera_init(&cam);
  if (test != ESP_OK) {
    Serial.printf("Eroare: 0x%x\n", test);
    return;
  } else Serial.println("Camera e brici");

  // --- setari de culoare ---
  sensor_t *s = esp_camera_sensor_get();
  s->set_lenc(s, 1);
  s->set_whitebal(s, 1);
  s->set_awb_gain(s, 1);
  s->set_wb_mode(s, 0);
  Serial.printf("PID: 0x%x\n", s->id.PID);

  // --- aruncam primele 3 cadre (senzorul isi regleaza expunerea) ---
  for (int i = 0; i < 3; i++) {
    camera_fb_t *fb = esp_camera_fb_get();
    if (fb != NULL) esp_camera_fb_return(fb);
  }

  // --- reteaua Wi-Fi proprie (parola: minim 8 caractere) ---
  if (WiFi.softAP("CAM1", "12345678") == true) Serial.println("merje");
  else Serial.println("nu merje");
  Serial.println(WiFi.softAPIP());

  // --- serverul HTTP ---
  httpd_config_t config = HTTPD_DEFAULT_CONFIG();
  if (httpd_start(&controller, &config) == ESP_OK) Serial.println("good");
  else Serial.println("server nu a pornit");

  httpd_uri_t ruta = {};          // local -> neaparat = {}
  ruta.uri      = "/capture";
  ruta.method   = HTTP_GET;
  ruta.handler  = handler;
  ruta.user_ctx = NULL;
  if (httpd_register_uri_handler(controller, &ruta) == ESP_OK) Serial.println("ruta /capture ok");
  else Serial.println("ruta /capture a esuat");
}

void loop() {
  // --- protocolul serial: Python trimite 'C', primeste IMG:<len>\n + JPEG ---
  if (Serial.available() == 0) return;

  char caract = Serial.read();

  if (caract == 'C') {
    camera_fb_t *fb = esp_camera_fb_get();
    if (fb == NULL) return;

    Serial.printf("IMG:%u\n", fb->len);
    Serial.write(fb->buf, fb->len);

    esp_camera_fb_return(fb);
  }
}