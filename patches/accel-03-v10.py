#!/usr/bin/env python3
# NVAccel local v10 (on top of v9): the frame goes from the IOSurface's VRAM straight into the iGPU panel with the GPU's copy
# engine (peer-to-peer write across the host bridge), instead of a copy-engine page-out to system memory plus a CPU copy.
#
# v9 measured 3.7 ms per frame on the copy worker (page-out to staging, CPU stage, CPU copy to the panel): ~24% of a core
# at 60 fps. NVRM's page-out (nvSurfPageoff -> nvrm_ce_copy_to_pages) describes the destination as ADDR_SYSMEM physical
# pages and runs one ceutilsMemcopy per contiguous run; the panel is one contiguous run at the iGPU's BAR (0xE0000000 here,
# NVRMFB passes it in allocationCookie with COPYONLY), so the whole frame is one copy-engine job. The host bridge
# (1022:1630, Renoir/Cezanne) is on Linux's p2pdma allow list.
# Guarded: boot-arg nvfbp2p=1 only; the first frame is verified (8 marker pixels written before the copy must be
# overwritten by it); a copy-engine error or a frame that does not land turns it off for the rest of the boot and the
# v9 path copies as before. Only frames whose newest pixels are in VRAM (nvSVPend) and whose layout equals the panel's
# (BGRA, same width, height and pitch) take it.
import sys
p = sys.argv[1]; s = open(p).read()

def rep(old, new, count=1):
    global s
    n = s.count(old)
    assert n == count, "target found %d times (want %d): %r" % (n, count, old[:90])
    s = s.replace(old, new)

# 1. state + sysctls next to the v8 ones
rep('SYSCTL_INT (_debug, OID_AUTO, nvaccel_iop_copy_max_us,   CTLFLAG_RD | CTLFLAG_LOCKED, &gIopCpMaxUs, 0,                "longest single copied frame, us");\n',
    'SYSCTL_INT (_debug, OID_AUTO, nvaccel_iop_copy_max_us,   CTLFLAG_RD | CTLFLAG_LOCKED, &gIopCpMaxUs, 0,                "longest single copied frame, us");\n'
    '/* local v10 */\n'
    'static int gIopP2pWant = -1, gIopP2pState = 0;   /* want: boot-arg nvfbp2p; state 0 untested, 1 verified, 2 off for this boot */\n'
    'static SInt64 gCntIopP2p, gCntIopP2pUs;\n'
    'SYSCTL_INT (_debug, OID_AUTO, nvaccel_iop_p2p_state, CTLFLAG_RD | CTLFLAG_LOCKED, &gIopP2pState, 0, "0 untested, 1 copy engine writes the panel, 2 off (copy path)");\n'
    'SYSCTL_QUAD(_debug, OID_AUTO, nvaccel_iop_p2p_frames, CTLFLAG_RD | CTLFLAG_LOCKED, (SInt64 *)&gCntIopP2p, "frames the copy engine wrote into the panel");\n'
    'SYSCTL_QUAD(_debug, OID_AUTO, nvaccel_iop_p2p_us, CTLFLAG_RD | CTLFLAG_LOCKED, (SInt64 *)&gCntIopP2pUs, "total copy-engine microseconds for them");\n')
rep('    sysctl_register_oid(&sysctl__debug_nvaccel_iop_copy_us); sysctl_register_oid(&sysctl__debug_nvaccel_iop_copy_max_us);\n',
    '    sysctl_register_oid(&sysctl__debug_nvaccel_iop_copy_us); sysctl_register_oid(&sysctl__debug_nvaccel_iop_copy_max_us);\n'
    '    sysctl_register_oid(&sysctl__debug_nvaccel_iop_p2p_state); sysctl_register_oid(&sysctl__debug_nvaccel_iop_p2p_frames);   /* local v10 */\n'
    '    sysctl_register_oid(&sysctl__debug_nvaccel_iop_p2p_us);\n')

