#!/usr/bin/env python3
"""Een nieuwe straatnaam vindbaar maken via adresinvoer: één rij in een stadslijst (0x0E) + het 0x0F-blad.

  python3 tools/namen0e.py --src work/img/test_e_aanvul.iso --tegel 599d7e --naam galgenbergring \\
                           --pagina 6233d --out work/img/test_g_namen.bin [--dry]

Ontwerp en metingen: notes/ONTWERP-namenindex.md. Werkwijze:
- De segmenten met deze naam in de wegtegel (S4 +0x1a -> S2 -> tekst) vormen aaneengesloten runs.
- De 0x0E-pagina wordt volledig geparst (kop 0x30, T0 8 B, T1 6 B, T2 24 B, tekst direct na T2) en opnieuw
  opgebouwd; zonder wijziging is dat byte-identiek (gecontroleerd).
- De 0x0F-bladeren (12 B: BLOCK_ID, letter, leaf, offset, aantal, vlaggen) die naar de pagina wijzen
  worden gezocht. Het blad met de eerste letter van de naam waarvan de rijen al naar deze tegel linken,
  bepaalt de stadslijst. De nieuwe rij komt daarin op de gesorteerde plek (accenten gevouwen,
  tile0ins.sorteer).
- Nieuw: T0 (naam, vlag 0, B van de buurrij, geen stadsdeel), T1 direct na die van de vorige rij
  (+3 = 0: geen huisnummers) en per run een T2 (middelpunt + BLOCK_ID van een bestaande T2 naar de
  tegel, huisnummers 7fff x 4). De naam komt achteraan in de tekst.
- 0x0F: het gekozen blad krijgt aantal +1, bladeren die achter de invoegplek beginnen schuiven 8 B op.
- Controles vóór het schrijven: oude rijen (naam, vlag, B, stadsdeel, links) ongewijzigd; T1-invarianten;
  sortering van het blad; alle 0x0F-bladeren dekken dezelfde namen (+ de nieuwe). Na het schrijven:
  opnieuw uitlezen uit het image en dezelfde controles.
Nog niet: landelijke lijsten ("naam, stad"), stadsdeelrijen, aliassen, huisnummers, pagina's die overlopen.
"""
import argparse, os, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from cpr import CPR
from walk import load as load_idx, index_voor
import tile0edit as T
import tile0ins as TI
import patchimg

KOP, R0, R1, R2, R12 = 0x30, 8, 6, 24, 12


class Fout(Exception):
    pass


def h(u, o): return struct.unpack_from(">H", u, o)[0]
def a4(x): return (x + 3) & ~3
def tekst(u, o): return bytes(u[o:u.index(0, o)])


