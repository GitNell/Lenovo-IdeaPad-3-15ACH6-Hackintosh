#!/usr/bin/env python3
# NVRMFB v7 (applied on top of v6): the proxy publishes NVRMTiming, so NVRMAGDC can answer IOPresentment's AGDC queries.
#
# Test 7 (sample of WindowServer during the black boot): every frame is composited on the NVIDIA GPU and presented, but
#   CDDisplay::present_update -> CoreDisplay::Display::Present -> DisplayPipe::Commit -> IOPCapabilities::GetEndpointSize
#   -> Logger::Error("Attempting to get capabilities when none exist")
# IOPresentment gathers those capabilities over AGDC (__GatherAGDCLinkCapabilities, ...). NVRMAGDC answers the link query
# (0x921) and the plane-scaler query (0x711) from the framebuffer's "NVRMTiming" property; the proxy never published it,
# so every query ended "NOT answered (why 0x31)" (no timing), no capabilities existed, and no transaction was ever sent.
# The shadow mirror of v6 (CPU reads of video memory: 8 MB in ~950 ms) now runs only when boot-arg nvfbpxms asks for it.
import sys
p = sys.argv[1]
s = open(p).read()

def rep(old, new, count=1):
    global s
    n = s.count(old)
    assert n == count, "target found %d times (want %d): %r" % (n, count, old[:90])
    s = s.replace(old, new)

# 1. NVRMTiming in proxyPrepare (same 13-word layout kapiInit publishes for a real head)
rep('''    publishStartupTiming();
    {   /* local v5: shadow scanout in video memory, so the accelerator gets a framebuffer resource for this head */''',
'''    publishStartupTiming();
    {   /* local v7: the panel's timing for NVRMAGDC (AGDC link 0x921 / plane scaler 0x711 answers for IOPresentment) */
        IODetailedTimingInformationV2 pt; nvrmProxyTiming(fPxW, fPxH, &pt);
        const UInt32 hss = pt.horizontalActive + pt.horizontalSyncOffset, hse = hss + pt.horizontalSyncPulseWidth;
        const UInt32 vss = pt.verticalActive + pt.verticalSyncOffset,   vse = vss + pt.verticalSyncPulseWidth;
        const UInt32 htot = pt.horizontalActive + pt.horizontalBlanking, vtot = pt.verticalActive + pt.verticalBlanking;
        const UInt64 tot = (UInt64)htot * vtot;
        UInt32 k5[13] = { 0x4b350001u, (UInt32)pt.pixelClock, pt.horizontalActive, hss, hse, htot, pt.verticalActive, vss, vse, vtot,
                          tot ? (UInt32)((pt.pixelClock * 1000ull) / tot) : 60000u, 1u, 1u };
        OSData *k5d = OSData::withBytes(k5, sizeof k5);
        if (k5d) { setProperty("NVRMTiming", k5d); k5d->release(); }
        FBLOG("proxy: NVRMTiming %s: %ux%u pclk %u htot %u vtot %u (%u mHz)", k5d ? "published" : "NOT published (no memory)",
              k5[2], k5[6], k5[1], htot, vtot, k5[10]);
    }
    {   /* local v5: shadow scanout in video memory, so the accelerator gets a framebuffer resource for this head */''')

# 2. the mirror only on request
rep('''            uint32_t pxms = 0; if (PE_parse_boot_argn("nvfbpxms", &pxms, sizeof pxms) && pxms >= 8 && pxms <= 10000) fPxMirrorMs = pxms;
            fPxMirror = nvrmfbCall(pxMirrorFire, this);''',
'''            uint32_t pxms = 0; const bool want = PE_parse_boot_argn("nvfbpxms", &pxms, sizeof pxms) && pxms >= 8 && pxms <= 10000;
            if (want) fPxMirrorMs = pxms;
            fPxMirror = want ? nvrmfbCall(pxMirrorFire, this) : nullptr;   /* local v7: diagnostic only, on request */''')
rep('''            FBLOG("proxy: shadow mirror %s every %u ms (first in 5 s)", fPxMirror ? "armed" : "ALLOCATE FAILED", fPxMirrorMs);''',
'''            if (want) FBLOG("proxy: shadow mirror %s every %u ms (first in 5 s)", fPxMirror ? "armed" : "ALLOCATE FAILED", fPxMirrorMs);''')

open(p, 'w').write(s)
print("patched: v7 (3 changes)")
