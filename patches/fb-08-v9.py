#!/usr/bin/env python3
# NVRMFB v9 (on top of v8): with nvfbigpu=1 the iGPU's IOFramebuffer match category is held, so IONDRVFramebuffer does not
# publish the same panel a second time (test 9: a phantom 1920x1080 display at x=1920, "Unable to find display pipe").
# Without nvfbigpu (the AMD/NootedRed setup) probe() declines and the iGPU's own framebuffer driver matches as before.
import sys
p = sys.argv[1]; s = open(p).read()
old = 'OSDefineMetaClassAndStructors(NVRMFBClaim, IOService)\n'
new = old + '''
/* local v9: hold the iGPU's framebuffer category while fb0 is the panel proxy (boot-arg nvfbigpu=1 only) */
class NVRMFBIgpuClaim : public IOService
{
    OSDeclareDefaultStructors(NVRMFBIgpuClaim)
public:
    IOService *probe(IOService *provider, SInt32 *score) override
    {
        uint32_t on = 0;
        if (!PE_parse_boot_argn("nvfbigpu", &on, sizeof on) || !on) return nullptr;
        if (nvrm_driver_off()) return nullptr;
        return IOService::probe(provider, score);
    }
    bool start(IOService *provider) override
    {
        if (!IOService::start(provider)) return false;
        IOLog("NVRMFB: NVRMFBIgpuClaim holds the IOFramebuffer match category on %s (nvfbigpu=1) - IONDRVFramebuffer blocked\\n",
              provider ? provider->getName() : "?");
        return true;
    }
};
OSDefineMetaClassAndStructors(NVRMFBIgpuClaim, IOService)
'''
assert s.count(old) == 1; s = s.replace(old, new); open(p, 'w').write(s); print("patched NVRMFB: v9 (1 change)")
