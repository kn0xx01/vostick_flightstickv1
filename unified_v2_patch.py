#!/usr/bin/env python3
"""unified_v2_patch.py - Unified V2 code-cave assembler for VelocityOne Flightstick 1.1.6.

CM32M101A (ARM Cortex-M4F, 0x0800E000..0x0801DFD7):
  - 0x08012AD4 (1 B): Fix stock 0x1C boot sync memcpy length (31 -> 27 B) so checksum
                      never clobbers 0x200022F3..0x200022F6.
  - 0x08017530 / 0x08017542 (8 B): Fix signed-byte smulbb -> muls on stock 0x21 0x01/0x02 motors.
  - 0x080189C0..0x08018A1D (94 B): In-place H2 deadzone scaler reading profile_base[0x08]
                      (0x200022DE = CH58x[0x06]), automatically persisted & synced on boot!
  - 0x080174B2 -> 0x0801DF64 (<= 116 B): Unified V2 Report 3 cave:
      * Preserves stock 0x29 reboot flag
      * 0x23 0x01 <idx 0..23> <G> <R> <B>       : Single RGB LED -> UART5 0xC2 0x01 (non-blocking)
      * 0x24 <off 0..0x1C> <val>                : Instant CM32M101A profile_base[off] write
                                                  (0x080194E0 auto-applies Curve/Vol/Sidetone/Mute/EQ!)
      * 0x25 <len 1..26> <payload...>           : Generic variable-length UART5 passthrough to CH58x

CH58x (RISC-V RV32IMC, VA 0x01000..0x6AFFF, .highcode VA 0x20002000):
  - VA 0x2577C (10 B): Home screen OLED banner -> "FLIGHTSTICK 1.1.6 V2"
  - VA 0x0EEA8 (4 B) & VA 0x064F4 (8 B): Factory default & boot LED theme = OFF (preset 0)
  - VA 0x06500 (8 B): TMR1 WS2812B DMA anti-flicker guard (wait for DMA idle before refresh)
  - VA 0x060C8 / 0x061E2 / 0x0D73C / 0x2000377A: keep_alive-free USB LED latch (0x20007A30)
  - VA 0x0EEE8 & VA 0x0D82E: 32-slot append-only wear-leveled flash ring buffer (0x6F800..0x6FFFF)
                             with memcmp skip-if-identical + 2 s coalescing debounce!
  - VA 0x0BF60: OLED USB override gate (0x20007A31) with rotary-dial/button auto-release
  - VA 0x05F0E: Extended UART5 0xC2 commands (via CM32 0x25 passthrough):
      * 0xC2 0x02 0x00                                    : Release USB LEDs -> built-in theme
      * 0xC2 0x02 0x01 <start> <count> <G> <R> <B> <ref>  : Zone LED fill
      * 0xC2 0x02 0x02 <count 1..5> <ref> (<idx G R B>)*N : Multi-LED batch
      * 0xC2 0x03 <cm32_off 2..0x1C> <val> <save_flag>    : Sync CH58x profile RAM + debounced flash save
      * 0xC2 0x04 0x00                                    : Release OLED -> stock UI
      * 0xC2 0x04 0x01 <refresh>                          : Clear OLED framebuffer
      * 0xC2 0x04 0x02 <row 0..7> <col> <flags> <ascii..> : Draw 5x7 ASCII text (flags: 1=clrRow, 2=inv, 4=ref)
      * 0xC2 0x04 0x03 <x> <y> <w> <h> <pct> <flags>      : Draw progress bar (flags: 1=border, 2=ref)
      * 0xC2 0x04 0x04                                    : Flush OLED_Refresh()
      * 0xC2 0x04 0x05 <contrast 0..255>                  : Set SSD1306 contrast (burn-in dim)
"""
import struct

# ===========================================================================
# 5x7 ASCII Font (0x20..0x7E, 95 chars x 5 bytes = 475 bytes, col-major LSB=top)
# ===========================================================================
FONT_5X7 = bytes([
    0x00,0x00,0x00,0x00,0x00,  # 0x20 ' '
    0x00,0x00,0x5F,0x00,0x00,  # 0x21 '!'
    0x00,0x07,0x00,0x07,0x00,  # 0x22 '"'
    0x14,0x7F,0x14,0x7F,0x14,  # 0x23 '#'
    0x24,0x2A,0x7F,0x2A,0x12,  # 0x24 '$'
    0x23,0x13,0x08,0x64,0x62,  # 0x25 '%'
    0x36,0x49,0x55,0x22,0x50,  # 0x26 '&'
    0x00,0x05,0x03,0x00,0x00,  # 0x27 '''
    0x00,0x1C,0x22,0x41,0x00,  # 0x28 '('
    0x00,0x41,0x22,0x1C,0x00,  # 0x29 ')'
    0x14,0x08,0x3E,0x08,0x14,  # 0x2A '*'
    0x08,0x08,0x3E,0x08,0x08,  # 0x2B '+'
    0x00,0x50,0x30,0x00,0x00,  # 0x2C ','
    0x08,0x08,0x08,0x08,0x08,  # 0x2D '-'
    0x00,0x60,0x60,0x00,0x00,  # 0x2E '.'
    0x20,0x10,0x08,0x04,0x02,  # 0x2F '/'
    0x3E,0x51,0x49,0x45,0x3E,  # 0x30 '0'
    0x00,0x42,0x7F,0x40,0x00,  # 0x31 '1'
    0x42,0x61,0x51,0x49,0x46,  # 0x32 '2'
    0x21,0x41,0x45,0x4B,0x31,  # 0x33 '3'
    0x18,0x14,0x12,0x7F,0x10,  # 0x34 '4'
    0x27,0x45,0x45,0x45,0x39,  # 0x35 '5'
    0x3C,0x4A,0x49,0x49,0x30,  # 0x36 '6'
    0x01,0x71,0x09,0x05,0x03,  # 0x37 '7'
    0x36,0x49,0x49,0x49,0x36,  # 0x38 '8'
    0x06,0x49,0x49,0x29,0x1E,  # 0x39 '9'
    0x00,0x36,0x36,0x00,0x00,  # 0x3A ':'
    0x00,0x56,0x36,0x00,0x00,  # 0x3B ';'
    0x08,0x14,0x22,0x41,0x00,  # 0x3C '<'
    0x14,0x14,0x14,0x14,0x14,  # 0x3D '='
    0x00,0x41,0x22,0x14,0x08,  # 0x3E '>'
    0x02,0x01,0x51,0x09,0x06,  # 0x3F '?'
    0x32,0x49,0x79,0x41,0x3E,  # 0x40 '@'
    0x7E,0x11,0x11,0x11,0x7E,  # 0x41 'A'
    0x7F,0x49,0x49,0x49,0x36,  # 0x42 'B'
    0x3E,0x41,0x41,0x41,0x22,  # 0x43 'C'
    0x7F,0x41,0x41,0x22,0x1C,  # 0x44 'D'
    0x7F,0x49,0x49,0x49,0x41,  # 0x45 'E'
    0x7F,0x09,0x09,0x09,0x01,  # 0x46 'F'
    0x3E,0x41,0x49,0x49,0x7A,  # 0x47 'G'
    0x7F,0x08,0x08,0x08,0x7F,  # 0x48 'H'
    0x00,0x41,0x7F,0x41,0x00,  # 0x49 'I'
    0x20,0x40,0x41,0x3F,0x01,  # 0x4A 'J'
    0x7F,0x08,0x14,0x22,0x41,  # 0x4B 'K'
    0x7F,0x40,0x40,0x40,0x40,  # 0x4C 'L'
    0x7F,0x02,0x0C,0x02,0x7F,  # 0x4D 'M'
    0x7F,0x04,0x08,0x10,0x7F,  # 0x4E 'N'
    0x3E,0x41,0x41,0x41,0x3E,  # 0x4F 'O'
    0x7F,0x09,0x09,0x09,0x06,  # 0x50 'P'
    0x3E,0x41,0x51,0x21,0x5E,  # 0x51 'Q'
    0x7F,0x09,0x19,0x29,0x46,  # 0x52 'R'
    0x46,0x49,0x49,0x49,0x31,  # 0x53 'S'
    0x01,0x01,0x7F,0x01,0x01,  # 0x54 'T'
    0x3F,0x40,0x40,0x40,0x3F,  # 0x55 'U'
    0x1F,0x20,0x40,0x20,0x1F,  # 0x56 'V'
    0x3F,0x40,0x38,0x40,0x3F,  # 0x57 'W'
    0x63,0x14,0x08,0x14,0x63,  # 0x58 'X'
    0x07,0x08,0x70,0x08,0x07,  # 0x59 'Y'
    0x61,0x51,0x49,0x45,0x43,  # 0x5A 'Z'
    0x00,0x7F,0x41,0x41,0x00,  # 0x5B '['
    0x02,0x04,0x08,0x10,0x20,  # 0x5C '\'
    0x00,0x41,0x41,0x7F,0x00,  # 0x5D ']'
    0x04,0x02,0x01,0x02,0x04,  # 0x5E '^'
    0x40,0x40,0x40,0x40,0x40,  # 0x5F '_'
    0x00,0x01,0x02,0x04,0x00,  # 0x60 '`'
    0x20,0x54,0x54,0x54,0x78,  # 0x61 'a'
    0x7F,0x48,0x44,0x44,0x38,  # 0x62 'b'
    0x38,0x44,0x44,0x44,0x20,  # 0x63 'c'
    0x38,0x44,0x44,0x48,0x7F,  # 0x64 'd'
    0x38,0x54,0x54,0x54,0x18,  # 0x65 'e'
    0x08,0x7E,0x09,0x01,0x02,  # 0x66 'f'
    0x0C,0x52,0x52,0x52,0x3E,  # 0x67 'g'
    0x7F,0x08,0x04,0x04,0x78,  # 0x68 'h'
    0x00,0x44,0x7D,0x40,0x00,  # 0x69 'i'
    0x20,0x40,0x44,0x3D,0x00,  # 0x6A 'j'
    0x7F,0x10,0x28,0x44,0x00,  # 0x6B 'k'
    0x00,0x41,0x7F,0x40,0x00,  # 0x6C 'l'
    0x7C,0x04,0x18,0x04,0x78,  # 0x6D 'm'
    0x7C,0x08,0x04,0x04,0x78,  # 0x6E 'n'
    0x38,0x44,0x44,0x44,0x38,  # 0x6F 'o'
    0x7C,0x14,0x14,0x14,0x08,  # 0x70 'p'
    0x08,0x14,0x14,0x18,0x7C,  # 0x71 'q'
    0x7C,0x08,0x04,0x04,0x08,  # 0x72 'r'
    0x48,0x54,0x54,0x54,0x20,  # 0x73 's'
    0x04,0x3F,0x44,0x40,0x20,  # 0x74 't'
    0x3C,0x40,0x40,0x20,0x7C,  # 0x75 'u'
    0x1C,0x20,0x40,0x20,0x1C,  # 0x76 'v'
    0x3C,0x40,0x30,0x40,0x3C,  # 0x77 'w'
    0x44,0x28,0x10,0x28,0x44,  # 0x78 'x'
    0x0C,0x50,0x50,0x50,0x3C,  # 0x79 'y'
    0x44,0x64,0x54,0x4C,0x44,  # 0x7A 'z'
    0x00,0x08,0x36,0x41,0x00,  # 0x7B '{'
    0x00,0x00,0x7F,0x00,0x00,  # 0x7C '|'
    0x00,0x41,0x36,0x08,0x00,  # 0x7D '}'
    0x10,0x08,0x08,0x10,0x08,  # 0x7E '~'
])
assert len(FONT_5X7) == 95 * 5


