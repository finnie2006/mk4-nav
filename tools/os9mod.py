"""Splitst een OS-9000 (MIPS BE) bestand met aaneengeschakelde modules (sync 0x4dad).
Kop (big-endian): +0 u16 sync, +2 u16 sysrev, +4 u32 grootte, +0xc u32 naam-offset,
+0x30 u32 exec-offset (entry), overige velden niet nodig.
Gebruik: python3 tools/os9mod.py <bestand> [uitmap]"""
import sys, os, struct

def modules(d):
    off = 0
    while off + 0x40 <= len(d) and d[off:off + 2] == b"\x4d\xad":
        size = struct.unpack_from(">I", d, off + 4)[0]
        noff = struct.unpack_from(">I", d, off + 0xc)[0]
        exe = struct.unpack_from(">I", d, off + 0x30)[0]
        name = d[off + noff: d.index(b"\0", off + noff)].decode("latin1")
        yield off, size, name, exe
        off += size

if __name__ == "__main__":
    d = open(sys.argv[1], "rb").read()
    out = sys.argv[2] if len(sys.argv) > 2 else None
    for off, size, name, exe in modules(d):
        print(f"{off:#09x} {size:#09x} exec={exe:#08x} {name}")
        if out:
            os.makedirs(out, exist_ok=True)
            open(os.path.join(out, name), "wb").write(d[off:off + size])
