"""Refresh releases/ from the last `pio run` in clock/:

    python make_release.py           # refresh every target that has been built
    python make_release.py wfd       # WFD1 (ESP32, 4 MB)
    python make_release.py wfd2      # WFD2 (ESP32-S3, 8 MB)
    python make_release.py all       # both targets

Writes per target into releases/:
- wfd-clock-firmware.bin  / wfd2-clock-firmware.bin   the app image, for OTA
- wfd-clock-merged.bin    / wfd2-clock-merged.bin     bootloader + partitions + boot_app0 + app (flash at 0x0)
- version.json            / version-wfd2.json         build stamp + protocol

Needs esptool (run via `uvx --from "esptool>=4.7,<5" esptool` if it isn't installed).
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import backup_usb

HERE = Path(__file__).resolve().parent
BUILD_ROOT = HERE / "clock" / ".pio" / "build"
OUT = HERE / "releases"
BOOT_APP0 = Path.home() / ".platformio/packages/framework-arduinoespressif32/tools/partitions/boot_app0.bin"


def build_info(app_bin: Path, main_cpp: Path, target: str = "wfd") -> dict:
    stamp = re.search(rb"wfd-clock [A-Z][a-z]{2} [ 0-9]{2} \d{4} [0-9:]{8}", app_bin.read_bytes())
    proto = re.search(r"#define WFD_PROTOCOL (\d+)", main_cpp.read_text(encoding="utf-8"))
    if not stamp or not proto:
        sys.exit("can't find the build stamp / WFD_PROTOCOL; build with `pio run` first")
    info = {"fw": stamp.group().decode(), "protocol": int(proto.group(1))}
    if target != "wfd":
        info["target"] = target
        info["chip"] = backup_usb.TARGETS[target]["chip"]
    return info


def esptool_cmd() -> list[str]:
    if shutil.which("esptool"):
        return [shutil.which("esptool")]
    return ["uvx", "-q", "--from", "esptool>=4.7,<5", "esptool"]


def merge(out: Path, target: str = "wfd"):
    cfg = backup_usb.TARGETS[target]
    build = BUILD_ROOT / target
    cmd = esptool_cmd() + [
        "--chip", cfg["chip"], "merge-bin", "-o", str(out),
        "--flash-mode", "dio", "--flash-freq", "80m", "--flash-size", cfg["flash_str"],
        cfg["boot_offset"], str(build / "bootloader.bin"),
        "0x8000", str(build / "partitions.bin"),
        "0xe000", str(BOOT_APP0),
        "0x10000", str(build / "firmware.bin"),
    ]
    res = subprocess.run(cmd)
    if res.returncode != 0:
        # esptool < 4.9 uses underscores instead of hyphens
        legacy = [a.replace("merge-bin", "merge_bin").replace("--flash-", "--flash_") for a in cmd]
        subprocess.run(legacy, check=True)


def release_target(target: str):
    cfg = backup_usb.TARGETS[target]
    app_bin = BUILD_ROOT / target / "firmware.bin"
    if not app_bin.exists():
        sys.exit(f"missing {app_bin}; run `pio run -e {target}` in clock/ first")
    OUT.mkdir(exist_ok=True)
    info = build_info(app_bin, HERE / "clock" / "src" / "main.cpp", target=target)
    shutil.copyfile(app_bin, OUT / cfg["firmware"])
    merge(OUT / cfg["merged"], target=target)
    (OUT / cfg["version"]).write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    print(f"releases/{cfg['merged']}: {info['fw']} (protocol {info['protocol']}, {cfg['chip']})")


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else None
    if arg == "all":
        targets = list(backup_usb.TARGETS)
    elif arg in backup_usb.TARGETS:
        targets = [arg]
    elif arg is None:
        targets = [t for t in backup_usb.TARGETS if (BUILD_ROOT / t / "firmware.bin").exists()] or ["wfd"]
    else:
        sys.exit(f"unknown target {arg!r} (expected wfd, wfd2, or all)")
    for target in targets:
        release_target(target)


if __name__ == "__main__":
    main()
