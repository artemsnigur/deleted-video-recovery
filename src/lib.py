"""Shared helpers: SPS/PPS library from every intact clip, strict AVCC parser for headless fragments."""

import os
import re
import struct
import subprocess
import mmap
import collections
from concurrent.futures import ThreadPoolExecutor
from config import *

IN = os.path.join(WORK, "carved", "")
OK = {1, 5, 6, 7, 8, 9, 12}


def intact_files():
    out = []
    for d in [os.path.join(WORK, "refs")] + INTACT:
        for r, _, fs in os.walk(d):
            out += [
                os.path.join(r, f)
                for f in sorted(fs)
                if f.lower().endswith((".mp4", ".mov")) and not f.startswith(".")
            ]
    return out


def ps_of(p):
    try:
        b = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "quiet",
                "-i",
                p,
                "-map",
                "0:v:0",
                "-c",
                "copy",
                "-bsf:v",
                "h264_mp4toannexb",
                "-frames:v",
                "1",
                "-f",
                "h264",
                "-",
            ],
            capture_output=True,
            timeout=15,
        ).stdout
    except Exception:
        return None
    n = [x for x in re.split(b"\0\0\0\1|\0\0\1", b)[1:] if x and (x[0] & 31) in (7, 8)]
    return b"".join(b"\0\0\0\1" + x for x in n[:4]) or None


def library():
    srcs = intact_files()
    with ThreadPoolExecutor(8) as ex:
        P = list(ex.map(ps_of, srcs))
    d = {}
    for s, p in zip(srcs, P):
        if p and p not in d:
            d[p] = s
    return d


def nal(m, q, N, hdrs=None):
    if q + 6 > N:
        return 0
    L = struct.unpack_from(">I", m, q)[0]
    h = m[q + 4]
    t = h & 31
    if not 2 <= L < (4 << 20) or h & 0x80 or t not in OK or q + 4 + L > N:
        return 0
    if hdrs is not None and h not in hdrs:
        return 0
    if t == 5 and not h & 0x60:
        return 0
    if t in (7, 8) and L > 256:
        return 0
    if t == 9 and L != 2:
        return 0
    return L


def chain(m, q, N, hdrs, k=4):
    for _ in range(k):
        L = nal(m, q, N, hdrs)
        if not L:
            return False
        q += 4 + L
        if q >= N:
            return True
    return True


def headers(m, N):
    """dominant NAL header bytes, measured on chains only"""
    c = collections.Counter()
    q = 40
    seen = 0
    while q < min(N, 48 << 20) and seen < 3000:
        if chain(m, q, N, None):
            while True:
                L = nal(m, q, N)
                if not L:
                    break
                c[m[q + 4]] += 1
                seen += 1
                q += 4 + L
        else:
            q += 1
    tot = sum(c.values()) or 1
    return {h for h, n in c.items() if n / tot >= 0.02 or ((h & 31) in (5, 7, 8) and h & 0x60 and n >= 1)}, c


def parse(m, N, hdrs, a=40, b=None, resync=2 << 20):
    """yield (offset,length) of video NALs in [a,b)"""
    if not hdrs:
        return
    q = a
    b = b or N
    rx = re.compile(
        b"(?=\\x00[\\x00-\\x3f][\\x00-\\xff]{2}[" + b"".join(b"\\x%02x" % h for h in sorted(hdrs)) + b"])",
        re.S,
    )
    while q < b:
        L = nal(m, q, N, hdrs)
        if L:
            yield q, L
            q += 4 + L
            continue
        lim = min(b, q + resync)
        q2 = lim
        for c in rx.finditer(m, q + 1, min(N, lim + 5)):
            if c.start() >= lim:
                break
            if chain(m, c.start(), N, hdrs):
                q2 = c.start()
                break
        q = q2
