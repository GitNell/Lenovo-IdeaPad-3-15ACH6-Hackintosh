#!/usr/bin/env python3
# NVRMFB local v12: a granted VRAM block can drop its BAR1 mapping and get it back, without freeing the VRAM.
#
# GTX 16 cards have a 256 MB BAR1 (resizable-BAR ceiling 256 MB) and every WindowServer surface block is mapped in it.
# NVAccel keeps a surface's VRAM after the family frees it ("parked", the memory the Metal plugin keeps drawing into);
# parked blocks kept their BAR1 mapping, so with many windows open most of the 232 MB budget was held by surfaces that
# were not on the GPU at all and every new one was refused (~100-120 refusals/s, desktop at ~35 fps instead of 60).
# nvUnmapVram releases only the kernel (BAR1) mapping of a granted block and its budget; nvRemapVram maps it again
# under the same budget and overlap rules as a grant. nvFreeVram of a block whose mapping was dropped (kva NULL with
# NVRM_VRAM_REQ_UNMAPPED) frees it without counting its bytes twice.
import sys
p = sys.argv[1]; s = open(p).read()

def rep(old, new, count=1):
    global s
    n = s.count(old)
    assert n == count, "target found %d times (want %d): %r" % (n, count, old[:90])
    s = s.replace(old, new)

# 1. declarations
rep('    bool     vramRelease(struct NVRMVramRequest *r);\n',
    '    bool     vramRelease(struct NVRMVramRequest *r);\n'
    '    bool     vramUnmapOnly(struct NVRMVramRequest *r);   /* local v12 */\n'
    '    bool     vramRemap(struct NVRMVramRequest *r);       /* local v12 */\n')

# 2. release: an unmapped block's bytes were already taken off the budget
rep('    if (r->actualSize) OSAddAtomic64(-(SInt64)r->actualSize, &gVramMappedBytes);\n    OSAddAtomic64(1, &gCntRelease);',
    '    if (r->actualSize && !(r->flags & NVRM_VRAM_REQ_UNMAPPED)) OSAddAtomic64(-(SInt64)r->actualSize, &gVramMappedBytes);\n    OSAddAtomic64(1, &gCntRelease);')

# 3. the two operations, placed before vramRelease
rep('bool NVRMNVDAFramebuffer::vramRelease(struct NVRMVramRequest *r)\n{\n',
    '''/* local v12: drop / restore only the BAR1 mapping of a granted block (the VRAM and its cookie stay) */
bool NVRMNVDAFramebuffer::vramUnmapOnly(struct NVRMVramRequest *r)
{
    NVRMDisplayGate gate; if (!gate.valid()) return false;
    struct NvKmsKapiMemory *mem = (struct NvKmsKapiMemory *)r->handle;
    if (!mem || !r->kva || !fKms || !fDev) return false;
    const unsigned long long bytes = gAllocations.size(mem, r->allocationCookie);
    if (!bytes || bytes != r->actualSize) return false;
    advanceFlipEpoch();   // this BAR1 range can be handed to another block next
    fKms->unmapMemory(fDev, mem, NVKMS_KAPI_MAPPING_TYPE_KERNEL, r->kva);
    OSAddAtomic64(-(SInt64)bytes, &gVramMappedBytes);
    r->kva = nullptr; r->phys = 0;
    return true;
}

bool NVRMNVDAFramebuffer::vramRemap(struct NVRMVramRequest *r)
{
    NVRMDisplayGate gate; if (!gate.valid()) return false;
    struct NvKmsKapiMemory *mem = (struct NvKmsKapiMemory *)r->handle;
    if (!mem || r->kva || !fKms || !fDev) return false;
    const unsigned long long bytes = gAllocations.size(mem, r->allocationCookie);
    if (!bytes || bytes != r->actualSize) return false;
    const SInt64 want = (SInt64)bytes;
    const SInt64 budget = (SInt64)nvrmSurfaceBudget(fBarLen, gVramDisplayBytes);
    gVramBudgetBytes = budget;
    const SInt64 before = OSAddAtomic64(want, &gVramMappedBytes) + gVramParkedBytes;
    if (before + want > budget) { OSAddAtomic64(-want, &gVramMappedBytes); return false; }
    void *k = nullptr;
    if (!fKms->mapMemory(fDev, mem, NVKMS_KAPI_MAPPING_TYPE_KERNEL, &k) || !k) { OSAddAtomic64(-want, &gVramMappedBytes); return false; }
    const NvU64 p = fPhysForVa ? fPhysForVa(k) : 0;
    const bool onScanout = p && fPhys && fSize && p < (fPhys + fSize) && (p + (NvU64)want) > fPhys;
    const bool onConsole = p && fConsPhys && fConsSize && p < (fConsPhys + fConsSize) && (p + (NvU64)want) > fConsPhys;
    if (!p || onScanout || onConsole) {
        fKms->unmapMemory(fDev, mem, NVKMS_KAPI_MAPPING_TYPE_KERNEL, k);
        OSAddAtomic64(-want, &gVramMappedBytes);
        return false;
    }
    advanceFlipEpoch();
    r->kva = k; r->phys = (unsigned long long)p; r->mappedTotal = (unsigned long long)(before + want);
    return true;
}

bool NVRMNVDAFramebuffer::vramRelease(struct NVRMVramRequest *r)
{
''')

# 4. dispatch
rep('    const char *name = functionName ? functionName->getCStringNoCopy() : "(null)";\n    if (!isAlloc && !isFree)\n',
    '''    if (functionName && (functionName->isEqualTo("nvUnmapVram") || functionName->isEqualTo("nvRemapVram"))) {   /* local v12 */
        struct NVRMVramRequest *r = (struct NVRMVramRequest *)param1;
        if (!r || r->version != NVRM_VRAM_ABI_VERSION) return kIOReturnBadArgument;
        const bool ok = functionName->isEqualTo("nvUnmapVram") ? vramUnmapOnly(r) : vramRemap(r);
        return ok ? kIOReturnSuccess : kIOReturnNoMemory;
    }
    const char *name = functionName ? functionName->getCStringNoCopy() : "(null)";
    if (!isAlloc && !isFree)
''')

# 5. the flag
rep('#include "nvrm_vram_abi.h"\n',
    '#include "nvrm_vram_abi.h"\n#ifndef NVRM_VRAM_REQ_UNMAPPED\n#define NVRM_VRAM_REQ_UNMAPPED 0x100u   /* local v12: nvFreeVram of a block whose BAR1 mapping was dropped */\n#endif\n')

open(p, 'w').write(s)
print("fb-11-v12 applied")
