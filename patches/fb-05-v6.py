#!/usr/bin/env python3
# NVRMFB v6 (applied on top of v5): the proxy mirrors its shadow scanout onto the iGPU panel.
#
# Test 5 (v5): with the shadow in video memory the display pipe became active (pipe 0 active = 1) and WindowServer had
# one online, active, main display 1920x1080 on this framebuffer (CGGetOnlineDisplayList from the test daemon), yet it
# still sent no display-pipe transaction (iop ok/fail/empty all 0): it draws into the framebuffer resource, the shadow,
# which nothing scans out. A timer now copies the shadow to the panel and logs whether the shadow holds a picture and
# how long one copy takes (boot-arg nvfbpxms = interval in ms, default 250).
import sys
p = sys.argv[1]
s = open(p).read()

def rep(old, new, count=1):
    global s
    n = s.count(old)
    assert n == count, "target found %d times (want %d): %r" % (n, count, old[:90])
    s = s.replace(old, new)

# 1. members
rep('    void proxyPrepare();   /* local v4 */\n',
    '    void proxyPrepare();   /* local v4 */\n'
    '    thread_call_t fPxMirror = nullptr; unsigned fPxMirrorN = 0; uint32_t fPxMirrorMs = 250;   /* local v6 */\n'
    '    static void pxMirrorFire(thread_call_param_t p0, thread_call_param_t);   /* local v6 */\n')

# 2. the mirror itself, before proxyMap's definition
rep('bool NVRMNVDAFramebuffer::proxyMap()\n',
'''/* local v6: copy the shadow scanout (video memory, what WindowServer draws into) to the iGPU panel */
void NVRMNVDAFramebuffer::pxMirrorFire(thread_call_param_t p0, thread_call_param_t)
{
    NVRMNVDAFramebuffer *me = (NVRMNVDAFramebuffer *)p0;
    if (!me || !me->fProxy || !me->fPxMirror || !me->fKva || !me->fPhys) return;
    if (!me->fPxMap && !me->proxyMap()) { uint64_t d; clock_interval_to_deadline(1000, kMillisecondScale, &d); me->scheduleCall(me->fPxMirror, d); return; }
    const uint32_t w = me->fPxW, h = me->fPxH, pitch = me->fPxPitch;
    const volatile uint64_t *src = (const volatile uint64_t *)me->fKva;
    volatile uint64_t *dst = (volatile uint64_t *)me->fPxMap->getVirtualAddress();
    /* 64 samples of the shadow and of the panel: is there a picture, and does it differ from what the panel shows */
    unsigned nz = 0, varied = 0, differs = 0; uint32_t first = 0;
    for (unsigned i = 0; i < 8; i++) for (unsigned j = 0; j < 8; j++) {
        const uint32_t x = (w * (2 * j + 1)) / 16, y = (h * (2 * i + 1)) / 16;
        const uint32_t sv = ((const volatile uint32_t *)me->fKva)[(y * pitch) / 4 + x] & 0xffffffu;
        const uint32_t pv = ((const volatile uint32_t *)me->fPxMap->getVirtualAddress())[(y * pitch) / 4 + x] & 0xffffffu;
        if (!i && !j) first = sv;
        if (sv) nz++;
        if (sv != first) varied++;
        if (sv != pv) differs++;
    }
    uint64_t t0 = mach_absolute_time();
    const uint64_t words = ((uint64_t)pitch * h) / 8;
    for (uint64_t k = 0; k < words; k++) dst[k] = src[k];
    uint64_t ns = 0; absolutetime_to_nanoseconds(mach_absolute_time() - t0, &ns);
    const unsigned n = ++me->fPxMirrorN;
    const unsigned ms = (unsigned)(ns / 1000000ull);
    if (n <= 6 || (n % 40) == 0)
        FBLOG("proxy mirror #%u: shadow -> panel %u KB in %u ms; shadow samples nonzero %u varied %u, differ from panel %u (of 64)",
              n, (unsigned)(((uint64_t)pitch * h) / 1024), ms, nz, varied, differs);
    uint32_t next = me->fPxMirrorMs;
    if (ms * 2 > next) next = ms * 2;   /* never more than half the time copying */
    uint64_t d; clock_interval_to_deadline(next, kMillisecondScale, &d); me->scheduleCall(me->fPxMirror, d);
}
bool NVRMNVDAFramebuffer::proxyMap()
''')

# 3. start the mirror where the proxy starts (after its vbl timer)
rep('''        FBLOG("proxy: started on %s (vbl timer %s)", provider->getName(), fVblTimer ? "armed" : "ALLOCATE FAILED");''',
'''        FBLOG("proxy: started on %s (vbl timer %s)", provider->getName(), fVblTimer ? "armed" : "ALLOCATE FAILED");
        if (fPhys && fKva) {   /* local v6 */
            uint32_t pxms = 0; if (PE_parse_boot_argn("nvfbpxms", &pxms, sizeof pxms) && pxms >= 8 && pxms <= 10000) fPxMirrorMs = pxms;
            fPxMirror = nvrmfbCall(pxMirrorFire, this);
            if (fPxMirror) { uint64_t d; clock_interval_to_deadline(5, kSecondScale, &d); scheduleCall(fPxMirror, d); }
            FBLOG("proxy: shadow mirror %s every %u ms (first in 5 s)", fPxMirror ? "armed" : "ALLOCATE FAILED", fPxMirrorMs);
        }''')

open(p, 'w').write(s)
print("patched: v6 (3 changes)")
