import sys
p=sys.argv[1]; s=open(p).read()
# (3) proxy mode: real panel timing, so WindowServer accepts the mode (was: no detailed timing -> 0 Hz, WS chose mode 0)
a=('    if (!info) return kIOReturnUnsupportedMode;\n'
   '    const bool swapped = (fTransform & kIOScaleSwapAxes) != 0;\n')
a2=a+('    if (fProxy) {   /* local v3: describe the iGPU panel with a real detailed timing */\n'
   '        if (mode != kModeId) return kIOReturnUnsupportedMode;\n'
   '        nvu_zero(info, sizeof *info);\n'
   '        info->appleTimingID = kIOTimingIDInvalid;\n'
   '        IODetailedTimingInformationV2 &d = info->detailedInfo.v2;\n'
   '        nvrmProxyTiming(fPxW, fPxH, &d);\n'
   '        d.detailedTimingModeID = (UInt32)kModeId;\n'
   '        info->flags = kIODetailedTimingValid;\n'
   '        FBLOGV("proxy getTimingInfoForDisplayMode(%d) -> %ux%u pclk %llu", (int)mode, fPxW, fPxH, (unsigned long long)d.pixelClock);\n'
   '        return kIOReturnSuccess;\n'
   '    }\n')
# (4) proxy mode info: accelerator-backed + native, refresh from the timing
b=('        if (mode != kModeId) return kIOReturnBadArgument;\n'
   '        nvu_zero(info, sizeof *info);\n'
   '        info->nominalWidth = fPxW; info->nominalHeight = fPxH; info->refreshRate = 60u << 16; info->maxDepthIndex = 0;\n'
   '        info->flags = kDisplayModeValidFlag | kDisplayModeSafeFlag | kDisplayModeDefaultFlag;\n')
b2=('        if (mode != kModeId) return kIOReturnBadArgument;\n'
   '        nvu_zero(info, sizeof *info);\n'
   '        IODetailedTimingInformationV2 pt; nvrmProxyTiming(fPxW, fPxH, &pt);   /* local v3 */\n'
   '        const UInt64 ptot = (UInt64)(pt.horizontalActive + pt.horizontalBlanking) * (pt.verticalActive + pt.verticalBlanking);\n'
   '        info->nominalWidth = fPxW; info->nominalHeight = fPxH; info->maxDepthIndex = 0;\n'
   '        info->refreshRate = ptot ? (UInt32)((pt.pixelClock << 16) / ptot) : (60u << 16);\n'
   '        info->flags = kDisplayModeValidFlag | kDisplayModeSafeFlag | kDisplayModeDefaultFlag\n'
   '                    | kDisplayModeAcceleratorBackedFlag | kDisplayModeNativeFlag;\n')
# helper, placed right after the kModeId constant
c='static const IODisplayModeID kModeId = 1;\n'
c2=c+('/* local v3: detailed timing for the iGPU panel proxy. 1920x1080 is this laptop\'s panel as the AMD driver reports it\n'
  '   (166.01 MHz, 2120x1304 total); any other size gets reduced blanking at 60 Hz. */\n'
  'static void nvrmProxyTiming(UInt32 w, UInt32 h, IODetailedTimingInformationV2 *d)\n'
  '{\n'
  '    for (unsigned i = 0; i < sizeof *d; i++) ((volatile unsigned char *)d)[i] = 0;\n'
  '    UInt32 hb = 160, hso = 48, hsw = 32, vb = 31, vso = 3, vsw = 6;\n'
  '    if (w == 1920 && h == 1080) { hb = 200; hso = 108; hsw = 48; vb = 224; vso = 10; vsw = 10; }\n'
  '    d->horizontalActive = w; d->horizontalBlanking = hb; d->horizontalSyncOffset = hso; d->horizontalSyncPulseWidth = hsw;\n'
  '    d->verticalActive = h; d->verticalBlanking = vb; d->verticalSyncOffset = vso; d->verticalSyncPulseWidth = vsw;\n'
  '    const UInt64 pc = (w == 1920 && h == 1080) ? 166010000ull : (UInt64)(w + hb) * (h + vb) * 60ull;\n'
  '    d->pixelClock = d->minPixelClock = d->maxPixelClock = pc;\n'
  '    d->horizontalSyncConfig = 1; d->verticalSyncConfig = 1;\n'
  '}\n')
for t,n in ((a,'a'),(b,'b'),(c,'c')):
    assert s.count(t)==1, "target %s found %d times" % (n, s.count(t))
s=s.replace(c,c2).replace(a,a2).replace(b,b2)
open(p,'w').write(s); print("patched: 2 more changes (v3)")
