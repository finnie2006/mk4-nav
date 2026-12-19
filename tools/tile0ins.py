#!/usr/bin/env python3
"""Graaf-invoeging in een wegtegel (type 0x00): meerdere nieuwe segmenten, knopen en straatnamen tegelijk,
plus het bijwerken van alles buiten de tegel. Algemene vorm van tools/osminject.py (Test D).

Gebruik vanuit code (zie tools/osmaanvul.py):
    ins = Invoeging(t, lay)
    a = ins.knoop_bestaand(0x5ab4)              # bestaande P5-knoop
    b = ins.knoop_nieuw((1012, 628))            # nieuwe P5-knoop (lokale eenheden)
    s2 = ins.straat("am kellerkopf", s1=0x9e)   # bestaande S2 met die naam, of een nieuwe (S2 + S14 + tekst)
    ins.segment(a, b, [(x, y), ...], klasse=5, sjabloon=0x26a4, s2=s2, snelheid=5, richting=0)
    u2, m, info = ins.bouw()

Regels die hier worden afgedwongen (notes/FORMAT.md, bewezen op de hele schijf):
- R1: beginknoop = laagste (x, y); R2: P5 binnen een groep op (x, y); R4: knoopgroep = laagste klasse.
- S4: nieuwe segmenten aan het eind van hun klassegroep; P7-vertices aan het eind van het vertexbereik
  van die groep; lege bereiken (+0x12/+0x14/+0x16/+0x1e) = waarde van het volgende record.
- P5-cycli met de klok mee (tile0edit.relink); graadcategorie N (bits 8..11): 1 doodlopend, 5 graad 2, 0 graad >= 3.
- S2 is alfabetisch gesorteerd (accenten als grondletter); per S2 één S14-record (tekst, 4, 8) op S2 +6;
  S2 +8 wijst naar de stadsdeellijst achter in S14 (tile0lay rekent hem om); een nieuwe straat krijgt een lege lijst.
- Nieuwe tekst gaat achter in de tekstblob.
"""
import collections, json, os, struct, sys, zlib
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tile0edit as T
import tile0lay as Lm
import patchimg, dec01

N_DOOD, N_TWEE, N_MEER = 1, 5, 0


class Fout(Exception):
    pass


def h(u, o): return struct.unpack_from(">H", u, o)[0]


def here_naam(n):
    """OSM-naam -> HERE-schrijfwijze in de tegels (kleine letters, ß -> ss, koppelteken -> spatie)."""
    return n.lower().replace("ß", "ss").replace("-", " ").strip()


def sorteer(b):
    """Sorteersleutel van S2-namen: Latin-1 met accenten als grondletter (ü = u, ö = o; gezien in 0x599d56/0x599cdd)."""
    import unicodedata
    s = b.decode("latin-1")
    return "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch)).encode("latin-1", "replace")


def nn_cat(deg):
    return N_DOOD if deg <= 1 else N_TWEE if deg == 2 else N_MEER


