#!/usr/bin/env python3
# NVRMFB local v13 (on top of fb-11-v12): surface VRAM without a lasting BAR1 mapping.
#
# On a GTX 16 the 256 MB BAR1 capped WindowServer's surfaces at 232 MB although the card has 4 GB: with a normal set of
# apps the window was full minutes after boot and every new window surface was refused (~100/s) and lived in system
# memory. In this configuration nothing reads a surface through BAR1: the GPU maps it by RM handle (NVMemoryMap),
# page-offs and the panel copy use the copy engine by handle, the family's aperture is closed (nvaccelfb < 4) and
# IOAccelVidMemory::getPhysicalSegment has no caller in IOAcceleratorFamily2. A request with NVRM_VRAM_REQ_NOMAP is
# therefore granted as before (allocated, mapped for the zero fill and the aperture test, overlap rules unchanged) and its
# BAR1 mapping is dropped before it is handed out: kva NULL, phys 0, NVRM_VRAM_REQ_NOMAP_DONE in flags. Such blocks are
# capped by VRAM, not BAR1: debug.nvrmfb_surf_cap_mb (boot-arg nvfbsurfmb, default 1024), live total in
# debug.nvrmfb_vram_unmapped_bytes (also counts v12 parks), refusals at the cap in debug.nvrmfb_surf_cap_refused.
import sys
p = sys.argv[1]; s = open(p).read()

def rep(old, new, count=1):
    global s
    n = s.count(old)
    assert n == count, "target found %d times (want %d): %r" % (n, count, old[:90])
    s = s.replace(old, new)

# 1. flags, gauge, cap
rep('#define NVRM_VRAM_REQ_UNMAPPED 0x100u   /* local v12: nvFreeVram of a block whose BAR1 mapping was dropped */\n#endif\n',
    '#define NVRM_VRAM_REQ_UNMAPPED 0x100u   /* local v12: nvFreeVram of a block whose BAR1 mapping was dropped */\n#endif\n'
    '#define NVRM_VRAM_REQ_NOMAP      0x200u  /* local v13: grant without a lasting BAR1 mapping */\n'
    '#define NVRM_VRAM_REQ_NOMAP_DONE 0x400u  /* local v13: reply -- it was granted that way */\n')
rep('static volatile SInt64 gVramDisplayBytes = 0;\n',
    'static volatile SInt64 gVramDisplayBytes = 0;\n'
    'static volatile SInt64 gVramUnmappedBytes = 0;   /* local v13: live granted VRAM with no BAR1 mapping */\n'
    'static int gSurfCapMb = 1024;                     /* local v13: ceiling for such VRAM (nvfbsurfmb) */\n'
    'static volatile SInt64 gSurfCapRefused = 0;\n')
rep('static volatile SInt64 gVramBudgetBytes = 0;\n',
    'static volatile SInt64 gVramBudgetBytes = 0;\n'
    'SYSCTL_QUAD(_debug, OID_AUTO, nvrmfb_vram_unmapped_bytes, CTLFLAG_RD | CTLFLAG_LOCKED, (SInt64 *)&gVramUnmappedBytes, "local v13: live surface VRAM without a BAR1 mapping");\n'
    'SYSCTL_INT(_debug, OID_AUTO, nvrmfb_surf_cap_mb, CTLFLAG_RW | CTLFLAG_LOCKED, &gSurfCapMb, 0, "local v13: MB of surface VRAM that may live without a BAR1 mapping");\n'
    'SYSCTL_QUAD(_debug, OID_AUTO, nvrmfb_surf_cap_refused, CTLFLAG_RD | CTLFLAG_LOCKED, (SInt64 *)&gSurfCapRefused, "local v13: surface grants refused at that ceiling");\n')
