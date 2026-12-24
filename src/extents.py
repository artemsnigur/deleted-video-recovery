r"""READ-ONLY on D:/E:. For each orphan moov verify every frame at its candidate disk positions -> WORK\extents.jsonl
Each line: moov, frames, good frames, extents [(first_sample, end_sample, drive, disk_off - file_off)]"""

import sys
import json
import time
import bisect
import rawscan as R

R.BLOCK = 1 << 20
from moovmatch import *

V = {}
vol = lambda x: V.setdefault(x, R.Vol(x))


def valid(v, o, z, entry):
    if o < 0 or z < 5:
        return False
    if entry[:2] == "ap":
        h = v.read(o, 8)
        return h[4:8] == b"icpf" and struct.unpack(">I", h[:4])[0] == z
    q, e = o, o + z
    while q < e:
        h = v.read(q, 5)
        if len(h) < 5:
            return False
        L = struct.unpack_from(">I", h)[0]
        if L < 1 or q + 4 + L > e or h[4] & 0x80 or (h[4] & 31) not in OK:
            return False
        q += 4 + L
    return True


def near(v, moff, msz, t):
    """delta from data right before / right after the moov"""
    S, O = t["sizes"], t["offsets"]
    n = len(S)
    out = set()
    for a, b, idx in (
        (max(0, moff - (6 << 20)), moff, range(max(0, n - 400), n - 1)),
        (moff + msz, moff + msz + (6 << 20), range(0, min(400, n - 1))),
    ):
        w = v.read(a, b - a)
        hit = collections.Counter()
        for i in idx:
            if O[i] + S[i] != O[i + 1] or S[i] < 200:
                continue
            p = -1
            pat = struct.pack(">I", S[i] - 4)
            while (p := w.find(pat, p + 1)) >= 0:
                if w[p + S[i] : p + S[i] + 4] == struct.pack(">I", S[i + 1] - 4):
                    hit[a + p - O[i]] += 1
        out |= {d for d, c in hit.most_common(3)}
    return out


if __name__ == "__main__":
    J = json.load(open("cand.json"))
    out = "extents.jsonl"
    done = {json.loads(l)["moov"] for l in open(out)} if os.path.exists(out) else set()
    lim = float(sys.argv[1]) if len(sys.argv) > 1 else 1e9
    t0 = time.time()
    guard(*{c[0] for j in J for c in j["cand"]} | {f[0] for j in J for f in j["copies"]})
    J.sort(key=lambda j: min([c[1] + c[2] for c in j["cand"]] or [int(j["moov"].split("_")[1][:-5])]))
    for j in J:
        if j["moov"] in done:
            continue
        if time.time() - t0 > lim:
            break
        b = open("moov/" + j["moov"], "rb").read()
        mv = parse_moov(b)
        t = next(t for t in mv["tracks"] if t["kind"] == "vide")
        S, O = t["sizes"], t["offsets"]
        n = len(S)
        end = max(x["offsets"][-1] + x["sizes"][-1] for x in mv["tracks"] if x["sizes"])
        C = [tuple(c) for c in j["cand"]]
        for f in j["copies"]:
            X, mo = f[:-5].split("_")
            mo = int(mo)
            v = vol(X)
            C.append((X, mo - end))
            C += [(X, d) for d in near(v, mo, len(b), t)]
        good = [False] * n
        ex = []
        D = {}
        for c in C:
            D.setdefault(c[:2], []).extend([c[2:]] if len(c) > 2 else [])
        for (X, d), rg in D.items():
            v = vol(X)
            ok = lambda i: valid(v, O[i] + d, S[i], t["entry"])
            P = []
            sp = [(max(a, O[0]), min(b, O[-1])) for a, b in rg]
            sp = [(a, b, max(256 << 10, (b - a) // 40)) for a, b in sp if b > a]
            if not rg:
                sp += [
                    (O[0], O[-1], 32 << 20),
                    (O[-1] - (3 << 20), O[-1], 512 << 10),
                    (O[0], O[0] + (3 << 20), 512 << 10),
                ]
            for lo, hi, st in sp:
                x = max(lo, O[0])
                while x <= min(hi, O[-1]):
                    P.append(min(n - 1, bisect.bisect_left(O, x)))
                    x += st
            for p0 in sorted(set(P)):
                if good[p0] or not ok(p0):
                    continue
                a = p0
                miss = 0
                i = p0 - 1
                G = [p0]
                while i >= 0 and miss < 90 and not good[i]:
                    if ok(i):
                        G.append(i)
                        miss = 0
                    else:
                        miss += 1
                    i -= 1
                i = p0 + 1
                miss = 0
                while i < n and miss < 90 and not good[i]:
                    if ok(i):
                        G.append(i)
                        miss = 0
                    else:
                        miss += 1
                    i += 1
                if len(G) < 4 and n > 8:
                    continue
                G.sort()
                s = G[0]
                q = s
                for g in G[1:] + [None]:
                    if g != q + 1:
                        ex.append((s, q + 1, X, d))
                        s = g
                    q = g
                for g in G:
                    good[g] = True
        open(out, "a").write(
            json.dumps(
                dict(
                    moov=j["moov"],
                    date=j["date"],
                    n=n,
                    good=sum(good),
                    dur=t["dur"],
                    mb=j["mb"],
                    ex=ex,
                    cands=len(C),
                )
            )
            + "\n"
        )
    print("processed", sum(1 for _ in open(out)), "of", len(J), "%.0fs" % (time.time() - t0))
