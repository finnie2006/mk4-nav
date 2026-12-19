"""Decoder voor compressie 0x01 (paginatype 0x00, wegtegels), nagebouwd naar de firmware.

Bron: V_2/RR-module db_pub (0101_BMWC01S). Bij het laden van een pagina doet
FUN_2a50 een switch op (comp & 0xf00): 0x200 -> zlib vanaf byte 8, 0x100 -> per
paginatype een eigen bitstroomdecoder (type 0x00 -> 0x5e6c), anders kopiëren.
Functie-adressen hieronder zijn echte ingangen (Ghidra-naam = adres + 8).

Bitlezer (0x319c): MSB-first; read(n) geeft de volgende n bits als getal.
W = aantal bits voor een offset binnen de uitgepakte pagina = bits(nn * blokgrootte).
bits(n) (0x2dd4) = 1 als n == 1, anders het aantal bits van n-1.

Versie (descriptor +0x14) en descriptor +0x16 staan niet in de lijst van blok 0; empirisch
(zie notes/FORMAT.md) passen versie >= 0x1b en d16 >= 9 (P6-buuroffset 16 bits): standaard.

Gebruik: python3 tools/dec01.py <blok-hex> [versie] [d16]   (één pagina uitpakken)
         python3 tools/dec01.py check [max]                 (alle 0x01-wegtegels + buurtest)"""
import struct, sys, os
sys.path.insert(0, os.path.dirname(__file__))

BLK = 0x200          # blokgrootte (descriptor +0x18)
# recordgroottes uit de lijst (id, grootte) in blok 0; descriptor + 0x1e + 2*id
SZ = dict(hdr=0x74, p012=0x0a, p3=4, p4=0x20, p4x=0x1a, p5=8, p6=0x10, p7=6,
          p9=8, p10=8, p11=6, p12=6, p13=8, p14=4)
# Vaste tekentabellen van de tekstdecoder (42 bytes in db_pub, gp-0x7f18 .. gp-0x7eef):
# 2 tekens (1-bit index), 4 (2 bits), 8 (3 bits) en 28 (7-bit codes < 0x1c).
# Dit zijn firmwarebytes: ze staan NIET in de repo, maar worden uit de lokale module
# gelezen. Pad: omgevingsvariabele MK4_DB_PUB, anders DB_PUB hieronder.
DB_PUB = os.path.join(os.path.dirname(__file__), "..", "work", "fw", "rr", "0101_BMWC01S", "bsw2", "db_pub")
_TAB = None


def tables():
    """(T1, T2, T3, T7) uit de lokale db_pub-module. De tabel ligt direct (0x30 bytes)
    vóór de maskertabel van de bitlezer (32-bit woorden (1<<n)-1 voor n = 0..16)."""
    global _TAB
    if _TAB is None:
        path = os.environ.get("MK4_DB_PUB", DB_PUB)
        try:
            d = open(path, "rb").read()
        except OSError as e:
            sys.exit(f"dec01: kan de firmwaremodule db_pub niet lezen ({path}: {e.strerror}).\n"
                     "De tekentabellen voor 0x01-strings komen uit die module en staan niet in git.\n"
                     "Splits V_2/RR uit NAV_SW(v32).iso naar work/fw/rr/ (zie README.md) of zet "
                     "MK4_DB_PUB op het pad van db_pub.")
        mask = b"".join(struct.pack(">I", (1 << n) - 1) for n in range(17))
        i = d.find(mask)
        while i >= 0x30:
            t = d[i - 0x30:i - 0x30 + 42]
            if t[5] == 0 and not any(d[i - 6:i]):          # "...\0" in T2, nulvulling erna
                _TAB = (t[0:2], t[2:6], t[6:14], t[14:42])
                break
            i = d.find(mask, i + 1)
        if _TAB is None:
            sys.exit(f"dec01: tekentabellen niet gevonden in {path} (verkeerde module of versie?)")
    return _TAB


def bits(n):
    if n == 1:
        return 1
    n = (n - 1) & 0xffff
    return n.bit_length()


