r"""Copy verified extents of each video from D:/E: (read-only) to WORK\pulled\<moov>.bin + .json (list of [file_off, length] in order)."""

import sys
import json
import os
import shutil
import rawscan as R
from moovmatch import *

OUT = os.path.join(WORK, "pulled", "")
V = {}
L = [json.loads(l) for l in open("extents.jsonl")]
guard(*{e[2] for r in L for e in r["ex"]})
jobs = []
for r in L:
    if not r["ex"]:
        continue
    mv = parse_moov(open("moov/" + r["moov"], "rb").read())
    t = next(t for t in mv["tracks"] if t["kind"] == "vide")
    S, O = t["sizes"], t["offsets"]
    n = len(S)
    end = max(x["offsets"][-1] + x["sizes"][-1] for x in mv["tracks"] if x["sizes"])
    rg = []
    for a, b, X, d in sorted(r["ex"]):
        lo = O[a] if a else min(x["offsets"][0] for x in mv["tracks"] if x["sizes"])
        hi = O[b] if b < n else end  # keep the audio chunks in between
        if hi - O[b - 1] - S[b - 1] > 4 << 20:
            hi = O[b - 1] + S[b - 1]
        if O[a] - lo > 4 << 20:
            lo = O[a]
        if rg and rg[-1][2:] == [X, d] and lo - rg[-1][1] < 1 << 20:
            rg[-1][1] = hi
        else:
            rg.append([lo, hi, X, d])
    jobs.append((min(x[0] + x[3] for x in rg), r["moov"], rg))
tot = sum(b - a for _, _, g in jobs for a, b, _, _ in g)
print("videos", len(jobs), "to copy %.1f GB" % (tot / 2**30), flush=True)
if len(sys.argv) > 1:
    sys.exit()
for _, name, rg in sorted(jobs):
    p = OUT + name[:-5]
    if os.path.exists(p + ".json"):
        continue
    if shutil.disk_usage(WORK).free < 9 << 30:
        print("LOW SPACE, stopped before", name)
        break
    with open(p + ".bin", "wb") as o:
        for a, b, X, d in rg:
            v = V.setdefault(X, R.Vol(X))
            q = a
            while q < b:
                k = min(8 << 20, b - q)
                o.write(v.read(q + d, k))
                q += k
    json.dump([[a, b - a] for a, b, _, _ in rg], open(p + ".json", "w"))
print("copied", len([f for f in os.listdir(OUT) if f.endswith(".json")]))
