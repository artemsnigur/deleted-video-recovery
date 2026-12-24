"""Look at raw bytes before a Matroska cluster: is there a header, which codec and muxer. usage: peek.py LETTER OFFSET..."""

import sys
import rawscan as R

v = R.Vol(sys.argv[1])
R.BLOCK = 1 << 20
for a in map(int, sys.argv[2:]):
    h = v.read(max(0, a - (1 << 20)), 1 << 20)
    i = h.rfind(b"\x1aE\xdf\xa3")
    w = v.read(a, 64)
    c = [
        x.decode() for x in (b"V_VP8", b"V_VP9", b"V_MPEG4/ISO/AVC", b"V_MPEGH/ISO/HEVC", b"V_AV1") if x in h
    ]
    import re

    print(
        a,
        "EBML header %d KB before" % ((len(h) - i) >> 10) if i >= 0 else "no header",
        c,
        set(re.findall(rb"(?:Lavf|OBS|libwebm|Chrome|mkvmerge)[\w. -]{0,14}", h[-300000:])),
    )
