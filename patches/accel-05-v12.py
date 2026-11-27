#!/usr/bin/env python3
# NVAccel local v12 (on top of v11): parked surfaces give their BAR1 mapping back.
#
# A GTX 16 has a 256 MB BAR1 and every surface block NVAccel gets from NVRMFB is mapped in it (232 MB budget here).
# Since upstream #368/#399 a surface whose VRAM the family frees keeps that VRAM "parked" (the Metal plugin keeps
# drawing into it), and the park kept its BAR1 mapping too. With many apps open most of the window was parked surfaces
# (114 of 175 live blocks) while active ones were refused ~100-120 times a second and lived in system memory: the
# desktop fell to ~35 fps. A parked block now drops only its BAR1 mapping (NVRMFB nvUnmapVram, local fb-11); the VRAM,
# its handle and cookie stay, so the plugin's memory is untouched. When the surface is wired again the block is mapped
# again (nvRemapVram) at a possibly different BAR1 address; if the window is full the wire is refused exactly as a
# full window refuses a new block today, and the park is kept for the next try.
# Nothing reads a park's kernel mapping (CPU paths use fKva of a wired block only). -nvparkmapped restores the old
# behaviour; sysctl debug.nvaccel_vm_park_unmap (new parks), counters debug.nvaccel_vm_park_{unmapped,remapped,remap_refused}.
import sys
p = sys.argv[1]; s = open(p).read()

def rep(old, new, count=1):
    global s
    n = s.count(old)
    assert n == count, "target found %d times (want %d): %r" % (n, count, old[:90])
    s = s.replace(old, new)

# 1. flag + counters
rep('static SInt64 gCntVmParked, gCntVmUnparked, gCntVmParkReleased;\n',
    'static SInt64 gCntVmParked, gCntVmUnparked, gCntVmParkReleased;\n'
    'static int gVmParkUnmap = 1;   /* local v12: a park keeps its VRAM but not its BAR1 mapping (-nvparkmapped = off) */\n'
    'static SInt64 gCntVmParkUnmapped, gCntVmParkRemapped, gCntVmParkRemapRefused;\n'
    '#ifndef NVRM_VRAM_REQ_UNMAPPED\n#define NVRM_VRAM_REQ_UNMAPPED 0x100u\n#endif\n')

# 2. the NVRMFB calls
rep('    IOReturn askFramebufferForScanout(struct NVRMVramRequest *r, IOService *fb = nullptr) {\n',
    '    /* local v12: drop (remap=false) or restore (remap=true) the BAR1 mapping of a granted block */\n'
    '    IOReturn askFramebufferVramMap(struct NVRMVramRequest *r, bool remap) {\n'
    '        if (!fFB) return kIOReturnNotAttached;\n'
    '        const OSSymbol *fn = OSSymbol::withCStringNoCopy(remap ? "nvRemapVram" : "nvUnmapVram");\n'
    '        if (!fn) return kIOReturnNoMemory;\n'
    '        IOReturn rr = fFB->callPlatformFunction(fn, false, r, nullptr, nullptr, nullptr);\n'
    '        fn->release();\n'
    '        return rr;\n'
    '    }\n'
    '    IOReturn askFramebufferForScanout(struct NVRMVramRequest *r, IOService *fb = nullptr) {\n')

# 3. unpark: map the block again first if its mapping was dropped
rep('        if (fParkBytes >= want) {\n            fRmHandle = fParkHandle; fKva = fParkKva;',
    '''        if (fParkBytes >= want && !fParkKva) {   /* local v12: parked without its BAR1 mapping */
            struct NVRMVramRequest m;
            for (unsigned i = 0; i < sizeof m; i++) ((volatile unsigned char *)&m)[i] = 0;
            m.version = NVRM_VRAM_ABI_VERSION;
            m.handle = fParkHandle; m.actualSize = fParkBytes; m.allocationCookie = fParkCookie;
            if (owner->askFramebufferVramMap(&m, true) != kIOReturnSuccess || !m.kva || !m.phys) {
                OSAddAtomic64(1, &gCntVmParkRemapRefused);
                return false;   // window full: refused as a new block would be; the park stays for the next try
            }
            fParkKva = m.kva; fParkPhys = m.phys;
            OSAddAtomic64(1, &gCntVmParkRemapped);
        }
        if (fParkBytes >= want) {
            fRmHandle = fParkHandle; fKva = fParkKva;''')

