#!/usr/bin/env python3
"""Robuuste Overpass-client voor alle OSM-vergelijkingen (alleen stdlib).

  from overpass import query, bbox_ways, OverpassError, missing
  d = query('[out:json][timeout:60];way["highway"](50.5,8.4,50.6,8.6);out body geom;')

- Endpoints in volgorde (ENDPOINTS); per endpoint één herhaling, daarna het volgende.
- Snelheidsbegrenzing met een lock: binnen dit proces (threading.Lock) en tussen processen
  (fcntl-lock op work/osm/.ratelimit met het tijdstip van het laatste verzoek), minstens
  MIN_INTERVAL seconden tussen twee verzoeken.
- Antwoorden worden op schijf gecachet (work/osm/cache/<sha1 van de query>.json, of een eigen pad).
- **Nooit stil falen.** Een antwoord telt alleen als geldig als het JSON is met een lijst
  `elements` en zonder fout-`remark` (Overpass geeft bij time-out of geheugentekort HTTP 200 met
  een remark en een lege of halve lijst). Ongeldige antwoorden worden niet gecachet; lukt geen
  enkel endpoint, dan volgt OverpassError in plaats van een lege lijst.
- `missing()` telt elementen zonder OSM-velden (geometrie, tags, naam), zodat een aanroeper
  kan zien of een uitkomst echt op OSM-data rust.

Er gaat alleen de query naar buiten (bbox en tagfilters); geen kaartdata, geen persoonsgegevens.
"""
import fcntl, hashlib, json, os, sys, threading, time, urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "..", "work", "osm")
ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
USER_AGENT = "mk4-nav-research/0.2 (private map-format research; python-urllib; low volume, cached)"
MIN_INTERVAL = 2.0          # seconden tussen twee verzoeken (alle processen samen)
RETRY_WAIT = 10.0           # wachttijd voor de herhaling bij hetzelfde endpoint
TIMEOUT = 180

_lock = threading.Lock()


class OverpassError(RuntimeError):
    pass


def _throttle():
    """Wacht tot MIN_INTERVAL na het laatste verzoek van welk proces dan ook."""
    os.makedirs(CACHE, exist_ok=True)
    with open(os.path.join(CACHE, ".ratelimit"), "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        try:
            last = float(f.read().strip() or 0)
        except ValueError:
            last = 0.0
        wait = last + MIN_INTERVAL - time.time()
        if wait > 0:
            time.sleep(wait)
        f.seek(0); f.truncate(); f.write(f"{time.time():.3f}"); f.flush()
        fcntl.flock(f, fcntl.LOCK_UN)


def _valid(data):
    """Geeft (dict, None) of (None, reden)."""
    try:
        d = json.loads(data)
    except ValueError:
        # Overpass meldt fouten vaak als HTML met HTTP 200 ("OSM3S Response ... Error: ...")
        import re
        txt = re.sub(r"\s+", " ", re.sub(rb"<[^>]+>", b" ", data[:4000]).decode("utf-8", "replace"))
        m = re.search(r"Error\s*:\s*(.{0,160})", txt)
        return None, "geen JSON: " + (m.group(1).strip() if m else txt.strip()[:120])
    if not isinstance(d.get("elements"), list):
        return None, "geen 'elements' in het antwoord"
    rem = d.get("remark") or ""
    if rem and any(w in rem.lower() for w in ("error", "timed out", "timeout", "out of memory")):
        return None, f"remark: {rem[:160]}"
    return d, None


def query(q, cache=None, verbose=True):
    """Voer een Overpass-QL-query uit; geeft het JSON-antwoord (dict). Gebruikt de cache als die er is."""
    path = cache or os.path.join(CACHE, "cache", hashlib.sha1(q.encode()).hexdigest() + ".json")
    if os.path.exists(path):
        d, why = _valid(open(path, "rb").read())
        if d is not None:
            return d
        print(f"overpass: cache {path} ongeldig ({why}); opnieuw ophalen", file=sys.stderr)
    body = urllib.parse.urlencode({"data": q}).encode()
    fouten = []
    with _lock:
        for ep in ENDPOINTS:
            for poging in (1, 2):                      # één herhaling per endpoint
                if poging == 2:
                    time.sleep(RETRY_WAIT)
                _throttle()
                req = urllib.request.Request(ep, data=body, headers={"User-Agent": USER_AGENT})
                try:
                    data = urllib.request.urlopen(req, timeout=TIMEOUT).read()
                    d, why = _valid(data)
                except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as e:
                    d, why = None, str(e)
                if d is not None:
                    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
                    tmp = path + ".tmp"
                    open(tmp, "wb").write(data)
                    os.replace(tmp, path)
                    if verbose and (fouten or poging > 1):
                        print(f"overpass: gelukt via {ep} na {len(fouten)} fout(en)", file=sys.stderr)
                    return d
                fouten.append(f"{ep} poging {poging}: {why}")
                if verbose:
                    print(f"overpass: {fouten[-1]}", file=sys.stderr)
    raise OverpassError("geen enkel Overpass-endpoint gaf een geldig antwoord:\n  " + "\n  ".join(fouten))


def bbox_ways(w, s, e, n, filt='["highway"]', out="body geom", cache=None):
    """Alle wegen met filt in de bbox (lon/lat); geeft de lijst elements."""
    q = f"[out:json][timeout:90];way{filt}({s},{w},{n},{e});out {out};"
    return query(q, cache)["elements"]


def missing(elements, fields=("geometry", "tags", "name")):
    """Tel per veld hoeveel wegen het missen ('name' = tags.name). Geeft (aantal wegen, dict)."""
    ways = [x for x in elements if x.get("type") == "way"]
    out = {}
    for f in fields:
        if f == "name":
            out[f] = sum(1 for x in ways if not (x.get("tags") or {}).get("name"))
        else:
            out[f] = sum(1 for x in ways if not x.get(f))
    return len(ways), out


def check_complete(elements, need=("geometry", "tags"), what="OSM"):
    """Stop als het antwoord leeg is of wegen zonder verplichte velden bevat (stille fout)."""
    n, m = missing(elements, need)
    if n == 0:
        raise OverpassError(f"{what}: 0 wegen ontvangen; behandel dit als fout, niet als 'geen wegen'")
    bad = {k: v for k, v in m.items() if v}
    if bad:
        raise OverpassError(f"{what}: {n} wegen, maar velden ontbreken: {bad}")
    return n


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit("gebruik: overpass.py W S E N   (haalt highway-wegen op en toont de volledigheid)")
    els = bbox_ways(*map(float, sys.argv[1:5]))
    n, m = missing(els)
    print(f"{n} wegen; ontbrekend: {m}")
