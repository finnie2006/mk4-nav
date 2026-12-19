#!/usr/bin/env python3
"""Lokale webinterface voor tools/kaartbouw.py (alleen Python-stdlib).

  python3 webapp/server.py                 # http://127.0.0.1:8740 (alleen deze computer)
  python3 webapp/server.py --lan           # ook bereikbaar in het eigen netwerk (0.0.0.0)
  python3 webapp/server.py --poort 9000

De server rekent zelf niets zwaars: elke voorcheck/dry-run/bouw is een apart proces
(`tools/kaartbouw.py ... --job work/jobs/<id>`) dat naar work/jobs/<id>/log.jsonl logt en een rapport
(rapport.json + rapport.html) schrijft. Er draait hoogstens één job tegelijk.

Veiligheid:
- standaard alleen 127.0.0.1; met --lan op alle interfaces (zonder wachtwoord: alleen in een vertrouwd netwerk);
- POST-verzoeken moeten de kop `X-MK4: 1` hebben (een andere website in de browser kan die niet meesturen
  zonder CORS-preflight, en die beantwoordt deze server niet);
- bronbestanden worden alleen gelezen; uitvoer gaat altijd naar een nieuw bestand in work/out/;
- er gaat niets naar buiten behalve wat kaartbouw zelf doet (Overpass, alleen bbox + filter).
"""
import argparse, json, mimetypes, os, pickle, re, signal, subprocess, sys, threading, time, uuid
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
STATIC = os.path.join(ROOT, "webapp", "static")
WORK = os.path.join(ROOT, "work")
JOBS = os.path.join(WORK, "jobs")
UIT = os.path.join(WORK, "out")
TOOLS = os.path.join(ROOT, "tools")
sys.path.insert(0, TOOLS)

_lock = threading.Lock()
_proc = {}                      # job-id -> Popen
_tiles = None


def tegels():
    global _tiles
    if _tiles is None:
        pad = os.path.join(WORK, "tiles0.pkl")
        _tiles = pickle.load(open(pad, "rb")) if os.path.exists(pad) else []
    return _tiles


def iso_info(p):
    r = dict(pad=p, bestaat=os.path.isfile(p))
    if not r["bestaat"]:
        return r
    r["grootte"] = os.path.getsize(p)
    try:
        with open(p, "rb") as f:
            f.seek(16 * 2048)
            pvd = f.read(2048)
        r["iso"] = pvd[1:6] == b"CD001"
        if r["iso"]:
            r["volume_id"] = pvd[40:72].decode("ascii", "replace").strip()
    except OSError as e:
        r["fout"] = str(e)
    return r


def lijst_images():
    uit = []
    for d in (os.path.join(WORK, "img"), UIT):
        if os.path.isdir(d):
            for n in sorted(os.listdir(d)):
                p = os.path.join(d, n)
                if n.endswith((".bin", ".iso")) and os.path.isfile(p):
                    uit.append(dict(pad=os.path.relpath(p, ROOT), grootte=os.path.getsize(p)))
    return uit


def lijst_osm():
    d = os.path.join(WORK, "osm")
    uit = []
    for wortel, _, bestanden in os.walk(d):
        for n in sorted(bestanden):
            if n.endswith((".osm", ".pbf")) or (n.endswith(".json") and "overpass" in n):
                uit.append(os.path.relpath(os.path.join(wortel, n), ROOT))
    return uit


def pad_abs(p):
    p = os.path.expanduser(p.strip())
    return p if os.path.isabs(p) else os.path.join(ROOT, p)


def job_status(jid):
    d = os.path.join(JOBS, jid)
    if not os.path.isdir(d):
        return None
    params = json.load(open(os.path.join(d, "params.json")))
    p = _proc.get(jid)
    bezig = p is not None and p.poll() is None
    rap = os.path.join(d, "rapport.json")
    status = "bezig" if bezig else "klaar"
    rapport = None
    if not bezig and os.path.exists(rap):
        rapport = json.load(open(rap))
        status = rapport.get("status", "klaar")
    elif not bezig:
        status = "afgebroken"
    return dict(id=jid, soort=params["soort"], params=params, status=status, bezig=bezig,
                start=params.get("start"), rapport=rapport)


def lees_log(jid, vanaf):
    pad = os.path.join(JOBS, jid, "log.jsonl")
    if not os.path.exists(pad):
        return [], vanaf
    regels = open(pad, encoding="utf-8").read().splitlines()
    uit = []
    for r in regels[vanaf:]:
        try:
            uit.append(json.loads(r))
        except ValueError:
            break                                   # half geschreven regel: volgende keer
    return uit, vanaf + len(uit)


NAAM = re.compile(r"^[A-Za-z0-9_.-]{1,60}$")


