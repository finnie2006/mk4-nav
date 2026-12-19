"""Haalt OSM-wegen op (Overpass) met de straatnamen die in een tegel staan.
Alleen een leesquery met straatnamen + bbox; er gaat geen kaartdata naar buiten.
Gebruik: python3 tools/osmfetch.py <blok-hex> <lon> <lat> <marge-graden> <uit.json>"""
import sys, os, re, json, subprocess, tempfile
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
with tempfile.NamedTemporaryFile("w", delete=False) as f:
    f.write(q)
subprocess.run(["curl", "-s", "-m", "150", "-A", "mk4-nav-research/0.1", "--data-urlencode", f"data@{f.name}",
                "https://overpass-api.de/api/interpreter", "-o", out], check=True)
d = json.load(open(out))
print(f"{len(names)} namen gevraagd, {len(d['elements'])} wegen ontvangen")
