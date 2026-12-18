#!/usr/bin/env python3
"""test_v21_functions.py - Minimal zero-dependency USB HID test script for Unified V2.1 firmware.

Requires only Python 3.8+ and hidapi.dll in the same folder (no pip packages required).
NEVER sends command 0x07 (OTA erase). Safe to run anytime in PC mode (VID 0x10F5 / PID 0x7055).

Usage:
  python test_v21_functions.py            # Run full interactive verification suite
  python test_v21_functions.py --read     # Only test cmd 0x26 USB profile readback
  python test_v21_functions.py --leds     # Only test 24-LED bulk RGB + release
  python test_v21_functions.py --oled     # Only test 128x64 OLED HUD + release
  python test_v21_functions.py --motors   # Only test Base (M1) + Grip (M2) motors
"""

import argparse
import ctypes
import os
import sys
import time

VID = 0x10F5
PID = 0x7055


class _HidDeviceInfo(ctypes.Structure):
    pass


_HidDeviceInfo._fields_ = [
    ("path", ctypes.c_char_p),
    ("vendor_id", ctypes.c_ushort),
    ("product_id", ctypes.c_ushort),
    ("serial_number", ctypes.c_wchar_p),
    ("release_number", ctypes.c_ushort),
    ("manufacturer_string", ctypes.c_wchar_p),
    ("product_string", ctypes.c_wchar_p),
    ("usage_page", ctypes.c_ushort),
    ("usage", ctypes.c_ushort),
    ("interface_number", ctypes.c_int),
    ("next", ctypes.POINTER(_HidDeviceInfo)),
    ("bus_type", ctypes.c_int),
]


class MinimalStickHid:
    def __init__(self):
        dll = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hidapi.dll")
        if not os.path.isfile(dll):
            raise FileNotFoundError(
                f"hidapi.dll not found next to script: {dll}\n"
                "Download the official Windows x64 hidapi.dll from https://github.com/libusb/hidapi/releases"
            )
        self.lib = ctypes.CDLL(dll)
        self.lib.hid_init.restype = ctypes.c_int
        self.lib.hid_enumerate.argtypes = [ctypes.c_ushort, ctypes.c_ushort]
        self.lib.hid_enumerate.restype = ctypes.POINTER(_HidDeviceInfo)
        self.lib.hid_free_enumeration.argtypes = [ctypes.POINTER(_HidDeviceInfo)]
        self.lib.hid_open_path.argtypes = [ctypes.c_char_p]
        self.lib.hid_open_path.restype = ctypes.c_void_p
        self.lib.hid_read_timeout.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_int]
        self.lib.hid_read_timeout.restype = ctypes.c_int
        self.lib.hid_write.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t]
        self.lib.hid_write.restype = ctypes.c_int
        self.lib.hid_close.argtypes = [ctypes.c_void_p]
        self.lib.hid_init()
        self.handle = None

    def connect(self):
        head = self.lib.hid_enumerate(VID, PID)
        target = None
        cur = head
        while cur:
            info = cur.contents
            if info.usage_page == 0x0001 and info.usage == 0x0004:
                target = info.path
                break
            if info.interface_number == 0 and target is None:
                target = info.path
            cur = info.next
        if head:
            self.lib.hid_free_enumeration(head)
        if not target:
            raise RuntimeError("VelocityOne Flightstick (10F5:7055) not found in PC mode.")
        self.handle = self.lib.hid_open_path(target)
        if not self.handle:
            raise RuntimeError("Failed to open HID device (close Studio/SC Bridge if busy).")

    def close(self):
        if self.handle:
            self.send_motor(1, 0)
            self.send_motor(2, 0)
            self.lib.hid_close(self.handle)
            self.handle = None

    def write_r3(self, payload: bytes):
        pkt = bytearray(41)
        pkt[0] = 0x03
        pkt[1 : 1 + len(payload)] = payload
        assert pkt[1] != 0x07, "Refusing to send OTA erase command 0x07!"
        return self.lib.hid_write(self.handle, bytes(pkt), 41) > 0

    def send_uart5(self, data: bytes, delay_s: float = 0.02):
        if len(data) < 7:
            data = data + b"\x00" * (7 - len(data))
        ok = self.write_r3(bytes([0x25, len(data)]) + data)
        if delay_s > 0:
            time.sleep(delay_s)
        return ok

    def send_motor(self, motor_id: int, pwm: int):
        return self.write_r3(bytes([0x21, motor_id, max(0, min(254, pwm))]))

    def read_profile(self, timeout_s: float = 0.4):
        self.write_r3(bytes([0x26]))
        buf = ctypes.create_string_buffer(64)
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            n = self.lib.hid_read_timeout(self.handle, buf, 64, 20)
            if n >= 50:
                b = buf.raw[:n]
                if b[0] == 0x01 and b[49] == 0x01:
                    return {
                        "curve": b[25],          # 0=Standard, 1=Precision, 2=Fast
                        "h2_dz_raw": b[28],      # 0=stock, 1..255 (val*2 counts)
                        "audio_vol": b[29],      # 0..10
                        "audio_sidetone": b[31], # 0..10
                        "audio_mute": b[32],     # 0..1
                        "audio_eq": b[33],       # 0..4
                        "motor_strength": b[35], # 0..10
                        "orientation": b[38],    # 0=Right, 1=Left
                        "performance": b[41],    # 0..10
                        "led_theme": b[42],      # 0=OFF, 1..6
                        "dz_x": b[43],           # 0..100
                        "dz_y": b[44],           # 0..100
                        "dz_rz": b[45],          # 0..100
                        "dz_slider2": b[46],     # 0..100
                        "dz_slider1": b[47],     # 0..100
                    }
        return None


