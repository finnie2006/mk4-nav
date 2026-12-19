# mk4-nav

Onderzoek naar het kaartformaat van de BMW MK4-navigatie (dvd, CARiN-formaat, HIGH 2019 West). Het doel is later zelf kaarten uit OpenStreetMap te bouwen die de originele software accepteert. Dit is een hobbyproject voor eigen gebruik. De repo bevat alleen eigen code en notities, **geen kaart- of firmwaredata**.

De volledige formaatbeschrijving staat in [notes/FORMAT.md](notes/FORMAT.md), met bewezen feiten en vermoedens apart.

## Status

**Bewezen**
- **Database** (`DB_0` + `DB_1`): pagina's van blokken van 512 bytes, 365.339 pagina's. Een pointer is `(blok<<8)|aantal`, en DB_1 begint op logisch 2³¹. De paginakop is 8 bytes: eigen pointer, type en compressie.
- **Compressie:**
  - `0x00nn`: ruw.
  - `0x02nn`: zlib vanaf byte 8.
  - `0x01nn`: eigen bitstroomcodering per paginatype.
- **Coördinaten:** `lon = gx·180e-9 − 30`, `lat = gy·180e-9`, gecontroleerd tegen OSM. Wegtegels gebruiken lokale u16-coördinaten in eenheden van 64.
- **Wegtegels (type 0x00):** de tabelindeling (lijnen, knopen, randknopen, vertices, strings) is bekend, net als de polylijnen.
- **Decoder voor compressie 0x01 bij wegtegels:**
  - Nagebouwd uit de firmware (`db_pub`).
  - Alle 91.651 tegels pakken zonder fout uit.
  - 217.740 van de 217.740 randknopen kloppen met de buurtegels.
- **Firmware:** de MK4 draait `V_2/RR` (OS-9000, MIPS big-endian). De paginalader met de dispatch op het compressieveld zit in `db_pub`.

**Nog open**
- **0x01-decoders voor de andere types:** die voor types 0x0e en 0x14–0x1e (samen ~15.000 pagina's) zijn gevonden, maar nog niet nagebouwd.
- **Velden:** de betekenis van de meeste velden in lijnen en knopen (wegklasse, richting, snelheid, naamverwijzing).
- **Overige lagen:** andere lagen en zoomniveaus, plus de indexpagina's.
- **Descriptor:** waar de firmware de versie en descriptor+0x16 vandaan haalt. Die waarden zijn nu empirisch bepaald.
- **Ghidra:** sommige functies decompileren nog niet. In `db_con` laten er 8 de decompiler crashen. In `dbpa` falen er 11: 3 met een sprong naar een delay slot die nog niet herschreven kan worden, en 8 crashes.
- **Encoder:** een encoder om zelf kaarten te bouwen bestaat nog niet. De firmware leest ook ruwe en zlib-pagina's, dus 0x01 is daarvoor niet nodig.

## Scripts (`tools/`, Python 3, alleen stdlib)

| script | doel |
|---|---|
| `cpr.py` | De database direct uit het disc-image lezen (`CPR().read`, `.page(ptr)`). |
| `walk.py` | Pagina-walker die alle pagina's indexeert in `work/pages.idx` en per type telt. |
| `page0.py` | Parser voor wegtegels type 0x00 (ruw, zlib en 0x01): tabellen, box en polylijnen. |
| `dec01.py` | Decoder voor compressie 0x01 bij wegtegels. `dec01.py <blok-hex>` pakt één pagina uit, `dec01.py check` test alle tegels (~30 min). |
| `diff01.py` | Leidt per 0x01-tegel de exacte verwachte randknopen af uit de buurtegels (testorakel). |
| `mipsfix.py` | Maakt een kopie van een firmwaremodule leesbaar voor Ghidra: drie-operand-`mult` → `mul`, en met `--ds` sprongen naar delay slots herschrijven. Elke patch komt in `<uitvoer>.log`. |
| `os9mod.py` | Splitst een OS-9000-bestand in losse modules. |
| `os9calls.py` | Aanroepgraaf uit ruwe modulebytes (gp/s8-aanroepen en `bal`). |

Verder zijn er nog `an01.py` (statistiek over 0x01-pagina's), `calib.py` (coördinaatkalibratie tegen OSM) en `osmfetch.py` (OSM-wegen ophalen voor een vergelijking).

## Lokale vereisten

- **Kaart-image** (alleen lezen): het pad staat in `tools/cpr.py` (`IMG`).
- **Firmware `V_2/RR`**, alleen lokaal in `work/` (staat in `.gitignore`). Zo zet je die klaar:
  ```
  7z x BMWV32.zip                                    # → NAV_SW(v32).iso
  7z x "NAV_SW(v32).iso" -owork/fw/isoall
  python3 tools/os9mod.py work/fw/isoall/V_2/RR/0101/BMWC01S/app_sw/bsw2 work/fw/rr/0101_BMWC01S/bsw2
  ```
  `tools/dec01.py` leest de tekentabellen voor 0x01-strings uit `work/fw/rr/0101_BMWC01S/bsw2/db_pub`, of uit het pad in de omgevingsvariabele `MK4_DB_PUB`. Zonder die module stopt de tool met een foutmelding.
- **Ghidra 12.2 en JDK 25** (in `~/tools`), alleen voor firmwareonderzoek. Draai eerst `tools/mipsfix.py --ds <module> <kopie>` en importeer daarna de kopie met `MIPS:BE:32:default`. Eigen Ghidra-scripts (switch-tabellen, dumps) staan in `~/tools/gscripts` en niet in deze repo. Aanroepen `unaff_s8 + X` landen op bestandsoffset X+0x7ff0; de Ghidra-functienaam is dan `FUN_(X+0x7ff8)`.
- **Regel:** zet nooit HERE- of BMW-data of firmwarebytes in git of op internet. Dat geldt ook voor tabellen die uit de firmware komen.
