# Usage

## Setup
- Scanned PC: Windows, Administrator, Python 3 (standard library only).
- Rebuild machine: macOS/Linux, Python 3, ffmpeg/ffprobe. `RECOVERY_UNTRUNC` is the path of the optional untrunc program.
- Paths are environment variables, see `src/config.py`. Main ones: `RECOVERY_WORK`, `RECOVERY_OUT`, `RECOVERY_INTACT`.
- Put a few healthy clips from the same recorder and settings into `WORK/refs` (or point `RECOVERY_INTACT` at them).
  They supply the H.264 headers (SPS/PPS). Check them with `audit_ok.py`: a broken reference ruins every repair.

Scripts find each other by folder, so run them from `src/`. `SHARD OF` means "part SHARD of OF": run `0 4`, `1 4`, `2 4`,
`3 4` at the same time to use several cores.

## Steps
| # | Where | Command | Result in WORK (or OUT) |
|---|---|---|---|
| 0 | PC | PhotoRec on free space, then `tools/rename_by_date.py DIR` | whole, unfragmented files |
| 1 | PC | `mftscan.py [--all] D E > deleted.csv` | deleted files still listed in the MFT |
| 2 | PC | `rawscan.py D E` | `regions_X.csv`: headless H.264 areas |
| 3 | PC | `carve_all.py D E` | `carved/`: those areas as files |
| 4 | PC | `scan2.py E` (one drive per run, resumable) | `moov/`, `hits/`: indexes, old names, MFT records, HEVC/MKV/AVI traces |
| - | | copy `carved/ moov/ hits/` to the rebuild machine | |
| 5 | Mac | `audit_ok.py` | `audit_ok.json`: which healthy clips are really healthy |
| 6 | Mac | `matchall.py SHARD OF` | `match_*.json`: fragment -> clip and position |
| 7 | Mac | `plan.py`, `mkcand.py`, `names.py` | `plan.json`, `cand.json`, `names.json` |
| - | | copy `cand.json` to the PC | |
| 8 | PC | `extents.py [max_seconds]` (resumable), summary: `exrep.py` | `extents.jsonl`: every frame verified on disk |
| 9 | PC | `pull.py [any argument = only show the size]` | `pulled/` |
| - | | copy `pulled/` to the rebuild machine | |
| 10 | Mac | `finish.py SHARD OF` | `OUT/joined/`: `[FULL ...]` or `[part a-b of c]` |
| 11 | Mac | `classify.py SHARD OF`, then `polish.py SHARD OF` | `OUT/fragments/`: pieces without an index, with audio |
| 12 | Mac | `rebuild.py SHARD OF` | `OUT/fragments_video_only/`: fallback, no audio |
| 13 | Mac | `tools/contact_sheet.py OUT_DIR 8 FOLDER` | preview sheets for sorting |

Helpers: `lib.py` (H.264 parser), `moovmatch.py` (MP4 index parser and matcher), `assemble.py`, `mftparse.py`,
`report.py` (list of clips known by index), `peek.py` (what precedes a Matroska cluster).
