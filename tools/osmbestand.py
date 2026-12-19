#!/usr/bin/env python3
"""Lokale OSM-bestanden lezen (.osm XML en .osm.pbf), alleen stdlib.

  python3 tools/osmbestand.py info  gebied.osm.pbf
  python3 tools/osmbestand.py wegen gebied.osm.pbf --bbox 5.90 51.74 6.00 51.80 [--json uit.json]

Ook een eerder opgeslagen Overpass-antwoord (.json, `out body geom`) kan als bron dienen.
`wegen()` geeft dezelfde vorm als Overpass `out body geom` (zoals tools/overpass.py teruggeeft): een lijst
dicts met type "way", id, nodes, tags en geometry [{lat, lon}], voor wegen met een highway-tag uit het filter
die de bbox raken (de volledige geometrie, ook het deel buiten de bbox).

PBF (https://wiki.openstreetmap.org/wiki/PBF_Format, eigen implementatie van het openbare formaat):
- blobs: raw en zlib; lzma/bzip2/lz4/zstd en onbekende velden in de blob geven OsmBestandFout;
- OSMHeader: alleen de required_features "OsmSchema-V0.6" en "DenseNodes"; elke andere (bijv.
  "HistoricalInformation") geeft OsmBestandFout met de naam van de feature;
- onbekende blobtypes (niet OSMHeader/OSMData) geven OsmBestandFout;
- twee doorgangen: eerst wegen + knopen in de bbox, daarna de ontbrekende knopen van de gekozen wegen.
Pure Python: geschikt voor uitsneden van een stad of regio (tientallen MB); een heel land duurt lang.
"""
import argparse, json, os, re, struct, sys, zlib
import xml.etree.ElementTree as ET

CAR = ("motorway|trunk|primary|secondary|tertiary|unclassified|residential|living_street|service|"
       "motorway_link|trunk_link|primary_link|secondary_link|tertiary_link")
ONDERSTEUND = {"OsmSchema-V0.6", "DenseNodes"}


class OsmBestandFout(Exception):
    pass


# ------------------------------------------------------------------ protobuf (minimaal)
def _varint(b, i):
    r = s = 0
    while True:
        x = b[i]
        i += 1
        r |= (x & 0x7f) << s
        if x < 0x80:
            return r, i
        s += 7
        if s > 70:
            raise OsmBestandFout("ongeldige varint")


def _velden(b):
    """Genereer (veldnummer, draadtype, waarde) over een protobuf-bericht."""
    i, n = 0, len(b)
    while i < n:
        k, i = _varint(b, i)
        f, w = k >> 3, k & 7
        if w == 0:
            v, i = _varint(b, i)
        elif w == 2:
            ln, i = _varint(b, i)
            v = b[i:i + ln]
            if len(v) != ln:
                raise OsmBestandFout("bericht afgekapt")
            i += ln
        elif w == 1:
            v = b[i:i + 8]; i += 8
        elif w == 5:
            v = b[i:i + 4]; i += 4
        else:
            raise OsmBestandFout(f"onbekend protobuf-draadtype {w} (veld {f})")
        yield f, w, v


def _zz(v):
    return (v >> 1) ^ -(v & 1)


def _packed(b, signed=False):
    out, i, n = [], 0, len(b)
    while i < n:
        v, i = _varint(b, i)
        out.append(_zz(v) if signed else v)
    return out


def _delta(xs):
    t, out = 0, []
    for x in xs:
        t += x
        out.append(t)
    return out


def _blobs(pad):
    """(type, bytes) per blob."""
    with open(pad, "rb") as f:
        while True:
            h = f.read(4)
            if not h:
                return
            if len(h) != 4:
                raise OsmBestandFout("bestand eindigt midden in een bloklengte")
            (ln,) = struct.unpack(">I", h)
            if ln > 64 * 1024:
                raise OsmBestandFout(f"BlobHeader van {ln} bytes: geen geldig PBF-bestand?")
            typ, size = None, None
            for fnr, w, v in _velden(f.read(ln)):
                if fnr == 1:
                    typ = bytes(v).decode()
                elif fnr == 3:
                    size = v
            if typ is None or size is None:
                raise OsmBestandFout("BlobHeader zonder type of datasize")
            blob = f.read(size)
            raw = None
            for fnr, w, v in _velden(blob):
                if fnr == 1:
                    raw = bytes(v)
                elif fnr == 3:
                    raw = zlib.decompress(v)
                elif fnr == 2:
                    pass
                else:
                    naam = {4: "lzma", 5: "bzip2", 6: "lz4", 7: "zstd"}.get(fnr, f"veld {fnr}")
                    raise OsmBestandFout(f"blob met {naam}-compressie wordt niet ondersteund (alleen raw en zlib)")
            if raw is None:
                raise OsmBestandFout("blob zonder data")
            yield typ, raw


