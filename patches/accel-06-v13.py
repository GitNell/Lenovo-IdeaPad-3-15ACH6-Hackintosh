#!/usr/bin/env python3
# NVAccel local v13 (on top of v12): window surfaces live in VRAM without a BAR1 mapping (NVRMFB fb-12-v13).
#
# What a surface block's BAR1 address/kernel mapping is used for, checked on this setup (proxy panel, copy engine):
#  - GPU access: NVMemoryMap::commitIntoGPUPageTable maps the block by its RM handle (fRmHandle), not by address;
#  - page-off and the panel copy: copy engine by RM handle (nvSurfPageoff, nvAccelIopP2p);
#  - IOAcceleratorFamily2 reads the address only in IOAccelVidMemory::getPhysicalSegment, which nothing in the family
#    calls; its aperture (getApertureMemoryDescriptor) is closed unless debug.nvaccelfb=4;
#  - the CPU paths that read fKva (resource-only present, CRC, copy-to-scanout, flips, hybrid DMA) are off here
#    (debug.nvaccel_iop_src_res / iop_flip / crc_head stay 0).
# So surfaces are requested with NVRM_VRAM_REQ_NOMAP: no BAR1 budget, only the VRAM ceiling (debug.nvrmfb_surf_cap_mb).
# -nvvrammapped (boot-arg) restores mapped surfaces (then v12's park unmapping applies as before).
# A v12 park whose mapping was dropped is marked fParkPhys = 1 so it is told apart from a never-mapped block.
import sys
p = sys.argv[1]; s = open(p).read()

def rep(old, new, count=1):
    global s
    n = s.count(old)
    assert n == count, "target found %d times (want %d): %r" % (n, count, old[:90])
    s = s.replace(old, new)

# 1. flag
rep('static int gVmParkUnmap = 1;',
    '#define NVRM_VRAM_REQ_NOMAP      0x200u  /* local v13 */\n'
    '#define NVRM_VRAM_REQ_NOMAP_DONE 0x400u\n'
    'static int gVramNoMap = 1;   /* local v13: surfaces without a BAR1 mapping (-nvvrammapped = off); per block, live switch debug.nvaccel_vm_nomap */\n'
    'static SInt64 gCntVmNoMap;\n'
    'static int gVmParkUnmap = 1;')

# 2. allocPhysical asks for an unmapped block and accepts one
rep('    r.size    = want;\n    IOReturn ret = owner->askFramebufferForVram(&r, true);\n    if (ret != kIOReturnSuccess || !r.handle || !r.phys) {\n',
    '    r.size    = want;\n'
    '    if (gVramNoMap) r.flags = NVRM_VRAM_REQ_NOMAP;   /* local v13 */\n'
    '    IOReturn ret = owner->askFramebufferForVram(&r, true);\n'
    '    const bool noMap = (r.flags & NVRM_VRAM_REQ_NOMAP_DONE) != 0;\n'
    '    if (ret != kIOReturnSuccess || !r.handle || (!r.phys && !noMap)) {\n')
rep('    fRmHandle = r.handle; fKva = r.kva; fPhys = r.phys; fBytes = r.actualSize; fAllocationCookie = r.allocationCookie;\n'
    '    OSAddAtomic64(1, &gCntVmAlloc);',
    '    fRmHandle = r.handle; fKva = r.kva; fPhys = r.phys; fBytes = r.actualSize; fAllocationCookie = r.allocationCookie;\n'
    '    if (noMap) { fKva = nullptr; fPhys = 0; OSAddAtomic64(1, &gCntVmNoMap); }   /* local v13 */\n'
    '    OSAddAtomic64(1, &gCntVmAlloc);')

# 3. v12 park bookkeeping: remap only a block whose mapping the park dropped
rep('                fParkKva = nullptr; fParkPhys = 0;\n',
    '                fParkKva = nullptr; fParkPhys = 1;   /* local v13: 1 = mapping dropped by the park */\n')
rep('        if (fParkBytes >= want && !fParkKva) {   /* local v12: parked without its BAR1 mapping */\n',
    '        if (fParkBytes >= want && !fParkKva && fParkPhys == 1) {   /* local v12: parked without its BAR1 mapping */\n')

# 4. aperture membership and plugin-dirty restore no longer need an address
rep('    return m && m->fPhys && m->fBytes;\n',
    '    return m && (m->fPhys || m->fRmHandle) && m->fBytes;   /* local v13: unmapped VRAM is still resident */\n')
rep('    return vm->fRmHandle == handle && vm->fKva && vm->fPhys &&\n',
    '    return vm->fRmHandle == handle &&\n')

# 5. sysctl + boot-arg
rep('NVACCEL_CNT(nvaccel_vm_park_remap_refused, gCntVmParkRemapRefused, "local v12: wires of a park refused because BAR1 was full");\n',
    'NVACCEL_CNT(nvaccel_vm_park_remap_refused, gCntVmParkRemapRefused, "local v12: wires of a park refused because BAR1 was full");\n'
    'SYSCTL_INT(_debug, OID_AUTO, nvaccel_vm_nomap, CTLFLAG_RW | CTLFLAG_LOCKED, &gVramNoMap, 0, "local v13: 1 = new surfaces get VRAM without a BAR1 mapping (0 = mapped, as before; blocks keep how they were made)");\n'
    'NVACCEL_CNT(nvaccel_vm_nomap_allocs, gCntVmNoMap, "local v13: surface blocks granted without a BAR1 mapping");\n')
rep('    { int x = 0; if (PE_parse_boot_argn("-nvparkmapped", &x, sizeof x)) gVmParkUnmap = 0; }\n',
    '    { int x = 0; if (PE_parse_boot_argn("-nvparkmapped", &x, sizeof x)) gVmParkUnmap = 0; }\n'
    '    sysctl_register_oid(&sysctl__debug_nvaccel_vm_nomap); sysctl_register_oid(&sysctl__debug_nvaccel_vm_nomap_allocs);   /* local v13 */\n'
    '    { int x = 0; if (PE_parse_boot_argn("-nvvrammapped", &x, sizeof x)) gVramNoMap = 0; }\n')

open(p, 'w').write(s)
print("accel-06-v13 applied")
