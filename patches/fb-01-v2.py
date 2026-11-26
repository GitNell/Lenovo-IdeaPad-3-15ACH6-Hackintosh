#!/usr/bin/env python3
# NVRMFB v2: AMD iGPU accepted by the proxy; proxy also when NVKMS lists no displays at all
import sys
p=sys.argv[1]; s=open(p).read()
a='if ((vb[0] | (vb[1] << 8)) == 0x8086 && cb[2] == 0x03) { intel = 1; break; }'
a2='if ((((vb[0] | (vb[1] << 8)) == 0x8086) || ((vb[0] | (vb[1] << 8)) == 0x1002)) && cb[2] == 0x03) { intel = 1; break; }   /* local: AMD iGPU proxy */'
b='if (!fKms->getDisplays(fDev, &n, NULL) || n == 0) { FBLOG("getDisplays: none"); return false; }'
b2=('if (!fKms->getDisplays(fDev, &n, NULL) || n == 0) { FBLOG("getDisplays: none");\n'
    '            /* local: a GPU with no display outputs at all (NVKMS lists 0 heads, 0 connectors) still gets the iGPU proxy on fb0 */\n'
    '            if (fIndex == 0 && proxyFind()) {\n'
    '                gNDpy = 0; if (gNDpyBoot < 0) gNDpyBoot = 0; gBootHead = -1;\n'
    '                fProxy = true; fCurId = kModeId; fBootConsole = true;\n'
    '                FBLOG("fb0: this GPU lists no displays at all; PROXY for the integrated GPU\'s panel %ux%u pitch %u: the NVIDIA GPU "\n'
    '                      "renders and frames are copied to the panel\'s framebuffer", fPxW, fPxH, fPxPitch);\n'
    '                return true;\n'
    '            }\n'
    '            return false; }')
assert s.count(a)==1, "patch 1 target not found exactly once"
assert s.count(b)==1, "patch 2 target not found exactly once"
s=s.replace(a,a2).replace(b,b2); open(p,'w').write(s); print("patched: 2 changes")
