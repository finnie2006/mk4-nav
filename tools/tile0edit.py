#!/usr/bin/env python3
"""Geometrie van een wegtegel (type 0x00) controleren en bewerken, zonder offsets te verschuiven.

  python3 tools/tile0edit.py check 599d2f [599d9c ...]       # ordeningsregels + afgeleide velden
  python3 tools/tile0edit.py straten 599d2f                  # straten met verplaatsbare knopen
  python3 tools/tile0edit.py move --out work/img/geo.bin "599d2f:schanzenstraße:60,0"

`check` toetst op de uitgepakte tegel (zie notes/FORMAT.md, "Geometrietest"):
  R1  beginknoop (+0x00) is het einde met de laagste (x, y)
  R2  P5-knopen gesorteerd op (x, y) binnen elke niveaugroep van P3 (P3 +2 = eerste knoop)
  R3  segmenten rond een knoop vormen een cyclus via +0x06/+0x08, met de klok mee op
      vertrekpeiling, beginnend bij de kleinste peiling
  R4  niveau van een knoop (P5 +6 bits 15..14 bepalen dat niet; P3-groep) = laagste klasse
  L   +0x0c tegenover de geometrische lengte, B +0x0e/+0x0f tegenover de geometrie
De regels komen uit OpenCarin (03-road-network.md §6.7, CNI1); hier worden ze op onze schijf getoetst.

`move BLK:NAAM:DX,DY` verschuift alle segmenten met straatnaam NAAM (P4 +0x1a -> P2 -> naam)
DX/DY meter naar oost/noord: hun vertices (P7) en hun lokale knopen (P5) worden verplaatst, behalve
knopen die ook een grof niveau hebben (P5 +6 bits 15..14 != 3), kruisingsknopen (lage byte != 0) en
randknopen (P6). Daarna worden voor elk veranderd segment lengte en peilingen herberekend, wordt
elke P5-niveaugroep opnieuw op (x, y) gesorteerd (records verwisseld, S4 +0x00/+0x02 bijgewerkt)
en worden de cycli rond geraakte knopen opnieuw met de klok mee gelegd. Zou een segment door de
verschuiving van richting moeten wisselen (R1), dan stopt het script (omkeren raakt richtingsbits,
huisnummerkanten en afslagverboden; nog niet ondersteund). Aantallen en offsets blijven gelijk; de
pagina gaat als zlib terug (zelfde schrijfweg als tools/patchimg.py).
"""
import argparse, collections, math, os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from cpr import CPR
from page0 import Page0, load as load_page
from walk import load as load_idx

R = 6371008.8
UNIT = 64 * 180e-9                      # graad per lokale eenheid


def s16(v): return v - 0x10000 if v & 0x8000 else v


