# mk4-nav

Doel: het kaartformaat van de BMW MK4-navigatie (dvd-navigatie van E46, E39, E38, E53, E83, E85/86 en E52) uitzoeken. Uiteindelijk willen we zelf kaarten uit OpenStreetMap-data bouwen die de originele MK4-software accepteert. Hobby-/onderzoeksproject van de gebruiker: alleen voor eigen gebruik, met schijven die hij zelf bezit.

## Werkwijze
- Communiceer in het **Nederlands**.
- Git-commits **zonder** `Co-Authored-By`-regel.
- Leg elke bevinding vast in `notes/FORMAT.md` (bewezen en vermoed duidelijk scheiden), en commit regelmatig.
- Herbruikbare code gaat in `tools/` (Python 3, alleen stdlib waar het kan). Tijdelijke dumps gaan in `work/` (staat in .gitignore).
- **Nooit** HERE-/BMW-data of firmware in git of op internet zetten: alleen eigen code en notities.

## Bronbestanden (alleen lezen, niet wijzigen)
- Kaart: `/media/finn/Data/nav/High West (DVD5) 2019/High_2019_WE_SC_SL.bin` (ISO 9660, MODE1/2048; HIGH 2019 West, HERE Q4 2017, Continental/Mapscape "CARiN"-formaat)
- Firmware: `/media/finn/Data/nav/BMWV32.zip` → `NAV_SW(v32).iso` (OS-9000 op MIPS R3000, big-endian). Nog niet geanalyseerd.
- Tools die aanwezig zijn: python3, 7z, isoinfo, file. **Niet** aanwezig: Ghidra, radare2, binwalk. Vraag toestemming voordat je iets installeert.

## Achtergrond
- Commercieel vergelijkbaar project: NavX (navx.bimmerz.app, Michał Jaskólski / GitHub `emdzej`). Hun `navx-maps`-builder is privé; de publieke repo `emdzej/navx` is offline en niet gearchiveerd. Uit de issuetitels in zoekresultaten: OSM-kaarten werken bij hen alleen nog voor Polen; dichte gebieden laten de unit vastlopen (te veel "pages" per weergave, #29); uitgezoomde "sections" ontbraken (#52); de POI-database (TPD) en de POI-tabellen in "city pages" ontbreken nog (#72).
- De firmware bevat de code die de kaart leest: disassembleren (Ghidra, MIPS BE) is de snelste manier om velden te begrijpen.

## Stand van zaken
Zie `notes/FORMAT.md`. Samengevat: de database bestaat uit pagina's van blokken van 512 bytes (365.339 pagina's, `tools/walk.py`; DB_1 begint op logisch 2³¹). Een pointer is `(blok<<8)|aantal`, de paginakop is 8 bytes (eigen pointer, type, compressie `0x02nn` = zlib met nn*512-8 bytes uitgepakt), en er is geen versleuteling. Blok 0 bevat de sectietabel (vanaf 0x220). `tools/cpr.py` leest de DB direct uit het image. Coördinaten: `lon = gx*180e-9 - 30`, `lat = gy*180e-9` (bewezen tegen OSM); wegtegels type 0x00 worden gelezen met `tools/page0.py` (lokale eenheid = 64). **Compressie 0x01 is gekraakt voor type 0x00** (`tools/dec01.py`, nagebouwd uit `db_pub` en gevalideerd op alle 91.651 tegels); `page0.load` gebruikt die automatisch. Firmware: de MK4 draait `V_2/RR` (OS-9000, MIPS met drie-operand-`mult`: eerst `tools/mipsfix.py --ds` draaien vóór Ghidra; s8-aanroepen landen op X+0x7ff0). Ghidra 12.2 en JDK 25 staan in `~/tools`, eigen scripts in `~/tools/gscripts`.

## Volgende stappen
Zie `notes/FORMAT.md` → Volgende stappen. Stap 1 (walker) en 2 (coördinaten) zijn klaar; compressie 0x01 voor type 0x00 is klaar; nu: 0x01-decoders voor types 0x0e en 0x14–0x1e, velden van lijnen/knopen, andere lagen, namen.
