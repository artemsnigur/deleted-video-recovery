"""Preview many videos at once: N frames per file on numbered JPG sheets plus an index. Reads only.
usage: contact_sheet.py OUT_DIR FRAMES FOLDER...      (needs Pillow, ffmpeg)"""

import os
import sys
import json
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from PIL import Image, ImageDraw

out, n = sys.argv[1], int(sys.argv[2])
os.makedirs(out, exist_ok=True)
W = tempfile.mkdtemp()
EXT = (".mp4", ".mov", ".webm", ".mkv", ".avi")
F = [
    os.path.join(r, f)
    for d in sys.argv[3:]
    for r, _, fs in sorted(os.walk(d))
    for f in sorted(fs)
    if f.lower().endswith(EXT)
]


def one(a):
    i, p = a
    j = json.loads(
        subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", p],
            capture_output=True,
            text=True,
            timeout=60,
        ).stdout
        or "{}"
    )
    d = float(j.get("format", {}).get("duration", 0) or 0)
    for k in range(n):
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "quiet",
                "-y",
                "-ss",
                f"{d * (k + 0.4) / n:.2f}",
                "-i",
                p,
                "-map",
                "0:v:0",
                "-frames:v",
                "1",
                "-pix_fmt",
                "yuvj420p",
                "-vf",
                "scale=236:134:force_original_aspect_ratio=decrease",
                f"{W}/{i}_{k}.jpg",
            ],
            timeout=90,
        )
    return f"#{i}\t{d:.0f}s\t{os.path.getsize(p) >> 20} MB\t{p}"


with ThreadPoolExecutor(6) as ex:
    L = list(ex.map(one, enumerate(F)))
open(out + "/index.txt", "w").write("\n".join(L) + "\n")
R = 12
for b in range(0, len(F), R):
    im = Image.new("RGB", (60 + n * 238, R * 136), "#222")
    d = ImageDraw.Draw(im)
    for y, i in enumerate(range(b, min(b + R, len(F)))):
        d.text((4, y * 136 + 55), f"#{i}", fill="yellow", font_size=20)
        for k in range(n):
            if os.path.exists(f"{W}/{i}_{k}.jpg"):
                im.paste(Image.open(f"{W}/{i}_{k}.jpg"), (60 + k * 238, y * 136))
    im.save(f"{out}/sheet_{b // R:02d}.jpg", quality=82)
print(len(F), "files ->", out)
