#!/usr/bin/env python3
# NVRMFB v8 (on top of v7): the proxy's nvScanoutInfo reply carries NVRM_VRAM_SCANOUT_COPYONLY, so NVAccel (local v8)
# copies its frames on a worker thread instead of WindowServer's present thread.
import sys
p = sys.argv[1]; s = open(p).read()
old = '''            r->actualSize = fPhys ? ((NvU64)fPxPitch * fPxH) : fPxBytes; r->width = fPxW; r->height = fPxH; r->pitch = fPxPitch;'''
new = old + '''
            r->flags |= 0x2u;   /* local v8: NVRM_VRAM_SCANOUT_COPYONLY -- another GPU's panel, frames are copied (never flipped) */'''
assert s.count(old) == 1; s = s.replace(old, new); open(p, 'w').write(s); print("patched NVRMFB: v8 (1 change)")
