# BMW MK4 kaart-DVD (Road Map Europe HIGH 2019 West): formaatnotities

Bron: `High_2019_WE_SC_SL.bin` (ISO 9660, MODE1/2048), volume `NAV_DB_21734`.
Alle getallen zijn **big-endian** (MIPS).

## Schijf
| Pad | Wat |
|---|---|
| `ABSTRACT`, `COPYRIGH`, `BIBLIOGR` | tekst: CARiN/VDO Dayton-db, Continental/Mapscape, HERE Q4 2017 |
| `CARINET` (750 KB) | TMC event texts (`carinet16s512`), geen kaart |
| `DB/DB_0` + `DB/DB_1` | **de kaart**: één `.cpr`-database in twee delen, aaneengesloten op de schijf (DB_0 op sector 477743) |
| `TPD/...` | POI-database ("Travel Guide"), per taal, met `INFO.PSC` als tekstbeschrijving |
| `DVD9/PADDING` | opvulling |

## Database (`.cpr`)
- Opgedeeld in **blokken van 512 bytes**.
- **Pointer** = u32: `(bloknummer << 8) | aantal_blokken`.
- Elke **pagina** begint met een kop van 8 bytes:
  - u32 pointer naar zichzelf
  - u16 paginatype
  - u16 compressie: `0x02nn` = zlib (`78 da` volgt), uitgepakt `nn*512 - 8` bytes; `0x0000` = niet gecomprimeerd
- Geen versleuteling: metadata zegt `conditional access: false`.

### Kop (blok 0)
- 0x00: eigen pagina (type 0x12), 0x60..0x21f: tabel `(u16 id, u16 grootte)` voor id 1..0x5a (recordgroottes?)
- 0x220..0x3af: sectietabel, records van 16 bytes: `u32 A, u32 B (begin), u32 C (laatste pagina), u16 id, u16 0`
- daarna landnamen (`oesterreich`, `nederland`, ...), los van zlib

### Secties (id → paginatype = id-1)
| id | eerste pagina | laatste | opmerking |
|---|---|---|---|
| 23 | blok 2 | | metadata-tekst (navteq, bladerunner 20180330, GDF 2.1, db release 34) |
| 4 | blok 3 | | |
| 11, 12 | blok 7..0xd | | |
| 14 | 0x11 | 0x19c | |
| 13 | 0x1ab | 0x2dc3e | |
| 16 | 0x2dc4d | 0x3cee3 | |
| 15 | 0x3cef9 | 0x2bd101 | grootste sectie (~1,3 GB): waarschijnlijk wegdetail |
| 18 | 0x2bd11c | 0x2c4c7c | |
| 17 | 0x2c4c86 | 0x32f1df | |
| 7, 1, 10, 30, 3, 2, 6, 22, 21, 28, 20, 29, 0, 24 | 0x32f1e0 .. 0x6b7647 | | |

Secties 13/14, 15/16 en 17/18 lijken paren te zijn (data + index?): de 14-, 16- en 18-pagina's verwijzen naar de eerste pagina van 13, 15 en 17.

## Volgende stappen
1. Pagina-walker: alle pagina's indexeren per type.
2. Coördinaatcodering vinden in de wegpagina's (vergelijken met bekende plekken in NL / OSM).
3. Naamtabellen (straten/plaatsen) ontcijferen.
4. V32-firmware (`NAV_SW(v32).iso`, OS-9000/MIPS) disassembleren voor de lees-code.
