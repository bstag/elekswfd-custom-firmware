"""USB flasher for the WFD / WFD2 clock (first-time install, or a re-flash).

    pip install esptool pyserial
    python flash_usb.py [--no-backup] [--wipe-settings] [--target wfd|wfd2] [--port DEV]

Auto-detects WFD1 (ESP32 / CH340, 4 MB) vs WFD2 (ESP32-S3 / USB-Serial/JTAG, 8 MB),
backs up the clock's whole flash first (see backup_usb.py), then flashes the matching
releases/wfd*-clock-merged.bin. After a first flash, set up WiFi (join the clock's
"WFD-Setup" network) and all future updates go over WiFi — no USB needed again.

The merged image fills the settings partition (nvs: WiFi and every setting) with 0xFF,
so writing it whole erases them. A clock that already runs this firmware keeps them:
the script asks it first (CFG) and then writes everything except nvs. --wipe-settings
writes the whole image anyway. (wfd-app's wfd-flash.exe does the same without Python.)

IMPORTANT (WFD1): the CH340 only enters flashing mode reliably on a USB 2.0 port.
If you get "Failed to connect" / "Wrong boot mode", move the cable to a USB 2.0
port (often the black ones, or on the back of the PC) and try again.
"""
import argparse
import json
import re
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import backup_usb

RELEASES = Path(__file__).parent / "releases"
MERGED = RELEASES / "wfd-clock-merged.bin"
PARTITION_TABLE = 0x8000


def partitions(image):
    """The partition table inside a merged image: [(name, type, subtype, offset, size)]."""
    out, at = [], PARTITION_TABLE
    while at + 32 <= len(image) and image[at:at + 2] == b"\xaa\x50":
        kind, sub, off, size = struct.unpack_from("<BBII", image, at + 2)
        out.append((image[at + 12:at + 28].split(b"\0")[0].decode(), kind, sub, off, size))
        at += 32
    return out


def plan(image, keep_settings):
    """What to write: [(address, bytes)]. Keeping settings skips the nvs (data/nvs) partition."""
    if not keep_settings:
        return [(0, image)]
    nvs = next(((off, size) for _, kind, sub, off, size in partitions(image) if kind == 1 and sub == 2), None)
    if nvs is None or nvs[0] + nvs[1] > len(image):
        raise ValueError("the image has no settings (nvs) partition to skip")
    start, end = nvs[0], nvs[0] + nvs[1]
    return [(0, image[:start]), (end, image[end:])]


def our_firmware(reply):
    """Our firmware answers CFG with `CFG {json}`: its build, or None for anything else."""
    for line in reply.splitlines():
        line = line.strip()
        if line.startswith("CFG "):
            try:
                cfg = json.loads(line[4:])
            except ValueError:
                return None
            return cfg.get("_fw") or "an older build"
    return None


def ask_cfg(port, seconds=5, target="wfd"):
    """Ask the clock over serial what it runs (it may be restarting from the port opening)."""
    import serial
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = port, 115200, 0.2
    if target == "wfd2":
        # ESP32-S3 USB-Serial/JTAG resets if DTR drops while RTS is high; keep RTS low and DTR high.
        s.rts = False
        s.dtr = True
    else:
        s.dtr = s.rts = False          # don't reset the ESP32 (CH340) on open
    try:
        s.open()
    except serial.SerialException:
        return None
    got, end, asked = "", time.time() + seconds, 0.0
    try:
        while time.time() < end:
            if time.time() - asked > 0.7:
                s.write(b"CFG\n")
                asked = time.time()
            got += s.read(512).decode("utf-8", "replace")
            fw = our_firmware(got)
            if fw:
                s.write(b"BYE\n")
                return fw
    finally:
        s.close()
    return None


def main():
    ap = argparse.ArgumentParser(description="Flash WFD / WFD2 custom firmware over USB.")
    ap.add_argument("--no-backup", action="store_true", help="skip full flash backup before writing")
    ap.add_argument("--wipe-settings", action="store_true", help="overwrite nvs (WiFi & settings)")
    ap.add_argument("--target", choices=list(backup_usb.TARGETS), help="override detected clock model")
    ap.add_argument("--port", help="override detected serial port")
    args_cli = ap.parse_args()

    det_port, det_target = backup_usb.find_device()
    port = args_cli.port or det_port
    target = args_cli.target or det_target or "wfd"
    if not port:
        sys.exit(backup_usb.not_found_message())

    cfg = backup_usb.TARGETS[target]
    merged = RELEASES / cfg["merged"]
    if not merged.exists():
        sys.exit(f"missing {merged} — build it with `pio run -e {target}` and `python make_release.py {target}`")

    print(f"Detected {target.upper()} ({cfg['chip']}) on {port}.")
    ours = None if args_cli.wipe_settings else ask_cfg(port, target=target)
    if ours:
        print(f"The clock runs this firmware ({ours}): its WiFi and settings will be kept.")
    if not args_cli.no_backup:
        print("Backing up your current firmware first (so you can revert)...")
        saved = backup_usb.backup(port, target=target)        # read full flash before we overwrite it
        if not ours and not args_cli.wipe_settings and saved:
            # it didn't answer CFG (busy, mid-restart), but is our firmware on it?
            stamp = re.search(rb"wfd-clock [A-Z][a-z]{2} [ 0-9]\d \d{4} \d\d:\d\d:\d\d", Path(saved).read_bytes())
            if stamp:
                ours = stamp.group().decode()
                print(f"The backup shows this firmware on the clock ({ours}): its WiFi and settings will be kept.")
    segments = plan(merged.read_bytes(), keep_settings=bool(ours))
    hint = " (use a USB 2.0 port if this fails)" if target == "wfd" else ""
    print(f"\nFlashing {merged.name} ({cfg['chip']}) to {port}{hint}...")
    with tempfile.TemporaryDirectory() as tmp:
        args = []
        for i, (addr, data) in enumerate(segments):
            part = Path(tmp) / f"part{i}.bin"
            part.write_bytes(data)
            args += [hex(addr), str(part)]
        cmd = [sys.executable, "-m", "esptool", "--chip", cfg["chip"], "--port", port,
               "--baud", "460800", "--before", "default-reset", "--after", "hard-reset",
               "write-flash", *args]
        rc = subprocess.run(cmd).returncode
    if rc == 0 and ours:
        print("\nDone. The clock is restarting on the new firmware with your settings.")
    elif rc == 0:
        print("\nDone. Now join the clock's 'WFD-Setup' WiFi on your phone and enter your "
              "2.4GHz network credentials. From then on, update over WiFi — no USB.")
    else:
        extra = " Most common fix: use a USB 2.0 port (not USB 3). See docs/FLASHING.md." if target == "wfd" else ""
        print(f"\nFlash failed.{extra}")
    sys.exit(rc)


if __name__ == "__main__":
    main()
