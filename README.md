# VelocityOne Flightstick — Unified V2.1 Firmware Patcher

Open-source, **DMCA-safe** firmware patcher and verification suite for the **Turtle Beach VelocityOne Flightstick** (`VID 0x10F5 / PID 0x7055`, PC mode).

> [!WARNING]
> **DISCLAIMER — USE AT YOUR OWN RISK:** This is an unofficial, community-developed firmware patcher and is **not affiliated with or endorsed by Turtle Beach**. Flashing custom firmware, applying firmware patches, or performing rollbacks/recoveries carries inherent risk — including the possibility of **failed flashes, unexpected behavior, voided warranty, or a permanently bricked / inoperable device**. The author(s) and contributor(s) provide these scripts **"AS IS"** without warranty of any kind and are **not responsible or liable** for any bricked devices, failed firmware patches, failed rollbacks, hardware damage, or data loss resulting from their use. Proceed only if you understand and accept these risks.

> [!NOTE]
> **No proprietary binaries are included in this repository.** This repo contains only original Python patcher/test scripts (`patch_v21.py`, `unified_v2_patch.py`, `test_v21_functions.py`). You must obtain the official Turtle Beach firmware files and Recovery Tool directly from Turtle Beach.

---

## Repository Contents

| File | Description |
| :--- | :--- |
| **`patch_v21.py`** | Standalone Python 3 patcher & recovery packer (zero `pip` dependencies). Builds `recovery_116_unified_v21.bin` and `recovery_116_stock.bin` locally from your official Turtle Beach files. |
| **`unified_v2_patch.py`** | ARM Thumb-2 (`CM32M101A`) and RISC-V RV32IMC (`CH58x`) code-cave assembler used by `patch_v21.py`. |
| **`test_v21_functions.py`** | Minimal Python verification script (tests Readback, Motors, Bulk LEDs, and OLED HUD). |
| **`.gitignore`** | Prevents accidental commits of `*.bin`, `*.exe`, or `*.dll` binaries. |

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

## 1. Prerequisites (Download Official Files Yourself)

1. **Python 3.8+** (standard library only — no `pip install` needed).
2. **Official Turtle Beach Recovery Tool & Stock 1.0.7 file** (from Turtle Beach Support):
   - `VelocityOne_FlightStick_20221109 Recovery Tool.exe`
   - `update_VelocityOne_FlightStick_V1.0.7.bin` (`356,168` B, MD5 `19C950F376B20F1ECC04C0EC13949758`)
3. **Official Stock 1.1.6 firmware file**:
   - `VelocityOneFlightStick_Firmware.bin` (`511,652` B, MD5 `7A90AE133375158D8CE3BF58C877D3C1`)
4. *(Optional, for `test_v21_functions.py` only)* **`hidapi.dll` (Windows x64)**:
   - Download the official release from [libusb/hidapi Releases](https://github.com/libusb/hidapi/releases) (BSD-3-Clause) and place `hidapi.dll` next to `test_v21_functions.py`.

---

## 2. Build Unified V2.1 Locally

Place both official Turtle Beach `.bin` files in this folder (or pass their paths) and run:

```powershell
python patch_v21.py --fw116 VelocityOneFlightStick_Firmware.bin --fw107 update_VelocityOne_FlightStick_V1.0.7.bin
```

`patch_v21.py` verifies both stock MD5 checksums and generates two verified recovery images:
- **`recovery_116_unified_v21.bin`** (`544,728` B, MD5 `01A11A79F23300B10DA1C9C4793732C6`)
- **`recovery_116_stock.bin`** (`544,728` B, MD5 `B5656CBE10D55845EEBFB786E69FC706`)

---

## 3. Flash Unified V2.1

1. Set the Flightstick's OLED menu to **Input Mode → PC**, plug it directly into a PC USB port, and close any app that accesses the stick (Steam, Turtle Beach Control Center, flight sims, or companion apps).
2. Run the official **`VelocityOne_FlightStick_20221109 Recovery Tool.exe`**.
3. Click **Switch to update mode** (the stick reboots into its untouched 16 KB USB recovery bootloader).
4. Click **Select File / Browse** and choose **`recovery_116_unified_v21.bin`**.
5. Click **Start / Flash** and wait ~60–90 seconds until both firmware streams reach 100% and the stick reboots.
6. Confirm the OLED home screen displays **`FLIGHTSTICK 1.1.6 V2`**.
7. *(Optional, with `hidapi.dll` present)* Verify all V2.1 features:
   ```powershell
   python test_v21_functions.py
   ```
   Confirm all 4 checks (`[1/4]` Readback, `[2/4]` Motors, `[3/4]` Bulk LEDs, `[4/4]` OLED HUD) report **PASS**.

---

## 4. Restore Stock 1.1.6

1. Close any app using the stick.
2. Run **`VelocityOne_FlightStick_20221109 Recovery Tool.exe`**.
3. Click **Switch to update mode**.
4. Select **`recovery_116_stock.bin`** (generated by `patch_v21.py`) and click **Start / Flash**.
5. Wait for both streams to finish and the stick to reboot back to factory Stock 1.1.6.

---

## 5. Emergency Recovery (Frozen / Unresponsive Stick — Official Turtle Beach App)

If the Flightstick freezes on boot, shows a blank OLED, or becomes unresponsive and cannot enter update mode normally, use the **3-button hardware recovery** with the official **Turtle Beach VelocityOne Flightstick** app (Microsoft Store):

1. Install and close the official **Turtle Beach VelocityOne Flightstick** app from the Microsoft Store (also close Steam and any other joystick apps).
2. **Unplug** the Flightstick's USB cable from the PC.
3. On the grip, press and hold the **3-button cluster simultaneously**:
   - **B16 + Scroll Wheel click + B17**
4. While keeping all 3 buttons held down, **plug the USB cable** directly into a PC USB port.
5. Keep holding for ~3–5 seconds — the **OLED screen should remain OFF** (this locks the grip MCU into hardware recovery mode).
6. Release the buttons and **wait 10–15 seconds** for Windows to recognize the stick in recovery mode.
7. Launch the official **Turtle Beach VelocityOne Flightstick** app. It will detect the stick in recovery mode and allow you to run the firmware update, restoring **100% factory Stock 1.1.6** cleanly.
