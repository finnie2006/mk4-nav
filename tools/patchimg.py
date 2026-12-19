#!/usr/bin/env python3
"""Maak een gepatcht schijf-image met aangepaste wegtegels (type 0x00), voor tests in een emulator.

  python3 tools/patchimg.py --out work/img/test.bin --rename 586df4:mercatorlaan="testlaan mk4"
  python3 tools/patchimg.py --out work/img/test.bin --alle-namen "599d2f:test a "

Per --rename BLK:OUD=NIEUW: de pagina op blok BLK wordt uitgepakt (ruw, zlib of 0x01), de
string OUD (precies één keer, tussen nul-bytes) wordt vervangen door NIEUW (even lang, dus geen
verschuivende offsets), en de pagina gaat terug als **zlib (compressie 0x02nn)** in dezelfde blokken.
Pointer, type en lengte (en dus elke verwijzing naar de pagina) blijven gelijk; nn = het aantal
uitgepakte blokken (gelijk aan de lage byte van het oude compressieveld). Past de zlib-stroom niet in
de bestaande blokken, dan stopt het script.

Het bronimage wordt niet gewijzigd: het wordt eerst gekopieerd naar --out (plus een .cue).
Na het schrijven wordt elke pagina via CPR uit het nieuwe image teruggelezen en vergeleken.
Het resultaat bevat HERE-data: alleen lokaal gebruiken (work/ staat in .gitignore).
"""
import argparse, os, shutil, struct, sys, zlib
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cpr
from cpr import CPR
from walk import index_voor


