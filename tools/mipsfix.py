"""Maakt een OS-9000/MIPS-module leesbaar voor Ghidra (MIPS:BE:32:default).

Schrijft altijd naar een NIEUW uitvoerbestand (weigert als dat het invoerbestand is);
het origineel wordt alleen gelezen. Elke patch komt in <uitvoer>.log (offset, oud
woord, nieuw woord, reden). Gevallen die bewust NIET gepatcht zijn staan er ook in,
met de reden en de betrokken instructiewoorden.

1. mult/multu met drie operanden (altijd)
   De MK4-CPU (V_2/RR-firmware) gebruikt de drie-operand-vorm van mult/multu
   (SPECIAL, funct 0x18/0x19, met rd != 0: rd = lo(rs*rt), zoals bij TX39/R4650).
   Ghidra ziet dat als ongeldige instructie en kapt de functie af (halt_baddata).
   We vervangen ze door MIPS32 `mul rd,rs,rt` (SPECIAL2 funct 0x02): de lage 32 bits
   zijn voor signed en unsigned gelijk. HI/LO worden dan niet meer gezet; code die
   daarna mfhi/mflo leest wordt dus onnauwkeurig gedecompileerd (zeldzaam).

2. sprongen naar een delay slot (optie --ds)
   Ultra C laat een branch B (op A, eigen slot S op A+4) springen naar T, waarbij T
   de delay slot is van een andere sprong J op T-4. Uitgevoerd wordt dan: I=[T] en
   daarna T+4. Ghidra kan een instructie niet tegelijk als delay slot en als
   blokbegin gebruiken en geeft de functie op. Exacte herschrijvingen:
     a. I is nop:          B -> T          wordt  B -> T+4                (S blijft)
     c. I = `lui rX,0`, [T+4] = `addu rX,rX,gp`, J springt altijd weg (b/j/jr) en
        niets springt rechtstreeks naar T+4:
                           [T+4]           wordt  `addu rX,zero,gp`  (rX = gp, zoals
                                                   via T; T+4 is alleen via T bereikbaar)
                           elke B -> T     wordt  B -> T+4                (S blijft)
     b. S is nop:          B -> T ; nop    wordt  Blikely -> T+4 ; I
        De likely-vorm voert zijn slot alleen uit als de sprong genomen wordt, dus
        bij niet-nemen gebeurt er (net als met de nop) niets extra's. Bij een sprong
        die altijd genomen wordt (beq x,x / bgez zero / bal) blijft de opcode gelijk.
   Controles vooraf (anders alleen loggen): I is geen sprong (geen PC-relatieve
   instructie wordt verplaatst), B staat niet zelf in een delay slot, A en T liggen
   niet in een switch-tabel, bij b is A+4 geen sprong- of switch-doel, bij c is T+4
   geen sprong- of switch-doel, de nieuwe offset past. Switch-tabellen (PIC-patroon
   bal .+8 / lw / jr ra) worden herkend zodat hun doelen meetellen.
   B -> T met S != nop en zonder patroon c zou een extra instructieplek vragen:
   alleen gelogd ("NIET GEPATCHT").

Gebruik: python3 tools/mipsfix.py [--ds] <module> <uitvoer>"""
import sys, struct

NOP = 0
GP = 28
LIKELY = {4: 0x14, 5: 0x15, 6: 0x16, 7: 0x17}          # beq bne blez bgtz -> ...l
LIKELY_RI = {0: 2, 1: 3, 0x10: 0x12, 0x11: 0x13}       # bltz bgez bltzal bgezal -> ...l
NAMES = {4: "beq", 5: "bne", 6: "blez", 7: "bgtz",
         0x14: "beql", 0x15: "bnel", 0x16: "blezl", 0x17: "bgtzl"}
NAMES_RI = {0: "bltz", 1: "bgez", 2: "bltzl", 3: "bgezl",
            0x10: "bltzal", 0x11: "bgezal", 0x12: "bltzall", 0x13: "bgezall"}


