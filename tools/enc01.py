#!/usr/bin/env python3
"""Encoder voor compressie 0x01 van wegtegels (type 0x00): het spiegelbeeld van dec01.decode0.

Elke keuze die de decoder (en dus de firmware) leest, wordt hier gemaakt zó dat decode0 precies de
gegeven uitgepakte pagina teruggeeft. Vrije keuzes van de encoder:
  - b74 / b75: bitbreedtes (veld P4+0x0c en de xy-delta's) staan in de stroom, niet in de pagina;
    we nemen de breedte met de kortste stroom;
  - de zes woordenboeken van het tekstblok (gretig gekozen op bitwinst; 0 woorden mag ook);
  - "kopieer van vorige" waar dat kan, anders het veld zelf.
De decoder leest een paar bits die hij weggooit (P0 modus 0x14); die schrijven we als 0.

Controle zit ingebouwd: encode0() pakt het resultaat meteen weer uit met dec01.decode0 en eist
byte-gelijkheid. Bytes die de decoder nooit schrijft (vulruimte) moeten 0 zijn, anders faalt het.

  python3 tools/enc01.py rt 582fe9 [meer blokken]     round-trip op ongewijzigde tegels uit het image
  python3 tools/enc01.py rt --sample 300              steekproef over alle 0x01-wegtegels
"""
import argparse, random, struct, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dec01
from dec01 import SZ, BLK, bits


class EncodeError(ValueError):
    pass


