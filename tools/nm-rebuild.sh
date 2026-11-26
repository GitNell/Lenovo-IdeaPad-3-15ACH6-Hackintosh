#!/bin/bash
# nm-rebuild.sh <nullmoth source tree> <work dir>
# Builds NVRMFB and NVAccel twice from a NullMoth source tree: unmodified (to compare with the binaries the release
# installed) and with every local patch in ~/nm-gopfb/patches applied in order. Stops on the first patch whose anchor
# is gone (the release changed that code: the patch has to be redone, nothing is installed).
# Needs: ~/nm-ogkm (modeset headers, NVRMFB) and ~/nm-ogkm-acc (full RM headers + defines, NVAccel) for the NVIDIA
# open-gpu-kernel-modules version the release builds against.
set -uo pipefail
SRC=$(cd "${1:?nullmoth source tree}" && pwd); W=${2:?work dir}; P="$HOME/nm-gopfb/patches"
mkdir -p "$W"; W=$(cd "$W" && pwd); L="$W/rebuild.log"; : > "$L"; say(){ echo "$*" | tee -a "$L"; }
want=$(grep -m1 -oE 'NV_VERSION:-[0-9.]+' "$SRC/build/build_rm620.sh" 2>/dev/null | cut -d- -f2)
have=$(cd "$HOME/nm-ogkm" && git describe --tags 2>/dev/null || git log --oneline -1 | awk '{print $2}')
say "release builds against open-gpu-kernel-modules ${want:-?}; local headers ${have:-?}"
[ -n "$want" ] && [ "$want" != "$have" ] && { say "STOP: the release moved to NVIDIA $want -- the header trees must be refreshed first"; exit 2; }
for v in orig patched; do rm -rf "$W/$v"; cp -R "$SRC/kexts" "$W/$v"; done
F="$W/patched/NVRMFB/fb/nvrm-fb.cpp"; A="$W/patched/NVRM/accel/nvrm-accel.cpp"
for p in "$P"/fb-*.py; do
  python3 -I "$p" "$F" "$P/panel-edid.hex" >> "$L" 2>&1 || { say "STOP: $(basename "$p") no longer applies to NVRMFB (see $L)"; exit 3; }
done
for p in "$P"/accel-*.py; do
  python3 -I "$p" "$A" >> "$L" 2>&1 || { say "STOP: $(basename "$p") no longer applies to NVAccel (see $L)"; exit 3; }
done
say "patches applied: $(ls "$P"/fb-*.py "$P"/accel-*.py | wc -l | tr -d ' ')"
for v in orig patched; do
  OGKM="$HOME/nm-ogkm" bash "$SRC/build/fb_build.sh" "$W/$v" "$W/out-$v" >> "$L" 2>&1 || { say "FAIL: NVRMFB $v build (see $L)"; exit 4; }
  NM_TAHOE=1 OGKM="$HOME/nm-ogkm-acc" bash "$SRC/build/accel_build.sh" "$W/$v/NVRM" "$W/out-$v" >> "$L" 2>&1 || { say "FAIL: NVAccel $v build (see $L)"; exit 4; }
done
for v in orig patched; do
  say "$v: NVRMFB $(md5 -q "$W/out-$v/NVRMFB.kext/Contents/MacOS/NVRMFB")  NVAccel $(md5 -q "$W/out-$v/NVAccel.kext/Contents/MacOS/NVAccel")"
done
