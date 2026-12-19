#!/usr/bin/env python3
"""Test D: een straat(stuk) uit OSM-geometrie als nieuw segment + nieuwe knoop in een wegtegel zetten.

  python3 tools/osminject.py --blk 599d56 --way 692948577 --knoop 5ab4 --out work/img/test_d.bin [--dry]

Wat het doet (zie notes/FORMAT.md, "Test D"):
1. Haalt de OSM-way via tools/overpass.py (cache work/osm/<blk>_osmbody.json) en zet de geometrie om
   naar lokale tegeleenheden. Het einde van de way dat het dichtst bij --knoop ligt (een bestaande
   lokale knoop, max. 40 m) wordt aan die knoop gekoppeld; het andere einde wordt een nieuwe knoop.
2. Bouwt één nieuw S4-record naar het voorbeeld van een segment aan die knoop (zelfde straatrecord
   = naam, klasse, vorm), met lengte, peilingen, snelheid (OSM maxspeed) en rijrichting (OSM oneway)
   uit de OSM-geometrie, zonder huisnummers (+0x1d bit 0 = 0) en met lege bereiken in S10/S11/S12/S13.
   Het segment komt aan het eind van zijn klassegroep (S3), de nieuwe knoop op zijn (x, y)-plek in de
   P5-groep, de vertices aan het eind van het vertexbereik van die groep. Beginknoop = laagste (x, y).
3. Herbouwt de tegel met tools/tile0lay.py (alle interne pointers omgerekend), legt de cycli rond de
   twee knopen opnieuw (met de klok mee) en zet de graadcategorie van de oude knoop bij (N: 1 -> 5).
4. Werkt alles buiten de tegel bij dat een verschoven S4- of S6-offset bevat (tools/xref0.py):
   0x04 (huisnummerrecord invoegen, aantal +1), 0x0e-runs, 0x10, P6-twins in buurtegels
   (zlib: opnieuw inpakken; 0x01: de 16-bit twin-offset op zijn bitpositie in de stroom overschrijven).
5. Valideert vóór en ná het schrijven: secties, pointers, monotone dekkingen, R1/R2/R4/cycli,
   graafgelijkheid van alle oude segmenten, twins heen en terug, 0x04-aantal, 0x0e/0x10 wijzen nog
   naar dezelfde straten, zlib-opvulling en de staart (stopbit/nullen) van een gepatchte 0x01-stroom.
Het bronimage wordt niet gewijzigd; het resultaat (met HERE-data) blijft in work/.
"""
import argparse, collections, json, math, os, struct, sys, zlib
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cpr
from cpr import CPR
from walk import load as load_idx, index_voor
import tile0edit as T
import tile0lay as Lm
import patchimg, dec01

SPEED = {5: 2, 10: 2, 20: 5, 30: 5, 50: 11, 60: 16, 70: 18, 80: 22, 100: 26, 120: 29, 130: 31}


def die(msg):
    sys.exit("STOP: " + msg)


def h(u, o): return struct.unpack_from(">H", u, o)[0]


def unpack_page(c, idx, b):
    _, ty, comp, n = idx[b]
    raw = c.read(b * 512, n * 512)
    if comp >> 8 == 2:
        return raw, raw[:8] + zlib.decompress(raw[8:]), None
    if comp >> 8 == 1:
        u, info = dec01.decode(raw)
        return raw, bytes(u), info
    return raw, raw, None


def osm_way(blk, t, wid):
    from overpass import bbox_ways, check_complete
    x0, y0, x1, y1 = t.p.bbox
    els = bbox_ways(x0 * 180e-9 - 30, y0 * 180e-9, x1 * 180e-9 - 30, y1 * 180e-9,
                    cache=os.path.join(HERE, "..", "work", "osm", f"{blk:x}_osmbody.json"))
    check_complete(els, what=f"Overpass voor {blk:#x}")
    w = next((e for e in els if e.get("id") == wid), None)
    if w is None:
        die(f"OSM-way {wid} niet in het antwoord voor {blk:#x}")
    for f in ("geometry", "tags", "nodes"):
        if not w.get(f):
            die(f"OSM-way {wid} mist het veld {f!r} (onvolledig Overpass-antwoord?)")
    if not w["tags"].get("name"):
        print(f"WAARSCHUWING: OSM-way {wid} heeft geen naam", file=sys.stderr)
    return w


