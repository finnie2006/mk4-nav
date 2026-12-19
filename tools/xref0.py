#!/usr/bin/env python3
"""Zoek wat er buiten een wegtegel (type 0x00) naar die tegel verwijst, met S4- of S6-offsets.

  python3 tools/xref0.py 599d56 [--out work/ref/xref_599d56.json]

Doorzoekt (uitgepakt) alle pagina's van de types 0x04, 0x0c, 0x0e, 0x10 en 0x17 op de 4-byte
BLOCK_ID `(blok << 8) | aantal` van de tegel, en daarnaast de buurtegels uit S9 en S6 +8:
  0x04   kop +0x0c = BLOCK_ID; record i (10 bytes vanaf +0x10) hoort bij S4-record i
  0x0e   BLOCK_ID, dan u16 S4-offset, u16 aantal (run van segmenten; OpenCarin "S2 +16/+20/+22")
  0x10   BLOCK_ID, u16 S4-offset, u16 vlag
  0x0c   (stad) BLOCK_ID, u16 S4-offset
  0x17   (TMC) BLOCK_ID's met offsets verderop; alleen gemeld, niet geïnterpreteerd
  0x00   buren: S6 +8 = BLOCK_ID, +12 = S6-offset in deze tegel (twin);
         S10/S13 +0 = BLOCK_ID, +4 = S4-offset in deze tegel
Per treffer wordt gecontroleerd of de offset een geldige recordgrens in S4 (of S6) van de tegel is.
Uitvoer: JSON met per verwijzing (type, blok, offset in de uitgepakte pagina, veld, waarde).
Duur: ~10 min (0x0e heeft 78.000 pagina's).
"""
import argparse, collections, json, os, struct, sys, zlib
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from cpr import CPR
from walk import load as load_idx


def unpack(c, b, ty, comp, n):
    raw = c.read(b * 512, n * 512)
    if comp >> 8 == 2:
        return raw[:8] + zlib.decompress(raw[8:])
    if comp >> 8 == 1:
        import dec01
        return bytes(dec01.decode(raw)[0])
    return raw


def find_all(u, pat):
    i = u.find(pat)
    while i >= 0:
        yield i
        i = u.find(pat, i + 1)


