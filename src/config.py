"""All paths in one place. The same relative layout is used on the scanned Windows PC and on the Mac.
RECOVERY_WORK    working folder: carved/ refs/ moov/ hits/ pulled/ *.json   (must NOT be on the scanned volume)
RECOVERY_OUT     where finished videos go
RECOVERY_INTACT  folders with the user's own healthy clips, separated by os.pathsep (source of SPS/PPS and encoder references)
RECOVERY_UNTRUNC untrunc binary
RECOVERY_PHOTOREC_DRIVE drive letter that PhotoRec f<sector> file names refer to"""

import os
import sys

_e = lambda k, d: os.path.abspath(os.path.expanduser(os.environ.get(k, d)))
WIN = os.name == "nt"
WORK = _e("RECOVERY_WORK", r"C:\video-recovery" if WIN else "~/recovery_work")
VIDEOS = _e("RECOVERY_OUT", "~/Recovered_videos")
INTACT = [
    _e("", p) for p in os.environ.get("RECOVERY_INTACT", os.path.join(VIDEOS, "ok")).split(os.pathsep) if p
]
UNTRUNC = _e(
    "RECOVERY_UNTRUNC",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "untrunc"),
)
PHOTOREC_DRIVE = os.environ.get("RECOVERY_PHOTOREC_DRIVE", "E")


def guard(*letters):
    """refuse to run when the working folder lies on a volume that is being scanned"""
    for x in letters:
        if WORK[:2].upper() == x.upper() + ":":
            sys.exit(
                f"RECOVERY_WORK ({WORK}) is on the scanned volume {x}: - writing there destroys deleted data"
            )


if WIN:
    guard(*[a for a in sys.argv[1:] if len(a) == 1])  # before the first folder is created
for _d in ("carved", "refs", "moov", "hits", "pulled"):
    os.makedirs(os.path.join(WORK, _d), exist_ok=True)
os.chdir(WORK)  # every script uses paths relative to WORK
