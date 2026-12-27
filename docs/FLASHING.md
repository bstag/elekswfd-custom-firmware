# Flashing & updating

## WFD1 vs WFD2 USB differences

- **WFD1 (ESP32 / CH340, `1A86:7523`, 4 MB flash):** The CH340 automatic "enter flashing mode"
  only works reliably on a **USB 2.0** port. On USB 3 ports (and through many hubs) it fails with
  *"Failed to connect to ESP32: Timed out waiting for packet header"* or *"Wrong boot mode
  detected (0x13)"*.
  - Use a **USB 2.0** port (often the black ones, or on the back of a desktop) or a powered USB 2.0 hub.
  - This is a timing quirk of CH340 + USB 3 host controllers, not a broken clock.
- **WFD2 (ESP32‑S3 / native USB‑Serial/JTAG, `303A:1001`, 8 MB flash):** No CH340 bridge — works
  on USB 2.0 or USB 3 ports directly, uses the OS's built‑in USB CDC ACM driver (no CH340 driver
  needed), and flashes its bootloader at offset **`0x0`** (rather than ESP32's `0x1000`). On
  Linux it appears as `/dev/ttyACM0`.

All flashing tools (`wfd-flash`, `flash_usb.py`, `backup_usb.py`) auto‑detect WFD1 vs WFD2 from
the USB VID/PID and pick the right chip, flash size, and firmware image automatically.

## The USB driver (CH340)

The clock needs Windows' driver for its CH340 chip to get a COM port. **Windows 10/11 normally
installs it by itself** (through Windows Update) the first time you plug the clock in; it then
shows in Device Manager under *Ports (COM & LPT)* as **USB-SERIAL CH340 (COMx)**.

If it hasn't (offline PC, Windows Update drivers turned off), the clock appears under *Other
devices* as **USB2.0-Serial** with a warning sign, and nothing finds a port. The app's dashboard
and `flash_usb.py` / `backup_usb.py` notice this and say so. Then:

1. Download **CH341SER.EXE** from WCH, the chip's maker: <https://www.wch-ic.com/downloads/CH341SER_EXE.html>
2. Run it and press *INSTALL*.
3. Unplug and replug the clock.

This repo doesn't include the driver: it's WCH's, and their page has the current signed version.
macOS and Linux have CH340 support built in.

## Easiest: `wfd-flash` (Windows & Linux, nothing to install)

Download the zip from the [latest release](https://github.com/bstag/elekswfd-custom-firmware/releases/latest), unzip, plug the clock in (USB 2.0 port for WFD1)
and run **`wfd-flash`** (`wfd-flash.exe` on Windows). It auto‑detects WFD1 (`esp32`, 4 MB) vs
WFD2 (`esp32s3`, 8 MB), **backs up the whole flash first** to `Documents\WFD Clock backups`
(`~/WFD Clock backups` on Linux), checked against the clock's own MD5 (if the backup fails,
nothing is written), then asks and flashes the matching firmware built into it.

- A **stock** clock gets the whole image. Its old settings are in the backup.
- A clock **already on this firmware** keeps its WiFi and settings: the tool asks it (`CFG`)
  first and then writes everything except the `nvs` partition.
- **Back to stock:** `wfd-flash --restore "<backup file>"` (it backs up first too).
- `--backup-only` only takes a backup; `--target wfd|wfd2` and `--port DEV` override auto‑detection; `--yes` skips the questions.

If the WFD Control app is running it holds the port; the tool offers to stop it and starts
it again afterwards. The source is `wfd-app/src/bin/wfd-flash.rs` (built on
[espflash](https://github.com/esp-rs/espflash)).

The Python way below does the same from the repo.

## Back up first (so you can revert)

**Do this before your first flash.** A backup lets you return to the original stock
firmware. Backups are per‑device (the stock firmware is tied to the chip's MAC), so you
must back up **your own** clock — someone else's dump won't restore yours.

```bash
pip install esptool pyserial
python wfd-firmware/backup_usb.py      # -> firmware-backup/clock-backup-<timestamp>.bin (4 MB WFD1 / 8 MB WFD2)
```
Keep that file somewhere safe. Restore any time with:
```bash
# WFD1 (ESP32):
esptool --chip esp32 --port COMx write-flash 0x0 firmware-backup/clock-backup-<...>.bin
# WFD2 (ESP32-S3):
esptool --chip esp32s3 --port /dev/ttyACM0 write-flash 0x0 firmware-backup/clock-backup-<...>.bin
```

## First flash (USB)

### Easy way — prebuilt binary
```bash
pip install esptool pyserial
python wfd-firmware/flash_usb.py
```
This auto‑detects WFD1 vs WFD2, **automatically backs up your current firmware first** (pass
`--no-backup` to skip), then flashes `wfd-firmware/releases/wfd-clock-merged.bin` (WFD1) or
`wfd2-clock-merged.bin` (WFD2) to offset `0x0`. The merged image fills the settings partition
with 0xFF, so writing it whole **erases WiFi and settings**. That's fine for a first flash; on a
clock that already runs this firmware the script notices (it asks `CFG` first) and writes
everything except `nvs`, so they're kept. `--wipe-settings` writes the whole image anyway.

Manual equivalents:
```bash
# WFD1 (ESP32):
esptool --chip esp32 --port COMx --baud 460800 write-flash 0x0 wfd-firmware/releases/wfd-clock-merged.bin
# WFD2 (ESP32-S3):
esptool --chip esp32s3 --port /dev/ttyACM0 --baud 460800 write-flash 0x0 wfd-firmware/releases/wfd2-clock-merged.bin
```

### Developer way — build from source
```bash
# Install PlatformIO Core: pip install platformio  (or: uv tool install platformio)
cd wfd-firmware/clock
pio run -e wfd                 # build WFD1 (ESP32)
pio run -e wfd -t upload       # build + flash WFD1
pio run -e wfd2                # build WFD2 (ESP32-S3)
pio run -e wfd2 -t upload      # build + flash WFD2
```
First build downloads the ESP32 / ESP32‑S3 toolchain (~400–600 MB), cached afterward.

## WiFi setup (one time, no USB)

On first boot with no saved WiFi, the clock hosts an access point **"WFD-Setup"**.

1. Join **WFD-Setup** from a phone/laptop (no password).
2. A captive‑portal page opens; if not, browse to **http://192.168.4.1**.
3. Pick your network and enter the password. **It must be a 2.4 GHz network** — the
   ESP32 has no 5 GHz radio, so 5 GHz‑only SSIDs won't appear. SSIDs are
   **case‑sensitive** (e.g. `bluey` ≠ `Bluey`).
4. Save. The clock restarts, joins your WiFi, and syncs NTP time + weather.

**Hold any button for 2 seconds** to find the clock on the network:

- On WiFi, it scrolls its address on the message line (`IP 192.168.0.152`) for 20 seconds.
- Off WiFi (wrong password, new router), it opens **WFD-Setup** again and scrolls
  `JOIN WFD-SETUP WIFI`. The saved network is kept until you save a new one; after
  10 minutes without a save the clock restarts and tries the saved network again.

The clock also opens **WFD-Setup** by itself when it has never joined since power-on and
the saved network has been turning it away for 10 minutes (a wrong password). A network that
simply isn't found (router off, out of range) is retried forever instead, so a power cut
doesn't push the clock into setup.

A short press still changes the spectrum style (now on release). The address is also on
the status page and in your router. Serial fallbacks (see [FIRMWARE.md](FIRMWARE.md)): `WIFISCAN`, `WIFIINFO`, `WIFIRESET`.

## OTA updates (after the first flash — no USB ever again)

Easiest: the PC app's **Update clock** button (Connection & firmware). The app ships the
matching build, uploads it and waits for the clock to come back on it; see
[APP.md](APP.md#connection). By hand:

1. Build/obtain the matching OTA image: `wfd-clock-firmware.bin` for WFD1 (`.pio/build/wfd/firmware.bin`) or
   `wfd2-clock-firmware.bin` for WFD2 (`.pio/build/wfd2/firmware.bin`); prebuilt copies are in `releases/`.
2. Open the clock's web page `http://<clock-ip>/` → **Firmware update**, choose the
   `.bin`, upload. It flashes the inactive OTA slot and reboots.

Command line:
```bash
# WFD1 (use wfd2-clock-firmware.bin for WFD2):
curl -F "fw=@wfd-firmware/releases/wfd-clock-firmware.bin" http://<clock-ip>/update
# with a WEBPASS set:
curl -u admin:<pass> -F "fw=@wfd-firmware/releases/wfd-clock-firmware.bin" http://<clock-ip>/update
```

OTA requires a **dual‑OTA partition table** (`partitions_wfd.csv` 4 MB on WFD1 with `0x1E0000`
slots, `partitions_wfd2.csv` 8 MB on WFD2 with `0x330000` slots). Your settings and WiFi
credentials live in the `nvs` partition (`0x9000`) and survive both OTA and USB flashes.

## Restore the stock firmware

For **WFD1**, `translations/qt_ru.qm` is the stock app image and `translations/qt_uk.qm` is its
partition table; or write your full 4 MB backup at `0x0`:
```bash
esptool --chip esp32 --port COMx write-flash 0x0 firmware-backup/clock-backup-<...>.bin
```
For **WFD2**, restore your 8 MB backup at `0x0`:
```bash
esptool --chip esp32s3 --port /dev/ttyACM0 write-flash 0x0 firmware-backup/clock-backup-<...>.bin
```