class Pagina0e:
    """Geparste 0x0E-pagina (zlib/rauw, uitgepakt). Pointers worden symbolisch bewaard."""

    def __init__(self, u):
        self.u = bytes(u)
        (p0, n0), (p1, n1), (p2, n2) = [(h(u, 8 + 4 * i), h(u, 10 + 4 * i)) for i in range(3)]
        if p0 != KOP or p1 != p0 + R0 * n0 or p2 != a4(p1 + R1 * n1):
            raise Fout(f"onverwachte indeling: T0 {p0:#x}/{n0}, T1 {p1:#x}/{n1}, T2 {p2:#x}/{n2}")
        self.tstart = p2 + R2 * n2
        eind = len(u.rstrip(b"\0"))
        self.tekst = bytes(u[self.tstart:eind + 1])           # incl. afsluitende NUL
        self.t0, self.t1, self.t2 = [], [], []
        i1 = {p1 + R1 * i: i for i in range(n1)}
        for i in range(n0):
            o = p0 + R0 * i
            A, fl, B, C, D = h(u, o), u[o + 2], u[o + 3], h(u, o + 4), h(u, o + 6)
            if not (self.tstart <= A < eind) or (C and not self.tstart <= C < eind) or D not in i1:
                raise Fout(f"T0[{i}] wijst buiten tekst/T1")
            self.t0.append([A - self.tstart, fl, B, C - self.tstart if C else None, i1[D]])
        for i in range(n1):
            o = p1 + R1 * i
            q, n, hn, x = h(u, o), u[o + 2], u[o + 3], bytes(u[o + 4:o + 6])
            if (q - p2) % R2 or not 0 <= (q - p2) // R2 or (q - p2) // R2 + n > n2:
                raise Fout(f"T1[{i}] wijst buiten T2")
            self.t1.append([(q - p2) // R2, n, hn, x])
        for i in range(n2):
            self.t2.append(bytes(u[p2 + R2 * i:p2 + R2 * (i + 1)]))

    def naam(self, i): return tekst(self.tekst, self.t0[i][0])
    def plaats(self, i): return tekst(self.tekst, self.t0[i][3]) if self.t0[i][3] is not None else b""
    def links(self, i):
        q, n, hn, _ = self.t1[self.t0[i][4]]
        return tuple(self.t2[q:q + n]), hn

    def bouw(self, lengte):
        n0, n1, n2 = len(self.t0), len(self.t1), len(self.t2)
        p1 = KOP + R0 * n0
        p2 = a4(p1 + R1 * n1)
        ts = p2 + R2 * n2
        if ts + len(self.tekst) > lengte:
            raise Fout(f"pagina loopt over: {ts + len(self.tekst)} > {lengte}")
        u = bytearray(lengte)
        u[:KOP] = self.u[:KOP]
        for i, (p, n) in enumerate(((KOP, n0), (p1, n1), (p2, n2))):
            struct.pack_into(">HH", u, 8 + 4 * i, p, n)
        for i, (A, fl, B, C, d) in enumerate(self.t0):
            struct.pack_into(">HBBHH", u, KOP + R0 * i, A + ts, fl, B, C + ts if C is not None else 0, p1 + R1 * d)
        for i, (q, n, hn, x) in enumerate(self.t1):
            struct.pack_into(">HBB", u, p1 + R1 * i, p2 + R2 * q, n, hn)
            u[p1 + R1 * i + 4:p1 + R1 * i + 6] = x
        for i, r in enumerate(self.t2):
            u[p2 + R2 * i:p2 + R2 * (i + 1)] = r
        u[ts:ts + len(self.tekst)] = self.tekst
        return bytes(u)


def runs_in_tegel(c, idx, blk, naam, pagina=None):
    t = T.Tile(pagina(blk)) if pagina else T.tile_of(c, idx, blk)
    segs = [s for s in t.segs() if (t.name(s) or "") == naam.decode("latin-1")]
    if not segs:
        raise Fout(f"geen segmenten met naam {naam!r} in {blk:#x}")
    runs = []
    for s in segs:
        if runs and s == runs[-1][0] + 32 * runs[-1][1]:
            runs[-1][1] += 1
        else:
            runs.append([s, 1])
    return runs


def bladeren(c, idx, doel, pagina=None, alleen=None):
    """Alle 0x0F-bladeren naar pagina doel: [(blk0f, off, letter, T0-index, aantal)].
    alleen: de 0x0F-blokken die doel noemen (bijv. uit de ptrscan-cache); standaard alle 0x0F-pagina's."""
    ptr = (doel << 8) | idx[doel][3]
    uit = []
    for b, r in sorted(idx.items()):
        if r[1] != 0x0f or (alleen is not None and b not in alleen):
            continue
        v = pagina(b) if pagina else TI.unpack_page(c, idx, b)[1]
        pat = struct.pack(">I", ptr)
        o = v.find(pat, 8)
        while o >= 0:
            if (o - 8) % 2 == 0 and v[o + 5] == 1:
                off, n = h(v, o + 6), h(v, o + 8)
                if off >= KOP and (off - KOP) % R0 == 0:
                    uit.append((b, o, chr(v[o + 4]), (off - KOP) // R0, n))
            o = v.find(pat, o + 1)
    return uit


def dekking(p, bl):
    return {(b, o): [p.naam(i) for i in range(s, s + n)] for b, o, l, s, n in bl}


def voeg_toe(c, idx, tegel, naam, pag, pagina=None, kandidaten_0f=None, log=print):
    """Zet straatnaam `naam` (bytes, HERE-schrijfwijze) van tegel `tegel` in 0x0E-pagina `pag` + 0x0F-blad.
    pagina: blok -> huidige uitgepakte inhoud (overlay, bijv. de herbouwde tegel); standaard uit het image.
    kandidaten_0f: 0x0F-blokken die pag noemen (bijv. uit de ptrscan-cache); standaard alle 0x0F-pagina's.
    Geeft (wijzigingen {blok: uitgepakt}, controle) of gooit Fout. controle(c2, idx) controleert na het schrijven."""
    pagina = pagina or (lambda b: TI.unpack_page(c, idx, b)[1])
    if idx[pag][1] != 0x0e or idx[pag][2] >> 8 != 2:
        raise Fout(f"{pag:#x} is geen zlib-pagina van type 0x0e (0x01-stadslijsten: geen encoder)")
    # 1. runs in de wegtegel
    runs = runs_in_tegel(c, idx, tegel, naam, pagina)
    log(f"{tegel:#x}: {naam.decode()} = runs {[(hex(s), n) for s, n in runs]}")

    # 2. 0x0E-pagina parsen + round-trip
    u = pagina(pag)
    p = Pagina0e(u)
    if p.bouw(len(u)) != u:
        raise Fout("round-trip van de 0x0E-pagina is niet byte-identiek: stop")
    log(f"{pag:#x}: T0 {len(p.t0)}, T1 {len(p.t1)}, T2 {len(p.t2)}, tekst {len(p.tekst)} B; round-trip identiek")
    if any(p.naam(i) == naam for i in range(len(p.t0))):
        raise Fout(f"{naam!r} staat al in {pag:#x}")

    # 3. 0x0F-blad kiezen
    bl = bladeren(c, idx, pag, pagina, kandidaten_0f)
    oud_dek = dekking(p, bl)
    letter = chr(TI.sorteer(naam)[0])
    kand = []
    for b, o, l, s, n in bl:
        if l != letter:
            continue
        if any(struct.unpack_from(">I", r, 0x10)[0] >> 8 == tegel
               for x in range(s, s + n) for r in p.links(x)[0]):
            kand.append((b, o, l, s, n))
    if len(kand) != 1:
        raise Fout(f"verwacht precies 1 0x0F-blad '{letter}' met links naar {tegel:#x}, gevonden {len(kand)}")
    b0f, o0f, _, s, n = kand[0]
    sleutel = TI.sorteer(naam)
    i = s
    while i < s + n and TI.sorteer(p.naam(i)) <= sleutel:
        i += 1
    log(f"0x0F-blad {b0f:#x}+{o0f:#x} '{letter}': T0[{s}..{s + n - 1}] "
          f"{p.naam(s).decode('latin-1')!r} .. {p.naam(s + n - 1).decode('latin-1')!r}; invoegen op T0[{i}] "
          f"(na {p.naam(i - 1).decode('latin-1')!r}, vóór {p.naam(i).decode('latin-1') if i < len(p.t0) else '-'!r})")
    for b, o, l, ss, nn in bl:
        if (b, o) != (b0f, o0f) and ss < i < ss + nn:
            raise Fout(f"ander blad {b:#x}+{o:#x} omvat de invoegplek: niet ondersteund")

    # 4. nieuwe records
    sjabloon = next(r for k in range(len(p.t0)) for r in p.links(k)[0]
                    if struct.unpack_from(">I", r, 0x10)[0] >> 8 == tegel)
    oud = [(p.naam(k), p.t0[k][1], p.t0[k][2], p.plaats(k), p.links(k)) for k in range(len(p.t0))]
    j = p.t0[i - 1][4] + 1                                   # T1 direct na die van de vorige rij
    k = max(q + m for q, m, _, _ in p.t1[:j])                 # T2 direct na de dekking van T1[:j]
    if any(q < k for q, _, _, _ in p.t1[j:]):
        raise Fout("T1 na de invoegplek begint vóór het einde van de vorige dekking: niet ondersteund")
    t2n = []
    for so, cnt in runs:
        r = bytearray(sjabloon)
        struct.pack_into(">HHHHIHH", r, 8, 0x7fff, 0x7fff, 0x7fff, 0x7fff,
                         struct.unpack_from(">I", sjabloon, 0x10)[0], so, cnt)
        t2n.append(bytes(r))
    for rec in p.t1:
        if rec[0] >= k:
            rec[0] += len(t2n)
    p.t2[k:k] = t2n
    for rec in p.t0:
        if rec[4] >= j:
            rec[4] += 1
    p.t1.insert(j, [k, len(t2n), 0, b"\0\0"])
    A = len(p.tekst)
    p.tekst += naam + b"\0"
    p.t0.insert(i, [A, 0, p.t0[i - 1][2], None, j])
    u2 = p.bouw(len(u))

    # 5. controles 0x0E
    q = Pagina0e(u2)
    nieuw = [(q.naam(x), q.t0[x][1], q.t0[x][2], q.plaats(x), q.links(x)) for x in range(len(q.t0))]
    fouten = []
    if nieuw[:i] + nieuw[i + 1:] != oud:
        fouten.append("oude T0-rijen veranderd")
    if nieuw[i][0] != naam or [r[0x14:] for r in nieuw[i][4][0]] != [struct.pack(">HH", so, cnt) for so, cnt in runs]:
        fouten.append("nieuwe rij klopt niet")
    vorige = 0
    for x, (qq, m, _, _) in enumerate(q.t1):
        if qq < vorige:
            fouten.append(f"T1[{x}] daalt")
        vorige = qq
    if max(qq + m for qq, m, _, _ in q.t1) != len(q.t2) or q.t1[0][0] != 0:
        fouten.append("T1 dekt T2 niet precies")
    blad = [TI.sorteer(q.naam(x)) for x in range(s, s + n + 1)]
    if blad != sorted(blad):
        fouten.append("blad niet gesorteerd")
    t = T.Tile(pagina(tegel))
    for so, cnt in runs:
        if not (t.p4 <= so < t.p4 + 32 * t.n4 and (so - t.p4) % 32 == 0) or \
                any(t.name(so + 32 * z) != naam.decode("latin-1") for z in range(cnt)):
            fouten.append(f"run {so:#x}/{cnt} wijst niet naar {naam!r}")

    # 6. 0x0F bijwerken + controleren
    pag0f = {}
    for b, o, l, ss, nn in bl:
        if (b, o) == (b0f, o0f):
            nn2, ss2 = nn + 1, ss
        elif ss >= i:
            nn2, ss2 = nn, ss + 1
        else:
            continue
        if b not in pag0f:
            pag0f[b] = bytearray(pagina(b))
        struct.pack_into(">HH", pag0f[b], o + 6, KOP + R0 * ss2, nn2)
    gewijzigd = sum(1 for b, o, l, ss, nn in bl if ss >= i and (b, o) != (b0f, o0f))
    nieuw_bl = [(b, o, l, ((h(pag0f[b], o + 6) - KOP) // R0 if b in pag0f else ss),
                 (h(pag0f[b], o + 8) if b in pag0f else nn)) for b, o, l, ss, nn in bl]
    nd = dekking(q, nieuw_bl)
    for key, namen in oud_dek.items():
        verwacht = namen
        if key == (b0f, o0f):
            verwacht = [q.naam(x) for x in range(s, s + n + 1)]
            if sorted(set(verwacht)) != sorted(set(namen + [naam])):
                fouten.append("gekozen blad dekt niet oud + nieuw")
        elif nd[key] != verwacht:
            fouten.append(f"blad {key[0]:#x}+{key[1]:#x} dekt andere namen")
    log(f"0x0E: rij {i} + T1[{j}] + {len(t2n)} T2 op [{k}]; tekst +{len(naam) + 1} B; "
          f"0x0F: {len(bl)} bladeren, 1 aantal +1, {gewijzigd} verschoven")
    if fouten:
        raise Fout("FOUT: " + "; ".join(fouten))
    for b, v in list(pag0f.items()) + [(pag, u2)]:
        try:
            _, _, zl = patchimg.pack(b, v, idx)
            log(f"  {b:#x}: zlib {zl}/{idx[b][3] * 512 - 8} B (vrij {idx[b][3] * 512 - 8 - zl})")
        except ValueError as e:
            raise Fout(f"PAST NIET: {e}")
    log("controles vóór schrijven: in orde")
    wijz = {pag: u2, **{b: bytes(v) for b, v in pag0f.items()}}

    def controle(c2, idx2, pagina2=None):
        pagina2 = pagina2 or (lambda b: TI.unpack_page(c2, idx2, b)[1])
        r = Pagina0e(pagina2(pag))
        ok = [(r.naam(x), r.t0[x][1], r.t0[x][2], r.plaats(x), r.links(x)) for x in range(len(r.t0))] == nieuw
        nb = []
        for b, o, l, ss, nn in nieuw_bl:
            v = pagina2(b)
            nb.append((b, o, l, (h(v, o + 6) - KOP) // R0, h(v, o + 8)))
        return ok and dekking(r, nb) == nd
    return wijz, controle


def kies_pagina(c, idx, tegel, naam, kandidaten_0e, pagina=None, kandidaten_0f=None):
    """Kies de 0x0E-stadslijst voor een nieuwe naam. Kandidaten: zlib-0x0E-pagina's die naar de tegel linken en
    daarin precies één 0x0F-blad met de beginletter van de naam waarvan rijen al naar deze tegel linken. Een
    stadslijst kan over meerdere pagina's verdeeld zijn (en een pagina bevat lijsten van meerdere plaatsen),
    dus de keuze valt op het blad met de meeste rijen naar deze tegel. Geeft (pagina, uitleg) of gooit Fout."""
    pagina = pagina or (lambda b: TI.unpack_page(c, idx, b)[1])
    letter = chr(TI.sorteer(naam)[0])
    goed, uitleg = [], []
    naar_tegel = lambda p, k: any(struct.unpack_from(">I", r, 0x10)[0] >> 8 == tegel for r in p.links(k)[0])
    for pag in sorted(set(kandidaten_0e)):
        if idx[pag][2] >> 8 != 2:
            uitleg.append(f"{pag:#x}: 0x01 (geen encoder)"); continue
        try:
            p = Pagina0e(pagina(pag))
        except Fout as e:
            uitleg.append(f"{pag:#x}: {e}"); continue
        bl = bladeren(c, idx, pag, pagina, kandidaten_0f(pag) if kandidaten_0f else None)
        kand = [(sum(1 for k in range(x[3], x[3] + x[4]) if naar_tegel(p, k)), x) for x in bl if x[2] == letter]
        kand = [(n, x) for n, x in kand if n]
        if len(kand) == 1:
            goed.append((kand[0][0], pag))
        if kand:
            uitleg.append(f"{pag:#x}: {len(kand)} blad/bladen '{letter}' met rijen naar de tegel ({[n for n, _ in kand]})")
    if not goed:
        raise Fout(f"geen 0x0E-stadslijst met een '{letter}'-blad naar {tegel:#x} ({'; '.join(uitleg[:6]) or 'geen kandidaten'})")
    goed.sort(reverse=True)
    if len(goed) > 1 and goed[0][0] == goed[1][0]:
        raise Fout(f"twee stadslijsten even sterk ({goed[0][1]:#x}, {goed[1][1]:#x}): keuze niet eenduidig")
    return goed[0][1], uitleg


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", required=True)
    ap.add_argument("--out")
    ap.add_argument("--tegel", required=True)
    ap.add_argument("--naam", required=True, help="HERE-schrijfwijze (kleine letters, ß -> ss)")
    ap.add_argument("--pagina", required=True, help="0x0E-pagina met de stadslijst")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    tegel, pag, naam = int(a.tegel, 16), int(a.pagina, 16), a.naam.encode("latin-1")
    c, idx = CPR(a.src), {r[0]: r for r in index_voor(a.src)}
    try:
        wijz, controle = voeg_toe(c, idx, tegel, naam, pag)
    except Fout as e:
        sys.exit(str(e))
    if a.dry or not a.out:
        print("--dry: niets geschreven")
        return
    patchimg.schrijf(a.src, a.out, wijz, idx=idx)
    ok = controle(CPR(a.out), idx)
    print("controle na schrijven:", "in orde" if ok else "FOUT")
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
