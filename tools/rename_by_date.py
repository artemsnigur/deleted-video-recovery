"""Rename PhotoRec output by the recording date stored inside each video. usage: rename_by_date.py DIR
Writes DIR/rename_map.csv (old,new) so it can be undone."""

import os
import sys
import json
import subprocess
import csv
import re

d = sys.argv[1]
m = open(os.path.join(d, "rename_map.csv"), "a", newline="")
w = csv.writer(m)
for f in sorted(os.listdir(d)):
    if not re.match(r"^f\d+", f) or not f.lower().endswith(
        (".mp4", ".mov", ".avi", ".mkv", ".webm", ".wmv", ".flv", ".3gp", ".m4v")
    ):
        continue
    p = os.path.join(d, f)
    try:
        j = json.loads(
            subprocess.run(
                ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", p],
                capture_output=True,
                text=True,
                timeout=60,
            ).stdout
            or "{}"
        )
    except Exception:
        j = {}
    fmt = j.get("format", {})
    tags = {k.lower(): v for k, v in fmt.get("tags", {}).items()}
    t = tags.get("creation_time") or tags.get("date") or ""
    if not t or t.startswith("1970") or t.startswith("1904"):
        try:
            e = subprocess.run(
                ["exiftool", "-s3", "-d", "%Y-%m-%dT%H:%M:%S", "-CreateDate", "-DateTimeOriginal", p],
                capture_output=True,
                text=True,
                timeout=60,
            ).stdout.split()
            t = next(
                (
                    x
                    for x in e
                    if re.match(r"\d{4}-\d\d", x)
                    and not x.startswith(("0000", "1970", "1904"))
                    and re.match(r"\d{4}-", x)
                ),
                "",
            )
        except Exception:
            t = ""
    dur = fmt.get("duration")
    ds = ""
    try:
        ds = " (%dm%02ds)" % divmod(int(float(dur)), 60)
    except Exception:
        pass
    stem, ext = os.path.splitext(f)
    tag = stem.split("_")[0]
    if t:
        new = f"{t[:10]} {t[11:13]}-{t[14:16]}{ds} {tag}{ext.lower()}"
    else:
        new = f"nodate{ds} {tag}{ext.lower()}"
    os.rename(p, os.path.join(d, new))
    w.writerow([f, new])
    print(new)
m.close()
