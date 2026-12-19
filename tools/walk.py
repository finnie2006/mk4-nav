"""Pagina-walker: loopt sequentieel door de hele .cpr-database en indexeert elke pagina.

Een pagina op blok b begint met u32 (b<<8 | n). De walker springt n blokken verder.
Blokken waar geen geldige kop staat, worden als 'gat' geteld en blok-voor-blok
overgeslagen tot de volgende geldige kop.

Uitvoer:
  work/pages.idx  : records van 12 bytes (>IHHI): blok, type, compressie, n_blokken
  stdout          : statistiek per paginatype en per sectie

Gebruik: python3 tools/walk.py
"""
import os, struct, sys, collections
sys.path.insert(0, os.path.dirname(__file__))
from cpr import CPR, DB_SIZE

BLK = 512
NBLK = DB_SIZE // BLK
CHUNK = 64 * 1024 * 1024          # 64 MiB per leesactie
REC = struct.Struct(">IHHI")


def sections(c):
    """Sectietabel uit blok 0: lijst van (id, A, B, C)."""
    h = c.read(0x220, 0x190)
    out = []
    for o in range(0, len(h), 16):
        A, B, C, sid = struct.unpack_from(">IIIH", h, o)
        out.append((sid, A, B, C))
    return out


def walk(c, out_path):
    pages = 0
    gaps = []                      # (startblok, aantal)
    gap_start = None
    b = 0
    buf_start, buf = 0, b""
    with open(out_path, "wb") as out:
        while b < NBLK:
            off = b * BLK
            if off + 8 > buf_start + len(buf):
                buf_start = off
                buf = c.read(off, min(CHUNK, DB_SIZE - off))
                sys.stderr.write(f"\r{off/DB_SIZE*100:5.1f}%  pagina's {pages}")
            ptr, typ, comp = struct.unpack_from(">IHH", buf, off - buf_start)
            n = ptr & 0xff
            if ptr >> 8 == b and n:
                if gap_start is not None:
                    gaps.append((gap_start, b - gap_start)); gap_start = None
                out.write(REC.pack(b, typ, comp, n))
                pages += 1
                b += n
            else:
                if gap_start is None:
                    gap_start = b
                b += 1
        if gap_start is not None:
            gaps.append((gap_start, NBLK - gap_start))
    sys.stderr.write("\n")
    return pages, gaps


def load(path="work/pages.idx"):
    data = open(path, "rb").read()
    return [REC.unpack_from(data, i) for i in range(0, len(data), REC.size)]


def stats(idx, secs, gaps):
    by_type = collections.defaultdict(lambda: [0, 0, 0, 0])   # n, blokken, zlib, uitgepakt
    comps = collections.Counter()
    for blk, typ, comp, n in idx:
        s = by_type[typ]
        s[0] += 1; s[1] += n
        if comp >> 8 == 2:
            s[2] += 1; s[3] += (comp & 0xff) * BLK - 8
        else:
            s[3] += n * BLK - 8
        comps[comp >> 8] += 1
    print(f"pagina's: {len(idx)}, gaten: {len(gaps)} ({sum(g[1] for g in gaps)} blokken)")
    print("compressie (hoge byte):", dict(comps))
    print(f"{'type':>5} {'aantal':>9} {'blokken':>9} {'MiB':>7} {'zlib':>9} {'MiB uitg.':>9}")
    for t in sorted(by_type):
        a, bl, z, u = by_type[t]
        print(f"{t:#5x} {a:9d} {bl:9d} {bl*BLK/2**20:7.1f} {z:9d} {u/2**20:9.1f}")
    # sectie-check: welke types komen voor binnen [B, C] van elke sectie
    print("\nsecties (id: bereik → types):")
    blks = [r[0] for r in idx]
    import bisect
    for sid, A, B, C in sorted(secs, key=lambda s: s[2]):
        lo = bisect.bisect_left(blks, B >> 8)
        hi = bisect.bisect_right(blks, C >> 8)
        cnt = collections.Counter(idx[i][1] for i in range(lo, hi))
        a = f" A=blk {A>>8:#x}" if A else ""
        print(f"  {sid:3d}: {B>>8:#9x}..{C>>8:#9x}{a}  {hi-lo:8d} p  {dict(cnt)}")
    if gaps:
        print("\neerste gaten:", [(hex(s), n) for s, n in gaps[:20]])


if __name__ == "__main__":
    c = CPR()
    os.makedirs("work", exist_ok=True)
    pages, gaps = walk(c, "work/pages.idx")
    stats(load(), sections(c), gaps)