class Tile:
    def __init__(self, u):
        self.u = bytearray(u)
        self.p = Page0(bytes(u))
        self.tab = self.p.tab
        x0, y0, x1, y1 = self.p.bbox
        self.x0, self.y0 = x0, y0
        lat = (y0 + y1) / 2 * 180e-9
        self.mx = UNIT * math.pi / 180 * R * math.cos(math.radians(lat))   # meter per eenheid x
        self.my = UNIT * math.pi / 180 * R
        self.p4, self.n4 = self.tab[4]
        self.p5, self.n5 = self.tab[5]
        self.p6, self.n6 = self.tab[6]
        self.p7, self.n7 = self.tab[7]

    # --- ruwe toegang
    def h(self, o): return struct.unpack_from(">H", self.u, o)[0]
    def seth(self, o, v): struct.pack_into(">H", self.u, o, v)
    def segs(self): return [self.p4 + 32 * i for i in range(self.n4)]
    def is5(self, o): return self.p5 <= o < self.p5 + 8 * self.n5
    def is6(self, o): return self.p6 <= o < self.p6 + 16 * self.n6
    def xy(self, o): return struct.unpack_from(">HH", self.u, o)
    def v_end(self, s): return self.h(s + 32 + 4)          # volgende record (of sentinel)

    def shape(self, s):
        a, b, v0 = struct.unpack_from(">HHH", self.u, s)
        pts = [self.xy(a)] + [self.xy(o) for o in range(v0, self.v_end(s), 6)] + [self.xy(b)]
        return pts

    def name(self, s):
        p2, n2 = self.tab[2]
        r2 = self.h(s + 0x1a)
        if not p2 <= r2 < p2 + 10 * n2:
            return None
        o = self.h(r2)
        if o < 0x74 or o >= len(self.u):
            return None
        return bytes(self.u[o:self.u.index(0, o)]).decode("latin-1")

    def cls(self, s): return self.u[s + 0x10] & 0xf

    # --- geometrie
    def dist(self, a, b):
        return math.hypot((b[0] - a[0]) * self.mx, (b[1] - a[1]) * self.my)

    def length(self, pts): return sum(self.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))

    def bearing(self, pts, along=0.0):
        """Peiling (1/256 slag) van pts[0] naar het eerste punt dat >= along meter verderop ligt."""
        a = pts[0]
        for q in pts[1:]:
            if q != a and self.dist(a, q) >= along:
                break
        else:
            q = pts[-1]
        dx, dy = (q[0] - a[0]) * self.mx, (q[1] - a[1]) * self.my
        return (math.degrees(math.atan2(dx, dy)) % 360) * 256 / 360

    # --- graaf
    def by_node(self):
        m = collections.defaultdict(list)
        for s in self.segs():
            a, b = struct.unpack_from(">HH", self.u, s)
            m[a].append((s, 0))
            if b != a:
                m[b].append((s, 1))
        return m

    def leave(self, s, end):
        """Vertrekpeiling uit de knoop: +0x0e bij begin (end=0), +0x0f bij eind (end=1)."""
        return self.u[s + 0x0e + end]

    def cycle(self, node):
        """Volg de opgeslagen cyclus vanaf de eerste segment-offset van de knoop."""
        first = self.h(node + 4)
        out, s, guard = [], first, 0
        while s and guard < 64:
            if not self.p4 <= s < self.p4 + 32 * self.n4:
                out.append((s, None)); break
            a, b = struct.unpack_from(">HH", self.u, s)
            end = 0 if a == node else 1 if b == node else None
            out.append((s, end))
            if end is None:
                break
            s = self.h(s + 6 + 2 * end)
            guard += 1
            if s == first:
                break
        return out

    def groups(self):
        """P3: lijst (klasse, eerste seg, einde seg, eerste knoop, einde knoop)."""
        c = self.p.classes()
        return [(k, c[k][0], c[k + 1][0], c[k][1], c[k + 1][1]) for k in range(len(c) - 1)]