def segrec_fields(u, s):
    """Niet-pointervelden van een S4-record (voor de graafvergelijking)."""
    r = bytearray(u[s:s + 32])
    for f in (0, 2, 4, 6, 8, 0x12, 0x14, 0x16, 0x1e):
        r[f:f + 2] = b"\0\0"
    return bytes(r)


def plan(t, w, node, lay, sjabloon=None):
    """Bouw de invoegingen. Geeft dict met alles wat de herbouw en de controle nodig hebben."""
    if not t.is5(node):
        die(f"knoop {node:#x} is geen lokale P5-knoop")
    lim_x = t.p.size // 64
    lim_y = (t.p.bbox[3] - t.p.bbox[1]) // 64
    P = []
    for g in w["geometry"]:
        q = (round(((g["lon"] + 30) / 180e-9 - t.x0) / 64), round((g["lat"] / 180e-9 - t.y0) / 64))
        if not P or q != P[-1]:
            P.append(q)
    A = t.xy(node)
    if t.dist(A, P[-1]) < t.dist(A, P[0]):
        P = P[::-1]
    # begin bij het OSM-punt dat het dichtst bij de knoop ligt; de punten ervoor overlappen het
    # bestaande HERE-stuk (OSM en HERE leggen de straatgrens anders). Binnen 5 m vervangt de knoop dat punt.
    j = min(range(len(P)), key=lambda i: t.dist(A, P[i]))
    gap = t.dist(A, P[j])
    if gap > 40:
        die(f"geen OSM-punt binnen 40 m van knoop {node:#x} (dichtstbij {gap:.0f} m)")
    P = P[j + 1:] if gap < 5 else P[j:]
    if len(P) < 1:
        die("OSM-way te kort")
    E = P[-1]
    verts = P[:-1]
    for x, y in P:
        if not (0 < x < lim_x and 0 < y < lim_y):
            die(f"OSM-punt ({x}, {y}) ligt niet strikt binnen de tegel; randknopen (P6) worden niet ondersteund")
    alle = {t.xy(o) for o in range(t.p5, t.p5 + 8 * t.n5, 8)} | {t.xy(o) for o in range(t.p6, t.p6 + 16 * t.n6, 16)}
    if E in alle:
        die(f"de nieuwe eindknoop {E} valt samen met een bestaande knoop")
    bn = t.by_node()
    at = bn[node]
    if not at:
        die(f"knoop {node:#x} heeft geen segmenten")
    tpl = at[0][0]
    for s, _ in at:                                    # liefst een segment met dezelfde naam
        if (t.name(s) or "").lower() == (w["tags"].get("name") or "").lower().replace("-", " ").replace("ß", "ss"):
            tpl = s
    if sjabloon is not None:                           # expliciet voorbeeldsegment (bijv. een servicepad)
        if not t.p4 <= sjabloon < t.p4 + 32 * t.n4 or (sjabloon - t.p4) % 32:
            die(f"{sjabloon:#x} is geen S4-record")
        tpl = sjabloon
    g = t.cls(tpl)
    fl_a = t.h(node + 6)
    lo_cls = min(t.cls(s) for s, _ in at)
    if g < lo_cls:
        die("nieuw segment zou de niveaugroep van de knoop veranderen; niet ondersteund")
    # oriëntatie (R1): begin = laagste (x, y)
    fwd = A < E
    shape = [A] + verts + [E]
    if not fwd:
        shape = shape[::-1]
    # S4-record vanuit het voorbeeld
    rec = bytearray(t.u[tpl:tpl + 32])
    tags = w["tags"]
    try:
        ms = int(str(tags.get("maxspeed", "")).split()[0])
        rec[0x0a] = (rec[0x0a] & 0x80) | SPEED[min(SPEED, key=lambda v: abs(v - ms))]
    except (ValueError, IndexError):
        pass
    ow = tags.get("oneway", "no")
    rich = 0 if ow not in ("yes", "1", "true", "-1") else (1 if (ow != "-1") == fwd else 2)
    rec[0x0b] = (rec[0x0b] & 0xcf) | (rich << 4)
    k = T.seg_ratio(t)
    rec[0x0c:0x0e] = struct.pack(">H", max(1, round(t.length(shape) * k)))
    rec[0x0e] = round(t.bearing(shape)) % 256
    rec[0x0f] = round(t.bearing(shape[::-1])) % 256
    rec[0x18] = rec[0x19] = 0
    rec[0x1d] &= 0xfe                                  # geen huisnummers
    # posities
    G = t.groups()
    s_end = G[g][2]                                    # eerste record na groep g (of sentinel)
    i4 = (s_end - t.p4) // 32
    i7 = (t.h(s_end + 4) - t.p7) // 6
    n0, n1 = G[g][3], G[g][4]
    i5 = next((o for o in range(n0, n1, 8) if t.xy(o) > E), n1)
    i5 = (i5 - t.p5) // 8
    node_rec = bytearray(struct.pack(">HHHH", E[0], E[1], 0, 0xd100))      # niveau 3, bit 12, N = 1
    vrecs = [struct.pack(">HHH", x, y, 0) for x, y in (verts if fwd else verts[::-1])]
    ins = {4: [(i4, bytes(rec), g)], 5: [(i5, bytes(node_rec), g)], 7: [(i7, v, g) for v in vrecs]}
    return dict(ins=ins, node=node, fwd=fwd, tpl=tpl, g=g, i4=i4, i5=i5, i7=i7, E=E, A=A, verts=verts,
                shape=shape, gap=gap, fl_a=fl_a, deg_a=len(at), s_end=s_end)


