"""Analyse van compressie 0x01 op een steekproef van type-0x00-pagina's.

Gebruik: python3 tools/an01.py [aantal=40] [seed=1]
Toont: verdeling nn, entropie, ratio's, kop/tabelstructuur en vergelijking met de
verwachte (uitgepakte) tabelgroottes uit de kop (zelfde indeling als tools/page0.py).
"""
import sys, os, math, random, struct, collections
sys.path.insert(0, os.path.dirname(__file__))
from cpr import CPR
from walk import load as load_idx

# recordgroottes per tabel in de uitgepakte indeling, voor zover bekend (page0.py)
RECSZ = {3: 4, 4: 32, 5: 8, 6: 16, 7: 6}


def entropy(b):
    if not b: return 0.0
    h = collections.Counter(b); n = len(b)
    return -sum(v / n * math.log2(v / n) for v in h.values())


def used_len(u):
    return len(u.rstrip(b"\0"))


def main():
    N = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    random.seed(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
    c = CPR(); idx = load_idx()
    all01 = [r for r in idx if r[1] == 0 and r[2] >> 8 == 1]
    print(f"type 0x00 met 0x01: {len(all01)} pagina's")
    nn = collections.Counter(r[2] & 0xff for r in all01)
    ratio = collections.Counter(round((r[2] & 0xff) / r[3], 1) for r in all01)
    print("nn (top 15):", nn.most_common(15))
    print("nn/n (top 10):", ratio.most_common(10))

    smp = random.sample(all01, N)
    ents, rats, b74 = [], [], collections.Counter()
    for r in smp:
        b, t, cp, n = r
        u = c.read(b * 512, n * 512)
        L = used_len(u)
        tab = [struct.unpack_from(">HH", u, 8 + 4 * i) for i in range(15)]
        unp = (cp & 0xff) * 512
        exp_end = tab[14][0]                     # begin stringtabel in uitgepakte indeling
        ents.append(entropy(u[0x74:L])); rats.append(unp / L)
        b74[u[0x74:0x76].hex()] += 1
        # tabelgroottes in de uitgepakte indeling
        sizes = [tab[i + 1][0] - tab[i][0] if i < 14 else None for i in range(15)]
        print(f"{b:#x} n={n:3d} nn={cp&0xff:3d} gebruikt={L:#6x} uitgepakt={unp:#6x} ratio={unp/L:4.2f} "
              f"H={ents[-1]:.2f}  P3..P7 aantallen={[tab[i][1] for i in range(3,8)]} "
              f"strings@{exp_end:#x}  74:{u[0x74:0x78].hex()}")
    print(f"\nentropie gem {sum(ents)/N:.2f} bit/byte, ratio gem {sum(rats)/N:.2f}")
    print("bytes 0x74..0x75:", b74.most_common(8))


if __name__ == "__main__":
    main()