def check(t, verbose=False):
    st = collections.Counter()
    bad = collections.defaultdict(list)
    segs = t.segs()
    # R1
    for s in segs:
        a, b = struct.unpack_from(">HH", t.u, s)
        if a == b:
            st["R1_lus"] += 1; continue
        ok = t.xy(a) < t.xy(b)
        st["R1_ok" if ok else "R1_fout"] += 1
        st["R1yx_ok" if t.xy(a)[::-1] < t.xy(b)[::-1] else "R1yx_fout"] += 1
        if not ok: bad["R1"].append(hex(s))
    # R2 + R4 + klassegroepen
    bn = t.by_node()
    for k, s0, s1, n0, n1 in t.groups():
        ks = [t.xy(o) for o in range(n0, n1, 8)]
        st["R2_ok" if ks == sorted(ks) else "R2_fout"] += 1
        if ks != sorted(ks): bad["R2"].append(k)
        for s in range(s0, s1, 32):
            st["klasse_ok" if t.cls(s) == k else "klasse_fout"] += 1
        for o in range(n0, n1, 8):
            lo = min((t.cls(s) for s, _ in bn[o]), default=None)
            st["R4_ok" if lo == k else "R4_fout"] += 1
    # R3
    for node in list(range(t.p5, t.p5 + 8 * t.n5, 8)) + list(range(t.p6, t.p6 + 16 * t.n6, 16)):
        soort = "P5" if t.is5(node) else "P6"
        want = set(bn[node])
        cyc = t.cycle(node)
        got = set(cyc)
        if got != want:
            st[f"R3_{soort}_leden_fout"] += 1; bad["R3"].append(hex(node)); continue
        st[f"R3_{soort}_leden_ok"] += 1
        if len(cyc) == 1:
            s, e = cyc[0]
            nxt = t.h(s + 6 + 2 * e)
            st[f"R3_{soort}_enkel_next_{'zelf' if nxt == s else 0 if nxt == 0 else 'anders'}"] += 1
            continue
        ls, le = cyc[-1]
        last = t.h(ls + 6 + 2 * le)
        st[f"R3_{soort}_slot_{'0' if last == 0 else 'eerste' if last == cyc[0][0] else 'anders'}"] += 1
        br = [t.leave(s, e) for s, e in cyc]
        ok = br == sorted(br)
        st[f"R3_{soort}_klok_ok" if ok else f"R3_{soort}_klok_fout"] += 1
        if not ok: bad["R3k"].append((hex(node), br))
    # L, B
    rl, eb, ee = [], [], []
    for s in segs:
        pts = t.shape(s)
        g = t.length(pts)
        L = t.h(s + 0x0c)
        if g > 5:
            rl.append(L / g)
        if L >= 20:
            for along, lst in ((0, eb),):
                pass
            for e, lst, P in ((0, eb, pts), (1, ee, pts[::-1])):
                d = (t.leave(s, e) - t.bearing(P)) % 256
                lst.append(min(d, 256 - d) * 360 / 256)
    def med(v): v = sorted(v); return v[len(v) // 2] if v else float("nan")
    def pct(v, x): return sum(1 for q in v if q <= x) / max(1, len(v))
    st = dict(st)
    st["L_mediaan_ratio"] = round(med(rl), 4)
    st["L_p10_p90"] = (round(sorted(rl)[len(rl) // 10], 3), round(sorted(rl)[9 * len(rl) // 10], 3)) if rl else None
    st["B0_mediaan_graad"] = round(med(eb), 2); st["B0_binnen_10"] = round(pct(eb, 10), 3)
    st["B1_mediaan_graad"] = round(med(ee), 2); st["B1_binnen_10"] = round(pct(ee, 10), 3)
    return st, bad


def movable(t, node):
    """Lokale knoop zonder grof niveau en zonder kruisingspartner: veilig te verplaatsen."""
    if not t.is5(node):
        return False
    fl = t.h(node + 6)
    return fl >> 14 == 3 and fl & 0xff == 0


def seg_ratio(t):
    """Mediaan van +0x0c / geometrische lengte over de tegel (voor segmenten zonder eigen maat)."""
    r = sorted(t.h(s + 0x0c) / g for s in t.segs() if (g := t.length(t.shape(s))) > 5)
    return r[len(r) // 2] if r else 1.0


def resort_p5(t):
    """Sorteer P5 binnen elke niveaugroep op (x, y); verwissel records en werk S4 +0x00/+0x02 bij.
    Geeft het aantal verplaatste records terug."""
    remap = {}
    for k, s0, s1, n0, n1 in t.groups():
        offs = list(range(n0, n1, 8))
        order = sorted(offs, key=lambda o: t.xy(o))           # stabiel bij gelijke (x, y)
        if order == offs:
            continue
        recs = {o: bytes(t.u[o:o + 8]) for o in offs}
        for new, old in zip(offs, order):
            t.u[new:new + 8] = recs[old]
            if new != old:
                remap[old] = new
    if remap:
        for s in t.segs():
            for f in (0, 2):
                o = t.h(s + f)
                if o in remap:
                    t.seth(s + f, remap[o])
    return len(remap)


def relink(t, nodes):
    """Leg de cyclus rond elke knoop opnieuw: met de klok mee op vertrekpeiling, kleinste eerst.
    Gelijke peilingen houden hun oude volgorde. Bij P5 sluit de cyclus (enkel segment: naar zichzelf),
    bij P6 is het een lijst die op 0 eindigt (gezien op deze schijf, zie notes/FORMAT.md)."""
    bn = t.by_node()
    for node in nodes:
        old = [m for m in t.cycle(node)]
        rank = {m: i for i, m in enumerate(old)}
        mem = sorted(bn[node], key=lambda m: (t.leave(*m), rank.get(m, 99)))
        if not mem:
            continue
        t.seth(node + 4, mem[0][0])
        if len(mem) == 1:
            s, e = mem[0]
            if t.is5(node):
                t.seth(s + 6 + 2 * e, s)
            continue
        for i, (s, e) in enumerate(mem):
            if i + 1 < len(mem):
                nxt = mem[i + 1][0]
            else:                                # P5: cyclus terug naar het begin; P6: lijst, eindigt op 0
                nxt = mem[0][0] if t.is5(node) else 0
            t.seth(s + 6 + 2 * e, nxt)


def move_street(t, naam, dx_m, dy_m):
    """Verschuif de segmenten met straatnaam naam. Geeft een verslag (dict) terug."""
    S = [s for s in t.segs() if (t.name(s) or "").lower() == naam.lower()]
    if not S:
        sys.exit(f"straat {naam!r} niet gevonden")
    ddx, ddy = round(dx_m / t.mx), round(dy_m / t.my)
    lim = t.p.size // 64
    k_tile = seg_ratio(t)
    ends = {t.h(s + f) for s in S for f in (0, 2)}
    mv = sorted(o for o in ends if movable(t, o))
    vast = sorted(ends - set(mv))
    # oude maten per segment (eigen verhouding +0x0c / geometrie bewaren)
    bn = t.by_node()
    changed = set(S) | {s for o in mv for s, _ in bn[o]}
    peil = {(s, e): t.leave(s, e) for s in changed for e in (0, 1)}
    k, oud = {}, {}
    for s in changed:
        oud[s] = t.shape(s)
        g = t.length(oud[s])
        k[s] = t.h(s + 0x0c) / g if g > 5 else k_tile
    # verplaatsen
    for o in mv:
        x, y = t.xy(o)
        nx, ny = x + ddx, y + ddy
        if not (0 < nx < lim and 0 < ny < lim * (t.p.bbox[3] - t.p.bbox[1]) // t.p.size):
            sys.exit(f"knoop {o:#x} valt buiten de tegel")
        struct.pack_into(">HH", t.u, o, nx, ny)
    nv = 0
    for s in S:
        for o in range(t.h(s + 4), t.v_end(s), 6):
            x, y = t.xy(o)
            struct.pack_into(">HH", t.u, o, x + ddx, y + ddy)
            nv += 1
    # afgeleide velden
    for s in sorted(changed):
        a, b = struct.unpack_from(">HH", t.u, s)
        if not t.xy(a) < t.xy(b):
            sys.exit(f"segment {s:#x} zou moeten omkeren (R1); kies een andere verschuiving")
        pts, o = t.shape(s), oud[s]
        rel = lambda P: [(q[0] - P[0][0], q[1] - P[0][1]) for q in P]
        if rel(pts) != rel(o):                   # zuivere verschuiving: lengte blijft
            t.seth(s + 0x0c, max(1, round(t.length(pts) * k[s])))
        for e, P, Q in ((0, pts, o), (1, pts[::-1], o[::-1])):
            if rel(P[:2]) != rel(Q[:2]):         # eerste poot gewijzigd: peiling opnieuw
                t.u[s + 0x0e + e] = round(t.bearing(P)) % 256
    # P5 sorteren (verschuift knoop-offsets), daarna cycli rond alle geraakte knopen
    nsort = resort_p5(t)
    touched = {t.h(s + 2 * e) for (s, e), v in peil.items() if t.leave(s, e) != v}
    relink(t, sorted(touched))
    return dict(segmenten=len(S), geraakt=len(changed), knopen_verplaatst=len(mv),
                knopen_vast=[hex(o) for o in vast], vertices=nv, ddx=ddx, ddy=ddy,
                p5_herordend=nsort, cycli=len(touched))


def rename_street(t, naam, tekst):
    """Vervang de naamstring van de straat door tekst, herhaald tot dezelfde lengte."""
    offs = set()
    for s in t.segs():
        if (t.name(s) or "").lower() == naam.lower():
            offs.add(t.h(t.h(s + 0x1a)))
    for o in offs:
        n = t.u.index(0, o) - o
        t.u[o:o + n] = (tekst * (n // len(tekst) + 1))[:n].encode("latin-1")
    return len(offs)


CAR = (8 + 30 / 60 + 26 / 3600, 50 + 34 / 60 + 7 / 3600)      # startpositie emulator (lon, lat)


def cmd_straten(a):
    c, idx = CPR(), {r[0]: r for r in load_idx()}
    t = tile_of(c, idx, int(a.blk, 16))
    cx = (CAR[0] + 30) / 180e-9 / 64 - t.x0 / 64
    cy = CAR[1] / 180e-9 / 64 - t.y0 / 64
    st = collections.defaultdict(list)
    for s in t.segs():
        st[t.name(s)].append(s)
    rows = []
    for nm, S in st.items():
        if not nm:
            continue
        ends = {t.h(s + f) for s in S for f in (0, 2)}
        nmv = sum(movable(t, o) for o in ends)
        pts = [p for s in S for p in t.shape(s)]
        mx = sum(p[0] for p in pts) / len(pts); my = sum(p[1] for p in pts) / len(pts)
        d = math.hypot((mx - cx) * t.mx, (my - cy) * t.my)
        L = sum(t.h(s + 0x0c) for s in S)
        rows.append((d, nm, len(S), sorted({t.cls(s) for s in S}), nmv, len(ends), L))
    print(f"auto op lokaal ({cx:.0f}, {cy:.0f}); afstand = zwaartepunt van de straat")
    print(f"{'afst m':>7} {'seg':>4} {'klasse':<10} {'verpl/knopen':>12} {'lengte':>7}  naam")
    for d, nm, n, kl, nmv, ne, L in sorted(rows)[:a.n]:
        print(f"{d:7.0f} {n:4d} {str(kl):<10} {nmv:>5}/{ne:<6} {L:7d}  {nm}")


def cmd_move(a):
    import patchimg
    c, idx = CPR(), {r[0]: r for r in load_idx()}
    nieuw = {}
    for spec in a.spec:
        b, naam, d = spec.split(":")
        blk = int(b, 16)
        dx, dy = (float(v) for v in d.split(","))
        t = nieuw.get(blk) or tile_of(c, idx, blk)
        voor, _ = check(t)
        rep = move_street(t, naam, dx, dy)
        print(f"{blk:#x} {naam!r} {dx:+.0f} m O, {dy:+.0f} m N:", rep)
        if a.label:
            print(f"  naam vervangen in {rename_street(t, naam, a.label)} string(s)")
        na, bad = check(Tile(t.u))
        for key in sorted(set(voor) | set(na)):
            if key.startswith(("R", "klasse")) and voor.get(key) != na.get(key):
                print(f"  check {key}: {voor.get(key)} -> {na.get(key)}")
        if any(k.endswith("fout") and na.get(k, 0) > voor.get(k, 0) for k in na):
            sys.exit("  regelovertreding na bewerking; niets geschreven")
        nieuw[blk] = t
    if a.dry:
        print("--dry: niets geschreven"); return
    patchimg.schrijf(a.src, a.out, {b: bytes(t.u) for b, t in nieuw.items()}, idx)


def tile_of(c, idx, blk):
    _, ty, comp, n = idx[blk]
    if ty != 0:
        sys.exit(f"{blk:#x} is geen wegtegel")
    return Tile(load_page(c, blk, n, comp))


def cmd_check(a):
    c, idx = CPR(), {r[0]: r for r in load_idx()}
    if a.sample:
        import random
        L = sorted(b for b, r in idx.items() if r[1] == 0)
        tot, nb = collections.Counter(), collections.Counter()
        for blk in random.Random(a.seed).sample(L, a.sample):
            st, bad = check(tile_of(c, idx, blk))
            tot.update({k: v for k, v in st.items() if isinstance(v, int)})
            for k in bad: nb[k] += 1
        for k in sorted(tot): print(f"  {k}: {tot[k]}")
        print("  tegels met afwijkingen:", dict(nb))
        return
    for b in a.blk:
        t = tile_of(c, idx, int(b, 16))
        st, bad = check(t)
        print(f"== {b} (comp {idx[int(b, 16)][2]:#06x}, {t.n4} seg, {t.n5} P5, {t.n6} P6)")
        for k in sorted(st):
            print(f"  {k}: {st[k]}")
        for k, v in bad.items():
            print(f"  afwijkend {k}: {v[:12]}{' ...' if len(v) > 12 else ''}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("check"); p.add_argument("blk", nargs="*")
    p.add_argument("--sample", type=int); p.add_argument("--seed", type=int, default=7); p.set_defaults(f=cmd_check)
    p = sub.add_parser("straten"); p.add_argument("blk"); p.add_argument("-n", type=int, default=30)
    p.set_defaults(f=cmd_straten)
    import cpr
    p = sub.add_parser("move"); p.add_argument("spec", nargs="+", metavar="BLK:NAAM:DX,DY")
    p.add_argument("--src", default=cpr.IMG); p.add_argument("--out"); p.add_argument("--dry", action="store_true")
    p.add_argument("--label", help="vervang ook de naam van de verschoven straat (zelfde lengte)")
    p.set_defaults(f=cmd_move)
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
