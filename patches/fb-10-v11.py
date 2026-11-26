#!/usr/bin/env python3
# NVRMFB v11 (on top of v10): the proxy's nvScanoutInfo reply also carries the panel's physical base in allocationCookie
# (only together with NVRM_VRAM_SCANOUT_COPYONLY), so NVAccel v10 can point the GPU's copy engine at it.
import sys
p = sys.argv[1]; s = open(p).read()
old = '''            r->flags |= 0x2u;   /* local v8: NVRM_VRAM_SCANOUT_COPYONLY -- another GPU's panel, frames are copied (never flipped) */'''
new = old + '''
            r->allocationCookie = fPxBase;   /* local v11: the panel's physical base, for a copy-engine write (NVAccel v10) */'''
assert s.count(old) == 1; s = s.replace(old, new); open(p, 'w').write(s); print("patched NVRMFB: v11 (1 change)")