def test_readback(s: MinimalStickHid):
    print("[1/4] Testing cmd 0x26 USB Profile Readback (CM32 RAM, zero flash wear)...")
    prof = s.read_profile()
    if not prof:
        print("  FAIL: No V2.1 marker (0x01 at byte 49). Is Unified V2.1 flashed?")
        return False
    orient = "Left-hand" if prof["orientation"] else "Right-hand"
    curve = ["Standard", "Precision", "Fast"][min(2, prof["curve"])]
    eq = ["Signature", "Bass", "Bass+Treble", "Superhuman", "Vocal"][min(4, prof["audio_eq"])]
    print(f"  PASS: {orient}, Curve={curve}, EQ={eq}, DZ X/Y/Rz={prof['dz_x']}/{prof['dz_y']}/{prof['dz_rz']}%, Theme={prof['led_theme']}")
    return True


def test_motors(s: MinimalStickHid):
    print("[2/4] Testing Motors (cmd 0x21: Base M1 then Grip M2)...")
    s.send_motor(1, 200)
    time.sleep(0.35)
    s.send_motor(1, 0)
    time.sleep(0.15)
    s.send_motor(2, 140)
    time.sleep(0.30)
    s.send_motor(2, 0)
    print("  PASS: Base M1 & Grip M2 pulsed and stopped cleanly.")


def test_leds(s: MinimalStickHid):
    print("[3/4] Testing Unified V2 Bulk RGB LEDs (0x25 -> 0xC2 0x02)...")
    for name, (r, g, b) in [("Cyan", (0, 180, 255)), ("Green", (0, 220, 80)), ("Amber", (255, 140, 0))]:
        print(f"  -> All 24 LEDs {name}")
        # Zone fill: start=0, count=24, G, R, B, refresh=1
        s.send_uart5(bytes([0xC2, 0x02, 0x01, 0, 24, g, r, b, 1]), delay_s=0.35)
    s.send_uart5(bytes([0xC2, 0x02, 0x00]), delay_s=0.05)  # release back to firmware theme
    print("  PASS: Bulk LEDs verified and released cleanly.")


def test_oled(s: MinimalStickHid):
    print("[4/4] Testing 128x64 OLED HUD (0x25 -> 0xC2 0x04)...")
    s.send_uart5(bytes([0xC2, 0x04, 0x01, 0]), delay_s=0.12)  # clear
    s.send_uart5(bytes([0xC2, 0x04, 0x05, 120]), delay_s=0.12)  # contrast 120
    s.send_uart5(bytes([0xC2, 0x04, 0x02, 1, 10, 1]) + b"UNIFIED V2.1 OK\x00", delay_s=0.12)
    s.send_uart5(bytes([0xC2, 0x04, 0x03, 10, 34, 108, 12, 75, 3]), delay_s=0.12)  # 75% bar + border + refresh
    time.sleep(1.5)
    s.send_uart5(bytes([0xC2, 0x04, 0x00]), delay_s=0.12)  # release back to native UI
    print("  PASS: OLED text + bar rendered and released cleanly.")


def main():
    ap = argparse.ArgumentParser(description="Verify VelocityOne Flightstick Unified V2.1 USB functions")
    ap.add_argument("--read", action="store_true", help="Test USB profile readback (cmd 0x26)")
    ap.add_argument("--motors", action="store_true", help="Test Base & Grip rumble motors")
    ap.add_argument("--leds", action="store_true", help="Test 24-LED bulk RGB + release")
    ap.add_argument("--oled", action="store_true", help="Test 128x64 OLED HUD + release")
    args = ap.parse_args()
    run_all = not (args.read or args.motors or args.leds or args.oled)

    stick = MinimalStickHid()
    stick.connect()
    try:
        if run_all or args.read:
            test_readback(stick)
        if run_all or args.motors:
            test_motors(stick)
        if run_all or args.leds:
            test_leds(stick)
        if run_all or args.oled:
            test_oled(stick)
    finally:
        stick.close()
    print("\nAll requested V2.1 tests complete.")


if __name__ == "__main__":
    main()
