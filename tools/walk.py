"""Pagina-walker: loopt sequentieel door de hele .cpr-database en indexeert elke pagina.

Een pagina op blok b begint met u32 (b<<8 | n). De walker springt n blokken verder.
Blokken waar geen geldige kop staat, worden als 'gat' geteld en blok-voor-blok
overgeslagen tot de volgende geldige kop.

Uitvoer:
  work/pages.idx  : records van 12 bytes (>IHHI): blok, type, compressie, n_blokken
  stdout          : statistiek per paginatype en per sectie

Gebruik: python3 tools/walk.py                    (origineel -> work/pages.idx)
         python3 tools/walk.py --src work/img/x.bin  (ander image -> work/ref/pages_x.idx, zie index_voor)
"""
import argparse, os, struct, sys, collections
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cpr
from cpr import CPR

BLK = 512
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


def walk(c, out_path, start=0, eind=None):
    """Loop van blok `start` tot `eind` (standaard: het eind van DB_1 in dit image)."""
    DB_SIZE = c.db_size
    NBLK = eind or c.n_blokken
    pages = 0
    gaps = []                      # (startblok, aantal)
    gap_start = None
    b = start
    buf_start, buf = 0, b""
    with open(out_path, "ab" if start else "wb") as out:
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


def load(path=os.path.join(HERE, "..", "work", "pages.idx")):
    data = open(path, "rb").read()
    return [REC.unpack_from(data, i) for i in range(0, len(data), REC.size)]


def index_voor(src):
    """Pagina-index van een willekeurig image (lijst (blok, type, comp, n)).

    Het origineel: work/pages.idx. Een ander image (een kopie met gepatchte of verhuisde pagina's):
    work/ref/pages_<naam>.idx, opnieuw gemaakt als hij ontbreekt of ouder is dan het image. Snel pad:
    elke pagina uit de originele index moet in dit image nog met dezelfde eigen pointer beginnen
    (type en compressieveld worden uit dit image gelezen); daarna wordt vanaf het oude eind van DB_1
    verder gelopen tot het eind van DB_1 in dit image. Klopt één kop niet, dan volgt een volledige walk."""
    if os.path.realpath(src) == os.path.realpath(cpr.IMG):
        return load()
    naam = os.path.splitext(os.path.basename(os.path.realpath(src)))[0]
    pad = os.path.join(HERE, "..", "work", "ref", f"pages_{naam}.idx")
    if os.path.exists(pad) and os.path.getmtime(pad) >= os.path.getmtime(src):
        return load(pad)
    os.makedirs(os.path.dirname(pad), exist_ok=True)
    c = CPR(src)
    orig = load()
    eind_orig = orig[-1][0] + orig[-1][3]
    tmp = pad + ".tmp"
    snel = c.n_blokken >= eind_orig
    if snel:
        with open(tmp, "wb") as out:
            for b, ty, comp, n in orig:
                ptr, ty2, comp2 = struct.unpack(">IHH", c.read(b * BLK, 8))
                if ptr != (b << 8) | n:
                    snel = False
                    break
                out.write(REC.pack(b, ty2, comp2, n))
    if snel:
        walk(c, tmp, start=eind_orig)
    else:
        print(f"{src}: kop wijkt af van de originele index, volledige walk", file=sys.stderr)
        walk(c, tmp)
    os.replace(tmp, pad)
    return load(pad)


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


def verhuiskaart(src):
    """{oud blok: nieuw blok} voor wegtegels (type 0) die in dit image achter het oude eind van DB_1 staan.

    Een nieuwe tegel hoort bij de originele tegel (work/tiles0.pkl) met precies dezelfde bbox (kop +0x44).
    Bij meerdere nieuwe pagina's voor dezelfde tegel telt de laatste. Geen of meer dan één originele
    tegel met die bbox: ValueError (dan is niet zeker welke tegel vervangen is)."""
    import pickle, zlib
    idx = index_voor(src)
    orig = load()
    eind = orig[-1][0] + orig[-1][3]
    nieuw = [r for r in idx if r[0] >= eind and r[1] == 0]
    if not nieuw:
        return {}
    T = pickle.load(open(os.path.join(HERE, "..", "work", "tiles0.pkl"), "rb"))
    per_bbox = collections.defaultdict(list)
    for t in T:
        per_bbox[t[3:7]].append(t[0])
    c = CPR(src)
    kaart = {}
    for b, ty, comp, n in nieuw:
        raw = c.read(b * BLK, n * BLK)
        u = raw[:8] + zlib.decompressobj().decompress(raw[8:], 0x60) if comp >> 8 == 2 else raw
        bb = struct.unpack_from(">iiii", u, 0x44)
        kand = per_bbox.get(bb, [])
        if len(kand) != 1:
            raise ValueError(f"nieuwe tegel {b:#x}: {len(kand)} originele tegels met dezelfde bbox")
        kaart[kand[0]] = b
    return kaart


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=cpr.IMG)
    a = ap.parse_args()
    if os.path.realpath(a.src) == os.path.realpath(cpr.IMG):
        c = CPR()
        os.makedirs("work", exist_ok=True)
        pages, gaps = walk(c, "work/pages.idx")
        stats(load(), sections(c), gaps)
    else:
        idx = index_voor(a.src)
        print(f"{len(idx)} pagina's, laatste {idx[-1][0]:#x} ({idx[-1][3]} blokken)")
