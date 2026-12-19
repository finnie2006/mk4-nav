#!/usr/bin/env python3
"""Vergelijk de wegen van één wegtegel (type 0x00) met OpenStreetMap.

  python3 tools/osmcmp.py <lat> <lon>        kleinste wegtegel die dat punt bevat
  python3 tools/osmcmp.py --blk <hex>        een bepaalde tegel

Stappen: tegel uitpakken (page0/dec01) -> segmenten met de velden uit het 32-byte lijnrecord
-> OSM-wegen in dezelfde bbox via Overpass (gecachet in work/osm/) -> elk segment koppelen aan
de OSM-weg met de kleinste gemiddelde afstand (<= MAXD m) -> per veld tellen.
Uitvoer: kruistabellen op stdout, en work/osm/<blk>_schijf.geojson + <blk>_osm.geojson.
Er gaat alleen de bbox naar Overpass. Schijfdata blijft in work/ (niet in git).

Veldbetekenissen die hier getoetst worden zijn HYPOTHESEN (meest uit OpenCarin,
03-road-network.md §6.7), tenzij FORMAT.md ze bewezen noemt.
"""
import argparse, collections, json, math, os, pickle, struct, sys, urllib.parse, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from cpr import CPR
from page0 import Page0, load as load_page
from walk import load as load_idx

WORK = os.path.join(HERE, "..", "work")
OVERPASS = "https://overpass-api.de/api/interpreter"
MAXD = 8.0          # meter: maximale gemiddelde afstand voor een koppeling


def lonlat(gx, gy):
    return gx * 180e-9 - 30, gy * 180e-9


def find_tile(lat, lon):
    gx, gy = (lon + 30) / 180e-9, lat / 180e-9
    path = os.path.join(WORK, "tiles0.pkl")
    if not os.path.exists(path):
        import zlib
        c, out = CPR(), []
        for b, ty, comp, n in load_idx():
            if ty:
                continue
            raw = c.read(b * 512, 512 if comp >> 8 != 2 else n * 512)
            u = raw[:8] + zlib.decompressobj().decompress(raw[8:], 0x60) if comp >> 8 == 2 else raw
            out.append((b, comp, n) + struct.unpack_from(">iiii", u, 0x44))
        pickle.dump(out, open(path, "wb"))
    T = pickle.load(open(path, "rb"))
    hits = [t for t in T if t[3] <= gx < t[5] and t[4] <= gy < t[6]]
    if not hits:
        sys.exit("geen wegtegel op dit punt")
    return min(hits, key=lambda t: t[5] - t[3])[0]


def cstr(u, off):
    e = u.index(0, off)
    return u[off:e].decode("latin-1")


def segments(u):
    """Segmenten met geometrie (lon, lat) en de ruwe velden van het lijnrecord."""
    p = Page0(u)
    x0, y0 = p.bbox[:2]
    p2off, p2n = p.tab[2]
    cls = p.classes()
    segs = []
    for i, ln in enumerate(p.lines()):
        r = ln["raw"]
        segs.append(dict(i=i, off=ln["off"], raw=r))
    pl = p.polylines()
    for s, pts in zip(segs, pl):
        r = s["raw"]
        s["geom"] = [lonlat(x0 + 64 * x, y0 + 64 * y) for x, y in pts]
        a0a, a0b = r[0x0a], r[0x0b]
        s.update(speed=a0a & 0x1f, bebouwd=a0a >> 7, vorm=a0b & 0xf, richting=(a0b >> 4) & 3,
                 tol=(a0b >> 6) & 1, lengte=struct.unpack_from(">H", r, 0x0c)[0],
                 peil0=r[0x0e], peil1=r[0x0f], klasse=r[0x10] & 0xf, sub=(r[0x10] >> 4) & 7,
                 uag=r[0x10] >> 7, kruising=r[0x11] & 0xf, k_hi=r[0x11] >> 4, f18=r[0x18],
                 f1c=r[0x1c], f1d=r[0x1d])
        # +0x1a -> P2-record (10 B), +0 = naamoffset (OpenCarin; hypothese)
        n2 = struct.unpack_from(">H", r, 0x1a)[0]
        try:
            s["naam"] = cstr(u, struct.unpack_from(">H", u, n2)[0]) if p2off <= n2 < p2off + 10 * p2n else None
        except (ValueError, struct.error):
            s["naam"] = None
        # wegklasse volgens P3-groep (FORMAT.md: vermoeden)
        s["p3groep"] = max(k for k, (lo, _) in enumerate(cls) if lo <= s["off"]) if cls else None
        del s["raw"]
    return p, segs


