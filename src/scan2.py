r"""Second-pass raw scanner, READ-ONLY on the scanned volume. Finds what PhotoRec and rawscan.py could not see:
 moov  orphan MP4 indexes (frame-size tables + recording date) -> saved to WORK\moov, used to re-join fragments
 hevc  headless H.265 chains | avi  headless AVI chunk chains | mkv  Matroska clusters | ftyp  MP4 headers
 mft   old MFT records of video files (name, size, extents)    | name  UTF-16 "*.mp4/.avi/.mov/.mkv" strings (USN, INDX)
usage: scan2.py LETTER [max_seconds] [start_fraction]"""

import sys
import os
import re
import struct
import time
import csv
import bisect
import collections
import ctypes
from multiprocessing import Pool
from config import *

OUT = WORK
BLK = 16 << 20
OV = 4096
HEVC = re.compile(rb"\x00[\x00-\x3f][\x00-\xff]{2}[\x02\x26\x28\x2a\x46\x4e\x40]\x01", re.S)
AVI = re.compile(rb"0[01](?:dc|db|wb)")
NAME = re.compile(
    rb"(?:[\x20-\x7e\x00-\xff][\x00\x04]){4,120}\.\x00(?:m\x00p\x004|a\x00v\x00i|m\x00o\x00v|m\x00k\x00v)\x00",
    re.S,
)


def low():
    try:
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
    except Exception:
        pass


def hv(b, p):
    if p + 6 > len(b):
        return 0
    L = struct.unpack_from(">I", b, p)[0]
    t = b[p + 4] >> 1
    return (
        L
        if 3 <= L < 4 << 20
        and b[p + 5] == 1
        and not b[p + 4] & 0x81
        and (t <= 9 or 16 <= t <= 21 or 32 <= t <= 40)
        else 0
    )


def av(b, p):
    if p + 8 > len(b) or not AVI.match(b, p):
        return 0
    L = struct.unpack_from("<I", b, p + 4)[0]
    return 8 + L + (L & 1) if L < 8 << 20 else 0


def walk(b, rx, fn, add, minb, kind, base, out, end):
    pos = 0
    for m in rx.finditer(b):
        p = m.start()
        if p < pos:
            continue
        q = p
        n = 0
        big = 0
        while True:
            L = fn(b, q)
            if not L:
                break
            big += L > 1500
            q += L + add
            n += 1
        if n >= 5 and big >= 2 and q - p >= minb:
            out.append((kind, base + p, q - p, str(n)))
            pos = q


def work(a):
    base, b, end = a
    out = []
    if b.count(0) == len(b):
        return base, end, out
    p = -1
    while (p := b.find(b"moov", p + 1)) >= 0 and p < end:
        if p >= 4 and b[p + 8 : p + 12] == b"mvhd":
            n = struct.unpack_from(">I", b, p - 4)[0]
            if 100 < n < 64 << 20:
                out.append(("moov", base + p - 4, n, ""))
    p = -1
    while (p := b.find(b"ftyp", p + 1)) >= 0 and p < end:
        if p >= 4 and b[p - 4 : p - 1] == b"\0\0\0" and 12 <= b[p - 1] <= 64:
            out.append(("ftyp", base + p - 4, 0, b[p + 4 : p + 8].decode("latin1")))
    p = -1
    while (p := b.find(b"\x1f\x43\xb6\x75", p + 1)) >= 0 and p < end:
        if b"\xe7" in b[p + 5 : p + 14]:
            out.append(("mkv", base + p, 0, ""))
    p = -1
    while (p := b.find(b"FILE0\0", p + 1)) >= 0 and p < end:
        if (base + p) % 1024 == 0:
            out.append(("mft", base + p, 1024, b[p : p + 1024].hex()))
    p = -1
    for ext in (b".\0m\0p\x004\0", b".\0a\0v\0i\0", b".\0m\0o\0v\0", b".\0m\0k\0v\0"):
        p = -1
        while (p := b.find(ext, p + 1)) >= 0 and p < end:
            s = p
            while s >= 2 and p - s < 400 and b[s - 1] in (0, 4) and (b[s - 2] >= 32 or b[s - 1] == 4):
                s -= 2
            if p - s >= 4:
                out.append(("name", base + s, p - s, (b[s : p + len(ext)]).decode("utf-16-le", "replace")))
    walk(b, HEVC, hv, 4, 200_000, "hevc", base, out, end)
    walk(b, AVI, av, 0, 200_000, "avi", base, out, end)
    return base, end, out