def unpack(c, blk, n, comp):
    raw = c.read(blk * 512, n * 512)
    if comp >> 8 == 2:
        return raw[:8] + zlib.decompress(raw[8:])
    if comp >> 8 == 1:
        import dec01
        return bytes(dec01.decode(raw)[0])
    return raw


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--src", default=cpr.IMG)
    ap.add_argument("--out", required=True)
    ap.add_argument("--rename", action="append", default=[], metavar="BLK:OUD=NIEUW")
    ap.add_argument("--alle-namen", action="append", default=[], metavar="BLK:TEKST",
                    help="vervang elke straatnaam (>= 4 tekens) van de tegel door TEKST, herhaald tot dezelfde lengte")
    a = ap.parse_args()
    if not a.rename and not a.alle_namen:
        sys.exit("geef --rename en/of --alle-namen")
    if os.path.abspath(a.out) == os.path.abspath(a.src):
        sys.exit("--out mag niet het bronimage zijn")
    idx = {r[0]: r for r in index_voor(a.src)}
    c = CPR(a.src)
    edits = {}                                   # blok -> lijst (offset, oud, nieuw)
    pages = {}
    for spec in a.rename + a.alle_namen:
        b, rest = spec.split(":", 1)
        blk = int(b, 16)
        _, ty, comp, n = idx[blk]
        if ty != 0:
            sys.exit(f"{blk:#x} is geen wegtegel (type {ty:#x})")
        if blk not in pages:
            pages[blk] = unpack(c, blk, n, comp)
        u = pages[blk]
        E = edits.setdefault(blk, [])
        if spec in a.rename:
            old, new = rest.split("=", 1)
            o = b"\0" + old.encode("latin-1") + b"\0"
            if len(old) != len(new):
                sys.exit(f"{old!r} en {new!r} zijn niet even lang")
            if u.count(o) != 1:
                sys.exit(f"{old!r} staat {u.count(o)} keer in {blk:#x} (moet 1 zijn)")
            E.append((u.index(o) + 1, old, new))
        else:
            from page0 import Page0              # namen via P4 +0x1a -> P2 -> naamoffset
            p = Page0(u)
            p2, n2 = p.tab[2]
            offs = set()
            for ln in p.lines():
                r2 = struct.unpack_from(">H", ln["raw"], 0x1a)[0]
                if p2 <= r2 < p2 + 10 * n2:
                    offs.add(struct.unpack_from(">H", u, r2)[0])
            for o in sorted(offs):
                if o >= len(u) or o < 0x74:
                    continue
                e = u.index(0, o)
                old = u[o:e].decode("latin-1")
                if len(old) >= 4 and old.isprintable():
                    E.append((o, old, (rest * (len(old) // len(rest) + 1))[:len(old)]))
    nieuw = {}
    for blk, E in edits.items():
        u2 = bytearray(pages[blk])
        for o, old, new in E:
            assert u2[o:o + len(old)] == old.encode("latin-1")
            u2[o:o + len(old)] = new.encode("latin-1")
        nieuw[blk] = bytes(u2)
        print(f"{blk:#x}: {len(E)} namen vervangen (bijv. {E[0][1]!r} -> {E[0][2]!r})")
    c.f.close()
    schrijf(a.src, a.out, nieuw, idx)


def kleinste_zlib(data):
    """Kleinste zlib-stroom (standaard formaat, 32K-venster) over een paar instellingen van zlib zelf.
    Elke geldige stroom pakt identiek uit; de keuze verandert alleen de lengte."""
    best = zlib.compress(data, 9)
    for mem in (8, 9):
        for strat in (zlib.Z_DEFAULT_STRATEGY, zlib.Z_FILTERED):
            co = zlib.compressobj(9, zlib.DEFLATED, 15, mem, strat)
            z = co.compress(data) + co.flush()
            if len(z) < len(best):
                best = z
    assert zlib.decompress(best) == data
    return best


def pack(blk, u, idx):
    """Pak een uitgepakte pagina in voor de bestaande blokken van blk. Geeft (pagina, compveld,
    lengte) of gooit ValueError als het niet past.
    Wegtegels (type 0x00) die al 0x01 waren gaan eerst als 0x01 (tools/enc01.py), daarna als zlib;
    al het andere eerst als zlib en (alleen type 0x00) daarna als 0x01."""
    _, ty, comp, n = idx[blk]
    if ty != 0:
        return pack_zlib(blk, u, idx)
    volgorde = (pack_01, pack_zlib) if comp >> 8 == 1 else (pack_zlib, pack_01)
    fouten = []
    for f in volgorde:
        try:
            return f(blk, u, idx)
        except ValueError as e:
            fouten.append(str(e))
    raise ValueError("; ".join(fouten))


def pack_01(blk, u, idx):
    """Pak een wegtegel in als 0x01 (0x01nn) in de bestaande blokken. Zie tools/enc01.py."""
    import enc01
    _, ty, comp, n = idx[blk]
    if len(u) % 512:
        raise ValueError(f"{blk:#x}: uitgepakte lengte {len(u)} is geen veelvoud van 512")
    try:
        raw, m = enc01.encode0(u, blokken=n)
    except enc01.EncodeError as e:
        raise ValueError(f"{blk:#x}: 0x01 {e}")
    return raw, struct.unpack_from(">H", raw, 6)[0], m["bytes"] - 8


def pack_zlib(blk, u, idx):
    """Pak een uitgepakte pagina als zlib (0x02nn) in voor de bestaande blokken van blk.
    nn = aantal uitgepakte blokken (len(u) / 512; mag groeien)."""
    _, ty, comp, n = idx[blk]
    u2 = bytearray(u)
    if len(u2) % 512:
        raise ValueError(f"{blk:#x}: uitgepakte lengte {len(u2)} is geen veelvoud van 512")
    units = len(u2) // 512
    if units > 0xff:
        raise ValueError(f"{blk:#x}: {units} uitgepakte blokken past niet in het compressieveld")
    u2[6:8] = struct.pack(">H", 0x200 | units)
    z = kleinste_zlib(bytes(u2[8:]))
    room = n * 512 - 8
    if len(z) > room:
        raise ValueError(f"{blk:#x}: zlib {len(z)} bytes past niet in {room}")
    return bytes(u2[:8]) + z + b"\0" * (room - len(z)), 0x200 | units, len(z)


def schrijf(src, out, nieuw, idx=None, rauw=None, quiet=False):
    """Schrijf pagina's in een kopie van src.

    nieuw: {blok: uitgepakte bytes} -> via pack() (zlib 0x02nn of, bij wegtegels, 0x01) terug in dezelfde blokken;
    rauw:  {blok: paginabytes}      -> letterlijk (bijv. een in-place gepatchte 0x01-pagina);
           de lengte moet gelijk zijn aan het aantal blokken x 512 en de eerste 4 bytes (pointer) gelijk.
    Pointer, type en aantal blokken blijven gelijk, dus elke BLOCK_ID-verwijzing blijft geldig. Stopt
    als iets niet past (vóór het kopiëren). Kopieert src naar out als out nog niet bestaat (anders
    wordt out verder gepatcht) en schrijft een .cue. Leest daarna elke pagina via CPR terug."""
    if os.path.abspath(out) == os.path.abspath(src):
        sys.exit("--out mag niet het bronimage zijn")
    idx = idx or {r[0]: r for r in index_voor(src)}
    patches = []
    for blk, u in nieuw.items():
        _, ty, comp, n = idx[blk]
        try:
            page, cf, zl = pack(blk, u, idx)
        except ValueError as e:
            sys.exit(str(e))
        patches.append((blk, n, cf, page, bytes(u[:6]) + struct.pack(">H", cf) + bytes(u[8:])))
        if not quiet:
            soort = "zlib" if cf >> 8 == 2 else "0x01"
            print(f"{blk:#x} (type {ty:#x}): compressie {comp:#06x} -> {cf:#06x}, {soort} {zl}/{n * 512 - 8} bytes")
    for blk, page in (rauw or {}).items():
        _, ty, comp, n = idx[blk]
        if len(page) != n * 512 or int.from_bytes(page[:4], "big") >> 8 != blk:
            sys.exit(f"{blk:#x}: rauwe pagina heeft de verkeerde lengte of pointer")
        patches.append((blk, n, struct.unpack_from(">H", page, 6)[0], bytes(page), None))
        if not quiet:
            print(f"{blk:#x} (type {ty:#x}): rauw geschreven (compressie {comp:#06x} ongewijzigd)")
    if not os.path.exists(out):
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        print(f"kopieer image naar {out} ...", flush=True)
        shutil.copyfile(src, out)
    elif os.path.getsize(out) != os.path.getsize(src):
        sys.exit("--out bestaat al maar heeft een andere grootte")
    cout = CPR(out)
    with open(out, "r+b") as f:
        for blk, n, cf, page, u2 in patches:
            f.seek(cout.img_offset(blk * 512))
            f.write(page)
    cue = os.path.splitext(out)[0] + ".cue"
    open(cue, "w").write(f'FILE "{os.path.basename(out)}" BINARY\n  TRACK 01 MODE1/2048\n    INDEX 01 00:00:00\n')

    # controle: teruglezen uit het nieuwe image
    c2 = CPR(out)
    for blk, n, cf, page, u2 in patches:
        ty, cf2, raw = c2.page((blk << 8) | n)
        assert raw == page and cf2 == cf
        if u2 is not None:
            if cf >> 8 == 2:
                assert raw[:8] + zlib.decompress(raw[8:]) == u2
            else:
                import dec01
                assert bytes(dec01.decode(raw)[0]) == u2
        # de pagina na deze moet nog op zijn plek staan
        if (blk + n) * 512 + 4 <= c2.db_size:
            nxt = c2.read((blk + n) * 512, 4)
            assert int.from_bytes(nxt, "big") >> 8 == blk + n, "volgende pagina niet gevonden"
    print(f"klaar: {out} (+ {os.path.basename(cue)}); {len(patches)} pagina('s) gecontroleerd")


if __name__ == "__main__":
    main()
