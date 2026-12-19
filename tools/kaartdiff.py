#!/usr/bin/env python3
"""Verschil vóór/na tussen wegtegels en pagina's (voor ontwikkeling).

In de pipeline (tools/kaartbouw.py) wordt na het inpakken work/jobs/<id>/diff.json geschreven met:
- per bijgewerkte tegel alle segmenten als GeoJSON-features met status nieuw / weg / gewijzigd / zelfde
  (vergelijking op geometrie, want S4-offsets verschuiven bij het herbouwen), plus sectietellingen;
- per gewijzigde pagina: type, compressie en grootte vóór/na, aantal gewijzigde bytes (uitgepakt).

Los, tussen twee images (bijv. origineel en een gebouwd image):
  python3 tools/kaartdiff.py work/img/origineel.iso work/out/parklaan_2026.bin --tegels 5822da --json /tmp/d.json

De uitvoer bevat HERE-gegevens (coördinaten, straatnamen): alleen lokaal bewaren (work/), nooit in git.
"""
import argparse, collections, json, os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

TYPEN = {0x00: "wegtegel", 0x04: "huisnummers", 0x0c: "stad", 0x0e: "stadslijst (namen)", 0x0f: "naamindex",
         0x10: "straatverwijzingen", 0x17: "TMC", 0x19: "verbindingen"}
SECTIES = {2: "S2 straten", 3: "S3 klassegroepen", 4: "S4 segmenten", 5: "P5 knopen", 6: "P6 randknopen", 7: "P7 vertices"}


def _lonlat(t, q):
    return [round((t.x0 + 64 * q[0]) * 180e-9 - 30, 7), round((t.y0 + 64 * q[1]) * 180e-9, 7)]


def _segmenten(t):
    """sleutel (geometrie in globale eenheden, richtingloos) -> lijst segmentgegevens."""
    uit = collections.defaultdict(list)
    for s in t.segs():
        pts = t.shape(s)
        g = tuple((t.x0 + 64 * x, t.y0 + 64 * y) for x, y in pts)
        key = min(g, g[::-1])
        uit[key].append(dict(off=s, cls=t.cls(s), naam=t.name(s), pts=pts,
                             lengte=round(t.length(pts)), rec=bytes(t.u[s + 0x0a:s + 0x0c]) + bytes(t.u[s + 0x10:s + 0x12])))
    return uit


def tegel_diff(t_oud, t_nieuw, blk, zelfde=True):
    """Segmentverschil tussen twee versies van een tegel. Geeft dict(tellingen, secties, features)."""
    A, B = _segmenten(t_oud), _segmenten(t_nieuw)
    feats, tel = [], collections.Counter()
    def feat(t, sg, status, extra=None):
        p = dict(status=status, tegel=f"{blk:#x}", off=f"{sg['off']:#x}", klasse=sg["cls"], naam=sg["naam"], lengte_m=sg["lengte"])
        if extra:
            p.update(extra)
        tel[status] += 1
        feats.append(dict(type="Feature", properties=p,
                          geometry=dict(type="LineString", coordinates=[_lonlat(t, q) for q in sg["pts"]])))
    for key in set(A) | set(B):
        a, b = A.get(key, []), B.get(key, [])
        for i in range(max(len(a), len(b))):
            if i >= len(a):
                feat(t_nieuw, b[i], "nieuw")
            elif i >= len(b):
                feat(t_oud, a[i], "weg")
            elif (a[i]["cls"], a[i]["naam"], a[i]["rec"]) != (b[i]["cls"], b[i]["naam"], b[i]["rec"]):
                feat(t_nieuw, b[i], "gewijzigd", dict(was=dict(klasse=a[i]["cls"], naam=a[i]["naam"], off=f"{a[i]['off']:#x}")))
            elif zelfde:
                feat(t_nieuw, b[i], "zelfde", dict(was_off=f"{a[i]['off']:#x}"))
            else:
                tel["zelfde"] += 1
    secties = {naam: dict(voor=t_oud.tab[k][1], na=t_nieuw.tab[k][1]) for k, naam in SECTIES.items()}
    namen_oud = {sg["naam"] for v in A.values() for sg in v}
    namen_nieuw = {sg["naam"] for v in B.values() for sg in v}
    return dict(tegel=f"{blk:#x}", tellingen=dict(tel), secties=secties,
                bytes_uitgepakt=dict(voor=len(t_oud.u), na=len(t_nieuw.u)),
                namen_nieuw=sorted(n for n in namen_nieuw - namen_oud if n),
                namen_weg=sorted(n for n in namen_oud - namen_nieuw if n), features=feats)


def _comp(cf):
    return "zlib" if cf >> 8 == 2 else "0x01" if cf >> 8 == 1 else "ruw"


def pagina_diff(idx, b, u_oud, u_nieuw, cf_nieuw, len_nieuw, reden=""):
    ty, cf_oud, n_oud = idx[b][1], idx[b][2], idx[b][3]
    m = min(len(u_oud), len(u_nieuw))
    anders = sum(1 for i in range(m) if u_oud[i] != u_nieuw[i]) + abs(len(u_oud) - len(u_nieuw))
    eerste = next((i for i in range(m) if u_oud[i] != u_nieuw[i]), m if len(u_oud) != len(u_nieuw) else None)
    return dict(blok=f"{b:#x}", type=f"{ty:#04x}", soort=TYPEN.get(ty, "?"), reden=reden,
                compressie=dict(voor=_comp(cf_oud), na=_comp(cf_nieuw)), blokken=n_oud,
                ingepakt=dict(voor=None, na=len_nieuw), uitgepakt=dict(voor=len(u_oud), na=len(u_nieuw)),
                bytes_anders=anders, eerste_verschil=None if eerste is None else f"{eerste:#x}")


