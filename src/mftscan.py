r"""Read-only NTFS MFT scan for deleted video files. Opens \\.\X: raw for READING only; writes nothing to the scanned volume.
usage: mftscan.py [--all] X [X ...]   (--all: every file type over 100 KB, not only video)  -> prints CSV rows to stdout:
drive,record,intact_pct,size_mb,modified,path
intact_pct = share of the file's clusters that are currently NOT allocated to any other file (likely still holding the video)."""

import sys
import struct
import datetime
import os

sys.stdout.reconfigure(encoding="utf-8")
VIDEO = {".mp4", ".mov", ".avi", ".mkv", ".m4v", ".webm", ".wmv", ".flv", ".ts", ".mts", ".3gp"}
ALL = "--all" in sys.argv


def runs(b, off):
    """Decode NTFS data runs -> list of (lcn or None, length)."""
    out, lcn = [], 0
    while off < len(b) and b[off]:
        h = b[off]
        ln_sz, of_sz = h & 0xF, h >> 4
        off += 1
        length = int.from_bytes(b[off : off + ln_sz], "little")
        off += ln_sz
        if of_sz:
            delta = int.from_bytes(b[off : off + of_sz], "little", signed=True)
            off += of_sz
            lcn += delta
            out.append((lcn, length))
        else:
            out.append((None, length))  # sparse
    return out


def fixup(rec, sec):
    usa_off, usa_n = struct.unpack_from("<HH", rec, 4)
    rec = bytearray(rec)
    usn = rec[usa_off : usa_off + 2]
    for i in range(1, usa_n):
        p = i * sec - 2
        if p + 2 > len(rec):
            break
        if rec[p : p + 2] != usn:
            return None
        rec[p : p + 2] = rec[usa_off + 2 * i : usa_off + 2 * i + 2]
    return bytes(rec)


def parse(rec):
    """-> dict(flags, names[(parent, name, ns)], data(size, runs) or None, mtime)"""
    if rec[:4] != b"FILE":
        return None
    flags = struct.unpack_from("<H", rec, 0x16)[0]
    off = struct.unpack_from("<H", rec, 0x14)[0]
    base = struct.unpack_from("<Q", rec, 0x20)[0] & 0xFFFFFFFFFFFF
    d = dict(flags=flags, names=[], data=None, mtime=None, base=base)
    while off + 16 < len(rec):
        t, ln = struct.unpack_from("<II", rec, off)
        if t == 0xFFFFFFFF or ln == 0 or off + ln > len(rec):
            break
        nonres = rec[off + 8]
        name_len = rec[off + 9]
        if not nonres:
            vlen, voff = struct.unpack_from("<IH", rec, off + 16)
            v = rec[off + voff : off + voff + vlen]
            if t == 0x10 and len(v) >= 16:
                d["mtime"] = struct.unpack_from("<Q", v, 8)[0]
            elif t == 0x30 and len(v) >= 66:
                parent = struct.unpack_from("<Q", v, 0)[0] & 0xFFFFFFFFFFFF
                nl, ns = v[64], v[65]
                d["names"].append((parent, v[66 : 66 + 2 * nl].decode("utf-16-le", "replace"), ns))
            elif t == 0x80 and name_len == 0:
                d["data"] = (vlen, [])  # resident (tiny) data
        else:
            if t == 0x80 and name_len == 0:
                start_vcn = struct.unpack_from("<Q", rec, off + 16)[0]
                roff = struct.unpack_from("<H", rec, off + 32)[0]
                size = struct.unpack_from("<Q", rec, off + 48)[0]
                r = runs(rec[off : off + ln], roff)
                if start_vcn == 0:
                    d["data"] = (size, r)
                elif d["data"]:
                    d["data"] = (d["data"][0], d["data"][1] + r)
        off += ln
    return d


def ft(x):
    try:
        return (datetime.datetime(1601, 1, 1) + datetime.timedelta(microseconds=x / 10)).strftime("%Y-%m-%d")
    except Exception:
        return ""


