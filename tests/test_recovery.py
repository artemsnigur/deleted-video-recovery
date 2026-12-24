"""End to end, without a real disk: a recorded clip is cut into pieces and scattered over a fake volume of random
data together with its index, then found, matched, joined and compared with the original, frame
by frame."""

import os
import random
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src"
CLUSTER = 4096

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")


def frames(path):
    """One checksum per decoded video frame."""
    out = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-f", "framemd5", "-"],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    return [line.split(",")[-1].strip() for line in out.splitlines() if not line.startswith("#")]


class FakeVolume:
    """The two things the scanner needs from a raw volume: size and read()."""

    def __init__(self, data):
        self.data, self.size = data, len(data)

    def read(self, pos, n):
        return self.data[pos : pos + n]


@pytest.fixture(scope="module")
def job(tmp_path_factory):
    work = tmp_path_factory.mktemp("work")
    os.environ.update(RECOVERY_WORK=str(work), RECOVERY_OUT=str(work / "out"), RECOVERY_INTACT=str(work / "none"))
    sys.path.insert(0, str(SRC))
    import assemble
    import moovmatch
    import rawscan

    # A clip like a screen recorder writes it: H.264 and AAC in half-second chunks, index at the end.
    clip = work / "original.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30",
         "-f", "lavfi", "-i", "sine=frequency=440", "-t", "12", "-vf", "noise=alls=25:allf=t", "-c:v", "libx264",
         "-preset", "ultrafast", "-b:v", "14M", "-maxrate", "14M", "-bufsize", "2M", "-g", "30", "-bf", "0", "-pix_fmt", "yuv420p", "-c:a", "aac",
         "-chunk_duration", "500000", str(clip)],
        check=True,
    )  # fmt: skip
    raw = clip.read_bytes()
    start, end = next(moovmatch.find(raw, [b"moov"]))
    moov, media = raw[start - 8 : end], raw[: start - 8]

    # Scatter: pieces of whole clusters, shuffled, with random data between them.
    rnd = random.Random(7)
    cuts = sorted(rnd.sample(range(1, len(media) // CLUSTER), 4))
    edges = [0] + [c * CLUSTER for c in cuts] + [len(media)]
    pieces = list(zip(edges, edges[1:]))
    rnd.shuffle(pieces)
    disk, truth = bytearray(rnd.randbytes(64 * CLUSTER)), {}
    for a, b in pieces:
        truth[len(disk)] = a
        disk += media[a:b]
        disk += rnd.randbytes(-len(disk) % CLUSTER + 600 * CLUSTER)
    return dict(work=work, clip=clip, moov=moov, disk=bytes(disk), pieces=pieces, truth=truth,
                rawscan=rawscan, moovmatch=moovmatch, assemble=assemble)  # fmt: skip


def scan(job):
    """Regions of headless video on the fake volume, as rawscan.scan() finds them in free space."""
    R, v = job["rawscan"], FakeVolume(job["disk"])
    pos, regions = 0, []
    while (q := R.find_anchor(v, pos, v.size, v.size)) is not None:
        stop, video_bytes, *_ = R.walk(v, q, v.size)
        if video_bytes >= R.MIN_REPORT:
            regions.append((q, stop))
        pos = max(stop, q + 1)
    return regions


def test_index_describes_the_clip(job):
    index = job["moovmatch"].parse_moov(job["moov"])
    video = next(t for t in index["tracks"] if t["kind"] == "vide")
    assert video["entry"] == "avc1" and len(video["sizes"]) == 360
    assert round(video["fps"]) == 30 and round(video["dur"]) == 12


def test_scattered_clip_is_joined(job):
    regions = scan(job)
    assert len(regions) >= 3

    index = job["moovmatch"].Index()
    index.add("clip", job["moovmatch"].parse_moov(job["moov"]))
    parts = []
    for i, (a, b) in enumerate(regions):
        path = job["work"] / f"piece_{i}.bin"
        path.write_bytes(bytes(40) + job["disk"][a:b])  # 40 bytes: the header that rawscan.extract() writes
        data = path.read_bytes()
        headers, _ = job["moovmatch"].headers(data, len(data))
        hits, _ = index.match(data, len(data), headers)
        (_, shift), votes = hits[0]
        assert votes >= 8

        # The vote must give the exact place of this piece in the original file.
        piece = max(p for p in job["truth"] if p <= a)
        assert 40 + shift == job["truth"][piece] + (a - piece)
        parts.append((str(path), shift))

    out = job["work"] / "joined"
    out.mkdir()
    results, good, total = job["assemble"].assemble(job["moov"], parts, str(out))
    assert total == 360 and good >= 350

    # A frame cut in two at a piece border decodes with an error that lasts until the next keyframe (30 frames).
    original = set(frames(job["clip"]))
    joined = [f for path, _ in results for f in frames(path)]
    damaged = sum(f not in original for f in joined)
    assert len(joined) >= 280 and damaged <= 30 * (len(job["pieces"]) - 1)
    assert len(joined) - damaged >= 200  # these are identical to the original


def test_other_clip_does_not_match(job):
    """Frame sizes are a fingerprint: an index of another recording gets no votes."""
    M = job["moovmatch"]
    index = M.Index()
    other = M.parse_moov(job["moov"])
    for t in other["tracks"]:
        t["sizes"] = [s + 1 for s in t["sizes"]]
    index.add("other", other)
    a, b = scan(job)[0]
    data = bytes(40) + job["disk"][a:b]
    headers, _ = M.headers(data, len(data))
    assert index.match(data, len(data), headers)[0] == []
