#!/usr/bin/env python3
"""patch_v21.py - Standalone, DMCA-safe Unified V2.1 firmware patcher & recovery packer.

Contains ZERO proprietary Turtle Beach firmware bytes. Users supply their own
verified official Turtle Beach stock firmware files:
  1. VelocityOneFlightStick_Firmware.bin        (Stock 1.1.6, 511,652 B, MD5 7A90AE133375158D8CE3BF58C877D3C1)
  2. update_VelocityOne_FlightStick_V1.0.7.bin  (Stock 1.0.7, 356,168 B, MD5 19C950F376B20F1ECC04C0EC13949758)

Outputs (in current directory or --out-dir):
  - recovery_116_unified_v21.bin  (544,728 B, MD5 01A11A79F23300B10DA1C9C4793732C6)
  - recovery_116_stock.bin        (544,728 B, MD5 B5656CBE10D55845EEBFB786E69FC706)

Usage:
  python patch_v21.py --fw116 VelocityOneFlightStick_Firmware.bin --fw107 update_VelocityOne_FlightStick_V1.0.7.bin
  python patch_v21.py  # auto-finds both files in the current directory
"""
import argparse
import hashlib
import os
import struct
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
import unified_v2_patch  # noqa: E402

STOCK_116_MD5 = "7A90AE133375158D8CE3BF58C877D3C1"
STOCK_107_MD5 = "19C950F376B20F1ECC04C0EC13949758"

EXPECTED_V21_MD5 = "01A11A79F23300B10DA1C9C4793732C6"
EXPECTED_STOCK_MD5 = "B5656CBE10D55845EEBFB786E69FC706"

SPLIT_OFFSET = 0x6B000
BOOT_7007_SIZE = 0x8000     # 0x08004000..0x0800BFFF (32 KB)
STAGE2_SIZE = 0x2000        # 0x0800C000..0x0800DFFF (8 KB)
ARM_TOTAL_SIZE = 1901 * 56  # 0x19FD8 (106,456 B) -> ends at 0x0801DFD7 < 0x0801E000
APP_SLICE_SIZE = ARM_TOTAL_SIZE - BOOT_7007_SIZE - STAGE2_SIZE  # 0xFFD8 (65,496 B)
APP_BASE = 0x0800E000
CH58X_FILE_START = 0x12CC8


def thumb_bw(src_addr: int, dst_addr: int) -> bytes:
    offset = dst_addr - (src_addr + 4)
    if offset & 1 or not (-(1 << 24) <= offset < (1 << 24)):
        raise ValueError(f"b.w out of range: 0x{src_addr:08x} -> 0x{dst_addr:08x}")
    imm = offset >> 1
    s = (imm >> 23) & 1
    i1 = (imm >> 22) & 1
    i2 = (imm >> 21) & 1
    imm10 = (imm >> 11) & 0x3FF
    imm11 = imm & 0x7FF
    j1 = (~(i1 ^ s)) & 1
    j2 = (~(i2 ^ s)) & 1
    return struct.pack("<HH", 0xF000 | (s << 10) | imm10, 0x9000 | (j1 << 13) | (j2 << 11) | imm11)


def apply_patch(app: bytearray, va: int, expect: bytes, repl: bytes, patched_set: set):
    assert len(expect) == len(repl), f"length mismatch at 0x{va:08x}"
    off = va - APP_BASE
    got = bytes(app[off : off + len(expect)])
    if got != expect:
        raise RuntimeError(f"Unexpected bytes at 0x{va:08x}: got {got.hex()}, expected {expect.hex()}")
    app[off : off + len(repl)] = repl
    for i in range(off, off + len(repl)):
        patched_set.add(i)