def start_job(q):
    soort = q.get("soort")
    if soort not in ("voorcheck", "dryrun", "bouw"):
        raise ValueError("soort moet voorcheck, dryrun of bouw zijn")
    with _lock:
        for jid, p in _proc.items():
            if p.poll() is None:
                raise RuntimeError(f"er loopt al een job ({jid}); wacht tot die klaar is of stop hem")
        src = pad_abs(q.get("src") or "")
        if not os.path.isfile(src):
            raise ValueError(f"bronbestand niet gevonden: {q.get('src')}")
        args = [sys.executable, os.path.join(TOOLS, "kaartbouw.py"), soort, "--src", src, "--stil"]
        if q.get("firmware"):
            fw = pad_abs(q["firmware"])
            if not os.path.isfile(fw):
                raise ValueError(f"firmware niet gevonden: {q['firmware']}")
            args += ["--firmware", fw]
        if soort != "voorcheck":
            naam = q.get("naam") or "gebied"
            if not NAAM.match(naam):
                raise ValueError("gebiedsnaam: alleen letters, cijfers, _ . - (max. 60)")
            args += ["--naam", naam]
            if q.get("polygoon"):
                pts = q["polygoon"]
                if len(pts) < 3:
                    raise ValueError("een vlak heeft minstens 3 punten")
                args += ["--polygoon", ";".join(f"{float(x):.7f},{float(y):.7f}" for x, y in pts)]
            elif q.get("bbox"):
                b = [float(x) for x in q["bbox"]]
                if not (b[0] < b[2] and b[1] < b[3]) or (b[2] - b[0]) * (b[3] - b[1]) > 0.25:
                    raise ValueError("bbox ongeldig of groter dan 0,25 graad² (kies een kleiner gebied)")
                args += ["--bbox"] + [f"{x:.7f}" for x in b]
            if q.get("tegels"):
                t = [x.strip().lower().removeprefix("0x") for x in re.split(r"[ ,;]+", q["tegels"]) if x.strip()]
                if not all(re.fullmatch(r"[0-9a-f]{1,8}", x) for x in t):
                    raise ValueError("tegel-ID's: hexadecimaal, gescheiden door komma's")
                args += ["--tegels", ",".join(t)]
            if not (q.get("bbox") or q.get("polygoon") or q.get("tegels")):
                raise ValueError("kies een gebied: rechthoek, vlak of tegel-ID's")
            if q.get("osm") and q["osm"] != "overpass":
                osm = pad_abs(q["osm"])
                if not os.path.isfile(osm):
                    raise ValueError(f"OSM-bestand niet gevonden: {q['osm']}")
                args += ["--osm", osm]
            lagen = [x for x in q.get("lagen", ["wegen", "namen"]) if x in ("wegen", "namen", "huisnummers")]
            args += ["--lagen", ",".join(lagen) or "wegen"]
            if q.get("service"):
                args.append("--service")
            if q.get("snap"):
                sn = float(q["snap"])
                if not 0 < sn <= 100:
                    raise ValueError("aansluitafstand: 1 tot 100 m")
                args += ["--snap", f"{sn:g}"]
            if q.get("comp"):
                if not re.fullmatch(r"[0-9]+(,[0-9]+)*", q["comp"].replace(" ", "")):
                    raise ValueError("componenten: nummers gescheiden door komma's")
                args += ["--comp", q["comp"].replace(" ", "")]
        if soort == "bouw":
            out = q.get("out") or ""
            if not NAAM.match(out):
                raise ValueError("uitvoernaam: alleen letters, cijfers, _ . - (max. 60)")
            pout = os.path.join(UIT, out if out.endswith((".bin", ".iso")) else out + ".bin")
            if os.path.exists(pout):
                raise ValueError(f"work/out/{os.path.basename(pout)} bestaat al; kies een andere naam")
            if os.path.realpath(pout) == os.path.realpath(src):
                raise ValueError("uitvoer mag niet de bron zijn")
            args += ["--out", out]
        jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        d = os.path.join(JOBS, jid)
        os.makedirs(d)
        args += ["--job", d]
        json.dump(dict(q, soort=soort, start=time.strftime("%Y-%m-%d %H:%M:%S"), argv=args[1:]),
                  open(os.path.join(d, "params.json"), "w"), indent=1, ensure_ascii=False)
        f = open(os.path.join(d, "proces.log"), "w")
        _proc[jid] = subprocess.Popen(args, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, start_new_session=True)
        return jid