class BitReader:
    def __init__(self, buf, pos):
        self.b = buf
        self.p = pos * 8                      # bitpositie

    def read(self, n):
        v = 0
        for _ in range(n):
            byte = self.b[self.p >> 3] if (self.p >> 3) < len(self.b) else 0
            v = (v << 1) | ((byte >> (7 - (self.p & 7))) & 1)
            self.p += 1
        return v


def s16(v):
    return v & 0xffff


def decode0(src, version=0x1b, d16=9):
    """Pak een 0x01-wegtegel uit. src = ruwe pagina (incl. kop). Geeft bytearray."""
    comp = struct.unpack_from(">H", src, 6)[0]
    nn = comp & 0x7f
    out = bytearray(nn * BLK)
    W = bits(nn * BLK)
    cur = 0

    def copy(dst, n):
        nonlocal cur
        out[dst:dst + n] = src[cur:cur + n]
        cur += n

    def u16(o):
        return struct.unpack_from(">H", out, o)[0]

    def put16(o, v):
        struct.pack_into(">H", out, o, v & 0xffff)

    copy(0, SZ["hdr"])
    b74, b75 = src[cur], src[cur + 1]
    cur += 2
    T = 8
    P = [(u16(T + 4 * k), u16(T + 4 * k + 2)) for k in range(15)]
    wP2 = bits(P[2][1])
    wP4 = bits(P[4][1] + 1)
    wP7 = bits(P[7][1] + 1)
    wP10 = bits(P[10][1] + 1)
    wP11 = bits(P[11][1] + 1)
    wP12 = bits(P[12][1] + 1)
    # letterlijke tabellen (0x2e68): P3 (aantal+1), P9, P10, P12
    copy(P[3][0], (P[3][1] + 1) * SZ["p3"])
    copy(P[9][0], P[9][1] * SZ["p9"])
    copy(P[10][0], P[10][1] * SZ["p10"])
    if P[12][1]:
        copy(P[12][0], P[12][1] * SZ["p12"])
    br = BitReader(src, cur)
    r = br.read
    info = dict(b74=b74, b75=b75, W=W, bitstart=cur * 8)

    def recs(k, size, extra=0):
        off, n = P[k]
        return [off + size * i for i in range(n + extra)]

    # P0 (0x5038, modus 0x14)
    for o in recs(0, SZ["p012"]):
        if r(1):
            r(W); r(W - 1)                      # gelezen en weggegooid
        put16(o, r(W))
    # P1 (0x51e4) en P2 (0x5378), modus 0x14
    for k in (1, 2):
        prev = None
        for o in recs(k, SZ["p012"]):
            if r(1) == 0:
                out[o + 2:o + 6] = out[prev + 2:prev + 6]
            else:
                put16(o + 2, r(W))
                put16(o + 4, r(W - 1) << 1)
            put16(o, r(W))
            prev = o
    # P4 lijnen (0x5594, modus 0x14), aantal+1 records (laatste = sentinel)
    st6 = st8 = 1
    X = SZ["p4x"]
    prev = None
    lst = recs(4, SZ["p4"])
    for o in lst:
        if prev is not None:
            out[o:o + SZ["p4"]] = out[prev:prev + SZ["p4"]]
        if r(1):
            put16(o + 0x12, P[10][0] + r(wP10) * SZ["p10"])
            put16(o + 0x14, P[12][0] + r(wP12) * SZ["p12"])
            put16(o + X + 4, P[11][0] + r(wP11) * SZ["p11"])
        if r(1):
            out[o + 0x0a] = r(8); out[o + 0x0b] = r(8)
            out[o + 0x10] = r(8); out[o + 0x11] = r(8)
            put16(o + X + 2, r(16))
        put16(o + 0, r(W - 1) << 1)
        put16(o + 2, r(W - 1) << 1)
        if r(1):
            st6 = P[7][0] + r(wP7) * SZ["p7"]
        put16(o + 4, st6)
        for f in (6, 8):
            v = r(wP4)
            put16(o + f, 0 if v == P[4][1] else P[4][0] + v * SZ["p4"])
        put16(o + 0x0c, r(b74) if r(1) == 0 else r(16))
        out[o + 0x0e] = r(8); out[o + 0x0f] = r(8)
        if r(1):
            st8 = P[2][0] + r(wP2) * SZ["p012"]
        put16(o + X, st8)
        prev = o
    o = P[4][0] + P[4][1] * SZ["p4"]           # sentinel
    if prev is not None:
        if r(1) == 0:
            out[o + 0x12:o + 0x16] = out[prev + 0x12:prev + 0x16]
            out[o + X + 4:o + X + 6] = out[prev + X + 4:prev + X + 6]
        else:
            put16(o + 0x12, P[10][0] + r(wP10) * SZ["p10"])
            put16(o + 0x14, P[12][0] + r(wP12) * SZ["p12"])
            put16(o + X + 4, P[11][0] + r(wP11) * SZ["p11"])
    if r(1):
        st6 = P[7][0] + r(wP7) * SZ["p7"]
    put16(o + 4, st6)

    def xy(o, prev):
        if prev is None:
            put16(o, r(16)); put16(o + 2, r(16))
            return
        for f in (0, 2):
            if r(1) == 0:
                put16(o + f, u16(prev + f) + r(b75))
            elif r(1) == 0:
                put16(o + f, u16(prev + f) - r(b75))
            else:
                put16(o + f, r(16))

    # P5 knopen en P6 randknopen (0x5e6c)
    for k, size in ((5, SZ["p5"]), (6, SZ["p6"])):
        prev = None
        for o in recs(k, size):
            if r(1) == 0:
                out[o + 6:o + 8] = out[prev + 6:prev + 8]
            else:
                out[o + 6] = r(8); out[o + 7] = r(3)
            xy(o, prev)
            put16(o + 4, P[4][0] + r(wP4) * SZ["p4"])
            if k == 6:
                struct.pack_into(">I", out, o + 8, r(32))
                put16(o + 12, r(14 if d16 < 9 else 16))
            prev = o
    # P7 vertices
    prev = None
    for o in recs(7, SZ["p7"]):
        xy(o, prev)
        out[o + 4] = r(3)
        prev = o
    # P11
    for o in recs(11, SZ["p11"]):
        put16(o, r(W)); put16(o + 2, r(W)); put16(o + 4, r(1))
    strings(out, r, W)
    p4 = recs(4, SZ["p4"])
    if version > 0x14:
        wP13 = bits(P[13][1] + 1)
        # P0 modus 0x15
        prev = None
        for o in recs(0, SZ["p012"]):
            if r(1) == 0:
                put16(o + 2, 0 if version < 0x15 else u16(prev + 2))
            else:
                put16(o + 2, r(16))
            prev = o
        # P4 modus 0x15 (veld +0x16 -> P13), incl. sentinel
        prev = None
        for o in p4 + [P[4][0] + P[4][1] * SZ["p4"]]:
            if r(1) == 0:
                put16(o + 0x16, u16(prev + 0x16))
            else:
                put16(o + 0x16, P[13][0] + r(wP13) * SZ["p13"])
            prev = o
        for o in recs(13, SZ["p13"]):
            struct.pack_into(">I", out, o, r(32))
            put16(o + 4, r(W)); out[o + 6] = r(8); out[o + 7] = r(8)
    if version > 0x16:
        off, n = P[14]
        prev = None
        if n:
            for o in range(off, off + SZ["p14"] * n, SZ["p14"]):
                put16(o, u16(prev) if r(1) == 0 else r(W))
                out[o + 2] = out[prev + 2] if r(1) == 0 else r(8)
                out[o + 3] = out[prev + 3] if r(1) == 0 else r(5)
                prev = o
        # P2 modus 0x17 (lopende som, delta blijft staan als vlag 0)
        d3 = d4 = s3 = s4 = 0
        for o in recs(2, SZ["p012"]):
            if r(1):
                d3 = s16(r(W - 1) << 1)
            s3 = s16(d3 + s3); put16(o + 6, s3)
            if r(1):
                d4 = s16(r(W - 1) << 1)
            s4 = s16(d4 + s4); put16(o + 8, s4)
        for o in recs(1, SZ["p012"]):
            put16(o + 6, r(W - 1) << 1); put16(o + 8, r(W - 1) << 1)
        for o in recs(0, SZ["p012"]):
            put16(o + 4, r(W - 1) << 1)
        if r(1):
            strings(out, r, W)
        if r(1):
            strings(out, r, W)
    if version > 0x1a:
        prev = None
        for o in p4:
            if r(1) == 0:
                out[o + 0x18:o + 0x1a] = out[prev + 0x18:prev + 0x1a]
            else:
                out[o + 0x18] = r(8); out[o + 0x19] = r(8)
            prev = o
    info["bitend"] = br.p
    return out, info


