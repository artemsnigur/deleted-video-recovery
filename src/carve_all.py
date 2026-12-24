r"""Copy every region listed in WORK\\regions_<X>.csv to WORK\\carved (biggest first). Scanned volumes are only read.
usage: carve_all.py D E"""

import csv
import os
import sys
from config import *
import rawscan as R

rows = []
guard(*sys.argv[1:])
for d in sys.argv[1:]:
    rows += list(csv.DictReader(open(f"regions_{d}.csv")))
rows.sort(key=lambda x: -float(x["video_mb"]))
for x in rows:
    out = os.path.join(
        WORK, "carved", f"{x['drive']}_{x['start']}_{x['video_mb']}MB_sps{x['inband_sps']}.mp4"
    )
    if os.path.exists(out):
        continue
    R.extract(x["drive"], int(x["start"]), int(x["end"]), out + ".part")
    os.rename(out + ".part", out)
