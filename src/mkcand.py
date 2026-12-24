"""Write cand.json: canonical moov -> list of candidate (disk letter, disk_off - file_off); intact clips already on the Mac are skipped."""

import json
from plan import *
from plan import P as PL

aud = json.load(open("audit_ok.json"))
intact = set()
for p, r in aud.items():
    if r and r.get("n") and r["good"] == r["n"]:
        fh = open(p, "rb")
        m = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        mv = parse_moov(next(m[x - 8 : y] for t, x, y in boxes(m, 0, len(m)) if t == b"moov"))
        intact.add(key(next(t for t in mv["tracks"] if t["kind"] == "vide")))
copies = collections.defaultdict(list)
for f, (m, v) in MV.items():
    if "/moov/" in f:
        copies[key(v)].append(os.path.basename(f))
out = []
for k, fs in copies.items():
    f = os.path.abspath("moov/" + fs[0])
    m, v = MV[f]
    if k in intact or v["dur"] < 1 or v["offsets"][-1] < 1 << 20:
        continue
    d = set()
    for p, o, _, _ in PL.get(C[k], []):
        b = re.match(r"([A-Z])_(\d+)_", os.path.basename(p))
        q = re.search(r"\bf(\d+)\.", os.path.basename(p))
        sz = os.path.getsize(p)
        if b:
            d.add((b[1], int(b[2]) - 40 - o, o, o + sz))
        elif q:
            d.add((PHOTOREC_DRIVE, int(q[1]) * 512 - o, o, min(o + sz, o + (400 << 20))))
    out.append(dict(moov=fs[0], copies=fs, cand=sorted(d), mb=v["offsets"][-1] >> 20, date=str(m["date"])))
json.dump(out, open("cand.json", "w"))
print(
    "intact on Mac already:",
    len(intact),
    "| to locate on disk:",
    len(out),
    "videos,",
    sum(x["mb"] for x in out) // 1024,
    "GB nominal, with candidates:",
    sum(bool(x["cand"]) for x in out),
)