class BitWriter:
    def __init__(self):
        self.v = 0
        self.n = 0

    def w(self, n, v):
        if n <= 0:
            if v:
                raise EncodeError(f"waarde {v} in 0 bits")
            return
        if v < 0 or v >> n:
            raise EncodeError(f"waarde {v:#x} past niet in {n} bits")
        self.v = (self.v << n) | v
        self.n += n

    def bytes(self):
        pad = (-self.n) % 8
        return (self.v << pad).to_bytes((self.n + pad) // 8, "big")


def _h(u, o):
    return struct.unpack_from(">H", u, o)[0]


def _tekst_codes():
    """byte -> (bits, waarde) voor de directe codes van het tekstblok (zonder woordenboek)."""
    T1, T2, T3, T7 = dec01.tables()
    code = {}
    for c in range(0x27, 0x80):                        # 2 + 7 bits letterlijk
        code[c] = (9, (3 << 7) | c)
    for v, c in enumerate(T7):                         # 2 + 7 bits, v < 0x1c
        code.setdefault(c, (9, (3 << 7) | v))
    for tab, kop, w in ((T3, 2, 3), (T2, 1, 2), (T1, 0, 1)):   # kortste wint
        for v, c in enumerate(tab):
            if 2 + w <= code.get(c, (99,))[0]:
                code[c] = (2 + w, (kop << w) | v)
    return code


_CODES = None


def _parse(txt, dic, code):
    """Kortste ontleding van txt met directe codes en woordenboekwoorden (DP). Geeft (bits, lijst)."""
    n = len(txt)
    INF = 1 << 60
    best = [INF] * (n + 1)
    keus = [None] * (n + 1)
    best[n] = 0
    for i in range(n - 1, -1, -1):
        c = code.get(txt[i])
        if c and c[0] + best[i + 1] < best[i]:
            best[i], keus[i] = c[0] + best[i + 1], (1, c)
        for k, wd in enumerate(dic):
            L = len(wd)
            if L and txt.startswith(wd, i) and 9 + best[i + L] < best[i]:
                best[i], keus[i] = 9 + best[i + L], (L, (9, (3 << 7) | (0x21 + k)))
    if best[0] >= INF:
        bad = sorted({b for b in txt if b not in code})
        raise EncodeError(f"teken(s) {bad} niet te coderen in 0x01-tekst")
    out, i = [], 0
    while i < n:
        L, c = keus[i]
        out.append(c)
        i += L
    return best[0], out


def _kies_woorden(txt, code):
    """Gretig: tot 6 woordenboekwoorden (1..31 bytes, alle bytes < 0x80) met de grootste winst."""
    dic = []
    huidig, _ = _parse(txt, dic, code)
    for _ in range(6):
        kand = {}
        for L in range(2, 16):
            for i in range(len(txt) - L + 1):
                s = txt[i:i + L]
                if max(s) < 0x80 and s not in kand:
                    kand[s] = txt.count(s)
        # voorselectie op een ruwe schatting, dan exact met de DP
        def ruw(s):
            return kand[s] * (sum(code.get(b, (9,))[0] for b in s) - 9) - (5 + 7 * len(s))
        top = sorted((s for s in kand if kand[s] > 1), key=ruw, reverse=True)[:40]
        # tekens die alleen via een woordenboek kunnen (0x1c..0x26 zonder tabelcode)
        top += [bytes([b]) for b in set(txt) if b not in code and b < 0x80 and bytes([b]) not in dic]
        beste, bw = None, huidig
        for s in top:
            try:
                b, _ = _parse(txt, dic + [s], code)
            except EncodeError:
                continue
            b += 5 + 7 * len(s)
            if b < bw:
                beste, bw = s, b
        if beste is None:
            break
        dic.append(beste)
        huidig = bw - (5 + 7 * len(beste))
    return dic


_TCACHE = {}


def _strings(bw, u, rng, W):
    """Schrijf een tekstblok. De codering hangt niet af van b74/b75 en wordt per inhoud bewaard."""
    global _CODES
    if rng is None:
        bw.w(W, 0); bw.w(W, 0)
        return
    s, e = rng
    if not 0 < s <= e < len(u):
        raise EncodeError(f"tekstbereik {s}..{e} ongeldig")
    if _CODES is None:
        _CODES = _tekst_codes()
    txt = bytes(u[s:e + 1])
    if txt not in _TCACHE:
        dic = _kies_woorden(txt, _CODES)
        _TCACHE.clear()
        _TCACHE[txt] = (dic, _parse(txt, dic, _CODES)[1])
    dic, codes = _TCACHE[txt]
    bw.w(W, s); bw.w(W, e)
    for k in range(6):
        wd = dic[k] if k < len(dic) else b""
        bw.w(5, len(wd))
        for b in wd:
            bw.w(7, b)
    for n, v in codes:
        bw.w(n, v)


def _kies_breedtes(u):
    """b74 (veld P4+0x0c) en b75 (xy-delta's van P5/P6/P7) los van elkaar op minimale bitkosten."""
    P = [(_h(u, 8 + 4 * k), _h(u, 8 + 4 * k + 2)) for k in range(15)]
    v0c = [_h(u, P[4][0] + SZ["p4"] * i + 0x0c) for i in range(P[4][1])]
    b74 = min(range(17), key=lambda b: sum(1 + (b if v >> b == 0 else 16) for v in v0c))
    ds = []
    for k, size in ((5, SZ["p5"]), (6, SZ["p6"]), (7, SZ["p7"])):
        off, n = P[k]
        for i in range(1, n):
            o = off + size * i
            for f in (0, 2):
                ds.append((_h(u, o + f) - _h(u, o - size + f)) & 0xffff)
    def kost(b):
        t = 0
        for d in ds:
            t += 1 + b if d >> b == 0 else (2 + b if ((-d) & 0xffff) >> b == 0 else 18)
        return t
    b75 = min(range(17), key=kost)
    return b74, b75


def tekstbereik(u):
    """Tekstblok zoals de originele tegels het hebben: van het eind van de laatste tabel tot en met
    de nul na de laatste niet-nul byte. None als er geen tekst is."""
    P = [struct.unpack_from(">HH", u, 8 + 4 * k) for k in range(15)]
    size = dict(enumerate([SZ["p012"]] * 3 + [SZ["p3"], SZ["p4"], SZ["p5"], SZ["p6"], SZ["p7"],
                                                 0, SZ["p9"], SZ["p10"], SZ["p11"], SZ["p12"],
                                                 SZ["p13"], SZ["p14"]]))
    eind = SZ["hdr"]
    for k, (o, n) in enumerate(P):
        extra = 1 if k in (3, 4) else 0
        if size[k]:
            eind = max(eind, o + size[k] * (n + extra))
    laatste = len(u) - 1
    while laatste >= eind and u[laatste] == 0:
        laatste -= 1
    if laatste < eind:
        return None
    return eind, min(laatste + 1, len(u) - 1)


def _stroom(u, version, d16, b74, b75, rng):
    """Bouw de bitstroom (na de letterlijke delen) voor vaste b74/b75. Geeft bytes."""
    nn = len(u) // BLK
    W = bits(nn * BLK)
    P = [(_h(u, 8 + 4 * k), _h(u, 8 + 4 * k + 2)) for k in range(15)]
    wP2 = bits(P[2][1]); wP4 = bits(P[4][1] + 1); wP7 = bits(P[7][1] + 1)
    wP10 = bits(P[10][1] + 1); wP11 = bits(P[11][1] + 1); wP12 = bits(P[12][1] + 1)
    bw = BitWriter()
    w = bw.w
    h = lambda o: _h(u, o)

    def recs(k, size, extra=0):
        off, n = P[k]
        return [off + size * i for i in range(n + extra)]

    def idx(v, k, size, width, wat):
        d = v - P[k][0]
        if d < 0 or d % size or (d // size) >> width:
            raise EncodeError(f"{wat}: {v:#x} is geen geldige verwijzing in P{k}")
        return d // size

    def even(v, width, wat):
        if v & 1 or (v >> 1) >> width:
            raise EncodeError(f"{wat}: {v:#x} niet even of te groot voor {width}+1 bits")
        return v >> 1

    # P0 modus 0x14
    for o in recs(0, SZ["p012"]):
        w(1, 0)
        w(W, h(o))
    # P1, P2 modus 0x14
    for k in (1, 2):
        prev = None
        for o in recs(k, SZ["p012"]):
            if prev is not None and u[o + 2:o + 6] == u[prev + 2:prev + 6]:
                w(1, 0)
            else:
                w(1, 1); w(W, h(o + 2)); w(W - 1, even(h(o + 4), W - 1, f"P{k}+4"))
            w(W, h(o))
            prev = o
    # P4 modus 0x14
    st6 = st8 = 1
    X = SZ["p4x"]
    cur = bytearray(SZ["p4"])                       # wat de decoder op dit moment in het record heeft
    prev = None
    for o in recs(4, SZ["p4"]):
        if prev is not None:
            cur = bytearray(u[prev:prev + SZ["p4"]])
        r = u[o:o + SZ["p4"]]
        blok1 = (0x12, 0x13, 0x14, 0x15, X + 4, X + 5)
        if any(r[i] != cur[i] for i in blok1):
            w(1, 1)
            w(wP10, idx(h(o + 0x12), 10, SZ["p10"], wP10, "P4+12"))
            w(wP12, idx(h(o + 0x14), 12, SZ["p12"], wP12, "P4+14"))
            w(wP11, idx(h(o + X + 4), 11, SZ["p11"], wP11, "P4+1e"))
        else:
            w(1, 0)
        blok2 = (0x0a, 0x0b, 0x10, 0x11, X + 2, X + 3)
        if any(r[i] != cur[i] for i in blok2):
            w(1, 1)
            w(8, r[0x0a]); w(8, r[0x0b]); w(8, r[0x10]); w(8, r[0x11]); w(16, h(o + X + 2))
        else:
            w(1, 0)
        w(W - 1, even(h(o), W - 1, "P4+0"))
        w(W - 1, even(h(o + 2), W - 1, "P4+2"))
        if h(o + 4) == st6:
            w(1, 0)
        else:
            w(1, 1); st6 = h(o + 4); w(wP7, idx(st6, 7, SZ["p7"], wP7, "P4+4"))
        for f in (6, 8):
            v = h(o + f)
            if v == 0:
                w(wP4, P[4][1])
            else:
                i = idx(v, 4, SZ["p4"], wP4, f"P4+{f}")
                if i == P[4][1]:
                    raise EncodeError("P4-verwijzing naar de sentinel is niet te coderen")
                w(wP4, i)
        v = h(o + 0x0c)
        if v >> b74 == 0:
            w(1, 0); w(b74, v)
        else:
            w(1, 1); w(16, v)
        w(8, r[0x0e]); w(8, r[0x0f])
        if h(o + X) == st8:
            w(1, 0)
        else:
            w(1, 1); st8 = h(o + X); w(wP2, idx(st8, 2, SZ["p012"], wP2, "P4+1a"))
        prev = o
    o = P[4][0] + P[4][1] * SZ["p4"]               # sentinel
    if prev is not None:
        if u[o + 0x12:o + 0x16] == u[prev + 0x12:prev + 0x16] and u[o + X + 4:o + X + 6] == u[prev + X + 4:prev + X + 6]:
            w(1, 0)
        else:
            w(1, 1)
            w(wP10, idx(h(o + 0x12), 10, SZ["p10"], wP10, "S+12"))
            w(wP12, idx(h(o + 0x14), 12, SZ["p12"], wP12, "S+14"))
            w(wP11, idx(h(o + X + 4), 11, SZ["p11"], wP11, "S+1e"))
    if h(o + 4) == st6:
        w(1, 0)
    else:
        w(1, 1); st6 = h(o + 4); w(wP7, idx(st6, 7, SZ["p7"], wP7, "S+4"))

    def xy(o, prev):
        if prev is None:
            w(16, h(o)); w(16, h(o + 2))
            return
        for f in (0, 2):
            d = (h(o + f) - h(prev + f)) & 0xffff
            if d >> b75 == 0:
                w(1, 0); w(b75, d)
            elif ((-d) & 0xffff) >> b75 == 0:
                w(1, 1); w(1, 0); w(b75, (-d) & 0xffff)
            else:
                w(1, 1); w(1, 1); w(16, h(o + f))

    tw = 14 if d16 < 9 else 16
    for k, size in ((5, SZ["p5"]), (6, SZ["p6"])):
        prev = None
        for o in recs(k, size):
            if prev is not None and u[o + 6:o + 8] == u[prev + 6:prev + 8]:
                w(1, 0)
            else:
                w(1, 1); w(8, u[o + 6]); w(3, u[o + 7])
            xy(o, prev)
            w(wP4, idx(h(o + 4), 4, SZ["p4"], wP4, f"P{k}+4"))
            if k == 6:
                w(32, struct.unpack_from(">I", u, o + 8)[0])
                w(tw, h(o + 12))
            prev = o
    prev = None
    for o in recs(7, SZ["p7"]):
        xy(o, prev)
        w(3, u[o + 4])
        prev = o
    for o in recs(11, SZ["p11"]):
        w(W, h(o)); w(W, h(o + 2)); w(1, h(o + 4))
    _strings(bw, u, rng[0], W)
    p4 = recs(4, SZ["p4"])
    if version > 0x14:
        wP13 = bits(P[13][1] + 1)
        prev = None
        for o in recs(0, SZ["p012"]):
            if prev is not None and version >= 0x15 and h(o + 2) == h(prev + 2):
                w(1, 0)
            else:
                w(1, 1); w(16, h(o + 2))
            prev = o
        prev = None
        for o in p4 + [P[4][0] + P[4][1] * SZ["p4"]]:
            if prev is not None and h(o + 0x16) == h(prev + 0x16):
                w(1, 0)
            else:
                w(1, 1); w(wP13, idx(h(o + 0x16), 13, SZ["p13"], wP13, "P4+16"))
            prev = o
        for o in recs(13, SZ["p13"]):
            w(32, struct.unpack_from(">I", u, o)[0])
            w(W, h(o + 4)); w(8, u[o + 6]); w(8, u[o + 7])
    if version > 0x16:
        off, n = P[14]
        prev = None
        for o in range(off, off + SZ["p14"] * n, SZ["p14"]):
            for a, b, width in ((0, 2, W), (2, 3, 8), (3, 4, 5)):
                v = int.from_bytes(u[o + a:o + b], "big")
                if prev is not None and u[o + a:o + b] == u[prev + a:prev + b]:
                    w(1, 0)
                else:
                    w(1, 1); w(width, v)
            prev = o
        d3 = d4 = s3 = s4 = 0
        for o in recs(2, SZ["p012"]):
            for f in (6, 8):
                d = (h(o + f) - (s3 if f == 6 else s4)) & 0xffff
                if d == (d3 if f == 6 else d4):
                    w(1, 0)
                else:
                    w(1, 1); w(W - 1, even(d, W - 1, f"P2+{f} (delta)"))
                    if f == 6: d3 = d
                    else: d4 = d
                if f == 6: s3 = h(o + 6)
                else: s4 = h(o + 8)
        for o in recs(1, SZ["p012"]):
            w(W - 1, even(h(o + 6), W - 1, "P1+6")); w(W - 1, even(h(o + 8), W - 1, "P1+8"))
        for o in recs(0, SZ["p012"]):
            w(W - 1, even(h(o + 4), W - 1, "P0+4"))
        for extra in rng[1:3]:
            if extra:
                w(1, 1); _strings(bw, u, extra, W)
            else:
                w(1, 0)
    if version > 0x1a:
        prev = None
        for o in p4:
            if prev is not None and u[o + 0x18:o + 0x1a] == u[prev + 0x18:prev + 0x1a]:
                w(1, 0)
            else:
                w(1, 1); w(8, u[o + 0x18]); w(8, u[o + 0x19])
            prev = o
    bw.w(1, 1)                                     # stopbit: alle originele 0x01-wegtegels eindigen zo
    return bw.bytes()


def encode0(u, version=None, d16=None, rng=None, blokken=None, b74=None, b75=None):
    """Pak een uitgepakte wegtegel in als 0x01. u: uitgepakte bytes (veelvoud van 512, kop incl.).
    rng: tekstbereiken [(s, e), extra1, extra2] zoals decode0 ze in info["str"] geeft; standaard
    tekstbereik(u). blokken: aantal blokken op schijf (None = zo weinig mogelijk).
    Geeft de ruwe pagina (blokken x 512 bytes). Controleert zelf met decode0."""
    if version is None or d16 is None:
        D = dec01.desc()
        version = D["ver"] if version is None else version
        d16 = D["d16"] if d16 is None else d16
    u = bytearray(u)
    if len(u) % BLK:
        raise EncodeError(f"uitgepakte lengte {len(u)} is geen veelvoud van {BLK}")
    nn = len(u) // BLK
    if nn > 0x7f:
        raise EncodeError(f"{nn} uitgepakte blokken past niet in 7 bits van het compressieveld")
    struct.pack_into(">H", u, 6, 0x100 | nn)
    if rng is None:
        rng = [tekstbereik(u), False, False]
    P = [(_h(u, 8 + 4 * k), _h(u, 8 + 4 * k + 2)) for k in range(15)]
    lit = bytes(u[:SZ["hdr"]])
    lits = bytes(u[P[3][0]:P[3][0] + (P[3][1] + 1) * SZ["p3"]]) + \
        bytes(u[P[9][0]:P[9][0] + P[9][1] * SZ["p9"]]) + \
        bytes(u[P[10][0]:P[10][0] + P[10][1] * SZ["p10"]]) + \
        (bytes(u[P[12][0]:P[12][0] + P[12][1] * SZ["p12"]]) if P[12][1] else b"")
    ka, kb = _kies_breedtes(u)
    a = ka if b74 is None else b74
    b = kb if b75 is None else b75
    s = _stroom(u, version, d16, a, b, rng)
    raw = lit + bytes([a, b]) + lits + s
    lengte = len(raw)
    nodig = -(-len(raw) // BLK)
    if blokken is None:
        blokken = nodig
    if nodig > blokken:
        raise EncodeError(f"0x01-stroom {len(raw)} bytes past niet in {blokken} blokken ({blokken * BLK})")
    raw = raw + bytes(blokken * BLK - len(raw))
    terug, info = dec01.decode0(raw, version, d16)
    if dec01.tail(raw, info["bitend"]) != "stop1":
        raise EncodeError("stroom eindigt niet op stopbit + nullen")
    if bytes(terug) != bytes(u):
        diff = next(i for i in range(len(u)) if terug[i] != u[i])
        raise EncodeError(f"round-trip faalt: eerste verschil op {diff:#x} "
                          f"(decoder {terug[diff]:#x}, pagina {u[diff]:#x}); vulruimte niet nul?")
    return raw, dict(b74=a, b75=b, bytes=lengte, blokken=blokken, W=bits(nn * BLK))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("rt", help="round-trip op ongewijzigde 0x01-wegtegels")
    p.add_argument("blokken", nargs="*")
    p.add_argument("--sample", type=int)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--src")
    a = ap.parse_args()
    import cpr
    from walk import load
    idx = {r[0]: r for r in load()}
    c = cpr.CPR(a.src) if a.src else cpr.CPR()
    if a.blokken:
        lijst = [int(b, 16) for b in a.blokken]
    else:
        alle = [b for b, ty, comp, n in idx.values() if ty == 0 and comp >> 8 == 1]
        random.Random(a.seed).shuffle(alle)
        lijst = alle[:a.sample or 100]
    ok = fout = 0
    rest_tot = 0
    for b in lijst:
        _, ty, comp, n = idx[b]
        raw = c.read(b * 512, n * 512)
        u, info = dec01.decode(raw)
        try:
            # eerst met de bereiken uit de bron; dan met het automatisch bepaalde bereik
            r1, m1 = encode0(u, rng=info["str"], blokken=n)
            auto = [tekstbereik(u), False, False]
            gelijk = auto == info["str"]
            r2, m2 = encode0(u, blokken=n)
        except EncodeError as e:
            fout += 1
            print(f"{b:#x}: FOUT {e}")
            continue
        ok += 1
        rest = n * BLK - m2["bytes"]
        rest_tot += rest
        if a.blokken or not gelijk:
            print(f"{b:#x}: ok  origineel {info['bitend'] // 8 + 1} B, nieuw {m2['bytes']} B "
                  f"(b74={m2['b74']} b75={m2['b75']}), {n} blokken, rest {rest} B"
                  + ("" if gelijk else f"  [tekstbereik bron {info['str']} != auto {auto}]"))
    print(f"{ok} ok, {fout} fout; gemiddelde restruimte {rest_tot // max(ok, 1)} B")
    sys.exit(1 if fout else 0)


if __name__ == "__main__":
    main()