def verify_recovery_layout(blob: bytes):
    sz = len(blob)
    assert 0x40000 <= sz <= 0x90000, f"Size 0x{sz:x} outside [0x40000..0x90000]"
    assert blob[0x2F000] == 0x97 and blob[0x2F003] == 0x1F, "CH58x 0x2F000 magic mismatch"
    assert blob[0x3F000] == 0x6F and blob[0x3F003] == 0x52, "CH58x 0x3F000 magic mismatch"
    assert blob[0x14:0x18] == bytes.fromhex("a9bdf9f5"), "CH58x 0x14 magic mismatch"

    arm_len = sz - SPLIT_OFFSET
    assert arm_len == ARM_TOTAL_SIZE and arm_len % 56 == 0
    assert 0x08004000 + arm_len <= 0x0801E000, "ARM stream overflows 0x0801E000!"

    msp4, rst4 = struct.unpack_from("<II", blob, SPLIT_OFFSET)
    mspC, rstC = struct.unpack_from("<II", blob, SPLIT_OFFSET + BOOT_7007_SIZE)
    mspE, rstE = struct.unpack_from("<II", blob, SPLIT_OFFSET + BOOT_7007_SIZE + STAGE2_SIZE)
    assert msp4 == 0x20002EA8 and rst4 == 0x0800415D
    assert (mspC & 0x2FFE0000) == 0x20000000 and 0x0800C000 <= rstC < 0x0800E000
    assert mspE == 0x20006868 and rstE == 0x0800E15D


def build_image(raw116: bytes, raw107: bytes, modded: bool) -> bytes:
    stock_app = raw116[0x2000 : 0x2000 + APP_SLICE_SIZE]
    assert len(stock_app) == APP_SLICE_SIZE
    app = bytearray(stock_app)
    patched_set = set()

    if modded:
        # 1. Fix 0x1C boot sync memcpy length (31 -> 27 B)
        apply_patch(app, 0x08012AD4, bytes.fromhex("1f22"), bytes.fromhex("1b22"), patched_set)
        # 2. Fix signed-byte smulbb motor overflow -> unsigned muls
        apply_patch(app, 0x08017530, bytes.fromhex("10fb01f0"), bytes.fromhex("484300bf"), patched_set)
        apply_patch(app, 0x08017542, bytes.fromhex("11fb00f0"), bytes.fromhex("484300bf"), patched_set)
        # 3. Tunable H2 mini-stick deadzone reading profile_base[0x08]
        h2_orig = bytes(stock_app[0x080189C0 - APP_BASE : 0x080189C0 - APP_BASE + 94])
        apply_patch(app, 0x080189C0, h2_orig, unified_v2_patch.build_h2_deadzone_v2(), patched_set)
        # 4. Compact cmd 0x22 + NEW cmd 0x26 USB Profile Readback
        p22_orig = bytes(stock_app[0x0801756A - APP_BASE : 0x0801756A - APP_BASE + 50])
        apply_patch(app, 0x0801756A, p22_orig, unified_v2_patch.build_cm32_22_and_26_patch(), patched_set)
        # 5. In-place TIM1 Digital-mode debounce threshold: +-2 -> +-5 counts
        apply_patch(app, 0x08018DA6, bytes.fromhex("0228"), bytes.fromhex("0528"), patched_set)
        apply_patch(app, 0x08018DAA, bytes.fromhex("801c"), bytes.fromhex("401d"), patched_set)
        apply_patch(app, 0x08019242, bytes.fromhex("0228"), bytes.fromhex("0528"), patched_set)
        apply_patch(app, 0x08019246, bytes.fromhex("0220"), bytes.fromhex("0520"), patched_set)
        apply_patch(app, 0x08019258, bytes.fromhex("6ff00101"), bytes.fromhex("6ff00401"), patched_set)
        # 6. Unified V2.1 Report 3 tail cave (0x23, 0x24, 0x25, 0x26) at 0x0801DF64..0x0801DFD7
        cave = unified_v2_patch.build_cm32_v21_cave(0x0801DF64)
        assert 0x0801DF64 + len(cave) <= APP_BASE + APP_SLICE_SIZE
        hook = thumb_bw(0x080174B2, 0x0801DF64)
        apply_patch(app, 0x080174B2, bytes.fromhex("292804d1"), hook, patched_set)
        apply_patch(app, 0x0801DF64, b"\xff" * len(cave), cave, patched_set)

    diffs = [i for i in range(len(app)) if app[i] != stock_app[i]]
    stray = [i for i in diffs if i not in patched_set]
    assert not stray, f"Unexpected byte changes: {[hex(APP_BASE + i) for i in stray[:10]]}"

    ch58x = bytearray(raw116[CH58X_FILE_START:])
    assert len(ch58x) <= SPLIT_OFFSET
    if modded:
        unified_v2_patch.apply_ch58x_v2_patch(ch58x)
    ch58x_padded = bytes(ch58x) + b"\xff" * (SPLIT_OFFSET - len(ch58x))

    boot_7007 = raw107[0x40000 : 0x40000 + BOOT_7007_SIZE]
    stage2 = raw116[0x0000 : STAGE2_SIZE]
    blob = ch58x_padded + boot_7007 + stage2 + bytes(app)
    verify_recovery_layout(blob)
    return blob


