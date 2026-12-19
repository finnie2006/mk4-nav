"""Differentiële test voor compressie 0x01 (wegtegels, type 0x00).

Randknopen (P6) in ruwe/zlib-tegels wijzen met (buurpagina, offset) naar de
overeenkomstige randknoop in de buurtegel. Is die buurtegel 0x01-gecodeerd, dan
weten we per verwijzing:
  - de exacte globale coördinaat (gx, gy) van de knoop (gedeeld door beide tegels),
  - dus de verwachte lokale u16-coördinaten in de doeltegel: (g - box0) / 64,
  - en de offset van dat P6-record in de *uitgepakte* doeltegel.
Dit script verzamelt die verwachtingen en zoekt ze in de gecodeerde bytes.

Gebruik: python3 tools/diff01.py [max_bronpagina's]   (vereist work/pages.idx)"""
import sys, os, struct, collections, zlib
sys.path.insert(0, os.path.dirname(__file__))
from cpr import CPR
from walk import load as load_idx
from page0 import Page0, load, s32

UNIT = 64


def p6_records(p):
    off, n = p.tab[6]
    out = []
    for i in range(n):
        x, y, a, nb, o, b = struct.unpack_from(">HHIIHH", p.u, off + 16 * i)
        out.append(dict(i=i, x=x, y=y, a=a, nb=nb, off=o, b=b))
    return out


def collect(c, idx, maxsrc):
    """Verwachtingen per 0x01-doeltegel: {doelblok: [(lx, ly, p6off, bronblok, rec)]}"""
    t0 = {r[0]: r for r in idx if r[1] == 0}
    exp = collections.defaultdict(list)
    nsrc = 0
    for blk, (b, ty, comp, n) in t0.items():
        if comp >> 8 == 1:
            continue
        nsrc += 1
        if nsrc > maxsrc:
            break
        p = Page0(load(c, b, n, comp))
        x0, y0 = p.bbox[0], p.bbox[1]
        for r in p6_records(p):
            tb = (r["nb"] & 0x3fffff00) >> 8 | (r["nb"] >> 30) << 22
            tr = t0.get(tb)
            if not tr or tr[2] >> 8 != 1:
                continue
            gx, gy = x0 + r["x"] * UNIT, y0 + r["y"] * UNIT
            exp[tb].append(dict(gx=gx, gy=gy, p6off=r["off"], src=blk, rec=r))
    return t0, exp


def find_all(buf, pat):
    out, i = [], buf.find(pat)
    while i >= 0:
        out.append(i)
        i = buf.find(pat, i + 1)
    return out


def analyse(c, t0, exp, show=8):
    stats = collections.Counter()
    shown = 0
    for tb, lst in sorted(exp.items(), key=lambda kv: -len(kv[1])):
        b, ty, comp, n = t0[tb]
        raw = c.read(b * 512, n * 512)
        hdr = Page0(raw[:0x74] + bytes(16))      # kop is letterlijk
        x0, y0 = hdr.bbox[0], hdr.bbox[1]
        p6o, p6n = hdr.tab[6]
        for e in lst:
            lx, ly = (e["gx"] - x0), (e["gy"] - y0)
            e["lx"], e["ly"] = lx // UNIT, ly // UNIT
            stats["refs"] += 1
            stats["op_raster"] += (lx % UNIT == 0 and ly % UNIT == 0)
            stats["in_box"] += (0 <= e["lx"] < 0x10000 and 0 <= e["ly"] < 0x10000)
            stats["p6off_in_P6"] += (p6o <= e["p6off"] < p6o + 16 * p6n and (e["p6off"] - p6o) % 16 == 0)
            if not (0 <= e["lx"] < 0x10000 and 0 <= e["ly"] < 0x10000):
                continue
            pair = struct.pack(">HH", e["lx"], e["ly"])
            stats["paar_letterlijk"] += bool(find_all(raw[0x74:], pair))
            stats["x_letterlijk"] += bool(find_all(raw[0x74:], struct.pack(">H", e["lx"])))
            stats["y_letterlijk"] += bool(find_all(raw[0x74:], struct.pack(">H", e["ly"])))
        if shown < show:
            shown += 1
            print(f"doel {tb:#x} n={n} nn={comp & 0xff} box0=({x0},{y0}) P6@{p6o:#x}x{p6n} "
                  f"0x74={raw[0x74]:d},{raw[0x75]:d} refs={len(lst)}")
            for e in sorted(lst, key=lambda e: e["p6off"])[:6]:
                k = (e["p6off"] - p6o) // 16
                print(f"   P6[{k:3d}] off={e['p6off']:#06x} lokaal=({e['lx']:#06x},{e['ly']:#06x}) "
                      f"paar@{[hex(o + 0x74) for o in find_all(raw[0x74:], struct.pack('>HH', e['lx'], e['ly']))][:3]}")
    return stats


if __name__ == "__main__":
    maxsrc = int(sys.argv[1]) if len(sys.argv) > 1 else 3000
    c = CPR()
    idx = load_idx()
    t0, exp = collect(c, idx, maxsrc)
    st = analyse(c, t0, exp)
    print("doeltegels:", len(exp))
    for k, v in st.items():
        print(f"  {k}: {v}")
