#!/usr/bin/env python3
"""Welke OSM-autowegen ontbreken in de HERE-wegtegels (type 0x00) van een gebied?

  python3 tools/osmgap.py                      # standaard: Wetzlar en omgeving
  python3 tools/osmgap.py --bbox W S E N [--naam wetzlar] [--img work/img/origineel.iso]

Werkwijze:
- Laad alle straatniveau-wegtegels in de bbox (work/tiles0.pkl), met segmenten, P5-knopen en P6-randknopen.
- Haal OSM-autowegen op via tools/overpass.py (gecachet in work/osm/).
- Bemonster elke OSM-weg om de 3 m. Een monster is "gedekt" als er binnen COVER m een HERE-segment ligt.
- Aaneengesloten niet-gedekte stukken van ten minste MIN m heten "gaten". Gaten die via gedeelde
  OSM-knopen aan elkaar zitten, vormen samen een "component".
- Per component worden de aansluitingen op HERE bepaald. Het laatste gedekte monster wordt op het
  dichtstbijzijnde HERE-segment geprojecteerd:
    knoop   binnen ATT m van een segmenteind (P5-knoop): aanbouw zonder bestaande segmenten te wijzigen
    midden  midden op een segment: dat segment moet gesplitst worden
- Klassen (wat de injector daarvoor moet kunnen):
    A  aanbouw   1 aansluiting op een knoop, binnen 1 tegel        (kan nu: tools/osminject.py, 1 segment)
    B  knopen    >= 2 aansluitingen, alle op knopen, binnen 1 tegel (nieuw segment tussen bestaande knopen)
    C  splitsen  minstens 1 aansluiting midden op een segment, binnen 1 tegel
    D  los       geen aansluiting op HERE (alleen tekenen; routeren kan pas met aansluiting)
    E  grens     component ligt in meer dan één tegel (P6-randknopen + twins in de buurtegel nodig)
    V  vorm      >= 2 aansluitingen op hetzelfde segment of op segmenten met dezelfde straatnaam als het
                 OSM-stuk: geen nieuwe weg maar een afwijkende vorm (niet invoegen)
Uitvoer: tabel op stdout, work/osm/gap_<naam>.json (alle gaten) en gap_<naam>.geojson (bekijken in QGIS/geojson.io
-- let op: bevat geen HERE-geometrie, alleen OSM-stukken en aansluitpunten).
Er gaat alleen de bbox naar Overpass.
"""
import argparse, collections, json, math, os, pickle, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cpr
from cpr import CPR
from walk import load as load_idx, index_voor
from tile0edit import tile_of

WORK = os.path.join(HERE, "..", "work")
COVER = 12.0     # m: OSM-monster telt als gedekt binnen deze afstand van een HERE-segment
MIN = 25.0       # m: kortere gaten negeren (meetruis, kruispuntvormen)
ATT = 15.0       # m: aansluiting telt als "knoop" binnen deze afstand (langs het segment) van een segmenteind
STEP = 3.0
CAR = ("motorway|trunk|primary|secondary|tertiary|unclassified|residential|living_street|service|"
       "motorway_link|trunk_link|primary_link|secondary_link|tertiary_link")
# OSM-highway -> HERE-klasse (zelfde tabel als tools/osmaanvul.py)
HWK = dict(motorway=0, trunk=0, primary=1, secondary=2, tertiary=3, unclassified=4, residential=5,
           living_street=5, service=6, motorway_link=1, trunk_link=1, primary_link=1, secondary_link=2,
           tertiary_link=3)
WETZLAR = (8.42, 50.52, 8.56, 50.61)


class Proj:
    def __init__(self, lat0, lon0):
        self.k = math.cos(math.radians(lat0)); self.lat0, self.lon0 = lat0, lon0
    def __call__(self, lon, lat): return ((lon - self.lon0) * 111320 * self.k, (lat - self.lat0) * 110574)
    def inv(self, x, y): return (x / (111320 * self.k) + self.lon0, y / 110574 + self.lat0)


