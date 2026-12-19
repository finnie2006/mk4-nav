#!/usr/bin/env python3
"""Ontbrekende OSM-wegen in de HERE-wegtegels zetten (aanvullen), op basis van tools/osmgap.py.

  python3 tools/osmgap.py --naam wetzlar                         # eerst: gaten + componenten
  python3 tools/osmaanvul.py --naam wetzlar --lijst              # welke componenten kunnen nu?
  python3 tools/osmaanvul.py --naam wetzlar --comp 69,99 --dry   # plannen + validatie, niets schrijven
  python3 tools/osmaanvul.py --naam wetzlar --comp 69,99 --out work/img/test_e.bin

Ondersteund: componenten binnen één tegel die alleen op bestaande P5-knopen aansluiten (osmgap-klassen A
en B) of nergens op aansluiten (D: alleen tekenen). Splitsen van een segment (C) en tegelgrenzen (E) nog niet.
Per component:
- OSM-knopen die in meer dan één gat voorkomen worden kruispunten; gaten worden daar in segmenten geknipt.
- Een aansluiting vervangt het eerste/laatste punt door de bestaande HERE-knoop.
- Klasse, snelheid en voorbeeldsegment volgen uit highway (afgeleid uit 8.490 gedekte segmenten rond
  Wetzlar, zie notes/FORMAT.md); maxspeed en oneway uit OSM; straatnaam: bestaand S2-record of een nieuw
  (S2 + S14 + tekst). Een nieuwe naam is te zien op de kaart maar niet vindbaar via adresinvoer (0x0e).
Alles per tegel in één herbouw (tools/tile0ins.py); daarna 0x04/0x0e/0x10/0x17/twins (xref0) en
validatie vóór en ná het schrijven. Het bronimage wordt niet gewijzigd.
"""
import argparse, collections, json, math, os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cpr
from cpr import CPR
from walk import index_voor
import tile0edit as T
import tile0lay as Lm
import tile0ins as TI
import patchimg
from osmgap import Proj, HWK

WORK = os.path.join(HERE, "..", "work")
HWV = dict(residential=5, living_street=2, service=2, unclassified=11, tertiary=11, secondary=11, primary=11)
SPEED = {5: 2, 10: 2, 20: 5, 30: 5, 50: 11, 60: 16, 70: 18, 80: 22, 100: 26, 120: 29, 130: 31}
SNAP = 5.0       # m: OSM-punten zo dicht bij een aansluitknoop vallen weg
TOL = 1.5        # m: Douglas-Peucker-tolerantie voor de OSM-vorm (1 lokale eenheid is ~1,3 m)


class Overslaan(Exception):
    pass


def laad(naam):
    d = json.load(open(os.path.join(WORK, "osm", f"gap_{naam}.json")))
    o = json.load(open(os.path.join(WORK, "osm", f"gap_{naam}_osm.json")))
    W = {e["id"]: e for e in o["elements"] if e.get("type") == "way"}
    return d, W


def ondersteund(r):
    if r["klasse"] not in "ABD":
        return f"klasse {r['klasse']}"
    if len(r["tegels"]) != 1:
        return "meer tegels"
    if any(x["soort"] != "knoop" or x.get("knooptype") != "p5" for x in r["aansluitingen"]):
        return "aansluiting niet op P5"
    return None


