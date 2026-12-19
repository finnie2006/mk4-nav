#!/usr/bin/env python3
"""API-test voor webapp/server.py (draaiende server nodig).

  python3 webapp/server.py &            # eerst de server (standaard poort 8740)
  python3 webapp/test_api.py            # statisch, info, pad, tegels, beveiliging, validatie, voorcheck, dry-run
  python3 webapp/test_api.py --bouw     # ook een echte bouw (schrijft een image van 4,7 GB in work/out/, daarna weg)

Gebruikt work/osm/groesbeek_overpass_2026-12-19.json als OSM-bron (geen Overpass nodig).
"""
import argparse, json, os, sys, time, urllib.error, urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BASIS = "http://127.0.0.1:8740"
GROESBEEK = dict(naam="groesbeek", bbox=[5.90, 51.74, 6.00, 51.80], src="work/img/origineel.iso",
                 osm="work/osm/groesbeek_overpass_2026-12-19.json", lagen=["wegen", "namen"])
uitslag = []


def req(pad, body=None, kop=True):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json"}
    if kop and body is not None:
        h["X-MK4"] = "1"
    r = urllib.request.Request(BASIS + pad, data=data, headers=h, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(r, timeout=30) as f:
            b = f.read()
            return f.status, (json.loads(b) if f.headers.get_content_type() == "application/json" else b)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def check(naam, ok, detail=""):
    uitslag.append((naam, ok))
    print(f"{'OK  ' if ok else 'FOUT'} {naam}" + (f"  ({detail})" if detail else ""), flush=True)


def wacht(jid, max_s=1800):
    vanaf, regels, t0 = 0, 0, time.time()
    while time.time() - t0 < max_s:
        c, r = req(f"/api/jobs/{jid}?vanaf={vanaf}")
        regels += len(r["log"])
        vanaf = r["volgende"]
        if not r["bezig"]:
            return r, regels
        time.sleep(1)
    raise TimeoutError(jid)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bouw", action="store_true")
    ap.add_argument("--poort", type=int, default=8740)
    a = ap.parse_args()
    global BASIS
    BASIS = f"http://127.0.0.1:{a.poort}"
    c, b = req("/")
    check("index.html", c == 200 and b"MK4-kaartbouw" in b)
    c, b = req("/leaflet/leaflet.js")
    check("leaflet lokaal", c == 200 and len(b) > 100000)
    c, b = req("/../tools/cpr.py")
    check("geen bestanden buiten static", c in (403, 404) or b"DB0_SIZE" not in (b if isinstance(b, bytes) else b""))
    c, info = req("/api/info")
    check("info", c == 200 and "images" in info and info["lagen"]["huisnummers"] is False, f"{len(info.get('images', []))} images")
    c, p = req("/api/pad?p=work/img/origineel.iso")
    check("pad: origineel", c == 200 and p.get("volume_id") == "NAV_DB_21734")
    c, p = req("/api/pad?p=work/bestaat_niet.bin")
    check("pad: bestaat niet", c == 200 and p["bestaat"] is False)
    c, t = req("/api/tegels?bbox=5.93,51.77,5.94,51.78")
    check("tegels in Groesbeek", c == 200 and any(x["blok"] == "582fe9" for x in t), f"{len(t)} tegels")
    # beveiliging en validatie
    c, r = req("/api/jobs", dict(soort="voorcheck", src=GROESBEEK["src"]), kop=False)
    check("POST zonder X-MK4 geweigerd", c == 403)
    c, r = req("/api/jobs", dict(soort="rm -rf", src=GROESBEEK["src"]))
    check("onbekende soort geweigerd", c == 400)
    c, r = req("/api/jobs", dict(GROESBEEK, soort="dryrun", naam="../x"))
    check("onveilige gebiedsnaam geweigerd", c == 400, r.get("fout"))
    c, r = req("/api/jobs", dict(GROESBEEK, soort="dryrun", bbox=[0, 0, 5, 5]))
    check("te groot gebied geweigerd", c == 400, r.get("fout"))
    c, r = req("/api/jobs", dict(GROESBEEK, soort="bouw", out="../../evil"))
    check("onveilige uitvoernaam geweigerd", c == 400, r.get("fout"))
    c, r = req("/api/jobs", dict(GROESBEEK, soort="dryrun", src="work/bestaat_niet.bin"))
    check("ontbrekend bronbestand geweigerd", c == 400, r.get("fout"))
    # voorcheck
    c, r = req("/api/jobs", dict(soort="voorcheck", src=GROESBEEK["src"], firmware="work/fw/NAV_SW(v32).iso"))
    check("voorcheck gestart", c == 200, r.get("id") or r.get("fout"))
    c2, r2 = req("/api/jobs", dict(soort="voorcheck", src=GROESBEEK["src"]))
    check("tweede job tegelijk geweigerd (409)", c2 == 409, r2.get("fout"))
    st, n = wacht(r["id"])
    vc = st["rapport"].get("voorcheck", {})
    check("voorcheck OK", st["status"] == "OK" and vc.get("paginas") == 365339, f"{n} logregels, firmware {vc.get('firmware', {}).get('volume_id')}")
    c, h = req(f"/api/jobs/{r['id']}/rapport.html")
    check("rapport.html", c == 200 and b"Rapport" in h)
    # dry-run Groesbeek
    c, r = req("/api/jobs", dict(GROESBEEK, soort="dryrun"))
    st, n = wacht(r["id"])
    rap = st["rapport"]
    s = rap.get("samenvatting", {})
    t = {x["blok"]: x for x in rap.get("tegels", [])}
    check("dry-run Groesbeek OK", st["status"] == "OK", f"{n} logregels")
    check("dry-run: 0x582fe9 in place met #42 en #61", t.get("0x582fe9", {}).get("componenten") == [42, 61]
          and not t["0x582fe9"]["verhuizen"], t.get("0x582fe9", {}).get("inpakken"))
    check("dry-run: 0x583015 (#0, 0x19-verwijzers) bijgewerkt", t.get("0x583015", {}).get("status") == "OK",
          f"{t.get('0x583015', {}).get('status')} {t.get('0x583015', {}).get('reden', '')[:80]}")
    check("dry-run: stappen", [x["stap"] for x in rap["stappen"]] == ["voorcheck", "osm", "gaten", "plan", "namen", "inpakken"])
    check("dry-run: groei en DVD5 in rapport", "db1_groei_bytes" in s and s.get("past_dvd5") is True, json.dumps(s)[:200])
    # tegel-ID's
    c, r = req("/api/jobs", dict(GROESBEEK, soort="dryrun", bbox=None, tegels="582fe9"))
    st, n = wacht(r["id"])
    t = [x["blok"] for x in st["rapport"].get("tegels", [])]
    check("dry-run met alleen tegel-ID 582fe9", st["status"] == "OK" and t == ["0x582fe9"], str(t))
    dt = (st["rapport"].get("diff") or {}).get("tegels", [])
    check("diff in rapport (nieuwe segmenten)", dt and dt[0]["tellingen"].get("nieuw", 0) > 0, str(dt and dt[0]["tellingen"]))
    with urllib.request.urlopen(f"{BASIS}/api/jobs/{r['id']}/diff.json") as f:
        dj = json.load(f)
    check("diff.json met GeoJSON-features", any(x["properties"]["status"] == "nieuw" for x in dj["tegels"][0]["features"]),
          f"{len(dj['tegels'][0]['features'])} features, {len(dj['paginas'])} pagina's")
    # pbf-bron die niet bestaat -> nette STOP via validatie
    c, r = req("/api/jobs", dict(GROESBEEK, soort="dryrun", osm="work/osm/niet.osm.pbf"))
    check("ontbrekend OSM-bestand geweigerd", c == 400, r.get("fout"))
    c, r = req("/api/jobs", dict(GROESBEEK, soort="dryrun", snap=500))
    check("aansluitafstand > 100 m geweigerd", c == 400, r.get("fout"))
    if a.bouw:
        naam = "api_test_groesbeek"
        c, r = req("/api/jobs", dict(GROESBEEK, soort="bouw", out=naam))
        st, n = wacht(r["id"], 3600)
        check("bouw Groesbeek OK", st["status"] == "OK", f"{n} logregels, {st['rapport'].get('reden')}")
        nc = next((x for x in st["rapport"]["stappen"] if x["stap"] == "nacontrole"), {})
        check("bouw: nacontrole OK", nc.get("status") == "OK", json.dumps(nc.get("details", {}).get("per_pointer", {}))[:120])
        c, r = req("/api/jobs", dict(GROESBEEK, soort="bouw", out=naam))
        check("bouw: bestaande uitvoer geweigerd", c == 400, r.get("fout"))
        for ext in (".bin", ".cue"):
            p = os.path.join(ROOT, "work", "out", naam + ext)
            if os.path.exists(p):
                os.remove(p)
        for f in os.listdir(os.path.join(ROOT, "work", "ref")):
            if naam in f:
                os.remove(os.path.join(ROOT, "work", "ref", f))
    fout = [n for n, ok in uitslag if not ok]
    print(f"\n{len(uitslag) - len(fout)}/{len(uitslag)} geslaagd" + (f"; mislukt: {fout}" if fout else ""))
    sys.exit(1 if fout else 0)


if __name__ == "__main__":
    main()
