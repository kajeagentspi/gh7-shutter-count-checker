#!/usr/bin/env python3
"""Read Panasonic Lumix DC-GH7 serial number and hardware counters over USB.

In a previous firmware update, Panasonic removed the way to view these counters
in-camera, but the firmware still tracks them in EEPROM (mirrored into DRAM at
boot). This script reads them over USB Service Mode (04DA:2370).

Safety:
  100% read-only. Uses stock Service Mode OP 0x75 (25 halfword reads, 50 bytes
  total). Never writes to DRAM, flash, or EEPROM.

Install:
  pip install pyusb libusb-package
  (Windows: bind the WinUSB driver via Zadig if the camera isn't detected.)
"""

import argparse
import ctypes.util
import errno
import os
import struct
import sys
import time

try:
    import usb.core
    import usb.util
except ImportError:
    sys.exit("pyusb is required: pip install pyusb libusb-package")

VID = 0x04DA                # Panasonic USB Vendor ID
PID = 0x2370                # Lumix Service Mode Product ID
EP_OUT = 0x01               # Bulk OUT endpoint
EP_IN_CANDS = (0x81, 0x82)  # Bulk IN endpoint (auto-detected)
TIMEOUT_MS = 1500

# GH7 DRAM virtual addresses (EEPROM shadow in D01P, base 0x10F800000):
#   RAM-relative halfword index = (VA - 0x100000000) >> 1
DRAM_VA_BASE = 0x100000000
VA_MODEL = 0x10F88C020      # 16 bytes: NUL-terminated ASCII ("DC-GH7")
VA_SERIAL = 0x10F850000     # 14 bytes: 7 x byte-swapped u16 (13-char serial)
VA_COUNTERS = 0x10F82F000   # 20 bytes: 5 x u32 LE (PWRCNT..PWROFF)


def find_camera():
    """Find GH7 using pyusb's default backend discovery (backend-neutral)."""
    try:
        return usb.core.find(idVendor=VID, idProduct=PID)
    except usb.core.NoBackendError:
        # Fallback for environments where pyusb's default search misses bundled
        # libusb-package or Apple Silicon Homebrew (/opt/homebrew/lib).
        be = None
        try:
            import libusb_package
            be = libusb_package.get_libusb1_backend()
        except ImportError:
            pass
        if be is None:
            from usb.backend import libusb1
            be = libusb1.get_backend(
                find_library=lambda n: next(
                    (p for p in (
                        ctypes.util.find_library(n),
                        "/opt/homebrew/lib/libusb-1.0.dylib",
                        "/usr/local/lib/libusb-1.0.dylib",
                        "/opt/local/lib/libusb-1.0.dylib",
                    ) if p and (os.path.exists(p) or "/" not in p)),
                    None,
                )
            )
        if be is None:
            sys.exit(
                "No pyusb backend found.\n"
                "Install `pip install libusb-package`, `brew install libusb`, or `sudo apt install libusb-1.0-0`."
            )
        return usb.core.find(idVendor=VID, idProduct=PID, backend=be)


def clear_halt(dev, ep):
    """Best-effort clear STALL on an endpoint."""
    try:
        dev.clear_halt(ep)
    except (usb.core.USBError, ValueError):
        pass


