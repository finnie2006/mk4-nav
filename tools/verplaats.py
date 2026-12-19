#!/usr/bin/env python3
"""Dry-run: een pagina (wegtegel) naar nieuwe blokken achteraan DB_1 verhuizen en elke verwijzing omzetten.

  python3 tools/verplaats.py --tegel 582fe9 [--inhoud u.bin] [--blokken N] [--diepte 4] [--json rapport.json]

Stappen (zonder --out alles in het geheugen; met --out daarna een nieuw image + nacontrole op schijf):
 1. Opsporen: work/ref/ptrscan_<image>.bin (tools/ptrscan.py) zegt welke pagina's de oude pointer noemen;
    alleen die worden opnieuw uitgepakt en op elke byte-offset doorzocht. Daarnaast een ruwe scan van alles
    in het image buiten DB_0/DB_1 (TPD, CARINET, ...). Elke vondst wordt ingedeeld; een **onbekende** vondst
    (type/veld niet op de witte lijst, of semantisch niet kloppend) stopt de run met type, blok en offset.
 2. Verhuizen: de pagina krijgt een nieuwe eigen pointer op het eerste vrije blok na de database. De oude
    pagina blijft onaangeroerd liggen (er verschuift niets). Elke verwijzer krijgt de nieuwe pointer en
    wordt opnieuw ingepakt in zijn eigen blokken; past dat niet, dan verhuist die pagina op dezelfde manier
    mee (recursief, met diepte- en luslimiet; de keten wordt gelogd).
 3. Grenzen (hard): per pagina <= 96 blokken op schijf en <= 96 uitgepakt (blok0 +0x22 = 0x60), aantal in
    de pointer <= 0x7f, blok binnen bestand 1 (22 bits). Rapport: DB_1-/ISO-groei tegen DVD5.
 4. Controles: vóór (aantal vondsten per soort) en na (in het geheugen opnieuw uitgepakt: 0 keer de oude
    pointer buiten de kop van de oude pagina, de nieuwe pointer precies even vaak; ISO-kop via isoinfo
    op een kopie van alleen de systeemsectoren).
"""
import argparse, collections, json, os, shutil, struct, subprocess, sys, tempfile, zlib
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cpr, dec01, patchimg, ptrscan
from cpr import CPR
from walk import index_voor

MAXBLK = 0x60          # grootste pagina (blokken) op deze schijf, zowel op schijf als uitgepakt
BESTAND1 = 0x400000    # eerste logische blok van DB_1
DVD5 = 2298496         # sectoren van 2048 B op een enkellaagse DVD±R
H = lambda u, o: struct.unpack_from(">H", u, o)[0]
I = lambda u, o: struct.unpack_from(">I", u, o)[0]


class Stop(Exception):
    pass


def tabellen(u, k=15):
    return [struct.unpack_from(">HH", u, 8 + 4 * i) for i in range(k)]


def alle_offsets(u, pat):
    i = u.find(pat)
    while i >= 0:
        yield i
        i = u.find(pat, i + 1)


# ------------------------------------------------------------------ indelen van een vondst
class Doel:
    """Wat we van de te verhuizen pagina weten voor de semantische controles."""
    def __init__(self, blk, u, ty):
        self.blk, self.u, self.ty = blk, u, ty
        self.s4 = self.s6 = None
        if ty == 0:
            T = tabellen(u)
            self.s4 = (T[4][0], T[4][1], 32)
            self.s6 = (T[6][0], T[6][1], 16)
            self.bbox = struct.unpack_from(">iiii", u, 0x44)

    def ok_s4(self, o):
        if not self.s4:
            return False
        a, n, r = self.s4
        return a <= o < a + r * n and (o - a) % r == 0

    def ok_s6(self, o):
        if not self.s6:
            return False
        a, n, r = self.s6
        return a <= o < a + r * n and (o - a) % r == 0

    def in_box(self, x, y, marge=0x4000):
        x0, y0, x1, y1 = self.bbox
        return x0 - marge <= x <= x1 + marge and y0 - marge <= y <= y1 + marge