def build(t, lay, P):
    u2, m, newpos = lay.rebuild(P["ins"])
    if lay.ongemapt:
        print(f"let op: {len(lay.ongemapt)} veld(en) zonder geldige pointerwaarde ongemoeid gelaten", file=sys.stderr)
    s = newpos[4][0]
    e_off = newpos[5][0]
    a_off = m(5, P["node"])
    start, end = (a_off, e_off) if P["fwd"] else (e_off, a_off)
    struct.pack_into(">HH", u2, s, start, end)
    struct.pack_into(">H", u2, s + 4, newpos[7][0] if newpos[7] else h(u2, s + 32 + 4))
    for f in (0x12, 0x14, 0x16, 0x1e):                # lege bereiken
        struct.pack_into(">H", u2, s + f, h(u2, s + 32 + f))
    struct.pack_into(">H", u2, e_off + 4, s)
    # graadcategorie van de oude knoop (bits 8..11): 1 -> 5 bij graad 2, anders 0 (OpenCarin §6.7)
    fl = h(u2, a_off + 6)
    deg = P["deg_a"] + 1
    nn = 5 if deg == 2 else 0 if deg >= 3 else 1
    if ((fl >> 8) & 0xf) in (0, 1, 5):
        struct.pack_into(">H", u2, a_off + 6, (fl & ~0x0f00) | (nn << 8))
    t2 = T.Tile(bytes(u2))
    T.relink(t2, [a_off, e_off])
    return bytes(t2.u), m, newpos, s, a_off, e_off


