"""Match every carved fragment (and headerless PhotoRec files) against every known moov. usage: matchall.py SHARD OF -> match_SHARD.json"""

import json
from moovmatch import *

sh, of = int(sys.argv[1]), int(sys.argv[2])
I = Index()
srcs = []
srcs = intact_files()
for p in sorted(srcs):
    try:
        fh = open(p, "rb")
        m = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        for ty, x, y in boxes(m, 0, len(m)):
            if ty == b"moov":
                I.add(p, parse_moov(m[x - 8 : y]))
    except Exception:
        pass
md = os.path.join(WORK, "moov", "")
if os.path.isdir(md):
    for f in sorted(os.listdir(md)):
        try:
            I.add(md + f, parse_moov(open(md + f, "rb").read()))
        except Exception:
            pass
br = VIDEOS + "/broken/"
T = [IN + f for f in os.listdir(IN) if f.endswith(".mp4")] + [
    br + f for f in (os.listdir(br) if os.path.isdir(br) else []) if f.endswith((".mp4", ".mov"))
]
T.sort(key=lambda p: -os.path.getsize(p))
R = {}
for p in T[sh::of]:
    fh = open(p, "rb")
    m = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
    hd, _ = headers(m, len(m))
    r, n = I.match(m, len(m), hd)
    if r and r[0][1] >= 3:
        R[p] = dict(hits=[(I.M[k[0]][0], k[1], v) for k, v in r], n=n)
json.dump(R, open(f"match_{sh}.json", "w"), ensure_ascii=False, indent=0)
print(sh, "moov tracks", len(I.M), "targets", len(T[sh::of]), "matched", len(R))
