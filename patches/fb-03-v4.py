#!/usr/bin/env python3
# NVRMFB v4 (applied on top of v3): the iGPU panel proxy describes itself the way a normal NVIDIA head does, so that
# IOGraphics / CoreDisplay can build a mode list for it.
#   - the panel's EDID (AUO B156HAN02.1 on this laptop, used only when the proxied console is 1920x1080)
#   - IOFBTimingRange / IOFBScalerInfo / startup-timing (publishTimingCaps + a no-scaling scaler record)
#   - EDID detailed timings: validateDetailedTiming accepts timings whose raster is the panel's, setDetailedTimings
#     stores them, and they are listed, described and "set" (the proxy has one real mode, so a set only records it)
import sys
p = sys.argv[1]
edid = bytes.fromhex(open(sys.argv[2]).read().strip())
assert len(edid) == 128 and sum(edid) % 256 == 0
s = open(p).read()

def rep(old, new, count=1):
    global s
    n = s.count(old)
    assert n == count, "target found %d times (want %d): %r" % (n, count, old[:90])
    s = s.replace(old, new)

# 1. declaration
rep('    bool proxyFind();\n    bool proxyMap();\n',
    '    bool proxyFind();\n    bool proxyMap();\n    void proxyPrepare();   /* local v4 */\n')

# 2. helpers + proxyPrepare, before proxyMap's definition
edid_c = ', '.join('0x%02x' % x for x in edid)
rep('bool NVRMNVDAFramebuffer::proxyMap()\n',
'''/* local v4: the laptop panel's EDID (AUO B156HAN02.1, read from the AMD framebuffer on this machine) */
static const NvU8 kNvrmProxyPanelEdid[128] = { ''' + edid_c + ''' };
/* local v4: a timing the proxy can stand for: the panel's raster, no scaling, rotation, inset or border */
static bool nvrmProxyTimingFits(const IODetailedTimingInformationV2 *d, UInt32 w, UInt32 h)
{
    if (!d || !d->pixelClock || d->horizontalActive != w || d->verticalActive != h) return false;
    if ((d->horizontalScaled && d->horizontalScaled != w) || (d->verticalScaled && d->verticalScaled != h)) return false;
    if (d->scalerFlags & kIOScaleRotateFlags) return false;
    if (d->horizontalScaledInset || d->verticalScaledInset) return false;
    if (d->horizontalBorderLeft | d->horizontalBorderRight | d->verticalBorderTop | d->verticalBorderBottom) return false;
    const UInt64 tot = (UInt64)(d->horizontalActive + d->horizontalBlanking) * (d->verticalActive + d->verticalBlanking);
    const unsigned mhz = tot ? (unsigned)((d->pixelClock * 1000ull) / tot) : 0;   /* refresh in mHz */
    return mhz >= 40000 && mhz <= 75000;
}
void NVRMNVDAFramebuffer::proxyPrepare()
{
    if (fPxW == 1920 && fPxH == 1080) takeEdid(kNvrmProxyPanelEdid, sizeof kNvrmProxyPanelEdid);
    fScalerMaxW = fPxW; fScalerMaxH = fPxH; fRasterMaxW = fPxW;
    publishTimingCaps();
    {   /* the proxy cannot scale or rotate: one raster, the panel's */
        IODisplayScalerInformation si; nvu_zero(&si, sizeof si);
        si.maxHorizontalPixels = fPxW; si.maxVerticalPixels = fPxH;
        OSData *sd = OSData::withBytes(&si, sizeof si);
        if (sd) { setProperty(kIOFBScalerInfoKey, sd); sd->release(); }
        setProperty(kIOFBProbeOptionsKey, (unsigned long long)0, 32);
    }
    publishStartupTiming();
    FBLOG("proxy: EDID %u B (panel %ux%u mm), timing range, scaler info (no scaling) and startup timing published",
          (unsigned)fEdidSize, (unsigned)fEdidMmW, (unsigned)fEdidMmH);
}
bool NVRMNVDAFramebuffer::proxyMap()
''')

# 3. call proxyPrepare at both places that turn fb0 into the proxy
rep('fPxW, fPxH, fPxPitch);\n                return true;',
    'fPxW, fPxH, fPxPitch);\n                proxyPrepare();   /* local v4 */\n                return true;')
rep('fPxW, fPxH, fPxPitch);\n        return true;',
    'fPxW, fPxH, fPxPitch);\n        proxyPrepare();   /* local v4 */\n        return true;')

