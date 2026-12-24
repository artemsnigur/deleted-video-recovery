"""Lossless rebuild: annex-B with the matched SPS/PPS, strict decode, keep only frames from each IDR up to the first error.
usage: rebuild.py SHARD OF"""

import sys
import json
import glob
import time
import tempfile
import shutil
from lib import *

T0 = time.time()
W = tempfile.mkdtemp()
OUT = VIDEOS + "/fragments_video_only/"
os.makedirs(OUT, exist_ok=True)
lib = {os.path.realpath(s): p for p, s in library().items()}
R = {}
for f in glob.glob("class_*.json"):
    R.update(json.load(open(f)))
skip = (
    set(open("skip.txt").read().split()) if os.path.exists("skip.txt") else set()
)  # fragment names to leave out


def fps(src):
    r = (
        subprocess.run(
            [
                "ffprobe",
                "-v",
                "quiet",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=avg_frame_rate,width,height",
                "-of",
                "csv=p=0",
                src,
            ],
            capture_output=True,
            text=True,
        )
        .stdout.strip()
        .split(",")
    )
    a, b = r[2].split("/")
    v = float(a) / float(b)
    v = min((23.976, 24, 25, 29.97, 30, 50, 59.94, 60), key=lambda x: abs(x - v))
    return v, f"{r[0]}x{r[1]}"


def one(f):
    r = R[f]
    b = f[:-4]
    fh = open(IN + f, "rb")
    m = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
    N = len(m)
    hd, _ = headers(m, N)
    ps = lib[os.path.realpath(r["best"])]
    rate, res = fps(r["best"])
    aus = []
    cur = None
    started = False  # access units: (is_idr,[nals])
    for q, L in parse(m, N, hd):
        t = m[q + 4] & 31
        if t not in (1, 5):
            continue
        first = m[q + 5] & 0x80  # first_mb_in_slice==0 -> new picture
        if first or cur is None:
            cur = [t == 5, []]
            aus.append(cur)
        cur[1].append((q, L))
    while aus and not aus[0][0]:
        aus.pop(0)
    if len(aus) < 10:
        return f"{b} short"

    def write(path, A):
        with open(path, "wb") as o:
            for i, (idr, ns) in enumerate(A):
                if idr:
                    o.write(ps)
                for q, L in ns:
                    o.write(b"\0\0\0\1" + m[q + 4 : q + 4 + L])

    h = f"{W}/{b}.h264"
    mp = f"{W}/{b}.mp4"
    write(h, aus)
    subprocess.run(["ffmpeg", "-v", "quiet", "-y", "-r", str(rate), "-f", "h264", "-i", h, "-c", "copy", mp])
    # packet order == AU order; decode strictly, a missing output frame is a damaged one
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
            mp,
            "-map",
            "0:v:0",
            "-fps_mode",
            "passthrough",
            "-f",
            "framecrc",
            "-",
        ],
        capture_output=True,
        text=True,
    ).stdout
    got = {int(l.split(",")[2]) for l in d.splitlines() if l and l[0] != "#"}
    pk = subprocess.run(
        [
            "ffprobe",
            "-v",
            "quiet",
            "-select_streams",
            "v:0",
            "-show_entries",
            "packet=pts",
            "-of",
            "csv=p=0",
            mp,
        ],
        capture_output=True,
        text=True,
    ).stdout.split()
    tb = re.search(r"#tb 0: (\d+)/(\d+)", d)
    tbs = (
        subprocess.run(
            [
                "ffprobe",
                "-v",
                "quiet",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=time_base,start_pts",
                "-of",
                "csv=p=0",
                mp,
            ],
            capture_output=True,
            text=True,
        )
        .stdout.strip()
        .split(",")
    )
    if not tb or not got:
        os.path.exists(h) and os.remove(h)
        os.path.exists(mp) and os.remove(mp)
        return f"{b} undecodable"
    n1, d1 = int(tb[1]), int(tb[2])
    n2, d2 = map(int, tbs[0].split("/"))
    pts = [int(x.strip(",")) for x in pk if x.strip(",").lstrip("-").isdigit()]
    k = (n2 / d2) / (n1 / d1)
    base = min(pts)
    g0 = min(got)
    good = lambda p: any((round((p - base) * k) + g0 + e) in got for e in (-1, 0, 1))
    keep = []
    bad = False
    for a, p in zip(aus, pts):
        if a[0]:
            bad = False
        if not good(p):
            bad = True
        if not bad:
            keep.append(a)
    os.remove(mp)
    secs = len(keep) / rate
    if secs < 1:
        os.remove(h)
        return f"{b} no clean GOP ({len(aus)} frames)"
    write(h, keep)
    m1, s1 = divmod(int(secs), 60)
    out = f"{OUT}{b} ({m1}m{s1:02d}s).mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "quiet",
            "-y",
            "-r",
            str(rate),
            "-f",
            "h264",
            "-i",
            h,
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            out,
        ]
    )
    os.remove(h)
    return f"{b} OK {secs:.0f}s of {len(aus) / rate:.0f}s {res}@{rate:g} ref={os.path.basename(r['best'])}"


todo = [
    f
    for f, r in R.items()
    if r["best"] and f[:-4] not in skip and min(e / n for e, n in zip(r["errs"], r["n"])) < 0.25
]
todo.sort(key=lambda f: -os.path.getsize(IN + f))
todo = todo[int(sys.argv[1]) :: int(sys.argv[2])]
with ThreadPoolExecutor(2) as ex:
    with open(f"rebuild_{sys.argv[1]}.log", "w") as lg:
        for x in ex.map(one, todo):
            lg.write(x + "\n")
            lg.flush()
shutil.rmtree(W)
print(sys.argv[1], len(todo), "%.0fs" % (time.time() - T0))