rep('    sysctl_register_oid(&sysctl__debug_nvrmfb_vramtest); sysctl_register_oid(&sysctl__debug_nvrmfb_vramtest_mode);\n',
    '    sysctl_register_oid(&sysctl__debug_nvrmfb_vramtest); sysctl_register_oid(&sysctl__debug_nvrmfb_vramtest_mode);\n'
    '    sysctl_register_oid(&sysctl__debug_nvrmfb_vram_unmapped_bytes); sysctl_register_oid(&sysctl__debug_nvrmfb_surf_cap_mb);   /* local v13 */\n'
    '    sysctl_register_oid(&sysctl__debug_nvrmfb_surf_cap_refused);\n'
    '    { uint32_t mb = 0; if (PE_parse_boot_argn("nvfbsurfmb", &mb, sizeof mb) && mb >= 64 && mb <= 3072) gSurfCapMb = (int)mb; }\n')

# 2. grant: cap check, no size classes (they only fight BAR1 fragmentation), drop the mapping at the end
rep('    if (fBarLen && fBarLen <= (512ull << 20)) want = nvrmVramSizeClass(want);   // few hole sizes in a small window (see nvrm-vram-class.h)\n',
    '    const bool noMap = (r->flags & NVRM_VRAM_REQ_NOMAP) != 0;   /* local v13 */\n'
    '    r->flags &= ~NVRM_VRAM_REQ_NOMAP_DONE;\n'
    '    if (noMap && gVramUnmappedBytes + (SInt64)want > ((SInt64)gSurfCapMb << 20)) { OSAddAtomic64(1, &gSurfCapRefused); return false; }\n'
    '    if (!noMap && fBarLen && fBarLen <= (512ull << 20)) want = nvrmVramSizeClass(want);   // few hole sizes in a small window (see nvrm-vram-class.h)\n')
rep('    r->mappedTotal = (unsigned long long)(before + (SInt64)want);\n    fVramGrants++;\n',
    '    r->mappedTotal = (unsigned long long)(before + (SInt64)want);\n'
    '    if (noMap) {   /* local v13: zeroed and tested through BAR1 above; nothing reads it there from now on */\n'
    '        fKms->unmapMemory(fDev, mem, NVKMS_KAPI_MAPPING_TYPE_KERNEL, kva);\n'
    '        OSAddAtomic64(-(SInt64)want, &gVramMappedBytes);\n'
    '        OSAddAtomic64((SInt64)want, &gVramUnmappedBytes);\n'
    '        r->kva = nullptr; r->phys = 0; r->flags |= NVRM_VRAM_REQ_NOMAP_DONE;\n'
    '        r->mappedTotal = (unsigned long long)gVramMappedBytes;\n'
    '    }\n'
    '    fVramGrants++;\n')

# 3. the gauge follows v12's unmap/remap and every free of an unmapped block
rep('    OSAddAtomic64(-(SInt64)bytes, &gVramMappedBytes);\n',
    '    OSAddAtomic64(-(SInt64)bytes, &gVramMappedBytes);\n    OSAddAtomic64((SInt64)bytes, &gVramUnmappedBytes);   /* local v13 */\n')
rep('    r->kva = k; r->phys = (unsigned long long)p; r->mappedTotal = (unsigned long long)(before + want);\n',
    '    r->kva = k; r->phys = (unsigned long long)p; r->mappedTotal = (unsigned long long)(before + want);\n'
    '    OSAddAtomic64(-want, &gVramUnmappedBytes);   /* local v13 */\n')
rep('    if (r->actualSize && !(r->flags & NVRM_VRAM_REQ_UNMAPPED)) OSAddAtomic64(-(SInt64)r->actualSize, &gVramMappedBytes);\n',
    '    if (r->actualSize && !(r->flags & NVRM_VRAM_REQ_UNMAPPED)) OSAddAtomic64(-(SInt64)r->actualSize, &gVramMappedBytes);\n'
    '    else if (r->actualSize) OSAddAtomic64(-(SInt64)r->actualSize, &gVramUnmappedBytes);   /* local v13 */\n')

open(p, 'w').write(s)
print("fb-12-v13 applied")