def read_dram(dev, va, nbytes, state):
    """Read `nbytes` (even) from GH7 DRAM using read-only OP 0x75 halfword reads.

    Request (16 B): [08 00 FF 75] [widx: u32 LE] [00 * 6] [sum(b[1:14]) & 0xFF] [00]
    Reply   (16 B): [08 00 .. 36] [val16: u16 LE] [..]    [sum(r[1:14]) & 0xFF] [00]
    """
    out = bytearray()
    for addr in range(va, va + nbytes, 2):
        head = struct.pack("<4BI6x", 0x08, 0x00, 0xFF, 0x75, (addr - DRAM_VA_BASE) >> 1)
        frame = head + bytes([sum(head[1:]) & 0xFF, 0x00])

        for _ in range(3):
            try:
                dev.ctrl_transfer(0x40, 0, 0, 0, None, timeout=TIMEOUT_MS)
                if dev.write(EP_OUT, frame, timeout=TIMEOUT_MS) != 16:
                    raise OSError("short bulk OUT write")
                time.sleep(0.02)  # Camera needs ~20 ms to prepare reply
                dev.ctrl_transfer(0x40, 0, 0, 1, None, timeout=TIMEOUT_MS)

                if state["ep_in"] is None:
                    for cand in EP_IN_CANDS:
                        try:
                            cls_byte = bytes(dev.read(cand, 1, timeout=TIMEOUT_MS))
                            state["ep_in"] = cand
                            break
                        except (usb.core.USBError, ValueError):
                            clear_halt(dev, cand)
                    else:
                        raise OSError("no bulk IN response on 0x81/0x82")
                else:
                    cls_byte = bytes(dev.read(state["ep_in"], 1, timeout=TIMEOUT_MS))

                if cls_byte != b"\x08":
                    raise OSError("unexpected reply class %r" % (cls_byte,))
                dev.ctrl_transfer(0x40, 0, 0, 1, None, timeout=TIMEOUT_MS)
                rep = bytes(dev.read(state["ep_in"], 16, timeout=TIMEOUT_MS))
                if (
                    len(rep) != 16
                    or rep[0] != 0x08
                    or rep[3] != 0x36
                    or rep[14] != (sum(rep[1:14]) & 0xFF)
                    or rep[15] != 0x00
                ):
                    raise OSError("bad reply frame: %s" % rep.hex())
                out += rep[4:6]
                break
            except (usb.core.USBError, OSError, ValueError):
                clear_halt(dev, state["ep_in"] or EP_IN_CANDS[0])
                clear_halt(dev, EP_OUT)
                time.sleep(0.05)
        else:
            raise RuntimeError("OP 0x75 read failed at 0x%x" % addr)
    return bytes(out)


def main():
    argparse.ArgumentParser(
        description="Read Panasonic Lumix DC-GH7 serial number and hardware counters over USB Service Mode (100% read-only)."
    ).parse_args()

    dev = find_camera()
    if dev is None:
        hint = "\nOn Windows, bind the WinUSB driver to 04DA:2370 via Zadig." if os.name == "nt" else ""
        sys.exit("GH7 (%04X:%04X) not found in USB Service Mode.%s" % (VID, PID, hint))

    try:
        try:
            dev.detach_kernel_driver(0)
        except (NotImplementedError, usb.core.USBError):
            pass
        usb.util.claim_interface(dev, 0)
    except usb.core.USBError as e:
        if e.errno == errno.EACCES:
            sys.exit("Permission denied opening GH7 USB device. Retry with sudo or add a udev rule for 04da:2370.")
        sys.exit("Could not claim GH7 USB interface: %s" % e)

    state = {"ep_in": None}
    try:
        model = read_dram(dev, VA_MODEL, 16, state).split(b"\x00", 1)[0].decode("ascii", "replace")
        raw_sn = read_dram(dev, VA_SERIAL, 14, state)
        serial = struct.pack(">7H", *struct.unpack("<7H", raw_sn))[:13].rstrip(b"\x00").decode("ascii", "replace")
        pwrcnt, shtcnt, stbcnt, psvcnt, pwroff = struct.unpack("<5I", read_dram(dev, VA_COUNTERS, 20, state))
    finally:
        try:
            usb.util.release_interface(dev, 0)
        except usb.core.USBError:
            pass
        usb.util.dispose_resources(dev)

    if model != "DC-GH7":
        print("Warning: detected model %r (counter offsets are verified for DC-GH7)." % (model,), file=sys.stderr)

    print("MODEL:  %s" % (model or "unknown"))
    print("NO.:    %s" % serial)
    print("PWRCNT: %-10d (power-on count)" % pwrcnt)
    print("SHTCNT: %-10d (mechanical shutter actuations)" % shtcnt)
    print("STBCNT: %-10d (built-in flash count, unused on GH7)" % stbcnt)
    print("PSVCNT: %-10d (power-save sleep/wake count)" % psvcnt)
    print("PWROFF: %-10d (clean power-off count)" % pwroff)


if __name__ == "__main__":
    main()
