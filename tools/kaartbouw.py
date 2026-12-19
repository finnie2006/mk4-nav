#!/usr/bin/env python3
"""Volledige pipeline: een MK4-kaartimage bijwerken met OSM-wegen voor een gebied.

  python3 tools/kaartbouw.py voorcheck --src work/img/origineel.iso
  python3 tools/kaartbouw.py dryrun --src work/img/origineel.iso --naam groesbeek --bbox 5.90 51.74 6.00 51.80
  python3 tools/kaartbouw.py bouw   --src work/img/origineel.iso --naam groesbeek --bbox 5.90 51.74 6.00 51.80 \\
                                    --out groesbeek_2026

Stappen (elke stap eindigt met OK, STOP of FOUT; STOP = bewust gestopt bij iets dat (nog) niet ondersteund
of onbekend is, FOUT = een controle faalde of een onverwachte fout):
 1. voorcheck   ISO 9660 met /DB/DB_0 en /DB/DB_1, zelfde kaartschijf als de indexen (volume-ID), pagina-index,
                verhuisde tegels, ruimte tegen DVD5/DVD9, pointerscan (aanwezig of opbouwen, ~3 min).
 2. osm         wegen via tools/overpass.py (gecachet) of een lokaal .osm/.osm.pbf (tools/osmbestand.py).
 3. gaten       tools/osmgap.py: ontbrekende wegen, componenten en klassen.
 4. plan        per tegel: componenten toevoegen (tools/tile0ins.py, klassen A/B/D), valideren, inpakken
                (0x01 of zlib); past de tegel niet in zijn blokken, dan verhuist hij (tools/verplaats.py, met
                ketting). Verwijzingen van buiten (0x04/0x0c/0x0e/0x10/0x17/buren) via tile0ins.extern.
 5. namen       nieuwe straatnamen in de 0x0E-stadslijst + 0x0F-blad (tools/namen0e.py).
 6. inpakken    alle gewijzigde pagina's, plus in-memory nacontrole van de verhuizingen; DB_1-/ISO-groei.
 7. schrijven   (alleen bij `bouw`) nieuw image in work/out/ (nooit over een bestaand bestand).
 8. nacontrole  (alleen bij `bouw`) isoinfo, byte-vergelijking, teruglezen, pagina-index, pointerscan,
                tegelregels/twins/verwijzingen (osminject.post_check) en de namen.
Met --job DIR worden gebeurtenissen als JSON-regels naar DIR/log.jsonl geschreven en komt het eindrapport in
DIR/rapport.json en DIR/rapport.html (zo gebruikt webapp/server.py dit script).
"""
import argparse, collections, html, json, os, struct, sys, time, traceback
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cpr
from cpr import CPR

ROOT = os.path.abspath(os.path.join(HERE, ".."))
WORK = os.path.join(ROOT, "work")
UIT = os.path.join(WORK, "out")
DVD5 = 2298496           # sectoren van 2048 B, enkellaags DVD±R
DVD9 = 4171712           # sectoren, dubbellaags DVD-R DL (DVD+R DL is iets groter)
ORIG_VOLUME_ID = "NAV_DB_21734"
LAGEN = {"wegen": "wegennet (0x00 + verwijzingen)", "namen": "zoekindex (0x0E/0x0F)",
         "huisnummers": "huisnummers (0x04)"}
NIET_ONDERSTEUND = {"huisnummers": "huisnummers (0x04) worden nog niet ingebouwd; nieuwe segmenten krijgen 'geen huisnummers'"}


# paginatypes waarvan bekend is hoe ze naar een wegtegel verwijzen (en die tile0ins.extern bijwerkt of die geen
# S4/S6-offsets bevatten): buren 0x00, grof rooster 0x03 (S8), 0x04, 0x09, 0x0c, 0x0e, 0x10, 0x17
BEKENDE_VERWIJZERS = {0x00, 0x03, 0x04, 0x09, 0x0c, 0x0e, 0x10, 0x17, 0x19}
# 0x19 is vermoed (geen tegel-offsets gevonden, Test E/G werkte met zo'n tegel): wel een waarschuwing in het log
VERMOED_VERWIJZERS = {0x19: "0x19-verbindingsnet: vermoed zonder tegel-offsets (notes/FORMAT.md)"}


class Stop(Exception):
    pass


# ------------------------------------------------------------------ logboek
class Job:
    def __init__(self, map_=None, stil=False):
        self.map, self.stil = map_, stil
        self.stappen, self.huidig, self.t0 = [], None, time.time()
        self.f = None
        if map_:
            os.makedirs(map_, exist_ok=True)
            self.f = open(os.path.join(map_, "log.jsonl"), "a", buffering=1)

    def _ev(self, **ev):
        ev["t"] = round(time.time() - self.t0, 2)
        if self.f:
            self.f.write(json.dumps(ev, ensure_ascii=False, default=str) + "\n")
        if not self.stil:
            pre = {"stap": "==", "einde": "=="}.get(ev["soort"], "  ")
            tekst = ev.get("tekst") or f"{ev.get('stap')}: {ev.get('status', '')}"
            print(f"{pre} {tekst}", file=sys.stderr, flush=True)

    def log(self, tekst, niveau="info"):
        self._ev(soort="log", stap=self.huidig, niveau=niveau, tekst=str(tekst))

    def stap(self, naam, uitleg):
        self.huidig = naam
        self.stappen.append(dict(stap=naam, uitleg=uitleg, status="BEZIG", t0=time.time()))
        self._ev(soort="stap", stap=naam, tekst=uitleg)

    def klaar(self, status="OK", **details):
        s = self.stappen[-1]
        s.update(status=status, duur_s=round(time.time() - s.pop("t0"), 1), details=details)
        self._ev(soort="einde", stap=s["stap"], status=status, tekst=f"{s['stap']}: {status}")


