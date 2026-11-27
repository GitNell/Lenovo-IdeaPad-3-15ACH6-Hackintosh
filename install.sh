#!/bin/bash
# Lenovo IdeaPad Gaming 3 15ACH6 (Ryzen 5000H + GTX 1650, MUXless) — встановлювач хакінтоша.
# Запуск:  sudo bash install.sh            (повний: EFI + драйвери в macOS)
#          sudo bash install.sh --check    (лише перевірка заліза, нічого не змінює)
# Потрібно: macOS 26.7.2 (25G332), вже завантажена через OpenCore на цьому ж ноутбуці.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
[ "$(id -u)" = 0 ] || { echo "Запускати через sudo: sudo bash $0"; exit 1; }
U=${SUDO_USER:-$(stat -f %Su /dev/console)}; UH=$(dscl . -read /Users/$U NFSHomeDirectory | awk '{print $2}')
STAMP=$(date +%Y%m%d-%H%M%S); LOG="$UH/hackintosh-install-$STAMP.log"
say(){ echo "$*" | tee -a "$LOG"; }; die(){ say "СТОП: $*"; exit 1; }
EXT=/Library/Extensions

say "== 1. Перевірка заліза і системи"
PCIIDS=$(ioreg -r -a -d 1 -c IOPCIDevice | python3 -c "
import plistlib,sys
for d in plistlib.loads(sys.stdin.buffer.read()):
    v,i=d.get('vendor-id'),d.get('device-id')
    if v and i: print('%04x:%04x' % (int.from_bytes(v[:2],'little'), int.from_bytes(i[:2],'little')))")
pci(){ echo "$PCIIDS" | grep -q "^$1$"; }
ok=1
chk(){ if eval "$2"; then say "  ✓ $1"; else say "  ✗ $1"; ok=0; fi; }
chk "NVIDIA GTX 1650 Mobile (10de:1f9d)"     'pci 10de:1f9d'
chk "AMD Cezanne iGPU (1002:1638)"           'pci 1002:1638'
chk "MediaTek MT7921 Wi-Fi (14c3:7961)"      'pci 14c3:7961'
chk "Bluetooth 0489:e0cd"                    'ioreg -p IOUSB -l -w0 | grep -q "\"idProduct\" = 57549"'
chk "CPU AMD Ryzen 5000H"                    'sysctl -n machdep.cpu.brand_string | grep -q -E "Ryzen [579] 5[0-9]00H"'
B=$(sw_vers -buildVersion); chk "macOS 26.7.2 (25G332), зараз $B" '[ "$B" = 25G332 ]'
CORES=$(sysctl -n machdep.cpu.core_count)
[ "$CORES" = 6 ] || say "  ! ядер $CORES (у EFI патчі AMD під 6 ядер = 5600H) — їх буде виправлено автоматично"
PANEL=$(ioreg -l -w0 | grep -o '"DisplayProductName" = "[^"]*"' | head -1)
say "  i панель: ${PANEL:-невідомо} (у NVRMFB вшито EDID AUO B156HAN02.1; інша панель може дати чорний екран у режимі NVIDIA — тоді config.plist.amd)"
[ $ok = 1 ] || die "залізо або збірка macOS не збігаються — встановлення не безпечне."
[ "${1:-}" = "--check" ] && { say "Перевірка пройдена."; exit 0; }

say "== 2. EFI"
# EFI на тому ж фізичному диску, що й macOS: APFS-контейнер -> Physical Store -> диск -> його EFI-розділ
CONT=$(diskutil info / | awk -F': *' '/APFS Container:/{print $2}')
STORE=$(diskutil apfs list "$CONT" 2>/dev/null | awk '/Physical Store/{print $NF; exit}')
PDISK=$(diskutil info "$STORE" 2>/dev/null | awk -F': *' '/Part of Whole/{print $2}')
DISK=$(diskutil list "$PDISK" 2>/dev/null | awk '$2=="EFI"{print $NF; exit}')
[ -n "$DISK" ] || DISK=disk0s1
say "  EFI, з якого завантажився OpenCore: $DISK"
diskutil mount "$DISK" >/dev/null 2>&1; MP=$(diskutil info "$DISK" | awk -F': *' '/Mount Point/{print $2}')
[ -d "$MP/EFI" ] || die "не вдалося змонтувати EFI ($DISK)"
BK="$UH/EFI-backup-$STAMP"; cp -R "$MP/EFI" "$BK" && say "  бекап старої EFI: $BK"

# нові SMBIOS (серійник/MLB/UUID) + ROM = MAC en0
MS="$HERE/tools/macserial"
if [ ! -x "$MS" ] && ! python3 -c "import plistlib,sys; g=plistlib.load(open('$MP/EFI/OC/config.plist','rb'))['PlatformInfo']['Generic']; sys.exit(0 if g.get('SystemSerialNumber') else 1)" 2>/dev/null; then
  say "  завантажую macserial (OpenCore 1.0.8)..."
  T=$(mktemp -d); curl -sfL -o "$T/oc.zip" https://github.com/acidanthera/OpenCorePkg/releases/download/1.0.8/OpenCore-1.0.8-RELEASE.zip \
    && unzip -q "$T/oc.zip" 'Utilities/macserial/macserial' -d "$T" && cp "$T/Utilities/macserial/macserial" "$MS" && chmod +x "$MS" || die "не вдалося завантажити macserial"
fi
# якщо в поточній EFI вже є SMBIOS (серійник, з яким ви входили в iCloud) — лишаємо його, інакше генеруємо новий
read SER MLB UUID < <(python3 -c "
import plistlib
try:
    g=plistlib.load(open('$MP/EFI/OC/config.plist','rb'))['PlatformInfo']['Generic']
    if g.get('SystemSerialNumber') and g.get('MLB') and g.get('SystemUUID'): print(g['SystemSerialNumber'], g['MLB'], g['SystemUUID'])
except Exception: pass")
if [ -z "${SER:-}" ]; then
  read SER MLB < <("$MS" -m MacBookPro16,2 -n 1 | awk -F' \\| ' '{print $1, $2}'); UUID=$(uuidgen); NEWSM=1
else NEWSM=0; fi
ROM=$(ifconfig en0 | awk '/ether/{gsub(":","",$2); print $2}')
[ -n "$SER" ] && [ -n "$MLB" ] && [ ${#ROM} = 12 ] || die "не вдалося згенерувати SMBIOS/ROM (en0 є?)"
[ $NEWSM = 1 ] && say "  SMBIOS згенеровано (MacBookPro16,2). Перевірте серійник на checkcoverage.apple.com — має бути «недійсний»." || say "  SMBIOS узято з вашої поточної EFI (не змінюється)."; say "  ROM = MAC en0"

STAGE=$(mktemp -d); cp -R "$HERE/EFI" "$STAGE/"
python3 - "$STAGE/EFI/OC" "$SER" "$MLB" "$UUID" "$ROM" "$CORES" <<'PY' || die "налаштування config.plist"
import plistlib, sys, os
O, ser, mlb, uuid, rom, cores = sys.argv[1:7]; cores = int(cores)
for f in ['config.plist','config.plist.safe','config.plist.amd']:
    path = os.path.join(O, f); p = plistlib.load(open(path, 'rb'))
    g = p['PlatformInfo']['Generic']
    g['SystemSerialNumber'], g['MLB'], g['SystemUUID'], g['ROM'] = ser, mlb, uuid, bytes.fromhex(rom)
    for k in p['Kernel']['Patch']:   # AMD_Vanilla: кількість ядер
        if 'cores_per_package' in k.get('Comment',''):
            r = bytearray(k['Replace']); r[1] = cores; k['Replace'] = bytes(r)
    plistlib.dump(p, open(path, 'wb'))
PY
# якщо NullMoth ще не стоїть — ставимо режим AMD (без NVIDIA), щоб система завантажилась
NM=1; [ -d $EXT/NVRM.kext ] && [ -d $EXT/NVRMFB.kext ] && [ -d $EXT/NVAccel.kext ] || NM=0
if [ $NM = 0 ]; then cp "$STAGE/EFI/OC/config.plist" "$STAGE/EFI/OC/config.plist.nvidia"; cp "$STAGE/EFI/OC/config.plist.amd" "$STAGE/EFI/OC/config.plist"; fi
rm -rf "$MP/EFI/OC" "$MP/EFI/BOOT"; cp -R "$STAGE/EFI/OC" "$STAGE/EFI/BOOT" "$MP/EFI/" || die "копіювання EFI (бекап: $BK)"
find "$MP/EFI" -name "._*" -delete
say "  EFI встановлено$( [ $NM = 0 ] && echo ' в режимі AMD (NullMoth ще не встановлений)')."

say "== 3. Драйвери в macOS"
ditto "$HERE/macos/VoodooHDA.kext" $EXT/VoodooHDA.kext && cp "$HERE/macos/LaunchDaemons/org.voodoo.load.plist" /Library/LaunchDaemons/
chown -R root:wheel $EXT/VoodooHDA.kext /Library/LaunchDaemons/org.voodoo.load.plist; say "  VoodooHDA (звук + вбудований мікрофон)"
if [ $NM = 1 ]; then
  for k in NVRMFB NVAccel; do
    case "$(md5 -q $EXT/$k.kext/Contents/MacOS/$k)" in
      a0bb2bdc417ecce51284446f86123d92|312cd5700b9d41bef53d808ed785d8f0|d4b0dbb75bf045959cbfde5b7a62345c|686f8cdc1b35104d3572588d967c2fc2|52b598d832676c154858e73f3f130818|a791dd9ec1ddad489a19f865e74ae31c|c51a1fb737f7924cad223d19fcc01802|48c5fa1bf3b45fc5c7e41ade54b28dcb) ;;
      *) die "$k не з NullMoth 3.1 — потрібна саме версія 3.1 (патчі під неї)";;
    esac
    [ -d "$UH/NullMoth-3.1-original/$k.kext" ] || { mkdir -p "$UH/NullMoth-3.1-original"; ditto $EXT/$k.kext "$UH/NullMoth-3.1-original/$k.kext"; }
    cp "$HERE/nullmoth/$k/$k" $EXT/$k.kext/Contents/MacOS/$k
  done
  PB=/usr/libexec/PlistBuddy; IP=$EXT/NVRMFB.kext/Contents/Info.plist; BB=":IOKitPersonalities:NVRMFBIgpuClaim"
  $PB -c "Print $BB" "$IP" >/dev/null 2>&1 || $PB -c "Add $BB dict" -c "Add $BB:CFBundleIdentifier string com.nullmoth.NVRMFB" \
    -c "Add $BB:IOClass string NVRMFBIgpuClaim" -c "Add $BB:IOMatchCategory string IOFramebuffer" -c "Add $BB:IONameMatch string display" \
    -c "Add $BB:IOPCIClassMatch string 0x03000000&0xff000000" -c "Add $BB:IOPCIPrimaryMatch string 0x00001002&0x0000ffff" \
    -c "Add $BB:IOProbeScore integer 30000" -c "Add $BB:IOProviderClass string IOPCIDevice" "$IP"
  chown -R root:wheel $EXT/NVRMFB.kext $EXT/NVAccel.kext; chmod -R go-w $EXT/NVRMFB.kext $EXT/NVAccel.kext
  say "  пропатчені NVRMFB/NVAccel (оригінали: $UH/NullMoth-3.1-original)"
fi
K=/System/Library/Kernels/kernel; KA=(--allow-missing-kdk); [ -f "$K" ] && KA+=(--kernel "$K")
say "  перебудова aux kernel collection..."
kmutil create -n aux --volume-root / "${KA[@]}" -B /System/Library/KernelCollections/BootKernelExtensions.kc \
  -S /System/Library/KernelCollections/SystemKernelExtensions.kc --repository $EXT \
  -A /Library/KernelCollections/AuxiliaryKernelExtensions.kc -z >> "$LOG" 2>&1 || say "  ! kmutil повернув помилку (див. $LOG)"
I=$(kmutil inspect -a x86_64 -A /Library/KernelCollections/AuxiliaryKernelExtensions.kc 2>/dev/null)
echo "$I" | grep -q org.voodoo.driver.VoodooHDA && say "  ✓ VoodooHDA в aux KC" || say "  ✗ VoodooHDA НЕ в aux KC — дозвольте kext у Налаштування → Конфіденційність і безпека і запустіть скрипт ще раз"
[ $NM = 1 ] && { echo "$I" | grep -q com.nullmoth.NVAccel && say "  ✓ NVIDIA драйвери в aux KC" || say "  ✗ NVIDIA драйвери не в aux KC"; }

say "== 4. Програми і налаштування"
ditto "$HERE/macos/FanMode.app" /Applications/FanMode.app
mkdir -p "$UH/Library/LaunchAgents"; cp "$HERE/macos/local.fanmode.menubar.plist" "$UH/Library/LaunchAgents/"; chown "$U" "$UH/Library/LaunchAgents/local.fanmode.menubar.plist"
pmset -a sleep 0 standby 0 autopoweroff 0 hibernatemode 0 powernap 0 proximitywake 0 tcpkeepalive 0 displaysleep 10; pmset -a disablesleep 1
say "  FanMode (режим Fn+Q у статус-барі, ⌃⌥Q), сон вимкнено (у режимі NVIDIA зі сну не виходить)"

say ""
if [ $NM = 0 ]; then
  say "ДАЛІ: 1) перезавантажтесь (режим AMD); 2) встановіть NullMoth 3.1 через 1401; 3) запустіть цей скрипт ще раз — він поставить режим NVIDIA."
else
  say "ГОТОВО. Перезавантажтесь. Якщо чорний екран — у пікері OpenCore оберіть «1401: Start once without NVIDIA driver»,"
  say "або з Windows: mountvol S: /s ; copy /y S:\\EFI\\OC\\config.plist.amd S:\\EFI\\OC\\config.plist. Бекап EFI: $BK"
fi
say "Лог: $LOG"
