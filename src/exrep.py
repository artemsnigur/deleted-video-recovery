"""Summary of extents.jsonl: how much of every located video is still on disk."""

import json
import os
import config

L = [json.loads(l) for l in open("extents.jsonl")]
print("done", len(L), "of", len(json.load(open("cand.json"))))
h = 0
for r in sorted(L, key=lambda r: -r["mb"]):
    h += r["good"] / r["n"] * r["dur"]
    if r["mb"] >= 25:
        print(
            r["date"][:16],
            f"{r['dur']:4.0f}s {r['mb']:5}MB  {r['good'] / r['n']:4.0%}  extents {len(r['ex'])}",
            r["moov"],
        )
print("total recoverable %.0f min; complete files %d" % (h / 60, sum(r["good"] >= r["n"] - 2 for r in L)))
