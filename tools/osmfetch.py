"""Haalt OSM-wegen op (Overpass) met de straatnamen die in een tegel staan.
Alleen een leesquery met straatnamen + bbox; er gaat geen kaartdata naar buiten.
Gebruik: python3 tools/osmfetch.py <blok-hex> <lon> <lat> <marge-graden> <uit.json>"""
import sys, os, re, json
sys.path.insert(0, os.path.dirname(__file__))
from cpr import CPR
from page0 import load
from walk import load as load_idx

blk = int(sys.argv[1], 16); lon, lat, m = map(float, sys.argv[2:5]); out = sys.argv[5]
c = CPR()
r = [r for r in load_idx() if r[0] == blk][0]
u = load(c, r[0], r[3], r[2])
# alleen nul-begrensde ASCII-strings van redelijke lengte die op straatnamen lijken
names = {s.decode() for s in re.findall(rb'(?<=\0)[a-z][a-z0-9 \.\-\']{4,40}(?=\0)', u)}
names = sorted(n for n in names if " " in n or n.endswith(("weg", "laan", "straat", "pad", "gate", "vegen", "katu", "tie")))[:150]
rx = "|".join(re.escape(n).replace("\\ ", " ") for n in names)
q = f'[out:json][timeout:120];way["highway"]["name"~"^({rx})$",i]({lat-m},{lon-m},{lat+m},{lon+m});out geom;'
from overpass import query, check_complete, missing
d = query(q, cache=out)                     # meerdere endpoints, lock, cache; stopt bij een fout
check_complete(d["elements"], what="osmfetch")
n, m = missing(d["elements"])
print(f"{len(names)} namen gevraagd, {n} wegen ontvangen; zonder naam: {m['name']}")