class H(BaseHTTPRequestHandler):
    server_version = "mk4-kaartbouw/1"

    def log_message(self, fmt, *a):
        if "/api/jobs/" not in (a[0] if a else ""):
            sys.stderr.write("%s %s\n" % (self.address_string(), fmt % a))

    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def _bestand(self, pad, download=False):
        if not os.path.isfile(pad):
            return self._json(dict(fout="niet gevonden"), 404)
        grootte = os.path.getsize(pad)
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(pad)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(grootte))
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{os.path.basename(pad)}"')
        self.end_headers()
        with open(pad, "rb") as f:
            while True:
                b = f.read(1 << 20)
                if not b:
                    break
                try:
                    self.wfile.write(b)
                except (BrokenPipeError, ConnectionResetError):
                    return

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[-1] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == "/api/info":
                fw = os.path.join(WORK, "fw", "NAV_SW(v32).iso")
                import cpr
                return self._json(dict(images=lijst_images(), osm=lijst_osm(),
                                       standaard_src="work/img/origineel.iso" if os.path.exists(os.path.join(WORK, "img", "origineel.iso")) else cpr.IMG,
                                       standaard_firmware=os.path.relpath(fw, ROOT) if os.path.exists(fw) else "",
                                       lagen=dict(wegen=True, namen=True, huisnummers=False),
                                       klassen=dict(A="aanbouw aan 1 knoop", B="tussen bestaande knopen", D="los (alleen tekenen)",
                                                    C="splitsen van een segment: nog niet ondersteund",
                                                    E="over een tegelgrens: nog niet ondersteund")))
            if u.path == "/api/pad":
                return self._json(iso_info(pad_abs(q.get("p", ""))))
            if u.path == "/api/tegels":
                w, s, e, n = [float(x) for x in q["bbox"].split(",")]
                gx0, gx1, gy0, gy1 = (w + 30) / 180e-9, (e + 30) / 180e-9, s / 180e-9, n / 180e-9
                T = [t for t in tegels() if t[3] < gx1 and t[5] > gx0 and t[4] < gy1 and t[6] > gy0]
                T = [t for t in T if (t[5] - t[3]) * 180e-9 < 0.2][:3000]       # alleen straatniveau
                return self._json([dict(blok=f"{t[0]:x}", bbox=[t[3] * 180e-9 - 30, t[4] * 180e-9, t[5] * 180e-9 - 30, t[6] * 180e-9])
                                   for t in T])
            if u.path == "/api/jobs":
                ids = sorted(os.listdir(JOBS), reverse=True)[:30] if os.path.isdir(JOBS) else []
                lijst = []
                for j in ids:
                    st = job_status(j)
                    if st:
                        st.pop("rapport", None)
                        lijst.append(st)
                return self._json(lijst)
            m = re.fullmatch(r"/api/jobs/([0-9A-Za-z-]+)(/rapport\.html|/diff\.json)?", u.path)
            if m:
                jid = m.group(1)
                if m.group(2):
                    return self._bestand(os.path.join(JOBS, jid, m.group(2).lstrip("/")))
                st = job_status(jid)
                if not st:
                    return self._json(dict(fout="onbekende job"), 404)
                st["log"], st["volgende"] = lees_log(jid, int(q.get("vanaf", 0)))
                return self._json(st)
            if u.path == "/api/download":
                naam = os.path.basename(q.get("bestand", ""))
                return self._bestand(os.path.join(UIT, naam), download=True)
            # statische bestanden
            p = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
            pad = os.path.realpath(os.path.join(STATIC, p))
            if not pad.startswith(os.path.realpath(STATIC) + os.sep):
                return self._json(dict(fout="verboden"), 403)
            return self._bestand(pad)
        except Exception as e:
            return self._json(dict(fout=f"{type(e).__name__}: {e}"), 400)

    def do_POST(self):
        if self.headers.get("X-MK4") != "1":
            return self._json(dict(fout="kop X-MK4 ontbreekt"), 403)
        u = urlparse(self.path)
        try:
            n = int(self.headers.get("Content-Length", 0))
            q = json.loads(self.rfile.read(n) or b"{}") if n else {}
            if u.path == "/api/jobs":
                return self._json(dict(id=start_job(q)))
            m = re.fullmatch(r"/api/jobs/([0-9A-Za-z-]+)/stop", u.path)
            if m:
                p = _proc.get(m.group(1))
                if p and p.poll() is None:
                    os.killpg(p.pid, signal.SIGTERM)
                    return self._json(dict(gestopt=True))
                return self._json(dict(gestopt=False))
            return self._json(dict(fout="onbekend"), 404)
        except (ValueError, RuntimeError) as e:
            return self._json(dict(fout=str(e)), 409 if isinstance(e, RuntimeError) else 400)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--poort", type=int, default=8740)
    ap.add_argument("--lan", action="store_true", help="luister op alle interfaces (eigen netwerk)")
    a = ap.parse_args()
    os.makedirs(JOBS, exist_ok=True)
    os.makedirs(UIT, exist_ok=True)
    host = "0.0.0.0" if a.lan else "127.0.0.1"
    try:
        srv = ThreadingHTTPServer((host, a.poort), H)
    except OSError as e:
        sys.exit(f"poort {a.poort} is niet beschikbaar ({e.strerror}); kies een andere met --poort")
    print(f"mk4-kaartbouw: http://{'<dit-ip>' if a.lan else '127.0.0.1'}:{a.poort}/  (Ctrl+C om te stoppen)", flush=True)
    if a.lan:
        print("let op: --lan zonder wachtwoord; alleen in een vertrouwd netwerk gebruiken", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