def overpass(bbox, blk):
    os.makedirs(os.path.join(WORK, "osm"), exist_ok=True)
    path = os.path.join(WORK, "osm", f"{blk:x}_osm.json")
    if not os.path.exists(path):
        w, s, e, n = bbox
        q = f'[out:json][timeout:60];way["highway"]({s},{w},{n},{e});out tags geom;'
        import time
        for poging in range(6):                  # Overpass geeft regelmatig 502/504/429
            req = urllib.request.Request(OVERPASS, data=urllib.parse.urlencode({"data": q}).encode(),
                                         headers={"User-Agent": "mk4-nav-research/0.1"})
            try:
                data = urllib.request.urlopen(req, timeout=120).read()
                json.loads(data)                 # alleen geldige antwoorden cachen
                break
            except (urllib.error.HTTPError, urllib.error.URLError, ValueError) as e:
                print(f"Overpass: {e}; opnieuw over {15 * (poging + 1)} s", file=sys.stderr)
                time.sleep(15 * (poging + 1))
        else:
            sys.exit("Overpass niet bereikbaar")
        open(path, "wb").write(data)
    return json.load(open(path))["elements"]


def proj(lat0):
    k = math.cos(math.radians(lat0))
    return lambda lo, la: (lo * 111320 * k, la * 110574)