def scan(blk, c=None, idx=None, types=(0x04, 0x0c, 0x0e, 0x10, 0x17), progress=True, alleen=None, pagina=None):
    """alleen: verzameling bloknummers die als enige doorzocht hoeven te worden (bijv. uit de ptrscan-cache).
    pagina: functie blok -> uitgepakte inhoud (overlay); standaard uit het image."""
    import tile0edit as T
    c = c or CPR()
    idx = idx or {r[0]: r for r in load_idx()}
    _, ty0, comp0, n0 = idx[blk]
    ptr = (blk << 8) | n0
    pat = struct.pack(">I", ptr)
    t = T.Tile(pagina(blk)) if pagina else T.tile_of(c, idx, blk)
    p4, n4 = t.tab[4]; p6, n6 = t.tab[6]
    ok4 = lambda o: p4 <= o < p4 + 32 * n4 and (o - p4) % 32 == 0
    ok6 = lambda o: p6 <= o < p6 + 16 * n6 and (o - p6) % 16 == 0
    hits, st = [], collections.Counter()
    pages = [r for r in idx.values() if r[1] in types and (alleen is None or r[0] in alleen)]
    for i, (b, ty, comp, n) in enumerate(sorted(pages)):
        if progress and i % 5000 == 0:
            print(f"  {i}/{len(pages)}", file=sys.stderr, flush=True)
        if ty == 0x04 and pagina is None:        # alleen de kop is nodig
            raw = c.read(b * 512, min(n, 2) * 512)
            if comp >> 8 == 2:
                u = raw[:8] + zlib.decompressobj().decompress(raw[8:], 0x20)
            else:
                u = raw
            if u[0x0c:0x10] == pat:
                cnt = struct.unpack_from(">H", u, 0x0a)[0]
                hits.append(dict(type=0x04, blk=b, off=0x0c, veld="kop", aantal=cnt, ok=cnt == n4))
                st["0x04"] += 1
            continue
        try:
            u = pagina(b) if pagina else unpack(c, b, ty, comp, n)
            if ty == 0x04:
                if u[0x0c:0x10] == pat:
                    cnt = struct.unpack_from(">H", u, 0x0a)[0]
                    hits.append(dict(type=0x04, blk=b, off=0x0c, veld="kop", aantal=cnt, ok=cnt == n4))
                    st["0x04"] += 1
                continue
        except Exception as e:
            st[f"fout_{ty:#x}"] += 1
            continue
        for h in find_all(u, pat):
            if h < 8:
                continue
            o, k = struct.unpack_from(">HH", u, h + 4) if h + 8 <= len(u) else (None, None)
            if ty == 0x0e:
                good = o is not None and ok4(o) and o + 32 * max(k, 1) <= p4 + 32 * n4
                hits.append(dict(type=ty, blk=b, off=h, veld="run", s4=o, aantal=k, ok=good))
            elif ty == 0x10:
                hits.append(dict(type=ty, blk=b, off=h, veld="seg", s4=o, vlag=k, ok=o is not None and ok4(o)))
            elif ty == 0x0c:                     # stad: BLOCK_ID + S4-offset (gemeten: 99,9 % geldig)
                hits.append(dict(type=ty, blk=b, off=h, veld="stad", s4=o, ok=o is not None and ok4(o)))
            else:
                hits.append(dict(type=ty, blk=b, off=h, veld="?", w4=o, w6=k))
            st[f"{ty:#04x}"] += 1
    # buurtegels (type 0x00)
    buren = set()
    p9, n9 = t.tab[9]
    for i in range(n9):
        buren.add(struct.unpack_from(">I", t.u, p9 + 8 * i)[0] >> 8)
    for i in range(n6):
        buren.add(struct.unpack_from(">I", t.u, p6 + 16 * i + 8)[0] >> 8)
    buren.discard(blk)
    for nb in sorted(buren):
        if nb not in idx or idx[nb][1] != 0:
            continue
        tn = T.Tile(pagina(nb)) if pagina else T.tile_of(c, idx, nb)
        q6, m6 = tn.tab[6]
        for i in range(m6):
            o = q6 + 16 * i
            if tn.u[o + 8:o + 12] == pat:
                v = struct.unpack_from(">H", tn.u, o + 12)[0]
                hits.append(dict(type=0x00, blk=nb, off=o + 12, veld="S6twin", s6=v, ok=ok6(v)))
                st["0x00_S6"] += 1
        for sec, rs in ((10, 8), (13, 8)):
            q, m = tn.tab[sec]
            for i in range(m):
                o = q + rs * i
                if tn.u[o:o + 4] == pat:
                    v = struct.unpack_from(">H", tn.u, o + 4)[0]
                    hits.append(dict(type=0x00, blk=nb, off=o + 4, veld=f"S{sec}", s4=v, ok=ok4(v)))
                    st[f"0x00_S{sec}"] += 1
    return dict(blk=blk, ptr=ptr, buren=sorted(buren), stats=dict(st), hits=hits)


def snel(src, blk, c=None, idx=None, pagina=None):
    """Zelfde uitkomst als scan(), maar alleen over de pagina's die volgens de ptrscan-cache van src de
    pointer van blk noemen (seconden in plaats van ~10 minuten). De cache moet bij src horen."""
    import ptrscan
    from walk import index_voor
    c = c or CPR(src)
    idx = idx or {r[0]: r for r in index_voor(src)}
    cache = ptrscan.laad(src)
    ptr = (blk << 8) | idx[blk][3]
    return scan(blk, c, idx, progress=False, alleen=set(ptrscan.wie(cache, ptr)), pagina=pagina)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("blk")
    ap.add_argument("--out")
    ap.add_argument("--types", default="4,e,10,17")
    a = ap.parse_args()
    blk = int(a.blk, 16)
    r = scan(blk, types=tuple(int(x, 16) for x in a.types.split(",")))
    out = a.out or os.path.join(HERE, "..", "work", "ref", f"xref_{blk:x}.json")
    json.dump(r, open(out, "w"), indent=1)
    bad = [h for h in r["hits"] if h.get("ok") is False]
    print(f"{blk:#x} (BLOCK_ID {r['ptr']:#010x}): {r['stats']}; ongeldig: {len(bad)}; -> {out}")


if __name__ == "__main__":
    main()