def validate_tile(t, t2, lay, u2, m, ptr, s_new):
    """Interne validatie: geeft lijst fouten (leeg = goed) en een verslag."""
    err, rep = [], {}
    st, e2 = Lm.Lay(u2, ptr).check()
    err += e2
    rep["pointers"] = st.get("ptr_ok", 0)
    voor, _ = T.check(t)
    na, bad = T.check(T.Tile(u2))
    for k in sorted(set(voor) | set(na)):
        if k.endswith("fout") and not k.startswith("R1yx") and na.get(k, 0) > voor.get(k, 0):
            err.append(f"regel {k}: {voor.get(k, 0)} -> {na.get(k)}")
    rep["regels"] = {k: na[k] for k in ("R1_ok", "R2_ok", "R4_ok", "R3_P5_klok_ok", "R3_P5_leden_ok") if k in na}
    # graafgelijkheid: elk oud segment heeft dezelfde vorm, naam en velden
    t2t = T.Tile(u2)
    diff = 0
    for i in range(t.n4):
        so = t.p4 + 32 * i
        sn = m(4, so)
        if t.shape(so) != t2t.shape(sn) or t.name(so) != t2t.name(sn):
            diff += 1
        elif segrec_fields(t.u, so) != segrec_fields(u2, sn):
            diff += 1
    if diff:
        err.append(f"{diff} oude segmenten veranderd")
    rep["oude_segmenten_gelijk"] = t.n4 - diff
    return err, rep


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--blk", required=True)
    ap.add_argument("--way", type=int, required=True)
    ap.add_argument("--knoop", required=True, help="offset van de bestaande P5-knoop (hex)")
    ap.add_argument("--src", default=cpr.IMG)
    ap.add_argument("--out")
    ap.add_argument("--xref", help="JSON van tools/xref0.py (anders work/ref/xref_<blk>*.json)")
    ap.add_argument("--sjabloon", help="S4-offset (hex) van het voorbeeldsegment; standaard een segment aan --knoop")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    blk, node = int(a.blk, 16), int(a.knoop, 16)
    c, idx = CPR(a.src), {r[0]: r for r in index_voor(a.src)}
    ptr = Lm.own_ptr(idx, blk)
    t = T.tile_of(c, idx, blk)
    lay = Lm.Lay(bytes(t.u), ptr)
    st, e0 = lay.check()
    if e0:
        die(f"de brontegel haalt de validatie zelf niet: {e0[:3]}")
    w = osm_way(blk, t, a.way)
    P = plan(t, w, node, lay, int(a.sjabloon, 16) if a.sjabloon else None)
    print(f"OSM-way {a.way} {w['tags'].get('name')!r}: {len(P['verts'])} vertices, nieuwe knoop {P['E']}, "
          f"dichtstbijzijnde OSM-punt {P['gap']:.1f} m van knoop {node:#x}, voorbeeldsegment {P['tpl']:#x} (klasse {P['g']}), "
          f"{'mee' if P['fwd'] else 'tegen'} de OSM-richting")
    u2, m, newpos, s_new, a_off, e_off = build(t, lay, P)
    t2 = T.Tile(u2)
    print(f"nieuw segment op {s_new:#x}: {t2.u[s_new:s_new + 32].hex(' ', 2)}")
    print(f"  lengte {t2.h(s_new + 0x0c)} m, peilingen {t2.u[s_new + 0x0e]}/{t2.u[s_new + 0x0f]}, "
          f"knopen {t2.h(s_new):#x} -> {t2.h(s_new + 2):#x}, tegel {len(t.u)} -> {len(u2)} bytes")
    err, rep = validate_tile(t, t2, lay, u2, m, ptr, s_new)
    print("tegel:", rep)
    if err:
        die("interne validatie: " + "; ".join(err[:8]))

    # ---- buiten de tegel
    xr = []
    kand = [os.path.join(HERE, "..", "work", "ref", f"xref_{blk:x}{x}.json") for x in ("", "_0e")]
    bestanden = [a.xref] if a.xref else [f for f in kand if os.path.exists(f)] or kand[:1]
    typen = set()
    for f in bestanden:
        if os.path.exists(f):
            typen |= {h["type"] for h in json.load(open(f))["hits"]}
    if not a.xref and os.path.exists(kand[0]) and 0x0e not in typen and not os.path.exists(kand[1]):
        die(f"geen 0x0e-verwijzingen gevonden: draai tools/xref0.py {blk:x} met --types 4,e,10,17")
    for f in bestanden:
        if not os.path.exists(f):
            if a.dry:
                print(f"--dry: {f} ontbreekt nog; externe verwijzingen niet bekeken")
                try:
                    patchimg.pack(blk, u2, idx); print(f"tegel past als zlib")
                except ValueError as e:
                    print("PAST NIET:", e)
                return
            die(f"{f} ontbreekt: draai eerst tools/xref0.py {blk:x}")
        xr += json.load(open(f))["hits"]
    seen, hits = set(), []
    for x in xr:
        key = (x["type"], x["blk"], x["off"])
        if key not in seen:
            seen.add(key); hits.append(x)
    nieuw, rauw, verslag = {blk: u2}, {}, collections.Counter()
    pages = {}
    def page(b):
        if b not in pages:
            raw, u, info = unpack_page(c, idx, b)
            pages[b] = [raw, bytearray(u), info, False]
        return pages[b]
    t_old_names = {}
    for x in hits:
        b = x["blk"]
        if x["type"] == 0x04:
            pg = page(b)
            uu = pg[1]
            n = h(uu, 0x0a)
            if n != t.n4:
                die(f"0x04 {b:#x}: aantal {n} != {t.n4}")
            o = 0x10 + 10 * P["i4"]
            body = bytes(uu[:o]) + struct.pack(">HHHHH", 0x7fff, 0x7fff, 0x7fff, 0x7fff, 0) + bytes(uu[o:0x10 + 10 * n])
            tail = bytes(uu[0x10 + 10 * n:])
            if any(tail[:-10] if len(tail) >= 10 else b""):
                pass
            new = bytearray(body + tail)
            new = new[:len(uu)] if not any(new[len(uu):]) else new
            if len(new) % 512:
                new += b"\0" * (-len(new) % 512)
            struct.pack_into(">H", new, 0x0a, n + 1)
            pg[1], pg[3] = new, True
            verslag["0x04_record"] += 1
        elif x["type"] in (0x0e, 0x10) and "s4" in x:
            nv = m(4, x["s4"])
            if nv != x["s4"]:
                pg = page(b)
                assert h(pg[1], x["off"] + 4) == x["s4"]
                struct.pack_into(">H", pg[1], x["off"] + 4, nv)
                pg[3] = True
                verslag[f"{x['type']:#04x}_verschoven"] += 1
            else:
                verslag[f"{x['type']:#04x}_ongewijzigd"] += 1
        elif x["type"] == 0x17:
            vals = [v for v in (x.get("w4"), x.get("w6")) if v]
            if any(P["s_end"] <= v < len(t.u) and (v - t.p4) % 32 == 0 and v < t.p4 + 32 * t.n4 for v in vals):
                die(f"0x17 {b:#x}+{x['off']:#x}: mogelijk een S4-offset na het invoegpunt; niet ondersteund")
            verslag["0x17_ongewijzigd"] += 1
        elif x["type"] == 0x00 and x["veld"] == "S6twin":
            nv = m(6, x["s6"])
            pg = page(b)
            assert h(pg[1], x["off"]) == x["s6"]
            if nv != x["s6"]:
                struct.pack_into(">H", pg[1], x["off"], nv)
                pg[3] = True
                verslag["S6twin_verschoven"] += 1
        elif x["type"] == 0x00 and x["veld"] in ("S10", "S13"):
            nv = m(4, x["s4"])
            if nv != x["s4"]:
                pg = page(b)
                struct.pack_into(">H", pg[1], x["off"], nv)
                pg[3] = True
                verslag[f"{x['veld']}_verschoven"] += 1
    for b, (raw, uu, info, changed) in pages.items():
        if not changed:
            continue
        _, ty, comp, n = idx[b]
        if comp >> 8 == 1:
            if ty != 0:
                die(f"{b:#x}: 0x01-pagina van type {ty:#x} zou moeten veranderen; alleen P6-twins in type 0 kunnen in-place")
            # in-place: alleen 16-bit twin-velden; bitposities uit de decoder
            old = bytes(unpack_page(c, idx, b)[1])
            diffs = [i for i in range(len(uu)) if uu[i] != old[i]]
            rawb = bytearray(raw)
            pos = info["p6twin"]
            done = set()
            for i in diffs:
                rec = next((r for r in ((i - 12), (i - 13)) if r in pos), None)
                if rec is None:
                    die(f"{b:#x}: wijziging op {i:#x} is geen P6-twinveld")
                if rec in done:
                    continue
                bp, width = pos[rec]
                v = h(uu, rec + 12)
                if v >> width:
                    die(f"{b:#x}: twin-offset {v:#x} past niet in {width} bits")
                big = int.from_bytes(rawb, "big")
                L = len(rawb) * 8
                shift = L - bp - width
                big = (big & ~(((1 << width) - 1) << shift)) | (v << shift)
                rawb = bytearray(big.to_bytes(len(rawb), "big"))
                done.add(rec)
            dec2, info2 = dec01.decode(bytes(rawb))
            if bytes(dec2) != bytes(uu):
                die(f"{b:#x}: in-place patch geeft niet de verwachte uitgepakte pagina")
            if info2["bitend"] != info["bitend"] or dec01.tail(bytes(rawb), info2["bitend"]) != dec01.tail(raw, info["bitend"]):
                die(f"{b:#x}: bitstroom-einde of staart (stopbit/nullen) veranderd")
            print(f"{b:#x}: {len(done)} twin-velden in de 0x01-stroom overschreven; einde bit {info2['bitend']} "
                  f"en staart '{dec01.tail(bytes(rawb), info2['bitend'])}' ongewijzigd")
            rauw[b] = bytes(rawb)
            verslag["0x01_inplace"] += 1
        else:
            nieuw[b] = bytes(uu)
    # passen alle zlib-pagina's?
    for b, uu in nieuw.items():
        try:
            patchimg.pack(b, uu, idx)
        except ValueError as e:
            die(str(e))
    print("buiten de tegel:", dict(verslag))
    print(f"te schrijven: {len(nieuw)} zlib-pagina's, {len(rauw)} in-place 0x01-pagina's")
    if a.dry:
        print("--dry: niets geschreven")
        return
    if not a.out:
        die("geef --out")
    patchimg.schrijf(a.src, a.out, nieuw, idx, rauw=rauw, quiet=True)
    post_check(a.out, idx, blk, t, P, m, hits, set(nieuw) | set(rauw))