# 4. mode list
rep('        if (fProxy) return 1;\n',
    '        if (fProxy) return (fBootInDT ? 0 : 1) + fNDT;   /* local v4 */\n')
rep('        if (fProxy) { allDisplayModes[0] = kModeId; return kIOReturnSuccess; }\n',
    '        if (fProxy) {   /* local v4 */\n'
    '            if (!fBootInDT) allDisplayModes[k++] = kModeId;\n'
    '            for (unsigned i = 0; i < fNDT; i++) allDisplayModes[k++] = (IODisplayModeID)fDT[i].detailedTimingModeID;\n'
    '            return kIOReturnSuccess; }\n')
rep('    IOReturn getStartupDisplayMode(IODisplayModeID *mode, IOIndex *depth) override\n'
    '        { if (mode) *mode = kModeId; if (depth) *depth = 0; return kIOReturnSuccess; }\n',
    '    IOReturn getStartupDisplayMode(IODisplayModeID *mode, IOIndex *depth) override\n'
    '        { if (mode) *mode = fProxy ? fCurId : kModeId; if (depth) *depth = 0; return kIOReturnSuccess; }   /* local v4: proxy */\n')

# 5. mode information
rep('''    if (fProxy) {
        if (mode != kModeId) return kIOReturnBadArgument;
        nvu_zero(info, sizeof *info);
        IODetailedTimingInformationV2 pt; nvrmProxyTiming(fPxW, fPxH, &pt);   /* local v3 */
        const UInt64 ptot = (UInt64)(pt.horizontalActive + pt.horizontalBlanking) * (pt.verticalActive + pt.verticalBlanking);
        info->nominalWidth = fPxW; info->nominalHeight = fPxH; info->maxDepthIndex = 0;
        info->refreshRate = ptot ? (UInt32)((pt.pixelClock << 16) / ptot) : (60u << 16);
        info->flags = kDisplayModeValidFlag | kDisplayModeSafeFlag | kDisplayModeDefaultFlag
                    | kDisplayModeAcceleratorBackedFlag | kDisplayModeNativeFlag;
        return kIOReturnSuccess;
    }''',
'''    if (fProxy) {   /* local v3/v4: the boot mode or one of the EDID timings stored by setDetailedTimings */
        const int di = mode == kModeId ? -1 : dtIndex(mode);
        if (mode != kModeId && di < 0) return kIOReturnBadArgument;
        nvu_zero(info, sizeof *info);
        IODetailedTimingInformationV2 pt; if (di >= 0) pt = fDT[di]; else nvrmProxyTiming(fPxW, fPxH, &pt);
        const UInt64 ptot = (UInt64)(pt.horizontalActive + pt.horizontalBlanking) * (pt.verticalActive + pt.verticalBlanking);
        info->nominalWidth = fPxW; info->nominalHeight = fPxH; info->maxDepthIndex = 0;
        info->refreshRate = ptot ? (UInt32)((pt.pixelClock << 16) / ptot) : (60u << 16);
        info->flags = kDisplayModeValidFlag | kDisplayModeSafeFlag | kDisplayModeAcceleratorBackedFlag | kDisplayModeNativeFlag
                    | (mode == fCurId ? kDisplayModeDefaultFlag : 0);
        info->imageWidth = fEdidMmW; info->imageHeight = fEdidMmH;
        return kIOReturnSuccess;
    }''')

# 6. timing information
rep('''        if (mode != kModeId) return kIOReturnUnsupportedMode;
        nvu_zero(info, sizeof *info);
        info->appleTimingID = kIOTimingIDInvalid;
        IODetailedTimingInformationV2 &d = info->detailedInfo.v2;
        nvrmProxyTiming(fPxW, fPxH, &d);
        d.detailedTimingModeID = (UInt32)kModeId;''',
'''        const int di = mode == kModeId ? -1 : dtIndex(mode);   /* local v4 */
        if (mode != kModeId && di < 0) return kIOReturnUnsupportedMode;
        nvu_zero(info, sizeof *info);
        info->appleTimingID = kIOTimingIDInvalid;
        IODetailedTimingInformationV2 &d = info->detailedInfo.v2;
        if (di >= 0) d = fDT[di]; else { nvrmProxyTiming(fPxW, fPxH, &d); d.detailedTimingModeID = (UInt32)kModeId; }''')

