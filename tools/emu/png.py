#!/usr/bin/env python3
"""Kleine PNG-hulpjes voor emulator-schermafdrukken (alleen stdlib).

  python3 tools/emu/png.py diff a.png b.png [--w 225]            aantal verschillende pixels + kader (kaartvlak)
  python3 tools/emu/png.py naast uit.png a.png b.png [...] [--w 225]  kaartvlakken naast elkaar
  python3 tools/emu/png.py zoom uit.png a.png [--f 3] [--w 225]   kaartvlak vergroten (naaste buur)
--w = breedte van het kaartvlak links op het scherm (16:9: 225 px; 0 = hele breedte).
"""
import argparse, struct, zlib


def lees(p):
    d = open(p, "rb").read()
    i, idat = 8, b""
    while i < len(d):
        n, = struct.unpack(">I", d[i:i + 4]); t = d[i + 4:i + 8]; c = d[i + 8:i + 8 + n]; i += 12 + n
        if t == b"IHDR":
            W, H, bd, ct = struct.unpack(">IIBB", c[:10])
        if t == b"IDAT":
            idat += c
    bpp = {2: 3, 6: 4}[ct]
    raw = zlib.decompress(idat)
    st, out, prev, o = W * bpp, [], bytearray(W * bpp), 0
    for y in range(H):
        f = raw[o]; line = bytearray(raw[o + 1:o + 1 + st]); o += 1 + st
        for x in range(st):
            a = line[x - bpp] if x >= bpp else 0; b = prev[x]; c = prev[x - bpp] if x >= bpp else 0
            if f == 1: line[x] = (line[x] + a) & 255
            elif f == 2: line[x] = (line[x] + b) & 255
            elif f == 3: line[x] = (line[x] + (a + b) // 2) & 255
            elif f == 4:
                p_ = a + b - c; pa, pb, pc = abs(p_ - a), abs(p_ - b), abs(p_ - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        out.append(line); prev = line
    return W, H, [[bytes(r[x * bpp:x * bpp + 3]) for x in range(W)] for r in out]


def schrijf(p, rows):
    H, W = len(rows), len(rows[0])
    raw = b"".join(b"\0" + b"".join(r) for r in rows)
    def ch(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    open(p, "wb").write(b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
                        + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b""))


def vlak(img, w):
    W, H, P = img
    w = w or W
    return [r[:w] for r in P]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("diff", "naast", "zoom"))
    ap.add_argument("files", nargs="+")
    ap.add_argument("--w", type=int, default=225)
    ap.add_argument("--f", type=int, default=3)
    a = ap.parse_args()
    if a.cmd == "diff":
        A, B = (vlak(lees(f), a.w) for f in a.files[:2])
        d = [(x, y) for y in range(min(len(A), len(B))) for x in range(min(len(A[0]), len(B[0]))) if A[y][x] != B[y][x]]
        print(len(d), "pixels verschillend", (min(p[0] for p in d), min(p[1] for p in d), max(p[0] for p in d),
                                              max(p[1] for p in d)) if d else "")
    elif a.cmd == "naast":
        V = [vlak(lees(f), a.w) for f in a.files[1:]]
        H = min(len(v) for v in V)
        wit = [b"\xff\xff\xff"] * 6
        schrijf(a.files[0], [sum(((v[y] + (wit if i < len(V) - 1 else [])) for i, v in enumerate(V)), []) for y in range(H)])
    else:
        V = vlak(lees(a.files[1]), a.w)
        schrijf(a.files[0], [[p for p in r for _ in range(a.f)] for r in V for _ in range(a.f)])


if __name__ == "__main__":
    main()
