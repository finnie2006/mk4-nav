#!/usr/bin/env python3
"""Volledige pointerscan: welke pagina's noemen welke paginapointer `(blok << 8) | n`?

Elke pagina van de database (365.339) wordt uitgepakt (ruw, zlib of 0x01 via dec01) en op
**elke byte-offset** (alle vier uitlijningen) doorzocht op 4-byte big-endian waarden die een
geldige paginapointer zijn (een pagina uit work/pages.idx). Per pagina wordt de verzameling
genoemde pointers bewaard (zonder offsets: die bepaalt verplaats.py opnieuw voor de paar pagina's
die ertoe doen). Pagina's die niet uit te pakken zijn, worden apart bewaard: die maken een
verhuizing onveilig.

  python3 tools/ptrscan.py bouw [--src IMG] [--jobs 16] [--basis ORIG]   cache bouwen (work/ref/ptrscan_<naam>.bin)
  python3 tools/ptrscan.py wie 582fe9                       pagina's die de pointer van die pagina noemen

Cache-indeling: magic "PTRS1", u64 imagegrootte, u32 aantal pagina's; per pagina u32 blok,
i32 aantal (−1 = uitpakken mislukt), dan aantal × u32 pointers.
"""
import argparse, array, os, struct, sys, time, zlib
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cpr
from walk import index_voor

MAGIC = b"PTRS1"
_G = {}


def cache_pad(src):
    naam = os.path.splitext(os.path.basename(os.path.realpath(src)))[0]
    return os.path.join(HERE, "..", "work", "ref", f"ptrscan_{naam}.bin")


def uitpakken(c, b, ty, comp, n):
    raw = c.read(b * 512, n * 512)
    if comp >> 8 == 2:
        return raw[:8] + zlib.decompress(raw[8:])
    if comp >> 8 == 1:
        import dec01
        return bytes(dec01.decode(raw)[0])
    return raw


def pointers_in(u, geldig):
    """Alle geldige pointers op elke byte-offset van u."""
    gevonden = set()
    for a in range(4):
        m = (len(u) - a) // 4
        if m <= 0:
            continue
        arr = array.array("I")
        arr.frombytes(u[a:a + 4 * m])
        if sys.byteorder == "little":
            arr.byteswap()
        gevonden |= geldig.intersection(arr)
    return gevonden


def _init(src, basis_src):
    _G["c"] = cpr.CPR(src)
    if basis_src:
        _G["cb"] = cpr.CPR(basis_src)


def _werk(stuk):
    c, geldig = _G["c"], _G["geldig"]
    basis, cb = _G.get("basis"), _G.get("cb")
    uit = []
    for b, ty, comp, n in stuk:
        if (basis is not None and basis.get(b, 0) != 0 and (b + n) * 512 <= cb.db_size
                and c.read(b * 512, n * 512) == cb.read(b * 512, n * 512)):
            uit.append((b, basis[b]))                  # byte-gelijk aan het basisimage: resultaat overnemen
            continue
        try:
            u = uitpakken(c, b, ty, comp, n)
        except Exception:
            uit.append((b, None))
            continue
        uit.append((b, sorted(pointers_in(u, geldig))))
    return uit


def bouw(src, jobs, basis_src=None):
    """Volledige scan. Met basis_src: pagina's die byte-gelijk zijn aan dat (al gescande) image nemen
    het resultaat uit diens cache over; alle andere worden opnieuw uitgepakt en doorzocht."""
    import multiprocessing as mp
    idx = index_voor(src)
    _G["geldig"] = {(b << 8) | n for b, ty, comp, n in idx}
    if basis_src:
        _G["basis"] = {b: (0 if v is None else v) for b, v in laad(basis_src).items()}
    # grote 0x01-tegels door elkaar, zodat de stukken even zwaar zijn
    stukken = [idx[i::4000] for i in range(4000)]
    pad = cache_pad(src)
    os.makedirs(os.path.dirname(pad), exist_ok=True)
    t0 = time.time()
    res, mislukt, klaar = {}, 0, 0
    ctx = mp.get_context("fork")
    with ctx.Pool(jobs, initializer=_init, initargs=(src, basis_src)) as pool:
        for part in pool.imap_unordered(_werk, stukken, chunksize=4):
            for b, ps in part:
                res[b] = ps
                mislukt += ps is None
            klaar += len(part)
            if klaar % 20000 < len(part):
                print(f"\r  {klaar}/{len(idx)} pagina's, {time.time() - t0:.0f} s", end="", file=sys.stderr, flush=True)
    print(file=sys.stderr)
    with open(pad, "wb") as f:
        f.write(MAGIC + struct.pack(">QI", os.path.getsize(src), len(res)))
        for b in sorted(res):
            ps = res[b]
            if ps is None:
                f.write(struct.pack(">Ii", b, -1))
            else:
                f.write(struct.pack(">Ii", b, len(ps)))
                f.write(struct.pack(f">{len(ps)}I", *ps))
    print(f"{len(res)} pagina's gescand in {time.time() - t0:.0f} s, {mislukt} niet uit te pakken -> {pad}", file=sys.stderr)


def laad(src):
    """{blok: frozenset(pointers) of None}. Stopt als de cache niet bij dit image hoort."""
    pad = cache_pad(src)
    d = open(pad, "rb").read()
    if d[:5] != MAGIC:
        sys.exit(f"{pad}: geen ptrscan-cache")
    grootte, aantal = struct.unpack_from(">QI", d, 5)
    if grootte != os.path.getsize(src):
        sys.exit(f"{pad}: cache hoort bij een image van {grootte} bytes, niet bij {src}")
    o, res = 17, {}
    for _ in range(aantal):
        b, k = struct.unpack_from(">Ii", d, o)
        o += 8
        if k < 0:
            res[b] = None
        else:
            res[b] = struct.unpack_from(f">{k}I", d, o)
            o += 4 * k
    return res


def wie(cache, ptr):
    """Pagina's die ptr noemen (inclusief de pagina zelf, via haar kop)."""
    return sorted(b for b, ps in cache.items() if ps is not None and ptr in ps)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("bouw"); p.add_argument("--src", default=cpr.IMG); p.add_argument("--jobs", type=int, default=os.cpu_count())
    p.add_argument("--basis", help="al gescand image; byte-gelijke pagina's nemen het resultaat over")
    p = sub.add_parser("wie"); p.add_argument("blok"); p.add_argument("--src", default=cpr.IMG)
    a = ap.parse_args()
    if a.cmd == "bouw":
        if a.basis and os.path.realpath(a.basis) == os.path.realpath(a.src):
            sys.exit("--basis moet een ander image zijn")
        bouw(a.src, a.jobs, a.basis)
    else:
        idx = {r[0]: r for r in index_voor(a.src)}
        b = int(a.blok, 16)
        ptr = (b << 8) | idx[b][3]
        cache = laad(a.src)
        for x in wie(cache, ptr):
            print(f"{x:#x} type {idx[x][1]:#04x}")
        print(f"niet uit te pakken: {sum(v is None for v in cache.values())}")


if __name__ == "__main__":
    main()
