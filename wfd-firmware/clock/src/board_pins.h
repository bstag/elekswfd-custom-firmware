// Board-specific GPIO pin definitions (WFD1 = ESP32, WFD2 = ESP32-S3).
#pragma once
#include <Arduino.h>

#ifdef WFD2
static const int SDA_PIN = 8;
static const int SCL_PIN = 9;
static const int BTN_PINS[3] = {35, 36, 37};    // Left (-), Middle (mode), Right (+)
static const int BTN_PIN_MODE = INPUT_PULLUP;
static const int MIC_PIN = 10;                  // GPIO10 / ADC1_CH9, behind an op-amp
static const int BUZZER_PIN = 33;               // piezo/speaker driven via tone()
#else
static const int SDA_PIN = 21;
static const int SCL_PIN = 22;
static const int BTN_PINS[3] = {25, 26, 27};
static const int BTN_PIN_MODE = INPUT;
static const int MIC_PIN = 32;                  // GPIO32 / ADC1_CH4, behind an op-amp
static const int BUZZER_PIN = -1;               // WFD1 has no speaker
#endif
