# Lenovo IdeaPad 3 Gaming 15ACH6 Hackintosh (macOS Tahoe)

OpenCore EFI configuration for Lenovo IdeaPad 3 Gaming 15ACH6 on macOS Tahoe.

## System Specifications
* **Laptop:** Lenovo IdeaPad 3 Gaming 15ACH6 82K2
* **Processor:** AMD Ryzen 5 5600H
* **Audio Codec:** Realtek ALC257
* **Bootloader:** OpenCore
* **Target OS:** macOS Tahoe
* **SMBIOS:** MacBookPro16,2

## Status
* **Working:** Trackpad (VoodooI2C with `-vi2c-force-polling`), Audio Output (Speakers / 3.5mm Jack via VoodooHDA).
* **Not Working:** Wi-Fi,Bluetooth,dGPU

## Important Instructions Before Use

### 1. Generate SMBIOS
Before using this EFI, open `config.plist` and generate your own data for `MacBookPro16,2` using [GenSMBIOS](https://github.com/corpnewt/GenSMBIOS). Fill in the following fields under `PlatformInfo -> Generic`:
* `SystemSerialNumber`
* `MLB`
* `SystemUUID`
* `ROM`

### 2. Audio Setup (macOS Tahoe)
Apple removed `AppleHDA.kext` in macOS Tahoe, rendering `AppleALC` useless for analog audio on this system. Audio is configured to work via VoodooHDA.
To enable sound:
1. Boot into macOS using this EFI.
2. Download and install [VoodooHDA-Tahoe by chris1111](https://github.com/chris1111/VoodooHDA-Tahoe).
3. Open `System Settings` -> `Privacy & Security` and allow the blocked system extension.
4. Reboot the system.

*Note: `csr-active-config` is set to `03080000` and `SecureBootModel` is set to `Disabled` in `config.plist` to allow the kext injection.*

### 3. Current Boot Arguments
`-v debug=0x100 keepsyms=1 npci=0x2000 -vi2c-force-polling -no_compat_check revpatch=sbvmm,cpuname`