def _header(raw):
    req = [bytes(v).decode() for f, w, v in _velden(raw) if f == 4]
    onbekend = [r for r in req if r not in ONDERSTEUND]
    if onbekend:
        raise OsmBestandFout(f"PBF vereist niet-ondersteunde feature(s): {', '.join(onbekend)}")
    return req


def _blok(raw):
    """Ontleed een PrimitiveBlock: (strings, granulariteit, lat_off, lon_off, groepen)."""
    st, groepen, gran, lato, lono = [], [], 100, 0, 0
    for f, w, v in _velden(raw):
        if f == 1:
            st = [bytes(s) for g, _, s in _velden(v) if g == 1]
        elif f == 2:
            groepen.append(v)
        elif f == 17:
            gran = v
        elif f == 19:
            lato = v if v < 1 << 63 else v - (1 << 64)
        elif f == 20:
            lono = v if v < 1 << 63 else v - (1 << 64)
    return st, gran, lato, lono, groepen


def _primitieven(raw, met_knopen=True, met_wegen=True):
    st, gran, lato, lono, groepen = _blok(raw)
    s = lambda i: st[i].decode("utf-8", "replace")
    for g in groepen:
        for f, w, v in _velden(g):
            if f == 2 and met_knopen:                      # DenseNodes
                ids = lats = lons = kv = None
                for ff, _, vv in _velden(v):
                    if ff == 1:
                        ids = _delta(_packed(vv, True))
                    elif ff == 8:
                        lats = _delta(_packed(vv, True))
                    elif ff == 9:
                        lons = _delta(_packed(vv, True))
                for i, nid in enumerate(ids or ()):
                    yield "n", nid, (1e-9 * (lato + gran * lats[i]), 1e-9 * (lono + gran * lons[i])), None
            elif f == 1 and met_knopen:                    # Node
                nid = lat = lon = 0
                for ff, _, vv in _velden(v):
                    if ff == 1:
                        nid = _zz(vv)
                    elif ff == 8:
                        lat = _zz(vv)
                    elif ff == 9:
                        lon = _zz(vv)
                yield "n", nid, (1e-9 * (lato + gran * lat), 1e-9 * (lono + gran * lon)), None
            elif f == 3 and met_wegen:                     # Way
                wid, keys, vals, refs = 0, [], [], []
                for ff, _, vv in _velden(v):
                    if ff == 1:
                        wid = vv
                    elif ff == 2:
                        keys = _packed(vv)
                    elif ff == 3:
                        vals = _packed(vv)
                    elif ff == 8:
                        refs = _delta(_packed(vv, True))
                yield "w", wid, refs, {s(k): s(x) for k, x in zip(keys, vals)}
            elif f in (4, 5):
                continue                                    # relaties/changesets: niet nodig
            elif f not in (1, 2, 3):
                raise OsmBestandFout(f"onbekend veld {f} in PrimitiveGroup")


def _pbf(pad, bbox, filt):
    w, s, e, n = bbox
    m = 0.01
    knopen, wegen = {}, []
    gezien_header = False
    for typ, raw in _blobs(pad):                            # doorgang 1
        if typ == "OSMHeader":
            _header(raw); gezien_header = True
        elif typ == "OSMData":
            if not gezien_header:
                raise OsmBestandFout("OSMData vóór OSMHeader")
            for k, i, a, tags in _primitieven(raw):
                if k == "n":
                    if s - m <= a[0] <= n + m and w - m <= a[1] <= e + m:
                        knopen[i] = a
                elif filt(tags):
                    wegen.append((i, a, tags))
        else:
            raise OsmBestandFout(f"onbekend bloktype {typ!r}")
    gekozen = [x for x in wegen if any(r in knopen for r in x[1])]
    nodig = {r for _, refs, _ in gekozen for r in refs} - set(knopen)
    if nodig:                                               # doorgang 2: knopen buiten de bbox
        for typ, raw in _blobs(pad):
            if typ == "OSMData":
                for k, i, a, _ in _primitieven(raw, met_wegen=False):
                    if i in nodig:
                        knopen[i] = a
    return gekozen, knopen


