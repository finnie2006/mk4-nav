"""Toegang tot de CARiN .cpr-database (DB_0 + DB_1) direct in het disc-image.

DB_0 en DB_1 vormen samen één logische adresruimte, maar DB_1 begint op logische offset
2**31 (blok 0x400000), NIET direct na DB_0. DB_0 is 2147443712 bytes, dus logische blokken
0x3fffb2..0x3fffff (39936 bytes) bestaan niet. Bewijs: de eerste pagina van DB_1 heeft als
eigen pointer 0x40000022. Op de schijf begint DB_1 op de sector na DB_0 (1024 bytes vulling).

De extents en groottes van DB_0 en DB_1 worden per image uit de ISO 9660-directory (/DB) gelezen
(`iso_db`), zodat een image met een gegroeide DB_1 (verhuisde pagina's achteraan) goed gelezen wordt.
De constanten hieronder zijn de waarden van het origineel (alleen nog als standaard en ter controle).
"""
import struct
IMG = "/media/finn/Data/nav/High West (DVD5) 2019/High_2019_WE_SC_SL.bin"
DB0_START = 477743 * 2048                 # extent van /DB/DB_0
DB0_SIZE  = 2147443712
DB1_START = 1526300 * 2048                # extent van /DB/DB_1
DB1_SIZE  = 1548889600
DB1_BASE  = 1 << 31                       # logische offset van DB_1
DB_SIZE   = DB1_BASE + DB1_SIZE             # logische grootte (incl. het gat)


def iso_dir(f, sector):
    """Records van een ISO 9660-directory op `sector`: {naam: (extent, grootte, byte-offset van het record, isdir)}."""
    f.seek(sector * 2048)
    d = f.read(2048)
    uit, o = {}, 0
    while o < len(d) and d[o]:
        n = d[o]
        ext, grootte = struct.unpack_from("<I", d, o + 2)[0], struct.unpack_from("<I", d, o + 10)[0]
        if struct.unpack_from(">I", d, o + 6)[0] != ext or struct.unpack_from(">I", d, o + 14)[0] != grootte:
            raise ValueError(f"ISO-directoryrecord op sector {sector}+{o}: LE/BE verschillen")
        nl = d[o + 32]
        naam = d[o + 33:o + 33 + nl].split(b";")[0].decode("latin-1")
        uit[naam] = (ext, grootte, sector * 2048 + o, bool(d[o + 25] & 2))
        o += n
    return uit


def iso_db(img):
    """{'DB_0': (extent, grootte, recordoffset), 'DB_1': ..., 'volume': (sectoren, pvd-offset)} uit het image."""
    with open(img, "rb") as f:
        f.seek(16 * 2048)
        pvd = f.read(2048)
        if pvd[0] != 1 or pvd[1:6] != b"CD001":
            raise ValueError(f"{img}: geen ISO 9660-PVD op sector 16")
        vol = struct.unpack_from("<I", pvd, 80)[0]
        root = struct.unpack_from("<I", pvd, 156 + 2)[0]
        db = iso_dir(f, root).get("DB")
        if not db or not db[3]:
            raise ValueError(f"{img}: map /DB niet gevonden")
        recs = iso_dir(f, db[0])
    if "DB_0" not in recs or "DB_1" not in recs:
        raise ValueError(f"{img}: /DB/DB_0 of /DB/DB_1 ontbreekt")
    uit = {k: recs[k][:3] for k in ("DB_0", "DB_1")}
    uit["volume"] = (vol, 16 * 2048 + 80)
    return uit


def img_offset(off):
    """Byte-offset in het image van logische offset off (niet over een bestandsgrens heen)."""
    if off < DB0_SIZE:
        return DB0_START + off
    if off >= DB1_BASE:
        return DB1_START + off - DB1_BASE
    raise ValueError(f"offset {off:#x} ligt in het gat tussen DB_0 en DB_1")


class CPR:
    def __init__(self, img=IMG):
        self.img = img
        self.f = open(img, "rb")
        iso = iso_db(img)
        (e0, self.db0_size, _), (e1, self.db1_size, _) = iso["DB_0"], iso["DB_1"]
        self.db0_start, self.db1_start = e0 * 2048, e1 * 2048
        if self.db0_size > DB1_BASE:
            raise ValueError(f"{img}: DB_0 is groter dan 2**31 bytes")
        self.db_size = DB1_BASE + self.db1_size
        self.n_blokken = self.db_size // 512

    def img_offset(self, off):
        """Byte-offset in dit image van logische offset off."""
        if off < self.db0_size:
            return self.db0_start + off
        if off >= DB1_BASE:
            return self.db1_start + off - DB1_BASE
        raise ValueError(f"offset {off:#x} ligt in het gat tussen DB_0 en DB_1")

    def _raw(self, off, n):
        if off < self.db0_size:
            self.f.seek(self.db0_start + off)
        elif off >= DB1_BASE:
            self.f.seek(self.db1_start + off - DB1_BASE)
        else:                                  # in het gat tussen DB_0 en DB_1
            return b"\0" * n
        return self.f.read(n)

    def read(self, off, n):
        assert 0 <= off and off + n <= self.db_size, f"lezen buiten de database: {off:#x}+{n}"
        out = b""
        for edge in (self.db0_size, DB1_BASE):      # splits over de grenzen heen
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
