"""Collect original clip names (NVIDIA '<Game> YYYY.MM.DD - HH.MM.SS.NN.DVR.mp4') from carved strings and old MFT records -> names.json; match to moov dates."""

import json
import datetime
import glob
import config
from mftparse import *

rx = __import__("re").compile(
    r"([A-Z][\w\-:\' ]{2,40}?) (20\d\d)\.(\d\d)\.(\d\d) - (\d\d)\.(\d\d)\.(\d\d)\.(\d+)\.DVR\.mp4"
)
N = collections.Counter()
other = collections.Counter()
for hf in sorted(glob.glob("hits/hits_*.csv")):
    H = load(hf)
    src = [s for _, _, s in H["name"]]
    for o, _, h in H["mft"]:
        if len(h) == 2048:
            r = rec(bytes.fromhex(h))
            if r:
                for _, n, _ in r["names"]:
                    if n.lower().endswith((".mp4", ".mov", ".avi", ".mkv")):
                        src.append(n)
    for s in src:
        m = rx.search(s)
        if m:
            g = m[1].strip()
            try:
                datetime.datetime(*map(int, m.groups()[1:7]))
                N[(g,) + m.groups()[1:7]] += 1
            except ValueError:
                pass
        elif len(s) > 8:
            other[s.strip()[-90:]] += 1
json.dump(sorted([list(k) for k in N]), open("names.json", "w"))
if __name__ == "__main__":
    print("distinct DVR clip names:", len(N))
    print(collections.Counter((k[0], k[1] + "-" + k[2]) for k in N).most_common(60))
    print("other names", len(other))
    print([n for n, _ in other.most_common(400) if not n.lower().endswith(".webm")][:120])
