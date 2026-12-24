# Deleted video recovery

Finds deleted screen recordings in the free space of an NTFS hard disk and joins their
scattered pieces into playable MP4 files: no re-encoding, with sound and the original
recording date.

It was written for one real case, a 1 TB laptop disk with deleted game clips. The usual
tools bring back files that lie in one piece. These clips did not: the recorder writes
the index of an MP4 (the `moov` box) at the end, and Windows had split the long files
all over the disk. What was left were pieces without an index, and indexes without a
video.

**Result of that case:** 563 lost indexes found, 88 clips located on disk, 69 of them
complete.

## The idea

An MP4 index lists the exact size in bytes of every frame. A run of three frame sizes in
a row is close to unique, so the list works as a fingerprint:

```mermaid
flowchart LR
    A[Free space of the disk] --> B[Pieces of video<br/>without an index]
    A --> C[Lost indexes]
    B --> D[Read the frame sizes<br/>inside each piece]
    C --> E[Every 3 frame sizes in a row<br/>become a key]
    D --> F[Pieces vote for a clip<br/>and a place in it]
    E --> F
    F --> G[Check every frame on disk]
    G --> H[Rebuild the file around<br/>the old index and cut at<br/>intact keyframes]
```

![Map of the fake disk in the test: five pieces out of order, what the scan finds, and the pieces back in their places](docs/images/pieces.webp)

1. **Find the pieces.** Read the free clusters of the raw disk and look for H.264 data.
   A place counts only if several length fields in a row lead exactly to the next valid
   unit ([rawscan.py](src/rawscan.py)).
2. **Find the lost indexes**, old file names and file system records
   ([scan2.py](src/scan2.py)).
3. **Match them** by frame sizes ([moovmatch.py](src/moovmatch.py)). The votes give the
   clip and the exact offset of the piece in it.
4. **Join.** Build a sparse copy of the original file, put the pieces in place, add the
   index, and cut only at intact keyframes ([assemble.py](src/assemble.py),
   [finish.py](src/finish.py)).

## Try it without a broken disk

```bash
pip install pytest
pytest tests            # needs ffmpeg
```

The test records a clip, cuts it into five pieces, scatters them over a fake disk of
random data and recovers it. It checks that each piece is placed exactly and compares
the result with the original frame by frame.

## Use it on a real disk

**First:** stop using the disk, switch off scheduled defragmentation, and never write to
the disk you are recovering from. The scripts open it read-only and refuse to run if the
working folder is on it. On an SSD with TRIM deleted data is normally gone.

You need Windows with administrator rights and Python 3 for the scan, and macOS or Linux
with Python 3 and ffmpeg to rebuild the files. The order of the scripts and their
settings are in [docs/USAGE.md](docs/USAGE.md).

## Limits

- Rebuilds H.264 only. HEVC, MKV and AVI remains are reported, not repaired.
- Overwritten parts stay missing; pieces under 1 MB are skipped.
- A frame that was cut in two at the border of a piece can be damaged. This is visible
  until the next keyframe, usually a second or less.
- Clip names are recognized only in NVIDIA's pattern
  (`<Game> YYYY.MM.DD - HH.MM.SS.NN.DVR.mp4`).
- These are working tools from a real recovery job, compact and with few comments.
  Tested on one disk, plus the synthetic test above.

## Licence

MIT, see [LICENSE](LICENSE). One optional step uses
[untrunc](https://github.com/anthwlock/untrunc), which is a separate program and not
included.