# 4. park: drop the mapping
rep('        fParkHandle = fRmHandle; fParkKva = fKva; fParkPhys = fPhys; fParkBytes = fBytes; fParkCookie = fAllocationCookie;\n'
    '        OSAddAtomic64(1, &gCntVmParked);\n',
    '        fParkHandle = fRmHandle; fParkKva = fKva; fParkPhys = fPhys; fParkBytes = fBytes; fParkCookie = fAllocationCookie;\n'
    '        OSAddAtomic64(1, &gCntVmParked);\n'
    '        if (gVmParkUnmap && fParkKva) {   /* local v12 */\n'
    '            struct NVRMVramRequest m;\n'
    '            for (unsigned i = 0; i < sizeof m; i++) ((volatile unsigned char *)&m)[i] = 0;\n'
    '            m.version = NVRM_VRAM_ABI_VERSION;\n'
    '            m.handle = fParkHandle; m.kva = fParkKva; m.actualSize = fParkBytes; m.allocationCookie = fParkCookie;\n'
    '            NVAccel *const o = NVAccel::resolve(fAccel);\n'
    '            if (o && o->askFramebufferVramMap(&m, false) == kIOReturnSuccess) {\n'
    '                fParkKva = nullptr; fParkPhys = 0;\n'
    '                OSAddAtomic64(1, &gCntVmParkUnmapped);\n'
    '            }\n'
    '        }\n')

# 5. free of a block whose mapping was dropped
rep('    r.handle = handle; r.kva = kva; r.actualSize = bytes; r.allocationCookie = cookie;\n',
    '    r.handle = handle; r.kva = kva; r.actualSize = bytes; r.allocationCookie = cookie;\n'
    '    if (!kva) r.flags = NVRM_VRAM_REQ_UNMAPPED;   /* local v12: a granted block always has kva unless its park dropped it */\n')

# 6. plugin-dirty restore of a park: the mapping may be new, the backing must be the same
rep('        !want || vm->fParkBytes < want || !vm->fParkPhys || !vm->fParkKva)\n',
    '        !want || vm->fParkBytes < want)\n')
rep('    void *const mapping = vm->fParkKva;\n    const unsigned long long bytes = vm->fParkBytes, phys = vm->fParkPhys, cookie = vm->fParkCookie;\n',
    '    const unsigned long long bytes = vm->fParkBytes, cookie = vm->fParkCookie;\n')
rep('    return vm->fRmHandle == handle && vm->fKva == mapping && vm->fPhys == phys &&\n',
    '    return vm->fRmHandle == handle && vm->fKva && vm->fPhys &&\n')

# 7. sysctls
rep('NVACCEL_CNT(nvaccel_vm_park_released, gCntVmParkReleased, "kept VRAM released (resource freed or grown)");\n',
    'NVACCEL_CNT(nvaccel_vm_park_released, gCntVmParkReleased, "kept VRAM released (resource freed or grown)");\n'
    'SYSCTL_INT(_debug, OID_AUTO, nvaccel_vm_park_unmap, CTLFLAG_RW | CTLFLAG_LOCKED, &gVmParkUnmap, 0, "local v12: 1 = a parked surface gives back its BAR1 mapping");\n'
    'NVACCEL_CNT(nvaccel_vm_park_unmapped, gCntVmParkUnmapped, "local v12: parks whose BAR1 mapping was dropped");\n'
    'NVACCEL_CNT(nvaccel_vm_park_remapped, gCntVmParkRemapped, "local v12: parks mapped again when wired");\n'
    'NVACCEL_CNT(nvaccel_vm_park_remap_refused, gCntVmParkRemapRefused, "local v12: wires of a park refused because BAR1 was full");\n')
rep('    sysctl_register_oid(&sysctl__debug_nvaccel_vm_park_released);\n',
    '    sysctl_register_oid(&sysctl__debug_nvaccel_vm_park_released);\n'
    '    sysctl_register_oid(&sysctl__debug_nvaccel_vm_park_unmap); sysctl_register_oid(&sysctl__debug_nvaccel_vm_park_unmapped);   /* local v12 */\n'
    '    sysctl_register_oid(&sysctl__debug_nvaccel_vm_park_remapped); sysctl_register_oid(&sysctl__debug_nvaccel_vm_park_remap_refused);\n'
    '    { int x = 0; if (PE_parse_boot_argn("-nvparkmapped", &x, sizeof x)) gVmParkUnmap = 0; }\n')

open(p, 'w').write(s)
print("accel-05-v12 applied")
