#!/usr/bin/env python3
# NVAccel local v11 (on top of v10): no more 100 ms screen freezes.
#
# nvSurfWaitReady waited up to 100 ms for the GPU to finish a composite before a swap/copy. Every wait that ran out was a
# 100 ms freeze of the whole screen (10 in 35 minutes with an Electron app open; max wait 100.4 ms). A frame the GPU has
# not finished within ~one refresh is now shown late instead: swaps/copies wait at most gSurfSwapWaitMs (default 20 ms,
# boot-arg nvaccelswapms=N, sysctl debug.nvaccel_surface_gpu_swap_wait_ms); a copied frame that is still not ready keeps
# the previous picture on the panel (nvAccelSurfCopyReady), exactly as before a timeout.
# CPU reads of a surface (page-off) still wait the full 100 ms (their pixels must be complete), but now WITHOUT holding
# the accelerator lock by default (upstream's unlocked page-off wait, off by default there), so other apps' RM calls no
# longer queue behind them. -nvpolocked restores the locked wait.
import sys
p = sys.argv[1]; s = open(p).read()

def rep(old, new, count=1):
    global s
    n = s.count(old)
    assert n == count, "target found %d times (want %d): %r" % (n, count, old[:90])
    s = s.replace(old, new)

# 1. tunable swap wait + forward declaration of the explicit-timeout variant
rep('static const unsigned kSurfGpuWaitMs = 100;   // a GPU that has not finished a composite in 100 ms is hung; flip anyway\n',
    'static const unsigned kSurfGpuWaitMs = 100;   // a GPU that has not finished a composite in 100 ms is hung; flip anyway\n'
    'static int gSurfSwapWaitMs = 20;              /* local v11: swaps/copies wait at most this long (nvaccelswapms) */\n'
    'SYSCTL_INT(_debug, OID_AUTO, nvaccel_surface_gpu_swap_wait_ms, CTLFLAG_RW | CTLFLAG_LOCKED, &gSurfSwapWaitMs, 0, "local v11: longest wait for a composite before a swap or copy, ms (page-offs keep 100)");\n')
rep('static bool nvSurfWaitReady(unsigned int id);\n',
    'static bool nvSurfWaitReady(unsigned int id);\nstatic bool nvSurfWaitReadyMs(unsigned int id, unsigned ms);   /* local v11 */\n')

# 2. the wait takes its limit as a parameter; the old name uses the swap limit
rep('static bool nvSurfWaitReady(unsigned int id)\n{\n    IOLock *l = gSurfPendLock;\n    if (!l || !id || !gSurfGpuOn) return true;   // switched off: marks left from before never hold a swap\n    uint64_t start = mach_absolute_time(), deadline = 0;\n    clock_interval_to_deadline(kSurfGpuWaitMs, kMillisecondScale, &deadline);\n',
    'static bool nvSurfWaitReady(unsigned int id)\n{\n    unsigned ms = gSurfSwapWaitMs > 0 && gSurfSwapWaitMs <= (int)kSurfGpuWaitMs ? (unsigned)gSurfSwapWaitMs : kSurfGpuWaitMs;\n    return nvSurfWaitReadyMs(id, ms);\n}\n'
    'static bool nvSurfWaitReadyMs(unsigned int id, unsigned ms)\n{\n    IOLock *l = gSurfPendLock;\n    if (!l || !id || !gSurfGpuOn) return true;   // switched off: marks left from before never hold a swap\n    uint64_t start = mach_absolute_time(), deadline = 0;\n    clock_interval_to_deadline(ms, kMillisecondScale, &deadline);\n')

# 3. page-offs (CPU reads) keep the full 100 ms
rep('            nvSurfWaitReady(sid);\n            nvFamLock(a, false);\n',
    '            nvSurfWaitReadyMs(sid, kSurfGpuWaitMs);\n            nvFamLock(a, false);\n')
rep('            if (gPoUnlocked && a && nvSurfIsPending(sid)) OSAddAtomic64(1, &gCntPoNotOwner);\n            nvSurfWaitReady(sid);\n',
    '            if (gPoUnlocked && a && nvSurfIsPending(sid)) OSAddAtomic64(1, &gCntPoNotOwner);\n            nvSurfWaitReadyMs(sid, kSurfGpuWaitMs);\n')

# 4. unlocked page-off wait on by default
rep('static int gPoUnlocked = 0;\n', 'static int gPoUnlocked = 1;   /* local v11: on by default (-nvpolocked = upstream behaviour) */\n')

# 5. register the sysctl, read the boot-args
rep('    sysctl_register_oid(&sysctl__debug_nvaccel_pageoff_unlocked_wait); sysctl_register_oid(&sysctl__debug_nvaccel_pageoff_unlocked_waits);\n',
    '    sysctl_register_oid(&sysctl__debug_nvaccel_pageoff_unlocked_wait); sysctl_register_oid(&sysctl__debug_nvaccel_pageoff_unlocked_waits);\n'
    '    sysctl_register_oid(&sysctl__debug_nvaccel_surface_gpu_swap_wait_ms);   /* local v11 */\n'
    '    { uint32_t v = 0; if (PE_parse_boot_argn("nvaccelswapms", &v, sizeof v) && v >= 1 && v <= 100) gSurfSwapWaitMs = (int)v;\n'
    '      int x = 0; if (PE_parse_boot_argn("-nvpolocked", &x, sizeof x)) gPoUnlocked = 0; }\n')

open(p, 'w').write(s)
print("accel-04-v11 applied")
