r"""Headless H.264 fragment finder for NTFS free space (READ-ONLY).

Looks for leftovers of deleted MP4 recordings whose header (ftyp/moov) is gone but whose media data (mdat) still sits
in unallocated clusters. Inside an MP4 mdat, H.264 video is stored as AVCC NAL units: a 4-byte big-endian length
followed by the NAL (1-byte header + payload). Audio (AAC) chunks are interleaved between video chunks.

Algorithm
  1. Read the volume's $Bitmap (via $MFT record 6) -> list of free cluster runs. Only free runs >= MIN_RUN are scanned.
  2. In each free run, find anchor candidates with a byte regex (length < 4 MiB + plausible NAL header byte) and accept
     an anchor only if CHAIN consecutive NAL units parse (each length lands exactly on the next valid header).
  3. From an anchor, walk the NAL chain. When the chain breaks (audio chunk / foreign data), search forward up to
     RESYNC bytes for the next valid anchor. If none, the region ends at the last good NAL.
  4. Report regions with enough video: start/end byte offsets (volume-relative), slice count, IDR (keyframe) count.
Nothing is ever written to the scanned volume. Output goes to RECOVERY_WORK.

usage: rawscan.py D E            (scan)          -> WORK\regions_<X>.csv, progress.txt
       rawscan.py --extract X START END OUT.mp4  -> wraps the byte range as ftyp+mdat (for untrunc)
"""

import sys
import os
import re
import struct
import time
import csv
from config import WORK, guard

OUTDIR = WORK
MIN_RUN = 1 << 20  # ignore free runs smaller than 1 MiB
CHAIN = 4  # NAL units that must chain to accept an anchor
RESYNC = 1 << 20  # how far to look for the next anchor after a break (audio chunks are KBs)
MAX_NAL = 4 << 20  # 4 MiB: larger than any frame of a 1080p/1440p recording
MIN_REPORT = 1 << 20  # report regions with >= 1 MiB of video NALs
BLOCK = 8 << 20
VIDEO_TYPES = {1, 5}  # coded slice (non-IDR / IDR)
OK_TYPES = {1, 5, 6, 7, 8, 9, 12}  # + SEI, SPS, PPS (OBS/phones repeat them in-band), AUD, filler
ANCHOR = re.compile(
    rb"\x00[\x00-\x3f][\x00-\xff][\x00-\xff][\x01\x21\x41\x61\x25\x45\x65\x06\x09\x27\x47\x67\x28\x48\x68]",
    re.S,
)


