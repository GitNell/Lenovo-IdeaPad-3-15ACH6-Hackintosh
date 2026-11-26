#!/usr/bin/env python3
# NVAccel local v8: asynchronous copy of WindowServer's frames to another GPU's panel (NVRMFB iGPU proxy, COPYONLY).
#
# Live measurements on the proxy (NVRMFB v7): frames reach the panel, but every copied frame was handled on
# WindowServer's own present thread: performTransaction waited there for the composite's GPU-completion mark
# (nvSurfWaitReady, 100 ms bound) and then try-locked the accelerator to page the surface out of VRAM. During an animation
# 553 of 595 waits ran into the 100 ms bound and no frame was shown (the mark cannot arrive while WindowServer's thread is
# parked in its own present). With debug.nvaccel_surface_gpu_on=0 the desktop ran at ~59 fps but showed stale frames
# (a typed letter vanishing for a moment): after 4 failed try-locks the old system-memory copy is put on the panel.
# NVIDIA's own zero-copy flips do exactly this work on a worker thread (nvAccelIopAsyncRun). Now a copy to a panel the
# framebuffer marks NVRM_VRAM_SCANOUT_COPYONLY does too: performTransaction only posts the frame to a one-slot mailbox per
# head (a newer frame replaces one not yet copied) and returns; the worker waits for the GPU, pages the surface out with
# the accelerator lock held (blocking, it holds nothing else), and copies it to the panel. A frame whose newest pixels
# could not be paged out is dropped, never copied stale.
import sys
p = sys.argv[1]
s = open(p).read()

def rep(old, new, count=1):
    global s
    n = s.count(old)
    assert n == count, "target found %d times (want %d): %r" % (n, count, old[:90])
    s = s.replace(old, new)

# 1. flag (also defined by NVRMFB's copy of the ABI header in this build)
rep('#include "nvrm_vram_abi.h"\n',
    '#include "nvrm_vram_abi.h"\n'
    '#ifndef NVRM_VRAM_SCANOUT_COPYONLY\n'
    '#define NVRM_VRAM_SCANOUT_COPYONLY 0x2u   /* local v8: the panel belongs to another GPU; frames are copied, never flipped */\n'
    '#endif\n')

# 2. forward declaration before performTransaction
rep('static void nvAccelIopHome(IOService *fb, unsigned head);\n',
    'static void nvAccelIopHome(IOService *fb, unsigned head);\n'
    'static bool nvAccelIopCopyQueue(NVDisplayPipe *pipe, NVAccel *a, IOService *fb, unsigned head, IOSurface *s);   /* local v8 */\n')

# 3. the async branch, right after the empty-transaction check (before any path that maps surfaces on this thread)
rep('''    if (!s && !ro) { OSAddAtomic64(1, &gCntIopEmpty); return kIOReturnSuccess; }
''',
'''    if (!s && !ro) { OSAddAtomic64(1, &gCntIopEmpty); return kIOReturnSuccess; }
    if (s && nvAccelIopCopyQueue(this, a, fb, head, s)) {   /* local v8: another GPU's panel -- copied on a worker */
        OSAddAtomic64(1, &gCntIopSrcSurf); OSAddAtomic64(1, &gCntIopOk); OSAddAtomic64(1, &gCntIopOkHead[head]);
        return kIOReturnSuccess;
    }
''')

