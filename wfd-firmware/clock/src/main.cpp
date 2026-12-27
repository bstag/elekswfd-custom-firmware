// EleksWFD clock firmware (our own). Shows DS3231 time on the panel; time is set over USB.
// Serial @115200:
//   SET yy mo dd dow hh mi ss   set RTC (yy=2-digit year, dow 1=Mon..7=Sun), clears the lost-power flag
//   GET                         prints "yy mo dd dow hh mi ss osf"
// The rest lives in the other files here (see docs/FIRMWARE.md, "Source layout"); this one is
// setup(), loop() and the build stamp.
#include <Arduino.h>
#include <Wire.h>
#include "board_pins.h"
#include "clock_state.h"
#include "grid_engine.h"
#include "buttons_alerts.h"
#include "clock_display.h"
#include "clock_settings.h"
#include "microphone.h"
#include "nvs_store.h"
#include "serial_cmds.h"
#include "standalone.h"
#include "wifi_link.h"

// What the PC app checks before talking to this firmware. Bump WFD_PROTOCOL whenever commands,
// settings or the JSON API change in a way the app must know about (PROTOCOL in wfd-app/src/config.rs).
//   1 serial display commands   2 settings over USB (CFG/CFGSET) + JSON API   3 WiFi link (UDP, BYE, /api/frames)
//   4 "weather" grid animation + weather_scene setting
//   5 alarms, timer, alert settings + forecast (message source, state.weather.forecast)
//   6 mic_sampling setting; /api/status and GET /api/frames need the web password when one is set
#define WFD_PROTOCOL 6
const char *FW_BUILD = "wfd-clock " __DATE__ " " __TIME__;
#ifdef WFD2
const char *FW_TARGET = "wfd2";
#else
const char *FW_TARGET = "wfd";
#endif
const int fwProtocol = WFD_PROTOCOL;

static grid::Engine gEng(esp_random);
static uint32_t gaStep = 0;
static String line;

void setup() {
  Serial.begin(115200);
  for (int i = 0; i < 3; i++) pinMode(BTN_PINS[i], BTN_PIN_MODE);
  if (BUZZER_PIN >= 0) pinMode(BUZZER_PIN, OUTPUT);
  Wire.begin(SDA_PIN, SCL_PIN, 100000);
  delay(100);
  rtcInit();
  tmInit(6);
  prefsLoad();                          // every saved setting (nvs_store.cpp)
  tmCmd(0xB0 | ((disp.brightness - 1) & 0x0F));
  analogSetPinAttenuation(MIC_PIN, ADC_11db);   // dead zone hides the room's hum (see mic_dsp.h)
  gEng.bands = micState.bands;
  xTaskCreatePinnedToCore(micTask, "mic", 4096, nullptr, 1, nullptr, 0);
  wifiBegin();
  Serial.printf("wfd-clock ready (%s, rtc %s), style %d, bright %d, grid %d auto %d, msg mode %d auto %d, wifi %s\n",
                FW_TARGET, rtcHasHardware() ? "ds3231" : "soft",
                disp.style, disp.brightness, standalone.gaN, standalone.gaAuto, standalone.msgMode,
                standalone.omAuto, net.apMode ? "setup-AP" : "connecting");
}

void loop() {
  static uint32_t last = 0;
  static LoopStat cur;                 // this second so far
  static uint32_t statAt = 0;
  const uint32_t t0 = micros();
  const uint32_t udp0 = net.udpPackets + net.udpRejected;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') { if (line.length()) { handle(line); line = ""; } }
    else if (line.length() < 1024) line += c;   // room for CFGSET {json}
  }
  const uint32_t t1 = micros();
  wifiLoop();
  const uint32_t t2 = micros();
  if (net.up) netPoll();
  const uint32_t t3 = micros();
  checkButtons();
  // advance stored animations only when the app is off
  bool redraw = false;
  bool appOff = !live.appTime.within(APP_ON_MS);
  Standalone &sa = standalone;
  if (appOff && sa.gaAuto && gridReady() &&
      millis() - gaStep > (uint32_t)(1000 / (sa.gaFps < 1 ? 1 : sa.gaFps))) {
    gaStep = millis();
    if (sa.gaAnim == grid::CUSTOM) sa.gaIdx = (sa.gaIdx + 1) % sa.gaN;
    else { gEng.scene = currentScene(); gEng.frame(sa.gaAnim, sa.gEngRows); }
    redraw = true;
  }
  if (appOff && sa.omAuto && (msgStepAt == 0 || millis() - msgStepAt >= (uint32_t)sa.msgScroll)) {
    msgStepAt = millis();
    msgStep();
    redraw = true;
  }
  if (millis() - last >= 250) {
    last = millis();
    if (rtcRead(disp.now)) redraw = true;
  }
  static uint32_t extrasAt = 0;
  if (millis() - extrasAt >= 200) {
    extrasAt = millis();
    if (extrasTick()) redraw = true;
  }
  if (disp.infoText.length()) {        // the notice: scroll it, drop it when its time is up
    if (!infoOn()) { disp.infoText = ""; redraw = true; }
    else if (disp.infoText.length() > 6 && millis() - disp.infoStepAt >= 350) { disp.infoStepAt = millis(); disp.infoPos++; redraw = true; }
  }
  const uint32_t t4 = micros();
  if (redraw || disp.dirty) {          // one I2C flush per pass, however many commands arrived
    disp.dirty = false;
    draw();
  }
  const uint32_t t5 = micros();
  cur.hz++;
  cur.serial = max(cur.serial, t1 - t0);
  cur.web = max(cur.web, t2 - t1);
  cur.net = max(cur.net, t3 - t2);
  cur.work = max(cur.work, t4 - t3);
  cur.draw = max(cur.draw, t5 - t4);
  cur.pass = max(cur.pass, t5 - t0);
  cur.udpPerPass = max(cur.udpPerPass, net.udpPackets + net.udpRejected - udp0);
  if (millis() - statAt >= 1000) {     // publish the finished second
    statAt = millis();
    cur.worstPass = max(loopStat.worstPass, cur.pass);
    loopStat = cur;
    cur = LoopStat();
  }
}
