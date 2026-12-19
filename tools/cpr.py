"""Toegang tot de CARiN .cpr-database (DB_0 + DB_1) direct in het disc-image.

DB_0 en DB_1 vormen samen één logische adresruimte, maar DB_1 begint op logische offset
2**31 (blok 0x400000), NIET direct na DB_0. DB_0 is 2147443712 bytes, dus logische blokken
0x3fffb2..0x3fffff (39936 bytes) bestaan niet. Bewijs: de eerste pagina van DB_1 heeft als
eigen pointer 0x40000022. Op de schijf begint DB_1 op de sector na DB_0 (1024 bytes vulling).
"""
IMG = "/media/finn/Data/nav/High West (DVD5) 2019/High_2019_WE_SC_SL.bin"
DB0_START = 477743 * 2048                 # extent van /DB/DB_0
DB0_SIZE  = 2147443712
DB1_START = 1526300 * 2048                # extent van /DB/DB_1
DB1_SIZE  = 1548889600
DB1_BASE  = 1 << 31                       # logische offset van DB_1
DB_SIZE   = DB1_BASE + DB1_SIZE             # logische grootte (incl. het gat)


def img_offset(off):
    """Byte-offset in het image van logische offset off (niet over een bestandsgrens heen)."""
    if off < DB0_SIZE:
        return DB0_START + off
    if off >= DB1_BASE:
        return DB1_START + off - DB1_BASE
    raise ValueError(f"offset {off:#x} ligt in het gat tussen DB_0 en DB_1")


class CPR:
    def __init__(self, img=IMG):
        self.f = open(img, "rb")

    def _raw(self, off, n):
        if off < DB0_SIZE:
            self.f.seek(DB0_START + off)
        elif off >= DB1_BASE:
            self.f.seek(DB1_START + off - DB1_BASE)
        else:                                  # in het gat tussen DB_0 en DB_1
            return b"\0" * n
        return self.f.read(n)

    def read(self, off, n):
        assert 0 <= off and off + n <= DB_SIZE
        out = b""
        for edge in (DB0_SIZE, DB1_BASE):      # splits over de grenzen heen
            if off < edge < off + n:
                k = edge - off
                out += self._raw(off, k); off += k; n -= k
        return out + self._raw(off, n)

    def u16(self, off): return int.from_bytes(self.read(off, 2), "big")
    def u32(self, off): return int.from_bytes(self.read(off, 4), "big")

    def page(self, ptr):
        """Lees de pagina waar pointer ptr naar wijst: (type, compressie, ruwe bytes)."""
        blk, n = ptr >> 8, ptr & 0xff
        raw = self.read(blk * 512, n * 512)
        assert int.from_bytes(raw[:4], "big") >> 8 == blk, f"geen pagina op blok {blk:#x}"
        return int.from_bytes(raw[4:6], "big"), int.from_bytes(raw[6:8], "big"), raw
