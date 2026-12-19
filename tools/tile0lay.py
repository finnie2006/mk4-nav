#!/usr/bin/env python3
"""Lay-out van een uitgepakte wegtegel (type 0x00): pointercatalogus, herbouw met ingevoegde
records en een validator. Zie notes/FORMAT.md, "Test D".

  python3 tools/tile0lay.py check 599d56 [...]        # valideer tegels (pointers, secties, opvulling)
  python3 tools/tile0lay.py check --sample 300         # schijfbrede steekproef
  python3 tools/tile0lay.py roundtrip --sample 300     # herbouw zonder wijziging = byte-identiek?

Pointercatalogus (absolute offsets in de uitgepakte tegel; 0 = geen). Op onze schijf getoetst
(steekproef van 120 tegels, zie FORMAT.md), oorspronkelijk uit OpenCarin tile00.py (03-road-network.md §6.7):
  S0  +0 tekst, +4 S14             S1  +0 +2 tekst, +4 S0, +6 +8 S14
  S2  +0 +2 tekst, +4 S1, +6 S14, +8 S14 (stadsdeellijst; 4 = geen lijst, in tegels zonder stadsdelen)
  S3  +0 S4, +2 S5  (aantal+1 records; de laatste = einden)
  S4  +0 +2 knoop (S5 of S6), +4 S7, +6 +8 S4, +0x12 S10, +0x14 S12, +0x16 S13, +0x1a S2, +0x1e S11
      (aantal+1 records; de sentinel heeft alleen de einden van S7/S10/S12/S13/S11)
  S5, S6  +4 S4                     S10, S13  +4 S4 als u32 +0 = eigen BLOCK_ID
  S11 +0 +2 tekst                   S14 +0 tekst
Fysieke volgorde: 0 1 2 3 4 5 6 7 9 8 10 11 12 13 14, dan de tekstblob; elke sectie wordt met
nullen opgevuld tot een veelvoud van 4 (getoetst door `check`).
"""
import argparse, collections, os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

RS = {0: 10, 1: 10, 2: 10, 3: 4, 4: 32, 5: 8, 6: 16, 7: 6, 8: 4, 9: 8, 10: 8, 11: 6, 12: 6, 13: 8, 14: 4}
ORDER = (0, 1, 2, 3, 4, 5, 6, 7, 9, 8, 10, 11, 12, 13, 14)
EXTRA = {3: 1, 4: 1}                  # sentinelrecords die niet in het aantal zitten
TXT = "T"


def h(u, o): return struct.unpack_from(">H", u, o)[0]


