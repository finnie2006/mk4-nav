"""Aanroepgraaf uit ruwe OS-9000/MIPS-modulebytes: herkent
   lui at,hi ; addiu at,at,lo ; addu at,at,s8 ; jalr at   (doel = S8 + (hi<<16) + lo)
   en bal (PC-relatieve aanroep, gebruikt voor nabije functies).
Gebruik: python3 tools/os9calls.py <module> [doel-hex ...]  (zonder doel: top-aangeroepen)"""
import sys, struct, collections
S8 = 0x7ff8

def calls(d):
    W = [struct.unpack_from(">I", d, o)[0] for o in range(0, len(d) - 3, 4)]
    out = []
    for i in range(len(W) - 3):
        w = W[i]
        if (w & 0xffff0000) == 0x24210000:                    # addiu at,at,lo
            lo = ((w & 0xffff) ^ 0x8000) - 0x8000
            hi = 0
            for k in (1, 2, 3):
                if (W[i - k] & 0xffff0000) == 0x3c010000:      # lui at,hi
                    hi = ((W[i - k] & 0xffff) ^ 0x8000) - 0x8000; break
            if any(W[i + k] == 0x003e0821 for k in (1, 2)):
                out.append((i * 4, (S8 + (hi << 16) + lo) & 0xffffffff))
        elif (w & 0xffff0000) == 0x04110000:                  # bal (PC-relatief)
            out.append((i * 4, i * 4 + 4 + ((((w & 0xffff) ^ 0x8000) - 0x8000) << 2)))
    return out

if __name__ == "__main__":
    d = open(sys.argv[1], "rb").read()
    cs = calls(d)
    if len(sys.argv) > 2:
        for t in sys.argv[2:]:
            t = int(t, 16)
            print(f"aanroepen naar {t:#x}:", [hex(a) for a, x in cs if x == t])
    else:
        for t, n in collections.Counter(x for _, x in cs).most_common(40):
            print(f"{t:#08x} {n}")
