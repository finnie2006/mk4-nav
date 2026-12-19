#!/usr/bin/env python3
"""Vergelijk tools/dec01.py byte voor byte met de CF=1-decoders van OpenCarin.

OpenCarin (https://github.com/fdemusso/OpenCarin, MIT) wordt NIET meegeleverd: kloon het
buiten git, standaard in work/opencarin. Dit script importeert alleen `carin.parser.cf1`
daaruit en geeft dezelfde descriptor mee die dec01.desc() uit blok 0 leest (versie, d16,
recordgroottes). Kopbytes 6..7 worden genegeerd: OpenCarin zet daar eigen breedtes.

Gebruik (vanuit de repomap; leest work/pages.idx):
  python3 -I tools/cmp_opencarin.py [--oc work/opencarin] [--types 0e,14,15] [--sample N]
Duur op deze schijf: 0x0e en 0x14–0x1e samen ~5,5 min, type 0x00 volledig ~60 min.
"""
import argparse, collections, os, random, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--oc", default=os.path.join(HERE, "..", "work", "opencarin"))
    ap.add_argument("--types", default="0,e,14,15,16,1c,1d,1e")
    ap.add_argument("--sample", type=int)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    sys.path.insert(0, os.path.abspath(a.oc))
    import dec01
    from cpr import CPR
    from walk import load
    from carin.parser.cf1 import decode_block

    c = CPR()
    D = dec01.desc(c)
    table = dict(D["sz"])
    idx = load()
    for ty in (int(t, 16) for t in a.types.split(",")):
        t0 = time.time()
        L = [r for r in idx if r[1] == ty and r[2] >> 8 == 1]
        if a.sample and a.sample < len(L):
            L = random.Random(a.seed).sample(L, a.sample)
        st, vb = collections.Counter(), []
        for b, _, comp, n in L:
            src = c.read(b * 512, n * 512)
            st["paginas"] += 1
            try:
                ours, _ = dec01.decode(src, ext=True)
            except Exception:
                st["fout_ons"] += 1
                continue
            try:
                theirs = decode_block(src, table, D["ver"], D["d16"])
            except Exception as e:
                st["fout_opencarin"] += 1
                vb.append((hex(b), str(e)[:80]))
                continue
            ours = bytes(ours)
            if len(ours) != len(theirs):
                st["lengte_anders"] += 1
                continue
            diff = [i for i in range(len(ours)) if i not in (6, 7) and ours[i] != theirs[i]]
            if diff:
                st["anders"] += 1
                vb.append((hex(b), len(diff), hex(diff[0])))
            else:
                st["identiek"] += 1
        st["seconden"] = round(time.time() - t0, 1)
        print(f"type {ty:#04x}: {dict(st)} {vb[:3]}", flush=True)


if __name__ == "__main__":
    main()
