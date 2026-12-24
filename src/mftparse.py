"""Decode carved MFT records of video files: name, size, dates, extents."""

import csv
import sys
import struct
import datetime
import collections

csv.field_size_limit(10**9)
VID = (".mp4", ".mov", ".avi", ".mkv", ".webm", ".flv", ".m4v", ".ts", ".wmv")


def dt(x):
    try:
        return datetime.datetime(1601, 1, 1) + datetime.timedelta(microseconds=x // 10)
    except Exception:
        return None


def rec(b):
    if b[:4] != b"FILE":
        return None
    b = bytearray(b)
    uo, un = struct.unpack_from("<HH", b, 4)
    torn = False
    if uo + 2 * un <= 1024 and un == 3:
        for i in (1, 2):
            if b[i * 512 - 2 : i * 512] == b[uo : uo + 2]:
                b[i * 512 - 2 : i * 512] = b[uo + 2 * i : uo + 2 * i + 2]
            else:
                torn = True
    fl = struct.unpack_from("<H", b, 22)[0]
    no = struct.unpack_from("<I", b, 44)[0]
    base = struct.unpack_from("<Q", b, 32)[0] & (1 << 48) - 1
    o = struct.unpack_from("<H", b, 20)[0]
    names = []
    runs = []
    size = None
    mt = None
    res = False
    while o + 24 < 1024:
        t, l = struct.unpack_from("<II", b, o)
        if t == 0xFFFFFFFF or l < 24 or o + l > 1024:
            break
        nr = b[o + 8]
        nl = b[o + 9]
        if not nr:
            co = struct.unpack_from("<H", b, o + 20)[0] + o
            if t == 0x10:
                mt = dt(struct.unpack_from("<Q", b, co + 8)[0])
            if t == 0x30:
                k = b[co + 64]
                names.append(
                    (
                        struct.unpack_from("<Q", b, co)[0] & (1 << 48) - 1,
                        bytes(b[co + 66 : co + 66 + 2 * k]).decode("utf-16-le", "replace"),
                        b[co + 65],
                    )
                )
            if t == 0x80 and nl == 0:
                res = True
        elif t == 0x80 and nl == 0:
            vcn0 = struct.unpack_from("<Q", b, o + 16)[0]
            if vcn0 == 0:
                size = struct.unpack_from("<Q", b, o + 48)[0]
            p = o + struct.unpack_from("<H", b, o + 32)[0]
            lcn = 0
            while p < o + l and b[p]:
                h = b[p]
                a, c = h & 15, h >> 4
                p += 1
                n = int.from_bytes(b[p : p + a], "little")
                p += a
                if c:
                    lcn += int.from_bytes(b[p : p + c], "little", signed=True)
                    p += c
                    runs.append((lcn, n))
                else:
                    runs.append((None, n))
        o += l
    return dict(
        no=no, flags=fl, base=base, names=names, size=size, runs=runs, mtime=mt, resident=res, torn=torn
    )


def load(p):
    H = collections.defaultdict(list)
    with open(p, encoding="utf-8", errors="replace", newline="") as f:
        for r in csv.reader(l.replace("\0", "") for l in f):
            if len(r) == 4:
                H[r[0]].append((int(r[1]), int(r[2]), r[3]))
    return H
