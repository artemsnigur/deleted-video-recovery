import json
import glob
import os
from moovmatch import *

MV = {}
for f in glob.glob("moov/*.moov"):
    try:
        MV[f] = parse_moov(open(f, "rb").read())
    except Exception:
        pass
U = {}
for f, m in MV.items():
    v = next(
        (
            t
            for t in m["tracks"]
            if t["kind"] == "vide" and t["entry"][:3] in ("avc", "hvc", "hev") and len(t["sizes"]) > 30
        ),
        None,
    )
    if v:
        U.setdefault((len(v["sizes"]), tuple(v["sizes"][:50])), []).append((f, m, v))
print(
    "moov saved",
    len(glob.glob("moov/*.moov")),
    "| parsed",
    len(MV),
    "| distinct real videos",
    len(U),
    "| codecs",
    collections.Counter(x[0][2]["entry"] for x in U.values()),
)
L = sorted(
    (
        (
            str(x[0][1]["date"])[:16],
            len(x[0][2]["sizes"]) / max(x[0][2]["fps"], 1),
            (max(x[0][2]["offsets"])) / 2**20,
            len(x),
        )
        for x in U.values()
    )
)
big = [l for l in L if l[2] > 50]
print(
    "over 50 MB:",
    len(big),
    "total %.1f h, %.0f GB" % (sum(l[1] for l in big) / 3600, sum(l[2] for l in big) / 1024),
)
[print("  %s  %5.0f s %6.0f MB copies=%d" % l) for l in big]
R = {}
for f in glob.glob("match_*.json"):
    R.update(json.load(open(f)))
g = collections.defaultdict(list)
for p, r in R.items():
    for h in r["hits"][:1]:
        if "/moov/" in h[0] and h[2] >= 5:
            g[h[0]].append((h[1], h[2], r["n"], os.path.basename(p)))
print("orphan moovs that now own fragments:", len(g))
for k, v in g.items():
    m = parse_moov(open(k, "rb").read())
    print(m["date"], os.path.basename(k), [(f[:34], a, f"{b}/{n}") for a, b, n, f in sorted(v)])