def fix(d):
    """Drie-operand-mult/multu -> mul. Geeft (bytes, aantal, logregels)."""
    d = bytearray(d)
    n = 0
    log = []
    for o in range(0, len(d) - 3, 4):
        w = struct.unpack_from(">I", d, o)[0]
        if w >> 26 == 0 and (w & 0x3f) in (0x18, 0x19) and (w >> 11) & 31 and not (w >> 6) & 31:
            nw = 0x70000002 | (w & 0x03fff800)
            struct.pack_into(">I", d, o, nw)
            log.append(f"{o:#08x} {w:08x} -> {nw:08x} mult3: drie-operand-mult{'u' if w & 1 else ''} -> mul")
            n += 1
    return bytes(d), n, log


def branch(w, a):
    """(naam, doel) voor PC-relatieve branches (incl. bal/bgezal) en j;
    (naam, None) voor jal/jr/jalr; anders None."""
    op = w >> 26
    rt = (w >> 16) & 31
    off = ((w & 0xffff) ^ 0x8000) - 0x8000
    t = a + 4 + (off << 2)
    if op in NAMES:
        return NAMES[op], t
    if op == 1 and rt in NAMES_RI:
        return NAMES_RI[rt], t
    if op == 2:
        return "j", ((a + 4) & 0xf0000000) | ((w & 0x3ffffff) << 2)
    if op == 3:
        return "jal", None
    if op == 0 and (w & 0x3f) in (8, 9):
        return ("jr" if w & 0x3f == 8 else "jalr"), None
    return None


def always_taken(w):
    op, rs, rt = w >> 26, (w >> 21) & 31, (w >> 16) & 31
    return (op in (4, 0x14) and rs == rt) or (op == 1 and rs == 0 and rt in (1, 3, 0x11, 0x13)) \
        or op == 2 or (op == 0 and (w & 0x3f) == 8)


