"""Assemble pulled videos: sparse original + moov -> lossless cuts with audio, date and original name. usage: finish.py SHARD OF"""

import json
import datetime
import glob
from assemble import *

N = [(k[0], datetime.datetime(*map(int, k[1:]))) for k in json.load(open("names.json"))]


def title(d, dur):
    if not d or d.year < 2000:
        return None
    c = (
        [((d + datetime.timedelta(hours=h) - n).total_seconds(), g, n) for g, n in N for h in (1, 2, 3)]
        if dur > 20
        else []
    )
    c = [
        x for x in c if -2 <= x[0] <= 130
    ]  # NVIDIA stamps the name first, finishes the file a few seconds later
    if c:
        _, g, n = min(c)
        return f"{g} {n:%Y-%m-%d %H-%M-%S}"
    return f"{d:%Y-%m-%d %H-%M-%S}"


def one(j):
    b = os.path.basename(j)[:-5]
    mb = open(f"moov/{b}.moov", "rb").read()
    mv = parse_moov(mb)
    T = [t for t in mv["tracks"] if t["sizes"]]
    v = next(t for t in T if t["kind"] == "vide")
    end = max(t["offsets"][-1] + t["sizes"][-1] for t in T)
    mn = min(t["offsets"][0] for t in T)
    out = VIDEOS + "/joined"
    W = tempfile.mkdtemp(dir=WORK)
    p = W + "/full.mp4"
    o = open(p, "wb")
    o.truncate(max(end, mn))
    front = mn >= len(mb) + 24
    if front:
        o.write(struct.pack(">I4s4sI8s", 24, b"ftyp", b"mp42", 0, b"isommp42") + mb)
        gap = mn - 24 - len(mb)
        o.seek(mn - 16 if gap >= 24 else mn - 8)
    if front:
        gap = mn - 24 - len(mb)
        if gap >= 24:
            o.seek(24 + len(mb))
            o.write(struct.pack(">I4s", gap - 16, b"free"))
            o.seek(mn - 16)
            o.write(struct.pack(">I4sQ", 1, b"mdat", end - mn + 16))
        elif gap >= 8:
            o.seek(24 + len(mb))
            o.write(struct.pack(">I4s", end - 24 - len(mb), b"mdat"))
        else:
            shutil.rmtree(W)
            return b, None, "layout"
    elif mn >= 40:
        o.write(
            struct.pack(">I4s4sI8s", 24, b"ftyp", b"mp42", 0, b"isommp42")
            + struct.pack(">I4sQ", 1, b"mdat", end - 24)
        )
    elif mn >= 32:
        o.write(
            struct.pack(">I4s4sI8s", 24, b"ftyp", b"mp42", 0, b"isommp42")
            + struct.pack(">I4s", end - 24, b"mdat")
        )
    else:
        o.write(struct.pack(">I4s4sI", 16, b"ftyp", b"mp42", 0) + struct.pack(">I4s", end - 16, b"mdat"))
    with open(f"pulled/{b}.bin", "rb") as s:
        for a, l in json.load(open(j)):
            o.seek(a)
            while l:
                c = s.read(min(l, 8 << 20))
                o.write(c)
                l -= len(c)
    if not front:
        o.seek(end)
        o.write(mb)
    o.close()
    f = open(p, "rb")
    m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
    ap = v["entry"][:2] == "ap"
    ok = [
        (m[a + 4 : a + 8] == b"icpf") if ap else valid(m, a, z, end) for a, z in zip(v["offsets"], v["sizes"])
    ]
    n = len(ok)
    x = next(find(mb, [b"moov", b"trak", b"mdia", b"minf", b"stbl", b"stss"]), None)
    key = (
        set(struct.unpack_from(f">{struct.unpack_from('>I', mb, x[0] + 4)[0]}I", mb, x[0] + 8)) if x else None
    )
    nm = title(mv["date"], v["dur"]) or f"nodate {b}"
    ex = ".mov" if ap else ".mp4"
    ms = lambda t: f"{int(t) // 60}m{int(t) % 60:02d}s"
    meta = (
        ["-metadata", "creation_time=" + mv["date"].isoformat() + "Z"]
        if mv["date"] and mv["date"].year > 2000
        else []
    )
    res = []
    if sum(ok) >= n - 1:
        g = f"{out}/{nm} [FULL {ms(v['dur'])}]{ex}"
        g = g if not os.path.exists(g) else g[:-4] + f" {b}{ex}"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "quiet",
                "-y",
                "-i",
                p,
                "-map",
                "0:v:0",
                "-map",
                "0:a?",
                "-c",
                "copy",
                "-movflags",
                "+faststart",
            ]
            + meta
            + [g]
        )
        res.append((g, v["dur"]))
    else:
        i = 0
        while i < n:
            if ok[i] and (key is None or i + 1 in key):
                k = i
                while k < n and ok[k]:
                    k += 1
                s, e = v["pts"][i], v["pts"][k]
                if e - s >= 1:
                    g = f"{out}/{nm} [part {ms(s)}-{ms(e)} of {ms(v['dur'])}]{ex}"
                    subprocess.run(
                        [
                            "ffmpeg",
                            "-v",
                            "quiet",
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
                        + meta
                        + [g]
                    )
                    res.append((g, e - s))
                i = k
            else:
                i += 1
    if mv["date"] and mv["date"].year > 2000:
        ts = mv["date"].replace(tzinfo=datetime.timezone.utc).timestamp()
        [os.utime(g, (ts, ts)) for g, _ in res if os.path.exists(g)]
    shutil.rmtree(W)
    return b, res, f"{sum(ok)}/{n}"


if __name__ == "__main__":
    os.makedirs(VIDEOS + "/joined", exist_ok=True)
    sh, of = int(sys.argv[1]), int(sys.argv[2])
    J = sorted(glob.glob("pulled/*.json"), key=lambda j: -os.path.getsize(j[:-4] + "bin"))[sh::of]
    R = []
    for j in J:
        try:
            R.append(one(j))
        except Exception as e:
            R.append((os.path.basename(j)[:-5], None, repr(e)))
    json.dump(R, open(f"finish_{sh}.json", "w"), ensure_ascii=False, indent=0)
    print(sh, len(J), "clips", sum(len(r[1] or []) for r in R), "errors", [r for r in R if r[1] is None][:4])