# ===========================================================================
# CM32M101A (ARM Thumb-2) Unified V2 Builders
# ===========================================================================

def _thumb_bw(src: int, dst: int) -> bytes:
    off = dst - (src + 4)
    assert (off & 1) == 0 and -(1 << 24) <= off < (1 << 24)
    imm = off >> 1
    s = (imm >> 23) & 1; i1 = (imm >> 22) & 1; i2 = (imm >> 21) & 1
    j1 = (~(i1 ^ s)) & 1; j2 = (~(i2 ^ s)) & 1
    return struct.pack("<HH", 0xF000 | (s << 10) | ((imm >> 11) & 0x3FF), 0x9000 | (j1 << 13) | (j2 << 11) | (imm & 0x7FF))


def _thumb_bl(src: int, dst: int) -> bytes:
    off = dst - (src + 4)
    assert (off & 1) == 0 and -(1 << 24) <= off < (1 << 24)
    imm = off >> 1
    s = (imm >> 23) & 1; i1 = (imm >> 22) & 1; i2 = (imm >> 21) & 1
    j1 = (~(i1 ^ s)) & 1; j2 = (~(i2 ^ s)) & 1
    return struct.pack("<HH", 0xF000 | (s << 10) | ((imm >> 11) & 0x3FF), 0xD000 | (j1 << 13) | (j2 << 11) | (imm & 0x7FF))


def build_h2_deadzone_v2() -> bytes:
    """In-place 94-byte H2 axis scaler at 0x080189C0 reading 0x200022DE (profile_base + 0x08).

    Because 0x200022DE == CH58x[0x06], H2 deadzone is automatically persisted in CH58x
    flash (0x6F800..0x6FFFF) and synced to CM32M101A on boot via stock 0x1C packet!
    """
    base = 0x080189C0
    c = bytearray()

    def patch_bcond(pos: int, op: int, target: int):
        rel = (target - (pos + 4)) >> 1
        assert -128 <= rel <= 127
        struct.pack_into("<H", c, pos, op | (rel & 0xFF))

    c += struct.pack("<H", 0xB530)           # push {r4, r5, lr}
    ldr_pos = len(c)
    c += struct.pack("<H", 0x4D00)           # ldr r5, [pc, #lit] (0x200022DE)
    c += struct.pack("<H", 0x782D)           # ldrb r5, [r5]
    c += struct.pack("<H", 0x006D)           # lsls r5, r5, #1
    c += struct.pack("<H", 0xB905)           # cbnz r5, +4
    c += struct.pack("<H", 0x2596)           # movs r5, #0x96
    c += struct.pack("<H", 0x194C)           # adds r4, r1, r5
    c += struct.pack("<H", 0x4284)           # cmp r4, r0
    bhs_neg = len(c); c += b"\x00\x00"
    c += struct.pack("<H", 0x3B28)           # subs r3, #0x28
    c += struct.pack("<H", 0x4283)           # cmp r3, r0
    ble_ff = len(c); c += b"\x00\x00"
    c += struct.pack("<H", 0x1B00)           # subs r0, r0, r4
    c += struct.pack("<H", 0x01C2)           # lsls r2, r0, #7
    c += struct.pack("<H", 0x1B18)           # subs r0, r3, r4
    c += struct.pack("<HH", 0xFBB2, 0xF0F0)  # udiv r0, r2, r0
    c += struct.pack("<H", 0x307F)           # adds r0, #0x7f
    c += struct.pack("<H", 0x28FF)           # cmp r0, #0xff
    bls_done1 = len(c); c += b"\x00\x00"
    lbl_ff = len(c)
    c += struct.pack("<H", 0x20FF)           # movs r0, #0xff
    c += struct.pack("<H", 0xBD30)           # pop {r4, r5, pc}
    lbl_neg = len(c)
    c += struct.pack("<H", 0x1B4B)           # subs r3, r1, r5
    c += struct.pack("<H", 0x4283)           # cmp r3, r0
    bls_7f = len(c); c += b"\x00\x00"
    c += struct.pack("<HH", 0xF102, 0x0428)  # add.w r4, r2, #0x28
    c += struct.pack("<H", 0x4284)           # cmp r4, r0
    bhs_0a = len(c); c += b"\x00\x00"
    c += struct.pack("<H", 0x1A18)           # subs r0, r3, r0
    c += struct.pack("<H", 0x1B19)           # subs r1, r3, r4
    c += struct.pack("<HH", 0xEBC0, 0x13C0)  # rsb r3, r0, r0, lsl #7
    c += struct.pack("<HH", 0xFBB3, 0xF0F1)  # udiv r0, r3, r1
    c += struct.pack("<H", 0x287F)           # cmp r0, #0x7f
    bhs_0b = len(c); c += b"\x00\x00"
    c += struct.pack("<HH", 0xF1C0, 0x007F)  # rsb.w r0, r0, #0x7f
    c += struct.pack("<H", 0xBD30)           # pop {r4, r5, pc}
    lbl_0 = len(c)
    c += struct.pack("<H", 0x2000)           # movs r0, #0
    c += struct.pack("<H", 0xBD30)           # pop {r4, r5, pc}
    lbl_7f = len(c)
    c += struct.pack("<H", 0x207F)           # movs r0, #0x7f
    lbl_done = len(c)
    c += struct.pack("<H", 0xBD30)           # pop {r4, r5, pc}

    if (base + len(c)) & 3:
        c += struct.pack("<H", 0xBF00)
    lit_addr = base + len(c)
    c += struct.pack("<I", 0x200022DE)       # profile_base + 0x08 (synced!)
    while len(c) < 94:
        c += struct.pack("<H", 0xBF00)
    assert len(c) == 94

    patch_bcond(bhs_neg, 0xD200, lbl_neg)
    patch_bcond(ble_ff, 0xDD00, lbl_ff)
    patch_bcond(bls_done1, 0xD900, lbl_done)
    patch_bcond(bls_7f, 0xD900, lbl_7f)
    patch_bcond(bhs_0a, 0xD200, lbl_0)
    patch_bcond(bhs_0b, 0xD200, lbl_0)
    imm8 = (lit_addr - ((base + ldr_pos + 4) & ~3)) // 4
    struct.pack_into("<H", c, ldr_pos, 0x4D00 | imm8)
    return bytes(c)


