"""Unplaced headless fragments (no moov survived): untrunc with an intact reference of the same encoder -> keep only cleanly decoded ranges, lossless, with audio.
usage: polish.py SHARD OF [name-substring]   -> RECOVERY_OUT/fragments"""

import sys
import json
import glob
import time
import tempfile
import shutil
from lib import *

U = UNTRUNC
OUT = VIDEOS + "/fragments/"
os.makedirs(OUT, exist_ok=True)


def probe(f, *e):
    return subprocess.run(
        ["ffprobe", "-v", "quiet", *e, "-of", "csv=p=0", f], capture_output=True, text=True
    ).stdout


def clean_ranges(f):
    d = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "quiet",
            "-threads",
            "2",
            "-err_detect",
            "explode",
            "-i",
            f,
            "-map",
            "0:v:0",
            "-fps_mode",
            "passthrough",
            "-enc_time_base",
            "1:90000",
            "-f",
            "framecrc",
            "-",
        ],
        capture_output=True,
        text=True,
    ).stdout
    got = sorted(int(l.split(",")[2]) / 90000 for l in d.splitlines() if l and l[0] != "#")
    pk = [
        l.split(",")
        for l in probe(f, "-select_streams", "v:0", "-show_entries", "packet=pts_time,flags").splitlines()
    ]
    pk = [(float(p[0]), "K" in p[1]) for p in pk if p[0] not in ("", "N/A")]
    if not got or not pk:
        return [], 0
    import bisect

    def good(t):
        i = bisect.bisect_left(got, t - 0.004)
        return i < len(got) and got[i] <= t + 0.004

    r = []
    i = 0
    n = len(pk)
    while i < n:
        if pk[i][1] and good(pk[i][0]):
            j = i
            while j < n and good(pk[j][0]):
                j += 1
            e = pk[j][0] if j < n else pk[-1][0] + 0.0167
            if e - pk[i][0] >= 1.5:
                r.append((pk[i][0], e))
            i = max(j, i + 1)
        else:
            i += 1
    return r, pk[-1][0]


def one(f, ref):
    b = f[:-4]
    W = tempfile.mkdtemp(dir=WORK)
    try:
        subprocess.run([U, "-s", "-dst", W + "/", ref, IN + f], capture_output=True, timeout=400)
        o = glob.glob(W + "/*_fixed*")
        if not o:
            return b, 0, "no output"
        r, dur = clean_ranges(o[0])
        tot = 0
        for a, e in r:
            g = f"{OUT}{b} [{int(a) // 60}m{int(a) % 60:02d}s-{int(e) // 60}m{int(e) % 60:02d}s].mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "quiet",
                    "-y",
                    "-ss",
                    f"{a + 0.002:.3f}",
                    "-i",
                    o[0],
                    "-t",
                    f"{e - a:.3f}",
                    "-map",
                    "0:v:0",
                    "-map",
                    "0:a?",
                    "-c",
                    "copy",
                    "-movflags",
                    "+faststart",
                    g,
                ]
            )
            tot += e - a
        return (
            b,
            tot,
            f"{len(r)} ranges of {dur:.0f}s, streams "
            + probe(o[0], "-show_entries", "stream=codec_name").replace("\n", " "),
        )
    except Exception as e:
        return b, 0, repr(e)[:80]
    finally:
        shutil.rmtree(W)


if __name__ == "__main__":
    R = {}
    [R.update(json.load(open(f))) for f in glob.glob("class_*.json")]
    M = {}
    [M.update(json.load(open(f))) for f in glob.glob("match_*.json")]
    placed = {os.path.basename(p) for p, r in M.items() if max(h[2] for h in r["hits"]) >= 8}
    T = [
        f
        for f, r in R.items()
        if f not in placed
        and r["best"]
        and min(e / n for e, n in zip(r["errs"], r["n"])) < 0.25
        and os.path.getsize(IN + f) > 4e6
    ]
    T.sort(key=lambda f: -os.path.getsize(IN + f))
    if len(sys.argv) > 3:
        T = [f for f in T if sys.argv[3] in f]
    else:
        T = T[int(sys.argv[1]) :: int(sys.argv[2])]
    print("targets", len(T), sum(os.path.getsize(IN + f) for f in T) >> 20, "MB", flush=True)
    t0 = time.time()
    lg = open(f"polish_{sys.argv[1]}.log", "a")
    for f in T:
        b = R[f]["best"]
        ref = b
        x = one(f, ref)
        print(*x, "%.0fs" % (time.time() - t0), file=lg, flush=True)
        if len(sys.argv) > 3:
            print(*x, "%.0fs" % (time.time() - t0))
    print("shard done %.0fs" % (time.time() - t0))
