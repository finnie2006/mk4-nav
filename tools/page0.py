"""Parser voor paginatype 0x00 (wegtegels, sectie id 1). Werkt voor ruwe, zlib- (0x02) en
0x01-pagina's (die laatste via tools/dec01.py).

Indeling (zie notes/FORMAT.md, "Wegtegel type 0x00"):
  0x08..0x43  15 x (u16 offset, u16 aantal) -> tabellen P0..P14
  0x44        bbox: s32 x0, y0, x1, y1 (globale eenheden)
  P3  klassen: aantal+1 x (u16 lijn-offset, u16 knoop-offset)
  P4  lijnen:  aantal+1 x 32 bytes (laatste = sentinel)
  P5  lokale knopen: 8 bytes (u16 x, u16 y, ...)
  P6  randknopen: 16 bytes (u16 x, u16 y, u32 ?, u32 buurpagina, u16 offset, u16 ?)
  P7  vertices: 6 bytes (u16 x, u16 y, u16 ?)
"""
import struct, zlib, sys, os
sys.path.insert(0, os.path.dirname(__file__))
from cpr import CPR


def s32(v): return v - (1 << 32) if v >> 31 else v


def load(c, blk, n, comp):
    raw = c.read(blk * 512, n * 512)
    if comp >> 8 == 2:
        return raw[:8] + zlib.decompress(raw[8:])
    if comp >> 8 == 0:
        return raw
    if comp >> 8 == 1:
        from dec01 import decode0
        return bytes(decode0(raw)[0])
    raise ValueError(f"compressie {comp:#x} niet ondersteund")


class Page0:
    def __init__(self, u):
        self.u = u
        self.tab = [struct.unpack_from(">HH", u, 8 + 4 * i) for i in range(15)]
        self.bbox = tuple(s32(v) for v in struct.unpack_from(">IIII", u, 0x44))
        x0, y0, x1, y1 = self.bbox
        self.size = x1 - x0

    def classes(self):
        off, n = self.tab[3]
        return [struct.unpack_from(">HH", self.u, off + 4 * i) for i in range(n + 1)]

    def lines(self):
        """Lijst van dicts met begin-/eindknoop-offset en vertexbereik."""
        off, n = self.tab[4]
        recs = [self.u[off + 32 * i: off + 32 * i + 32] for i in range(n + 1)]
        out = []
        for i in range(n):
            a, b, v0 = struct.unpack_from(">HHH", recs[i])
            v1 = struct.unpack_from(">H", recs[i + 1], 4)[0]
            out.append(dict(off=off + 32 * i, start=a, end=b, v0=v0, v1=v1, raw=recs[i]))
        return out

    def node(self, off):
        """(x, y, soort) van een knoop op offset off (P5 = lokaal, P6 = rand)."""
        x, y = struct.unpack_from(">HH", self.u, off)
        p6, n6 = self.tab[6]
        return x, y, ("rand" if p6 <= off < p6 + 16 * n6 else "lokaal")

    def verts(self, v0, v1):
        return [struct.unpack_from(">HH", self.u, o) for o in range(v0, v1, 6)]

    def polylines(self):
        """Per lijn: lijst van lokale (x, y) inclusief begin- en eindknoop."""
        out = []
        for ln in self.lines():
            s = self.node(ln["start"])[:2]; e = self.node(ln["end"])[:2]
            out.append([s] + self.verts(ln["v0"], ln["v1"]) + [e])
        return out


if __name__ == "__main__":
    c = CPR()
    blk = int(sys.argv[1], 16)
    from walk import load as load_idx
    r = [r for r in load_idx() if r[0] == blk][0]
    p = Page0(load(c, *r[0:1], r[3], r[2]))
    print("tabellen", [(hex(o), n) for o, n in p.tab])
    print("bbox", p.bbox, "grootte", hex(p.size))
    for pl in p.polylines()[:10]:
        print(pl)