def graaf(d, W, comp, P):
    """Knip de gaten van een component in stukken tussen knopen. Geeft lijst stukken:
    dict(a, b, pts[(lon, lat)], way) met a/b = ("o", blk, off) of ("osm", nodeid, (lon, lat))."""
    G = [g for g in d["gaps"] if g["component"] == comp]
    stukken_ruw = []
    for g in G:
        w = W[g["way"]]
        geo = w["geometry"]
        xy = [P(q["lon"], q["lat"]) for q in geo]
        cum = [0.0]
        for p, q in zip(xy, xy[1:]):
            cum.append(cum[-1] + math.hypot(q[0] - p[0], q[1] - p[1]))
        lo, hi = g["van"], g["tot"]
        pts = [(cum[k], (geo[k]["lon"], geo[k]["lat"]), w["nodes"][k]) for k in range(len(geo))
               if lo - 0.5 <= cum[k] <= hi + 0.5]
        ends = []
        for en in g["ends"]:
            aan = en["aan"]
            ends.append(("o", aan["blk"], aan["knoop"]) if aan else None)
        # begin/eind: aansluitknoop, of het OSM-weguiteinde (osmknoop), of het overgangspunt zonder knoop
        def inv(c):
            for k in range(len(cum) - 1):
                if cum[k] <= c <= cum[k + 1]:
                    f = 0 if cum[k + 1] == cum[k] else (c - cum[k]) / (cum[k + 1] - cum[k])
                    return (geo[k]["lon"] + f * (geo[k + 1]["lon"] - geo[k]["lon"]),
                            geo[k]["lat"] + f * (geo[k + 1]["lat"] - geo[k]["lat"]))
            return (geo[-1]["lon"], geo[-1]["lat"])
        if not pts or pts[0][0] > lo + 0.5:
            pts.insert(0, (lo, inv(lo), None))
        if pts[-1][0] < hi - 0.5:
            pts.append((hi, inv(hi), None))
        stukken_ruw.append(dict(g=g, w=w, pts=pts, ends=ends))
    # kruispunten: OSM-knopen in meer dan één gat (of twee keer in hetzelfde)
    tel = collections.Counter(nd for s in stukken_ruw for _, _, nd in s["pts"] if nd)
    stukken = []
    for s in stukken_ruw:
        pts = s["pts"]
        def knoop(i, kant):
            e = s["ends"][kant]
            if e is not None and ((kant == 0 and i == 0) or (kant == 1 and i == len(pts) - 1)):
                return e
            nd = pts[i][2]
            if nd is None:
                raise Overslaan("gat eindigt zonder OSM-knoop en zonder aansluiting")
            return ("osm", nd, pts[i][1])
        cut = [0] + [i for i in range(1, len(pts) - 1) if pts[i][2] and tel[pts[i][2]] > 1] + [len(pts) - 1]
        for i0, i1 in zip(cut, cut[1:]):
            a = knoop(i0, 0) if i0 == 0 else ("osm", pts[i0][2], pts[i0][1])
            b = knoop(i1, 1) if i1 == len(pts) - 1 else ("osm", pts[i1][2], pts[i1][1])
            stukken.append(dict(a=a, b=b, pts=[p[1] for p in pts[i0 + 1:i1]], way=s["w"]))
    return stukken


def vereenvoudig(t, pts, tol):
    """Douglas-Peucker in meters (tegeleenheden via t.mx/t.my); begin en eind blijven staan."""
    if len(pts) < 3:
        return pts
    def afst(p, a, b):
        ax, ay, bx, by, px, py = a[0] * t.mx, a[1] * t.my, b[0] * t.mx, b[1] * t.my, p[0] * t.mx, p[1] * t.my
        dx, dy = bx - ax, by - ay
        ll = dx * dx + dy * dy
        f = 0 if ll == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / ll))
        return math.hypot(ax + f * dx - px, ay + f * dy - py)
    i, dmax = max(((i, afst(pts[i], pts[0], pts[-1])) for i in range(1, len(pts) - 1)), key=lambda x: x[1])
    if dmax <= tol:
        return [pts[0], pts[-1]]
    return vereenvoudig(t, pts[:i + 1], tol)[:-1] + vereenvoudig(t, pts[i:], tol)


def lokaal(t, lon, lat):
    return (round(((lon + 30) / 180e-9 - t.x0) / 64), round((lat / 180e-9 - t.y0) / 64))


def kies_sjabloon(t, k, voorkeur=()):
    """Voorbeeldsegment van klasse k: eerst uit voorkeur, anders het meest voorkomende vlagpatroon."""
    for s in voorkeur:
        if t.cls(s) == k:
            return s
    pat = collections.Counter()
    eerste = {}
    for s in t.segs():
        if t.cls(s) != k:
            continue
        key = (t.u[s + 0x0a] & 0x80, t.u[s + 0x0b] & 0xcf, t.u[s + 0x10], t.u[s + 0x11], t.u[s + 0x1c], t.u[s + 0x1d] & 0xfe)
        pat[key] += 1
        eerste.setdefault(key, s)
    if not pat:
        raise Overslaan(f"geen segment van klasse {k} in de tegel als voorbeeld")
    return eerste[pat.most_common(1)[0][0]]


def snelheid(tags, hw):
    ms = str(tags.get("maxspeed", "")).split()
    if ms and ms[0].isdigit():
        v = int(ms[0])
        return SPEED[min(SPEED, key=lambda x: abs(x - v))]
    return HWV.get(hw)