def switches(W):
    """PIC-switch-patroon van Ultra C: sltiu r,x,N ... bal .+8 ... lw x,OFF(x) ... jr ra.
    Geeft (tabelwoorden, doelen) als verzamelingen byte-offsets."""
    tab, tg = set(), set()
    for i, w in enumerate(W):
        if w != 0x04110001:                      # bal .+8
            continue
        n = None
        for k in range(1, 5):                    # sltiu ervoor zoeken
            v = W[i - k] if i - k >= 0 else 0
            if v >> 26 == 0x0b:
                n = v & 0xffff
                break
        lw = None
        for k in range(1, 6):
            v = W[i + k] if i + k < len(W) else 0
            if v >> 26 == 0x23 and ((v >> 21) & 31) == ((v >> 16) & 31):
                lw = ((v & 0xffff) ^ 0x8000) - 0x8000
                break
        if n is None or lw is None or n > 4096:
            continue
        base = (i + 2) * 4
        t0 = base + lw
        if t0 & 3 or not 0 <= t0 <= len(W) * 4 - 4 * n:
            continue
        for e in range(n):
            tab.add(t0 + 4 * e)
            off = struct.unpack(">i", struct.pack(">I", W[t0 // 4 + e]))[0]
            tg.add(base + off)
    return tab, tg


def fix_ds(d):
    """Sprongen naar delay slots herschrijven (zie module-docstring).
    Geeft (bytes, aantal herschreven sprongen, logregels)."""
    d = bytearray(d)
    N = len(d) // 4
    W = [struct.unpack_from(">I", d, 4 * i)[0] for i in range(N)]
    tab, swt = switches(W)
    B = [None if 4 * i in tab else branch(W[i], 4 * i) for i in range(N)]
    targets = {}
    for i, b in enumerate(B):
        if b and b[1] is not None and 0 <= b[1] < 4 * N:
            targets.setdefault(b[1], []).append(4 * i)
    alltg = set(targets) | swt
    log, todo, nbr = [], {}, 0

    def put(a, nw, why):
        assert a not in todo or todo[a][0] == nw, f"conflict op {a:#x}"
        todo[a] = (nw, why)

    def retarget(w, a, t):
        off = (t - (a + 4)) >> 2
        if not -0x8000 <= off <= 0x7fff:
            return None
        return (w & 0xffff0000) | (off & 0xffff)

    for t in sorted(targets):
        if not (4 <= t < 4 * N - 4) or t & 3 or 4 * (t // 4 - 1) in tab:
            continue
        jt = B[t // 4 - 1]
        if not jt or t in tab:                    # T is geen delay slot
            continue
        J, I, I2 = W[t // 4 - 1], W[t // 4], W[t // 4 + 1]
        srcs = [a for a in targets[t] if a // 4 - 1 < 0 or not B[a // 4 - 1]]
        for a in targets[t]:
            if a not in srcs:
                log.append(f"{a:#08x} -> {t:#x} OVERGESLAGEN: B staat zelf in een delay slot")
        if B[t // 4]:
            for a in srcs:
                log.append(f"{a:#08x} -> {t:#x} OVERGESLAGEN: instructie op T is een sprong ({I:08x})")
            continue
        rx = (I >> 16) & 31
        pat_c = (I >> 21) == (0x0f << 5) and (I & 0xffff) == 0 and rx \
            and I2 & 0xfc0007ff == 0x21 and (I2 >> 11) & 31 == rx \
            and {(I2 >> 21) & 31, (I2 >> 16) & 31} == {rx, GP} \
            and always_taken(J) and t + 4 not in alltg
        if pat_c:
            nI2 = (GP << 16) | (rx << 11) | 0x21     # addu rX,zero,gp
            put(t + 4, nI2, f"ds-c: [T+4] na lui {rx},0 op {t:#x}: addu r{rx},r{rx},gp -> addu r{rx},zero,gp")
        for a in srcs:
            i = a // 4
            w, S, name = W[i], W[i + 1], B[i][0]
            if I == NOP or pat_c:
                nw = retarget(w, a, t + 4)
                if nw is None:
                    log.append(f"{a:#08x} -> {t:#x} OVERGESLAGEN: offset past niet")
                    continue
                k = "a" if I == NOP else "c"
                put(a, nw, f"ds-{k}: {name} naar delay slot {t:#x} (van {jt[0]} op {t-4:#x}) -> {t+4:#x}")
                nbr += 1
                continue
            if S != NOP:
                log.append(f"{a:#08x} -> {t:#x} NIET GEPATCHT: slot van {name} is geen nop "
                           f"(B={w:08x} S={S:08x} J={J:08x} I={I:08x} [T+4]={I2:08x})")
                continue
            if a + 4 in alltg:
                log.append(f"{a:#08x} -> {t:#x} OVERGESLAGEN: slot {a+4:#x} is zelf een sprongdoel")
                continue
            op, rt = w >> 26, (w >> 16) & 31
            if always_taken(w) or op in NAMES and op >= 0x14 or (op == 1 and rt in (2, 3, 0x12, 0x13)):
                nw = w
            elif op in LIKELY:
                nw = (LIKELY[op] << 26) | (w & 0x03ffffff)
            elif op == 1 and rt in LIKELY_RI:
                nw = (w & 0xffe0ffff) | (LIKELY_RI[rt] << 16)
            else:
                log.append(f"{a:#08x} -> {t:#x} OVERGESLAGEN: geen likely-vorm voor {name}")
                continue
            nw = retarget(nw, a, t + 4)
            if nw is None:
                log.append(f"{a:#08x} -> {t:#x} OVERGESLAGEN: offset past niet")
                continue
            put(a, nw, f"ds-b: {name} naar delay slot {t:#x} (van {jt[0]} op {t-4:#x}) -> {branch(nw, a)[0]} {t+4:#x}")
            put(a + 4, I, f"ds-b: slot van {a:#x} krijgt I van {t:#x} (was nop)")
            nbr += 1
    for a, (nw, why) in todo.items():
        log.append(f"{a:#08x} {W[a // 4]:08x} -> {nw:08x} {why}")
        struct.pack_into(">I", d, a, nw)
    log.sort()
    return bytes(d), nbr, log


if __name__ == "__main__":
    args = [x for x in sys.argv[1:] if not x.startswith("--")]
    if len(args) != 2:
        sys.exit(__doc__)
    src, dst = args
    import os
    if os.path.exists(dst) and os.path.samefile(src, dst):
        sys.exit("uitvoer mag niet het invoerbestand zijn")
    d, n, log = fix(open(src, "rb").read())
    print(f"{n} drie-operand-mult/multu vervangen")
    if "--ds" in sys.argv:
        d, m, log2 = fix_ds(d)
        log += log2
        skip = sum(" NIET GEPATCHT" in x or " OVERGESLAGEN" in x for x in log2)
        print(f"{m} sprongen naar delay slots herschreven, {skip} gelogd zonder patch")
    with open(dst, "wb") as f:
        f.write(d)
    with open(dst + ".log", "w") as f:
        f.write("\n".join(log) + "\n")
    print(f"log: {dst}.log")