# ------------------------------------------------------------------ 1. voorcheck
def voorcheck(src, job, scan=True, firmware=None, jobs=None):
    import walk, ptrscan
    job.stap("voorcheck", "image controleren (ISO, database, ruimte, pointerscan)")
    r = dict(bron=os.path.abspath(src))
    if not os.path.isfile(src):
        raise Stop(f"bestand niet gevonden: {src}")
    grootte = os.path.getsize(src)
    r["grootte_bytes"] = grootte
    if grootte % 2048:
        raise Stop(f"grootte {grootte} is geen veelvoud van 2048: geen MODE1/2048-image (.iso/.bin)")
    with open(src, "rb") as f:
        f.seek(16 * 2048)
        pvd = f.read(2048)
    if pvd[1:6] != b"CD001":
        raise Stop("geen ISO 9660 (geen PVD op sector 16)")
    vid = pvd[40:72].decode("ascii", "replace").strip()
    r["volume_id"] = vid
    job.log(f"ISO 9660, volume '{vid}', {grootte / 1e9:.2f} GB")
    if vid != ORIG_VOLUME_ID:
        raise Stop(f"volume '{vid}' is niet de kaartschijf waar de indexen bij horen ({ORIG_VOLUME_ID}, High 2019 West)")
    try:
        iso = cpr.iso_db(src)
    except ValueError as e:
        raise Stop(str(e))
    c = CPR(src)
    if int.from_bytes(c.read(0, 4), "big") >> 8 != 0:
        raise Stop("blok 0 van DB_0 is geen pagina")
    if int.from_bytes(c.read(0x400000 * 512, 4), "big") >> 8 != 0x400000:
        raise Stop("eerste pagina van DB_1 niet op logisch blok 0x400000")
    r.update(db0_bytes=iso["DB_0"][1], db1_bytes=iso["DB_1"][1], volume_sectoren=iso["volume"][0])
    e1, g1, _ = iso["DB_1"]
    r["db1_laatste_extent"] = e1 + -(-g1 // 2048) == iso["volume"][0] and grootte == iso["volume"][0] * 2048
    if not r["db1_laatste_extent"]:
        job.log("DB_1 is niet het laatste bestand op de schijf: verhuizen (groei) is dan niet mogelijk", "waarschuwing")
    idx = walk.index_voor(src)
    r["paginas"] = len(idx)
    try:
        kaart = walk.verhuiskaart(src)
    except ValueError as e:
        raise Stop(f"nieuwe pagina's achter DB_1 zijn niet te herleiden: {e}")
    r["verhuisde_tegels"] = {f"{a:#x}": f"{b:#x}" for a, b in kaart.items()}
    job.log(f"{len(idx)} pagina's; {len(kaart)} eerder verhuisde wegtegel(s)")
    vol = iso["volume"][0]
    r["ruimte"] = dict(dvd5_rest_mb=round((DVD5 - vol) * 2048 / 1e6, 1), dvd9_rest_mb=round((DVD9 - vol) * 2048 / 1e6, 1),
                       past_dvd5=vol <= DVD5, past_dvd9=vol <= DVD9)
    job.log(f"ruimte: DVD5 nog {r['ruimte']['dvd5_rest_mb']} MB, DVD9 nog {r['ruimte']['dvd9_rest_mb']} MB")
    if not os.path.exists(os.path.join(WORK, "tiles0.pkl")):
        raise Stop("work/tiles0.pkl ontbreekt (tegelindex); maak hem met tools/osmcmp.py")
    pad = ptrscan.cache_pad(src)
    ok = False
    if os.path.exists(pad):
        with open(pad, "rb") as f:
            kop = f.read(13)
        ok = kop[:5] == ptrscan.MAGIC and struct.unpack(">Q", kop[5:13])[0] == grootte
    r["pointerscan"] = "aanwezig" if ok else "ontbreekt"
    if not ok:
        if not scan:
            raise Stop(f"pointerscan ontbreekt ({os.path.relpath(pad, ROOT)}); voorcheck met scan nodig")
        basis = None
        orig = cpr.IMG if os.path.exists(cpr.IMG) else None
        if orig and os.path.realpath(orig) != os.path.realpath(src) and os.path.exists(ptrscan.cache_pad(orig)) \
                and os.path.getsize(orig) <= grootte:
            basis = orig
        job.log("pointerscan opbouwen" + (" (incrementeel t.o.v. het origineel)" if basis else " (~3 minuten)") + " ...")
        ptrscan.bouw(src, jobs or os.cpu_count(), basis_src=basis)
        r["pointerscan"] = "opgebouwd"
    leeg = sum(1 for v in ptrscan.laad(src).values() if v is None)
    if leeg:
        raise Stop(f"{leeg} pagina's niet uit te pakken in de pointerscan")
    if firmware:
        if not os.path.isfile(firmware):
            raise Stop(f"firmware niet gevonden: {firmware}")
        with open(firmware, "rb") as f:
            f.seek(16 * 2048)
            fp = f.read(2048)
        r["firmware"] = dict(pad=os.path.abspath(firmware), iso=fp[1:6] == b"CD001",
                             volume_id=fp[40:72].decode("ascii", "replace").strip() if fp[1:6] == b"CD001" else None)
        job.log(f"firmware: {r['firmware']}")
    job.klaar("OK", **r)
    return r


# ------------------------------------------------------------------ 2./3. OSM en gaten
def osm_en_gaten(src, bbox, naam, bron, job, alles=False, snap=0.0):
    import osmgap
    job.stap("osm", "OSM-wegen ophalen" if bron in (None, "overpass") else f"OSM-wegen lezen uit {os.path.basename(bron)}")
    if bron in (None, "overpass"):
        ways = None
        job.log("Overpass (alleen de bbox en het highway-filter gaan naar buiten; antwoorden worden gecachet)")
    else:
        import osmbestand
        try:
            ways = osmbestand.wegen(bron, bbox, osmgap.CAR)
        except osmbestand.OsmBestandFout as e:
            raise Stop(f"OSM-bestand: {e}")
        job.log(f"{len(ways)} autowegen in de bbox")
    job.klaar("OK", bron=bron or "overpass")
    job.stap("gaten", "ontbrekende OSM-wegen bepalen (osmgap)")
    from overpass import OverpassError
    try:
        if snap:
            job.log(f"aansluiten op de dichtstbijzijnde bestaande knoop tot {snap:g} m (geen segmenten splitsen)")
        d = osmgap.analyse(src, bbox, naam, ways=ways, alles=alles, log=job.log, snap=snap)
    except OverpassError as e:
        raise Stop(f"Overpass niet bereikbaar ({str(e).splitlines()[0]}); probeer het later opnieuw of kies een lokaal "
                   f".osm/.osm.pbf-bestand")
    tel = collections.Counter(r["klasse"] for r in d["componenten"])
    job.klaar("OK", componenten=len(d["componenten"]), per_klasse=dict(tel),
              km=round(sum(r["lengte"] for r in d["componenten"]) / 1000, 2))
    W = {e["id"]: e for e in json.load(open(os.path.join(WORK, "osm", f"gap_{naam}_osm.json")))["elements"]
         if e.get("type") == "way"}
    return d, W


def in_poly(lon, lat, poly):
    binnen = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
            binnen = not binnen
    return binnen


# ------------------------------------------------------------------ 4.-6. plan
def verschuif_hits(klaar, b, oud_u, nieuw_u):
    """Na het invoegen van T2-records in 0x0E-pagina b: zet de offsets van de verwijzingen (hits) in b om naar
    de nieuwe plek van hetzelfde T2-record. Uitlijning oud -> nieuw; elk oud record moet terugkomen."""
    import namen0e
    po, pn = namen0e.Pagina0e(oud_u), namen0e.Pagina0e(nieuw_u)
    p2o, p2n = (namen0e.h(oud_u, 16), namen0e.h(nieuw_u, 16))
    kaart, j = {}, 0
    for k, rec in enumerate(pn.t2):
        if j < len(po.t2) and rec == po.t2[j]:
            kaart[j] = k
            j += 1
    if j != len(po.t2) or len(pn.t2) - len(po.t2) != len(pn.t2) - len(kaart):
        raise Stop(f"0x0E {b:#x}: T2-records na het invoegen niet eenduidig terug te vinden")
    for _, _, _, _, hits, _ in klaar:
        for x in hits:
            if x["blk"] == b and x["type"] == 0x0e:
                i, rest = divmod(x["off"] - p2o, 24)
                if rest != 0x10 or i not in kaart:
                    raise Stop(f"0x0E {b:#x}+{x['off']:#x}: verwijzing niet in een T2-record")
                x["off"] = p2n + 24 * kaart[i] + 0x10


class Plan:
    pass


def plannen(src, d, W, naam, job, lagen=("wegen", "namen"), comps=None, tegels=None, poly=None,
            met_service=False, forceer_verhuizen=(), diepte=4):
    import osmaanvul as OA, tile0edit as T, tile0lay as Lm, tile0ins as TI, patchimg, xref0, verplaats, namen0e, ptrscan
    from walk import index_voor
    from osmgap import Proj
    P = Plan()
    P.overgeslagen, P.tegels, P.namen = [], {}, []
    w, s, e, n = d["bbox"]
    proj = Proj((s + n) / 2, (w + e) / 2)
    job.stap("plan", "componenten kiezen, tegels herbouwen en controleren")
    for laag in lagen:
        if laag in NIET_ONDERSTEUND:
            job.log(f"laag '{laag}': {NIET_ONDERSTEUND[laag]}", "waarschuwing")
    if "wegen" not in lagen:
        raise Stop("zonder de laag 'wegen' is er niets te doen (namen horen bij nieuwe wegen)")
    R = {r["component"]: r for r in d["componenten"]}
    gekozen = []
    for cn, r in sorted(R.items()):
        if comps is not None and cn not in comps:
            continue
        if tegels is not None and not set(r["tegels"]) <= {f"{t:x}" for t in tegels}:
            continue
        if poly:
            pts = [q for g in d["gaps"] if g.get("component") == cn for q in g["geom"]]
            if pts and not in_poly(sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts), poly):
                continue
        why = OA.ondersteund(r)
        if not why and not met_service and not (set(r["hw"]) - {"service"}):
            why = "alleen service-wegen (zet 'service meenemen' aan)"
        if r["klasse"] == "V":
            why = "vormafwijking, geen nieuwe weg"
        if why:
            P.overgeslagen.append(dict(component=cn, klasse=r["klasse"], lengte=r["lengte"], namen=r["namen"], reden=why))
            continue
        gekozen.append(cn)
    job.log(f"{len(gekozen)} componenten gekozen, {len(P.overgeslagen)} overgeslagen")
    per_tegel = collections.defaultdict(list)
    for cn in gekozen:
        per_tegel[int(R[cn]["tegels"][0], 16)].append(cn)

    c, idx = CPR(src), {r[0]: r for r in index_voor(src)}
    P.c, P.idx, P.cache = c, idx, ptrscan.laad(src)
    staat = TI.Staat(c, idx)
    klaar = []
    for blk, cl in sorted(per_tegel.items()):
        rec = dict(blok=f"{blk:#x}", componenten=cl)
        P.tegels[blk] = rec
        t = T.tile_of(c, idx, blk)
        x0, y0, x1, y1 = struct.unpack_from(">iiii", t.u, 0x44)
        rec["bbox"] = [x0 * 180e-9 - 30, y0 * 180e-9, x1 * 180e-9 - 30, y1 * 180e-9]
        ptr = Lm.own_ptr(idx, blk)
        lay = Lm.Lay(bytes(t.u), ptr)
        st, e0 = lay.check()
        if e0:
            rec.update(status="STOP", reden=f"brontegel haalt de validatie niet: {e0[:2]}"); job.log(f"{blk:#x}: {rec['reden']}", "stop"); continue
        verw = ptrscan.wie(ptrscan.laad(src) if not hasattr(P, "cache") else P.cache, (blk << 8) | idx[blk][3])
        onbekend = sorted({idx[r][1] for r in verw} - BEKENDE_VERWIJZERS)
        if onbekend:
            rec.update(status="STOP", reden=f"verwijzers van onbekend type {', '.join(f'{x:#04x}' for x in onbekend)} "
                                            f"(kunnen S4-offsets bevatten die bij het herbouwen verschuiven)")
            job.log(f"{blk:#x}: {rec['reden']}", "stop"); continue
        for x in sorted({idx[r][1] for r in verw} & set(VERMOED_VERWIJZERS)):
            job.log(f"{blk:#x}: {VERMOED_VERWIJZERS[x]}", "waarschuwing")
        hits = xref0.snel(src, blk, c, idx)["hits"]
        slecht = [x for x in hits if x["type"] in (0x0c, 0x0e, 0x10) and not x.get("ok")]
        if slecht:
            rec.update(status="STOP", reden=f"{len(slecht)} verwijzingen zonder geldige S4 (bijv. {slecht[0]['type']:#x} {slecht[0]['blk']:#x}+{slecht[0]['off']:#x})")
            job.log(f"{blk:#x}: {rec['reden']}", "stop"); continue
        ins = TI.Invoeging(t, lay)
        gedaan = []
        for cn in cl:
            snap = (list(ins.knopen), list(ins.segs), list(ins.straten), set(ins.alle_xy))
            try:
                rep = OA.plan_component(ins, t, blk, d, W, cn, proj)
                gedaan.append(cn)
                job.log(f"{blk:#x} #{cn}: {rep['segmenten']} segmenten, {rep['lengte_m']} m, {', '.join(rep['namen'])}")
                for x in rep.get("klasse_aangepast", []):
                    job.log(f"{blk:#x} #{cn}: {x}", "waarschuwing")
                for x in R[cn]["aansluitingen"]:
                    if x.get("gesnapt"):
                        job.log(f"{blk:#x} #{cn}: aansluiting op knoop {x['knoop']:#x} ({x['naam'] or 'naamloos'}), "
                                f"{x['gesnapt']:.0f} m verschoven", "waarschuwing")
            except (OA.Overslaan, TI.Fout) as ex:
                ins.knopen, ins.segs, ins.straten, ins.alle_xy = snap
                P.overgeslagen.append(dict(component=cn, klasse=R[cn]["klasse"], lengte=R[cn]["lengte"], namen=R[cn]["namen"], reden=str(ex)))
                job.log(f"{blk:#x} #{cn}: overgeslagen: {ex}", "waarschuwing")
        if not gedaan:
            rec.update(status="OVERGESLAGEN", reden="geen component toe te voegen"); continue
        try:
            u2, m, info = ins.bouw()
        except TI.Fout as ex:
            rec.update(status="STOP", reden=f"herbouw mislukt: {ex}"); job.log(f"{blk:#x}: {rec['reden']}", "stop"); continue
        err, vrep = TI.valideer_tegel(t, u2, m, ptr)
        if err:
            rec.update(status="FOUT", reden=f"validatie: {err[:4]}"); job.log(f"{blk:#x}: {rec['reden']}", "fout"); continue
        t2 = T.Tile(u2)
        nieuwe_namen = sorted({bytes(u2[struct.unpack_from(">H", u2, o2)[0]:u2.index(0, struct.unpack_from(">H", u2, o2)[0])])
                               for o2 in info["s2_nieuw"]} - {b""})
        rec.update(status="OK", componenten=gedaan, segmenten=len(info["s4_nieuw"]), knopen=len(info["n5_nieuw"]),
                   nieuwe_namen=[x.decode("latin-1") for x in nieuwe_namen], bytes_uitgepakt=f"{len(t.u)} -> {len(u2)}",
                   regels=vrep.get("regels"))
        ruimte = idx[blk][3] * 512 - 8
        try:
            _, cf, ln = patchimg.pack(blk, u2, idx)
            rec.update(inpakken=f"{'zlib' if cf >> 8 == 2 else '0x01'} {ln}/{ruimte} B (rest {ruimte - ln})", verhuizen=False)
        except ValueError as ex:
            rec.update(inpakken=f"past niet in {idx[blk][3]} blokken", verhuizen=True)
        if blk in forceer_verhuizen and not rec["verhuizen"]:
            rec.update(verhuizen=True, inpakken=rec["inpakken"] + " (TEST: toch verhuizen)")
        job.log(f"{blk:#x}: {rec['segmenten']} nieuwe segmenten, {rec['knopen']} knopen, namen {rec['nieuwe_namen'] or '-'}; "
                f"{rec['inpakken']}" + ("  -> VERHUIZEN" if rec["verhuizen"] else ""))
        staat.herbouwd(blk, t, u2, m)
        klaar.append((blk, t, m, info, hits, nieuwe_namen))
    if not klaar:
        job.klaar("STOP", reden="geen enkele tegel om bij te werken", tegels=list(P.tegels.values()), overgeslagen=P.overgeslagen)
        raise Stop("geen enkele tegel om bij te werken")
    for blk, t, m, info, hits, _ in klaar:
        try:
            verslag = TI.extern(staat, blk, info, hits)
        except TI.Fout as ex:
            raise Stop(f"{blk:#x}: verwijzingen van buiten: {ex}")
        P.tegels[blk]["extern"] = dict(verslag)
    job.klaar("OK", tegels=len(klaar))

    # 5. namen
    P.naam_controles = []
    if "namen" in lagen:
        job.stap("namen", "nieuwe straatnamen vindbaar maken (0x0E-stadslijst + 0x0F)")
        cache = ptrscan.laad(src)
        pagina = lambda b: bytes(staat.page(b)["u"])
        for blk, t, m, info, hits, nieuwe_namen in klaar:
            k0e = {x["blk"] for x in hits if x["type"] == 0x0e}
            for nm in nieuwe_namen:
                rec = dict(tegel=f"{blk:#x}", naam=nm.decode("latin-1"))
                try:
                    pag, uitleg = namen0e.kies_pagina(c, idx, blk, nm, k0e, pagina,
                                                      lambda p: set(ptrscan.wie(cache, (p << 8) | idx[p][3])))
                    k0f = set(ptrscan.wie(cache, (pag << 8) | idx[pag][3]))
                    wijz, _ = namen0e.voeg_toe(c, idx, blk, nm, pag, pagina, k0f, log=job.log)
                except namen0e.Fout as ex:
                    rec.update(status="OVERGESLAGEN", reden=str(ex))
                    job.log(f"{rec['naam']}: niet in de zoekindex: {ex}", "waarschuwing")
                    P.namen.append(rec)
                    continue
                for b, u in wijz.items():
                    pg = staat.page(b)
                    if idx[b][1] == 0x0e:
                        verschuif_hits(klaar, b, bytes(pg["u"]), u)
                    pg["u"], pg["gewijzigd"] = bytearray(u), True
                rec.update(status="OK", pagina=f"{pag:#x}", paginas=sorted(f"{b:#x}" for b in wijz))
                P.naam_controles.append((blk, nm, pag))
                job.log(f"{rec['naam']}: toegevoegd aan stadslijst {pag:#x}")
                P.namen.append(rec)
        job.klaar("OK", namen=P.namen)

    # 6. verhuizen + inpakken
    job.stap("inpakken", "verhuizen waar nodig, alle pagina's inpakken en in het geheugen nacontroleren")
    te_groot = [blk for blk, *_ in klaar if P.tegels[blk]["verhuizen"]]
    overlay = {b: bytes(pg["u"]) for b, pg in staat.pages.items() if pg["gewijzigd"]}
    V = verplaats.Verhuizing(src, diepte, overlay=overlay, log=job.log)
    for blk in te_groot:
        try:
            V.verhuis(blk, inhoud=overlay[blk])
        except verplaats.Stop as ex:
            job.klaar("STOP", reden=str(ex), keten=V.keten)
            raise Stop(f"verhuizen van {blk:#x}: {ex}")
        P.tegels[blk]["nieuw_blok"] = f"{V.naar[blk]:#x}"
    try:
        nieuw, rauw, verslag = TI.afronden(staat, overslaan=set(te_groot) | set(V.gewijzigd) | set(V.naar))
    except TI.Fout as ex:
        job.klaar("STOP", reden=str(ex))
        raise Stop(f"inpakken: {ex}")
    for b, u in nieuw.items():
        page, cf, _ = patchimg.pack(b, u, idx)
        V.gewijzigd[b] = (page, cf, bytes(u))
    for b, raw in rauw.items():
        V.gewijzigd[b] = (raw, struct.unpack_from(">H", raw, 6)[0], bytes(staat.pages[b]["u"]))
    fouten, na = V.nacontrole()
    if fouten:
        job.klaar("FOUT", fouten=fouten)
        raise Stop(f"nacontrole in het geheugen: {fouten[:3]}")
    iso = verplaats.iso_plan(src, V.vrij)
    soort = lambda cf: "zlib" if cf >> 8 == 2 else "0x01" if cf >> 8 == 1 else "ruw"
    P.inpakken = dict(gewijzigd=dict(collections.Counter(f"{idx[b][1]:#04x} {soort(cf)}" for b, (_, cf, _) in V.gewijzigd.items())),
                      verhuisd=[dict(van=hex(ob), naar=hex(nb), blokken=len(raw) // 512) for nb, (ob, raw, cf, ty) in V.nieuw.items()],
                      keten=V.keten, per_pointer=na,
                      iso=dict((k, iso[k]) for k in ("db1_oud", "db1_nieuw", "groei_bytes", "volume_oud", "volume_nieuw",
                                                       "past_dvd5", "dvd5_rest_mb")) | dict(isoinfo_ok=iso["isoinfo"]["ok"]))
    if not iso["isoinfo"]["ok"]:
        job.klaar("FOUT", **P.inpakken)
        raise Stop("isoinfo leest de nieuwe ISO-kop niet")
    job.log(f"{len(V.gewijzigd)} pagina's in place, {len(V.nieuw)} verhuisd; DB_1 +{iso['groei_bytes']} B, "
            f"volume {iso['volume_oud']} -> {iso['volume_nieuw']} sectoren" + ("" if iso["past_dvd5"] else " (past NIET meer op DVD5)"))
    job.klaar("OK", **P.inpakken)
    P.V, P.iso, P.staat, P.klaar, P.src = V, iso, staat, klaar, src
    return P


# ------------------------------------------------------------------ 7./8. schrijven en nacontrole
def schrijven_en_controleren(P, out, job, jobs=None):
    import verplaats, osminject, namen0e, tile0ins as TI, tile0edit as T, ptrscan
    from walk import index_voor
    job.stap("schrijven", f"nieuw image schrijven: {os.path.relpath(out, ROOT)}")
    try:
        verplaats.schrijven(P.V, P.src, out, P.iso, log=job.log)
    except verplaats.Stop as ex:
        job.klaar("STOP", reden=str(ex))
        raise Stop(str(ex))
    job.klaar("OK", uitvoer=os.path.abspath(out), cue=os.path.splitext(os.path.abspath(out))[0] + ".cue")
    job.stap("nacontrole", "alles opnieuw uit het geschreven image controleren")
    fouten, im = verplaats.controle_image(P.V, P.src, out, P.iso, jobs or os.cpu_count(), log=job.log)
    idx2 = {r[0]: r for r in index_voor(out)}
    c2 = CPR(out)
    changed = set(P.V.gewijzigd) | set(P.V.nieuw)
    tegels = {}
    import io, contextlib
    for blk, t, m, info, hits, _ in P.klaar:
        nb = P.V.naar.get(blk, blk)
        hits2 = [dict(x, blk=P.V.naar.get(x["blk"], x["blk"])) for x in hits]
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                osminject.post_check(out, idx2, nb, t, None, m, hits2, changed)
        except SystemExit as ex:
            fouten.append(f"tegel {blk:#x}: {ex}")
        tekst = buf.getvalue().strip()
        tegels[f"{blk:#x}"] = tekst
        if "FOUT" in tekst or "fout" in tekst.split(":")[-1]:
            fouten.append(f"tegel {blk:#x}: {tekst[:200]}")
        job.log(f"tegel {blk:#x}" + (f" (nu {nb:#x})" if nb != blk else "") + f": {tekst[:300]}")
    namen = []
    for blk, nm, pag in P.naam_controles:
        tptr = (P.V.naar.get(blk, blk) << 8) | idx2[P.V.naar.get(blk, blk)][3]
        p = namen0e.Pagina0e(TI.unpack_page(c2, idx2, pag)[1])
        rij = [k for k in range(len(p.t0)) if p.naam(k) == nm]
        tile = T.tile_of(c2, idx2, tptr >> 8)
        ok = len(rij) == 1 and all(struct.unpack_from(">I", r, 0x10)[0] == tptr
                                   and tile.name(struct.unpack_from(">H", r, 0x14)[0]) == nm.decode("latin-1")
                                   for r in p.links(rij[0])[0])
        namen.append(dict(naam=nm.decode("latin-1"), pagina=f"{pag:#x}", ok=ok))
        if not ok:
            fouten.append(f"naam {nm!r}: niet (goed) gevonden in {pag:#x}")
        job.log(f"naam {nm.decode('latin-1')}: {'in orde' if ok else 'FOUT'}")
    im.update(tegels=tegels, namen=namen)
    job.klaar("FOUT" if fouten else "OK", fouten=fouten, **im)
    if fouten:
        raise Stop(f"nacontrole: {fouten[:3]}")


# ------------------------------------------------------------------ rapport
def rapport(job, kop, status, reden=None, extra=None):
    r = dict(kop, status=status, reden=reden, stappen=job.stappen, **(extra or {}))
    if job.map:
        json.dump(r, open(os.path.join(job.map, "rapport.json"), "w"), indent=1, ensure_ascii=False, default=str)
        open(os.path.join(job.map, "rapport.html"), "w").write(rapport_html(r))
    return r


def rapport_html(r):
    e = lambda x: html.escape(str(x))
    kleur = {"OK": "#1b7f3b", "STOP": "#b35c00", "FOUT": "#b00020", "OVERGESLAGEN": "#666", "BEZIG": "#666"}
    rij = []
    for s in r["stappen"]:
        det = json.dumps(s.get("details", {}), indent=1, ensure_ascii=False, default=str)
        rij.append(f"<tr><td>{e(s['stap'])}</td><td style='color:{kleur.get(s['status'], '#000')};font-weight:600'>"
                   f"{e(s['status'])}</td><td>{e(s.get('uitleg', ''))}</td><td>{e(s.get('duur_s', ''))} s</td></tr>"
                   f"<tr><td></td><td colspan=3><details><summary>details</summary><pre>{e(det)}</pre></details></td></tr>")
    return f"""<!DOCTYPE html><html lang="nl"><head><meta charset="utf-8"><title>Rapport {e(r.get('naam', ''))}</title>
<style>body{{font:14px system-ui,sans-serif;margin:2em;max-width:70em}}td{{padding:4px 8px;vertical-align:top}}
pre{{white-space:pre-wrap;font-size:12px;background:#f5f5f5;padding:8px}}</style></head><body>
<h1>Rapport: {e(r.get('soort', ''))} {e(r.get('naam', ''))}</h1>
<p>Status: <b style="color:{kleur.get(r['status'], '#000')}">{e(r['status'])}</b>{(' &mdash; ' + e(r['reden'])) if r.get('reden') else ''}</p>
<p>Bron: {e(r.get('bron', ''))}<br>Uitvoer: {e(r.get('uitvoer', '-'))}</p>
<table>{''.join(rij)}</table></body></html>"""


# ------------------------------------------------------------------ hoofdprogramma
def uitvoer_pad(naam):
    naam = os.path.basename(naam)
    if not naam.endswith((".bin", ".iso")):
        naam += ".bin"
    return os.path.join(UIT, naam)


def run(a):
    job = Job(a.job, stil=a.stil)
    kop = dict(soort=a.cmd, naam=getattr(a, "naam", None), bron=os.path.abspath(a.src))
    extra = {}
    try:
        if a.cmd != "voorcheck" and a.out_naam:
            out = uitvoer_pad(a.out_naam)
            if os.path.exists(out):
                raise Stop(f"{os.path.relpath(out, ROOT)} bestaat al; kies een andere naam")
            kop["uitvoer"] = out
        if a.cmd == "bouw" and not a.out_naam:
            raise Stop("geef --out (bestandsnaam in work/out/)")
        vc = voorcheck(a.src, job, scan=not a.geen_scan, firmware=a.firmware, jobs=a.jobs)
        extra["voorcheck"] = vc
        if a.cmd == "voorcheck":
            return rapport(job, kop, "OK", extra=extra)
        bbox = a.bbox
        poly = None
        if a.polygoon:
            pts = [tuple(map(float, p.split(","))) for p in a.polygoon.split(";")]
            poly = pts
            bbox = [min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)]
        tegels = [int(x, 16) for x in a.tegels.split(",")] if a.tegels else None
        if tegels and not bbox:
            import pickle
            T0 = {t[0]: t for t in pickle.load(open(os.path.join(WORK, "tiles0.pkl"), "rb"))}
            from walk import verhuiskaart
            terug = {v: k for k, v in verhuiskaart(a.src).items()}
            bb = [T0[terug.get(t, t)][3:7] for t in tegels]
            bbox = [min(x[0] for x in bb) * 180e-9 - 30, min(x[1] for x in bb) * 180e-9,
                    max(x[2] for x in bb) * 180e-9 - 30, max(x[3] for x in bb) * 180e-9]
        if not bbox:
            raise Stop("geef --bbox, --polygoon of --tegels")
        kop["bbox"] = bbox
        import hashlib, re
        sleutel = re.sub(r"[^a-z0-9_-]", "_", a.naam.lower())[:40] + "-" + hashlib.sha1(
            (json.dumps([round(x, 6) for x in bbox]) + str(a.osm and os.path.abspath(a.osm))).encode()).hexdigest()[:8]
        kop["cache_sleutel"] = sleutel
        d, W = osm_en_gaten(a.src, bbox, sleutel, a.osm, job, alles=a.alles, snap=a.snap)
        lagen = a.lagen.split(",")
        P = plannen(a.src, d, W, a.naam, job, lagen=lagen,
                    comps=[int(x) for x in a.comp.split(",")] if a.comp else None, tegels=tegels, poly=poly,
                    met_service=a.service, forceer_verhuizen={int(x, 16) for x in a.test_verhuis.split(",") if x},
                    diepte=a.diepte)
        nieuw_km = 0.0
        R = {r["component"]: r for r in d["componenten"]}
        for t in P.tegels.values():
            if t.get("status") == "OK":
                nieuw_km += sum(R[cn]["lengte"] for cn in t["componenten"]) / 1000
        extra.update(samenvatting=dict(
            tegels_bijgewerkt=sum(1 for t in P.tegels.values() if t.get("status") == "OK"),
            tegels_in_place=sum(1 for t in P.tegels.values() if t.get("status") == "OK" and not t.get("verhuizen")),
            tegels_verhuisd=sum(1 for t in P.tegels.values() if t.get("status") == "OK" and t.get("verhuizen")),
            nieuwe_segmenten=sum(t.get("segmenten", 0) for t in P.tegels.values() if t.get("status") == "OK"),
            nieuwe_km=round(nieuw_km, 2), nieuwe_namen_index=sum(1 for x in P.namen if x["status"] == "OK"),
            overgeslagen_componenten=len(P.overgeslagen), db1_groei_bytes=P.iso["groei_bytes"],
            volume_sectoren=P.iso["volume_nieuw"], past_dvd5=P.iso["past_dvd5"]),
            tegels=list(P.tegels.values()), namen=P.namen, overgeslagen=P.overgeslagen, inpakken=P.inpakken)
        if job.map:
            import kaartdiff
            try:
                dd = kaartdiff.uit_plan(P, os.path.join(job.map, "diff.json"))
                extra["diff"] = dict(tegels=[dict((k, v) for k, v in t.items() if k != "features") for t in dd["tegels"]],
                                     paginas=dd["paginas"], verhuisd=dd["verhuisd"])
                job.log("diff vóór/na geschreven (diff.json)")
            except Exception as ex:                       # diff is hulpmiddel: nooit de bouw laten mislukken
                job.log(f"diff niet gemaakt: {type(ex).__name__}: {ex}", "waarschuwing")
        if a.cmd == "dryrun":
            return rapport(job, kop, "OK", extra=extra)
        schrijven_en_controleren(P, kop["uitvoer"], job, jobs=a.jobs)
        return rapport(job, kop, "OK", extra=extra)
    except Stop as ex:
        if job.stappen and job.stappen[-1]["status"] == "BEZIG":
            job.klaar("STOP", reden=str(ex))
        job.log(f"STOP: {ex}", "stop")
        return rapport(job, kop, "STOP", reden=str(ex), extra=extra)
    except Exception as ex:
        tb = traceback.format_exc()
        if job.stappen and job.stappen[-1]["status"] == "BEZIG":
            job.klaar("FOUT", reden=str(ex), traceback=tb)
        job.log(f"FOUT: {ex}", "fout")
        return rapport(job, kop, "FOUT", reden=f"{type(ex).__name__}: {ex}", extra=dict(extra, traceback=tb))


def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd in ("voorcheck", "dryrun", "bouw"):
        p = sub.add_parser(cmd)
        p.add_argument("--src", default=cpr.IMG, help="bron-image (.iso/.bin, MODE1/2048); wordt nooit gewijzigd")
        p.add_argument("--firmware", help="optioneel: firmware-ISO (alleen gecontroleerd en in het rapport vermeld)")
        p.add_argument("--geen-scan", action="store_true", help="geen pointerscan opbouwen als hij ontbreekt (stop dan)")
        p.add_argument("--jobs", type=int, default=os.cpu_count())
        p.add_argument("--job", help="jobmap voor log.jsonl en rapport.json/.html")
        p.add_argument("--stil", action="store_true", help="geen voortgang op stderr")
        p.add_argument("--out", dest="out_naam", help="bestandsnaam in work/out/ (bij bouw)")
        if cmd != "voorcheck":
            p.add_argument("--naam", required=True, help="gebiedsnaam (voor caches en rapport)")
            p.add_argument("--bbox", nargs=4, type=float, metavar=("W", "S", "E", "N"))
            p.add_argument("--polygoon", help="lon,lat;lon,lat;... (componenten met hun midden erbinnen)")
            p.add_argument("--tegels", help="alleen componenten binnen deze tegels (hex, komma)")
            p.add_argument("--osm", help="lokaal .osm/.osm.pbf; standaard Overpass")
            p.add_argument("--lagen", default="wegen,namen", help="wegen,namen[,huisnummers]")
            p.add_argument("--comp", help="alleen deze componentnummers (komma)")
            p.add_argument("--service", action="store_true", help="ook componenten met alleen service-wegen")
            p.add_argument("--alles", action="store_true", help="ook parking_aisle/driveway/private (osmgap --alles)")
            p.add_argument("--snap", type=float, default=0.0,
                           help="m: nieuwe weg die midden op een bestaand segment aansluit, op de dichtstbijzijnde knoop "
                                "van dat segment aansluiten (0 = uit, dan klasse C = overslaan)")
            p.add_argument("--diepte", type=int, default=4, help="maximale verhuisdiepte (ketting)")
            p.add_argument("--test-verhuis", default="", help="TEST: deze tegels (hex) verhuizen ook als ze passen")
    return ap


def main():
    a = parser().parse_args()
    if a.cmd == "voorcheck":
        a.out_naam = None
    r = run(a)
    print(json.dumps({k: v for k, v in r.items() if k not in ("stappen", "traceback")}, indent=1, ensure_ascii=False, default=str))
    sys.exit(0 if r["status"] == "OK" else 1)


if __name__ == "__main__":
    main()