# 2. the peer-to-peer copy, before the copy worker's frame function
rep('static void nvAccelIopCopyFrame(NVDisplayPipe *pipe, IOService *fb, unsigned head, IOSurface *s)\n{\n',
'''/* local v10: copy engine VRAM -> the iGPU panel (peer-to-peer); false = the caller copies the v9 way */
static unsigned long long *gIopP2pPages; static unsigned long long gIopP2pBase, gIopP2pCount;
static bool nvAccelIopP2p(NVDisplayPipe *pipe, NVAccel *a, IOService *fb, unsigned head, IOSurface *s)
{
    if (gIopP2pWant < 0) { UInt32 v = 0; gIopP2pWant = (PE_parse_boot_argn("nvfbp2p", &v, sizeof v) && v) ? 1 : 0;
                           if (gIopP2pWant) ALOG("iop: p2p: boot-arg nvfbp2p=1 -- the copy engine will try to write frames into the panel"); }
    if (!gIopP2pWant || gIopP2pState == 2 || !pipe || !a || !fb || !s) return false;
    const unsigned id = s->getSurfaceID();
    if (!nvSVPend(id, 2)) return false;                       /* the newest pixels are not only in VRAM */
    if (s->getPixelFormat() != NV_IOP_FMT_BGRA) return false;
    struct NVRMVramRequest q;
    for (unsigned i = 0; i < sizeof q; i++) ((volatile unsigned char *)&q)[i] = 0;
    q.version = NVRM_VRAM_ABI_VERSION;
    if (a->askFramebufferForScanout(&q, fb) != kIOReturnSuccess || !q.kva || !(q.flags & NVRM_VRAM_SCANOUT_COPYONLY) || !q.allocationCookie) return false;
    const unsigned long long W = s->getWidth(), H = s->getHeight(), P = s->getBytesPerRow();
    if (W != q.width || H != q.height || P != q.pitch || (P & 3)) return false;
    const unsigned long long len = H * P, base = q.allocationCookie, pages = (len + 4095) >> 12;
    if (!gIopP2pPages || gIopP2pBase != base || gIopP2pCount != pages) {
        if (gIopP2pPages) IOFree(gIopP2pPages, (vm_size_t)(gIopP2pCount * sizeof(unsigned long long)));
        gIopP2pPages = (unsigned long long *)IOMalloc((vm_size_t)(pages * sizeof(unsigned long long)));
        gIopP2pCount = gIopP2pPages ? pages : 0; gIopP2pBase = base;
        if (!gIopP2pPages) return false;
        for (unsigned long long i = 0; i < pages; i++) gIopP2pPages[i] = base + i * 4096ull;
    }
    struct NVRMRmHandles h; nvSVZero(&h, sizeof h);
    IOService *nvrm = nvAccelNVRM(pipe->fAccel);
    if (!nvrm || !nvAccelRmHandles(pipe->fAccel, &h) || !h.kapiDevice) return false;
    if (!nvFamLock(a, false)) return false;
    void *cache = _ZN22IOGraphicsAccelerator223deviceCacheForIOSurfaceEP9IOSurfacej((void *)a, (void *)s, 0);
    OSObject *ctx = cache ? *(OSObject *volatile *)((unsigned char *)cache + 0x20) : nullptr;
    NVResource *res = OSDynamicCast(NVResource, ctx);
    NVVidMemory *vm = res ? nvres_vidmem(res) : nullptr;
    bool ok = false;
    if (vm && vm->fRmHandle && !vm->fScanout && vm->fBytes >= len) {
        volatile unsigned int *panel = (volatile unsigned int *)q.kva;
        const bool verify = gIopP2pState == 0;
        unsigned long off[8];
        for (unsigned k = 0; k < 8; k++) off[k] = (unsigned long)((H * (2 * k + 1)) / 16) * (unsigned long)(P / 4) + (unsigned long)((W * (2 * k + 1)) / 16);
        if (verify) { for (unsigned k = 0; k < 8; k++) panel[off[k]] = 0x00A5C3E1u ^ k; __asm__ volatile("mfence" ::: "memory"); }
        struct NVRMSurfPageoff po; nvSVZero(&po, sizeof po);
        po.version = NVRM_SS_RM_VERSION; po.status = NVRM_SS_OFF; po.kapiDevice = h.kapiDevice; po.kapiMemory = vm->fRmHandle;
        po.pages = gIopP2pPages; po.pageCount = pages; po.length = len;
        const OSSymbol *sym = OSSymbol::withCStringNoCopy(NVRM_SS_FN_PAGEOFF);
        if (sym) { nvrm->callPlatformFunction(sym, false, &po, nullptr, nullptr, nullptr); sym->release(); }
        if (po.status == 0) {
            if (verify) {
                unsigned landed = 0;
                for (unsigned k = 0; k < 8; k++) if (panel[off[k]] != (0x00A5C3E1u ^ k)) landed++;
                gIopP2pState = landed ? 1 : 2;
                ALOG("iop: p2p: first frame %llux%llu (%llu KB at 0x%llx) by the copy engine in %llu us -- %u of 8 marker pixels overwritten: %s",
                     W, H, len / 1024, base, (unsigned long long)po.usec, landed,
                     landed ? "the writes land, peer-to-peer ON" : "the writes did NOT land, copy path for the rest of this boot");
            }
            ok = gIopP2pState == 1;
            if (ok) { OSAddAtomic64(1, &gCntIopP2p); OSAddAtomic64((SInt64)po.usec, &gCntIopP2pUs); }
        } else {
            gIopP2pState = 2;
            ALOG("iop: p2p: copy engine status 0x%x -- copy path for the rest of this boot", po.status);
        }
    }
    if (cache) ((OSObject *)cache)->release();
    nvFamUnlock(a);
    (void)head;
    return ok;
}
static void nvAccelIopCopyFrame(NVDisplayPipe *pipe, IOService *fb, unsigned head, IOSurface *s)
{
''')

# 3. try it first in the copy worker
rep('''    nvSurfWaitReady(s->getSurfaceID());   // off WindowServer's thread: its completion mark can arrive
    if (!nvAccelSurfCopyReadyBlocking(s)) { OSAddAtomic64(1, &gCntIopCpDropped); return; }''',
'''    nvSurfWaitReady(s->getSurfaceID());   // off WindowServer's thread: its completion mark can arrive
    if (nvAccelIopP2p(pipe, a, fb, head, s)) {   /* local v10: the copy engine wrote the panel */
        uint64_t pns = 0; absolutetime_to_nanoseconds(mach_absolute_time() - t0, &pns);
        const int pus = (int)(pns / 1000);
        if (pus > gIopCpMaxUs) gIopCpMaxUs = pus;
        OSAddAtomic64(pus, &gCntIopCpUs); OSAddAtomic64(1, &gCntIopCpDone);
        return;
    }
    if (!nvAccelSurfCopyReadyBlocking(s)) { OSAddAtomic64(1, &gCntIopCpDropped); return; }''')

open(p, 'w').write(s)
print("patched NVAccel: v10 (5 changes)")