def plan_component(ins, t, blk, d, W, comp, P):
    """Voeg één component toe aan de invoeging. Geeft een verslag."""
    bn = t.by_node()
    stukken = graaf(d, W, comp, P)
    knopen = {}
    def kk(e):
        if e[0] == "o":
            if e[1] != blk:
                raise Overslaan("aansluiting in een andere tegel")
            return ins.knoop_bestaand(e[2])
        if e[1] not in knopen:
            knopen[e[1]] = ins.knoop_nieuw(lokaal(t, *e[2]))
        return knopen[e[1]]
    n_seg, lengte, verlaagd = 0, 0.0, []
    for s in stukken:
        tags = s["way"]["tags"]
        hw = tags.get("highway")
        if hw not in HWK:
            raise Overslaan(f"highway={hw}")
        k = HWK[hw]
        a, b = kk(s["a"]), kk(s["b"])
        # een bestaande knoop van een lagere groep (bijv. alleen service-wegen) kan nog niet van groep wisselen:
        # dit stuk krijgt dan de klasse van die knoop (rijdbaar en routeerbaar, maar minder belangrijk)
        kg = max([k] + [ins.groep(x) for x in (a, b) if x[0] == "o"])
        if kg != k:
            verlaagd.append(f"{tags.get('name') or hw}: klasse {k} -> {kg} (aansluitknoop in groep {kg})")
            k = kg
        A, B = ins.xy(a), ins.xy(b)
        verts = []
        for lon, lat in s["pts"]:
            q = lokaal(t, lon, lat)
            if q in (A, B) or (verts and q == verts[-1]):
                continue
            if s["a"][0] == "o" and not verts and t.dist(A, q) < SNAP:
                continue
            verts.append(q)
        while verts and s["b"][0] == "o" and t.dist(B, verts[-1]) < SNAP:
            verts.pop()
        verts = vereenvoudig(t, [A] + verts + [B], TOL)[1:-1]
        if a == b:                                       # lus: knip halverwege met een extra knoop
            if len(verts) < 3:
                raise Overslaan("lus met te weinig punten")
            mid = len(verts) // 2
            extra = ins.knoop_nieuw(verts[mid])
            delen = [(a, verts[:mid], extra), (extra, verts[mid + 1:], b)]
        else:
            delen = [(a, verts, b)]
        # voorbeeld: segment aan een aansluitknoop met dezelfde klasse, anders het meest gangbare
        voork = [sg for e in (a, b) if e[0] == "o" for sg, _ in bn[e[1]]]
        tpl = kies_sjabloon(t, k, voork)
        s2_tpl = struct.unpack_from(">H", t.u, tpl + 0x1a)[0]
        s1 = struct.unpack_from(">H", t.u, s2_tpl + 4)[0]
        s2 = ins.straat(tags.get("name"), s1=s1, sjabloon_s2=s2_tpl)
        ow = tags.get("oneway", "no")
        r = 1 if ow in ("yes", "1", "true") else 2 if ow == "-1" else 0
        for da, dv, db in delen:
            ins.segment(da, db, dv, klasse=k, sjabloon=tpl, s2=s2, snelheid=snelheid(tags, hw), richting=r)
            n_seg += 1
        lengte += t.length([A] + verts + [B])
    return dict(segmenten=n_seg, nieuwe_knopen=len(knopen), lengte_m=round(lengte), klasse_aangepast=verlaagd,
                namen=sorted({s["way"]["tags"].get("name") or "-" for s in stukken}))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--naam", default="wetzlar")
    ap.add_argument("--comp", help="componentnummers, komma-gescheiden")
    ap.add_argument("--lijst", action="store_true", help="toon welke componenten nu ondersteund zijn")
    ap.add_argument("--hw", help="alleen deze highway-typen (komma-gescheiden), bij --alle")
    ap.add_argument("--alle", action="store_true", help="alle ondersteunde componenten")
    ap.add_argument("--src", default=cpr.IMG)
    ap.add_argument("--out")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    d, W = laad(a.naam)
    w, s, e, n = d["bbox"]
    P = Proj((s + n) / 2, (w + e) / 2)
    R = {r["component"]: r for r in d["componenten"]}
    if a.lijst:
        tel = collections.Counter()
        for r in d["componenten"]:
            why = ondersteund(r)
            tel[why or "ja"] += 1
            if not why and (set(r["hw"]) - {"service"}):
                print(f"#{r['component']:<4} {r['klasse']} {r['lengte']:6.0f} m {'/'.join(r['hw']):<24} "
                      f"{'; '.join(x for x in r['namen'] if x)[:40]:<40} {r['tegels'][0]}")
        print(dict(tel))
        return
    if a.comp:
        comps = [int(x) for x in a.comp.split(",")]
    elif a.alle:
        hw = set(a.hw.split(",")) if a.hw else None
        comps = [c for c, r in R.items() if not ondersteund(r) and (hw is None or set(r["hw"]) <= hw)]
    else:
        ap.error("geef --comp, --alle of --lijst")
    per_tegel = collections.defaultdict(list)
    for c in comps:
        why = ondersteund(R[c])
        if why:
            print(f"#{c}: overgeslagen ({why})")
            continue
        per_tegel[int(R[c]["tegels"][0], 16)].append(c)

    cc, idx = CPR(a.src), {r[0]: r for r in index_voor(a.src)}
    staat = TI.Staat(cc, idx)
    klaar = []                     # (blk, t, m, info, hits)
    # stap 1: elke tegel herbouwen vanuit het bronimage
    for blk, cl in sorted(per_tegel.items()):
        t = T.tile_of(cc, idx, blk)
        ptr = Lm.own_ptr(idx, blk)
        lay = Lm.Lay(bytes(t.u), ptr)
        st, e0 = lay.check()
        if e0:
            print(f"{blk:#x}: brontegel haalt de validatie niet: {e0[:2]}"); continue
        try:
            hits = TI.xref_hits(blk)
        except TI.Fout as ex:
            print(f"{blk:#x}: {ex}"); continue
        ins = TI.Invoeging(t, lay)
        gedaan = []
        for c in cl:
            snap = (list(ins.knopen), list(ins.segs), list(ins.straten), set(ins.alle_xy))
            try:
                rep = plan_component(ins, t, blk, d, W, c, P)
                gedaan.append(c)
                print(f"{blk:#x} #{c}: {rep}")
            except (Overslaan, TI.Fout) as ex:
                ins.knopen, ins.segs, ins.straten, ins.alle_xy = snap
                print(f"{blk:#x} #{c}: overgeslagen: {ex}")
        if not gedaan:
            continue
        try:
            u2, m, info = ins.bouw()
        except TI.Fout as ex:
            print(f"{blk:#x}: herbouw mislukt: {ex}"); continue
        err, rep = TI.valideer_tegel(t, u2, m, ptr)
        print(f"{blk:#x}: tegel {len(t.u)} -> {len(u2)} bytes, {len(info['s4_nieuw'])} segmenten, "
              f"{len(info['n5_nieuw'])} knopen, {len(info['s2_nieuw'])} nieuwe namen; {rep}")
        if err:
            print(f"{blk:#x}: VALIDATIE MISLUKT: {err[:6]}"); continue
        try:
            _, cf, ln = patchimg.pack(blk, u2, idx)
        except ValueError as ex:
            print(f"{blk:#x}: past niet: {ex}"); continue
        ruimte = idx[blk][3] * 512 - 8
        print(f"{blk:#x}: ingepakt als {'zlib' if cf >> 8 == 2 else '0x01'} ({cf:#06x}): "
              f"{ln}/{ruimte} bytes, rest {ruimte - ln}")
        staat.herbouwd(blk, t, u2, m)
        klaar.append((blk, t, m, info, hits))
    if not klaar:
        sys.exit("niets om te schrijven")
    # stap 2: verwijzingen van buiten, over alle tegels samen
    for blk, t, m, info, hits in klaar:
        try:
            verslag = TI.extern(staat, blk, info, hits)
        except TI.Fout as ex:
            sys.exit(f"{blk:#x}: buiten de tegel: {ex} (niets geschreven)")
        print(f"{blk:#x}: buiten de tegel: {dict(verslag)}")
    # stap 3: inpakken
    try:
        nieuw, rauw, verslag = TI.afronden(staat)
    except TI.Fout as ex:
        sys.exit(f"inpakken: {ex} (niets geschreven)")
    print(f"te schrijven: {len(nieuw)} heringepakte pagina's (zlib of 0x01), {len(rauw)} in-place 0x01-pagina's")
    if a.dry:
        print("--dry: niets geschreven"); return
    if not a.out:
        sys.exit("geef --out")
    patchimg.schrijf(a.src, a.out, nieuw, idx, rauw=rauw, quiet=True)
    import osminject
    changed = set(nieuw) | set(rauw)
    for blk, t, m, info, hits in klaar:
        print(f"{blk:#x}:", end=" ")
        osminject.post_check(a.out, idx, blk, t, None, m, hits, changed)


if __name__ == "__main__":
    main()
