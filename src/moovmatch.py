"""Match a headless AVCC fragment to an orphan moov by its sequence of frame sizes (stsz). Gives the fragment's exact place in the original file."""

import sys
import struct
import datetime
from lib import *


def boxes(b, a, e):
    while a + 8 <= e:
        n, t = struct.unpack_from(">I4s", b, a)
        h = 8
        if n == 1:
            n = struct.unpack_from(">Q", b, a + 8)[0]
            h = 16
        if n == 0:
            n = e - a
        if n < h or a + n > e:
            return
        yield t, a + h, a + n
        a += n


def find(b, path, a=0, e=None):
    e = len(b) if e is None else e
    for t, x, y in boxes(b, a, e):
        if t == path[0]:
            if len(path) == 1:
                yield x, y
            else:
                yield from find(b, path[1:], x, y)


def parse_moov(b):
    """-> dict(date, tracks=[dict(kind,entry,sizes,offsets,fps)])"""
    x, _ = next(find(b, [b"moov", b"mvhd"]))
    v = b[x]
    ct = struct.unpack_from(">Q" if v else ">I", b, x + 4)[0]
    d = datetime.datetime(1904, 1, 1) + datetime.timedelta(seconds=ct) if ct else None
    tr = []
    for x, y in find(b, [b"moov", b"trak"]):
        g = lambda *p: next(find(b, list(p), x, y), None)
        s = (b"mdia", b"minf", b"stbl")
        h = g(b"mdia", b"hdlr")
        z = g(*s, b"stsz")
        c = g(*s, b"stco")
        c8 = g(*s, b"co64")
        sc = g(*s, b"stsc")
        sd = g(*s, b"stsd")
        md = g(b"mdia", b"mdhd")
        tt = g(*s, b"stts")
        if not (h and z and (c or c8) and sc):
            continue
        fx, n = struct.unpack_from(">II", b, z[0] + 4)
        sizes = [fx] * n if fx else list(struct.unpack_from(f">{n}I", b, z[0] + 12))
        q = c or c8
        k = struct.unpack_from(">I", b, q[0] + 4)[0]
        ch = struct.unpack_from(f">{k}{'I' if c else 'Q'}", b, q[0] + 8)
        m = struct.unpack_from(">I", b, sc[0] + 4)[0]
        S = [struct.unpack_from(">III", b, sc[0] + 8 + 12 * i) for i in range(m)]
        off = []
        i = 0
        j = 0
        for ci, o in enumerate(ch, 1):
            while j + 1 < m and S[j + 1][0] <= ci:
                j += 1
            for _ in range(S[j][1]):
                if i >= n:
                    break
                off.append(o)
                o += sizes[i]
                i += 1
        ts = struct.unpack_from(">I", b, md[0] + (20 if b[md[0]] else 12))[0]
        ds = 0
        pts = []
        clk = 0
        if tt:
            for i2 in range(struct.unpack_from(">I", b, tt[0] + 4)[0]):
                c2, d2 = struct.unpack_from(">II", b, tt[0] + 8 + 8 * i2)
                for _ in range(min(c2, n - len(pts))):
                    pts.append(clk / ts)
                    clk += d2
        dur = clk / ts if ts else 0
        tr.append(
            dict(
                kind=b[h[0] + 8 : h[0] + 12].decode(),
                entry=b[sd[0] + 12 : sd[0] + 16].decode("latin1") if sd else "",
                sizes=sizes[: len(off)],
                offsets=off,
                fps=len(pts) / dur if dur else 0,
                pts=pts + [dur],
                dur=dur,
            )
        )
    return dict(date=d, tracks=tr)


def au_sizes(m, N, hdrs, a=40, limit=10**9):
    """[(offset, size)] of whole pictures inside contiguous NAL chains"""
    out = []
    cur = None
    end = None
    for q, L in parse(m, N, hdrs, a):
        t = m[q + 4] & 31
        if end is not None and q != end:
            out.append(None)
            cur = None  # chain break: next chunk
        new = t in (6, 7, 8, 9) or (t in (1, 5) and m[q + 5] & 0x80 and (cur is None or cur[2]))
        if cur is None or (new and cur[2]):
            cur = [q, 0, False]
            out.append(cur)
        cur[1] += 4 + L
        cur[2] |= t in (1, 5)
        end = q + 4 + L
        if len(out) > limit:
            break
    return [(x[0], x[1]) if x else None for x in out]


class Index:
    K = 3

    def __init__(s):
        s.d = {}
        s.M = []

    def add(s, name, mv):
        for t in mv["tracks"]:
            if t["kind"] != "vide" or len(t["sizes"]) < 8:
                continue
            i = len(s.M)
            s.M.append((name, mv, t))
            z = t["sizes"]
            for j in range(len(z) - s.K + 1):
                s.d.setdefault(tuple(z[j : j + s.K]), []).append((i, j))

    def match(s, m, N, hdrs):
        """vote on (moov, file_offset - fragment_offset)"""
        A = [x for x in au_sizes(m, N, hdrs) if x]
        V = collections.Counter()  # frames stay consecutive across audio gaps
        for i in range(len(A) - s.K + 1):
            w = A[i : i + s.K]
            c = s.d.get(tuple(x[1] for x in w), ())
            if len(c) > 200:
                continue
            for mi, j in c:
                V[(mi, s.M[mi][2]["offsets"][j] - w[0][0])] += 1
        return V.most_common(12), len(A)