def dist_pt_line(p, L):
    best = 1e18
    for (ax, ay), (bx, by) in zip(L, L[1:]):
        dx, dy = bx - ax, by - ay
        t = 0 if dx == dy == 0 else max(0, min(1, ((p[0] - ax) * dx + (p[1] - ay) * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(ax + t * dx - p[0], ay + t * dy - p[1]))
    return best


def sample(L, step=5):
    out = []
    for (ax, ay), (bx, by) in zip(L, L[1:]):
        n = max(1, int(math.hypot(bx - ax, by - ay) / step))
        out += [(ax + (bx - ax) * j / n, ay + (by - ay) * j / n) for j in range(n)]
    return out + [L[-1]]


def plen(L):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(L, L[1:]))


def match(segs, ways, P):
    W = [(w, [P(q["lon"], q["lat"]) for q in w["geometry"]]) for w in ways if len(w.get("geometry", [])) > 1]
    for s in segs:
        L = [P(*q) for q in s["geom"]]
        s["_m"] = L
        s["geolengte"] = plen(L)
        pts = sample(L)
        best = (1e9, None)
        for w, WL in W:
            d = sum(dist_pt_line(q, WL) for q in pts) / len(pts)
            if d < best[0]:
                best = (d, (w, WL))
        s["osm_d"] = best[0]
        if best[0] <= MAXD:
            w, WL = best[1]
            s["osm"] = w["tags"]
            s["osm_id"] = w["id"]
            # richting van het segment t.o.v. de OSM-weg: projecteer begin en eind op de weg
            def pos(q):
                acc, bp = 0, (1e18, 0)
                for (ax, ay), (bx, by) in zip(WL, WL[1:]):
                    dx, dy = bx - ax, by - ay
                    ll = math.hypot(dx, dy) or 1e-9
                    t = max(0, min(1, ((q[0] - ax) * dx + (q[1] - ay) * dy) / ll ** 2))
                    d = math.hypot(ax + t * dx - q[0], ay + t * dy - q[1])
                    if d < bp[0]:
                        bp = (d, acc + t * ll)
                    acc += ll
                return bp[1]
            s["zelfde_richting"] = pos(L[-1]) >= pos(L[0])


def report(segs):
    m = [s for s in segs if "osm" in s]
    print(f"segmenten {len(segs)}, gekoppeld {len(m)} (gem. afstand <= {MAXD} m)")
    def tab(title, key, okey, top=12):
        c = collections.Counter((key(s), okey(s)) for s in m)
        print(f"\n{title}")
        ks = sorted({a for a, _ in c})
        for k in ks:
            row = collections.Counter({b: n for (a, b), n in c.items() if a == k})
            print(f"  {k!s:>6}: " + ", ".join(f"{b}={n}" for b, n in row.most_common(top)))
    tab("klasse (+0x10 & 0xf) -> OSM highway", lambda s: s["klasse"], lambda s: s["osm"].get("highway"))
    tab("P3-groep -> klasse (+0x10)", lambda s: s["p3groep"], lambda s: s["klasse"])
    tab("snelheid (+0x0a & 0x1f) -> OSM maxspeed", lambda s: s["speed"], lambda s: s["osm"].get("maxspeed", "-"))
    def ow(s):
        o = s["osm"].get("oneway", "no")
        if o in ("yes", "1", "true") or (s["osm"].get("junction") == "roundabout" and o != "no"):
            return "mee" if s["zelfde_richting"] else "tegen"
        if o == "-1":
            return "tegen" if s["zelfde_richting"] else "mee"
        return "twee"
    tab("richting (+0x0b bits 4-5: 1=mee, 2=tegen) -> OSM oneway t.o.v. segment", lambda s: s["richting"], ow)
    tab("kruising (+0x11 & 0xf) -> OSM junction", lambda s: s["kruising"], lambda s: s["osm"].get("junction", "-"))
    tab("+0x1c bit 3 -> OSM bridge", lambda s: (s["f1c"] >> 3) & 1, lambda s: s["osm"].get("bridge", "-"))
    r = [s["lengte"] / s["geolengte"] for s in m if s["geolengte"] > 20]
    r.sort()
    if r:
        print(f"\nlengte +0x0c / geometrische lengte: mediaan {r[len(r)//2]:.3f} (n={len(r)}, p10 {r[len(r)//10]:.3f}, p90 {r[9*len(r)//10]:.3f})")
    nm = [s for s in m if s.get("naam") and s["osm"].get("name")]
    eq = sum(1 for s in nm if s["naam"].lower() == s["osm"]["name"].lower())
    print(f"naam (+0x1a -> P2 -> string) == OSM name: {eq}/{len(nm)}")
    for s in [s for s in nm if s["naam"].lower() != s["osm"]["name"].lower()][:8]:
        print(f"    schijf {s['naam']!r}  osm {s['osm']['name']!r}")
    def bearing(L, rev=False):
        a, b = (L[-1], L[-2]) if rev else (L[0], L[1])
        return math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360
    errs = sorted(min(abs(s["peil0"] * 360 / 256 - bearing(s["_m"])) % 360,
                      360 - abs(s["peil0"] * 360 / 256 - bearing(s["_m"])) % 360) for s in segs if s["geolengte"] > 20)
    if errs:
        print(f"peiling +0x0e (1/256 slag) vs eerste stuk geometrie: mediaan fout {errs[len(errs)//2]:.1f} graden, "
              f"{sum(e < 10 for e in errs)}/{len(errs)} binnen 10 graden")


def geojson(path, feats):
    json.dump({"type": "FeatureCollection", "features": feats}, open(path, "w"), ensure_ascii=False)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("lat", nargs="?", type=float)
    ap.add_argument("lon", nargs="?", type=float)
    ap.add_argument("--blk", type=lambda v: int(v, 16))
    a = ap.parse_args()
    blk = a.blk if a.blk is not None else find_tile(a.lat, a.lon)
    r = [r for r in load_idx() if r[0] == blk][0]
    u = load_page(CPR(), r[0], r[3], r[2])
    p, segs = segments(u)
    x0, y0, x1, y1 = p.bbox
    w, s = lonlat(x0, y0); e, n = lonlat(x1, y1)
    print(f"tegel {blk:#x} (comp {r[2]:#x}, {r[3]} blokken), lon {w:.4f}..{e:.4f}, lat {s:.4f}..{n:.4f}")
    ways = overpass((w, s, e, n), blk)
    match(segs, ways, proj((s + n) / 2))
    report(segs)
    out = os.path.join(WORK, "osm")
    geojson(os.path.join(out, f"{blk:x}_schijf.geojson"), [
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": s["geom"]},
         "properties": {k: v for k, v in s.items() if k not in ("geom", "_m", "osm")} |
                       {"osm_highway": s.get("osm", {}).get("highway")}} for s in segs])
    geojson(os.path.join(out, f"{blk:x}_osm.geojson"), [
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[q["lon"], q["lat"]] for q in w["geometry"]]},
         "properties": w["tags"] | {"id": w["id"]}} for w in ways if "geometry" in w])
    print(f"\nGeoJSON: {out}/{blk:x}_schijf.geojson en {blk:x}_osm.geojson")


if __name__ == "__main__":
    main()
