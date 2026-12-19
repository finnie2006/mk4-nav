"""Kalibratie: translatie (a, b) zoeken zodat lon = gx/K + a, lat = gy/K + b de gedecodeerde
vertices van een tegel op OSM-knopen legt (stemming in een histogram).
Gebruik: python3 tools/calib.py <blok-hex> <osm.json> [K]"""
import sys, os, json, collections
sys.path.insert(0, os.path.dirname(__file__))
from cpr import CPR
from page0 import Page0, load
from walk import load as load_idx


def tile_points(c, blk):
    r = [r for r in load_idx() if r[0] == blk][0]
    p = Page0(load(c, r[0], r[3], r[2]))
    x0, y0 = p.bbox[:2]
    pts = set()
    for pl in p.polylines():
        for x, y in pl:
            pts.add((x0 + 64 * x, y0 + 64 * y))
    return p, sorted(pts)


def osm_nodes(path):
    d = json.load(open(path))
    return {(g["lon"], g["lat"]) for e in d["elements"] for g in e.get("geometry", [])}


def vote(pts, nodes, K, binsz=2e-5):
    h = collections.Counter()
    for lon, lat in nodes:
        for gx, gy in pts:
            h[(round((lon - gx / K) / binsz), round((lat - gy / K) / binsz))] += 1
    # tel ook de buren mee (bins kunnen op de rand vallen)
    best = max(h, key=lambda k: sum(h.get((k[0] + i, k[1] + j), 0) for i in (-1, 0, 1) for j in (-1, 0, 1)))
    score = sum(h.get((best[0] + i, best[1] + j), 0) for i in (-1, 0, 1) for j in (-1, 0, 1))
    return best[0] * binsz, best[1] * binsz, score, h


def refine(pts, nodes, K, a, b, tol=6e-5):
    """Gemiddelde residu van paren die binnen tol liggen -> nauwkeurige a, b."""
    da, db, n = 0.0, 0.0, 0
    for gx, gy in pts:
        lo, la = gx / K + a, gy / K + b
        for lon, lat in nodes:
            if abs(lon - lo) < tol and abs(lat - la) < tol:
                da += lon - lo; db += lat - la; n += 1
    return (a + da / n, b + db / n, n) if n else (a, b, 0)


if __name__ == "__main__":
    c = CPR()
    blk = int(sys.argv[1], 16); K = float(sys.argv[3]) if len(sys.argv) > 3 else 5529600
    p, pts = tile_points(c, blk)
    nodes = osm_nodes(sys.argv[2])
    a, b, score, h = vote(pts, nodes, K)
    top = sorted(h.values(), reverse=True)[:5]
    a2, b2, n = refine(pts, nodes, K, a, b)
    print(f"tegel {blk:#x}: {len(pts)} punten, {len(nodes)} OSM-knopen, piek {score} (top-bins {top})")
    print(f"  a={a2:.6f} b={b2:.6f}  ({n} paren binnen ~5 m)   tegelhoek lon={p.bbox[0]/K+a2:.5f} lat={p.bbox[1]/K+b2:.5f}")
