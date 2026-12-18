# VelocityOne Flightstick — Unified V2.1 Firmware Release

Self-contained release package containing the **Unified V2.1** firmware, the **Stock 1.1.6** restore image, the official **Turtle Beach Recovery Tool**, and a zero-dependency Python verification script.

> [!WARNING]
> **DISCLAIMER — USE AT YOUR OWN RISK:** This is unofficial, community-modified firmware and is **not affiliated with or endorsed by Turtle Beach**. Flashing custom firmware, applying firmware patches, or performing rollbacks/recoveries carries inherent risk — including the possibility of **failed flashes, unexpected behavior, voided warranty, or a permanently bricked / inoperable device**. The author(s) and contributor(s) provide these files **"AS IS"** without warranty of any kind and are **not responsible or liable** for any bricked devices, failed firmware patches, failed rollbacks, hardware damage, or data loss resulting from their use. Proceed only if you understand and accept these risks.

---

## Package Contents

| File | Size | MD5 | Description |
| :--- | :---: | :--- | :--- |
| **`recovery_116_unified_v21.bin`** | 544,728 B | `01A11A79F23300B10DA1C9C4793732C6` | **Unified V2.1** modded firmware (latest) |
| **`recovery_116_stock.bin`** | 544,728 B | `B5656CBE10D55845EEBFB786E69FC706` | 100% unmodified **Stock 1.1.6** restore image |
| **`Cant help for now`** | — | — | Official Turtle Beach USB Recovery Tool |
| **`test_v21_functions.py`** + **`hidapi.dll`** | — | — | Minimal Python verification script (no `pip install` needed) |

---

## Firmware Versions & Feature Comparison

| Capability | Stock 1.1.6 | Unified V2.1 |
| :--- | :--- | :--- |
| **PC & Xbox Flight Controls** | Full native support | 100% preserved |
| **Primary 16 KB USB Recovery Bootloader** | Untouched | 100% preserved |
| **USB Rumble Motors (`0x21`)** | Signed-byte overflow bug above `127` | **Fixed** (full `0..254` unsigned range on Base M1 & Grip M2) |
| **Direct USB 24-LED RGB Control** | Not supported (BLE only) | **Yes** (`0x23` single + `0x25 -> 0xC2 0x02` bulk/zone, flicker-free DMA wait, clean release) |
| **Default Boot LED State** | Forces C1 theme on boot | **OFF by default** until user/app enables lighting |
| **Wired USB Profile Control** | Not supported (BLE / OLED menu only) | **Yes** (`0x24` instant RAM write + `0xC2 0x03` CH58x sync) |
| **Wired USB Profile Readback** | Not supported | **Yes** (`0x26` reads live CM32 RAM → Input Report 1 `[24..49]`, <2 ms, zero flash wear) |
| **H2 Mini-Stick Deadzone** | Hardcoded 150 ADC counts | **Tunable `0..255`** (`val*2` counts) via `profile_base[0x08]`, persisted in flash |
| **Scroll / Trim Wheel Digital Debounce (`TIM1`)** | `±2` counts (contact bounce fires false opposite button) | **Debounced `±5` counts** (6 B in-place; absorbs `±1..±4` bounce, 0% wrong-way clicks; Analog `Dial` untouched) |
| **CH58x Flash Persistence** | Raw single-slot erase/write | **32-slot wear-leveled** + **2 s debounced** save |
| **Wired USB 128×64 OLED HUD & Anti-Burn-In** | Not supported | **Yes** (`0x25 -> 0xC2 0x04`: clear, 5×7 ASCII text, progress bars, contrast dim/blank, release) |
| **OLED Home Banner** | `FLIGHTSTICK 1.1.6` | `FLIGHTSTICK 1.1.6 V2` |

---

## 1. How to Flash Unified V2.1

1. Set the Flightstick's OLED menu to **Input Mode → PC**, plug it directly into a PC USB port, and close any app that accesses the stick (Steam, Turtle Beach Control Center, flight sims, or companion apps).
2. Run **`VelocityOne_FlightStick_20221109 Recovery Tool.exe`**.
3. Click **Switch to update mode** (the stick reboots into its untouched 16 KB USB recovery bootloader).
4. Click **Select File / Browse** and choose **`recovery_116_unified_v21.bin`**.
5. Click **Start / Flash** and wait ~60–90 seconds until both firmware streams reach 100% and the stick reboots.
6. Confirm the OLED home screen displays **`FLIGHTSTICK 1.1.6 V2`**.
7. *(Optional)* Verify all V2.1 features from a terminal in this folder:
   ```powershell
   python test_v21_functions.py
   ```
   Confirm all 4 checks (`[1/4]` Readback, `[2/4]` Motors, `[3/4]` Bulk LEDs, `[4/4]` OLED HUD) report **PASS**.

---

## 2. How to Restore Stock 1.1.6

You can return to 100% factory Stock 1.1.6 at any time:

1. Close any app using the stick.
2. Run **`VelocityOne_FlightStick_20221109 Recovery Tool.exe`**.
3. Click **Switch to update mode**.
4. Select **`recovery_116_stock.bin`** and click **Start / Flash**.
5. Wait for both streams to finish and the stick to reboot back to factory Stock 1.1.6.

---

## 3. Emergency Recovery (Frozen / Unresponsive Stick — Official Turtle Beach App)

If the Flightstick freezes on boot, shows a blank OLED, or becomes unresponsive and cannot enter update mode normally, use the **3-button hardware recovery** with the official **Turtle Beach VelocityOne Flightstick** app (Microsoft Store):

1. Install and close the official **Turtle Beach VelocityOne Flightstick** app from the Microsoft Store (also close Steam and any other joystick apps).
2. **Unplug** the Flightstick's USB cable from the PC.
3. On the grip, press and hold the **3-button cluster simultaneously**:
   - **B16 + Scroll Wheel click + B17**
4. While keeping all 3 buttons held down, **plug the USB cable** directly into a PC USB port.
5. Keep holding for ~3–5 seconds — the **OLED screen should remain OFF** (this locks the grip MCU into hardware recovery mode).
6. Release the buttons and **wait 10–15 seconds** for Windows to recognize the stick in recovery mode.
7. Launch the official **Turtle Beach VelocityOne Flightstick** app. It will detect the stick in recovery mode and allow you to run the firmware update, restoring **100% factory Stock 1.1.6** cleanly.
