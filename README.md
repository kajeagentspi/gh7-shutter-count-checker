# GH7 Shutter Count Checker

Read the serial number and hardware counters (`PWRCNT`, `SHTCNT`, `STBCNT`, `PSVCNT`, `PWROFF`) from a **Panasonic Lumix DC-GH7** over USB Service Mode.

## Why?

In a previous firmware update, Panasonic removed the way to view these counters in-camera. The firmware still increments all hardware counters in EEPROM (mirrored into DRAM at boot) — this script reads them directly over USB.

## Sample Output

```text
MODEL:  DC-GH7
NO.:    XFL0000000000
PWRCNT: 420        (power-on count)
SHTCNT: 12345      (mechanical shutter actuations)
STBCNT: 0          (built-in flash count, unused on GH7)
PSVCNT: 18         (power-save sleep/wake count)
PWROFF: 415        (clean power-off count)
```

## Safety

- 100% read-only.
- Never writes to DRAM, flash, or EEPROM.
- Reads the camera model string (`DC-GH7`) first and warns if a different Lumix body is detected.

## Requirements

- Python 3

```bash
pip install pyusb libusb-package
```

`libusb-package` bundles prebuilt `libusb` binaries for Windows, macOS, and Linux so no manual `libusb` install is needed.

*(On Windows, bind the **WinUSB** driver via [Zadig](https://zadig.akeo.ie/) if the camera isn't detected.)*

## Usage

1. Put your GH7 into **USB Service Mode** and connect it via USB.
2. Run:
   ```bash
   python3 gh7_shutter_count.py
   ```
3. Power off the camera to exit Service Mode.

Verified on DC-GH7 firmware v1.8. Use at your own risk.
