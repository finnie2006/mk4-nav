"""Maakt een OS-9000/MIPS-module leesbaar voor Ghidra (MIPS:BE:32:default).

De MK4-CPU (V_2/RR-firmware) gebruikt de drie-operand-vorm van mult/multu
(SPECIAL, funct 0x18/0x19, met rd != 0: rd = lo(rs*rt), zoals bij TX39/R4650).
Ghidra ziet dat als ongeldige instructie en kapt de functie af (halt_baddata).
We vervangen ze door MIPS32 `mul rd,rs,rt` (SPECIAL2 funct 0x02): de lage 32 bits
zijn voor signed en unsigned gelijk. HI/LO worden dan niet meer gezet; code die
daarna mfhi/mflo leest wordt dus onnauwkeurig gedecompileerd (zeldzaam).
Gebruik: python3 tools/mipsfix.py <module> <uitvoer>"""
import sys, struct

def fix(d):
    d = bytearray(d)
    n = 0
    for o in range(0, len(d) - 3, 4):
        w = struct.unpack_from(">I", d, o)[0]
        if w >> 26 == 0 and (w & 0x3f) in (0x18, 0x19) and (w >> 11) & 31 and not (w >> 6) & 31:
            struct.pack_into(">I", d, o, 0x70000002 | (w & 0x03fff800))
            n += 1
    return bytes(d), n

if __name__ == "__main__":
    d, n = fix(open(sys.argv[1], "rb").read())
    open(sys.argv[2], "wb").write(d)
    print(f"{n} drie-operand-mult/multu vervangen")
