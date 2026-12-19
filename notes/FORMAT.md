# BMW MK4 kaart-DVD (Road Map Europe HIGH 2019 West): formaatnotities

Bron: `High_2019_WE_SC_SL.bin` (ISO 9660, MODE1/2048), volume `NAV_DB_21734`.
Alle getallen zijn **big-endian** (MIPS).

## Schijf
| Pad | Wat |
|---|---|
| `ABSTRACT`, `COPYRIGH`, `BIBLIOGR` | tekst: CARiN/VDO Dayton-db, Continental/Mapscape, HERE Q4 2017 |
| `CARINET` (750 KB) | TMC event texts (`carinet16s512`), geen kaart |
| `DB/DB_0` + `DB/DB_1` | **de kaart**: één `.cpr`-database in twee delen (DB_0 op sector 477743, DB_1 op sector 1526300); zie *Adresruimte* |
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

### Adresruimte (bewezen)
- DB_0 = logische offsets `0 .. 0x7FFF6400` (2147443712 bytes).
- DB_1 begint op logische offset **2³¹ = 0x80000000 (blok 0x400000)**, niet direct na DB_0. Blokken `0x3fffb2..0x3fffff` (78 blokken) bestaan niet.
- Bewijs: de eerste pagina van DB_1 heeft als eigen pointer `0x40000022`; ook verderop klopt het verschil van precies 0x4e blokken.
- Op de schijf zit tussen de twee extents 1024 bytes vulling (DB_0 is 1048556,5 sectoren). De eerdere notitie "aaneengesloten" was **fout**.
- `tools/cpr.py` doet deze vertaling.

### Kop (blok 0)
- 0x00: eigen pagina (type 0x12), 0x60..0x21f: tabel `(u16 id, u16 grootte)` voor id 1..0x5a (recordgroottes?)
- 0x220..0x3af: sectietabel, 25 records van 16 bytes: `u32 A (indexwortel of 0), u32 B (eerste datapagina), u32 C (laatste datapagina), u16 id, u16 0`
- daarna landnamen (`oesterreich`, `nederland`, ...), los van zlib

### Pagina-index (stap 1, bewezen) — `tools/walk.py`
Sequentieel lopen vanaf blok 0 en steeds `n` blokken verder springen dekt de **hele** database: 365.339 pagina's, alleen blok 1 en het gat 0x3fffb2..0x3fffff liggen niet in een pagina. Elke pagina begint dus op het blok direct na de vorige; er zit geen vrije ruimte tussen. Index: `work/pages.idx` (12 bytes per pagina: `>IHHI` blok, type, compressie, n).

Compressie, hoge byte van het u16-veld:
- `0x00`: ruw (46.710 pagina's)
- `0x02nn`: zlib vanaf byte 8, uitgepakt `nn*512-8` bytes (212.111)
- `0x01nn`: **geen zlib** (106.518). `nn*512` lijkt weer de uitgepakte grootte (verhouding ~1,5 t.o.v. de opslag). Begint met gewone records, daarna iets bitgepakts. Nog niet begrepen. Komt vooral voor bij type 0x00 (91.651), 0x16, 0x15, 0x0e (642), 0x1c.

| type | aantal | MiB op schijf | ruw / zlib / 0x01 | sectie (veld id) |
|---|---|---|---|---|
| 0x00 | 99.355 | 1398 | 809 / 6.895 / 91.651 | 1 |
| 0x01 | 2.830 | 4,6 | 931 / 1.899 / 0 | 2 |
| 0x02 | 3.709 | 14,6 | 1.104 / 2.605 / 0 | 3 |
| 0x03 | 7.137 | 40,6 | 1.159 / 5.978 / 0 | 30 |
| 0x04 | 88.325 | 117 | 681 / 87.644 / 0 | 10 |
| 0x06 | 11.242 | 102 | 8.402 / 2.840 / 0 | 7 (3.129 p) + elders |
| 0x07 | 1 | | ruw | 4 |
| 0x08 | 289 | 9,1 | ruw | indexwortels (zie onder) |
| 0x09 | 29.909 | 15 | 27.885 / 2.024 / 0 | indexknopen |
| 0x0a | 2 | | zlib | 11 |
| 0x0b | 2 | | ruw | 12 |
| 0x0c | 4.859 | 91 | zlib | 13 |
| 0x0d | 10 | 0,2 | zlib | 14 |
| 0x0e | 78.804 | 1280 | 8 / 78.154 / 642 | 15 (uitgepakt 3,2 GB) |
| 0x0f | 1.722 | 30 | zlib | 16 |
| 0x10 | 11.699 | 213 | zlib | 17 |
| 0x11 | 1.070 | 15 | zlib | 18 |
| 0x12 | 1 | | ruw | 19 (blok 0, de kop) |
| 0x13 | 1 | | zlib | 23 (metadata) |
| 0x14 | 397 | 1,6 | | 28 |
| 0x15 | 4.885 | 37 | | 22 |
| 0x16 | 15.872 | 122 | | 6 |
| 0x17 | 1.076 | 20 | zlib | 24 |
| 0x18 | 13 | | | 0 |
| 0x19 | 282 | 1,6 | zlib | ? (buiten B..C-bereiken) |
| 0x1a, 0x1b | 1, 1 | | ruw | ? |
| 0x1c | 1.605 | 10,5 | | 21 |
| 0x1d | 187 | 1,1 | | 20 |
| 0x1e | 53 | | | 29 |

Elke sectie bevat in `[B, C]` precies één paginatype (bewezen). De oude aanname "type = id−1" geldt **niet** altijd: id 6→0x16, 22→0x15, 21→0x1c, 28→0x14, 20→0x1d, 29→0x1e, 0→0x18, 24→0x17, 30→0x03, 10→0x04, 7→0x06.

**Indexen (bewezen qua structuur):** bij de 11 secties met A≠0 staat op A een type 0x08-pagina (ruw), gevolgd door type 0x09-pagina's tot B. Dus: laag = wortel (0x08) + knopen (0x09) + data (B..C). Vermoeden: ruimtelijke index (boom) per kaartlaag/zoomniveau.

Secties 13/14, 15/16 en 17/18 lijken paren te zijn (data + index?): de 14-, 16- en 18-pagina's verwijzen naar de eerste pagina van 13, 15 en 17.

## Volgende stappen
1. Pagina-walker: alle pagina's indexeren per type.
2. Coördinaatcodering vinden in de wegpagina's (vergelijken met bekende plekken in NL / OSM).
3. Naamtabellen (straten/plaatsen) ontcijferen.
4. V32-firmware (`NAV_SW(v32).iso`, OS-9000/MIPS) disassembleren voor de lees-code.
