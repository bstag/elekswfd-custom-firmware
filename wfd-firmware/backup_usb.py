"""Back up the clock's entire flash over USB, so you can revert later.

    pip install esptool pyserial
    python backup_usb.py

Supports both EleksWFD (ESP32, CH340, 4 MB) and EleksWFD2 (ESP32-S3, USB-Serial/JTAG, 8 MB).
Writes firmware-backup/clock-backup-<timestamp>.bin. Keep it safe — it's the only way
to restore YOUR clock exactly (backups from other clocks usually don't work, the stock
firmware is tied to the chip's MAC). Restore with:

    esptool --chip esp32   --port COMx write-flash 0x0 firmware-backup/clock-backup-<...>.bin  # WFD1
    esptool --chip esp32s3 --port COMx write-flash 0x0 firmware-backup/clock-backup-<...>.bin  # WFD2

WFD1 needs a USB 2.0 port (see docs/FLASHING.md). Reading full flash takes ~1-2 minutes.
"""
import datetime
import json
import subprocess
import sys
from pathlib import Path

from serial.tools import list_ports

OUT_DIR = Path(__file__).parent.parent / "firmware-backup"
CH340_VID, CH340_PID = 0x1A86, 0x7523    # WFD1: CH340 USB-serial chip
WFD2_VID, WFD2_PID = 0x303A, 0x1001      # WFD2: ESP32-S3 native USB-Serial/JTAG

TARGETS = {
    "wfd": {
        "vid": CH340_VID,
        "pid": CH340_PID,
        "chip": "esp32",
        "flash_size": 0x400000,
        "flash_str": "4MB",
        "boot_offset": "0x1000",
        "merged": "wfd-clock-merged.bin",
        "firmware": "wfd-clock-firmware.bin",
        "version": "version.json",
    },
    "wfd2": {
        "vid": WFD2_VID,
        "pid": WFD2_PID,
        "chip": "esp32s3",
        "flash_size": 0x800000,
        "flash_str": "8MB",
        "boot_offset": "0x0",
        "merged": "wfd2-clock-merged.bin",
        "firmware": "wfd2-clock-firmware.bin",
        "version": "version-wfd2.json",
    },
}

DRIVER_URL = "https://www.wch-ic.com/downloads/CH341SER_EXE.html"


def find_device():
    """Return (port, target) for a connected WFD1 or WFD2 clock, or (None, None)."""
    for p in list_ports.comports():
        for name, cfg in TARGETS.items():
            if p.vid == cfg["vid"] and p.pid == cfg["pid"]:
                return p.device, name
    return None, None


def find_port():
    return find_device()[0]


def not_found_message():
    """Why there's no COM port for the clock: not plugged in, or plugged in without its driver."""
    msg = "WFD / WFD2 clock not found. Plug it in (WFD1 requires a USB 2.0 port)."
    if sys.platform != "win32":
        return msg
    try:   # present USB devices with the CH340's IDs, and Windows' problem code for each
        ps = ("Get-PnpDevice -PresentOnly | Where-Object InstanceId -match 'VID_1A86&PID_7523' | "
              "Select-Object InstanceId, ConfigManagerErrorCode | ConvertTo-Json -Compress")
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                             capture_output=True, text=True, timeout=20).stdout.strip()
        devices = json.loads(out) if out else []
    except (OSError, ValueError, subprocess.SubprocessError):
        return msg
    if isinstance(devices, dict):
        devices = [devices]
    if not devices:
        return msg
    return ("The clock is plugged in, but Windows has no working driver for its USB chip (CH340)."
            " Windows normally installs it by itself; if it hasn't, get CH341SER.EXE from\n"
            f"  {DRIVER_URL}\n"
            "run it, then unplug and replug the clock.")


def backup(port=None, target=None):
    if not port or not target:
        det_port, det_target = find_device()
        port = port or det_port
        target = target or det_target or "wfd"
    if not port:
        sys.exit(not_found_message())
    cfg = TARGETS[target]
    OUT_DIR.mkdir(exist_ok=True)
    out = OUT_DIR / f"clock-backup-{datetime.datetime.now():%Y%m%d-%H%M%S}.bin"
    print(f"Backing up full {cfg['flash_str']} flash ({cfg['chip']}) from {port} -> {out.name} (takes ~1-2 min)...")
    rc = subprocess.run([sys.executable, "-m", "esptool", "--chip", cfg["chip"], "--port", port,
                         "--baud", "460800", "read-flash", "0", hex(cfg["flash_size"]), str(out)]).returncode
    if rc == 0:
        print(f"\nBackup saved: {out}")
        return out
    hint = " — use a USB 2.0 port and retry. See docs/FLASHING.md." if target == "wfd" else "."
    print(f"\nBackup failed{hint}")
    sys.exit(rc)


if __name__ == "__main__":
    backup()