class Invoeging:
    def __init__(self, t, lay):
        self.t, self.lay = t, lay
        self.knopen = []       # ("o", off) of ("n", xy)
        self.segs = []
        self.straten = []      # nieuwe straatnamen: dict(naam, s1, plus, s2_sjabloon)
        self.alle_xy = {t.xy(o) for o in range(t.p5, t.p5 + 8 * t.n5, 8)} | \
                       {t.xy(o) for o in range(t.p6, t.p6 + 16 * t.n6, 16)}
        self.lim = (t.p.size // 64, (t.p.bbox[3] - t.p.bbox[1]) // 64)

    # ---- opbouw
    def knoop_bestaand(self, off):
        if not self.t.is5(off):
            raise Fout(f"{off:#x} is geen lokale P5-knoop")
        k = ("o", off)
        if k not in self.knopen:
            self.knopen.append(k)
        return k

    def knoop_nieuw(self, xy):
        xy = tuple(xy)
        if not (0 < xy[0] < self.lim[0] and 0 < xy[1] < self.lim[1]):
            raise Fout(f"nieuwe knoop {xy} ligt niet strikt binnen de tegel")
        if xy in self.alle_xy:
            raise Fout(f"nieuwe knoop {xy} valt samen met een bestaande knoop")
        k = ("n", xy)
        if k in self.knopen:
            raise Fout(f"nieuwe knoop {xy} dubbel")
        self.knopen.append(k)
        self.alle_xy.add(xy)
        return k

    def xy(self, k):
        return self.t.xy(k[1]) if k[0] == "o" else k[1]

    def straat(self, naam, s1=None, sjabloon_s2=None):
        """S2-verwijzing voor een straatnaam: ("o", s2off) als die al in de tegel staat (bij voorkeur met
        dezelfde S1), anders een nieuwe ("n", i). naam=None/"" -> een naamloos S2-record."""
        t = self.t
        p2, n2 = t.tab[2]
        recs = [(p2 + 10 * i,) + struct.unpack_from(">HHHHH", t.u, p2 + 10 * i) for i in range(n2)]
        if not naam:
            kand = [r for r in recs[:-1] if r[1] == 0 and r[3] != 0x94 and (s1 is None or r[3] == s1)]
            kand = kand or [r for r in recs[:-1] if r[1] == 0 and (s1 is None or r[3] == s1)]
            if not kand:
                raise Fout("geen naamloos S2-record met deze S1")
            return ("o", kand[0][0])
        hn = here_naam(naam)
        tx = lambda o: bytes(t.u[o:t.u.index(0, o)]).decode("latin-1") if o else ""
        hits = [r for r in recs if r[1] and tx(r[1]) == hn]
        if hits:
            best = [r for r in hits if s1 is None or r[3] == s1] or hits
            return ("o", best[0][0])
        for i, s in enumerate(self.straten):
            if s["naam"] == hn and s["s1"] == s1:
                return ("n", i)
        if sjabloon_s2 is None:
            raise Fout(f"nieuwe straatnaam {hn!r} zonder voorbeeld-S2")
        try:
            hn.encode("latin-1")
        except UnicodeEncodeError:
            raise Fout(f"straatnaam {hn!r} past niet in Latin-1")
        self.straten.append(dict(naam=hn, s1=s1 if s1 is not None else h(t.u, sjabloon_s2 + 4), sjabloon=sjabloon_s2))
        return ("n", len(self.straten) - 1)

    def groep(self, k):
        """P3-groep van een bestaande knoop."""
        return next(g for g, (_, _, _, n0, n1) in enumerate(self.t.groups()) if n0 <= k[1] < n1)

    def segment(self, a, b, verts, klasse, sjabloon, s2, snelheid=None, richting=0, lengte_m=None):
        """richting: 0 beide, 1 alleen a->b, 2 alleen b->a (wordt bij omdraaien voor R1 omgezet)."""
        if a == b:
            raise Fout("lus (segment van een knoop naar zichzelf) niet ondersteund")
        for k in (a, b):
            if k[0] == "o" and klasse < self.groep(k):
                raise Fout(f"knoop {k[1]:#x} staat in groep {self.groep(k)}; een segment van klasse {klasse} "
                           f"zou hem naar een andere groep verplaatsen (nog niet ondersteund)")
        for q in verts:
            if not (0 < q[0] < self.lim[0] and 0 < q[1] < self.lim[1]):
                raise Fout(f"vertex {q} ligt niet strikt binnen de tegel")
        self.segs.append(dict(a=a, b=b, verts=[tuple(v) for v in verts], k=klasse, tpl=sjabloon, s2=s2,
                              v=snelheid, r=richting, L=lengte_m))

    # ---- herbouw
    def bouw(self):
        t, lay = self.t, self.lay
        u = t.u
        G = t.groups()
        bn = t.by_node()
        # graad en laagste klasse per knoop
        deg = collections.Counter()
        lo = {}
        for s in self.segs:
            for k in (s["a"], s["b"]):
                deg[k] += 1
                lo[k] = min(lo.get(k, 99), s["k"])
        for k in self.knopen:
            if k[0] == "o":
                grp = next(g for g, (_, _, _, n0, n1) in enumerate(G) if n0 <= k[1] < n1)
                if lo.get(k, 99) < grp:
                    raise Fout(f"knoop {k[1]:#x}: nieuw segment van klasse {lo[k]} zou de knoopgroep {grp} verlagen")
            elif k not in deg:
                raise Fout(f"nieuwe knoop {k[1]} zonder segment")
        ratio = T.seg_ratio(t)
        ins = collections.defaultdict(list)
        # S4 + P7: per klassegroep aan het eind, in invoervolgorde
        s4_volg, recs = [], []
        for s in self.segs:
            A, B = self.xy(s["a"]), self.xy(s["b"])
            if A == B:
                raise Fout("segment met gelijke begin- en eindcoördinaat")
            fwd = A < B
            shape = [A] + s["verts"] + [B]
            if not fwd:
                shape = shape[::-1]
            rec = bytearray(u[s["tpl"]:s["tpl"] + 32])
            if t.cls(s["tpl"]) != s["k"]:
                raise Fout(f"voorbeeldsegment {s['tpl']:#x} heeft klasse {t.cls(s['tpl'])}, niet {s['k']}")
            if s["v"] is not None:
                rec[0x0a] = (rec[0x0a] & 0xe0) | s["v"]
            r = s["r"] if fwd or s["r"] == 0 else 3 - s["r"]
            rec[0x0b] = (rec[0x0b] & 0xcf) | (r << 4)
            L = s["L"] if s["L"] is not None else t.length(shape) * ratio
            rec[0x0c:0x0e] = struct.pack(">H", max(1, min(0xffff, round(L))))
            rec[0x0e] = round(t.bearing(shape)) % 256
            rec[0x0f] = round(t.bearing(shape[::-1])) % 256
            rec[0x18] = rec[0x19] = 0
            rec[0x1d] &= 0xfe                                    # geen huisnummers
            g = s["k"]
            s_end = G[g][2]
            i4 = (s_end - t.p4) // 32
            i7 = (h(u, s_end + 4) - t.p7) // 6
            ins[4].append((i4, bytes(rec), g))
            for v in shape[1:-1]:
                ins[7].append((i7, struct.pack(">HHH", v[0], v[1], 0), g))
            s4_volg.append(dict(seg=s, fwd=fwd, nverts=len(shape) - 2, i4=i4))
        # P5: nieuwe knopen op (x, y) in hun groep
        nieuwe = [k for k in self.knopen if k[0] == "n"]
        n5_volg = []
        for k in sorted(nieuwe, key=lambda k: (lo[k], k[1])):
            g = lo[k]
            n0, n1 = G[g][3], G[g][4]
            i5 = next((o for o in range(n0, n1, 8) if t.xy(o) > k[1]), n1)
            i5 = (i5 - t.p5) // 8
            fl = 0xc000 | 0x1000 | (nn_cat(deg[k]) << 8)        # niveau 3, bit 12 (zoals 0xd100 in Test D)
            ins[5].append((i5, struct.pack(">HHHH", k[1][0], k[1][1], 0, fl), g))
            n5_volg.append(k)
        # S2/S14/tekst voor nieuwe straten
        p2, n2 = t.tab[2]
        p14, n14 = t.tab[14]
        # Lay.blob_end = laatste niet-nul byte + 1: de nul van de laatste bestaande tekst valt erbuiten
        blob_extra = bytearray(b"\0") if self.straten else bytearray()
        s2_volg = []
        oud_blob_einde = lay.blob_end
        tx = lambda o: bytes(u[o:u.index(0, o)]) if o else b""
        namen = [tx(h(u, p2 + 10 * i)) for i in range(n2)]
        genoemd = [i for i in range(n2) if h(u, p2 + 10 * i)]
        if self.straten and [sorteer(namen[i]) for i in genoemd] != sorted(sorteer(namen[i]) for i in genoemd):
            raise Fout("S2 is in deze tegel niet op naam gesorteerd (sleutel: sorteer()); nieuwe namen niet ondersteund")
        for j, st in enumerate(self.straten):
            nb = st["naam"].encode("latin-1")
            # sorteerplek: na de laatste genoemde S2 met naam <= nb (vóór het naamloze slotrecord)
            pos = next((i for i in genoemd if sorteer(namen[i]) > sorteer(nb)), genoemd[-1] + 1 if genoemd else n2 - 1)
            tekst_off = oud_blob_einde + len(blob_extra)       # oude coördinaten; wordt na rebuild omgerekend
            blob_extra += nb + b"\0"
            tpl = bytearray(u[st["sjabloon"]:st["sjabloon"] + 10])
            nxt = p2 + 10 * pos                                  # het S2-record dat na de nieuwe komt
            i14 = (h(u, nxt + 6) - p14) // 4
            rec2 = struct.pack(">HHHHH", tekst_off, 0, st["s1"], 0, 0)
            ins[2].append((pos, rec2, None))
            s14 = bytearray(u[h(u, st["sjabloon"] + 6):h(u, st["sjabloon"] + 6) + 4]) if h(u, st["sjabloon"] + 6) else bytearray(b"\0\0\x04\x08")
            struct.pack_into(">H", s14, 0, tekst_off)
            ins[14].append((i14, bytes(s14), None))
            s2_volg.append(dict(j=j, pos=pos, i14=i14, nxt=nxt, tekst_off=tekst_off))
        u2, m, newpos = lay.rebuild(dict(ins), blob_extra=bytes(blob_extra))
        u2 = bytearray(u2)
        # oude tekstoffsets in de nieuwe records omrekenen: blob schuift als geheel
        blob_new = h(u2, 8 + 4 * 14) + 4 * h(u2, 8 + 4 * 14 + 2)
        dblob = blob_new - lay.blob
        # newpos volgt de gesorteerde invoegvolgorde; reconstrueer welke invoeging waar staat
        def plaats(k, lijst):
            order = sorted(range(len(lijst)), key=lambda i: lijst[i][0])      # stabiel, zoals rebuild
            pos = [None] * len(lijst)
            for n, i in enumerate(order):
                pos[i] = newpos[k][n]
            return pos
        pos4, pos5, pos7 = plaats(4, ins[4]), plaats(5, ins[5]), plaats(7, ins[7])
        pos2, pos14 = plaats(2, ins[2]), plaats(14, ins[14])
        # S2/S14 nieuwe records invullen
        p14n = h(u2, 8 + 4 * 14)
        s2_nieuw = {}
        for st, o2, o14 in zip(s2_volg, pos2, pos14):
            stt = self.straten[st["j"]]
            struct.pack_into(">H", u2, o2, st["tekst_off"] + dblob)
            struct.pack_into(">H", u2, o14, st["tekst_off"] + dblob)
            struct.pack_into(">H", u2, o2 + 4, m(1, stt["s1"]))
            struct.pack_into(">H", u2, o2 + 6, o14)
            s2_nieuw[st["j"]] = o2
        # S2 +8 (stadsdeellijst in S14) rekent rebuild om; nieuw record = waarde van het volgende (lege lijst)
        for o2 in sorted(s2_nieuw.values(), reverse=True):
            struct.pack_into(">H", u2, o2 + 8, h(u2, o2 + 10 + 8))
        # knoopoffsets
        def koff(k):
            if k[0] == "o":
                return m(5, k[1])
            return pos5[n5_volg.index(k)]
        # S4 invullen (achteraan beginnen i.v.m. lege bereiken = waarde van het volgende record)
        vi = 0
        vstart = []
        for sv in s4_volg:
            vstart.append(vi); vi += sv["nverts"]
        for idx in sorted(range(len(s4_volg)), key=lambda i: pos4[i], reverse=True):
            sv, so = s4_volg[idx], pos4[idx]
            s = sv["seg"]
            a, b = koff(s["a"]), koff(s["b"])
            start, end = (a, b) if sv["fwd"] else (b, a)
            struct.pack_into(">HH", u2, so, start, end)
            if sv["nverts"]:
                struct.pack_into(">H", u2, so + 4, pos7[vstart[idx]])
            for f in (0x12, 0x14, 0x16, 0x1e):
                struct.pack_into(">H", u2, so + f, h(u2, so + 32 + f))
            s2 = s["s2"]
            struct.pack_into(">H", u2, so + 0x1a, m(2, s2[1]) if s2[0] == "o" else s2_nieuw[s2[1]])
        # lege vertexbereiken (nieuw zonder vertices, of oud en leeg) = +4 van het volgende record; van achter naar
        # voor, zodat een oud leeg record vlak vóór ingevoegde segmenten niet achter hun vertices gaat wijzen
        leeg_oud = {m(4, t.p4 + 32 * i) for i in range(t.n4) if h(u, t.p4 + 32 * i + 4) == h(u, t.p4 + 32 * i + 36)}
        leeg_nw = {pos4[i] for i, sv in enumerate(s4_volg) if not sv["nverts"]}
        p4n, n4n = h(u2, 8 + 16), h(u2, 8 + 16 + 2)
        for so in range(p4n + 32 * (n4n - 1), p4n - 1, -32):
            if so in leeg_oud or so in leeg_nw:
                struct.pack_into(">H", u2, so + 4, h(u2, so + 36))
        # knoopvlaggen bijwerken
        for k in self.knopen:
            o = koff(k)
            fl = h(u2, o + 6)
            d = deg[k] + (len(bn[k[1]]) if k[0] == "o" else 0)
            if ((fl >> 8) & 0xf) in (0, 1, 5):
                struct.pack_into(">H", u2, o + 6, (fl & ~0x0f00) | (nn_cat(d) << 8))
        t2 = T.Tile(bytes(u2))
        T.relink(t2, [koff(k) for k in self.knopen])
        info = dict(s4_nieuw=sorted(pos4), n5_nieuw=sorted(pos5), s2_nieuw=sorted(s2_nieuw.values()),
                    ongemapt=list(lay.ongemapt), i4_min=min((sv["i4"] for sv in s4_volg), default=None))
        return bytes(t2.u), m, info


# ---------------------------------------------------------------- buiten de tegel
def unpack_page(c, idx, b):
    _, ty, comp, n = idx[b]
    raw = c.read(b * 512, n * 512)
    if comp >> 8 == 2:
        return raw, raw[:8] + zlib.decompress(raw[8:]), None
    if comp >> 8 == 1:
        u, info = dec01.decode(raw)
        return raw, bytes(u), info
    return raw, raw, None


def xref_hits(blk, pad=None):
    kand = [os.path.join(HERE, "..", "work", "ref", f"xref_{blk:x}{x}.json") for x in ("", "_0e")]
    bestanden = [pad] if pad else [f for f in kand if os.path.exists(f)]
    if not bestanden:
        raise Fout(f"geen xref-bestand: draai eerst tools/xref0.py {blk:x}")
    typen, xr = set(), []
    for f in bestanden:
        hs = json.load(open(f))["hits"]
        typen |= {x["type"] for x in hs}
        xr += hs
    if 0x0e not in typen:
        raise Fout(f"geen 0x0e-verwijzingen in {bestanden}: draai tools/xref0.py {blk:x} met --types 4,e,10,17")
    seen, hits = set(), []
    for x in xr:
        key = (x["type"], x["blk"], x["off"])
        if key not in seen:
            seen.add(key); hits.append(x)
    return hits


class Staat:
    """Gedeelde paginastaat voor meerdere tegels in één run.
    Stap 1: herbouwde tegels registreren (herbouwd()); stap 2: extern() per tegel; stap 3: afronden()."""
    def __init__(self, c, idx):
        self.c, self.idx = c, idx
        self.pages = {}            # b -> dict(raw, u, info, gewijzigd)
        self.maps = {}             # herbouwde tegel -> (oude Tile, mapper)

    def page(self, b):
        if b not in self.pages:
            raw, uu, inf = unpack_page(self.c, self.idx, b)
            self.pages[b] = dict(raw=raw, u=bytearray(uu), info=inf, gewijzigd=False, herbouwd=False)
        return self.pages[b]

    def herbouwd(self, blk, t, u2, m):
        self.maps[blk] = (t, m)
        self.pages[blk] = dict(raw=None, u=bytearray(u2), info=None, gewijzigd=True, herbouwd=True)

    def veld(self, b, off, sec):
        """Offset van een veld (record in sectie sec, oud) in de huidige lay-out van pagina b."""
        if b in self.maps:
            t, m = self.maps[b]
            start = t.tab[sec][0]
            rs = Lm.RS[sec]
            rec = start + (off - start) // rs * rs
            return m(sec, rec) + (off - rec)
        return off


def extern(staat, blk, info, hits):
    """Werk 0x04, 0x0c, 0x0e, 0x10, 0x17, P6-twins en S10/S13 van buren bij voor de herbouwde tegel blk."""
    t, m = staat.maps[blk]
    t2 = T.Tile(bytes(staat.pages[blk]["u"]))
    verslag = collections.Counter()
    oud_op = {m(4, t.p4 + 32 * i): i for i in range(t.n4)}
    volg = [oud_op.get(t2.p4 + 32 * j) for j in range(t2.n4)]
    if sum(1 for v in volg if v is None) != len(info["s4_nieuw"]):
        raise Fout("S4-volgorde klopt niet met het aantal nieuwe segmenten")
    eerste = t.p4 + 32 * info["i4_min"] if info["i4_min"] is not None else None
    for x in hits:
        b = x["blk"]
        if x["type"] == 0x04:
            pg = staat.page(b)
            uu = pg["u"]
            n = h(uu, 0x0a)
            if n != t.n4:
                raise Fout(f"0x04 {b:#x}: aantal {n} != {t.n4}")
            leeg = struct.pack(">HHHHH", 0x7fff, 0x7fff, 0x7fff, 0x7fff, 0)
            body = b"".join(leeg if v is None else bytes(uu[0x10 + 10 * v:0x10 + 10 * v + 10]) for v in volg)
            tail = bytes(uu[0x10 + 10 * n:])
            new = bytearray(bytes(uu[:0x10]) + body + tail)
            new = new[:len(uu)] if len(new) > len(uu) and not any(new[len(uu):]) else new
            new += b"\0" * (-len(new) % 512)
            struct.pack_into(">H", new, 0x0a, t2.n4)
            pg["u"], pg["gewijzigd"] = new, True
            verslag["0x04_records"] += len(info["s4_nieuw"])
        elif x["type"] in (0x0c, 0x0e, 0x10) and "s4" in x:
            if x["type"] == 0x0c and not x.get("ok"):
                raise Fout(f"0x0c {b:#x}+{x['off']:#x}: pointer zonder geldige S4-offset; niet ondersteund")
            if b in staat.maps:
                raise Fout(f"{x['type']:#x}-verwijzing in herbouwde tegel {b:#x}?")
            nv = m(4, x["s4"])
            if nv != x["s4"]:
                pg = staat.page(b)
                assert h(pg["u"], x["off"] + 4) == x["s4"]
                struct.pack_into(">H", pg["u"], x["off"] + 4, nv)
                pg["gewijzigd"] = True
                verslag[f"{x['type']:#04x}_verschoven"] += 1
            else:
                verslag[f"{x['type']:#04x}_ongewijzigd"] += 1
            if x["type"] == 0x0e and x.get("aantal", 1) > 1:
                j0 = (nv - t2.p4) // 32
                if any(v is None for v in volg[j0:j0 + x["aantal"]]):
                    raise Fout(f"0x0e-run {b:#x}+{x['off']:#x} zou een nieuw segment omvatten")
        elif x["type"] == 0x17:
            vals = [v for v in (x.get("w4"), x.get("w6")) if v]
            if eerste is not None and any(eerste <= v < t.p4 + 32 * t.n4 and (v - t.p4) % 32 == 0 for v in vals):
                raise Fout(f"0x17 {b:#x}+{x['off']:#x}: mogelijk een S4-offset na het invoegpunt; niet ondersteund")
            verslag["0x17_ongewijzigd"] += 1
        elif x["type"] == 0x00 and x["veld"] == "S6twin":
            nv = m(6, x["s6"])
            pg = staat.page(b)
            off = staat.veld(b, x["off"], 6)
            assert h(pg["u"], off) == x["s6"], (hex(b), hex(off))
            if nv != x["s6"]:
                struct.pack_into(">H", pg["u"], off, nv)
                pg["gewijzigd"] = True
                verslag["S6twin_verschoven"] += 1
        elif x["type"] == 0x00 and x["veld"] in ("S10", "S13"):
            nv = m(4, x["s4"])
            if nv != x["s4"]:
                pg = staat.page(b)
                off = staat.veld(b, x["off"], 10 if x["veld"] == "S10" else 13)
                struct.pack_into(">H", pg["u"], off, nv)
                pg["gewijzigd"] = True
                verslag[f"{x['veld']}_verschoven"] += 1
    return verslag


def afronden(staat, overslaan=()):
    """Pak alle gewijzigde pagina's in (behalve `overslaan`, bijv. pagina's die verhuizen of die door
    verplaats al ingepakt zijn). Geeft (te pakken: {b: uitgepakt}, rauw: {b: bytes}, verslag)."""
    nieuw, rauw, verslag = {}, {}, collections.Counter()
    for b, pg in staat.pages.items():
        if not pg["gewijzigd"] or b in overslaan:
            continue
        uu = pg["u"]
        _, ty, comp, n = staat.idx[b]
        if comp >> 8 == 1 and not pg["herbouwd"]:
            if ty != 0:
                raise Fout(f"{b:#x}: 0x01-pagina van type {ty:#x} zou moeten veranderen")
            raw, inf = pg["raw"], pg["info"]
            old = bytes(dec01.decode(raw)[0])
            diffs = [i for i in range(len(uu)) if uu[i] != old[i]]
            rawb = bytearray(raw)
            pos = inf["p6twin"]
            done = set()
            for i in diffs:
                rec = next((r for r in ((i - 12), (i - 13)) if r in pos), None)
                if rec is None:
                    raise Fout(f"{b:#x}: wijziging op {i:#x} is geen P6-twinveld")
                if rec in done:
                    continue
                bp, width = pos[rec]
                v = h(uu, rec + 12)
                if v >> width:
                    raise Fout(f"{b:#x}: twin-offset {v:#x} past niet in {width} bits")
                big = int.from_bytes(rawb, "big")
                shift = len(rawb) * 8 - bp - width
                big = (big & ~(((1 << width) - 1) << shift)) | (v << shift)
                rawb = bytearray(big.to_bytes(len(rawb), "big"))
                done.add(rec)
            dec2, inf2 = dec01.decode(bytes(rawb))
            if bytes(dec2) != bytes(uu):
                raise Fout(f"{b:#x}: in-place patch geeft niet de verwachte uitgepakte pagina")
            if inf2["bitend"] != inf["bitend"] or dec01.tail(bytes(rawb), inf2["bitend"]) != dec01.tail(raw, inf["bitend"]):
                raise Fout(f"{b:#x}: bitstroom-einde of staart veranderd")
            rauw[b] = bytes(rawb)
            verslag["0x01_inplace"] += 1
        else:
            try:
                patchimg.pack(b, bytes(uu), staat.idx)
            except ValueError as e:
                raise Fout(f"past niet: {e}")
            nieuw[b] = bytes(uu)
            verslag["zlib"] += 1
    return nieuw, rauw, verslag


def valideer_tegel(t, u2, m, ptr):
    """Interne validatie (zoals Test D): secties, pointers, regels, oude segmenten ongewijzigd."""
    err, rep = [], {}
    st, e2 = Lm.Lay(u2, ptr).check()
    err += e2
    rep["pointers"] = st.get("ptr_ok", 0)
    voor, _ = T.check(t)
    na, _ = T.check(T.Tile(u2))
    for k in sorted(set(voor) | set(na)):
        if k.endswith("fout") and not k.startswith("R1yx") and na.get(k, 0) > voor.get(k, 0):
            err.append(f"regel {k}: {voor.get(k, 0)} -> {na.get(k)}")
    rep["regels"] = {k: na[k] for k in ("R1_ok", "R2_ok", "R4_ok", "R3_P5_klok_ok", "R3_P5_leden_ok") if k in na}
    t2 = T.Tile(u2)
    diff = 0
    for i in range(t.n4):
        so = t.p4 + 32 * i
        sn = m(4, so)
        if t.shape(so) != t2.shape(sn) or t.name(so) != t2.name(sn):
            diff += 1
        else:
            r0, r1 = bytearray(t.u[so:so + 32]), bytearray(u2[sn:sn + 32])
            for f in (0, 2, 4, 6, 8, 0x12, 0x14, 0x16, 0x1a, 0x1e):
                r0[f:f + 2] = r1[f:f + 2] = b"\0\0"
            # graadcategorie mag veranderen, segmentvelden niet
            if r0 != r1:
                diff += 1
    if diff:
        err.append(f"{diff} oude segmenten veranderd")
    rep["oude_segmenten_gelijk"] = t.n4 - diff
    # alle oude straatnamen nog gelijk
    p2, n2 = t.tab[2]
    tx = lambda uu, o: bytes(uu[o:uu.index(0, o)]) if o else b""
    namen_oud = [tx(t.u, h(t.u, p2 + 10 * i)) for i in range(n2)]
    namen_nw = [tx(u2, h(u2, m(2, p2 + 10 * i))) for i in range(n2)]
    if namen_oud != namen_nw:
        err.append("oude S2-namen veranderd")
    s14_oud = [tx(t.u, h(t.u, o)) for o in range(t.tab[14][0], t.tab[14][0] + 4 * t.tab[14][1], 4)]
    s14_nw = [tx(u2, h(u2, m(14, o))) for o in range(t.tab[14][0], t.tab[14][0] + 4 * t.tab[14][1], 4)]
    if s14_oud != s14_nw:
        err.append("oude S14-teksten veranderd")
    # S2 +8 wijst nog naar dezelfde stadsdeelnaam
    for i in range(n2):
        v = h(t.u, p2 + 10 * i + 8)
        if t.tab[14][0] <= v < t.tab[14][0] + 4 * t.tab[14][1]:
            if tx(t.u, h(t.u, v)) != tx(u2, h(u2, h(u2, m(2, p2 + 10 * i) + 8))):
                err.append(f"S2[{i}] +8 wijst niet meer naar dezelfde S14-tekst"); break
    return err, rep