def build_cm32_v2_cave(cave_addr: int = 0x0801DF64) -> bytes:
    """Unified V2 CM32M101A Report 3 cave (<= 116 B, fits 0x0801DF64..0x0801DFD7).

    Hooked at 0x080174B2 (replaces `cmp r0, #0x29; bne 0x080174C0`):
      - Preserves stock 0x29 (reboot flag)
      - 0x23 0x01 <idx 0..23> <G> <R> <B> : Single LED -> UART5 0xC2 0x01 (zero 3 ms stall!)
      - 0x24 <off 0..0x1C> <val>          : Write profile_base[off] (0x200022D6 + off);
                                            stock 0x080194E0 auto-applies Curve/Vol/Sidetone/Mute/EQ!
      - 0x25 <len 1..26> <payload...>     : Generic UART5 passthrough (copies into 0x200072A0..0x200072B9
                                            above SP=0x20006868 and kicks off UART5 TX ISR!)
    """
    c = bytearray()

    def pc() -> int:
        return cave_addr + len(c)

    def patch_bcond(pos: int, op: int, target_off: int):
        rel = (target_off - (pos + 4)) >> 1
        assert -128 <= rel <= 127, f"bcond out of range: {rel}"
        struct.pack_into("<H", c, pos, op | (rel & 0xFF))

    def patch_b(pos: int, target_off: int):
        rel = (target_off - (pos + 4)) >> 1
        assert -1024 <= rel <= 1023
        struct.pack_into("<H", c, pos, 0xE000 | (rel & 0x7FF))

    # 1. Preserve stock 0x29
    c += struct.pack("<HH", 0x2829, 0xD101)
    c += _thumb_bw(pc(), 0x080174B6)

    # Pre-load shared base r7 = 0x200022A0 once for 0x23, 0x24, 0x25 (r7 is saved/restored by epilogue)
    ldr_lit_base = len(c)
    c += struct.pack("<H", 0x4F00)           # ldr r7, [pc, #lit] (0x200022A0)

    # 2. Dispatch 0x23 / 0x25 / 0x24 (0x24 falls through into ret_tramp to save 2 B!)
    c += struct.pack("<H", 0x2823)           # cmp r0, #0x23
    beq_23 = len(c); c += b"\x00\x00"
    c += struct.pack("<H", 0x2825)           # cmp r0, #0x25
    beq_25 = len(c); c += b"\x00\x00"
    c += struct.pack("<H", 0x2824)           # cmp r0, #0x24
    bne_ret0 = len(c); c += b"\x00\x00"

    # 3. 0x24 <off 0..0x1C> <val> -> *(0x200022D6 + off) = val (falls through to ret_tramp)
    c += struct.pack("<HH", 0x78A1, 0x291C)  # ldrb r1, [r4, #2]; cmp r1, #0x1c
    bhi_ret1 = len(c); c += b"\x00\x00"
    c += struct.pack("<H", 0x3736)           # adds r7, #0x36 (-> 0x200022D6)
    c += struct.pack("<HH", 0x78E2, 0x547A)  # ldrb r2, [r4, #3]; strb r2, [r7, r1]

    ret_tramp = len(c)
    c += _thumb_bw(pc(), 0x080174C0)

    # 4. 0x23 0x01 <idx 0..23> <G> <R> <B> <extra> (0x200022A0[0] is permanently 0xC2 from boot)
    lbl_23 = len(c)
    c += struct.pack("<HH", 0x78A0, 0x2801)  # ldrb r0, [r4, #2]; cmp r0, #1
    bne_ret2 = len(c); c += b"\x00\x00"
    c += struct.pack("<HH", 0x78E1, 0x2917)  # ldrb r1, [r4, #3]; cmp r1, #23
    bhi_ret2 = len(c); c += b"\x00\x00"
    c += struct.pack("<H", 0x1C7A)           # adds r2, r7, #1 (copy dst = 0x200022A1)
    c += struct.pack("<H", 0x1CA3)           # adds r3, r4, #2 (copy src = r4+2)
    c += struct.pack("<H", 0x2106)           # movs r1, #6 (copy 6 bytes -> r2-r7 == 7!)
    b_copy_kick = len(c); c += b"\x00\x00"

    # 5. 0x25 <len 1..26> <payload...> -> scratch buf at 0x200072A0 (above SP=0x20006868, zero conflicts!)
    lbl_25 = len(c)
    c += struct.pack("<H", 0x78A1)           # ldrb r1, [r4, #2] (len)
    c += struct.pack("<HH", 0x1E48, 0x2819)  # subs r0, r1, #1; cmp r0, #25 (1..26)
    bhi_ret3 = len(c); c += b"\x00\x00"
    c += struct.pack("<HH", 0xF507, 0x47A0)  # add.w r7, r7, #0x5000 (-> 0x200072A0)
    c += struct.pack("<H", 0x003A)           # movs r2, r7 (copy dst)
    c += struct.pack("<H", 0x1CE3)           # adds r3, r4, #3 (copy src)

    # 6. Shared UART5 idle check + byte copy (r3 -> r2, count r1) + UART5 TX kickoff (buf=r7)
    lbl_copy_kick = len(c)
    c += struct.pack("<HH", 0x7830, 0x2800)  # ldrb r0, [r6]; cmp r0, #0 (UART5 busy?)
    bne_ret4 = len(c); c += b"\x00\x00"
    lbl_loop = len(c)
    c += struct.pack("<H", 0x7818)           # ldrb r0, [r3]
    c += struct.pack("<H", 0x7010)           # strb r0, [r2]
    c += struct.pack("<HH", 0x3301, 0x3201)  # adds r3, #1; adds r2, #1
    c += struct.pack("<H", 0x3901)           # subs r1, #1
    bne_loop = len(c); c += b"\x00\x00"      # bne lbl_loop

    # Kick off UART5 TX ISR: len = r2 - r7
    c += struct.pack("<H", 0x1BD2)           # subs r2, r2, r7 (exact tx_len!)
    c += struct.pack("<HH", 0xF8CA, 0x7000)  # str.w r7, [sl] (uart5_tx_ptr = r7)
    c += struct.pack("<H", 0x7032)           # strb r2, [r6]  (uart5_tx_len = tx_len)
    c += struct.pack("<HH", 0xF888, 0x5000)  # strb.w r5, [r8] (uart5_tx_idx = 1)
    c += struct.pack("<H", 0x7838)           # ldrb r0, [r7]  (first byte)
    c += _thumb_bl(pc(), 0x08012D94)         # bl UART5_SendByte(r0)
    b_ret2 = len(c); c += b"\x00\x00"

    if (cave_addr + len(c)) & 3:
        c += struct.pack("<H", 0xBF00)
    lit_c2 = cave_addr + len(c)
    c += struct.pack("<I", 0x200022A0)

    assert len(c) <= 116, f"CM32 V2 cave overflowed 116 B: {len(c)} B"

    patch_bcond(beq_23, 0xD000, lbl_23)
    patch_bcond(beq_25, 0xD000, lbl_25)
    patch_bcond(bne_ret0, 0xD100, ret_tramp)
    patch_bcond(bhi_ret1, 0xD800, ret_tramp)
    patch_bcond(bne_ret2, 0xD100, ret_tramp)
    patch_bcond(bhi_ret2, 0xD800, ret_tramp)
    patch_b(b_copy_kick, lbl_copy_kick)
    patch_bcond(bhi_ret3, 0xD800, ret_tramp)
    patch_bcond(bne_ret4, 0xD100, ret_tramp)
    patch_bcond(bne_loop, 0xD100, lbl_loop)
    patch_b(b_ret2, ret_tramp)

    imm8 = (lit_c2 - ((cave_addr + ldr_lit_base + 4) & ~3)) // 4
    assert 0 <= imm8 <= 255
    struct.pack_into("<H", c, ldr_lit_base, 0x4F00 | imm8)
    return bytes(c)


def build_cm32_22_and_26_patch() -> bytes:
    """50-byte in-place patch at 0x0801756A..0x0801759B (replaces cmd 0x22's bloated switch):
      - 0x0801756A..0x08017585 (28 B): Compact 100%-equivalent cmd 0x22 handler
      - 0x08017586..0x0801759B (22 B): NEW cmd 0x26 USB Profile Readback!
          Entered with r7 = 0x200022D6 (profile_base), r5 = 1, r9 = 0.
          Copies profile_base[0x04..0x1C] (25 B) into Input Report 1 bytes [24..48],
          writes marker 0x01 at byte [49], clears prev_report_buf[49] = 0 so the
          main loop's memcmp immediately pushes a fresh 51-byte Input Report 1 (<2 ms).
    """
    base = 0x0801756A
    c = bytearray()

    def pc() -> int:
        return base + len(c)

    def b_near(target: int) -> bytes:
        rel = (target - (pc() + 4)) >> 1
        assert -1024 <= rel <= 1023, f"b out of range: 0x{pc():x} -> 0x{target:x}"
        return struct.pack("<H", 0xE000 | (rel & 0x7FF))

    # --- Compact cmd 0x22 tail (0x0801756A..0x08017585, 28 B) ---
    c += struct.pack("<H", 0x7920)           # ldrb r0, [r4, #4]
    c += struct.pack("<H", 0x1E41)           # subs r1, r0, #1
    c += struct.pack("<H", 0x2902)           # cmp  r1, #2
    c += struct.pack("<H", 0xD800)           # bhi  +0 (skip next 2B strb)
    c += struct.pack("<H", 0x70B8)           # strb r0, [r7, #2]
    c += struct.pack("<HH", 0xF886, 0xB000)  # strb.w r11, [r6]
    c += struct.pack("<H", 0x7838)           # ldrb r0, [r7]
    c += struct.pack("<HH", 0xF888, 0x5000)  # strb.w r5, [r8]
    c += _thumb_bl(pc(), 0x08012D94)         # bl UART5_SendByte
    c += struct.pack("<H", 0x707D)           # strb r5, [r7, #1]
    c += b_near(0x080174C0)                  # b 0x080174C0
    assert pc() == 0x08017586, f"cmd 0x22 tail ended at 0x{pc():08x}, expected 0x08017586"

    # --- NEW cmd 0x26 USB Profile Readback (0x08017586..0x0801759B, 22 B) ---
    ldr_pos = len(c)
    c += struct.pack("<H", 0x4800)           # ldr  r0, [pc, #lit] -> 0x20004B0C (report_buf + 24)
    c += struct.pack("<H", 0x1D39)           # adds r1, r7, #4     -> 0x200022DA (profile_base + 4)
    c += struct.pack("<H", 0x2219)           # movs r2, #25        -> profile_base[0x04..0x1C]
    c += struct.pack("<H", 0x7645)           # strb r5, [r0, #25]  -> report_buf[49] = 0x01 (marker)
    c += struct.pack("<HH", 0xF880, 0x904C)  # strb.w r9, [r0, #0x4C] -> prev_buf[49] = 0 (trigger TX)
    c += _thumb_bl(pc(), 0x0800E180)         # bl __aeabi_memcpy(r0, r1, 25)
    c += b_near(0x080174C0)                  # b 0x080174C0
    assert pc() == 0x08017598, f"cmd 0x26 literal at 0x{pc():08x}, expected 0x08017598"
    c += struct.pack("<I", 0x20004B0C)       # literal: current_report_buf + 24
    assert len(c) == 50, f"22+26 patch len {len(c)} != 50"

    imm8 = (0x08017598 - ((base + ldr_pos + 4) & ~3)) // 4
    assert 0 <= imm8 <= 255
    struct.pack_into("<H", c, ldr_pos, 0x4800 | imm8)
    return bytes(c)