def post_check(img, idx, blk, t_old, P, m, hits, changed):
    """Validatie op het geschreven image."""
    c = CPR(img)
    err, st = [], collections.Counter()
    t2 = T.tile_of(c, idx, blk)
    ptr = Lm.own_ptr(idx, blk)
    s, e = Lm.Lay(bytes(t2.u), ptr).check()
    err += e
    # zlib-opvulling: stroom volledig, rest nul
    for b in changed:
        _, ty, comp, n = idx[b]
        raw = c.read(b * 512, n * 512)
        cf = h(raw, 6)
        if cf >> 8 == 2:
            d = zlib.decompressobj()
            u = d.decompress(raw[8:])
            if not d.eof or any(d.unused_data):
                err.append(f"{b:#x}: zlib niet afgesloten of opvulling niet nul")
            if len(u) + 8 != (cf & 0xff) * 512:
                err.append(f"{b:#x}: kop +7 ({cf & 0xff}) past niet bij {len(u) + 8} bytes")
            st["zlib_ok"] += 1
        elif cf >> 8 == 1:
            u, info = dec01.decode(raw)
            st[f"0x01_staart_{dec01.tail(raw, info.get('bitend', 0)) if 'bitend' in info else 'n.v.t.'}"] += 1
    # twins heen en terug, voor alle P6 van de tegel
    for i in range(t2.n6):
        o = t2.p6 + 16 * i
        nb_ptr, nb_off = struct.unpack_from(">IH", t2.u, o + 8)
        nb = nb_ptr >> 8
        tn = T.tile_of(c, idx, nb)
        gx, gy = t2.x0 + 64 * t2.xy(o)[0], t2.y0 + 64 * t2.xy(o)[1]
        hx, hy = tn.x0 + 64 * tn.xy(nb_off)[0], tn.y0 + 64 * tn.xy(nb_off)[1]
        back = struct.unpack_from(">IH", tn.u, nb_off + 8)
        if (gx, gy) != (hx, hy) or back != (ptr, o):
            err.append(f"twin {o:#x} -> {nb:#x}+{nb_off:#x} klopt niet")
        else:
            st["twins_heen_terug"] += 1
    # 0x04, 0x0c, 0x0e, 0x10: aantal en dezelfde straten
    for x in hits:
        b = x["blk"]
        if x["type"] == 0x04:
            _, u, _ = unpack_page(c, idx, b)
            if h(u, 0x0a) != t2.n4 or u[0x0c:0x10] != struct.pack(">I", ptr):
                err.append(f"0x04 {b:#x}: aantal {h(u, 0x0a)} != {t2.n4}")
            else:
                st["0x04_ok"] += 1
        elif x["type"] in (0x0c, 0x0e, 0x10) and "s4" in x:
            _, u, _ = unpack_page(c, idx, b)
            nv = h(u, x["off"] + 4)
            if t_old.name(x["s4"]) != t2.name(nv) or t_old.shape(x["s4"]) != t2.shape(nv):
                err.append(f"{x['type']:#x} {b:#x}+{x['off']:#x}: wijst niet meer naar hetzelfde segment")
            else:
                st[f"{x['type']:#04x}_zelfde_straat"] += 1
    print("controle na schrijven:", dict(st))
    if err:
        print("FOUTEN:", err[:12])
        sys.exit(1)
    print("alles in orde")


if __name__ == "__main__":
    main()