# 4. worker, after the async flip start
rep('''    __atomic_store_n(&e->busy, 1, __ATOMIC_RELEASE);
    thread_call_enter(e->call);
    return true;
}
''',
'''    __atomic_store_n(&e->busy, 1, __ATOMIC_RELEASE);
    thread_call_enter(e->call);
    return true;
}

/* ---- local v8: asynchronous copy to another GPU's panel ------------------------------------------------------------ */
struct NVIopCopyAsync { NVDisplayPipe *pipe; IOService *fb; IOSurface *next; volatile SInt32 running; struct thread_call *call; };
static NVIopCopyAsync gIopCp[kNvMaxFB];
static IOLock *gIopCpLock;
static IOLock *nvIopCpLock()
{
    if (!gIopCpLock) { IOLock *l = IOLockAlloc(); if (l && !OSCompareAndSwapPtr(nullptr, l, (void *volatile *)&gIopCpLock)) IOLockFree(l); }
    return gIopCpLock;
}
// The surface's newest pixels in its system-memory copy, paging it out of VRAM if needed; blocking (worker only).
static bool nvAccelSurfCopyReadyBlocking(IOSurface *s)
{
    NVAccel *a = NVAccel::forDisplay();
    if (!s || !a) return false;
    const unsigned id = _ZNK9IOSurface12getSurfaceIDEv((void *)s);
    if (!nvSVPend(id, 2)) return true;
    if (!nvFamLock(a, false)) return false;
    bool ready = false;
    void *cache = _ZN22IOGraphicsAccelerator223deviceCacheForIOSurfaceEP9IOSurfacej((void *)a, (void *)s, 0);
    OSObject *ctx = cache ? *(OSObject *volatile *)((unsigned char *)cache + 0x20) : nullptr;
    NVResource *res = OSDynamicCast(NVResource, ctx);
    volatile unsigned short *valid = res ? *(unsigned short *volatile *)((volatile unsigned char *)res + kNvResValid) : nullptr;
    if (!res || !valid || (valid[0] & 1u)) ready = true;
    else if (!nvAccelIopCopyNeedsPageoff(false, nvAccelResPluginWrote(res))) { ready = true; OSAddAtomic64(1, &gCntIopCopyUnwritten); }
    else { bool out = false; res->pageoff(nullptr, true, &out, 0); ready = out || (valid[0] & 1u); }
    if (ready) nvSVPend(id, 0);
    if (cache) ((OSObject *)cache)->release();
    nvFamUnlock(a);
    return ready;
}
static void nvAccelIopCopyFrame(NVDisplayPipe *pipe, IOService *fb, unsigned head, IOSurface *s)
{
    NVAccel *a = NVAccel::forDisplay();
    if (!a || !pipe || !fb) return;
    const uint64_t t0 = mach_absolute_time();
    nvSurfWaitReady(s->getSurfaceID());   // off WindowServer's thread: its completion mark can arrive
    if (!nvAccelSurfCopyReadyBlocking(s)) { OSAddAtomic64(1, &gCntIopCpDropped); return; }
    const unsigned fmt = s->getPixelFormat();
    const bool from10 = (fmt == NV_IOP_FMT_L10R);
    if (fmt != NV_IOP_FMT_BGRA && !from10 && fmt != NV_IOP_FMT_RGHA) { OSAddAtomic64(1, &gCntIopCpDropped); return; }
    const unsigned long long bpp = NV_IOP_BYTES_PER_PIXEL(fmt);
    const unsigned long long W = s->getWidth(), H = s->getHeight(), P = s->getBytesPerRow();
    if (!W || !H || W > 16384 || H > 16384 || P < bpp * W || (P & 3)) { OSAddAtomic64(1, &gCntIopCpDropped); return; }
    IOMemoryDescriptor *md = s->getMemoryDescriptor();
    const volatile unsigned int *src = md ? (const volatile unsigned int *)pipe->iopMapSurface(s->getSurfaceID(), md, H * P) : nullptr;
    if (!src) { OSAddAtomic64(1, &gCntIopCpDropped); return; }
    struct NVRMVramRequest q;
    for (unsigned i = 0; i < sizeof q; i++) ((volatile unsigned char *)&q)[i] = 0;
    q.version = NVRM_VRAM_ABI_VERSION;
    if (a->askFramebufferForScanout(&q, fb) != kIOReturnSuccess || !q.kva || q.pitch < 4u * (unsigned)W || W != q.width || H != q.height) {
        OSAddAtomic64(1, &gCntIopCpDropped); return;
    }
    const int dst30 = (q.flags & NVRM_VRAM_SCANOUT_30BIT) != 0;
    const unsigned spr = (unsigned)(P / 4), dpr = q.pitch / 4, w = (unsigned)W, h = (unsigned)H;
    volatile unsigned int *d = (volatile unsigned int *)q.kva;
    for (unsigned y = 0; y < h; y++)
        (void)nv_iop_convert_row(d + (unsigned long)y * dpr, src + (unsigned long)y * spr, w, fmt, dst30);
    uint64_t ns = 0; absolutetime_to_nanoseconds(mach_absolute_time() - t0, &ns);
    const int us = (int)(ns / 1000);
    if (us > gIopCpMaxUs) gIopCpMaxUs = us;
    OSAddAtomic64(us, &gCntIopCpUs);
    const SInt64 n = OSAddAtomic64(1, &gCntIopCpDone);
    if (n < 3 || n == 600)
        ALOG("iop: copy worker frame #%lld head %u: %ux%u from surface 0x%x to the panel in %d us", (long long)n + 1, head, w, h, s->getSurfaceID(), us);
}
static void nvAccelIopCopyRun(void *p0, void *)
{
    NVIopCopyAsync *e = (NVIopCopyAsync *)p0;
    const unsigned head = (unsigned)(e - gIopCp);
    for (;;) {
        IOLockLock(gIopCpLock);
        IOSurface *s = e->next; e->next = nullptr;
        NVDisplayPipe *pipe = e->pipe; IOService *fb = e->fb;
        if (!s) { __atomic_store_n(&e->running, 0, __ATOMIC_RELEASE); IOLockUnlock(gIopCpLock); return; }
        IOLockUnlock(gIopCpLock);
        nvAccelIopCopyFrame(pipe, fb, head, s);
        ((OSObject *)s)->release();
    }
}
// Post a frame for another GPU's panel; false = this framebuffer is not one (the caller's paths handle it).
static bool nvAccelIopCopyQueue(NVDisplayPipe *pipe, NVAccel *a, IOService *fb, unsigned head, IOSurface *s)
{
    if (!gIopCopyAsync || !a || !fb || !s || head >= kNvMaxFB || !fb->metaCast("NVRMNVDAFramebuffer")) return false;
    struct NVRMVramRequest q;
    for (unsigned i = 0; i < sizeof q; i++) ((volatile unsigned char *)&q)[i] = 0;
    q.version = NVRM_VRAM_ABI_VERSION;
    if (a->askFramebufferForScanout(&q, fb) != kIOReturnSuccess || !(q.flags & NVRM_VRAM_SCANOUT_COPYONLY)) return false;
    IOLock *l = nvIopCpLock();
    if (!l) return false;
    NVIopCopyAsync *e = &gIopCp[head];
    if (!e->call) e->call = thread_call_allocate(nvAccelIopCopyRun, e);
    if (!e->call) return false;
    ((OSObject *)s)->retain();
    IOLockLock(l);
    IOSurface *old = e->next;
    e->next = s; e->pipe = pipe; e->fb = fb;
    const bool start = !__atomic_load_n(&e->running, __ATOMIC_ACQUIRE);
    if (start) __atomic_store_n(&e->running, 1, __ATOMIC_RELEASE);
    IOLockUnlock(l);
    if (old) { ((OSObject *)old)->release(); OSAddAtomic64(1, &gCntIopCpReplaced); }
    if (start) thread_call_enter(e->call);
    return true;
}
''')