class Grid:
    """Ruimtelijk rooster van lijnstukjes (a, b, data) voor afstandsvragen."""
    def __init__(self, cell=50.0):
        self.c, self.g = cell, collections.defaultdict(list)
    def add(self, a, b, data):
        c = self.c
        for i in range(int(min(a[0], b[0]) // c), int(max(a[0], b[0]) // c) + 1):
            for j in range(int(min(a[1], b[1]) // c), int(max(a[1], b[1]) // c) + 1):
                self.g[i, j].append((a, b, data))
    def nearest(self, p, r):
        c, best = self.c, (1e18, None, 0.0)
        for i in range(int((p[0] - r) // c), int((p[0] + r) // c) + 1):
            for j in range(int((p[1] - r) // c), int((p[1] + r) // c) + 1):
                for a, b, data in self.g.get((i, j), ()):
                    dx, dy = b[0] - a[0], b[1] - a[1]
                    ll = dx * dx + dy * dy
                    t = 0.0 if ll == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / ll))
                    d = math.hypot(a[0] + t * dx - p[0], a[1] + t * dy - p[1])
                    if d < best[0]:
                        best = (d, data, t)
        return best


def tiles_in(bbox, img=None):
    """Wegtegels in de bbox. Met img: tegels die in dat image verhuisd zijn, krijgen hun nieuwe blok."""
    T = pickle.load(open(os.path.join(WORK, "tiles0.pkl"), "rb"))
    w, s, e, n = bbox
    gx0, gx1, gy0, gy1 = (w + 30) / 180e-9, (e + 30) / 180e-9, s / 180e-9, n / 180e-9
    uit = [t for t in T if t[3] < gx1 and t[5] > gx0 and t[4] < gy1 and t[6] > gy0]
    if img:
        from walk import verhuiskaart
        kaart = verhuiskaart(img)
        uit = [(kaart.get(t[0], t[0]),) + tuple(t[1:]) for t in uit]
    return uit


def load_here(img, bbox, P):
    """HERE-segmenten in meters + rooster. Segment-data: (blk, s4off, deelindex)."""
    c, idx = CPR(img), {r[0]: r for r in index_voor(img)}
    grid, segs, tiles = Grid(), {}, {}
    for t0 in tiles_in(bbox, img):
        blk = t0[0]
        t = tile_of(c, idx, blk)
        tiles[blk] = dict(bbox=(t0[3] * 180e-9 - 30, t0[4] * 180e-9, t0[5] * 180e-9 - 30, t0[6] * 180e-9))
        def m(q, t=t): return P((t.x0 + 64 * q[0]) * 180e-9 - 30, (t.y0 + 64 * q[1]) * 180e-9)
        bn = t.by_node()
        deg = {k: len(v) for k, v in bn.items()}
        minc = {k: min(t.cls(sg) for sg, _ in v) for k, v in bn.items() if v}
        for s in t.segs():
            a, b = struct.unpack_from(">HH", t.u, s)
            pts = [m(q) for q in t.shape(s)]
            L = [0.0]
            for p, q in zip(pts, pts[1:]):
                L.append(L[-1] + math.hypot(q[0] - p[0], q[1] - p[1]))
            segs[blk, s] = dict(pts=pts, cum=L, a=a, b=b, cls=t.cls(s), naam=t.name(s),
                                ka=("p5" if t.is5(a) else "p6"), kb=("p5" if t.is5(b) else "p6"),
                                da=deg.get(a, 0), db=deg.get(b, 0), ga=minc.get(a, 9), gb=minc.get(b, 9))
            for i in range(len(pts) - 1):
                grid.add(pts[i], pts[i + 1], (blk, s, i))
    return grid, segs, tiles


def tile_of_pt(tiles, lon, lat):
    for blk, t in tiles.items():
        w, s, e, n = t["bbox"]
        if w <= lon < e and s <= lat < n:
            return blk
    return None


def sample_way(pts):
    out = []   # (x, y, cum)
    acc = 0.0
    for p, q in zip(pts, pts[1:]):
        L = math.hypot(q[0] - p[0], q[1] - p[1])
        n = max(1, int(L / STEP))
        for j in range(n):
            out.append((p[0] + (q[0] - p[0]) * j / n, p[1] + (q[1] - p[1]) * j / n, acc + L * j / n))
        acc += L
    out.append((pts[-1][0], pts[-1][1], acc))
    return out


def attach(grid, segs, p, snap=0.0, k=None):
    """Dichtstbijzijnde HERE-segment bij p. Binnen ATT (of snap, als groter) van een segmenteind telt de
    aansluiting als die knoop; ligt ze verder dan ATT, dan staat de verschuiving langs het segment in 'gesnapt'.
    k: klasse van de nieuwe weg; bij snap gaat een eind voor waarvan de knoopgroep (laagste klasse aan de knoop)
    niet hoger is dan k, want een knoop van groep verplaatsen kan tile0ins nog niet."""
    d, data, t = grid.nearest(p, 3 * COVER)
    if data is None:
        return None
    blk, s, i = data
    S = segs[blk, s]
    pos = S["cum"][i] + t * (S["cum"][i + 1] - S["cum"][i])
    tot = S["cum"][-1]
    rec = dict(blk=blk, seg=s, d=round(d, 1), pos=round(pos, 1), lengte=round(tot, 1), naam=S["naam"], cls=S["cls"])
    lim = max(ATT, snap)
    kand = sorted((afst, e) for afst, e in ((pos, 0), (tot - pos, 1)) if afst <= lim)
    if kand:
        if snap and k is not None:
            kand = [x for x in kand if (S["ga"], S["gb"])[x[1]] <= k] or kand
        afst, end = kand[0]
        if afst > ATT:
            rec["gesnapt"] = round(afst, 1)
        rec.update(soort="knoop", knoop=S["a"] if end == 0 else S["b"], knooptype=S["ka"] if end == 0 else S["kb"],
                   graad=S["da"] if end == 0 else S["db"])
    else:
        rec.update(soort="midden")
    return rec


def norm(n):
    """Straatnaam vergelijkbaar maken (HERE: kleine letters, 'strasse'; OSM: 'Straße')."""
    if not n:
        return ""
    n = n.lower().replace("ß", "ss").replace("str.", "strasse")
    return "".join(ch for ch in n if ch.isalnum())


def analyse(img, bbox, naam, ways=None, alles=False, log=print, schrijf=True, snap=0.0):
    """Gaten en componenten voor een gebied. ways: lijst in Overpass-vorm (bijv. uit tools/osmbestand.py);
    None = ophalen via tools/overpass.py (gecachet). Geeft dict(bbox, gaps, componenten, ...) en schrijft
    work/osm/gap_<naam>.json/.geojson (+ gap_<naam>_osm.json met de gebruikte wegen).
    snap: aansluitingen midden op een segment binnen zoveel meter van een segmenteind op die knoop zetten
    (de nieuwe weg sluit dan iets verschoven aan, maar er hoeft geen segment gesplitst te worden)."""
    _log = log
    log = lambda *a, **k: _log(" ".join(str(x) for x in a))
    w, s, e, n = bbox
    P = Proj((s + n) / 2, (w + e) / 2)
    osm_pad = os.path.join(WORK, "osm", f"gap_{naam}_osm.json")
    if ways is None:
        from overpass import bbox_ways, check_complete
        ways = bbox_ways(w, s, e, n, filt=f'["highway"~"^({CAR})$"]', out="body geom", cache=osm_pad)
        check_complete(ways, need=("geometry", "tags", "nodes"), what=f"Overpass {naam}")
    elif schrijf:
        os.makedirs(os.path.dirname(osm_pad), exist_ok=True)
        json.dump(dict(elements=ways), open(osm_pad, "w"))
    grid, segs, tiles = load_here(img, bbox, P)
    log(f"HERE: {len(tiles)} tegels, {len(segs)} segmenten; OSM: {len(ways)} autowegen")
    skipped = collections.Counter()
    gaps = []
    for wy in ways:
        tg = wy["tags"]
        if not alles:
            if tg.get("service") in ("parking_aisle", "driveway", "drive-through", "emergency_access"):
                skipped["service=" + tg["service"]] += 1; continue
            if tg.get("access") in ("private", "no") or tg.get("motor_vehicle") in ("private", "no"):
                skipped["access"] += 1; continue
            if tg.get("area") == "yes":
                skipped["area"] += 1; continue
        geo = wy["geometry"]
        if not all(-90 <= g["lat"] <= 90 for g in geo):
            continue
        pts = [P(g["lon"], g["lat"]) for g in geo]
        kw = HWK.get(tg.get("highway"))
        # cum per OSM-knoop, om gedeelde knopen aan de uiteinden te herkennen
        ncum = [0.0]
        for p, q in zip(pts, pts[1:]):
            ncum.append(ncum[-1] + math.hypot(q[0] - p[0], q[1] - p[1]))
        S = sample_way(pts)
        cov = [grid.nearest((x, y), COVER)[0] <= COVER for x, y, _ in S]
        i = 0
        while i < len(S):
            if cov[i]:
                i += 1; continue
            j = i
            while j + 1 < len(S) and not cov[j + 1]:
                j += 1
            L = S[j][2] - S[i][2]
            if L >= MIN:
                # OSM-knopen binnen het gat (inclusief de uiteinden als het gat op een weguiteinde begint/eindigt)
                k0 = next(k for k in range(len(ncum)) if ncum[k] >= S[i][2] - 1e-6)
                k1 = max(k for k in range(len(ncum)) if ncum[k] <= S[j][2] + 1e-6)
                ends = []
                for side, kk in ((0, i), (1, j)):
                    nb = kk - 1 if side == 0 else kk + 1
                    if 0 <= nb < len(S) and cov[nb]:
                        ends.append(dict(kant=side, aan=attach(grid, segs, S[nb][:2], snap, kw)))
                    else:
                        # weguiteinde: sluit aan als er vlakbij een HERE-weg ligt (vervolg in een gedekte OSM-way)
                        ep = S[kk][:2]
                        d0 = grid.nearest(ep, 2 * COVER)[0]
                        ends.append(dict(kant=side, aan=attach(grid, segs, ep, snap, kw) if d0 <= 2 * COVER else None,
                                         osmknoop=wy["nodes"][0 if side == 0 else -1]))
                geom = [(S[i][0], S[i][1])] + [pts[k] for k in range(k0, k1 + 1) if S[i][2] < ncum[k] < S[j][2]] + [(S[j][0], S[j][1])]
                ll = [P.inv(*q) for q in geom]
                gaps.append(dict(way=wy["id"], hw=tg.get("highway"), naam=tg.get("name"), lengte=round(L, 1),
                                 van=round(S[i][2], 2), tot=round(S[j][2], 2),
                                 knopen=wy["nodes"][k0:k1 + 1], ends=ends, geom=ll,
                                 tegels=sorted({tile_of_pt(tiles, *q) for q in ll} - {None})))
            i = j + 1

    # componenten: gaten die een OSM-knoop delen
    parent = list(range(len(gaps)))
    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]; x = parent[x]
        return x
    by_node = collections.defaultdict(list)
    for gi, g in enumerate(gaps):
        for nd in g["knopen"]:
            by_node[nd].append(gi)
    for lst in by_node.values():
        for gi in lst[1:]:
            parent[find(gi)] = find(lst[0])
    comps = collections.defaultdict(list)
    for gi in range(len(gaps)):
        comps[find(gi)].append(gi)

    rows = []
    for ci, (root, members) in enumerate(sorted(comps.items(), key=lambda kv: -sum(gaps[g]["lengte"] for g in kv[1]))):
        G = [gaps[g] for g in members]
        att = [en["aan"] for g in G for en in g["ends"] if en["aan"]]
        # dubbele aansluitingen (zelfde knoop) samenvoegen
        uniq = {}
        for x in att:
            key = (x["blk"], x["knoop"]) if x["soort"] == "knoop" else (x["blk"], x["seg"], round(x["pos"]))
            uniq.setdefault(key, x)
        att = list(uniq.values())
        tl = sorted({b for g in G for b in g["tegels"]} | {x["blk"] for x in att})
        gnamen = {norm(g["naam"]) for g in G} - {""}
        if len(att) >= 2 and (len({(x["blk"], x["seg"]) for x in att}) == 1
                              or (gnamen and all(norm(x["naam"]) in gnamen for x in att))):
            k = "V"
        elif len(tl) > 1:
            k = "E"
        elif not att:
            k = "D"
        elif any(x["soort"] == "midden" for x in att):
            k = "C"
        elif any(x.get("knooptype") == "p6" for x in att):
            k = "E"
        elif len(att) == 1:
            k = "A"
        else:
            k = "B"
        for g in G:
            g["component"] = ci
        rows.append(dict(component=ci, klasse=k, lengte=round(sum(g["lengte"] for g in G), 1), gaten=len(G),
                         ways=sorted({g["way"] for g in G}), namen=sorted({g["naam"] or "" for g in G}),
                         hw=sorted({g["hw"] for g in G}), tegels=[f"{b:x}" for b in tl], aansluitingen=att))

    log("overgeslagen OSM-wegen:", dict(skipped) or "-")
    log(f"gaten: {len(gaps)} in {len(rows)} componenten, samen {sum(g['lengte'] for g in gaps) / 1000:.1f} km\n")
    uitleg = dict(A="aanbouw aan 1 knoop (kan nu)", B="tussen bestaande knopen", C="splitsen van een segment nodig",
                  D="los (geen aansluiting)", E="over een tegelgrens / randknoop",
                  V="vormafwijking (zelfde straat, geen nieuwe weg)")
    log(f"{'klasse':<40} {'comp':>5} {'km':>7}")
    for k in "ABCDEV":
        R = [r for r in rows if r["klasse"] == k]
        log(f"{k} {uitleg[k]:<38} {len(R):>5} {sum(r['lengte'] for r in R) / 1000:>7.2f}")
    log("\nper highway-type (km):")
    hw = collections.Counter()
    for g in gaps:
        hw[g["hw"]] += g["lengte"]
    for h_, L in hw.most_common():
        log(f"  {h_:<16} {L / 1000:6.2f}")
    log("\ngrootste componenten:")
    for r in rows[:25]:
        at = ", ".join(f"{x['soort']}@{x['blk']:x}:{x['seg']:#x}" + (f"/k{x['knoop']:#x}(g{x['graad']})" if x['soort'] == 'knoop' else "") + (f"~{x['gesnapt']:.0f}m" if x.get('gesnapt') else "")
                       for x in r["aansluitingen"][:3])
        log(f"  #{r['component']:<4} {r['klasse']} {r['lengte']:7.0f} m  {'/'.join(r['hw'])[:24]:<24} {('; '.join(n for n in r['namen'] if n) or '-')[:40]:<40} {at}")

    out = os.path.join(WORK, "osm", f"gap_{naam}")
    res = dict(bbox=list(bbox), COVER=COVER, MIN=MIN, ATT=ATT, SNAP=snap, gaps=gaps, componenten=rows, overgeslagen=dict(skipped))
    if not schrijf:
        return res
    json.dump(dict(bbox=bbox, COVER=COVER, MIN=MIN, ATT=ATT, SNAP=snap, gaps=gaps, componenten=rows),
              open(out + ".json", "w"), indent=1)
    feats = [dict(type="Feature", geometry=dict(type="LineString", coordinates=g["geom"]),
                  properties=dict(way=g["way"], naam=g["naam"], hw=g["hw"], lengte=g["lengte"], component=g["component"],
                                  klasse=next(r["klasse"] for r in rows if r["component"] == g["component"])))
             for g in gaps]
    json.dump(dict(type="FeatureCollection", features=feats), open(out + ".geojson", "w"))
    log(f"-> {out}.json, {out}.geojson")

    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bbox", nargs=4, type=float, metavar=("W", "S", "E", "N"), default=WETZLAR)
    ap.add_argument("--naam", default="wetzlar")
    ap.add_argument("--img", default=cpr.IMG)
    ap.add_argument("--osm", help="lokaal .osm of .osm.pbf in plaats van Overpass")
    ap.add_argument("--alles", action="store_true", help="ook parking_aisle/driveway en access=private/no meenemen")
    ap.add_argument("--snap", type=float, default=0.0, help="m: aansluiting midden op een segment naar de dichtstbijzijnde knoop verschuiven")
    a = ap.parse_args()
    ways = None
    if a.osm:
        import osmbestand
        ways = osmbestand.wegen(a.osm, a.bbox, CAR)
    analyse(a.img, a.bbox, a.naam, ways=ways, alles=a.alles, snap=a.snap)


if __name__ == "__main__":
    main()