def main():
    ap = argparse.ArgumentParser(
        description="Build Unified V2.1 & Stock 1.1.6 recovery images from official Turtle Beach files."
    )
    ap.add_argument("--fw116", default="VelocityOneFlightStick_Firmware.bin",
                    help="Path to official Stock 1.1.6 firmware (511,652 B)")
    ap.add_argument("--fw107", default="update_VelocityOne_FlightStick_V1.0.7.bin",
                    help="Path to official Stock 1.0.7 recovery image (356,168 B)")
    ap.add_argument("--out-dir", default=".", help="Output directory (default: current directory)")
    args = ap.parse_args()

    for label, path in (("Stock 1.1.6 (--fw116)", args.fw116), ("Stock 1.0.7 (--fw107)", args.fw107)):
        if not os.path.isfile(path):
            sys.exit(f"ERROR: {label} not found at: {path}\n"
                     "Provide both official Turtle Beach firmware files (see README.md).")

    raw116 = open(args.fw116, "rb").read()
    md5_116 = hashlib.md5(raw116).hexdigest().upper()
    if md5_116 != STOCK_116_MD5:
        sys.exit(f"ERROR: Stock 1.1.6 MD5 mismatch: got {md5_116}, expected {STOCK_116_MD5}")

    raw107 = open(args.fw107, "rb").read()
    md5_107 = hashlib.md5(raw107).hexdigest().upper()
    if md5_107 != STOCK_107_MD5:
        sys.exit(f"ERROR: Stock 1.0.7 MD5 mismatch: got {md5_107}, expected {STOCK_107_MD5}")

    os.makedirs(args.out_dir, exist_ok=True)

    v21_blob = build_image(raw116, raw107, modded=True)
    v21_md5 = hashlib.md5(v21_blob).hexdigest().upper()
    assert v21_md5 == EXPECTED_V21_MD5, f"V2.1 MD5 mismatch: {v21_md5} != {EXPECTED_V21_MD5}"
    v21_path = os.path.join(args.out_dir, "recovery_116_unified_v21.bin")
    open(v21_path, "wb").write(v21_blob)
    print(f"[OK] {v21_path} ({len(v21_blob):,} B, MD5 {v21_md5})")

    stock_blob = build_image(raw116, raw107, modded=False)
    stock_md5 = hashlib.md5(stock_blob).hexdigest().upper()
    assert stock_md5 == EXPECTED_STOCK_MD5, f"Stock MD5 mismatch: {stock_md5} != {EXPECTED_STOCK_MD5}"
    stock_path = os.path.join(args.out_dir, "recovery_116_stock.bin")
    open(stock_path, "wb").write(stock_blob)
    print(f"[OK] {stock_path} ({len(stock_blob):,} B, MD5 {stock_md5})")


if __name__ == "__main__":
    main()
