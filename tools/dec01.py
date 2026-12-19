"""Decoder voor compressie 0x01, nagebouwd naar de firmware (V_2/RR, module db_pub).

Bij het laden van een pagina doet db_pub 0x2a48 een switch op (comp & 0xf00): 0x200 -> zlib
vanaf byte 8, 0x100 -> per paginatype een eigen bitstroomdecoder, anders kopiëren.
  type 0x00         -> 0x5e6c  decode0   (wegtegels; gevalideerd op alle 91.651 tegels)
  type 0x0e         -> 0x3a3c  decode0e  (0x3c9c als typevlag 0x29 gezet is: niet in deze DB)
  type 0x14..0x1e   -> 0x4b88  decode14  (tabeldecoder 0x4228; alleen 0x14/15/16/1c/1d/1e)
Functie-adressen zijn echte ingangen (Ghidra-naam = adres + 8).

Bitlezer (0x319c): MSB-first; read(n) geeft de volgende n bits als getal.
W = aantal bits voor een offset binnen de uitgepakte pagina = bits(nn * blokgrootte).
bits(n) (0x2dd4) = 1 als n == 1, anders het aantal bits van n-1.

Descriptor (bewezen, db_bh_read 0x2ec8/0x4198): versie = blok0[0x1a], d16 = blok0[0x22],
recordgroottes uit de lijst (id, grootte) op blok0[0x28] (aantal blok0[0x2a]), typevlaggen
uit de lijst op blok0[0x24] (aantal blok0[0x26]). desc() leest die uit het image.

Gebruik: python3 tools/dec01.py <blok-hex>                 (één pagina uitpakken)
         python3 tools/dec01.py check [opties]             (zie check --help)"""
import collections, struct, sys, os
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
    """MSB-first, als 0x319c. Leest voorbij het eind als nullen (p telt door, zodat de
    aanroeper een overloop ziet aan p > 8 * len)."""
    def __init__(self, buf, pos):
        self.b = bytes(buf) + bytes(16)
        self.n = len(buf) * 8
        self.p = pos * 8                      # bitpositie

    def read(self, n):
        if n <= 0:
            return 0
        p = self.p
        q = p + n
        self.p = q
        if q > self.n + 64:
            raise ValueError("bitstroom loopt ver voorbij het paginaeinde")
        i, j = p >> 3, (q + 7) >> 3
        return (int.from_bytes(self.b[i:j], "big") >> ((j << 3) - q)) & ((1 << n) - 1)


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
                # bitpositie + breedte van de twin-offset, voor in-place patches (tools/osminject.py)
                info.setdefault("p6twin", {})[o] = (br.p, 14 if d16 < 9 else 16)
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
    info["str"] = [strings(out, r, W)]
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
        for _ in range(2):
            info["str"].append(strings(out, r, W) if r(1) else False)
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
        return None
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
    return s, e


_DESC = None


def desc(c=None):
    """Descriptorvelden zoals db_bh_read 0x2ec8/0x4198 ze uit de (ruwe) kop van blok 0 haalt:
    ver = blok0[0x1a] -> desc+0x14, d16 = blok0[0x22] -> desc+0x16, blk = blok0[0x2c] -> desc+0x18
    (alleen als ver > 0x18, anders 0x800), sz[id] = grootte uit de lijst op blok0[0x28]
    (blok0[0x2a] paren, alleen id < 0x97) -> desc+0x1e+2*id, flag[id] uit de lijst op
    blok0[0x24] (blok0[0x26] ids, alleen id < 0x2d) -> desc+0x16a+id."""
    global _DESC
    if _DESC is None:
        if c is None:
            from cpr import CPR
            c = CPR()
        d = c.read(0, 0x400)
        H = lambda o: struct.unpack_from(">H", d, o)[0]
        ver = H(0x1a)
        sz = collections.defaultdict(int)
        for i in range(H(0x2a)):
            k, v = struct.unpack_from(">HH", d, H(0x28) + 4 * i)
            if k < 0x97:
                sz[k] = v
        flag = [0] * 0x2d
        for i in range(H(0x26)):
            k = H(H(0x24) + 2 * i)
            if k < 0x2d:
                flag[k] = 1
        blk = (H(0x2c) or 0x800) if ver > 0x18 else 0x800
        _DESC = dict(ver=ver, d16=H(0x22), blk=blk, sz=sz, flag=flag)
    return _DESC