def _xml(pad, filt):
    knopen, wegen = {}, []
    for ev, el in ET.iterparse(pad, events=("end",)):
        if el.tag == "node":
            knopen[int(el.get("id"))] = (float(el.get("lat")), float(el.get("lon")))
            el.clear()
        elif el.tag == "way":
            tags = {t.get("k"): t.get("v") for t in el.findall("tag")}
            if filt(tags):
                wegen.append((int(el.get("id")), [int(x.get("ref")) for x in el.findall("nd")], tags))
            el.clear()
        elif el.tag in ("relation", "changeset"):
            el.clear()
    return wegen, knopen


def wegen(pad, bbox, filt=CAR):
    """Wegen in Overpass-vorm. filt: regex op de highway-tag."""
    rx = re.compile(f"^({filt})$")
    f = lambda tags: bool(tags) and rx.match(tags.get("highway", "")) is not None
    if pad.endswith(".pbf"):
        kandidaten, knopen = _pbf(pad, bbox, f)
    elif pad.endswith(".osm") or pad.endswith(".xml"):
        kandidaten, knopen = _xml(pad, f)
    elif pad.endswith(".json"):                             # eerder opgeslagen Overpass-antwoord (out body geom)
        try:
            el = json.load(open(pad))["elements"]
        except (ValueError, KeyError, TypeError):
            raise OsmBestandFout(f"{os.path.basename(pad)}: geen Overpass-JSON met 'elements'")
        kandidaten, knopen = [], {}
        for x in el:
            if x.get("type") == "way" and f(x.get("tags")):
                if "geometry" not in x or "nodes" not in x or len(x["geometry"]) != len(x["nodes"]):
                    raise OsmBestandFout(f"way {x.get('id')} zonder volledige geometrie (verwacht 'out body geom')")
                kandidaten.append((x["id"], x["nodes"], x["tags"]))
                for r, g in zip(x["nodes"], x["geometry"]):
                    knopen[r] = (g["lat"], g["lon"])
    else:
        raise OsmBestandFout(f"onbekend bestandstype {os.path.basename(pad)} (verwacht .osm, .osm.pbf of Overpass-.json)")
    w, s, e, n = bbox
    uit, onvolledig = [], 0
    for wid, refs, tags in kandidaten:
        if any(r not in knopen for r in refs):
            onvolledig += 1
            continue
        geo = [dict(lat=knopen[r][0], lon=knopen[r][1]) for r in refs]
        if not any(s <= g["lat"] <= n and w <= g["lon"] <= e for g in geo):
            continue
        uit.append(dict(type="way", id=wid, nodes=refs, tags=tags, geometry=geo))
    if onvolledig and not uit:
        raise OsmBestandFout(f"{onvolledig} wegen met ontbrekende knopen en geen enkele volledige: uitsnede te klein?")
    return uit


def info(pad):
    if not pad.endswith(".pbf"):
        return dict(bestand=pad, soort="xml")
    tel, req = {}, []
    for typ, raw in _blobs(pad):
        tel[typ] = tel.get(typ, 0) + 1
        if typ == "OSMHeader":
            req = _header(raw)
    return dict(bestand=pad, soort="pbf", blokken=tel, features=req)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("info"); p.add_argument("pad")
    p = sub.add_parser("wegen"); p.add_argument("pad"); p.add_argument("--bbox", nargs=4, type=float, required=True)
    p.add_argument("--json")
    a = ap.parse_args()
    try:
        if a.cmd == "info":
            print(json.dumps(info(a.pad), indent=1))
        else:
            ws = wegen(a.pad, a.bbox)
            print(f"{len(ws)} wegen")
            if a.json:
                json.dump(dict(elements=ws), open(a.json, "w"))
    except OsmBestandFout as e:
        sys.exit(f"STOP: {e}")


if __name__ == "__main__":
    main()
