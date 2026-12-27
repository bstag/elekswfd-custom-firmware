# Hardware

## Chips

### EleksWFD (v1 — ESP32)

| Part | Role |
|---|---|
| **ESP32‑WROOM‑32D** | Main MCU (dual‑core 240 MHz, WiFi/BT, 4 MB flash) |
| **TM1680** (Titan Micro) | LED matrix driver, I²C (`0x73`), on the display board — drives the whole panel |
| **DS3231SN** | Battery‑backed real‑time clock, I²C (`0x68`), with a CR1220 coin cell |
| **CH340C** | USB‑to‑serial bridge (VID `1A86`, PID `7523`) |
| XINLUDA XL358‑type | Dual op‑amp — microphone amplifier (output rests near 0 V, swings up with sound; see [FIRMWARE.md](FIRMWARE.md#microphone-when-the-app-is-off)) |
| 2× SS14 | Schottky diodes (power) |

### EleksWFD2 (v2 — ESP32‑S3)

| Part | Role |
|---|---|
| **ESP32‑S3 (QFN56)** | Main MCU (dual‑core 240 MHz, WiFi/BT 5 LE, 8 MB Quad embedded flash, **no PSRAM**) |
| **TM1680** | Same LED matrix driver at I²C `0x73`, with the **same LED/segment RAM map** as WFD1 (top‑row faceplate artwork changed from 13 icons to 4 mode/status words) |
| **Native USB‑Serial/JTAG** | Built into the ESP32‑S3 on GPIO19/20 (VID `303A`, PID `1001`) — no CH340 bridge |
| **Buzzer / speaker** | Driven by PWM (`tone()`) on GPIO33 (new in WFD2; WFD1 has no speaker) |
| **Microphone op‑amp** | Same resting‑near‑0 V signal into GPIO10 (`ADC1_CH9`) |
| *(No external RTC)* | No DS3231 on I²C (`0x68` NACKs); firmware uses a crystal‑backed `esp_timer_get_time()` software clock kept synced by NTP / `SET` |

The display on both revisions is an **LED panel** (not VFD).

## Pinout

Pin assignments live in `wfd-firmware/clock/src/board_pins.h` (`#ifdef WFD2`).

| Signal | WFD1 (ESP32) | WFD2 (ESP32‑S3) | Notes |
|---|---|---|---|
| I²C SDA | GPIO21 | **GPIO8** | TM1680 @ `0x73` (+ DS3231 @ `0x68` on WFD1) |
| I²C SCL | GPIO22 | **GPIO9** | |
| Buttons (L / M / R) | GPIO25, 26, 27 (`INPUT`) | **GPIO35, 36, 37** (`INPUT_PULLUP`) | Pressed = LOW; GPIO35–37 require a no‑PSRAM Quad‑flash board config |
| Microphone (ADC) | GPIO32 (`ADC1_CH4`) | **GPIO10** (`ADC1_CH9`) | `ADC_11db` attenuation |
| Buzzer (PWM) | *(none)* | **GPIO33** (`OUTPUT`) | `tone()` / `noTone()` during alarm & timer alerts |
| USB serial | UART0 via CH340 (`1A86:7523`) | **USB‑Serial/JTAG** (`303A:1001`, GPIO19/20) | 115200 8N1; WFD2 needs `ARDUINO_USB_MODE=1` and `ARDUINO_USB_CDC_ON_BOOT=1` |

> **Serial open note (WFD2):** On ESP32‑S3 USB‑Serial/JTAG, dropping DTR while RTS is high triggers
> a hardware chip reset (`USB_UART_CHIP_RESET`). Host tools open WFD2 with `rts=false, dtr=true`
> instead of CH340's `dtr=false, rts=false`.

I²C addresses: **TM1680 = 0x73** (both), **DS3231 = 0x68** (WFD1 only).

To flash manually you hold GPIO0 low at reset; on this board the CH340 auto‑reset only
works on USB 2.0 (see [FLASHING.md](FLASHING.md)).

If it won't enter download mode, short the GPIO0 pad (the last pad at the corner of the module,
next to the ribbon connector) to the module's metal can (ground) while it resets:

![GPIO0 pad](assets/gpio0.jpg)

## Display

The TM1680 exposes **42 bytes of display RAM** (write address `0x00`, then the data
bytes). Init sequence: `80 A4 98 81 83 Bx 88` (x = brightness nibble). Everything on the
panel is one bit in that RAM.

**Colours are fixed per LED.** The panel isn't a VFD and isn't one colour: it's ordinary LEDs
behind the front window, and each one has its own colour:

| Area | Colour |
|---|---|
| Clock digits, message line | white |
| 7×7 dot grid | white |
| Weekday indicators | white |
| CPU/GPU/RAM meters | green → yellow → red along the bar |
| Spectrum (audio) columns | green → yellow → red, the same scale |
| `%` signs | green |
| CPU, GPU, RAM labels | red |
| Weather words | `SUNNY` red, `CLOUD` orange, `RAINS` white |
| ELEKSMAKER logo | orange |
| Top-row icons, audio group | WFD1: speaker, mic, headphones, vinyl / WFD2: `DATE MODE` (4 LEDs, `ICON` `0x000F`): red |
| Top-row icons, PC group | WFD1: mixer, monitor, tower, server / WFD2: `TEMP MODE` (5 LEDs, `ICON` `0x00F0`): white |
| Top-row icons, time group | WFD1: clock, hourglass, battery / WFD2: `TIMER MODE` (4 LEDs, `ICON` `0x0700`): orange |
| Top-row icons, status group | WFD1: calendar, WiFi / WFD2: `WIFI` (3 LEDs, `ICON` `0x1800`): green |

The TM1680 only switches each LED on or off, and brightness is one setting for the whole panel.
Software can choose which LEDs light, but it can't change their colour or dim one area against
another. (A meter turns red because the LEDs near its top end are red ones.)

Panel elements (all mapped in `wfd-firmware/clock/src/clock_panel.h`):

| Element | Count | Notes |
|---|---|---|
| 7‑segment clock digits | 6 | one byte each (bytes 12,14,16,18,20,22) |
| Colons | 2 | |
| 14‑segment message chars | 6 | full top/mid/bottom bars + diagonals |
| 7×7 grid | 49 | + a separate border **frame** (12 LEDs) |
| Spectrum columns | 2 × 12 | |
| CPU/GPU/RAM bars | 3 × 20 | + labels + `%` signs |
| Weekday indicators | 7 | 2 LEDs each (Mon–Sat in bytes 24–25; Sun splits its 2nd LED into byte 1 bit 2) |
| Top‑row icons | 13 (WFD1) / 4 words (WFD2) | WFD1: speaker, mic, headphones, vinyl, mixer, monitor, tower, server, clock, hourglass, battery, calendar, wifi; WFD2: `DATE MODE` (`0x000F`), `TEMP MODE` (`0x00F0`), `TIMER MODE` (`0x0700`), `WIFI` (`0x1800`) across the same 16 LEDs |
| ELEKSMAKER logo | 4 bytes | |

### 7‑segment digit font
`a=0x10 b=0x20 c=0x40 d=0x80 e=0x01 f=0x02 g=0x04` (validated). The 14‑segment message
chars reuse this subset in their low byte, so numbers render with the same font; the
diagonals (`h,i,j,k,l,m`) are in the high byte. Full font in
`wfd-firmware/clock/src/font14_table.h` (generated from `wfd-firmware/tests/oracle/font14.py`)
and `wfd-app/src/font14.rs`.

## How the panel was mapped

There's no datasheet for the wiring, so the LED → RAM‑bit map was discovered interactively:

1. **`wfd-firmware/tools/mapper.py`** lights one RAM bit at a time; you click the matching
   spot on a drawing of the panel in the browser. 384 bits → full element map.
2. **`wfd-firmware/tools/segmap.py`** does the same per‑segment for one digit and one
   character, to pin down the 7‑ and 14‑segment layouts.
3. The results are generated into `wfd-firmware/clock/src/clock_panel.h`.

The reverse‑engineering of the original serial protocol is in [../PROTOCOL.md](../PROTOCOL.md).
