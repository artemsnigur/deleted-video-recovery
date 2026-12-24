"""Frame-level integrity of 'intact' clips: does every sample listed in moov really hold H.264 NALs? -> audit_ok.json"""

import sys
import json
from moovmatch import *


def one(p):
    try:
        fh = open(p, "rb")
        m = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        N = len(m)
        mv = None
        for ty, x, y in boxes(m, 0, N):
            if ty == b"moov":
                mv = parse_moov(m[x - 8 : y])
        if not mv:
            return p, None
        t = next((t for t in mv["tracks"] if t["kind"] == "vide" and t["entry"] in ("avc1", "avc3")), None)
        if not t:
            return p, None
        ok = []
        for o, z in zip(t["offsets"], t["sizes"]):
            q, e, g = o, o + z, o + z <= N and z > 4
            while g and q < e:
                if q + 5 > e:
                    g = False
                    break
                L = struct.unpack_from(">I", m, q)[0]
                if (
                    L < 1
                    or q + 4 + L > e
                    or m[q + 4] & 0x80
                    or (m[q + 4] & 31) not in OK | {31, 30, 10, 11, 14}
                ):
                    g = False
                    break
                q += 4 + L
            ok.append(g)
        bad = []
        for i, g in enumerate(ok):
            if not g:
                if bad and bad[-1][1] == i:
                    bad[-1][1] = i + 1
                else:
                    bad.append([i, i + 1])
        return p, dict(
            date=str(mv["date"]),
            n=len(ok),
            good=sum(ok),
            fps=t["fps"],
            size=N,
            bad=[(a, b, t["offsets"][a], t["offsets"][b - 1] + t["sizes"][b - 1]) for a, b in bad],
        )
    except Exception as e:
        return p, dict(err=repr(e))


if __name__ == "__main__":
    fs = intact_files()
    with ThreadPoolExecutor(6) as ex:
        R = dict(ex.map(one, fs))
    json.dump(R, open("audit_ok.json", "w"), ensure_ascii=False, indent=0)
    good = [p for p, r in R.items() if r and r.get("n") and r["good"] == r["n"]]
    br = [(p, r) for p, r in R.items() if r and r.get("n") and r["good"] < r["n"]]
    print(
        "fully intact",
        len(good),
        "| damaged inside",
        len(br),
        "| not checkable",
        sum(1 for r in R.values() if not r or "err" in r),
    )
    for p, r in sorted(br, key=lambda x: -x[1]["size"]):
        print(
            f"{r['good'] / r['n']:6.1%} good of {r['n'] / max(r['fps'], 1):5.0f}s {r['size'] >> 20:5} MB  {r['date'][:16]} holes={len(r['bad'])}  {'/'.join(p.split('/')[-2:])}"
        )
