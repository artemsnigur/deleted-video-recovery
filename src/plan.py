"""Combine moovs + matches -> per original video: known extents and coverage. -> plan.json"""

import json
import glob
from moovmatch import *

MV = {}
for f in glob.glob("moov/*.moov"):
    try:
        b = open(f, "rb").read()
        m = parse_moov(b)
        v = next((t for t in m["tracks"] if t["kind"] == "vide" and len(t["sizes"]) > 8), None)
        if v:
            MV[os.path.abspath(f)] = (m, v)
    except Exception:
        pass
key = lambda v: (len(v["sizes"]), tuple(v["sizes"][:40]), v["sizes"][-1])
C = {}
for f, (m, v) in MV.items():
    C.setdefault(key(v), f)
R = {}
for f in glob.glob("match_*.json"):
    R.update(json.load(open(f)))
P = collections.defaultdict(list)
K = {}


def canon(p):
    if p in MV:
        return C[key(MV[p][1])]
    if p not in K:
        fh = open(p, "rb")
        m = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        mb = next(m[x - 8 : y] for t, x, y in boxes(m, 0, len(m)) if t == b"moov")
        mv = parse_moov(mb)
        v = next(t for t in mv["tracks"] if t["kind"] == "vide")
        MV[p] = (mv, v)
        K[p] = C.setdefault(key(v), p)
    return K[p]


for p, r in R.items():
    for h in r["hits"]:
        if h[2] >= 8 or h[2] >= 0.5 * r["n"]:
            P[canon(h[0])].append((p, h[1], h[2], r["n"]))
if __name__ == "__main__":
    json.dump(P, open("plan.json", "w"), ensure_ascii=False, indent=0)
    ok_done = {os.path.basename(p) for p in R}
    orphan = [f for f in set(C.values()) if "/moov/" in f]
    big = [f for f in orphan if MV[f][1]["offsets"][-1] > 30 << 20]
    print(
        "distinct videos known by moov:",
        len(C),
        "| orphan-only",
        len(orphan),
        "| orphan >30 MB:",
        len(big),
        "of them matched:",
        sum(f in P for f in big),
    )
    print("fragments/files placed:", len({x[0] for v in P.values() for x in v}), "of", len(R))
    for f in sorted(set(big) | {f for f in P if "/moov/" in f}, key=lambda f: str(MV[f][0]["date"])):
        m, v = MV[f]
        parts = P.get(f, [])
        sz = v["offsets"][-1]
        cov = []
        for p, d, _, _ in parts:
            cov.append((max(0, d + 40), min(sz, d + os.path.getsize(p))))
        cov.sort()
        tot = 0
        e = 0
        for a, b in cov:
            a = max(a, e)
            tot += max(0, b - a)
            e = max(e, b)
        print(
            f"{str(m['date'])[:16]} {v['dur']:5.0f}s {sz >> 20:5}MB {v['entry']} parts={len(parts):2} cover~{tot / max(sz, 1):4.0%} {os.path.basename(f)}"
        )