class Vol:
    """Aligned, cached, read-only access to the raw volume (reads must be sector aligned)."""

    def __init__(self, letter):
        self.f = open(r"\\.\%s:" % letter, "rb", buffering=0)
        bs = self.f.read(512)
        assert bs[3:11] == b"NTFS    ", "not NTFS"
        self.sec = struct.unpack_from("<H", bs, 0x0B)[0]
        self.cl = self.sec * bs[0x0D]
        self.mft_lcn = struct.unpack_from("<Q", bs, 0x30)[0]
        c = struct.unpack_from("<b", bs, 0x40)[0]
        self.rsz = self.cl * c if c > 0 else 1 << -c
        self.size = struct.unpack_from("<Q", bs, 0x28)[0] * self.sec
        self.cache = {}  # block start -> bytes (small LRU, avoids re-reading on chain jumps)

    def block(self, blk):
        b = self.cache.pop(blk, None)
        if b is None:
            self.f.seek(blk)
            try:
                b = self.f.read(min(BLOCK, max(0, (self.size - blk) // self.sec * self.sec)))
            except OSError:
                b = b""
            if len(self.cache) >= 8:
                self.cache.pop(next(iter(self.cache)))
        self.cache[blk] = b
        return b

    def read(self, pos, n):
        if n <= 0:
            return b""
        blk = pos // BLOCK * BLOCK
        o = pos - blk
        b = self.block(blk)
        if o + n <= len(b):
            return b[o : o + n]
        out = bytearray(b[o:])
        pos = blk + BLOCK
        n -= len(out)
        while n > 0:
            b = self.block(pos)
            if not b:
                break
            out += b[:n]
            n -= min(n, len(b))
            pos += BLOCK
        return bytes(out)


def fixup(rec, sec):
    usa_off, usa_n = struct.unpack_from("<HH", rec, 4)
    rec = bytearray(rec)
    usn = rec[usa_off : usa_off + 2]
    for i in range(1, usa_n):
        p = i * sec - 2
        if rec[p : p + 2] != usn:
            return None
        rec[p : p + 2] = rec[usa_off + 2 * i : usa_off + 2 * i + 2]
    return bytes(rec)


def data_runs(rec):
    """(size, [(lcn, len)]) of the unnamed non-resident $DATA attribute of an MFT record."""
    off = struct.unpack_from("<H", rec, 0x14)[0]
    while off + 16 < len(rec):
        t, ln = struct.unpack_from("<II", rec, off)
        if t == 0xFFFFFFFF or ln == 0:
            break
        if t == 0x80 and rec[off + 8] and rec[off + 9] == 0:
            roff = struct.unpack_from("<H", rec, off + 32)[0]
            size = struct.unpack_from("<Q", rec, off + 48)[0]
            b, p, lcn, runs = rec[off : off + ln], roff, 0, []
            while p < len(b) and b[p]:
                h = b[p]
                ls, os_ = h & 0xF, h >> 4
                p += 1
                length = int.from_bytes(b[p : p + ls], "little")
                p += ls
                if os_:
                    lcn += int.from_bytes(b[p : p + os_], "little", signed=True)
                    p += os_
                    runs.append((lcn, length))
                else:
                    runs.append((None, length))
            return size, runs
        off += ln
    return None, []


def free_runs(v):
    """Free cluster runs (start_byte, end_byte) from $Bitmap."""
    rec6 = fixup(v.read(v.mft_lcn * v.cl + 6 * v.rsz, v.rsz), v.sec)
    size, runs = data_runs(rec6)
    bm = bytearray()
    for lcn, length in runs:
        bm += v.read(lcn * v.cl, length * v.cl) if lcn is not None else bytes(length * v.cl)
    bm = bytes(bm[:size])
    nclus = v.size // v.cl
    out, start = [], None
    # walk bytes; 0x00 = 8 free, 0xFF = 8 used
    for i, byte in enumerate(bm):
        if byte == 0x00:
            if start is None:
                start = i * 8
            continue
        if byte == 0xFF:
            if start is not None:
                out.append((start, i * 8))
                start = None
            continue
        for k in range(8):
            c = i * 8 + k
            if not (byte >> k) & 1:
                if start is None:
                    start = c
            elif start is not None:
                out.append((start, c))
                start = None
    if start is not None:
        out.append((start, min(len(bm) * 8, nclus)))
    return [(a * v.cl, min(b, nclus) * v.cl) for a, b in out if (b - a) * v.cl >= MIN_RUN]


def nal_at(v, p, end):
    """Length of a plausible AVCC NAL at p (0 if not)."""
    h4 = v.read(p, 6)
    if len(h4) < 6:
        return 0, 0
    L = struct.unpack(">I", h4[:4])[0]
    hdr = h4[4]
    if not (2 <= L <= MAX_NAL) or hdr & 0x80 or p + 4 + L > end:
        return 0, 0
    t = hdr & 0x1F
    if t not in OK_TYPES:
        return 0, 0
    if t == 5 and not (hdr & 0x60):
        return 0, 0  # IDR must be a reference picture
    if t in (7, 8) and (L > 256 or not (hdr & 0x60)):
        return 0, 0  # SPS/PPS are tiny reference NALs
    if t == 9 and L != 2:
        return 0, 0  # access unit delimiter is always 2 bytes
    if t in VIDEO_TYPES and h4[5] == 0x00 and L < 16:
        return 0, 0
    return L, t


def chain_ok(v, p, end, k=CHAIN):
    slices = 0
    for _ in range(k):
        L, t = nal_at(v, p, end)
        if not L:
            return False
        slices += t in VIDEO_TYPES
        p += 4 + L
        if p >= end:
            break
    return slices >= 1


def find_anchor(v, p, limit, end):
    """First position in [p, limit) where a NAL chain starts."""
    while p < limit:
        n = min(BLOCK, limit - p)
        buf = v.read(p, n + 8)
        for m in ANCHOR.finditer(buf, 0, n + 5):
            q = p + m.start()
            if q >= limit:
                break
            if chain_ok(v, q, end):
                return q
        p += n
    return None


def walk(v, p, end):
    """Follow the chain from anchor p; returns (region_end, video_bytes, slices, idr, gaps, in-band SPS count)."""
    vb = slices = idr = gaps = sps = 0
    last_end = p
    while p < end:
        L, t = nal_at(v, p, end)
        if L:
            p += 4 + L
            last_end = p
            if t in VIDEO_TYPES:
                vb += L
                slices += 1
                idr += t == 5
            sps += t == 7
            continue
        q = find_anchor(v, p + 1, min(end, p + RESYNC), end)
        if q is None:
            break
        gaps += 1
        p = q
    return last_end, vb, slices, idr, gaps, sps


def report(letter, done, total, found, found_mb, t0):
    el = time.time() - t0
    open(os.path.join(OUTDIR, "progress.txt"), "w").write(
        f"{letter}: {done / total:.1%} of {total / 2**30:.0f} GB free scanned, {found} regions / {found_mb:.0f} MB video, "
        f"elapsed {el / 60:.0f} min, ETA {el / max(done, 1) * (total - done) / 60:.0f} min\n"
    )
    return time.time()


def scan(letter):
    guard(letter)
    v = Vol(letter)
    runs = free_runs(v)
    total = sum(b - a for a, b in runs)
    done = 0
    t0 = time.time()
    last_p = 0
    os.makedirs(OUTDIR, exist_ok=True)
    fo = open(os.path.join(OUTDIR, f"regions_{letter}.csv"), "w", newline="")
    w = csv.writer(fo)
    w.writerow(["drive", "start", "end", "span_mb", "video_mb", "slices", "idr", "gaps", "inband_sps"])
    found = 0
    found_mb = 0.0
    for a, b in runs:
        p = a
        while p < b:
            lim = min(b, p + (256 << 20))  # bounded window so progress keeps updating
            q = find_anchor(v, p, lim, b)
            if q is None:
                p = lim
                if time.time() - last_p > 30:
                    last_p = report(letter, done + (p - a), total, found, found_mb, t0)
                continue
            e, vb, sl, idr, gaps, sps = walk(v, q, b)
            if vb >= MIN_REPORT:
                w.writerow(
                    [letter, q, e, round((e - q) / 2**20, 1), round(vb / 2**20, 1), sl, idr, gaps, sps]
                )
                fo.flush()
                found += 1
                found_mb += vb / 2**20
            p = max(e, q + 1)
            if time.time() - last_p > 30:
                last_p = report(letter, done + (p - a), total, found, found_mb, t0)
        done += b - a
        if time.time() - last_p > 30:
            last_p = report(letter, done, total, found, found_mb, t0)
    fo.close()
    open(os.path.join(OUTDIR, "progress.txt"), "a").write(
        f"{letter}: DONE {found} regions, {found_mb:.0f} MB video\n"
    )


def extract(letter, start, end, out):
    """Wrap a byte range as ftyp + 64-bit mdat so untrunc can rebuild it. Writes only to OUT (never to the volume)."""
    assert not out.upper().startswith(letter.upper() + ":"), "refusing to write onto the scanned volume"
    v = Vol(letter)
    n = end - start
    with open(out, "wb") as o:
        o.write(struct.pack(">I4s4sI8s", 24, b"ftyp", b"mp42", 0, b"isommp42"))
        o.write(struct.pack(">I4sQ", 1, b"mdat", 16 + n))
        p = start
        while p < end:
            k = min(BLOCK, end - p)
            o.write(v.read(p, k))
            p += k


if __name__ == "__main__":
    if sys.argv[1] == "--extract":
        extract(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5])
    else:
        for L in sys.argv[1:]:
            scan(L.upper())
