"""Toegang tot de CARiN .cpr-database (DB_0 + DB_1) direct in het disc-image."""
import os
IMG = "/media/finn/Data/nav/High West (DVD5) 2019/High_2019_WE_SC_SL.bin"
DB_START = 477743 * 2048                  # sector van /DB/DB_0
DB_SIZE  = 2147443712 + 1548889600        # DB_0 + DB_1, liggen aaneengesloten
class CPR:
    def __init__(self, img=IMG):
        self.f = open(img, "rb")
    def read(self, off, n):
        assert 0 <= off and off + n <= DB_SIZE
        self.f.seek(DB_START + off); return self.f.read(n)
    def u16(self, off): return int.from_bytes(self.read(off, 2), "big")
    def u32(self, off): return int.from_bytes(self.read(off, 4), "big")
