"""Rebuild an original clip from its orphan moov + located fragments. Lossless, keeps audio and date.
assemble(moov_bytes, [(path, file_off - path_off)], out_prefix) -> list of (out, seconds)"""

import tempfile
import shutil
from moovmatch import *


def valid(m, o, z, N):
    q, e = o, o + z
    if e > N or z < 5:
        return False
    while q < e:
        if q + 5 > e:
            return False
        L = struct.unpack_from(">I", m, q)[0]
        if L < 1 or q + 4 + L > e or m[q + 4] & 0x80 or (m[q + 4] & 31) not in OK:
            return False
        q += 4 + L
    return True


def assemble(mb, parts, out, tmp=None):
    mv = parse_moov(mb)
    T = mv["tracks"]
    end = max(t["offsets"][-1] + t["sizes"][-1] for t in T if t["sizes"])
    mn = min(t["offsets"][0] for t in T if t["sizes"])
    if mn < 40:
        return []
    v = next(t for t in T if t["kind"] == "vide")
    W = tempfile.mkdtemp(dir=tmp)
    p = W + "/full.mp4"
    o = open(p, "wb")
    o.truncate(end)
    o.write(
        struct.pack(">I4s4sI8s", 24, b"ftyp", b"mp42", 0, b"isommp42")
        + struct.pack(">I4sQ", 1, b"mdat", end - 24)
    )
    for f, d in parts:
        with open(f, "rb") as s:
            s.seek(40)
            pos = d + 40
            if pos < 40:
                s.seek(40 - pos, 1)
                pos = 40
            o.seek(pos)
            while (b := s.read(8 << 20)) and pos < end:
                b = b[: end - pos]
                o.write(b)
                pos += len(b)
    o.seek(end)
    o.write(mb)
    o.close()
    f = open(p, "rb")
    m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
    ok = [valid(m, a, z, end) for a, z in zip(v["offsets"], v["sizes"])]
    x = next(find(mb, [b"moov", b"trak", b"mdia", b"minf", b"stbl", b"stss"]), None)
    key = (
        set(struct.unpack_from(f">{struct.unpack_from('>I', mb, x[0] + 4)[0]}I", mb, x[0] + 8)) if x else {1}
    )
    segs = []
    i = 0
    n = len(ok)
    while i < n:
        if ok[i] and i + 1 in key:
            j = i
            while j < n and ok[j]:
                j += 1
            if v["pts"][j] - v["pts"][i] >= 1:
                segs.append((i, j))
            i = j
        else:
            i += 1
    res = []
    stamp = mv["date"].strftime("%Y-%m-%d %H-%M-%S") if mv["date"] else "nodate"
    for k, (a, b) in enumerate(segs):
        s, e = v["pts"][a], v["pts"][b]
        g = f"{out}/{stamp} [{int(s) // 60}m{int(s) % 60:02d}s-{int(e) // 60}m{int(e) % 60:02d}s of {int(v['dur']) // 60}m{int(v['dur']) % 60:02d}s].mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-ss",
                f"{s + 0.002:.3f}",
                "-i",
                p,
                "-t",
                f"{e - s:.3f}",
                "-map",
                "0:v:0",
                "-map",
                "0:a?",
                "-c",
                "copy",
                "-movflags",
                "+faststart",
            ]
            + (["-metadata", "creation_time=" + mv["date"].isoformat() + "Z"] if mv["date"] else [])
            + [g],
            stderr=subprocess.DEVNULL,
        )
        res.append((g, e - s))
    shutil.rmtree(W)
    return res, sum(ok), n