def scan(letter):
    f = open(r"\\.\%s:" % letter, "rb", buffering=0)
    bs = f.read(512)
    if bs[3:11] != b"NTFS    ":
        print(f"# {letter}: not NTFS", file=sys.stderr)
        return
    sec = struct.unpack_from("<H", bs, 0x0B)[0]
    spc = bs[0x0D]
    cl = sec * spc
    mft_lcn = struct.unpack_from("<Q", bs, 0x30)[0]
    c = struct.unpack_from("<b", bs, 0x40)[0]
    rsz = cl * c if c > 0 else 1 << -c

    def read(pos, n):
        a = pos // sec * sec
        e = -(-(pos + n) // sec) * sec
        f.seek(a)
        return f.read(e - a)[pos - a : pos - a + n]

    def read_runs(rs, size):
        out = bytearray()
        for lcn, length in rs:
            if lcn is None:
                out += bytes(length * cl)
            else:
                pos, left = lcn * cl, length * cl
                while left:
                    k = min(left, 64 << 20)
                    out += read(pos, k)
                    pos += k
                    left -= k
            if len(out) >= size:
                break
        return bytes(out[:size])

    m0 = parse(fixup(read(mft_lcn * cl, rsz), sec))
    mft_size, mft_runs = m0["data"]
    bm = parse(fixup(read(mft_lcn * cl + 6 * rsz, rsz), sec))
    bitmap = read_runs(bm["data"][1], bm["data"][0])
    nrec = mft_size // rsz
    print(f"# {letter}: cluster {cl}, record {rsz}, records {nrec}, mft {mft_size >> 20} MB", file=sys.stderr)

    def alloc(lcn):
        return (bitmap[lcn >> 3] >> (lcn & 7)) & 1 if (lcn >> 3) < len(bitmap) else 1

    dirs = {}  # record -> (parent, name)
    cand = []
    rec_no = 0
    for lcn, length in mft_runs:
        pos, left = lcn * cl, length * cl
        while left and rec_no < nrec:
            k = min(left, 32 << 20)
            chunk = read(pos, k)
            pos += k
            left -= k
            for i in range(0, len(chunk) - rsz + 1, rsz):
                raw = chunk[i : i + rsz]
                if raw[:4] == b"FILE":
                    fx = fixup(raw, sec)
                    d = parse(fx) if fx else None
                    if d and d["names"] and d["base"] == 0:
                        nm = sorted(d["names"], key=lambda x: x[2] == 2)[0]  # prefer non-DOS name
                        if d["flags"] & 0x02:
                            dirs[rec_no] = (nm[0], nm[1], bool(d["flags"] & 1))
                        elif not d["flags"] & 0x01:
                            ext = os.path.splitext(nm[1])[1].lower()
                            if (
                                (ALL or ext in VIDEO)
                                and d["data"]
                                and d["data"][0] > (100 << 10 if ALL else 1 << 20)
                            ):
                                cand.append((rec_no, nm[0], nm[1], d["data"], d["mtime"]))
                rec_no += 1

    def path(p, depth=0):
        if p == 5 or depth > 40:
            return letter + ":"
        if p not in dirs:
            return letter + ":\\?"
        par, nm, live = dirs[p]
        return path(par, depth + 1) + "\\" + nm + ("" if live else "[deleted dir]")

    for rec_no, par, name, (size, rs), mt in cand:
        total = free = 0
        for lcn, length in rs:
            if lcn is None:
                continue
            step = max(1, length // 64)  # sample clusters of each run
            for x in range(lcn, lcn + length, step):
                total += 1
                free += 1 - alloc(x)
        pct = round(100 * free / total) if total else 0
        print(f'{letter},{rec_no},{pct},{size / 2**20:.0f},{ft(mt) if mt else ""},"{path(par)}\\{name}"')
    f.close()


for L in [a for a in sys.argv[1:] if a != "--all"]:
    try:
        scan(L.upper())
    except Exception as e:
        print(f"# {L}: error {e!r}", file=sys.stderr)