def build_cm32_v21_cave(cave_addr: int = 0x0801DF64) -> bytes:
    """Unified V2.1 CM32M101A Report 3 cave (<= 116 B, fits 0x0801DF64..0x0801DFD7).

    Same as V2 (0x29, 0x23 0x01, 0x24, 0x25) PLUS cmd 0x26 (USB Profile Readback)
    by using __aeabi_memcpy (0x0800E180) for the shared UART5 copy!
    """
    c = bytearray()

    def pc() -> int:
        return cave_addr + len(c)

    def patch_bcond(pos: int, op: int, target_off: int):
        rel = (target_off - (pos + 4)) >> 1
        assert -128 <= rel <= 127, f"bcond out of range: {rel}"
        struct.pack_into("<H", c, pos, op | (rel & 0xFF))

    def patch_b(pos: int, target_off: int):
        rel = (target_off - (pos + 4)) >> 1
        assert -1024 <= rel <= 1023
        struct.pack_into("<H", c, pos, 0xE000 | (rel & 0x7FF))

    # 1. Preserve stock 0x29
    c += struct.pack("<HH", 0x2829, 0xD101)
    c += _thumb_bw(pc(), 0x080174B6)

    # Load shared base r7 = 0x200022A0
    ldr_lit_base = len(c)
    c += struct.pack("<H", 0x4F00)           # ldr r7, [pc, #lit] (0x200022A0)

    # 2. Dispatch 0x23 / 0x25 / (0x24 | 0x26)
    c += struct.pack("<H", 0x2823)           # cmp r0, #0x23
    beq_23 = len(c); c += b"\x00\x00"
    c += struct.pack("<H", 0x2825)           # cmp r0, #0x25
    beq_25 = len(c); c += b"\x00\x00"
    c += struct.pack("<H", 0x3736)           # adds r7, #0x36 (-> 0x200022D6 = profile_base!)
    c += struct.pack("<H", 0x2826)           # cmp r0, #0x26
    c += struct.pack("<H", 0xD101)           # bne +2 (skip 4B b.w)
    c += _thumb_bw(pc(), 0x08017586)         # b.w cmd_26_readback
    c += struct.pack("<H", 0x2824)           # cmp r0, #0x24
    bne_ret0 = len(c); c += b"\x00\x00"

    # 3. 0x24 <off 0..0x1C> <val> -> *(profile_base + off) = val
    c += struct.pack("<HH", 0x78A1, 0x291C)  # ldrb r1, [r4, #2]; cmp r1, #0x1c
    bhi_ret1 = len(c); c += b"\x00\x00"
    c += struct.pack("<HH", 0x78E2, 0x547A)  # ldrb r2, [r4, #3]; strb r2, [r7, r1]

    ret_tramp = len(c)
    c += _thumb_bw(pc(), 0x080174C0)

    # 4. 0x23 0x01 <idx 0..23> <G> <R> <B> <extra>
    lbl_23 = len(c)
    c += struct.pack("<HH", 0x78A0, 0x2801)  # ldrb r0, [r4, #2]; cmp r0, #1
    bne_ret2 = len(c); c += b"\x00\x00"
    c += struct.pack("<HH", 0x78E1, 0x2917)  # ldrb r1, [r4, #3]; cmp r1, #23
    bhi_ret2 = len(c); c += b"\x00\x00"
    c += struct.pack("<H", 0x1C78)           # adds r0, r7, #1 (dst = 0x200022A1)
    c += struct.pack("<H", 0x1CA1)           # adds r1, r4, #2 (src = r4 + 2)
    c += struct.pack("<H", 0x2206)           # movs r2, #6     (len = 6 -> end-r7 == 7!)
    b_copy_kick = len(c); c += b"\x00\x00"

    # 5. 0x25 <len 1..26> <payload...> -> scratch buf 0x200072A0
    lbl_25 = len(c)
    c += struct.pack("<H", 0x78A2)           # ldrb r2, [r4, #2] (len)
    c += struct.pack("<HH", 0x1E50, 0x2819)  # subs r0, r2, #1; cmp r0, #25 (1..26)
    bhi_ret3 = len(c); c += b"\x00\x00"
    c += struct.pack("<HH", 0xF507, 0x47A0)  # add.w r7, r7, #0x5000 (-> 0x200072A0)
    c += struct.pack("<H", 0x0038)           # movs r0, r7     (dst)
    c += struct.pack("<H", 0x1CE1)           # adds r1, r4, #3 (src)

    # 6. Shared UART5 idle check + __aeabi_memcpy(r0, r1, r2) + UART5 TX kickoff
    lbl_copy_kick = len(c)
    c += struct.pack("<HH", 0x7833, 0x2B00)  # ldrb r3, [r6]; cmp r3, #0 (UART5 busy?)
    bne_ret4 = len(c); c += b"\x00\x00"
    c += _thumb_bl(pc(), 0x0800E180)         # bl __aeabi_memcpy(r0=dst, r1=src, r2=len) -> r0 = dst + len!
    c += struct.pack("<H", 0x1BC2)           # subs r2, r0, r7 (exact tx_len!)
    c += struct.pack("<HH", 0xF8CA, 0x7000)  # str.w r7, [sl]  (uart5_tx_ptr = r7)
    c += struct.pack("<H", 0x7032)           # strb r2, [r6]   (uart5_tx_len = tx_len)
    c += struct.pack("<HH", 0xF888, 0x5000)  # strb.w r5, [r8] (uart5_tx_idx = 1)
    c += struct.pack("<H", 0x7838)           # ldrb r0, [r7]   (first byte)
    c += _thumb_bl(pc(), 0x08012D94)         # bl UART5_SendByte(r0)
    b_ret2 = len(c); c += b"\x00\x00"

    if (cave_addr + len(c)) & 3:
        c += struct.pack("<H", 0xBF00)
    lit_c2 = cave_addr + len(c)
    c += struct.pack("<I", 0x200022A0)

    assert len(c) <= 116, f"CM32 V2.1 cave overflowed 116 B: {len(c)} B"

    patch_bcond(beq_23, 0xD000, lbl_23)
    patch_bcond(beq_25, 0xD000, lbl_25)
    patch_bcond(bne_ret0, 0xD100, ret_tramp)
    patch_bcond(bhi_ret1, 0xD800, ret_tramp)
    patch_bcond(bne_ret2, 0xD100, ret_tramp)
    patch_bcond(bhi_ret2, 0xD800, ret_tramp)
    patch_b(b_copy_kick, lbl_copy_kick)
    patch_bcond(bhi_ret3, 0xD800, ret_tramp)
    patch_bcond(bne_ret4, 0xD100, ret_tramp)
    patch_b(b_ret2, ret_tramp)

    imm8 = (lit_c2 - ((cave_addr + ldr_lit_base + 4) & ~3)) // 4
    assert 0 <= imm8 <= 255
    struct.pack_into("<H", c, ldr_lit_base, 0x4F00 | imm8)
    return bytes(c)


# ===========================================================================
# CH58x (RISC-V RV32IMC) Mini-Assembler & Unified V2 Patcher
# ===========================================================================

