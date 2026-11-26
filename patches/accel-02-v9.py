#!/usr/bin/env python3
# NVAccel local v9 (on top of v8): the copy worker moves an 8-bit BGRA frame with memcpy instead of a volatile 32-bit
# store per pixel. Measured on v8: ~4 ms per 1920x1080 frame, 24% of one core at 60 fps; the kernel's memcpy uses
# rep movsb (whole cache lines into the panel's write-combined mapping). Other formats keep nv_iop_convert_row.
import sys
p = sys.argv[1]; s = open(p).read()
old = '''    volatile unsigned int *d = (volatile unsigned int *)q.kva;
    for (unsigned y = 0; y < h; y++)
        (void)nv_iop_convert_row(d + (unsigned long)y * dpr, src + (unsigned long)y * spr, w, fmt, dst30);
'''
new = '''    volatile unsigned int *d = (volatile unsigned int *)q.kva;
    if (fmt == NV_IOP_FMT_BGRA && !dst30) {   /* local v9: same layout -- block copies */
        if (spr == dpr) memcpy((void *)d, (const void *)src, (size_t)h * spr * 4);
        else for (unsigned y = 0; y < h; y++) memcpy((void *)(d + (unsigned long)y * dpr), (const void *)(src + (unsigned long)y * spr), (size_t)w * 4);
    } else
    for (unsigned y = 0; y < h; y++)
        (void)nv_iop_convert_row(d + (unsigned long)y * dpr, src + (unsigned long)y * spr, w, fmt, dst30);
'''
assert s.count(old) == 1, "copy loop anchor"
s = s.replace(old, new); open(p, 'w').write(s); print("patched NVAccel: v9 (1 change)")