if __name__ == "__main__":
    import rawscan as R

    low()
    X = sys.argv[1].upper()
    maxs = float(sys.argv[2]) if len(sys.argv) > 2 else 1e9
    frac = float(sys.argv[3]) if len(sys.argv) > 3 else 0
    guard(X)
    R.MIN_RUN = 1
    v = R.Vol(X)
    fr = R.free_runs(v)
    starts = [a for a, _ in fr]
    free = lambda o: (i := bisect.bisect_right(starts, o) - 1) >= 0 and fr[i][1] > o
    rng = []
    for a, b in fr:
        if rng and a - rng[-1][1] < 4 << 20:
            rng[-1][1] = b
        else:
            rng.append([a, b])
    tot = sum(b - a for a, b in rng)
    st = f"{OUT}\\state_{X}.txt"
    test = maxs < 1e8
    res = int(open(st).read()) if os.path.exists(st) and not test else 0
    if frac:
        res = rng[0][0] + int((v.size) * frac)
    f = open(rf"\\.\{X}:", "rb", buffering=0)
    f2 = open(rf"\\.\{X}:", "rb", buffering=0)
    name = f"{OUT}\\hits\\hits_{X}{'_test' if test else ''}.csv"
    o = open(name, "w" if test or not res else "a", newline="", encoding="utf-8")
    w = csv.writer(o)
    cnt = collections.Counter()
    t0 = time.time()
    done = read = 0
    q = collections.deque()
    lastp = 0

    def take(r):
        global lastp
        base, end, hits = r.get()
        for k, off, n, info in hits:
            if off >= base + end:
                continue
            fl = free(off)
            cnt[k + ("" if fl else "_alloc")] += 1
            if k in ("hevc", "avi"):
                cnt[k + "_MB"] += n / 2**20
            if not fl and k in ("moov", "ftyp", "mkv", "name"):
                continue
            if k == "moov":
                a = off // 4096 * 4096
                f2.seek(a)
                d = f2.read((off - a + n + 4095) // 4096 * 4096)[off - a : off - a + n]
                open(f"{OUT}\\moov\\{X}_{off}.moov", "wb").write(d)
            w.writerow([k, off, n, info])
        if time.time() - lastp > 20:
            lastp = time.time()
            o.flush()
            el = lastp - t0
            open(f"{OUT}\\progress_{X}.txt", "w").write(
                f"{X} {done / tot:.1%} of {tot / 2**30:.0f} GB, {read / 2**20 / el:.0f} MB/s, {el / 60:.0f} min, ETA {(tot - done) / max(read / el, 1) / 60:.0f} min, {dict((k, round(c)) for k, c in cnt.items())}\n"
            )
            if not test:
                open(st, "w").write(str(base))

    with Pool(3, initializer=low) as pool:
        for a, b in rng:
            if b <= res:
                done += b - a
                continue
            p = max(a, res // 4096 * 4096)
            done += p - a
            while p < b:
                f.seek(p)
                n = min(BLK, b - p)
                try:
                    d = f.read(min(n + OV, (v.size - p) // 512 * 512))
                except OSError:
                    d = b"\0" * 512
                q.append(pool.apply_async(work, ((p, d, n),)))
                p += n
                done += n
                read += n
                if len(q) > 8:
                    take(q.popleft())
                if time.time() - t0 > maxs or os.path.exists(OUT + r"\STOP"):
                    break
            if time.time() - t0 > maxs or os.path.exists(OUT + r"\STOP"):
                break
        else:
            if not test:
                open(f"{OUT}\\DONE_{X}", "w").write("ok")
        while q:
            take(q.popleft())
    o.close()
    el = time.time() - t0
    print(
        f"{X}: {len(fr)} free runs, to read {tot / 2**30:.0f} GB; read {read / 2**30:.1f} GB in {el:.0f}s = {read / 2**20 / el:.0f} MB/s",
        {k: round(c) for k, c in cnt.items()},
    )