class RV32Asm:
    """Minimal, self-checking RV32IMC assembler with label resolution."""

    def __init__(self, base: int):
        self.base = base
        self.buf = bytearray()
        self.labels = {}
        self.fixups = []

    def pc(self) -> int:
        return self.base + len(self.buf)

    def label(self, name: str) -> int:
        self.labels[name] = self.pc()
        return self.labels[name]

    def align4(self):
        if self.pc() & 3:
            self.h(0x0001)  # c.nop

    def h(self, hw: int):
        self.buf += struct.pack("<H", hw & 0xFFFF)

    def w(self, word: int):
        self.buf += struct.pack("<I", word & 0xFFFFFFFF)

    def raw(self, data: bytes):
        self.buf += data

    # Standard 32-bit encoders
    def _i(self, imm, rs1, f3, rd, op):
        self.w(((imm & 0xFFF) << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | op)

    def _r(self, f7, rs2, rs1, f3, rd, op=0x33):
        self.w((f7 << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | op)

    def _s(self, imm, rs2, rs1, f3, op=0x23):
        u = imm & 0xFFF
        self.w((((u >> 5) & 0x7F) << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | ((u & 0x1F) << 7) | op)

    def addi(self, rd, rs1, imm):  self._i(imm, rs1, 0, rd, 0x13)
    def andi(self, rd, rs1, imm):  self._i(imm, rs1, 7, rd, 0x13)
    def ori(self, rd, rs1, imm):   self._i(imm, rs1, 6, rd, 0x13)
    def slli(self, rd, rs1, sh):   self._i(sh & 31, rs1, 1, rd, 0x13)
    def srli(self, rd, rs1, sh):   self._i(sh & 31, rs1, 5, rd, 0x13)
    def add(self, rd, rs1, rs2):   self._r(0, rs2, rs1, 0, rd)
    def sub(self, rd, rs1, rs2):   self._r(0x20, rs2, rs1, 0, rd)
    def mul(self, rd, rs1, rs2):   self._r(1, rs2, rs1, 0, rd)
    def divu(self, rd, rs1, rs2):  self._r(1, rs2, rs1, 5, rd)
    def srl(self, rd, rs1, rs2):   self._r(0, rs2, rs1, 5, rd)
    def lbu(self, rd, rs1, imm=0): self._i(imm, rs1, 4, rd, 0x03)
    def lw(self, rd, rs1, imm=0):  self._i(imm, rs1, 2, rd, 0x03)
    def sb(self, rs2, rs1, imm=0): self._s(imm, rs2, rs1, 0)
    def sw(self, rs2, rs1, imm=0): self._s(imm, rs2, rs1, 2)
    def lui(self, rd, hi20):       self.w(((hi20 & 0xFFFFF) << 12) | (rd << 7) | 0x37)
    def mv(self, rd, rs1):         self.addi(rd, rs1, 0)
    def li(self, rd, imm):
        if -2048 <= imm <= 2047:
            self.addi(rd, 0, imm)
        else:
            lo = imm & 0xFFF
            if lo >= 0x800: lo -= 0x1000
            hi = ((imm - lo) >> 12) & 0xFFFFF
            self.lui(rd, hi)
            if lo:
                self.addi(rd, rd, lo)

    def ret(self):                 self.h(0x8082)  # c.jr ra

    def _split_pc_rel(self, pc: int, target: int):
        delta = (target - pc) & 0xFFFFFFFF
        if delta >= 0x80000000:
            delta -= 0x100000000
        lo = delta & 0xFFF
        if lo >= 0x800:
            lo -= 0x1000
        hi = ((delta - lo) >> 12) & 0xFFFFF
        return hi, lo

    def la(self, rd: int, target):
        if isinstance(target, str):
            pos = len(self.buf)
            self.fixups.append(("la", pos, rd, target))
            self.w(0); self.w(0)
        else:
            hi, lo = self._split_pc_rel(self.pc(), target)
            self.w((hi << 12) | (rd << 7) | 0x17)
            self.addi(rd, rd, lo)

    def call_far(self, target: int, tmp: int = 6, rd: int = 1):
        hi, lo = self._split_pc_rel(self.pc(), target)
        self.w((hi << 12) | (tmp << 7) | 0x17)
        self._i(lo, tmp, 0, rd, 0x67)

    def j_far(self, target: int, tmp: int = 5):
        self.call_far(target, tmp=tmp, rd=0)

    def jal(self, target, rd: int = 1):
        if isinstance(target, str):
            pos = len(self.buf)
            self.fixups.append(("jal", pos, rd, target))
            self.w(0)
        else:
            self.w(self._enc_jal(self.pc(), target, rd))

    def j(self, target):
        self.jal(target, rd=0)

    def _br(self, f3: int, rs1: int, rs2: int, target):
        if isinstance(target, str):
            pos = len(self.buf)
            self.fixups.append(("br", pos, (f3, rs1, rs2), target))
            self.w(0)
        else:
            self.w(self._enc_br(self.pc(), f3, rs1, rs2, target))

    def beq(self, rs1, rs2, t):  self._br(0, rs1, rs2, t)
    def bne(self, rs1, rs2, t):  self._br(1, rs1, rs2, t)
    def blt(self, rs1, rs2, t):  self._br(4, rs1, rs2, t)
    def bge(self, rs1, rs2, t):  self._br(5, rs1, rs2, t)
    def bltu(self, rs1, rs2, t): self._br(6, rs1, rs2, t)
    def bgeu(self, rs1, rs2, t): self._br(7, rs1, rs2, t)

    @staticmethod
    def _enc_jal(pc: int, target: int, rd: int) -> int:
        imm = target - pc
        assert (imm & 1) == 0 and -(1 << 20) <= imm < (1 << 20), f"jal out of range: {hex(pc)}->{hex(target)}"
        u = imm & 0x1FFFFF
        return (((u>>20)&1)<<31) | (((u>>1)&0x3FF)<<21) | (((u>>11)&1)<<20) | (((u>>12)&0xFF)<<12) | (rd<<7) | 0x6F

    @staticmethod
    def _enc_br(pc: int, f3: int, rs1: int, rs2: int, target: int) -> int:
        imm = target - pc
        assert (imm & 1) == 0 and -4096 <= imm < 4096, f"br out of range: {hex(pc)}->{hex(target)}"
        u = imm & 0x1FFF
        return (((u>>12)&1)<<31) | (((u>>5)&0x3F)<<25) | (rs2<<20) | (rs1<<15) | (f3<<12) | (((u>>1)&0xF)<<8) | (((u>>11)&1)<<7) | 0x63

    def finish(self) -> bytes:
        for kind, pos, meta, name in self.fixups:
            assert name in self.labels, f"undefined label: {name}"
            tgt = self.labels[name]
            pc = self.base + pos
            if kind == "jal":
                struct.pack_into("<I", self.buf, pos, self._enc_jal(pc, tgt, meta))
            elif kind == "br":
                f3, rs1, rs2 = meta
                struct.pack_into("<I", self.buf, pos, self._enc_br(pc, f3, rs1, rs2, tgt))
            elif kind == "la":
                hi, lo = self._split_pc_rel(pc, tgt)
                struct.pack_into("<II", self.buf, pos, (hi << 12) | (meta << 7) | 0x17, ((lo & 0xFFF) << 20) | (meta << 15) | (meta << 7) | 0x13)
        return bytes(self.buf)


# Register aliases
ZERO, RA, SP, GP, TP = 0, 1, 2, 3, 4
T0, T1, T2 = 5, 6, 7
S0, S1 = 8, 9
A0, A1, A2, A3, A4, A5, A6, A7 = 10, 11, 12, 13, 14, 15, 16, 17
S2, S3, S4, S5, S6, S7, S8, S9, S10, S11 = 18, 19, 20, 21, 22, 23, 24, 25, 26, 27
T3, T4, T5, T6 = 28, 29, 30, 31


def apply_ch58x_oled_banner_v2(ch: bytearray) -> None:
    """Patch home screen 128x64 bitmap (VA 0x2577C) to read 'FLIGHTSTICK 1.1.6 V2'."""
    off = 0x2577C - 0x1000

    def set_px(x: int, y: int, val: int):
        idx = off + y * 16 + (x >> 3)
        if val:
            ch[idx] |= (1 << (x & 7))
        else:
            ch[idx] &= ~(1 << (x & 7))

    for y in range(2, 7):
        for x in range(51, 67):
            set_px(x, y, 0)

    glyphs = [
        (51, ["###", "#..", "###", "#.#", "###"]),  # 6
        (56, ["#.#", "#.#", "#.#", "#.#", ".#."]),  # V
        (60, ["###", "..#", "###", "#..", "###"]),  # 2
    ]
    for gx, rows in glyphs:
        for dy, r in enumerate(rows):
            for dx, px in enumerate(r):
                set_px(gx + dx, 2 + dy, 1 if px == "#" else 0)


def apply_ch58x_v2_patch(ch: bytearray) -> list:
    """Apply all CH58x Unified V2 patches (banner, default OFF, TMR1 guard, flash ring, Bulk LED, OLED HUD)."""
    # 1. Home screen OLED banner -> "FLIGHTSTICK 1.1.6 V2"
    apply_ch58x_oled_banner_v2(ch)

    # SRAM flags (right after BSS end 0x20007A30, 1472 B below SP 0x20008000)
    FLAG_LED = 0x20007A30        # 1 = USB LEDs latched
    FLAG_OLED = 0x20007A31       # 1 = USB owns OLED
    FLAG_SAVE_PEND = 0x20007A32  # 1 = debounced USB flash save pending
    SAVE_TICK = 0x20007A34       # uint32 tick of last USB profile edit

    # Known stock CH58x addresses
    SYS_TICK = 0x20004384
    UART_RX_BUF = 0x20004488
    UART_RX_LEN = 0x20004487     # rx count? (we use null-term or max 20 chars)
    LED_DMA_BUF = 0x20004508
    FLASH_REC_BUF = 0x20004E80   # 64-byte staging buffer (magic + 29B profile)
    PROFILE_RAM = 0x20004FAC     # 29-byte profile RAM (CH58x[i] == CM32[i+2])
    OLED_ROTARY = 0x20004FA8     # signed int8 rotary encoder delta
    OLED_BTN_STAT = 0x20004FA9   # bits 0..1 = OLED button events
    OLED_DIRTY = 0x2000555A      # 1 = force immediate home-screen redraw
    OLED_MENU_PAGE = 0x2000511A  # 0 = home screen, 1 = menu sub-items
    LED_TEST_MODE = 0x20004FCA
    FLASH_DIRTY = 0x2000511C     # stock immediate flash save flag
    OLED_FB = 0x2000556C         # 1024-byte OLED framebuffer

    FN_MEMSET = 0x02F06
    FN_MEMCPY = 0x0FCBE
    FN_SET_LED_RGB = 0x06198
    FN_APPLY_PRESET = 0x061E2
    FN_LED_REFRESH = 0x06500
    FN_OLED_CMD = 0x2000333E
    FN_OLED_PIXEL = 0x200034D2
    FN_OLED_REFRESH = 0x20003560
    FN_OLED_FILLRECT = 0x200035BA
    FN_FLASH_API = 0x20003AD4

    BASE = 0x11A20
    a = RV32Asm(BASE)

    # ------------------------------------------------------------------
    # (1) TMR1 DMA anti-flicker guard for led_refresh (hooked at 0x06500)
    # ------------------------------------------------------------------
    a.label("safe_led_refresh")
    a.lui(T0, 0x40003)              # 0x40003000 - 0x7FE = 0x40002802 (R8_TMR1_CTRL_DMA)
    a.label("wait_tmr1")
    a.lbu(T1, T0, -0x7FE)
    a.andi(T1, T1, 8)               # bit 3 = DMA busy
    a.bne(T1, ZERO, "wait_tmr1")
    a.la(A1, LED_DMA_BUF)           # restore original 0x06500..0x06507
    a.j(0x06508)

    # ------------------------------------------------------------------
    # (2) USB LED latch hooks (h1: 0x060C8, h2: 0x061E2, h3: 0x0D73C, h4: 0x2000377A)
    # ------------------------------------------------------------------
    a.label("h1_c2_01")
    a.li(T1, 1)
    a.la(T0, FLAG_LED)
    a.sb(T1, T0, 0)
    a.jal(FN_LED_REFRESH)
    a.j(0x05DCC)

    a.label("h2_apply_preset")
    a.la(T0, FLAG_LED)
    a.sb(ZERO, T0, 0)
    a.h(0x1141); a.h(0xC606)        # orig: c.addi sp, -0x10; c.swsp ra, 0xc(sp)
    a.j(0x061E6)

    a.label("h3_anim_gate")
    a.la(T0, FLAG_LED)
    a.lbu(T0, T0, 0)
    a.bne(T0, ZERO, "h3_skip")
    a.j_far(0x2000272C, tmp=T1)
    a.label("h3_skip")
    a.ret()

    a.label("h4_repaint_gate")
    a.la(T0, FLAG_LED)
    a.lbu(T0, T0, 0)
    a.bne(T0, ZERO, "h4_skip")
    a.la(A5, LED_TEST_MODE)
    a.lbu(A5, A5, 0)
    a.j_far(0x20003782, tmp=T0)
    a.label("h4_skip")
    a.j_far(0x2000371E, tmp=T0)

    # ------------------------------------------------------------------
    # (3) Master OLED UI + Renderer gate (hooked at 0x0D5CA; gates 0x0B4FE, 0x0BF50, 0x0BBBA, 0x0C5C0 & all menus!)
    # ------------------------------------------------------------------
    a.label("oled_ui_gate")
    a.la(T0, FLAG_OLED)
    a.lbu(T1, T0, 0)
    a.beq(T1, ZERO, "oled_ui_orig")
    # Auto-release OLED if user turns rotary dial (0x20004FA8 != 0) or presses OLED button (0x20004FA9 & 3 != 0)
    a.la(T2, OLED_ROTARY)
    a.lbu(T1, T2, 0)
    a.bne(T1, ZERO, "oled_ui_release")
    a.lbu(T1, T2, 1)                # 0x20004FA9 (OLED_BTN_STAT)
    a.andi(T1, T1, 3)
    a.bne(T1, ZERO, "oled_ui_release")
    # USB still owns OLED -> skip ALL native OLED renderers & menus cleanly!
    a.j(0x0D63E)
    a.label("oled_ui_release")
    a.sb(ZERO, T0, 0)               # clear FLAG_OLED
    a.li(T1, 1)
    a.la(T2, OLED_DIRTY)
    a.sb(T1, T2, 0)                 # force instant native home-screen repaint
    a.label("oled_ui_orig")
    a.la(A4, OLED_MENU_PAGE)
    a.lbu(A4, A4, 0)
    a.beq(A4, ZERO, "oled_ui_home")
    a.j(0x0D5D6)
    a.label("oled_ui_home")
    a.j(0x0D8B6)

    # ------------------------------------------------------------------
    # (4) Wear-Leveled 32-Slot Flash Ring Buffer (0x6F800..0x6FFFF)
    #     Helper: find_latest_slot() -> A0 = slot addr (or 0 if none)
    # ------------------------------------------------------------------
    a.label("find_latest_slot")
    a.li(T0, 0x6FFC0)               # start at slot 31
    a.li(T1, 0x6F800)               # end at slot 0
    a.li(T2, 0x23456788)            # magic
    a.label("fls_loop")
    a.lw(A0, T0, 0)
    a.beq(A0, T2, "fls_found")
    a.beq(T0, T1, "fls_none")
    a.addi(T0, T0, -0x40)
    a.j("fls_loop")
    a.label("fls_found")
    a.mv(A0, T0)
    a.ret()
    a.label("fls_none")
    a.li(A0, 0)
    a.ret()

    # Boot load hook (replaces 0x0EEE8..0x0EEF3, 12 B)
    a.label("boot_flash_load")
    # Clear our 3 SRAM flags cleanly on boot
    a.la(T0, FLAG_LED)
    a.sb(ZERO, T0, 0)
    a.sb(ZERO, T0, 1)
    a.sb(ZERO, T0, 2)
    a.jal("find_latest_slot")
    a.beq(A0, ZERO, "boot_load_default")
    a.addi(A1, A0, 4)               # src = slot + 4
    a.la(A0, PROFILE_RAM)           # dst = 0x20004FAC
    a.li(A2, 0x1D)                  # 29 bytes (includes CH58x[0x06] = H2 deadzone!)
    a.jal(FN_MEMCPY)
    a.j(0x0EF0E)                    # continue stock boot UART5 0x1C sync
    a.label("boot_load_default")
    a.j(0x0EFCC)                    # stock profile_init_defaults (now defaults LED=OFF)

    # Flash save hook (replaces 0x0D82E..0x0D839, 12 B)
    # Checks stock FLASH_DIRTY (0x2000511C) OR (FLAG_SAVE_PEND && now - SAVE_TICK >= 2000)
    a.label("flash_save_hook")
    a.la(T0, FLASH_DIRTY)
    a.lbu(A5, T0, 0)
    a.bne(A5, ZERO, "do_flash_save")
    a.la(T1, FLAG_SAVE_PEND)
    a.lbu(A5, T1, 0)
    a.beq(A5, ZERO, "fs_done_ret")
    a.la(T2, SYS_TICK)
    a.lw(A4, T2, 0)
    a.la(T2, SAVE_TICK)
    a.lw(A3, T2, 0)
    a.sub(A4, A4, A3)
    a.li(A3, 2000)                  # 2,000 ms coalescing debounce
    a.bltu(A4, A3, "fs_done_ret")

    a.label("do_flash_save")
    # Clear both dirty flags
    a.la(T0, FLASH_DIRTY)
    a.sb(ZERO, T0, 0)
    a.la(T0, FLAG_SAVE_PEND)
    a.sb(ZERO, T0, 0)
    # Build 64-byte record in FLASH_REC_BUF (0x20004E80)
    a.la(A0, FLASH_REC_BUF)
    a.li(A1, 0xFF)
    a.li(A2, 0x40)
    a.jal(FN_MEMSET)
    a.la(T0, FLASH_REC_BUF)
    a.li(T1, 0x23456788)
    a.sw(T1, T0, 0)
    a.addi(A0, T0, 4)
    a.la(A1, PROFILE_RAM)
    a.li(A2, 0x1D)
    a.jal(FN_MEMCPY)

    # Find latest slot; if exists, memcmp 33 bytes -> SKIP ERASE & WRITE IF IDENTICAL!
    a.jal("find_latest_slot")
    a.mv(S1, A0)                    # S1 = latest slot (or 0)
    a.beq(S1, ZERO, "fs_erase_and_write")
    a.la(T0, FLASH_REC_BUF)
    a.li(T1, 0)
    a.li(T2, 33)
    a.label("fs_cmp_loop")
    a.add(A4, S1, T1)
    a.lbu(A4, A4, 0)
    a.add(A5, T0, T1)
    a.lbu(A5, A5, 0)
    a.bne(A4, A5, "fs_diff")
    a.addi(T1, T1, 1)
    a.bltu(T1, T2, "fs_cmp_loop")
    a.j("fs_done_ret")              # IDENTICAL -> 0 flash cycles!

    a.label("fs_diff")
    a.addi(S1, S1, 0x40)            # next slot
    a.li(T0, 0x70000)
    a.bgeu(S1, T0, "fs_erase_and_write")
    # Check if next slot is blank (all 0xFF across 16 words)
    a.li(T1, 0)
    a.li(T2, 0x40)
    a.li(T3, -1)
    a.label("fs_blank_chk")
    a.add(A4, S1, T1)
    a.lw(A4, A4, 0)
    a.bne(A4, T3, "fs_erase_and_write")
    a.addi(T1, T1, 4)
    a.bltu(T1, T2, "fs_blank_chk")
    a.j("fs_write_slot")            # Blank -> APPEND WITH ZERO ERASE!

    a.label("fs_erase_and_write")
    # Erase 2 KB ring buffer (8 x 256 B sectors: 0x6F800..0x6FFFF)
    a.li(S1, 0x6F800)
    a.label("fs_erase_loop")
    a.li(A0, 1)                     # ERASE
    a.mv(A1, S1)
    a.li(A2, 0)
    a.li(A3, 0x100)
    a.call_far(FN_FLASH_API, tmp=T0, rd=RA)
    a.addi(S1, S1, 0x100)
    a.li(T0, 0x70000)
    a.bltu(S1, T0, "fs_erase_loop")
    a.li(S1, 0x6F800)               # write into slot 0

    a.label("fs_write_slot")
    a.li(A0, 2)                     # WRITE
    a.mv(A1, S1)
    a.la(A2, FLASH_REC_BUF)
    a.li(A3, 0x40)
    a.call_far(FN_FLASH_API, tmp=T0, rd=RA)

    a.label("fs_done_ret")
    a.j(0x0D690)                    # original return when FLASH_DIRTY == 0 (0x0D836 - 0x1A8 = 0x0D68E? Wait: 0x0D836 - 0x1A8 = 0x0D68E!)
    # Fix target: 0x0D836: beqz a5, -0x1a8 -> 0x0D836 - 0x1A8 = 0x0D68E!
    a.buf = a.buf[:-4]
    a.j(0x0D68E)

    # ------------------------------------------------------------------
    # (5) Extended UART5 0xC2 Dispatcher (hooked at 0x05F0E; a5 = byte[1], s0 = 0x20004488)
    # ------------------------------------------------------------------
    a.label("c2_ext_dispatch")
    a.li(A4, 0x0F)
    a.beq(A5, A4, "c2_stock_0f")
    a.li(A4, 0x02)
    a.beq(A5, A4, "c2_bulk_led")
    a.li(A4, 0x03)
    a.beq(A5, A4, "c2_profile_sync")
    a.li(A4, 0x04)
    a.beq(A5, A4, "c2_oled_cmd")
    a.j(0x05DCC)

    a.label("c2_stock_0f")
    a.j(0x05F14)

    # --- 0xC2 0x02: Bulk / Zone RGB LEDs & Release ---
    a.label("c2_bulk_led")
    a.lbu(A4, S0, 2)                # mode
    a.beq(A4, ZERO, "c2_led_release")
    a.li(A3, 1)
    a.beq(A4, A3, "c2_led_zone")
    a.li(A3, 2)
    a.beq(A4, A3, "c2_led_batch")
    a.j(0x05DCC)

    a.label("c2_led_release")
    a.la(T0, FLAG_LED)
    a.sb(ZERO, T0, 0)
    a.la(T0, PROFILE_RAM + 0x14)
    a.lbu(A0, T0, 0)
    a.jal(FN_APPLY_PRESET)
    a.j(0x05DCC)

    # Zone Fill: [C2, 02, 01, start, count, G, R, B, refresh_flag]
    a.label("c2_led_zone")
    a.la(T0, FLAG_LED)
    a.li(T1, 1)
    a.sb(T1, T0, 0)
    a.lbu(S1, S0, 3)                # cur = start
    a.lbu(T2, S0, 4)                # count
    a.add(T2, S1, T2)               # end = start + count
    a.li(T3, 24)
    a.bltu(T2, T3, "lz_loop")
    a.mv(T2, T3)                    # clamp end <= 24
    a.label("lz_loop")
    a.bgeu(S1, T2, "lz_done")
    a.lbu(A1, S0, 5)                # G
    a.lbu(A0, S0, 6)                # R
    a.lbu(A2, S0, 7)                # B
    a.mv(A3, S1)                    # idx
    a.jal(FN_SET_LED_RGB)
    a.addi(S1, S1, 1)
    a.j("lz_loop")
    a.label("lz_done")
    a.lbu(A4, S0, 8)                # refresh_flag
    a.beq(A4, ZERO, "lz_ret")
    a.jal(FN_LED_REFRESH)
    a.label("lz_ret")
    a.j(0x05DCC)

    # Multi-LED Batch: [C2, 02, 02, count (1..5), refresh_flag, (idx, G, R, B)*count]
    a.label("c2_led_batch")
    a.la(T0, FLAG_LED)
    a.li(T1, 1)
    a.sb(T1, T0, 0)
    a.lbu(S1, S0, 3)                # count
    a.li(T3, 5)
    a.bltu(T3, S1, "lb_ret")        # if count > 5 abort
    a.addi(T2, S0, 5)               # ptr to first tuple
    a.label("lb_loop")
    a.beq(S1, ZERO, "lb_done")
    a.lbu(A3, T2, 0)                # idx
    a.li(T3, 23)
    a.bltu(T3, A3, "lb_next")       # skip if idx > 23
    a.lbu(A1, T2, 1)                # G
    a.lbu(A0, T2, 2)                # R
    a.lbu(A2, T2, 3)                # B
    a.jal(FN_SET_LED_RGB)
    a.label("lb_next")
    a.addi(T2, T2, 4)
    a.addi(S1, S1, -1)
    a.j("lb_loop")
    a.label("lb_done")
    a.lbu(A4, S0, 4)                # refresh_flag
    a.beq(A4, ZERO, "lb_ret")
    a.jal(FN_LED_REFRESH)
    a.label("lb_ret")
    a.j(0x05DCC)

    # --- 0xC2 0x03: USB Profile Sync + Debounced Flash Save ---
    # [C2, 03, cm32_off (2..0x1C), val, save_flag]
    a.label("c2_profile_sync")
    a.lbu(A4, S0, 2)                # cm32_off
    a.addi(A4, A4, -2)              # ch58x_off = cm32_off - 2 (0..26)
    a.li(A3, 26)
    a.bltu(A3, A4, "ps_ret")        # out of range
    a.lbu(A5, S0, 3)                # val
    a.la(T0, PROFILE_RAM)
    a.add(T0, T0, A4)
    a.sb(A5, T0, 0)
    a.lbu(A4, S0, 4)                # save_flag
    a.beq(A4, ZERO, "ps_ret")
    a.li(T1, 1)
    a.la(T0, FLAG_SAVE_PEND)
    a.sb(T1, T0, 0)
    a.la(T0, SYS_TICK)
    a.lw(T1, T0, 0)
    a.la(T0, SAVE_TICK)
    a.sw(T1, T0, 0)
    a.label("ps_ret")
    a.j(0x05DCC)

    # --- 0xC2 0x04: 128x64 OLED Telemetry HUD ---
    a.label("c2_oled_cmd")
    a.lbu(A4, S0, 2)                # op
    a.beq(A4, ZERO, "oled_release")
    # Latch USB OLED ownership
    a.la(T0, FLAG_OLED)
    a.li(T1, 1)
    a.sb(T1, T0, 0)
    a.li(A3, 1); a.beq(A4, A3, "oled_clear")
    a.li(A3, 2); a.beq(A4, A3, "oled_text")
    a.li(A3, 3); a.beq(A4, A3, "oled_bar")
    a.li(A3, 4); a.beq(A4, A3, "oled_flush")
    a.li(A3, 5); a.beq(A4, A3, "oled_contrast")
    a.j(0x05DCC)

    a.label("oled_release")
    a.la(T0, FLAG_OLED)
    a.sb(ZERO, T0, 0)
    a.li(T1, 1)
    a.la(T0, OLED_DIRTY)
    a.sb(T1, T0, 0)                 # trigger instant native home-screen repaint
    a.j(0x05DCC)

    a.label("oled_clear")
    a.la(A0, OLED_FB)
    a.li(A1, 0)
    a.li(A2, 1024)
    a.jal(FN_MEMSET)
    a.lbu(A4, S0, 3)                # refresh?
    a.beq(A4, ZERO, "oled_ret")
    a.call_far(FN_OLED_REFRESH, tmp=T0, rd=RA)
    a.j(0x05DCC)

    a.label("oled_flush")
    a.call_far(FN_OLED_REFRESH, tmp=T0, rd=RA)
    a.j(0x05DCC)

    a.label("oled_contrast")
    a.li(A0, 0x81)
    a.call_far(FN_OLED_CMD, tmp=T0, rd=RA)
    a.lbu(A0, S0, 3)
    a.call_far(FN_OLED_CMD, tmp=T0, rd=RA)
    a.j(0x05DCC)

    # OLED Progress Bar: [C2, 04, 03, x, y, w, h, pct(0..100), flags(1=border, 2=refresh)]
    a.label("oled_bar")
    a.addi(SP, SP, -32)
    a.sw(S2, SP, 0); a.sw(S3, SP, 4); a.sw(S4, SP, 8); a.sw(S5, SP, 12); a.sw(S6, SP, 16)
    a.lbu(S2, S0, 3)                # x
    a.lbu(S3, S0, 4)                # y
    a.lbu(S4, S0, 5)                # w
    a.lbu(S5, S0, 6)                # h
    a.beq(S4, ZERO, "ob_pop")
    a.beq(S5, ZERO, "ob_pop")
    a.lbu(S6, S0, 7)                # pct
    a.li(T0, 100)
    a.bltu(S6, T0, "ob_pct_ok")
    a.mv(S6, T0)
    a.label("ob_pct_ok")
    # Clear bounding box: OLED_FillRect(x, y, x+w-1, y+h-1, 0)
    a.mv(A0, S2); a.mv(A1, S3)
    a.add(A2, S2, S4); a.addi(A2, A2, -1)
    a.add(A3, S3, S5); a.addi(A3, A3, -1)
    a.li(A4, 0)
    a.call_far(FN_OLED_FILLRECT, tmp=T0, rd=RA)
    # Optional border (flags & 1)
    a.lbu(T1, S0, 8)
    a.andi(T1, T1, 1)
    a.beq(T1, ZERO, "ob_fill")
    # Top, bottom, left, right border lines via OLED_FillRect
    a.mv(A0, S2); a.mv(A1, S3); a.add(A2, S2, S4); a.addi(A2, A2, -1); a.mv(A3, S3); a.li(A4, 1)
    a.call_far(FN_OLED_FILLRECT, tmp=T0, rd=RA)
    a.mv(A0, S2); a.add(A1, S3, S5); a.addi(A1, A1, -1); a.add(A2, S2, S4); a.addi(A2, A2, -1); a.mv(A3, A1); a.li(A4, 1)
    a.call_far(FN_OLED_FILLRECT, tmp=T0, rd=RA)
    a.mv(A0, S2); a.mv(A1, S3); a.mv(A2, S2); a.add(A3, S3, S5); a.addi(A3, A3, -1); a.li(A4, 1)
    a.call_far(FN_OLED_FILLRECT, tmp=T0, rd=RA)
    a.add(A0, S2, S4); a.addi(A0, A0, -1); a.mv(A1, S3); a.mv(A2, A0); a.add(A3, S3, S5); a.addi(A3, A3, -1); a.li(A4, 1)
    a.call_far(FN_OLED_FILLRECT, tmp=T0, rd=RA)
    a.label("ob_fill")
    # Fill width = (w * pct) / 100
    a.mul(T0, S4, S6)
    a.li(T1, 100)
    a.divu(T0, T0, T1)
    a.beq(T0, ZERO, "ob_ref")
    a.mv(A0, S2); a.mv(A1, S3)
    a.add(A2, S2, T0); a.addi(A2, A2, -1)
    a.add(A3, S3, S5); a.addi(A3, A3, -1)
    a.li(A4, 1)
    a.call_far(FN_OLED_FILLRECT, tmp=T0, rd=RA)
    a.label("ob_ref")
    a.lbu(T1, S0, 8)
    a.andi(T1, T1, 2)
    a.beq(T1, ZERO, "ob_pop")
    a.call_far(FN_OLED_REFRESH, tmp=T0, rd=RA)
    a.label("ob_pop")
    a.lw(S2, SP, 0); a.lw(S3, SP, 4); a.lw(S4, SP, 8); a.lw(S5, SP, 12); a.lw(S6, SP, 16)
    a.addi(SP, SP, 32)
    a.j(0x05DCC)

    # OLED Text: [C2, 04, 02, row(0..7), col(0..127), flags(1=clrRow, 2=inv, 4=ref), chars... (max 20, null-term)]
    a.label("oled_text")
    a.addi(SP, SP, -32)
    a.sw(S2, SP, 0); a.sw(S3, SP, 4); a.sw(S4, SP, 8); a.sw(S5, SP, 12)
    a.sw(S6, SP, 16); a.sw(S7, SP, 20); a.sw(S8, SP, 24); a.sw(S9, SP, 28)
    a.lbu(S2, S0, 3)                # row (0..7)
    a.andi(S2, S2, 7)
    a.slli(S2, S2, 3)               # y0 = row * 8
    a.lbu(S3, S0, 4)                # x = col
    a.lbu(S4, S0, 5)                # flags
    # Clear row if flags & 1 (with 1 if inverted, else 0)
    a.andi(T0, S4, 1)
    a.beq(T0, ZERO, "ot_start")
    a.li(A0, 0); a.mv(A1, S2); a.li(A2, 127); a.addi(A3, S2, 7)
    a.srli(A4, S4, 1); a.andi(A4, A4, 1)  # bg = inv
    a.call_far(FN_OLED_FILLRECT, tmp=T0, rd=RA)

    a.label("ot_start")
    a.addi(S5, S0, 6)               # str ptr
    a.li(S6, 20)                    # max 20 chars (fits in 26B UART5 packet!)
    a.la(S7, "font_5x7")
    a.label("ot_char_loop")
    a.beq(S6, ZERO, "ot_done")
    a.lbu(T0, S5, 0)
    a.beq(T0, ZERO, "ot_done")      # null-terminated
    a.li(T1, 0x20)
    a.bltu(T0, T1, "ot_space")
    a.li(T1, 0x7E)
    a.bltu(T1, T0, "ot_space")
    a.addi(T0, T0, -0x20)
    a.j("ot_draw_glyph")
    a.label("ot_space")
    a.li(T0, 0)
    a.label("ot_draw_glyph")
    # glyph_ptr = font + ch * 5
    a.slli(T1, T0, 2)
    a.add(T1, T1, T0)
    a.add(S8, S7, T1)               # S8 = glyph col ptr
    a.li(S9, 0)                     # col_idx 0..4
    a.label("ot_col_loop")
    a.li(T0, 128)
    a.bgeu(S3, T0, "ot_done")       # clip right edge
    a.lbu(T2, S8, 0)                # col byte (7 bits)
    # Draw 7 vertical pixels
    a.li(S1, 0)                     # py 0..6
    a.label("ot_px_loop")
    a.srl(A2, T2, S1)
    a.andi(A2, A2, 1)
    # XOR with inv bit (flags & 2) >> 1
    a.srli(T0, S4, 1); a.andi(T0, T0, 1)
    a.beq(T0, ZERO, "ot_px_noinv")
    a.addi(A2, A2, -1); a.andi(A2, A2, 1)  # flip 0<->1
    a.label("ot_px_noinv")
    a.mv(A0, S3)                    # x
    a.add(A1, S2, S1)               # y = y0 + py
    a.call_far(FN_OLED_PIXEL, tmp=T0, rd=RA)
    a.addi(S1, S1, 1)
    a.li(T0, 7)
    a.bltu(S1, T0, "ot_px_loop")
    a.addi(S8, S8, 1)
    a.addi(S3, S3, 1)               # x++
    a.addi(S9, S9, 1)
    a.li(T0, 5)
    a.bltu(S9, T0, "ot_col_loop")
    a.addi(S3, S3, 1)               # 1px inter-char spacing
    a.addi(S5, S5, 1)
    a.addi(S6, S6, -1)
    a.j("ot_char_loop")

    a.label("ot_done")
    a.andi(T0, S4, 4)               # refresh?
    a.beq(T0, ZERO, "ot_pop")
    a.call_far(FN_OLED_REFRESH, tmp=T0, rd=RA)
    a.label("ot_pop")
    a.lw(S2, SP, 0); a.lw(S3, SP, 4); a.lw(S4, SP, 8); a.lw(S5, SP, 12)
    a.lw(S6, SP, 16); a.lw(S7, SP, 20); a.lw(S8, SP, 24); a.lw(S9, SP, 28)
    a.addi(SP, SP, 32)
    a.label("oled_ret")
    a.j(0x05DCC)

    # Embedded 5x7 ASCII Font (475 bytes)
    a.align4()
    a.label("font_5x7")
    a.raw(FONT_5X7)

    cave_bytes = a.finish()
    assert BASE + len(cave_bytes) <= 0x15000, f"CH58x V2 cave overflowed 0x15000: {len(cave_bytes)} B"

    def patch_ch(va: int, expect: bytes, repl: bytes, is_highcode: bool = False):
        ch_off = (va - 0x20002000 + 4) if is_highcode else (va - 0x1000)
        got = bytes(ch[ch_off : ch_off + len(expect)])
        if got != expect:
            raise RuntimeError(f"CH58x mismatch at VA 0x{va:08x}: got {got.hex()}, expected {expect.hex()}")
        assert len(expect) == len(repl), f"len mismatch at VA 0x{va:08x}"
        ch[ch_off : ch_off + len(repl)] = repl

    def enc_jal(pc, tgt): return struct.pack("<I", RV32Asm._enc_jal(pc, tgt, 0))
    def enc_auipc_jr(pc, tgt, tmp=5):
        tmp_a = RV32Asm(pc); tmp_a.j_far(tgt, tmp=tmp); return bytes(tmp_a.buf)

    # Install all CH58x V2 hooks + cave
    patch_ch(0x05F0E, bytes.fromhex("3d47e39ee7ea"), enc_jal(0x05F0E, a.labels["c2_ext_dispatch"]) + struct.pack("<H", 0x0001))
    patch_ch(0x060C8, bytes.fromhex("252909b3"), enc_jal(0x060C8, a.labels["h1_c2_01"]))
    patch_ch(0x061E2, bytes.fromhex("411106c6"), enc_jal(0x061E2, a.labels["h2_apply_preset"]))
    patch_ch(0x064F4, bytes.fromhex("17f5ff1f0345c5ac"), struct.pack("<HHHH", 0x4501, 0x0001, 0x0001, 0x0001))  # c.li a0, 0; nop*3
    patch_ch(0x06500, bytes.fromhex("97e5ff1f93858500"), enc_jal(0x06500, a.labels["safe_led_refresh"]) + struct.pack("<I", 0x00000013))
    patch_ch(0x0D5CA, bytes.fromhex("1787ff1f034707b56302072e"), enc_jal(0x0D5CA, a.labels["oled_ui_gate"]) + struct.pack("<II", 0x00000013, 0x00000013))
    patch_ch(0x0D682, bytes.fromhex("9787ff1f83c7a7a96398071a"), enc_jal(0x0D682, a.labels["flash_save_hook"]) + struct.pack("<II", 0x00000013, 0x00000013))
    patch_ch(0x0D73C, bytes.fromhex("1753ff1f670003ff"), enc_jal(0x0D73C, a.labels["h3_anim_gate"]) + struct.pack("<I", 0x00000013))
    patch_ch(0x0D82E, bytes.fromhex("9787ff1f83c7e78ee38c07e4"), enc_jal(0x0D82E, a.labels["flash_save_hook"]) + struct.pack("<II", 0x00000013, 0x00000013))
    patch_ch(0x0EEA8, bytes.fromhex("238ac700"), struct.pack("<I", 0x00078A23))  # sb zero, 0x14(a5) -> default LED=OFF!
    patch_ch(0x0EEE8, bytes.fromhex("b705070003a70580b7674523"), enc_jal(0x0EEE8, a.labels["boot_flash_load"]) + struct.pack("<II", 0x00000013, 0x00000013))
    patch_ch(0x2000377A, bytes.fromhex("9727000083c70785"), enc_auipc_jr(0x2000377A, a.labels["h4_repaint_gate"]), is_highcode=True)
    patch_ch(BASE, b"\xff" * len(cave_bytes), cave_bytes)

    return [(BASE, cave_bytes[: a.labels["font_5x7"] - BASE])]
