"""Pick the best SPS/PPS set for every carved fragment. -> class_SHARD.json. usage: classify.py SHARD OF"""

import sys
import json
import time
import tempfile
from lib import *

T0 = time.time()
lib = library()
sets = list(lib.items())
W = tempfile.mkdtemp()


def dec(ps, ns, tag):
    fn = f"{W}/{tag}.h264"
    open(fn, "wb").write(ps + b"".join(b"\0\0\0\1" + n for n in ns))
    try:
        r = subprocess.run(
            ["ffmpeg", "-v", "error", "-threads", "1", "-i", fn, "-f", "null", "-"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=25,
        )
        return len(r.stderr.splitlines())
    except Exception:
        return 10**6
    finally:
        os.remove(fn)


def one(f):
    fh = open(IN + f, "rb")
    m = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
    N = len(m)
    hd, c = headers(m, N)
    samples = []
    for frac in (0.02, 0.45, 0.8):
        out = []
        tot = 0
        a = max(40, int(N * frac))
        st = False
        for q, L in parse(m, N, hd, a, min(N, a + (40 << 20))):
            t = m[q + 4] & 31
            if t == 5:
                st = True
            if st and t in (1, 5):
                out.append(bytes(m[q + 4 : q + 4 + L]))
                tot += L
            if len(out) >= 45 or tot > 5 << 20:
                break
        if len(out) >= 5:
            samples.append(out)
    if not samples:
        return f, dict(best=None, why="no IDR", hdr={hex(k): v for k, v in c.most_common(6)})
    res = []
    for i, (ps, src) in enumerate(sets):
        e = dec(ps, samples[0], f[:-4] + f"_{i}")
        res.append((e, i))
        if e == 0:
            break
    res.sort()
    e, i = res[0]
    es = [e] + [dec(sets[i][0], s, f[:-4] + "_x") for s in samples[1:]]
    return f, dict(
        best=sets[i][1], errs=es, n=[len(s) for s in samples], hdr={hex(k): v for k, v in c.most_common(6)}
    )


shard, of = int(sys.argv[1]), int(sys.argv[2])
fs = sorted((f for f in os.listdir(IN) if f.endswith(".mp4")), key=lambda f: -os.path.getsize(IN + f))[
    shard::of
]
with ThreadPoolExecutor(3) as ex:
    R = dict(ex.map(one, fs))
json.dump(R, open(f"class_{shard}.json", "w"), indent=0, ensure_ascii=False)
print(shard, len(R), "%.0fs" % (time.time() - T0))