def uit_plan(P, pad):
    """diff.json voor een plan uit kaartbouw.plannen (na het inpakken)."""
    import tile0edit as T, tile0ins as TI
    V, staat, idx, c = P.V, P.staat, P.idx, P.c
    tegels = []
    for blk, t_oud, *_ in P.klaar:
        u = V.gewijzigd[blk][2] if blk in V.gewijzigd else bytes(staat.pages[blk]["u"])
        tegels.append(tegel_diff(t_oud, T.Tile(u), blk))
    reden = {}
    for blk, *_ in P.klaar:
        reden[blk] = "herbouwde wegtegel"
    for n in P.namen:
        for b in n.get("paginas", []):
            reden.setdefault(int(b, 16), f"naam '{n['naam']}'")
    paginas = []
    for b, (raw, cf, u_nieuw) in sorted(V.gewijzigd.items()):
        oud_raw, u_oud, _ = TI.unpack_page(c, idx, b)
        d = pagina_diff(idx, b, u_oud, u_nieuw, cf, len(raw), reden.get(b, "verwijzing bijgewerkt"))
        d["ingepakt"]["voor"] = len(oud_raw)
        paginas.append(d)
    verhuisd = [dict(van=f"{ob:#x}", naar=f"{nb:#x}", type=f"{ty:#04x}", blokken=len(raw) // 512)
                for nb, (ob, raw, cf, ty) in V.nieuw.items()]
    for nb, (ob, raw, cf, ty) in V.nieuw.items():
        if ob in {b for b, *_ in P.klaar}:
            for td in tegels:
                if td["tegel"] == f"{ob:#x}":
                    td["nieuw_blok"] = f"{nb:#x}"
    d = dict(tegels=tegels, paginas=paginas, verhuisd=verhuisd)
    if pad:
        os.makedirs(os.path.dirname(pad), exist_ok=True)
        json.dump(d, open(pad, "w"), ensure_ascii=False)
    return d


def vergelijk_images(oud, nieuw, tegels, paginas=()):
    """Tegel- en paginaverschil tussen twee images (tegels: oude bloknummers; verhuisde worden gevolgd)."""
    import tile0edit as T, tile0ins as TI
    from cpr import CPR
    from walk import index_voor, verhuiskaart
    ca, cb = CPR(oud), CPR(nieuw)
    ia, ib = {r[0]: r for r in index_voor(oud)}, {r[0]: r for r in index_voor(nieuw)}
    kaart = verhuiskaart(nieuw)
    uit = dict(tegels=[], paginas=[])
    for blk in tegels:
        nb = kaart.get(blk, blk)
        td = tegel_diff(T.tile_of(ca, ia, blk), T.tile_of(cb, ib, nb), blk)
        if nb != blk:
            td["nieuw_blok"] = f"{nb:#x}"
        uit["tegels"].append(td)
    for b in paginas:
        ra, ua, _ = TI.unpack_page(ca, ia, b)
        rb, ub, _ = TI.unpack_page(cb, ib, kaart.get(b, b))
        d = pagina_diff(ia, b, ua, ub, ib[kaart.get(b, b)][2], len(rb))
        d["ingepakt"]["voor"] = len(ra)
        uit["paginas"].append(d)
    return uit


def samenvatting(d):
    regels = []
    for t in d["tegels"]:
        regels.append(f"tegel {t['tegel']}{' -> ' + t['nieuw_blok'] if t.get('nieuw_blok') else ''}: {t['tellingen']}; "
                      f"uitgepakt {t['bytes_uitgepakt']['voor']} -> {t['bytes_uitgepakt']['na']} B")
        regels.append("  " + ", ".join(f"{k} {v['voor']}->{v['na']}" for k, v in t["secties"].items() if v["voor"] != v["na"]))
        if t["namen_nieuw"]:
            regels.append(f"  nieuwe namen: {', '.join(t['namen_nieuw'])}")
        for f in t["features"]:
            p = f["properties"]
            if p["status"] != "zelfde":
                regels.append(f"  {p['status']:<9} {p['off']:>7} klasse {p['klasse']} {p['lengte_m']:>5} m  {p['naam'] or '-'}"
                              + (f"  (was klasse {p['was']['klasse']}, {p['was']['naam']})" if p.get("was") else ""))
    for p in d["paginas"]:
        regels.append(f"pagina {p['blok']} {p['type']} {p['soort']:<20} {p['compressie']['voor']}->{p['compressie']['na']} "
                      f"{p['blokken']} blokken, uitgepakt {p['uitgepakt']['voor']}->"
                      f"{p['uitgepakt']['na']} B, {p['bytes_anders']} bytes anders (eerste {p['eerste_verschil']}) {p['reden']}")
    return "\n".join(regels)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("oud")
    ap.add_argument("nieuw")
    ap.add_argument("--tegels", required=True, help="bloknummers (hex, komma) in het oude image")
    ap.add_argument("--paginas", default="", help="extra pagina's (hex, komma) om te vergelijken")
    ap.add_argument("--json", help="volledige diff (met GeoJSON) naar dit bestand")
    a = ap.parse_args()
    d = vergelijk_images(a.oud, a.nieuw, [int(x, 16) for x in a.tegels.split(",")],
                         [int(x, 16) for x in a.paginas.split(",") if x])
    print(samenvatting(d))
    if a.json:
        json.dump(d, open(a.json, "w"), ensure_ascii=False)


if __name__ == "__main__":
    main()
