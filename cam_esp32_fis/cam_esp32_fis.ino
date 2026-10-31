#include <esp_camera.h>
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

camera_config_t cam; 
esp_err_t test;

void setup() {
  //init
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

  // --- ceasul senzorului ---
  cam.xclk_freq_hz = 10000000;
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
  
  test = esp_camera_init(&cam);
  if(test != ESP_OK) {
    Serial.printf("Eroare: 0x%x\n", test);
    return ;
  } else Serial.println("Camera e brici");
  
  esp_camera_fb_return(esp_camera_fb_get());
  esp_camera_fb_return(esp_camera_fb_get());
  esp_camera_fb_return(esp_camera_fb_get());

  sensor_t *s = esp_camera_sensor_get();
  Serial.printf("PID: 0x%x\n", s->id.PID);
}

void loop() {
  if (Serial.available() == 0) return;     // n-a venit nimic -> ieși

  char caract = Serial.read();             // citește caracterul primit

  if (caract == 'C') {                     // doar dacă e 'C' faci poza
    camera_fb_t *fb = esp_camera_fb_get();
    if (fb == NULL) return;

    Serial.printf("IMG:%u\n", fb->len);
    Serial.write(fb->buf, fb->len);

    esp_camera_fb_return(fb);
    
  }
}
