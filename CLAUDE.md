# mk4-nav

Doel: het kaartformaat van de BMW MK4-navigatie (dvd-navigatie van E46, E39, E38, E53, E83, E85/86 en E52) uitzoeken. Uiteindelijk willen we zelf kaarten uit OpenStreetMap-data bouwen die de originele MK4-software accepteert. Hobby-/onderzoeksproject van de gebruiker: alleen voor eigen gebruik, met schijven die hij zelf bezit.

## Werkwijze
- Communiceer in het **Nederlands**.
- Git-commits **zonder** `Co-Authored-By`-regel en **zonder** `3bc4553` aan te raken (geen rebase of history-rewrite).
- Leg elke bevinding vast in `notes/FORMAT.md` (bewezen en vermoed duidelijk scheiden), houd `MILESTONES.md` bij en commit regelmatig.
- Herbruikbare code gaat in `tools/` (Python 3, alleen stdlib waar het kan). Tijdelijke dumps gaan in `work/` (staat in `.gitignore`).
- **Nooit** HERE-/BMW-data of firmwarebytes in git of op internet zetten: alleen eigen code en notities (de 42-byte tekentabel is uit de gepushte historie gehaald; de lokale branch `backup-voor-opschoning` bevat hem nog en mag **nooit** gepusht worden; `origin` is publiek).

## Bronbestanden (alleen lezen, niet wijzigen)
- Kaart: `/media/finn/Data/nav/High West (DVD5) 2019/High_2019_WE_SC_SL.bin` (ISO 9660, MODE1/2048; HIGH 2019 West, HERE Q4 2017, Continental/Mapscape "CARiN"-formaat)
- Firmware: `/media/finn/Data/nav/BMWV32.zip` → `NAV_SW(v32).iso` (OS-9000 op MIPS R3000, big-endian). Lokaal uitgepakt en geanalyseerd onder `V_2/RR/` (o.a. `work/fw/rr/0101_BMWC01S/bsw2/db_pub`, instelbaar via `MK4_DB_PUB`).
- Tools: `python3`, `7z`, `isoinfo`, `file`, plus **Ghidra 12.2** en **JDK 25** in `~/tools` en eigen scripts in `~/tools/gscripts`. Installeer geen extra pakketten zonder toestemming.

## Achtergrond
- Commercieel vergelijkbaar project: NavX (navx.bimmerz.app, Michał Jaskólski / GitHub `emdzej`). Hun `navx-maps`-builder is privé; de publieke repo `emdzej/navx` is offline en niet gearchiveerd. Uit de issuetitels in zoekresultaten: OSM-kaarten werken bij hen alleen nog voor Polen; dichte gebieden laten de unit vastlopen (te veel "pages" per weergave, #29); uitgezoomde "sections" ontbraken (#52); de POI-database (TPD) en de POI-tabellen in "city pages" ontbreken nog (#72).
- De firmware bevat de code die de kaart leest: disassembleren (Ghidra, MIPS BE) is de snelste manier om velden te begrijpen.

## Stand van zaken
Zie `notes/FORMAT.md` en `MILESTONES.md`. Samengevat: de database bestaat uit pagina's van blokken van 512 bytes (365.339 pagina's, `tools/walk.py`; `DB_1` begint op logisch 2³¹). Een pointer is `(blok<<8)|aantal`, de paginakop is 8 bytes (eigen pointer, type, compressieveld) en er is geen versleuteling. Blok 0 bevat de sectietabel (vanaf `0x220`). `tools/cpr.py` leest de DB direct uit het image. Coördinaten: `lon = gx*180e-9 - 30`, `lat = gy*180e-9` (bewezen tegen OSM); wegtegels type `0x00` worden gelezen met `tools/page0.py` (lokale eenheid = 64).

- **Compressie `0x01`:** Gekraakt in `tools/dec01.py` voor alle types die het gebruiken: `0x00` (91.651 wegtegels, 217.740 randknopen, `16c3a24`), `0x0e` en `0x14–0x1e` (alle 14.867 pagina's, verwijzingsinvarianten). Snelle controle: `python3 tools/dec01.py check --sample 200`. De 42-byte tekentabel wordt lokaal uit `db_pub` gelezen (`36b8ef9`). Versie (0x22), d16 en recordgroottes komen uit de kop van blok 0 (`db_bh_read` → `db_info`; `dec01.desc()`).
- **Dispatch (`db_pub` `0x2a48`):** Splitst op `comp & 0xf00` (`0x200` zlib, `0x100` MSB-bitstroom + type-decoder, anders copy); exacte `0x02`-aanroeppad voor kaartpagina's is nog open.
- **Firmware:** OS-9000 MIPS met drie-operand-`mult` en delay-slot-sprongen: eerst `tools/mipsfix.py --ds` op een kopie draaien (met `.log`) vóór Ghidra; `s8`-aanroepen landen op `X+0x7ff0`. Niet alle modules zijn gedecompileerd (`navboot`, `gsw_tools`, `ssw_tools`, `0102`, `BMWM01S` deels open) en er blijven decompiler-crashes over in `db_con` en `dbpa`.

## Volgende stappen
Zie `MILESTONES.md` en `notes/FORMAT.md`. Belangrijkste open punten: het staartveld bij `0x14–0x1e` (hypothese T2+0x0e), `0x02`-pad voor kaartpagina's, betekenis van de velden (OSM-vergelijking), en daarna round-trip + OSM-export.
