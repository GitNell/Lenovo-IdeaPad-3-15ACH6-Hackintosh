#!/usr/bin/env python3
# NVRMFB v10 (on top of v9): panel brightness for the iGPU proxy, through the AMD display block's backlight PWM.
#
# On this laptop the panel is wired to the AMD iGPU, so neither NVKMS nor the NVIDIA eDP AUX can dim it. With no AMD
# driver loaded (NootedRed is off in the NVIDIA setup) the PWM the firmware programmed stays in DCN's panel control
# registers; amdgpu's dce_driver_set_backlight() changes the active duty cycle there (BL_PWM_CNTL) under the group lock.
# DCN 2.1 (Renoir/Cezanne): BL_PWM_CNTL/CNTL2/PERIOD_CNTL/GRP1_REG_LOCK = DMU seg2 0x34C0 + 0x2888..0x288B (dwords),
# i.e. MMIO byte offsets 0x17520..0x1752C in the register BAR (BAR5, 512 KB).
# The proxy now reports the panel as built in (it is) and publishes NVRMFB's own "backlight" handler with this backend,
# so AppleBacklightDisplay gives it the brightness keys and slider.
import sys
p = sys.argv[1]; s = open(p).read()

def rep(old, new, count=1):
    global s
    n = s.count(old)
    assert n == count, "target found %d times (want %d): %r" % (n, count, old[:90])
    s = s.replace(old, new)

# 1. handler: AMD PWM backend
rep('    bool fEdp = false; unsigned fEdpGpu = 0, fEdpDisplay = 0; EdpBacklightCaps fEdpCaps = {};   // DPCD brightness fallback, see publishBacklight\n',
    '    bool fEdp = false; unsigned fEdpGpu = 0, fEdpDisplay = 0; EdpBacklightCaps fEdpCaps = {};   // DPCD brightness fallback, see publishBacklight\n'
    '    volatile uint32_t *fAmd = nullptr;   /* local v10: AMD DCN register BAR (iGPU proxy panel) */\n')
rep('    void useEdpAux(unsigned gpu, unsigned display, const EdpBacklightCaps &caps) { fEdp = true; fEdpGpu = gpu; fEdpDisplay = display; fEdpCaps = caps; }\n',
    '    void useEdpAux(unsigned gpu, unsigned display, const EdpBacklightCaps &caps) { fEdp = true; fEdpGpu = gpu; fEdpDisplay = display; fEdpCaps = caps; }\n'
    '    void useAmdPwm(volatile uint32_t *regs) { fAmd = regs; }   /* local v10 */\n')

# 2. the AMD PWM write, before applyFire, and the branch in applyFire
rep('void NVRMBacklightHandler::applyFire(thread_call_param_t p, thread_call_param_t)\n',
'''/* local v10: amdgpu dce_driver_set_backlight() for DCN 2.1 (Renoir/Cezanne) */
enum { kAmdBlPwmCntl = 0x5D48, kAmdBlPwmPeriod = 0x5D4A, kAmdBlPwmLock = 0x5D4B };   /* dword index in the register BAR */
static bool nvrmAmdPwmGeometry(volatile uint32_t *r, uint32_t *period, uint32_t *bits)
{
    if (!r) return false;
    const uint32_t per = r[kAmdBlPwmPeriod];
    if (per == 0xFFFFFFFFu) return false;
    uint32_t bc = (per >> 16) & 0xF; if (!bc) bc = 16;
    const uint32_t pd = (per & 0xFFFF) & ((1u << bc) - 1);
    if (!pd) return false;
    *period = pd; *bits = bc; return true;
}
static unsigned nvrmAmdPwmPercent(volatile uint32_t *r)
{
    uint32_t pd = 0, bc = 0;
    if (!nvrmAmdPwmGeometry(r, &pd, &bc)) return 100;
    const uint32_t duty = r[kAmdBlPwmCntl] & 0xFFFF;
    const uint64_t pct = ((uint64_t)duty * 100 + pd / 2) / pd;
    return pct > 100 ? 100 : (unsigned)pct;
}
static IOReturn nvrmAmdPwmSet(volatile uint32_t *r, unsigned percent)
{
    uint32_t pd = 0, bc = 0;
    if (!nvrmAmdPwmGeometry(r, &pd, &bc)) return kIOReturnNotReady;
    if (percent < 2) percent = 2;            /* never a duty of 0: that is a dark panel, not a dim one */
    if (percent > 100) percent = 100;
    const uint32_t u16_16 = percent >= 100 ? 0xFFFFu : (uint32_t)(((uint64_t)percent * 0x10000u) / 100);
    const uint64_t adc = (uint64_t)u16_16 * pd;
    uint32_t b16 = (uint32_t)(adc >> bc) & 0xFFFF;
    b16 += (uint32_t)(adc >> (bc - 1)) & 0x1;
    r[kAmdBlPwmLock] = r[kAmdBlPwmLock] | 0x80000000u | 0x1u;    /* IGNORE_MASTER_LOCK_EN, GRP1_REG_LOCK */
    r[kAmdBlPwmCntl] = (r[kAmdBlPwmCntl] & ~0xFFFFu) | b16;       /* BL_ACTIVE_INT_FRAC_CNT */
    r[kAmdBlPwmLock] = r[kAmdBlPwmLock] & ~0x1u;                  /* unlock */
    for (unsigned i = 0; i < 200 && (r[kAmdBlPwmLock] & 0x100u); i++) IODelay(50);   /* UPDATE_PENDING, up to 10 ms */
    return kIOReturnSuccess;
}
void NVRMBacklightHandler::applyFire(thread_call_param_t p, thread_call_param_t)
''')
rep('    IOReturn r = me->fEdp ? nvrmEdpSet(me, me->fRM, percent) : me->fRM->callPlatformFunction(me->fFn, false, &percent, (void *)1, NULL, NULL);\n',
    '    IOReturn r = me->fAmd ? nvrmAmdPwmSet(me->fAmd, percent)   /* local v10 */\n'
    '               : me->fEdp ? nvrmEdpSet(me, me->fRM, percent) : me->fRM->callPlatformFunction(me->fFn, false, &percent, (void *)1, NULL, NULL);\n')