# 7. pixel information
rep('''        if (mode != kModeId) return kIOReturnUnsupportedMode;
        nvu_zero(pi, sizeof *pi);''',
'''        if (mode != kModeId && dtIndex(mode) < 0) return kIOReturnUnsupportedMode;   /* local v4 */
        nvu_zero(pi, sizeof *pi);''')

# 8. set mode: one real raster, so a set only records which ID macOS chose
rep('    if (fProxy) return (mode == kModeId && depth == 0) ? kIOReturnSuccess : kIOReturnUnsupportedMode;\n',
    '    if (fProxy) {   /* local v4 */\n'
    '        if (depth != 0 || (mode != kModeId && dtIndex(mode) < 0)) return kIOReturnUnsupportedMode;\n'
    '        fCurId = mode; return kIOReturnSuccess;\n'
    '    }\n')

# 9. validate EDID timings
rep('''    if (!description) return kIOReturnBadArgument;
    if (fProxy) return kIOReturnUnsupportedMode;
''',
'''    if (!description) return kIOReturnBadArgument;
    if (fProxy) {   /* local v4: accept the timings whose raster is the panel's */
        const IODetailedTimingInformationV2 *pd = nullptr;
        if (descripSize == sizeof(IOFBDisplayModeDescription))
            pd = &((IOFBDisplayModeDescription *)description)->timingInfo.detailedInfo.v2;
        else if (descripSize == sizeof(IODetailedTimingInformationV2))
            pd = (const IODetailedTimingInformationV2 *)description;
        const bool ok = nvrmProxyTimingFits(pd, fPxW, fPxH);
        FBLOGV("proxy validateDetailedTiming %ux%u scaled %ux%u pclk %llu -> %s", pd ? pd->horizontalActive : 0, pd ? pd->verticalActive : 0,
               pd ? pd->horizontalScaled : 0, pd ? pd->verticalScaled : 0, pd ? (unsigned long long)pd->pixelClock : 0ull, ok ? "ok" : "refused");
        return ok ? kIOReturnSuccess : kIOReturnUnsupportedMode;
    }
''')

# 10. store EDID timings
rep('''    if (fProxy) return kIOReturnSuccess;
    if (!array) {
        fNDT = 0; fBootInDT = false;''',
'''    if (fProxy) {   /* local v4: keep the timings that fit the panel; the one nearest 60 Hz becomes the current mode */
        unsigned n = 0, offered = array ? array->getCount() : 0; int best = -1; unsigned bestErr = ~0u;
        for (unsigned i = 0; i < offered && n < kMaxMacTimings; i++) {
            OSData *data = OSDynamicCast(OSData, array->getObject(i));
            if (!data || data->getLength() < sizeof(IODetailedTimingInformationV2)) continue;
            IODetailedTimingInformationV2 t; nvu_copy(&t, data->getBytesNoCopy(), sizeof t);
            if (!nvrmProxyTimingFits(&t, fPxW, fPxH)) continue;
            const UInt64 tot = (UInt64)(t.horizontalActive + t.horizontalBlanking) * (t.verticalActive + t.verticalBlanking);
            const unsigned mhz = tot ? (unsigned)((t.pixelClock * 1000ull) / tot) : 0;
            const unsigned err = mhz > 60000 ? mhz - 60000 : 60000 - mhz;
            if (err < bestErr) { bestErr = err; best = (int)n; }
            fDT[n++] = t;
        }
        fNDT = n; fNewIdOnce = 0;
        if (array) setProperty(kIOFBDetailedTimingsKey, array); else removeProperty(kIOFBDetailedTimingsKey);
        fBootInDT = n > 0;
        if (!n) fCurId = kModeId;
        else if (dtIndex(fCurId) < 0) fCurId = (IODisplayModeID)fDT[best >= 0 ? best : 0].detailedTimingModeID;
        FBLOG("proxy setDetailedTimings: %u of %u timing(s) fit the panel %ux%u; current 0x%x", n, offered, fPxW, fPxH, (unsigned)fCurId);
        for (unsigned i = 0; i < n && i < 8; i++)
            FBLOG("  proxy dt 0x%x %ux%u pclk %llu", fDT[i].detailedTimingModeID, fDT[i].horizontalActive, fDT[i].verticalActive,
                  (unsigned long long)fDT[i].pixelClock);
        publishStartupTiming();
        return kIOReturnSuccess;
    }
    if (!array) {
        fNDT = 0; fBootInDT = false;''')

open(p, 'w').write(s)
print("patched: v4 (10 changes)")
