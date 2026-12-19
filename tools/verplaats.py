#!/usr/bin/env python3
"""Dry-run: een pagina (wegtegel) naar nieuwe blokken achteraan DB_1 verhuizen en elke verwijzing omzetten.

  python3 tools/verplaats.py --tegel 582fe9 [--inhoud u.bin] [--blokken N] [--diepte 4] [--json rapport.json]

Stappen (alles in het geheugen, er wordt niets geschreven):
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
from walk import load as load_idx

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
            if n and a <= off < a + 8 * n and (off - a) % 8 == 0 and doel.ok_s4(s4) and vlag in (0, 1):
                return "0x10 segment"
        stop(f"geen 8-byte record met geldige S4 ({s4:#x}, vlag {vlag})")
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
    def __init__(self, src, diepte, krap=()):
        self.src, self.diepte, self.krap = src, diepte, set(krap)
        self.c = CPR(src)
        self.idx = {r[0]: r for r in load_idx()}
        self.cache = ptrscan.laad(src)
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
        if b in self.uitgepakt:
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
        zelf = [off for r, _, off, _ in lijst if r == b]          # kop + eventuele eigen verwijzingen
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
        self.nieuw[nieuw_b] = (b, raw, cf, ty)
        self.uitgepakt[nieuw_b] = bytes(u)
        self.verhuisd[oud] = nieuw
        self.naar[b] = nieuw_b
        self.keten[-1].update(nieuw=f"{nieuw:08x}", blokken=f"{n} -> {nb}",
                              compressie=f"{comp:#06x} -> {cf:#06x}")
        # 3. verwijzers omzetten
        npat = struct.pack(">I", nieuw)
        for r in sorted({x[0] for x in lijst if x[0] != b}):
            ru = bytearray(self.pagina(r))
            for off in alle_offsets(bytes(ru), pat):
                ru[off:off + 4] = npat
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
            # oude pointer: alleen nog in de kop van de oude pagina
            rest = []
            for r in ptrscan.wie(self.cache, oud):
                if r == ob:
                    continue
                u = stand.get(self.naar.get(r, r))
                if u is None:
                    rest.append(f"{r:#x} (niet aangepast)")
                elif op in u:
                    rest.append(f"{r:#x}")
            for b, u in stand.items():
                if op in u:
                    rest.append(f"{b:#x} (nieuw/gewijzigd)")
            n_nieuw = sum(len(list(alle_offsets(u, np_))) for b, u in stand.items() if b != nieuw >> 8)
            n_voor = sum(1 for r, *_ in self.lijsten[oud] if r != ob)
            zelf_voor = sum(1 for r, *_ in self.lijsten[oud] if r == ob)
            zelf_na = len(list(alle_offsets(stand[nieuw >> 8], np_)))
            if zelf_na != zelf_voor:
                fouten.append(f"{nieuw >> 8:#x}: eigen pointer {zelf_na} keer, verwacht {zelf_voor}")
            if rest:
                fouten.append(f"oude pointer {oud:08x} nog in {rest[:5]}")
            if n_nieuw != n_voor:
                fouten.append(f"nieuwe pointer {nieuw:08x}: {n_nieuw} vondsten, verwacht {n_voor}")
            rap[f"{oud:08x}"] = dict(nieuw=f"{nieuw:08x}", verwijzingen_voor=n_voor, verwijzingen_na=n_nieuw,
                                     oud_buiten_kop=len(rest))
        return fouten, rap


def buiten_db(src, patronen):
    """Ruwe scan van alles in het image buiten DB_0/DB_1."""
    hits = []
    with open(src, "rb") as f:
        stukken = [(0, cpr.DB0_START), (cpr.DB0_START + cpr.DB0_SIZE, cpr.DB1_START)]
        for a, e in stukken:
            f.seek(a)
            d = f.read(e - a)
            for p in patronen:
                for i in alle_offsets(d, p):
                    hits.append((a + i, p.hex()))
    return hits


def iso_plan(src, eind_blok):
    """Nieuwe DB_1-grootte en volumegrootte; isoinfo op een kopie van de systeemsectoren."""
    db1 = (eind_blok - BESTAND1) * 512
    db1 = -(-db1 // 2048) * 2048
    sect = cpr.DB1_START // 2048 + db1 // 2048
    with open(src, "rb") as f:
        kop = bytearray(f.read(600 * 2048))
    pvd = 16 * 2048
    assert kop[pvd + 1:pvd + 6] == b"CD001"
    oud_vol = struct.unpack_from("<I", kop, pvd + 80)[0]
    d = 21 * 2048
    o, rec = 0, None
    while kop[d + o]:
        nl = kop[d + o + 32]
        if kop[d + o + 33:d + o + 33 + nl] == b"DB_1":
            rec = d + o
        o += kop[d + o]
    if rec is None:
        raise Stop("directoryrecord van DB_1 niet gevonden")
    assert struct.unpack_from("<I", kop, rec + 2)[0] * 2048 == cpr.DB1_START
    oud_db1 = struct.unpack_from("<I", kop, rec + 10)[0]
    struct.pack_into("<I", kop, pvd + 80, sect); struct.pack_into(">I", kop, pvd + 84, sect)
    struct.pack_into("<I", kop, rec + 10, db1); struct.pack_into(">I", kop, rec + 14, db1)
    with tempfile.TemporaryDirectory() as t:
        p = os.path.join(t, "kop.iso")
        open(p, "wb").write(kop)
        r = subprocess.run(["isoinfo", "-l", "-i", p], capture_output=True, text=True)
        r2 = subprocess.run(["isoinfo", "-d", "-i", p], capture_output=True, text=True)
    regel = next((l for l in r.stdout.splitlines() if l.rstrip().endswith("DB_1")), "")
    vol = next((l for l in r2.stdout.splitlines() if "Volume size" in l), "")
    ok = r.returncode == 0 and str(db1) in regel and str(sect) in vol
    return dict(db1_oud=oud_db1, db1_nieuw=db1, groei_bytes=db1 - oud_db1,
                volume_oud=oud_vol, volume_nieuw=sect, dvd5_sectoren=DVD5, past_dvd5=sect <= DVD5,
                dvd5_rest_mb=round((DVD5 - sect) * 2048 / 1e6, 1),
                pvd_offset=pvd + 80, db1_record_offset=rec + 10,
                isoinfo=dict(ok=ok, db1_regel=regel.strip(), volume=vol.strip()))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--src", default=cpr.IMG)
    ap.add_argument("--tegel", required=True)
    ap.add_argument("--inhoud", help="nieuwe uitgepakte inhoud van de tegel (bijv. uit osmaanvul --bewaar)")
    ap.add_argument("--blokken", type=int, help="aantal blokken op de nieuwe plek (standaard: zo weinig mogelijk)")
    ap.add_argument("--diepte", type=int, default=4)
    ap.add_argument("--json")
    ap.add_argument("--test-krap", default="", help="TEST: doe alsof verwijzers van deze types (komma, hex) niet meer passen")
    a = ap.parse_args()
    V = Verhuizing(a.src, a.diepte, [int(x, 16) for x in a.test_krap.split(",") if x])
    b = int(a.tegel, 16)
    if V.idx[b][1] != 0:
        sys.exit(f"{b:#x} is geen wegtegel")
    inhoud = open(a.inhoud, "rb").read() if a.inhoud else None
    rapport = dict(tegel=hex(b), bron=a.src)
    try:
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
    except Stop as e:
        rapport.update(status="STOP", reden=str(e), keten=V.keten)
    print(json.dumps(rapport, indent=1, ensure_ascii=False, default=str))
    if a.json:
        json.dump(rapport, open(a.json, "w"), indent=1, ensure_ascii=False, default=str)
    sys.exit(0 if rapport["status"] == "OK" else 1)


if __name__ == "__main__":
    main()