def strings(out, r, W):
    """Tekstblok (0x2ec8): [start, eind] in de uitgepakte pagina, 6 woordenboeken."""
    s, e = r(W), r(W)
    if not s and not e:
        return
    T1, T2, T3, T7 = tables()
    dic = []
    for _ in range(6):
        n = r(5)
        dic.append(bytes(r(7) for _ in range(n)))
    p = s
    while p <= e:
        c = r(2)
        if c == 0:
            out[p] = T1[r(1)]
        elif c == 1:
            out[p] = T2[r(2)]
        elif c == 2:
            out[p] = T3[r(3)]
        else:
            v = r(7)
            if v >= 0x27:
                out[p] = v
            elif v < 0x1c:
                out[p] = T7[v]
            else:
                w = dic[v - 0x21]
                out[p:p + len(w)] = w
                p += len(w) - 1
        p += 1


def check(maxsrc=10**9):
    """Pak alle 0x01-wegtegels uit; tel fouten, overgebleven staart, en vergelijk P6 met
    de exacte randknopen die buurtegels (ruw/zlib) naar die tegel opgeven (tools/diff01)."""
    import collections
    from cpr import CPR
    from walk import load as load_idx
    from page0 import Page0
    import diff01
    c = CPR()
    t0, exp = diff01.collect(c, load_idx(), maxsrc)
    st = collections.Counter()
    for blk, (b, ty, comp, n) in t0.items():
        if comp >> 8 != 1:
            continue
        raw = c.read(b * 512, n * 512)
        try:
            out, info = decode0(raw)
        except Exception as e:
            st["uitzondering"] += 1
            continue
        st["tegels"] += 1
        used = (info["bitend"] + 7) // 8
        rest = len(raw) - used
        st["staart<512" if 0 <= rest < 512 else "staart<1024" if 0 <= rest < 1024 else "staart_anders"] += 1
        st["staart_nul" if not any(raw[used:]) else "staart_niet_nul"] += 1
        p = Page0(bytes(out))
        x0, y0 = p.bbox[:2]
        for e in exp.get(blk, ()):
            x, y = struct.unpack_from(">HH", out, e["p6off"])
            st["p6_goed" if (x0 + x * 64, y0 + y * 64) == (e["gx"], e["gy"]) else "p6_fout"] += 1
    return st


if __name__ == "__main__":
    if sys.argv[1] == "check":
        print(dict(check(int(sys.argv[2]) if len(sys.argv) > 2 else 10**9)))
        sys.exit()
    from cpr import CPR
    from walk import load as load_idx
    c = CPR()
    blk = int(sys.argv[1], 16)
    ver = int(sys.argv[2], 0) if len(sys.argv) > 2 else 0x1b
    d16 = int(sys.argv[3], 0) if len(sys.argv) > 3 else 9
    rec = [x for x in load_idx() if x[0] == blk][0]
    raw = c.read(blk * 512, rec[3] * 512)
    out, info = decode0(raw, ver, d16)
    print(info, "bytes gebruikt:", (info["bitend"] + 7) // 8, "van", len(raw))