# 3. members of the framebuffer
rep('    void proxyPrepare();   /* local v4 */\n',
    '    void proxyPrepare();   /* local v4 */\n'
    '    IOMemoryMap *fAmdRegsMap = nullptr; void proxyBacklight();   /* local v10 */\n')

# 4. proxyBacklight: map the iGPU register BAR, report the panel built in, publish the handler
rep('bool NVRMNVDAFramebuffer::proxyMap()\n',
'''/* local v10: brightness for the proxied panel through the AMD iGPU's backlight PWM */
void NVRMNVDAFramebuffer::proxyBacklight()
{
    IOService *igpu = nullptr;
    if (OSDictionary *m = IOService::serviceMatching("IOPCIDevice")) {
        if (OSIterator *it = IOService::getMatchingServices(m)) {
            while (OSObject *o = it->getNextObject()) {
                IOService *d = OSDynamicCast(IOService, o);
                OSData *ven = d ? OSDynamicCast(OSData, d->getProperty("vendor-id")) : nullptr;
                OSData *cls = d ? OSDynamicCast(OSData, d->getProperty("class-code")) : nullptr;
                if (!ven || !cls || ven->getLength() < 2 || cls->getLength() < 3) continue;
                const uint8_t *vb = (const uint8_t *)ven->getBytesNoCopy(), *cb = (const uint8_t *)cls->getBytesNoCopy();
                if ((vb[0] | (vb[1] << 8)) == 0x1002 && cb[2] == 0x03) { igpu = d; igpu->retain(); break; }
            }
            it->release();
        }
        m->release();
    }
    if (!igpu) { FBLOG("proxy backlight: no AMD display-class PCI device -- no brightness control"); return; }
    IODeviceMemory *regs = nullptr;
    for (IOItemCount i = 0; i < igpu->getDeviceMemoryCount(); i++) {
        IODeviceMemory *dm = igpu->getDeviceMemoryWithIndex(i);
        if (dm && dm->getLength() == 0x80000) { regs = dm; break; }   /* the 512 KB register BAR (BAR5) */
    }
    if (regs) fAmdRegsMap = regs->map(kIOMapInhibitCache);
    igpu->release();
    if (!fAmdRegsMap) { FBLOG("proxy backlight: the iGPU register BAR is %s -- no brightness control", regs ? "not mappable" : "not found"); return; }
    volatile uint32_t *r = (volatile uint32_t *)fAmdRegsMap->getVirtualAddress();
    uint32_t pd = 0, bc = 0;
    const uint32_t cntl = r[kAmdBlPwmCntl], per = r[kAmdBlPwmPeriod], lk = r[kAmdBlPwmLock];
    FBLOG("proxy backlight: AMD BL_PWM_CNTL 0x%08x PERIOD_CNTL 0x%08x GRP1_REG_LOCK 0x%08x", cntl, per, lk);
    if (!(cntl & 0x80000000u) || !nvrmAmdPwmGeometry(r, &pd, &bc)) {
        FBLOG("proxy backlight: the PWM is not enabled or has no period -- no brightness control");
        fAmdRegsMap->release(); fAmdRegsMap = nullptr; return;
    }
    const unsigned level = nvrmAmdPwmPercent(r);
    IOService *rm = getProvider();
    while (rm && strcmp(rm->getMetaClass()->getClassName(), "NVRM") != 0) rm = rm->getProvider();
    if (!rm) { FBLOG("proxy backlight: no NVRM provider -- no brightness control"); return; }
    fBacklight = NVRMBacklightHandler::withRM(rm, level);
    if (!fBacklight) { FBLOG("proxy backlight: handler allocation failed"); return; }
    fBacklight->useAmdPwm(r);
    fBacklight->setName("backlight");
    if (!fBacklight->attach(this)) { OSSafeReleaseNULL(fBacklight); FBLOG("proxy backlight: handler attach failed"); return; }
    fBacklight->registerService(kIOServiceSynchronous);
    nvrmBacklightPublishGlobal(fBacklight);
    fInternal = true;   /* the proxied panel is the laptop's own: built-in connection, LCD sense -> AppleBacklightDisplay */
    FBLOG("proxy backlight: panel at %u%% (PWM period %u, %u bits) -- brightness keys and slider through the AMD PWM", level, pd, bc);
}
bool NVRMNVDAFramebuffer::proxyMap()
''')

# 5. call it from proxyPrepare (inside kapiInit, before super::start like publishBacklight for a real panel)
rep('''    FBLOG("proxy: EDID %u B (panel %ux%u mm), timing range, scaler info (no scaling) and startup timing published",''',
'''    proxyBacklight();   /* local v10 */
    FBLOG("proxy: EDID %u B (panel %ux%u mm), timing range, scaler info (no scaling) and startup timing published",''')

open(p, 'w').write(s)
print("patched NVRMFB: v10 (6 changes)")