def indelen(ty, b, u, off, doel):
    """Geeft een korte soortnaam of gooit Stop. ty/b/u = verwijzende pagina, off = offset van de pointer."""
    def stop(reden):
        raise Stop(f"onbekende verwijzing: pagina {b:#x} type {ty:#04x} offset {off:#x}: {reden}")
    if off == 0:
        if b == doel.blk:
            return "eigen kop"
        stop("pointer op offset 0 van een andere pagina")
    if off % 2:
        # MIPS laadt 32-bit velden uitgelijnd; deze structuren zijn minstens 2-uitgelijnd. Een oneven offset is
        # dus geen pointerveld maar een toevallig bytepatroon (bitstroom/tekst): niet herschrijven, wel tellen.
        return "toeval (oneven offset)"
    if doel.ty != 0:
        stop(f"doeltype {doel.ty:#x}: alleen wegtegels (type 0) zijn op de witte lijst")
    if ty == 0x09:
        a, n = struct.unpack_from(">HH", u, 0x0c)
        if a <= off < a + 4 * n and (off - a) % 4 == 0:
            return "0x09 index"
        stop(f"buiten de pointerlijst {a:#x}+4*{n}")
    if ty == 0x0e:
        T = tabellen(u, 3)
        a, n = T[2]
        if a <= off < a + 24 * n and (off - a) % 24 == 0x10:
            s4, k = struct.unpack_from(">HH", u, off + 4)
            if doel.ok_s4(s4) and k >= 1:
                return "0x0e T2-run"
            stop(f"T2-run met ongeldige S4 {s4:#x}/{k}")
        stop("niet op T2 +0x10")
    if ty == 0x10:
        s4, vlag = struct.unpack_from(">HH", u, off + 4)
        for a, n in tabellen(u, 6):
            if n and a <= off < a + 8 * n and (off - a) % 8 == 0 and doel.ok_s4(s4) and vlag in (0, 1, 2):
                return "0x10 segment"
        stop(f"geen 8-byte record met geldige S4 ({s4:#x}, vlag {vlag})")
    if ty == 0x19:
        # vermoed (gemeten over alle 282 pagina's: 82.965 van 83.011 tegelpointers): record met de tegelpointer,
        # 4-uitgelijnd, u16 0x0001 op +14, meestal naast pointers naar andere 0x19-pagina's; geen tegel-offsets
        if off % 4 == 0 and off + 16 <= len(u) and H(u, off + 14) == 1:
            return "0x19 net"
        stop("geen 0x19-record (verwacht 4-uitgelijnd met 0x0001 op +14)")
    if ty == 0x0c:
        if off + 6 <= len(u) and doel.ok_s4(H(u, off + 4)):
            return "0x0c stad"
        stop(f"geen geldige S4-offset na de pointer ({H(u, off + 4):#x})")
    if ty == 0x04:
        if off == 0x0c:
            return "0x04 kop"
        stop("niet op kop +0x0c")
    if ty == 0x17:
        if off >= 8:
            x, y = struct.unpack_from(">ii", u, off - 8)
            if doel.in_box(x, y):
                return "0x17 TMC"
        stop("geen coördinaat binnen de tegel vóór de pointer")
    if ty in (0, 1, 2, 3):
        T = tabellen(u)
        if off == 0x58:
            return f"type {ty} kop +0x58"
        # (tabel, recordgrootte, veld): S6 randknoop +8 (buurpagina), S8 rooster (4 B), S9 buren,
        # S10/S13 (pointer + S4-offset in de doeltegel)
        for k, rs, veld in ((6, 16, 8), (8, 4, 0), (9, 8, 0), (10, 8, 0), (13, 8, 0)):
            a, n = T[k]
            if n and a <= off < a + rs * n and (off - a) % rs == veld:
                if k == 6:
                    tw = H(u, off + 4)
                    if ty == 0 and not doel.ok_s6(tw):
                        stop(f"S6-twin {tw:#x} is geen S6-record van de doeltegel")
                if k in (10, 13) and ty == 0 and not doel.ok_s4(H(u, off + 4)):
                    stop(f"S{k}-record met ongeldige S4 {H(u, off + 4):#x}")
                return f"type {ty} S{k}"
        stop("niet in een bekende tabel (S6 +8, S8, S9, S10/S13 +0, kop +0x58)")
    stop("type niet op de witte lijst")


# ------------------------------------------------------------------ inpakken
def inpakken(b, u, ty, comp, blokken):
    """Pak uitgepakte pagina u in voor `blokken` blokken in het oorspronkelijke formaat (of zlib).
    Geeft (ruwe pagina, compressieveld) of None als het niet past."""
    nn = len(u) // 512
    if comp >> 8 == 0:
        if len(u) > blokken * 512:
            return None
        return bytes(u) + bytes(blokken * 512 - len(u)), comp
    tabel = {b: (b, ty, comp, blokken)}
    try:
        page, cf, _ = patchimg.pack(b, bytes(u), tabel)
    except ValueError:
        if comp >> 8 == 1 and ty != 0:
            raise Stop(f"pagina {b:#x} type {ty:#04x} is 0x01 zonder encoder en verandert (in-place patch niet gebouwd)")
        return None
    return page, cf