# 4b. the switch and counters, declared before the sysctl registration that refers to them
DECL = 'static int gIopCopyAsync = 1;\nstatic SInt64 gCntIopCpDone, gCntIopCpReplaced, gCntIopCpDropped, gCntIopCpUs;\nstatic int gIopCpMaxUs;\nSYSCTL_INT(_debug, OID_AUTO, nvaccel_iop_copy_async, CTLFLAG_RW | CTLFLAG_LOCKED, &gIopCopyAsync, 0,\n           "1 = frames for another GPU\'s panel are copied on a worker thread (local v8)");\nSYSCTL_QUAD(_debug, OID_AUTO, nvaccel_iop_copy_done,     CTLFLAG_RD | CTLFLAG_LOCKED, (SInt64 *)&gCntIopCpDone,     "frames the copy worker put on the panel");\nSYSCTL_QUAD(_debug, OID_AUTO, nvaccel_iop_copy_replaced, CTLFLAG_RD | CTLFLAG_LOCKED, (SInt64 *)&gCntIopCpReplaced, "frames replaced by a newer one before the worker took them");\nSYSCTL_QUAD(_debug, OID_AUTO, nvaccel_iop_copy_dropped,  CTLFLAG_RD | CTLFLAG_LOCKED, (SInt64 *)&gCntIopCpDropped,  "frames dropped because their newest pixels could not be read");\nSYSCTL_QUAD(_debug, OID_AUTO, nvaccel_iop_copy_us,       CTLFLAG_RD | CTLFLAG_LOCKED, (SInt64 *)&gCntIopCpUs,       "total microseconds the copy worker spent");\nSYSCTL_INT (_debug, OID_AUTO, nvaccel_iop_copy_max_us,   CTLFLAG_RD | CTLFLAG_LOCKED, &gIopCpMaxUs, 0,                "longest single copied frame, us");\n'
ANCH = 'NVACCEL_CNT(nvaccel_surface_gpu_timeouts, gCntSurfTimeouts, "swaps whose composite did not finish within 100 ms");\n'
rep(ANCH, ANCH + "/* local v8 */\n" + DECL)

# 5. register the new sysctls beside the surface ones
rep('    sysctl_register_oid(&sysctl__debug_nvaccel_surface_gpu_timeouts); sysctl_register_oid(&sysctl__debug_nvaccel_surface_gpu_wait_max_us);\n',
    '    sysctl_register_oid(&sysctl__debug_nvaccel_surface_gpu_timeouts); sysctl_register_oid(&sysctl__debug_nvaccel_surface_gpu_wait_max_us);\n'
    '    sysctl_register_oid(&sysctl__debug_nvaccel_iop_copy_async); sysctl_register_oid(&sysctl__debug_nvaccel_iop_copy_done);   /* local v8 */\n'
    '    sysctl_register_oid(&sysctl__debug_nvaccel_iop_copy_replaced); sysctl_register_oid(&sysctl__debug_nvaccel_iop_copy_dropped);\n'
    '    sysctl_register_oid(&sysctl__debug_nvaccel_iop_copy_us); sysctl_register_oid(&sysctl__debug_nvaccel_iop_copy_max_us);\n')

open(p, 'w').write(s)
print("patched NVAccel: v8 (5 changes)")
