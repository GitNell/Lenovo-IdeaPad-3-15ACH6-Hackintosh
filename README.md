# Lenovo IdeaPad Gaming 3 15ACH6 — macOS Tahoe 26.7.2 with the GTX 1650

**English** | [Українська](README.uk.md)

Ryzen 5 5600H · GTX 1650 Mobile 4 GB · 16 GB · 1080p · MediaTek MT7921 · macOS 26.7.2 (25G332) · OpenCore 1.0.8

This laptop has no MUX: the internal screen is wired to the AMD iGPU and the GTX 1650 has no display outputs at all.
Here the GTX 1650 renders the whole desktop (the [NullMoth](https://github.com/nullmoth/nvidia-macos-driver) 3.1 driver
with my patches), and the GPU's copy engine writes every finished frame straight into the AMD panel. Animations are
smooth, unlike NootedRed alone.

## What works
| | |
|---|---|
| Graphics | GTX 1650 renders everything, 60 fps, brightness control (through the AMD backlight PWM) |
| Wi‑Fi | native Wi‑Fi menu, MtkWireless 1.1.3 (if it gets slow after a while, turn Wi‑Fi off and on) |
| Bluetooth | MtkWireless BT: headphones, AirDrop |
| Audio | speakers, headphones, built-in mic "Microphone (Digital)" — VoodooHDA |
| Other | trackpad (VoodooI2C), keyboard, camera, battery + Lenovo conservation mode, CPU sensors, Fn+Q mode in the menu bar (FanMode, ⌃⌥Q works from any keyboard) |

**HDMI (partial):** works if the monitor is plugged in **before** power-on: the firmware then sends the picture to HDMI only
(the laptop panel stays dark) and macOS shows it as the built-in display. Limits: the mode the firmware picked (tested:
1080p 100 Hz monitor runs at 1920×1080 with the firmware's refresh rate, not 100 Hz), no hot-plug (plugging/unplugging needs a restart), no second
screen, brightness keys do nothing — use the monitor's buttons. The port is wired to the AMD iGPU, which has no display driver.

**Not working:** sleep (in NVIDIA mode the screen does not come
back, so sleep is disabled), DRM in Safari.

## Install
You need **the same laptop** (15ACH6 with GTX 1650 and MT7921) and macOS **26.7.2 (25G332)** already booting through OpenCore.
On other macOS builds the MtkWireless Bluetooth patches do not apply.

1. `sudo bash install.sh --check` — only checks the hardware (GPU, iGPU, Wi‑Fi, BT, CPU, macOS build). Changes nothing.
2. `sudo bash install.sh` — backs up your EFI to your home folder, installs the new EFI, audio, FanMode, disables sleep.
   - Your serial / MLB / UUID from the current EFI are **kept**; if there are none, new ones are generated (macserial). ROM = MAC of `en0`.
   - To generate SMBIOS yourself: [GenSMBIOS](https://github.com/corpnewt/GenSMBIOS) (model `MacBookPro16,2`); check the serial
     on checkcoverage.apple.com — it should be reported as invalid.
   - If NullMoth is not installed yet, AMD mode is set. Then: restart → install **NullMoth 3.1 with 1401** → run `sudo bash install.sh` again.
3. Restart.

**Black screen?** In the OpenCore picker (press Space) choose "1401: Start once without NVIDIA driver",
or from Windows: `mountvol S: /s` → `copy /y S:\EFI\OC\config.plist.amd S:\EFI\OC\config.plist`.

Configs: `config.plist` — NVIDIA (main), `config.plist.amd` — no NVIDIA (NootedRed), `config.plist.safe` — without the newer kexts.

⚠️ Panel: the NVRMFB patch carries the EDID of an AUO B156HAN02.1 panel. On a laptop with a different panel NVIDIA mode may show no picture.
⚠️ Do not update macOS until MtkWireless and NullMoth support the new build.

## What's in the repo
- `EFI/` — OpenCore 1.0.8, no serials.
- `nullmoth/` — patched `NVRMFB` and `NVAccel` (NullMoth 3.1, local v13). `patches/` — the patches, explained in their comments;
  `tools/nm-rebuild.sh` — build them yourself from the NullMoth 3.1 sources.
- `macos/` — VoodooHDA, FanMode (Fn+Q in the menu bar), YogaSMC patch for Fn+Q (`yogasmc-1.5.3-fnq.diff`).

Main NVIDIA patches: a proxy head for the AMD panel (`fb-01…fb-10`), asynchronous frame copy and P2P through the copy engine
(`accel-01…03`), GPU waits capped at 20 ms instead of 100 ms (`accel-04`, no stutters), and window surfaces in VRAM
without the 256 MB BAR1 limit of the GTX 16 (`fb-11/12`, `accel-05/06`): with many apps open the desktop stays at 60 fps
instead of dropping to ~35. Surface VRAM ceiling: 1 GB (`sudo sysctl -w debug.nvrmfb_surf_cap_mb=2048` to raise it,
usage in `debug.nvrmfb_vram_unmapped_bytes`; `sudo sysctl -w debug.nvaccel_vm_nomap=0` switches back to BAR1-mapped surfaces).

## Credits and licenses
See [NOTICE.md](NOTICE.md). The NVIDIA driver is NullMoth's, PolyForm Noncommercial 1.0.0 (noncommercial use only).