def uitpakken(raw, comp):
    if comp >> 8 == 2:
        return raw[:8] + zlib.decompress(raw[8:])
    if comp >> 8 == 1:
        return bytes(dec01.decode(raw)[0])
    return raw


# ------------------------------------------------------------------ hoofdlogica
class Verhuizing:
    """Eén of meer verhuizingen in het geheugen.

    overlay: {blok: uitgepakte inhoud} van pagina's die al in het geheugen gewijzigd zijn (bijv. door
    osmaanvul/namen0e); die inhoud geldt dan als uitgangspunt. Na elke verhuizing worden de index
    (self.idx) en het eerste vrije blok (self.vrij = nieuwe lengte van DB_1) bijgewerkt, zodat een volgende
    verhuizing in dezelfde run daarop voortbouwt. Een verwijzer die zelf al verhuisd is, wordt op zijn
    nieuwe plek bijgewerkt."""
    def __init__(self, src, diepte, krap=(), overlay=None, log=None):
        self.src, self.diepte, self.krap = src, diepte, set(krap)
        self.log = log or (lambda m: None)
        self.c = CPR(src)
        self.idx = {r[0]: r for r in index_voor(src)}
        self.cache = ptrscan.laad(src)
        self.overlay = dict(overlay or {})
        self.idx0 = set(self.idx)                # pagina's van het bronimage
        self.vrij = max(b + n for b, ty, comp, n in self.idx.values())    # eerste vrije blok
        self.start_vrij = self.vrij
        self.nieuw = {}          # nieuw blok -> (oude blok, ruwe pagina, compveld, type)
        self.gewijzigd = {}      # bestaand blok -> (ruwe pagina, compveld, uitgepakt)
        self.uitgepakt = {}      # blok -> uitgepakte inhoud (laatste stand, in het geheugen)
        self.keten = []
        self.vondsten = collections.Counter()
        self.verhuisd = {}       # oude ptr -> nieuwe ptr
        self.naar = {}           # oud blok -> nieuw blok
        self.lijsten = {}        # oude ptr -> [(blok, type, offset, soort)]

    def pagina(self, b):
        b = self.naar.get(b, b)
        if b in self.uitgepakt:
            return self.uitgepakt[b]
        if b in self.overlay:
            self.uitgepakt[b] = bytes(self.overlay[b])
            return self.uitgepakt[b]
        _, ty, comp, n = self.idx[b]
        u = uitpakken(self.c.read(b * 512, n * 512), comp)
        self.uitgepakt[b] = u
        return u

    def verhuis(self, b, inhoud=None, blokken=None, niveau=0, pad=()):
        if niveau > self.diepte:
            raise Stop(f"dieptelimiet {self.diepte} bereikt: {' -> '.join(hex(x) for x in pad)}")
        if b in pad:
            raise Stop(f"lus: {' -> '.join(hex(x) for x in pad + (b,))}")
        if b in self.naar:
            raise Stop(f"{b:#x} is in deze run al verhuisd (naar {self.naar[b]:#x})")
        _, ty, comp, n = self.idx[b]
        oud = (b << 8) | n
        u = bytearray(inhoud if inhoud is not None else self.pagina(b))
        if len(u) // 512 > MAXBLK:
            raise Stop(f"{b:#x}: uitgepakt {len(u) // 512} blokken > {MAXBLK}")
        doel = Doel(b, bytes(u), ty)
        # 1. opsporen
        verwijzers = ptrscan.wie(self.cache, oud)
        if self.cache.get(b) is None:
            raise Stop(f"{b:#x}: pagina zelf niet gescand")
        niet_gescand = [x for x, v in self.cache.items() if v is None]
        if niet_gescand:
            raise Stop(f"{len(niet_gescand)} pagina's niet uit te pakken in de scan (bijv. {niet_gescand[0]:#x})")
        pat = struct.pack(">I", oud)
        lijst = []
        for r in verwijzers:
            ru = bytes(u) if r == b else self.pagina(r)
            rty = self.idx[r][1]
            for off in alle_offsets(ru, pat):
                soort = indelen(rty, r, ru, off, doel)
                lijst.append((r, rty, off, soort))
        self.lijsten[oud] = lijst
        zelf = [off for r, _, off, s_ in lijst if r == b and not s_.startswith("toeval")]   # kop + eigen verwijzingen
        voor = collections.Counter(s for *_, s in lijst)
        self.keten.append(dict(niveau=niveau, blok=hex(b), type=hex(ty), oud=f"{oud:08x}", vondsten=dict(voor)))
        # 2. nieuwe plek en inpakken (blokken = zo weinig mogelijk, of gevraagd)
        nieuw_b = self.vrij
        if nieuw_b - BESTAND1 + MAXBLK > 0x3fffff:
            raise Stop("geen ruimte meer in de 22-bit blokruimte van DB_1")
        beste = None
        for k in ([blokken] if blokken else range(1, MAXBLK + 1)):
            if k > MAXBLK:
                raise Stop(f"{b:#x}: {k} blokken > {MAXBLK}")
            for off in zelf:
                u[off:off + 4] = struct.pack(">I", (nieuw_b << 8) | k)
            beste = inpakken(nieuw_b, u, ty, comp, k)
            if beste:
                nb = k
                break
        if not beste:
            raise Stop(f"{b:#x}: past niet in {blokken or MAXBLK} blokken")
        raw, cf = beste
        nieuw = (nieuw_b << 8) | nb
        assert nb <= 0x7f and I(raw, 0) == nieuw
        self.vrij += nb
        self.idx[nieuw_b] = (nieuw_b, ty, cf, nb)              # index meteen bijwerken (DB_1-lengte = self.vrij)
        self.nieuw[nieuw_b] = (b, raw, cf, ty)
        self.uitgepakt[nieuw_b] = bytes(u)
        self.verhuisd[oud] = nieuw
        self.naar[b] = nieuw_b
        self.gewijzigd.pop(b, None)       # eerder als verwijzer bijgewerkt: de oude plek blijft nu ongewijzigd
        self.keten[-1].update(nieuw=f"{nieuw:08x}", blokken=f"{n} -> {nb}",
                              compressie=f"{comp:#06x} -> {cf:#06x}")
        self.log(f"{'  ' * niveau}verhuis {b:#x} (type {ty:#04x}) -> {nieuw_b:#x}: {nb} blokken, "
                 f"{len(lijst) - len(zelf)} verwijzingen in {len({x[0] for x in lijst} - {b})} pagina's")
        # 3. verwijzers omzetten
        npat = struct.pack(">I", nieuw)
        herschrijf = collections.defaultdict(list)
        for r, _, off, soort in lijst:
            if r != b and not soort.startswith("toeval"):
                herschrijf[r].append(off)
        for r in sorted(herschrijf):
            ru = bytearray(self.pagina(r))
            for off in herschrijf[r]:
                assert ru[off:off + 4] == pat
                ru[off:off + 4] = npat
            if r in self.naar:                                # verwijzer is eerder in deze run verhuisd
                rb = self.naar[r]
                self.uitgepakt[rb] = bytes(ru)
                ob, oraw, ocf, oty = self.nieuw[rb]
                res = inpakken(rb, ru, oty, ocf, len(oraw) // 512)
                if res is None:
                    raise Stop(f"verhuisde pagina {rb:#x} (was {r:#x}) past na de wijziging niet meer in {len(oraw) // 512} blokken")
                self.nieuw[rb] = (ob, res[0], res[1], oty)
                self.keten.append(dict(niveau=niveau + 1, blok=hex(r), reden=f"al verhuisd naar {rb:#x}: daar bijgewerkt"))
                continue
            self.uitgepakt[r] = bytes(ru)
            _, rty, rcomp, rn = self.idx[r]
            res = None if rty in self.krap else inpakken(r, ru, rty, rcomp, rn)
            if res is None:
                self.keten.append(dict(niveau=niveau + 1, blok=hex(r), reden=f"past na de wijziging niet meer in {rn} blokken"))
                self.verhuis(r, inhoud=bytes(ru), niveau=niveau + 1, pad=pad + (b,))
                continue
            self.gewijzigd[r] = (res[0], res[1], bytes(ru))
        self.vondsten.update(voor)
        return oud, nieuw, lijst

    def toeval(self, oud):
        """{blok: {offsets}} van vondsten van de oude pointer die als toeval zijn ingedeeld (niet herschreven)."""
        uit = collections.defaultdict(set)
        for r, _, off, so in self.lijsten.get(oud, ()):
            if so.startswith("toeval"):
                uit[r].add(off)
        return uit

    def nacontrole(self):
        """Alles opnieuw uit de ingepakte bytes in het geheugen; oude pointers weg, nieuwe even vaak."""
        fouten = []
        stand = {}
        for b, (raw, cf, u) in self.gewijzigd.items():
            terug = uitpakken(raw, cf)
            if terug[:6] + terug[8:] != u[:6] + u[8:]:
                fouten.append(f"{b:#x}: inpakken geeft niet de verwachte inhoud")
            if len(raw) != self.idx[b][3] * 512 or I(raw, 0) >> 8 != b:
                fouten.append(f"{b:#x}: lengte of eigen pointer veranderd")
            stand[b] = terug
        for nb, (ob, raw, cf, ty) in self.nieuw.items():
            terug = uitpakken(raw, cf)
            if len(terug) // 512 > MAXBLK or len(raw) // 512 > MAXBLK:
                fouten.append(f"{nb:#x}: groter dan {MAXBLK} blokken")
            if I(raw, 0) >> 8 != nb:
                fouten.append(f"{nb:#x}: eigen pointer klopt niet")
            stand[nb] = terug
        rap = {}
        for oud, nieuw in self.verhuisd.items():
            op, np_ = struct.pack(">I", oud), struct.pack(">I", nieuw)
            ob = oud >> 8
            # oude pointer: alleen nog in de oude pagina zelf en op de als toeval ingedeelde (oneven) offsets
            toe = self.toeval(oud)
            terug_naar = {nb: v[0] for nb, v in self.nieuw.items()}
            rest = []
            for r in ptrscan.wie(self.cache, oud):
                if r == ob:
                    continue
                u = stand.get(self.naar.get(r, r))
                if u is None:
                    u = self.pagina(r) if set(toe.get(r, ())) else None
                    if u is None:
                        rest.append(f"{r:#x} (niet aangepast)")
                        continue
                if set(alle_offsets(u, op)) - toe.get(r, set()):
                    rest.append(f"{r:#x}")
            for b, u in stand.items():
                if set(alle_offsets(u, op)) - toe.get(terug_naar.get(b, b), set()):
                    rest.append(f"{b:#x} (nieuw/gewijzigd)")
            n_nieuw = sum(len(list(alle_offsets(u, np_))) for b, u in stand.items() if b != nieuw >> 8)
            n_voor = sum(1 for r, _, _, so in self.lijsten[oud] if r != ob and not so.startswith("toeval"))
            zelf_voor = sum(1 for r, _, _, so in self.lijsten[oud] if r == ob and not so.startswith("toeval"))
            zelf_na = len(list(alle_offsets(stand[nieuw >> 8], np_)))
            if zelf_na != zelf_voor:
                fouten.append(f"{nieuw >> 8:#x}: eigen pointer {zelf_na} keer, verwacht {zelf_voor}")
            if rest:
                fouten.append(f"oude pointer {oud:08x} nog in {rest[:5]}")
            if n_nieuw != n_voor:
                fouten.append(f"nieuwe pointer {nieuw:08x}: {n_nieuw} vondsten, verwacht {n_voor}")
            rap[f"{oud:08x}"] = dict(nieuw=f"{nieuw:08x}", verwijzingen_voor=n_voor, verwijzingen_na=n_nieuw,
                                     oud_buiten_kop=len(rest), toeval_niet_herschreven=sum(len(v) for v in toe.values()))
        return fouten, rap


def buiten_db(src, patronen):
    """Ruwe scan van alles in het image buiten DB_0/DB_1."""
    c = CPR(src)
    hits = []
    with open(src, "rb") as f:
        stukken = [(0, c.db0_start), (c.db0_start + c.db0_size, c.db1_start)]
        for a, e in stukken:
            f.seek(a)
            d = f.read(e - a)
            for p in patronen:
                for i in alle_offsets(d, p):
                    hits.append((a + i, p.hex()))
    return hits


def _isoinfo(p):
    r = subprocess.run(["isoinfo", "-l", "-i", p], capture_output=True, text=True)
    r2 = subprocess.run(["isoinfo", "-d", "-i", p], capture_output=True, text=True)
    regel = next((l for l in r.stdout.splitlines() if l.rstrip().endswith("DB_1")), "")
    vol = next((l for l in r2.stdout.splitlines() if "Volume size" in l), "")
    return r.returncode == 0 and r2.returncode == 0, regel.strip(), vol.strip()


def iso_plan(src, eind_blok):
    """Nieuwe DB_1-grootte (exact tot het laatste blok) en volumegrootte; isoinfo op een kopie van de
    systeemsectoren. Stopt als DB_1 niet het laatste bestand op de schijf is."""
    iso = cpr.iso_db(src)
    e1, oud_db1, rec = iso["DB_1"]
    oud_vol, pvd_vol = iso["volume"]
    db1 = (eind_blok - BESTAND1) * 512
    if db1 > oud_db1 and (e1 + -(-oud_db1 // 2048) != oud_vol or os.path.getsize(src) != oud_vol * 2048):
        raise Stop(f"DB_1 is niet het laatste extent van het volume (DB_1 eindigt op sector "
                   f"{e1 + -(-oud_db1 // 2048)}, volume {oud_vol}, image {os.path.getsize(src) // 2048})")
    if db1 < oud_db1:
        raise Stop("DB_1 zou krimpen")
    sect = max(oud_vol, e1 + -(-db1 // 2048))
    with open(src, "rb") as f:
        kop = bytearray(f.read(max(600 * 2048, rec + 2048)))
    struct.pack_into("<I", kop, pvd_vol, sect); struct.pack_into(">I", kop, pvd_vol + 4, sect)
    struct.pack_into("<I", kop, rec + 10, db1); struct.pack_into(">I", kop, rec + 14, db1)
    with tempfile.TemporaryDirectory() as t:
        p = os.path.join(t, "kop.iso")
        open(p, "wb").write(kop)
        ok, regel, vol = _isoinfo(p)
    ok = ok and str(db1) in regel and str(sect) in vol
    return dict(db1_oud=oud_db1, db1_nieuw=db1, groei_bytes=db1 - oud_db1,
                volume_oud=oud_vol, volume_nieuw=sect, dvd5_sectoren=DVD5, past_dvd5=sect <= DVD5,
                dvd5_rest_mb=round((DVD5 - sect) * 2048 / 1e6, 1),
                pvd_offset=pvd_vol, db1_record_offset=rec + 10,
                isoinfo=dict(ok=ok, db1_regel=regel, volume=vol))


# ------------------------------------------------------------------ echt schrijven
def schrijven(V, src, out, plan, log=print):
    """Kopie van src -> out; gewijzigde pagina's op hun plek, nieuwe pagina's achteraan DB_1,
    DB_1-grootte (directoryrecord) en volumegrootte (PVD) bijgewerkt. Schrijft nooit in src."""
    if os.path.realpath(out) == os.path.realpath(src) or os.path.realpath(out) == os.path.realpath(cpr.IMG):
        raise Stop("--out mag niet het bronimage of het origineel zijn")
    if os.path.exists(out):
        raise Stop(f"{out} bestaat al; kies een nieuwe naam (er wordt nooit over een image heen geschreven)")
    c = CPR(src)
    nieuw = sorted(V.nieuw)
    b = V.start_vrij
    for nb in nieuw:                                   # aaneengesloten vanaf het oude eind
        if nb != b:
            raise Stop(f"nieuwe pagina's niet aaneengesloten ({nb:#x} != {b:#x})")
        b += len(V.nieuw[nb][1]) // 512
    if b != V.vrij or (V.start_vrij - BESTAND1) * 512 != c.db1_size:
        raise Stop("nieuwe pagina's sluiten niet aan op het eind van DB_1")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    tmp = out + ".deel"
    log(f"kopieer {src} -> {out} ...")
    shutil.copyfile(src, tmp)
    with open(tmp, "r+b") as f:
        for blk, (raw, cf, u) in sorted(V.gewijzigd.items()):
            f.seek(c.img_offset(blk * 512)); f.write(raw)
        for nb in nieuw:
            raw = V.nieuw[nb][1]
            f.seek(c.db1_start + (nb - BESTAND1) * 512); f.write(raw)
        f.truncate(plan["volume_nieuw"] * 2048)
        for o, v in ((plan["pvd_offset"], plan["volume_nieuw"]), (plan["db1_record_offset"], plan["db1_nieuw"])):
            f.seek(o); f.write(struct.pack("<I", v) + struct.pack(">I", v))
    os.replace(tmp, out)
    cue = os.path.splitext(out)[0] + ".cue"
    open(cue, "w").write(f'FILE "{os.path.basename(out)}" BINARY\n  TRACK 01 MODE1/2048\n    INDEX 01 00:00:00\n')
    log(f"geschreven: {len(V.gewijzigd)} gewijzigde pagina's, {len(nieuw)} nieuwe pagina('s), "
        f"volume {plan['volume_oud']} -> {plan['volume_nieuw']} sectoren")


def controle_image(V, src, out, plan, jobs, log=print):
    """Nacontrole op het geschreven image (alles van schijf, niets uit het geheugen behalve de verwachting)."""
    fouten = []
    # 1. ISO: isoinfo op het volledige image, CPR leest de nieuwe grootte
    ok, regel, vol = _isoinfo(out)
    if not (ok and str(plan["db1_nieuw"]) in regel and str(plan["volume_nieuw"]) in vol):
        fouten.append(f"isoinfo: {regel!r} / {vol!r}")
    c = CPR(out)
    if c.db1_size != plan["db1_nieuw"] or os.path.getsize(out) != plan["volume_nieuw"] * 2048:
        fouten.append("DB_1- of imagegrootte klopt niet")
    # 2. byte-vergelijking van het hele image: alleen de verwachte bereiken mogen verschillen
    cs = CPR(src)
    verwacht = [(cs.img_offset(b * 512), cs.img_offset(b * 512) + len(raw)) for b, (raw, _, _) in V.gewijzigd.items()]
    verwacht += [(plan["pvd_offset"], plan["pvd_offset"] + 8), (plan["db1_record_offset"], plan["db1_record_offset"] + 8),
                 (cs.db1_start + cs.db1_size, 1 << 62)]
    log("byte-vergelijking van het hele image ...")
    afwijkend, n_diff = [], 0
    with open(src, "rb") as fa, open(out, "rb") as fb:
        pos, CH = 0, 64 << 20
        while True:
            a, b2 = fa.read(CH), fb.read(CH)
            if not a:
                break
            if a != b2[:len(a)]:
                for i in range(0, len(a), 2048):
                    if a[i:i + 2048] != b2[i:i + 2048]:
                        o = pos + i
                        n_diff += 1
                        if not any(x <= o + 2047 and o < y for x, y in verwacht):
                            afwijkend.append(o)
            pos += len(a)
    if afwijkend:
        fouten.append(f"onverwachte verschillen op byte-offset {[hex(x) for x in afwijkend[:5]]}")
    # 3. elke geschreven pagina teruglezen, uitpakken en vergelijken
    for blk, (raw, cf, u) in V.gewijzigd.items():
        n = V.idx[blk][3]
        r = c.read(blk * 512, n * 512)
        if r != raw:
            fouten.append(f"{blk:#x}: teruggelezen bytes wijken af")
        elif uitpakken(r, cf)[8:] != u[8:]:
            fouten.append(f"{blk:#x}: uitpakken geeft niet de verwachte inhoud")
    for nb, (ob, raw, cf, ty) in V.nieuw.items():
        r = c.read(nb * 512, len(raw))
        if r != raw:
            fouten.append(f"{nb:#x}: nieuwe pagina teruggelezen wijkt af")
        elif uitpakken(r, cf)[8:] != V.uitgepakt[nb][8:]:
            fouten.append(f"{nb:#x}: nieuwe pagina uitgepakt wijkt af")
    # 4. pagina-index van het nieuwe image: origineel + nieuwe pagina's, oude pagina's onaangeroerd
    from walk import index_voor
    idx2 = {r[0]: r for r in index_voor(out)}
    extra = sorted(set(idx2) - V.idx0)
    if extra != sorted(V.nieuw) or V.idx0 - set(idx2):
        fouten.append(f"index: extra {[hex(x) for x in extra]}, verwacht {[hex(x) for x in sorted(V.nieuw)]}")
    # 5. volledige pointerscan van het nieuwe image (incrementeel t.o.v. src) en tellen op schijf
    log("pointerscan van het nieuwe image ...")
    ptrscan.bouw(out, jobs, basis_src=src)
    cache = ptrscan.laad(out)
    if any(v is None for v in cache.values()):
        fouten.append(f"{sum(v is None for v in cache.values())} pagina's niet uit te pakken")
    per = {}
    for oud, nieuw_p in V.verhuisd.items():
        ob, nb = oud >> 8, nieuw_p >> 8
        op, np_ = struct.pack(">I", oud), struct.pack(">I", nieuw_p)
        toe = V.toeval(oud)
        rest = []
        for r in ptrscan.wie(cache, oud):
            if r == ob or r in V.naar:        # oude plek van een verhuisde pagina: dood (eigen pointer hieronder gecontroleerd)
                continue
            _, ty, cf, n = idx2[r]
            if set(alle_offsets(uitpakken(c.read(r * 512, n * 512), cf), op)) - toe.get(r, set()):
                rest.append(hex(r))
        n_na = zelf_na = 0
        for r in ptrscan.wie(cache, nieuw_p):
            _, ty, cf, n = idx2[r]
            k = len(list(alle_offsets(uitpakken(c.read(r * 512, n * 512), cf), np_)))
            if r == nb:
                zelf_na = k
            else:
                n_na += k
        n_voor = sum(1 for r, _, _, so in V.lijsten[oud] if r != ob and not so.startswith("toeval"))
        zelf_voor = sum(1 for r, _, _, so in V.lijsten[oud] if r == ob and not so.startswith("toeval"))
        if rest:
            fouten.append(f"oude pointer {oud:08x} nog in {rest[:5]}")
        if n_na != n_voor or zelf_na != zelf_voor:
            fouten.append(f"nieuwe pointer {nieuw_p:08x}: {n_na}+{zelf_na} eigen, verwacht {n_voor}+{zelf_voor}")
        per[f"{oud:08x}"] = dict(nieuw=f"{nieuw_p:08x}", oud_buiten_oude_pagina=len(rest),
                                 nieuw_verwijzingen=n_na, nieuw_eigen=zelf_na,
                                 verwacht=f"{n_voor} + {zelf_voor} eigen")
    return fouten, dict(isoinfo=dict(db1=regel, volume=vol), sectoren_verschillend=n_diff,
                        onverwacht_verschillend=len(afwijkend), pagina_index=f"{len(idx2)} pagina's (+{len(extra)})",
                        per_pointer=per)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--src", default=cpr.IMG)
    ap.add_argument("--tegel", required=True, help="blok (hex) of meerdere, komma-gescheiden")
    ap.add_argument("--inhoud", help="nieuwe uitgepakte inhoud van de tegel (bijv. uit osmaanvul --bewaar)")
    ap.add_argument("--blokken", type=int, help="aantal blokken op de nieuwe plek (standaard: zo weinig mogelijk)")
    ap.add_argument("--diepte", type=int, default=4)
    ap.add_argument("--json")
    ap.add_argument("--test-krap", default="", help="TEST: doe alsof verwijzers van deze types (komma, hex) niet meer passen")
    ap.add_argument("--out", help="ECHT schrijven naar dit nieuwe image (alleen als de dry-run groen is)")
    ap.add_argument("--jobs", type=int, default=os.cpu_count())
    a = ap.parse_args()
    if a.out and a.test_krap:
        sys.exit("--test-krap is alleen voor dry-runs")
    V = Verhuizing(a.src, a.diepte, [int(x, 16) for x in a.test_krap.split(",") if x])
    tegels = [int(x, 16) for x in a.tegel.split(",")]
    for b in tegels:
        if V.idx[b][1] != 0:
            sys.exit(f"{b:#x} is geen wegtegel")
    if len(tegels) > 1 and (a.inhoud or a.blokken):
        sys.exit("--inhoud/--blokken alleen bij één tegel")
    inhoud = open(a.inhoud, "rb").read() if a.inhoud else None
    V.log = lambda m: print(m, file=sys.stderr, flush=True)
    rapport = dict(tegel=",".join(hex(b) for b in tegels), bron=a.src)
    try:
        for b in tegels:
            V.verhuis(b, inhoud=inhoud, blokken=a.blokken)
        pats = [struct.pack(">I", o) for o in V.verhuisd]
        bd = buiten_db(a.src, pats)
        if bd:
            raise Stop(f"pointer gevonden buiten de database (byte-offset in image): {bd[:5]}")
        fouten, na = V.nacontrole()
        iso = iso_plan(a.src, V.vrij)
        rapport.update(
            status="OK" if not fouten and iso["isoinfo"]["ok"] and iso["past_dvd5"] else "FOUT",
            keten=V.keten, vondsten_voor=dict(V.vondsten),
            buiten_db=dict(gescand="alles buiten DB_0/DB_1 (TPD, CARINET, ...)", vondsten=len(bd)),
            nieuwe_paginas=[dict(blok=hex(nb), van=hex(ob), blokken=len(raw) // 512, compressie=f"{cf:#06x}")
                            for nb, (ob, raw, cf, ty) in V.nieuw.items()],
            gewijzigde_paginas=collections.Counter(f"{V.idx[r][1]:#04x} {'zlib' if cf >> 8 == 2 else '0x01' if cf >> 8 == 1 else 'ruw'}"
                                                   for r, (raw, cf, u) in V.gewijzigd.items()),
            vrije_blokken=f"{V.start_vrij:#x} .. {V.vrij - 1:#x} ({V.vrij - V.start_vrij} blokken)",
            nacontrole=dict(fouten=fouten, per_pointer=na), iso=iso)
        if a.out and rapport["status"] == "OK":
            schrijven(V, a.src, a.out, iso, log=lambda m: print(m, file=sys.stderr, flush=True))
            f2, im = controle_image(V, a.src, a.out, iso, a.jobs, log=lambda m: print(m, file=sys.stderr, flush=True))
            rapport.update(uitvoer=a.out, controle_image=dict(fouten=f2, **im))
            if f2:
                rapport["status"] = "FOUT"
    except Stop as e:
        rapport.update(status="STOP", reden=str(e), keten=V.keten)
    print(json.dumps(rapport, indent=1, ensure_ascii=False, default=str))
    if a.json:
        json.dump(rapport, open(a.json, "w"), indent=1, ensure_ascii=False, default=str)
    sys.exit(0 if rapport["status"] == "OK" else 1)


if __name__ == "__main__":
    main()