class _Page:
    """Gemeenschappelijk deel van de decoders: uitvoerbuffer, letterlijke kop, bitlezer."""
    def __init__(self, src, hdr):
        comp = struct.unpack_from(">H", src, 6)[0]
        self.src = src
        self.out = bytearray((comp & 0x7f) * BLK)
        self.W = bits((comp & 0x7f) * BLK)
        self.cur = 0
        self.lit(0, hdr)
        self.P = [struct.unpack_from(">HH", self.out, 8 + 4 * k) for k in range((hdr - 8) // 4)]

    def lit(self, dst, n):                       # COPYBYTES (0x2e0c)
        if dst is not None:
            self.out[dst:dst + n] = self.src[self.cur:self.cur + n]
        v = self.src[self.cur:self.cur + n]
        self.cur += n
        return v

    def start(self):                             # BR_INIT (0x3144)
        self.br = BitReader(self.src, self.cur)
        self.r = self.br.read

    def u16(self, o):
        return struct.unpack_from(">H", self.out, o)[0]

    def put16(self, o, v):
        struct.pack_into(">H", self.out, o, v & 0xffff)

    def put32(self, o, v):
        struct.pack_into(">I", self.out, o, v & 0xffffffff)

    def recs(self, k, size, extra=0):
        off, n = self.P[k]
        if not n:                                # de firmware slaat een lege tabel helemaal over
            return []
        return [off + size * i for i in range(n + extra)]

    def info(self):
        return dict(W=self.W, bitstart=self.cur * 8, bitend=self.br.p)


def decode0e(src, D=None):
    """Type 0x0e (db_pub 0x3a3c met tabeldecoder 0x32c0; Ghidra crasht op 0x32c0, dit volgt
    de assembly). Kop sz[0x2b] letterlijk, dan u16 n, een letterlijke opzoektabel van n x 12
    bytes (blijft in de bron, wordt per record gekopieerd), 2 breedtebytes, dan de bitstroom:
    T0 (mode 0x69), T1 (0x94, fase 0x1c), T2 (0x95), tekstblok, [versie > 0x1c: T1 fase 0x1d]."""
    D = D or desc()
    sz = D["sz"]
    if D["flag"][0x29]:
        raise NotImplementedError("type 0x0e met typevlag 0x29 (db_pub 0x3c9c) niet nagebouwd")
    pg = _Page(src, sz[0x2b])
    P, W = pg.P, pg.W
    w11 = bits(P[2][1])                          # gp-0x6c14 = bits(aantal T2)
    w09 = bits(P[1][1])                          # gp-0x6c0c = bits(aantal T1)
    n = struct.unpack(">H", pg.lit(None, 2))[0]
    tab = pg.lit(None, 12 * n)                   # 0x2ea0: pointer in de bron, n*12 overslaan
    w1d = bits(n)
    w2c, w2b = pg.lit(None, 2)
    pg.start()
    r, out = pg.r, pg.out
    # T0, mode 0x69 (8 B)
    prev = None
    for o in pg.recs(0, sz[0x2d]):
        pg.put16(o, r(W))
        out[o + 2] = (r(2) + (r(1) << 4)) & 0xff
        if r(1):
            out[o + 3] = r(3)
            pg.put16(o + 4, r(W))
        else:
            out[o + 3:o + 6] = out[prev + 3:prev + 6]
        pg.put16(o + 6, P[1][0] + r(w09) * sz[0x41])
        prev = o
    # T1, mode 0x94, fase 0x1c (6 B)
    for o in pg.recs(1, sz[0x41]):
        pg.put16(o, P[2][0] + r(w11) * sz[0x42])
        out[o + 2] = (r(w11) + 2) & 0xff if r(1) else 1
        out[o + 3] = r(1)
    # T2, mode 0x95 (0x18 B)
    for o in pg.recs(2, sz[0x42]):
        v = r(w1d)
        e = tab[12 * v:12 * v + 12]
        if len(e) < 12:
            raise ValueError("T2-index buiten de opzoektabel")
        out[o:o + 8] = e[:8]
        out[o + 0x10:o + 0x14] = e[8:]
        if r(1):
            for f in (8, 0xa, 0xc, 0xe):
                pg.put16(o + f, r(16) if r(1) else r(w2c))
        else:
            for f in (8, 0xa, 0xc, 0xe):
                pg.put16(o + f, 0x7fff)
        pg.put16(o + 0x14, r(13 if D["d16"] < 9 else 15) << 1)
        pg.put16(o + 0x16, r(w2b))
    strings(out, r, W)
    if D["ver"] > 0x1c:
        for o in pg.recs(1, sz[0x41]):           # T1, fase 0x1d
            pg.put16(o + 4, r(16))
    return out, pg.info()


def decode14(src, D=None, ext=False):
    """Types 0x14, 0x15, 0x16, 0x1c, 0x1d, 0x1e (db_pub 0x4b88, tabeldecoder 0x4228; de fase is
    het 5e argument op 8(sp): 0xe, 0x14 of 0x17). Kop sz[0x3d] letterlijk, 4 breedtebytes,
    dan de bitstroom. T0/T1/T2 hebben aantal+1 records (sentinel).
    ext=True: lees ook het deel ná de laatste V32-read (NIET in de firmware; hypothese, zie
    notes/FORMAT.md): per T2-record (zonder sentinel) vlag 0 = vorige waarde, 1 = read(16),
    in T2+0x0e. info['bitend_fw'] = eind volgens de firmware."""
    D = D or desc()
    sz = D["sz"]
    pg = _Page(src, sz[0x3d])
    P, W = pg.P, pg.W
    w05 = bits(P[3][1] + 1)                      # gp-0x6c08
    w04, w03, w02, _w01 = pg.lit(None, 4)        # gp-0x6c04..-0x6c01
    pg.start()
    r, out = pg.r, pg.out
    T = 8
    flag30 = pg.u16(T + sz[0x3f] + 0x10)         # kop+0x30: 0 -> T3 = 2 x u32, anders u16 x/y
    s3 = 4 if flag30 else 8
    wt = {}

    def tab(k, size, mode, phase):
        extra = 1 if mode in (0x7f, 0x80, 0x81) else 0
        prev = None
        for o in pg.recs(k, size, extra):
            if mode == 0x80:
                out[o] = r(7); out[o + 1] = r(1)
                pg.put16(o + 2, r(W - 1) << 1)
            elif mode in (0x7f, 0x81) and phase == 0xe:
                pg.put16(o, r(W))
                pg.put16(o + 2, pg.u16(T + 0xc) + r(w05) * s3)
                pg.put32(o + 4, r(w03 if mode == 0x7f else w04) if r(1) == 0 else r(32))
                if mode == 0x7f:
                    pg.put32(o + 8, r(32)); pg.put32(o + 0xc, r(32))
            elif mode == 0x7f and phase == 0x14:
                pg.put16(o + 0x10, r(W - 1) << 1)
                r(16 if r(1) else wt[0])         # gelezen en weggegooid (ook in de assembly)
            elif mode == 0x7f and phase == 0x17:
                pg.put16(o + 0x12, r(W - 1) << 1)
            elif mode == 0x81 and phase == 0x14:
                pg.put16(o + 8, r(W - 1) << 1)
                pg.put16(o + 0xa, r(wt[1]) if r(1) == 0 else r(16))
            elif mode == 0x81 and phase == 0x17:
                pg.put16(o + 0xc, r(W - 1) << 1)
            elif mode == 0x17 and phase == 0x14:
                for f, w in ((0, wt[2]), (2, wt[3]), (4, wt[4])):
                    pg.put16(o + f, r(w) if r(1) == 0 else r(16))
            elif mode == 0x10 and phase == 0x17:
                pg.put16(o, (r(W) if r(1) else pg.u16(prev)))
                out[o + 2] = r(8) if r(1) else out[prev + 2]
                out[o + 3] = r(5) if r(1) else out[prev + 3]
            elif mode == 0xae:
                pg.put32(o, r(32)); pg.put32(o + 4, r(32))
            elif mode == 0xac:
                if prev is None:
                    pg.put16(o, r(16)); pg.put16(o + 2, r(16))
                else:
                    for f in (0, 2):
                        if r(1) == 0:
                            pg.put16(o + f, pg.u16(prev + f) + r(w02))
                        elif r(1) == 0:
                            pg.put16(o + f, pg.u16(prev + f) - r(w02))
                        else:
                            pg.put16(o + f, r(16))
            prev = o

    tab(0, sz[0x3b], 0x80, 0xe)
    tab(1, sz[0x3a], 0x7f, 0xe)
    tab(2, sz[0x3c], 0x81, 0xe)
    tab(3, s3, 0xac if flag30 else 0xae, 0xe)
    strings(out, r, W)
    if D["ver"] > 0x13:
        for i in range(5):
            wt[i] = r(8)                         # gp-0x6c00..-0x6bfc
        tab(4, sz[0x15], 0x17, 0x14)
        tab(1, sz[0x3a], 0x7f, 0x14)
        tab(2, sz[0x3c], 0x81, 0x14)
    if D["ver"] > 0x16:
        tab(5, sz[0x59], 0x10, 0x17)
        tab(1, sz[0x3a], 0x7f, 0x17)
        tab(2, sz[0x3c], 0x81, 0x17)
        if r(1):
            strings(out, r, W)
        if r(1):
            strings(out, r, W)
    info = pg.info()
    info["bitend_fw"] = info["bitend"]
    if ext and P[2][1] and tail(src, pg.br.p) == "data":
        v = 0
        for o in pg.recs(2, sz[0x3c]):
            if r(1):
                v = r(16)
            pg.put16(o + 0x0e, v)
        info["bitend"] = pg.br.p
    return out, info


def decode(src, ext=False):
    """Pak een 0x01-pagina uit naar haar type. Geeft (bytearray, info)."""
    ty = struct.unpack_from(">H", src, 4)[0]
    if ty == 0:
        D = desc()
        return decode0(src, D["ver"], D["d16"])
    if ty == 0x0e:
        return decode0e(src)
    if ty in (0x14, 0x15, 0x16, 0x1c, 0x1d, 0x1e):
        return decode14(src, ext=ext)
    raise NotImplementedError(f"geen 0x01-decoder voor type {ty:#x} (firmware vult met nullen)")


TYPES01 = (0x00, 0x0e, 0x14, 0x15, 0x16, 0x1c, 0x1d, 0x1e)


def tail(raw, end):
    """Wat er na de laatste gelezen bit in de bron staat: 'nul', 'stop1' (een 1 en dan
    nullen) of 'data'."""
    tot = len(raw) * 8
    if end >= tot:
        return "nul" if end == tot else "overloop"
    v = int.from_bytes(raw, "big") & ((1 << (tot - end)) - 1)
    if v == 0:
        return "nul"
    return "stop1" if v == 1 << (tot - end - 1) else "data"


def invariants(ty, u, D=None):
    """Interne consistentie van een uitgepakte pagina (geldt ook voor ruwe/zlib-pagina's van
    hetzelfde type; zie check --raw). Geeft een lijst foutcodes (leeg = goed)."""
    D = D or desc()
    sz = D["sz"]
    H = lambda o: struct.unpack_from(">H", u, o)[0]
    P = [(H(8 + 4 * k), H(10 + 4 * k)) for k in range(6)]
    err = []
    if ty == 0x0e:
        (o0, n0), (o1, n1), (o2, n2) = P[:3]
        # T1: (u16 T2-offset, u8 aantal) = bereiken in T2: uitgelijnd, niet-dalend, zonder
        # gaten (bereiken mogen in elkaar liggen) en samen precies heel T2
        end2, top, prev = o2 + n2 * sz[0x42], o2, o2
        for i in range(n1):
            r = o1 + 6 * i
            v, e = H(r), H(r) + u[r + 2] * sz[0x42]
            if not (prev <= v <= top and (v - o2) % sz[0x42] == 0 and e <= end2):
                err.append("T1-bereik"); break
            prev, top = v, max(top, e)
        else:
            if n1 and top != end2:
                err.append("T1-dekking")
        for i in range(n0):                      # T0+6 -> T1-record
            v = H(o0 + 8 * i + 6)
            if not (o1 <= v < o1 + 6 * n1 and (v - o1) % 6 == 0):
                err.append("T0->T1"); break
    else:
        (o1, n1), (o2, n2), (o3, n3) = P[1:4]
        s3 = 4 if H(8 + sz[0x3f] + 0x10) else 8
        for o, n, sz_ in ((o1, n1, sz[0x3a]), (o2, n2, sz[0x3c])):
            last = o3
            for i in range(n + 1 if n else 0):   # +2 -> T3, niet-dalend, incl. sentinel
                v = H(o + sz_ * i + 2)
                if not (o3 <= v <= o3 + s3 * n3 and (v - o3) % s3 == 0 and v >= last):
                    err.append("T%d->T3" % (1 if o == o1 else 2)); break
                last = v
        if D["ver"] > 0x16 and P[5][1] and n1:   # T1+0x12 -> T5
            o5, n5 = P[5]
            for i in range(n1):
                v = H(o1 + sz[0x3a] * i + 0x12)   # < kopgrootte (gezien: 4) = geen verwijzing
                if not (v < sz[0x3d] or (o5 <= v <= o5 + 4 * n5 and (v - o5) % 4 == 0)):
                    err.append("T1->T5"); break
    return err


def p6_check(c, byblk, blk, u, st):
    """Snelle buurtest voor een uitgepakte type-0-tegel: volg de eigen P6-verwijzingen
    (buurpagina, offset) en vergelijk de globale coördinaat met het P6-record daar."""
    from page0 import Page0, load
    p = Page0(bytes(u))
    off, n = p.tab[6]
    for i in range(n):
        x, y, _, nb, o = struct.unpack_from(">HHIIH", u, off + 16 * i)
        tb = (nb & 0x3fffff00) >> 8 | (nb >> 30) << 22
        t = byblk.get(tb)
        if not t or t[1] != 0:
            st["p6_buur_onbekend"] += 1
            continue
        q = Page0(load(c, t[0], t[3], t[2]))
        if not (q.tab[6][0] <= o < q.tab[6][0] + 16 * q.tab[6][1]):
            st["p6_fout"] += 1
            continue
        qx, qy = struct.unpack_from(">HH", q.u, o)
        ok = (p.bbox[0] + 64 * x, p.bbox[1] + 64 * y) == (q.bbox[0] + 64 * qx, q.bbox[1] + 64 * qy)
        st[("p6_goed_" if ok else "p6_fout_") + ("01" if t[2] >> 8 == 1 else "ruw/zlib")] += 1


def check(types=TYPES01, limit=None, sample=None, seed=1, p6=True, raw=False, verbose=False):
    """Pak 0x01-pagina's uit en tel: uitzonderingen, overloop, waar de stroom eindigt, wat er
    na de laatste bit staat, de interne invarianten en (type 0) de buurtest via P6.
    raw=True: draai alleen de invarianten op ruwe/zlib-pagina's (controle van de invarianten)."""
    import random, time, zlib
    from cpr import CPR
    from walk import load as load_idx
    c = CPR()
    D = desc(c)
    idx = load_idx()
    byblk = {r[0]: r for r in idx}
    res = {}
    for ty in types:
        t0 = time.time()
        L = [r for r in idx if r[1] == ty and ((r[2] >> 8 != 1) if raw else (r[2] >> 8 == 1))]
        if sample:
            L = random.Random(seed).sample(L, min(sample, len(L)))
        if limit:
            L = L[:limit]
        st = collections.Counter()
        for b, _, comp, n in L:
            src = c.read(b * 512, n * 512)
            st["paginas"] += 1
            if raw:
                u = src[:8] + zlib.decompress(src[8:]) if comp >> 8 == 2 else src
                for e in invariants(ty, u, D) if ty else ():
                    st["inv_" + e] += 1
                continue
            try:
                u, info = decode(src, ext=True)
            except Exception as e:
                st["uitzondering"] += 1
                if verbose:
                    print(f"  {b:#x}: {e}")
                continue
            end = info["bitend"]
            st["eind_laatste_blok" if len(src) * 8 - end < 8 * BLK else "eind_eerder"] += 1
            if "bitend_fw" in info and info["bitend_fw"] != end:
                st["fw_staart_data+ext"] += 1   # V32 stopt eerder; T2+0x0e-hypothese leest de rest
            st["staart_" + tail(src, end)] += 1
            if ty:
                errs = invariants(ty, u, D)
                for e in errs:
                    st["inv_" + e] += 1
                if not errs:
                    st["inv_goed"] += 1
            elif p6:
                p6_check(c, byblk, b, u, st)
        st["seconden"] = round(time.time() - t0, 1)
        res[ty] = st
        print(f"type {ty:#04x}: {dict(st)}", flush=True)
    return res


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        import argparse
        ap = argparse.ArgumentParser(prog="dec01.py check", description=(
            "Controleer de 0x01-decoders. Snel: --sample 200 (~1,5 min voor alle types, "
            "waarvan ~85 s buurtest type 0). Alle pagina's: --no-p6 (~15 min, waarvan type 0 ~14,7 min); de volledige "
            "buurtest voor type 0 duurt uren, gebruik daarvoor --sample."))
        ap.add_argument("--types", default=",".join("%x" % t for t in TYPES01),
                        help="paginatypes, hex, kommagescheiden (standaard alle 0x01-types)")
        ap.add_argument("--limit", type=int, help="hoogstens N pagina's per type (de eerste N)")
        ap.add_argument("--sample", type=int, help="N willekeurige pagina's per type (vaste seed)")
        ap.add_argument("--seed", type=int, default=1)
        ap.add_argument("--no-p6", action="store_true", help="buurtest voor type 0 overslaan")
        ap.add_argument("--raw", action="store_true",
                        help="invarianten op ruwe/zlib-pagina's draaien (controle van de test zelf)")
        ap.add_argument("-v", action="store_true", help="uitzonderingen per pagina tonen")
        a = ap.parse_args(sys.argv[2:])
        check(tuple(int(t, 16) for t in a.types.split(",")), a.limit, a.sample, a.seed,
              not a.no_p6, a.raw, a.v)
        sys.exit()
    from cpr import CPR
    from walk import load as load_idx
    c = CPR()
    blk = int(sys.argv[1], 16)
    rec = [x for x in load_idx() if x[0] == blk][0]
    raw = c.read(blk * 512, rec[3] * 512)
    out, info = decode(raw, ext=True)
    print(info, "bytes gebruikt:", (info["bitend"] + 7) // 8, "van", len(raw),
          "staart:", tail(raw, info["bitend"]))
