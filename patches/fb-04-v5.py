#!/usr/bin/env python3
# NVRMFB v5 (applied on top of v4): a shadow scanout in NVIDIA video memory for the iGPU panel proxy.
#
# With phys 0 in the nvScanoutInfo reply, NVAccel's NVDisplayPipe::initFramebufferResource returned NULL for the proxy
# head ("CPU-only scanout ... no framebuffer resource"), the family left the pipe inactive (GATES: pipe 0 active = 0),
# CoreDisplay found no planes ("No plane indices") and WindowServer never sent a single display-pipe transaction
# (debug.nvaccel_iop_ok/fail/empty all 0 over minutes, four test boots).
#
# Now the proxy allocates a contiguous VIDMEM buffer of the panel's size the same way a real head allocates its scanout
# (allocateMemory SCANOUT pitch layout, kernel map, verifyAperture), and nvScanoutInfo answers phys = that buffer, so the
# accelerator builds a real framebuffer resource over it, while kva stays the panel's write-combined mapping, so
# performTransaction keeps copying every frame into the iGPU panel. Flips stay refused (nothing scans the shadow out).
import sys
p = sys.argv[1]
s = open(p).read()

def rep(old, new, count=1):
    global s
    n = s.count(old)
    assert n == count, "target found %d times (want %d): %r" % (n, count, old[:90])
    s = s.replace(old, new)

# 1. allocate the shadow in proxyPrepare (kapiInit context, before super::start, like a real head's scanout)
rep('''    publishStartupTiming();
    FBLOG("proxy: EDID %u B (panel %ux%u mm), timing range, scaler info (no scaling) and startup timing published",''',
'''    publishStartupTiming();
    {   /* local v5: shadow scanout in video memory, so the accelerator gets a framebuffer resource for this head */
        struct NvKmsKapiAllocateMemoryParams mp = {}; NvU8 compressible = 0;
        mp.layout = NvKmsSurfaceMemoryLayoutPitch;
        mp.type   = NVKMS_KAPI_ALLOCATION_TYPE_SCANOUT;
        mp.size   = (((NvU64)fPxPitch * fPxH) + 0xffffull) & ~0xffffull;
        mp.useVideoMemory = NV_TRUE;
        mp.compressible   = &compressible;
        fMem = (fKms && fDev && fPxPitch && fPxH) ? fKms->allocateMemory(fDev, &mp) : nullptr;
        if (!fMem) FBLOG("proxy: shadow scanout: allocateMemory(%llu) FAILED -- the head stays CPU-only", (unsigned long long)mp.size);
        else {
            fMemBytes = mp.size; fKva = nullptr;
            if (!fKms->mapMemory(fDev, fMem, NVKMS_KAPI_MAPPING_TYPE_KERNEL, &fKva) || !fKva) {
                FBLOG("proxy: shadow scanout: mapMemory(KERNEL) FAILED");
                fKms->freeMemory(fDev, fMem); fMem = nullptr; fKva = nullptr;
            } else {
                const NvBool contig = fKms->isContiguous ? fKms->isContiguous(fMem) : NV_FALSE;
                const NvU64 kp = fPhysForVa ? fPhysForVa(fKva) : 0;
                if (contig && verifyAperture(kp, "proxy shadow")) {
                    fPhys = kp; fSize = fMemBytes;
                    if (!fScanoutBarBytes) { fScanoutBarBytes = fMemBytes; OSAddAtomic64((SInt64)fScanoutBarBytes, &gVramDisplayBytes); }
                    { volatile UInt32 *z = (volatile UInt32 *)fKva; for (NvU64 i = 0; i < fMemBytes / 4; i++) z[i] = 0; }
                    FBLOG("proxy: shadow scanout %llu KB VIDMEM ACCEPTED (contiguous, CPU-writable) -- the display pipe gets a resource",
                          (unsigned long long)(fMemBytes / 1024));
                } else {
                    FBLOG("proxy: shadow scanout rejected (contiguous %u, aperture %s) -- freeing; the head stays CPU-only",
                          (unsigned)contig, kp ? "not CPU-writable" : "no phys");
                    fKms->unmapMemory(fDev, fMem, NVKMS_KAPI_MAPPING_TYPE_KERNEL, fKva);
                    fKms->freeMemory(fDev, fMem); fMem = nullptr; fKva = nullptr; fMemBytes = 0;
                }
            }
        }
    }
    FBLOG("proxy: EDID %u B (panel %ux%u mm), timing range, scaler info (no scaling) and startup timing published",''')

# 2. nvScanoutInfo: phys = the shadow (resource), kva = the panel (copy target)
rep('''            r->phys = 0; r->kva = (void *)fPxMap->getVirtualAddress(); r->handle = nullptr;
            r->actualSize = fPxBytes; r->width = fPxW; r->height = fPxH; r->pitch = fPxPitch;''',
'''            /* local v5: phys is the shadow scanout in video memory (the accelerator's framebuffer resource), kva the
               iGPU panel (where performTransaction copies each frame); 0 phys when no shadow could be had */
            r->phys = fPhys; r->kva = (void *)fPxMap->getVirtualAddress(); r->handle = nullptr;
            r->actualSize = fPhys ? ((NvU64)fPxPitch * fPxH) : fPxBytes; r->width = fPxW; r->height = fPxH; r->pitch = fPxPitch;''')

open(p, 'w').write(s)
print("patched: v5 (2 changes)")