class Lay:
    def __init__(self, u, ptr):
        """u = uitgepakte tegel, ptr = eigen BLOCK_ID (blok << 8 | aantal blokken)."""
        self.u = bytes(u)
        self.ptr = ptr
        self.tab = [struct.unpack_from(">HH", u, 8 + 4 * i) for i in range(15)]
        self.nrec = {k: self.tab[k][1] + EXTRA.get(k, 0) for k in range(15)}
        self.start = {k: self.tab[k][0] for k in range(15)}
        self.end = {k: self.start[k] + RS[k] * self.nrec[k] for k in range(15)}
        self.blob = self.end[14]
        e = len(self.u)
        while e > self.blob and self.u[e - 1] == 0:
            e -= 1
        self.blob_end = e                 # laatste niet-nul byte + 1

    # ---- catalogus: (veld-offset, doel) voor alle pointervelden
    def fields(self):
        u = self.u
        F = []
        def rec(k):
            return [self.start[k] + RS[k] * i for i in range(self.nrec[k])]
        for o in rec(0): F += [(o, TXT), (o + 4, 14)]
        for o in rec(1): F += [(o, TXT), (o + 2, TXT), (o + 4, 0), (o + 6, 14), (o + 8, 14)]
        for o in rec(2):
            F += [(o, TXT), (o + 2, TXT), (o + 4, 1), (o + 6, 14)]
            # +8 = begin van de stadsdeellijst in S14 (tekst gelijk aan +2: 13.543/13.543 in 400 tegels);
            # in tegels zonder stadsdelen staat er overal 4 (geen pointer, blijft staan)
            v = struct.unpack_from(">H", u, o + 8)[0]
            if self.start[14] <= v <= self.end[14] and (v - self.start[14]) % 4 == 0:
                F += [(o + 8, 14)]
        for o in rec(3): F += [(o, 4), (o + 2, 5)]
        for o in rec(4):
            F += [(o, "N"), (o + 2, "N"), (o + 4, 7), (o + 6, 4), (o + 8, 4), (o + 0x12, 10),
                  (o + 0x14, 12), (o + 0x16, 13), (o + 0x1a, 2), (o + 0x1e, 11)]
        for o in rec(5): F += [(o + 4, 4)]
        for o in rec(6): F += [(o + 4, 4)]
        for k in (10, 13):
            for o in rec(k):
                if struct.unpack_from(">I", u, o)[0] == self.ptr:
                    F += [(o + 4, 4)]
        for o in rec(11): F += [(o, TXT), (o + 2, TXT)]
        for o in rec(14): F += [(o, TXT)]
        return F

    def node_sec(self, v):
        return 5 if self.start[5] <= v < self.end[5] else 6 if self.start[6] <= v < self.end[6] else None

    # ---- validatie
    def check(self):
        """Geeft (Counter met tellingen, lijst fouten)."""
        u, st, err = self.u, collections.Counter(), []
        # secties: aaneensluitend in ORDER, opgevuld tot 4 met nullen
        pos = self.start[0]
        if pos != 0x74:
            err.append(f"S0 begint op {pos:#x}, niet 0x74")
        for k in ORDER:
            if self.start[k] != pos:
                err.append(f"S{k} begint op {self.start[k]:#x}, verwacht {pos:#x}")
            pos = self.end[k]
            pad = (-pos) % 4
            if k == 14:
                break
            if any(u[pos:pos + pad]):
                err.append(f"opvulling na S{k} is niet nul")
            pos += pad
        st["secties"] += 1
        if self.blob != pos and self.blob != self.end[14]:
            err.append("tekstblob begint niet direct na S14")
        if len(u) % 512:
            err.append(f"lengte {len(u)} is geen veelvoud van 512")
        if struct.unpack_from(">H", u, 6)[0] & 0xff != len(u) // 512:
            st["kop7_anders"] += 1        # bij 0x01-pagina's staat hier iets anders
        # pointers
        for o, tgt in self.fields():
            v = h(u, o)
            if v == 0:
                st["ptr_nul"] += 1
                continue
            if tgt == TXT:
                ok = self.blob <= v < self.blob_end and (v == self.blob or u[v - 1] == 0)
            else:
                k = self.node_sec(v) if tgt == "N" else tgt
                ok = k is not None and self.start[k] <= v <= self.end[k] and (v - self.start[k]) % RS[k] == 0
            st["ptr_ok" if ok else "ptr_fout"] += 1
            if not ok and len(err) < 20:
                err.append(f"pointer op {o:#x} -> {v:#x} ({tgt}) ongeldig")
        # monotone dekkingen in S4 en S3
        p4, n4 = self.tab[4]
        for f, k in ((4, 7), (0x12, 10), (0x14, 12), (0x16, 13), (0x1e, 11)):
            vals = [h(u, p4 + 32 * i + f) for i in range(n4 + 1)]
            if vals != sorted(vals):
                err.append(f"S4 +{f:#x} niet monotoon")
            # sentinel = einde van de doelsectie (zonder opvulling)
            if vals[-1] != self.end[k] - (RS[k] * EXTRA.get(k, 0)):
                err.append(f"S4-sentinel +{f:#x} = {vals[-1]:#x}, einde S{k} = {self.end[k]:#x}")
            st["dekking_ok"] += 1
        s3 = [struct.unpack_from(">HH", u, self.start[3] + 4 * i) for i in range(self.nrec[3])]
        if [a for a, _ in s3] != sorted(a for a, _ in s3) or [b for _, b in s3] != sorted(b for _, b in s3):
            err.append("S3 niet monotoon")
        if s3[-1] != (p4 + 32 * n4, self.end[5]):
            err.append(f"S3-sentinel {s3[-1]} klopt niet")
        if s3[0] != (p4, self.start[5]):
            err.append("S3 begint niet bij S4/S5")
        return st, err

    # ---- herbouw met ingevoegde records
    def rebuild(self, ins=None, blob_extra=b""):
        """ins: {sectie: [(index, record-bytes, groep), ...]}; een record wordt vóór het oude record
        `index` gezet (index = aantal = aan het eind, vóór een eventuele sentinel). `groep` is alleen
        voor S4/S5 nodig: de P3-groep waartoe het nieuwe record hoort.
        Pointervelden in oude records worden omgerekend; velden in nieuwe records worden letterlijk
        overgenomen (gebruik daarna newpos() om ze in te vullen).
        Geeft (nieuwe bytes, mapper) terug; mapper(sectie, oude offset) -> nieuwe offset."""
        ins = {k: sorted(v, key=lambda r: r[0]) for k, v in (ins or {}).items()}
        u = self.u
        recs, newidx = {}, {}
        for k in range(15):
            old = [u[self.start[k] + RS[k] * i: self.start[k] + RS[k] * (i + 1)] for i in range(self.nrec[k])]
            L, ni = [], []
            todo = list(ins.get(k, []))
            for i in range(len(old) + 1):
                while todo and todo[0][0] == i:
                    L.append(bytearray(todo.pop(0)[1])); ni.append(None)
                if i < len(old):
                    ni.append(i); L.append(bytearray(old[i]))
            assert not todo, f"invoegindex buiten S{k}"
            recs[k], newidx[k] = L, ni
        # nieuwe startposities
        start, pos = {}, 0x74
        for k in ORDER:
            start[k] = pos
            pos += RS[k] * len(recs[k])
            if k != 14:
                pos += (-pos) % 4
        blob = pos
        # mapping per sectie: oude recordindex -> nieuwe
        idxmap = {k: {o: n for n, o in enumerate(newidx[k]) if o is not None} for k in range(15)}

        self.ongemapt = []

        def m(k, v):
            if v == 0:
                return 0
            if k == TXT:
                if not self.blob <= v < self.blob_end:
                    self.ongemapt.append((k, v)); return v
                return blob + (v - self.blob)
            if k == "N":
                k = self.node_sec(v)
            if k is None or not self.start[k] <= v <= self.end[k] or (v - self.start[k]) % RS[k]:
                self.ongemapt.append((k, v)); return v      # geen geldige pointer: ongemoeid laten
            i = (v - self.start[k]) // RS[k]
            n = idxmap[k].get(i, len(recs[k]) if i == self.nrec[k] else None)
            return start[k] + RS[k] * n

        def m3(field, v, grp):
            """S3 +0/+2: groepsbegin; nieuw record aan de grens hoort bij de groep met zijn eigen nummer."""
            k = 4 if field == 0 else 5
            i = (v - self.start[k]) // RS[k]
            n = idxmap[k].get(i, None)
            if n is None:                                   # einde (sentinel van S5)
                n = len(recs[k]) - EXTRA.get(k, 0) if i == self.nrec[k] else None
            # schuif terug over nieuwe records direct ervoor die bij deze (of een latere) groep horen
            groups = [g for (_, _, g) in ins.get(k, [])]
            newbefore = [j for j in range(n) if newidx[k][j] is None]
            gi = {j: g for j, g in zip(newbefore, [g for (ix, _, g) in ins.get(k, []) if ix <= i])}
            while n > 0 and newidx[k][n - 1] is None and gi.get(n - 1, -1) >= grp:
                n -= 1
            return start[k] + RS[k] * n

        out = bytearray(u[:0x74])
        F = self.fields()
        fieldsets = collections.defaultdict(list)
        for o, tgt in F:
            k = next(k for k in range(15) if self.start[k] <= o < self.end[k])
            i, r = divmod(o - self.start[k], RS[k])
            fieldsets[(k, i)].append((r, tgt))
        for k in range(15):
            for n, i in enumerate(newidx[k]):
                if i is None:
                    continue
                rb = recs[k][n]
                for r, tgt in fieldsets.get((k, i), ()):
                    v = h(u, self.start[k] + RS[k] * i + r)
                    if k == 3:
                        nv = m3(r, v, i) if v else 0
                    else:
                        nv = m(tgt, v)
                    struct.pack_into(">H", rb, r, nv)
        for k in ORDER:
            assert len(out) == start[k], (k, len(out), start[k])
            for rb in recs[k]:
                out += rb
            if k != 14:
                out += b"\0" * ((-len(out)) % 4)
        out += u[self.blob:self.blob_end] + blob_extra
        # tabel bijwerken
        for k in range(15):
            struct.pack_into(">HH", out, 8 + 4 * k, start[k], len(recs[k]) - EXTRA.get(k, 0))
        size = max(len(u), -(-len(out) // 512) * 512)   # nooit kleiner dan het origineel
        out += b"\0" * (size - len(out))
        newpos = {k: [start[k] + RS[k] * n for n, i in enumerate(newidx[k]) if i is None] for k in range(15)}
        return out, m, newpos


def own_ptr(idx, blk):
    return (blk << 8) | idx[blk][3]


def main():
    import random
    from cpr import CPR
    from walk import load as load_idx
    import tile0edit as T
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("check", "roundtrip"))
    ap.add_argument("blk", nargs="*")
    ap.add_argument("--sample", type=int)
    ap.add_argument("--seed", type=int, default=11)
    a = ap.parse_args()
    c, idx = CPR(), {r[0]: r for r in load_idx()}
    L = [int(b, 16) for b in a.blk]
    if a.sample:
        L += random.Random(a.seed).sample(sorted(b for b, r in idx.items() if r[1] == 0), a.sample)
    tot, nerr = collections.Counter(), collections.Counter()
    for b in L:
        lay = Lay(T.tile_of(c, idx, b).u, own_ptr(idx, b))
        if a.cmd == "check":
            st, err = lay.check()
            tot.update(st)
            for e in err:
                nerr[e.split(" ")[0] + " " + e.split(" ")[1]] += 1
            if err and len(L) <= 5:
                print(f"{b:#x}:", err[:10])
        else:
            nu, _, _ = lay.rebuild()
            same = bytes(nu[8:]) == lay.u[8:] if len(nu) == len(lay.u) else False
            tot["identiek" if same else "anders"] += 1
            if not same and nerr["toon"] < 3:
                nerr["toon"] += 1
                d = [i for i in range(min(len(nu), len(lay.u))) if nu[i] != lay.u[i]]
                print(f"{b:#x}: lengte {len(lay.u)} -> {len(nu)}, eerste verschillen {[hex(i) for i in d[:6]]}")
    print(dict(tot))
    if nerr:
        print("fouten:", dict(nerr))


if __name__ == "__main__":
    main()
