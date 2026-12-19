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
- **Pointeropbouw volgens de firmware (bewezen uit `dbpa` 0x2b4c4 en `db_con` 0xef84):** bestand = `(ptr >> 30) | ((ptr & 0x80) >> 5)` (dus bits 31–30 plus bit 7: maximaal 8 bestanden), blok = `(ptr & 0x3fffff00) >> 8`, aantal blokken = `ptr & 0x7f`. Byte-offset = blokgrootte × blok, lengte = blokgrootte × aantal. De blokgrootte komt uit de DB-descriptor (veld +0x18, standaard 0x800; bij ons 512). DB_1 = bestand 1, dat verklaart "logisch 2³¹".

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

### Laagdescriptoren (type 0x07, sectie 4, blok 3) — deels bewezen
Records met o.a. een pointer naar de indexwortel van een laag (`33e81d60` = de 0x08-wortel van sectie 1, `654b0803`, `64d63f09`, `63908521`, `6ac37101`, `6942b121`, `656fa860`, `6a6f5b09`, `6ad07101`, `6ad91801`, `6b764701`) en een **signed** box `f1198000 bc7a5000 51198000 1c7a5000` = (−249987072, −1132834816) – (1360625664, 477777920): vierkant met zijde 0x60000000 = 3·2²⁹. Overige velden (o.a. `04b0`, `0bb8`, `0078`, `0028`, `0140`) nog onbekend: vermoedelijk schaal-/zoomgrenzen.

## Coördinaten (stap 2) — bewezen
**Globale eenheid: 1 = 180/10⁹ graad (= π·10⁻⁹ rad ≈ 2 cm).** Signed 32-bit.

```
lon = gx * 180e-9 - 30
lat = gy * 180e-9
```

Bewijs (`tools/calib.py`, `tools/osmfetch.py`): gedecodeerde wegvertices van vier tegels (Wageningen, Sevilla, Santa Maria da Feira, Dublin) per tegel door translatie op OSM-knopen gelegd (histogram van verschuivingen, 285–382 vertex/OSM-paren binnen 5 m). Een lineaire fit door de vier tegelhoeken geeft K = 5 555 544 resp. 5 555 578 eenheden per graad (10⁹/180 = 5 555 556) en nulpunten −30,0001° resp. 0,0001°, met residuen ≤ 4 m. Onafhankelijke controle in Moskou (37,6° O, ver buiten het fitbereik) tegen *alle* OSM-wegen zonder namenfilter: de exacte formule geeft a = −29,999999, b = 0,000000, met 906 paren binnen 5 m.
Dat lon = −30° op x = 0 ligt, zorgt ervoor dat heel West-Europa plus Rusland positief is (x van 0x00618000 tot 0x3b898000 = −28,9° … +150,2°; de pagina's in het oosten zijn Russische oblasten).

### Tegelrooster (bewezen)
- Elke type-0x00-pagina is één tegel; op 0x44 staat de box `s32 x0, y0, x1, y1` in globale eenheden.
- Tegels vormen een quadtree vanaf de wortelbox uit de laagdescriptor (oorsprong (−249987072, −1132834816), zijde 3·2²⁹): voor alle 99.355 pagina's geldt `(x0 − X0) mod grootte = 0` en hetzelfde voor y.
- Groottes: 0x6000 … 0x180000 (3·2¹³ … 3·2¹⁹ eenheden = 0,0044° … 0,28°). Kleinere tegels in dichte gebieden.
- 45.387 tegels zijn **2:1 breed** (x-zijde = 2 × y-zijde), vermoedelijk op hogere breedte (nog niet gecontroleerd).
- De kop (0x00..0x53, inclusief de box) is ook bij 0x01-gecodeerde pagina's leesbaar.

### Wegtegel type 0x00: indeling (bewezen voor ruwe en zlib-pagina's) — `tools/page0.py`
- 0x08..0x43: 15 × `(u16 offset, u16 aantal)` → tabellen P0..P14 (offsets in de uitgepakte pagina, inclusief de 8-byte kop).
- 0x44: box (zie boven). 0x54..0x73: nog onbekend (bevat soms een paginapointer, bijv. naar sectie 30).
- **Lokale coördinaten: u16, eenheid = 64 globale eenheden** (≈ 1,15·10⁻⁵°), relatief t.o.v. (x0, y0); bereik 0 … grootte/64 (bijv. 0..0xc00 voor een tegel van 0x30000). Gecontroleerd op 315 pagina's van alle groottes.
- P3 (klassen): `aantal+1` × `(u16 lijn-offset, u16 knoop-offset)`; de laatste is een sentinel. Vermoeden: wegklasse (7 klassen); de veerverbindingen in de IJsselmeer-tegel zitten allemaal in de laatste klasse.
- P4 (lijnen): `aantal+1` × 32 bytes, de laatste is een sentinel. `u16 beginknoop-offset, u16 eindknoop-offset, u16 vertex-offset`; de vertices lopen tot de vertex-offset van het volgende record. Bytes 6..31 nog onbekend (bevatten o.a. waarden als `053e`, `4620`, `0290`, `1000`).
- P5 (lokale knopen): 8 bytes, `u16 x, u16 y, ?, ?`.
- P6 (randknopen): 16 bytes, `u16 x, u16 y, u32 ?, u32 pointer naar buurpagina, u16 offset in die pagina, u16 ?`. x of y ligt precies op 0 of op het maximum (de tegelrand).
- P7 (vertices): 6 bytes, `u16 x, u16 y, u16 ?` (derde veld meestal 0); de tabel wordt opgevuld tot een veelvoud van 4.
- P14 en verderop: strings (`\0`-gescheiden, kleine letters, ASCII; niet-ASCII-tekens breken de string, dus de codering is nog niet duidelijk): land, plaats, provincie in veel talen, straatnamen.
- Polylijn = beginknoop + vertices + eindknoop. Gevalideerd tegen OSM (zie boven).

### Andere verwijzingen
- Type-0x0e-pagina's (sectie 15) bevatten paginapointers naar type-0x00-pagina's (bijv. `50653b21`, `5186551b`; bewezen geldig). Vermoeden: zoek-/naamindex naar wegtegels.
- Type-0x09-pagina's (indexknopen): tabel van u16-offsets gevolgd door paginapointers naar type 0x00. Vermoeden: rasterindex per laag.
- Type-0x08-pagina's: op `00 10 2f fc 00 18` na leeg (96 blokken). Vermoeden: een tabel die bij het laden gevuld wordt.

## Compressie 0x01 (wegtegels type 0x00) — in onderzoek, `tools/an01.py`
**Bewezen:**
- 91.651 type-0x00-pagina's. `nn` (lage byte) = uitgepakte grootte in blokken (de tabeloffsets in de kop verwijzen naar die uitgepakte indeling). `nn/n` ≈ 2,0 (1,5–2,4).
- Entropie van het gecodeerde deel ≈ 7,56 bit/byte (steekproef van 40): bitgepakt of entropiegecodeerd, niet byte-uitgelijnd. Er staan geen leesbare strings in, dus ook de stringtabel (P14) is gecodeerd.
- Indeling vanaf het begin (300 van 300 pagina's in de steekproef):
  - 0x00..0x73: kop letterlijk (zelfde als ruw: tabelparen, box, 0x54..0x73).
  - 0x74: 2 bytes, waarden 6..15 (steekproef 1.500: 0x74 meestal 7–9, 0x75 meestal 6–8), bijv. `09 07`. Betekenis onbekend; zie hypothese 2 hieronder.
  - 0x76: **P3 letterlijk** (`aantal+1` × 4 bytes; offsets komen overeen met P4/P5 in de kop).
  - daarna: **P9 en P10 letterlijk** (8-byte-records `u32 paginapointer, u16, u16`; alle pointers geldig).
  - daarna: de gecodeerde rest. Vaak begint die met 6-byte-groepen (`0006 xxxx yy1d`, `0007 …`, `0008 …`), anders met `8000 0000 …`.
- P0..P2 (ruw) is een boom van 10-byte-records; elk record verwijst naar een ouderrecord in de vorige tabel (P2→P1→P0, offsets zoals 0x74/0x7e/0x88 en 0x94/0x9e/…). Vermoedelijk de gebieds-/naamhiërarchie.

**Data-onderzoek: buurtegels (stap 3, `tools/diff01.py`)**
- Randknopen (P6) in ruwe/zlib-tegels verwijzen met `(buurpagina, offset)` naar 0x01-tegels: 41.453 verwijzingen naar 2.910 0x01-tegels (uit 1.500 bronpagina's).
- **Bewezen:** alle 41.453 offsets vallen precies op een 16-byte-recordgrens binnen P6 zoals de letterlijke kop van de 0x01-tegel die opgeeft (`P6-offset + 16·k`, `k < aantal`). De kop beschrijft dus de uitgepakte indeling, en na uitpakken is P6 een gewone tabel met 16-byte-records. Alle verwachte coördinaten liggen op het 64-raster en in de tegel (lokaal 0..0x300 of 0..0x600).
- **Bewezen:** van elke randknoop ligt één coördinaat op de tegelrand (0, 0x300 of 0x600).
- **Negatief:** de verwachte lokale paren `(u16 x, u16 y)` staan niet letterlijk in de gecodeerde stroom (402 van 41.453, op toevalsniveau). Ook de niet-randcoördinaat staat er niet als veld met vaste breedte (9–16 bits, MSB- of LSB-first) en vaste bitafstand tussen opeenvolgende P6-records: de meest voorkomende afstand komt in maximaal ¼ van de paren terug, en die afstand verschilt per tegel. Dat is ruis. Past bij entropiecodering (Huffman/Rice) of deltas tussen knopen.
- **Waarneming:** de bytes op 0x74/0x75 hangen omgekeerd samen met de paginagrootte: bij waarde 6–9 zijn tegels gemiddeld ~30 blokken op schijf (~60 uitgepakt); bij 11 ~9; bij 13–15 altijd 1 blok. Geen verband met de tegelgrootte (0x300 of 0x600) en geen vaste relatie met de bitlengte van tabelaantallen (beste: ~31 %).

**Firmware-onderzoek (Ghidra 12.2 headless, MIPS:BE:32; tools: `tools/os9mod.py`, `tools/os9calls.py`, `tools/mipsfix.py`)**
- De MK4 draait de familie **`V_2/RR`** (keuze van de gebruiker). Varianten: `0101/BMWC01S`, `0101/BMWM01S`, `0102/BMWOCN`, `0103/BMWOCN`. `bsw2` is in 0101/0103 byte-identiek (md5 `5629889d…`) aan het eerder geanalyseerde `mod_bsw2`. Daarnaast `navboot` (120–152 modules, met o.a. kaarttekenaar `drawer`), `gsw_tools`, `ssw_tools`, `bsw_tools` en `loader.ini` (OS-9-bootimage: kernel, drivers, shell; 107–111 modules, niets DB-gerelateerd). `V_2/PSH4` is Windows CE op SH4 (`Nk.fli`), niet de MIPS-navcomputer.
- Moduletypes (header +0x12): geen trap- of subroutinebibliotheken met DB-code. Wel `Sbrtn`-modules `csl` (C-bibliotheek), `lib_coord` en `picsub`.
- **DB-architectuur in `bsw2` (bewezen uit strings en aanroepen):**
  - clients (`dbpa`, `rpmod`, `mm`, `taxi`, `dp`, `gd_*`, `hdl*`, `supervisor`) → `/pipe/dbc_request_pipe` (`dbc`) en `/pipe/db_con_req` (`db_con`).
  - `db_con` = blokcache en "smart cache" (`pdpu`-partities, route-"corridor", instellingen uit `nav_db.tib`) → `/pipe/db_read_req` → `db_bh_read`.
  - `db_bh_read` = bestandslezer: verzoek {bestand-id, offset, lengte} → tabel van 25 open bestanden (0x1c bytes per item) → seek + read (0x6864 → 0x64d0). Optioneel loopt dat via **transparante chunkcompressie van een heel bestand** (vlag +8, tabel met chunk-offsets +0xc, chunkgrootte +0x10): de enige zlib-aanroep in deze module. CPR-paginakoppen worden hier niet gelezen.
  - `db_pub` = blokken kopiëren tussen bestanden (cache-partities vullen); de zlib-code wordt niet aangeroepen.
  - `dbq` en `tpd` = **TPD**-query-engine (POI, HTML-templates, `compr-type`/`uncompr-max-size` zijn TPD-sleutels). zlib alleen voor TPD-recordbestanden (kop van 4 bytes: u16 lengte, vlagbyte `&7==1` = zlib, bit 3 = bytes inverteren).
  - zlib-tabellen (lengte-, afstand- en volgordetabel) staan in **alle** RR-varianten alleen in `db_bh_read`, `db_pub`, `dbq` en `tpd` (zlib 1.1.3), plus `drawer`/`ghandler` (zlib 1.2-stijl, voor PNG). Er bestaat geen tweede (eigen) inflate.
- **Clientkant (bewezen, `dbpa`):** `0x2b4c4` = "pagina vergrendelen" (retour 499 = ok). Die functie rekent de pointer om naar (bestand, offset, lengte) en zoekt de pagina in de gedeelde blokcache (`0x30720`, op bestand + offset). Bij een misser gaat verzoektype 6 naar `db_con`; daarna volgt een pointer in de cache. **Alle 57 aanroepers gebruiken de buffer direct als `pagina + descriptor[0x28]` (de tabelparen)**, zonder naar het compressieveld te kijken. Dus: **in de blokcache staan al uitgepakte pagina's**, en het uitpakken moet gebeuren bij het vullen van de cache (in `db_con` of in de afhandeling van een `db_con`-verzoek).
- **DB-descriptor (bewezen dat die bestaat, deels ingevuld):** `dbpa` (`gp-0x72c4`) en `db_con` (`gp-0x7e2c`) gebruiken een descriptor met o.a. +4/+8 pointers (wortels), +0x18 blokgrootte, +0x28 offset van de tabelparen in een pagina (= 8), +0x74 kopgrootte, +0x78/+0xa0/+0xa2/+0x166 recordgroottes en +0x197/+0x198/+0x199 vlaggen. Vermoedelijk opgebouwd uit blok 0: vanaf 0xa2 staat daar een lijst `(u16 id, u16 grootte)` met o.a. id 0x0b = 0x74 (precies de kopgrootte van een wegtegel), id 8 = 0x20 (lijnrecord), id 0x0a/0x0c = 6 (vertex) en id 3/5/7 = 8 (knoop).
- `dbpa` 0xb528 bouwt zelf pagina's op (kop: pointer, type, compressie 0) voor de corridorcache; `dbpa` 0x279ec haalt polylijnen uit een uitgepakte wegpagina, met coördinaten via een functiepointer (`gp-0x7ce4`). Dezelfde bibliotheekfuncties staan statisch gelinkt in `rpmod`, `dbq` en `mm`.
- **Ghidra-valkuilen die eerdere analyses verstoorden (opgelost/omzeild):**
  1. De CPU gebruikt `mult`/`multu` met drie operanden (rd≠0, TX39/R4650-stijl). Ghidra ziet dat als ongeldig en kapt de functie af (`halt_baddata`: 59 functies in `dbq`, 46 in `dbpa`, 74 in `rpmod`, …). `tools/mipsfix.py` herschrijft ze naar MIPS32 `mul rd,rs,rt`; daarna 0 afgekapte functies.
  2. Nabije aanroepen gaan via **`bal`** (PC-relatief). De oude `tools/os9calls.py` miste die, dus de eerdere aanroepgraaf was onvolledig (bijv. de route main → 0x524 → 0xc6c → 0xd10 → 0x6864 → 0x64d0 in `db_bh_read`). De tool is nu uitgebreid.
  3. PIC-switches (`sltiu ra,t0,N; beq ra,zero,…; bal .+8; sll; addu t0,ra,t0; lw t0,0x14(t0); addu ra,ra,t0; jr ra; nop; N offsets`): Ghidra leest de offsettabel als code. Script `FixSwitch.java` (buiten de repo, in `~/tools/gscripts`) markeert de tabel als data en schrijft jumptable-overrides.
  4. Sprongen naar de delay slot van een andere sprong (Ultra-C-optimalisatie, vaak `lui rX,0` + `addu rX,rX,gp`): Ghidra breekt daar sommige grote functies op af ("Bad instruction count exceeded"). Nog **niet** opgelost; zie hieronder.
- **Hier loop ik nu vast:** juist de grootste functies van `db_con` (0x6148, 3,9 KB, en 0x4424, 3,3 KB) en 16 grote functies in `dbpa` (o.a. 0xc828, 0x8574, 0xf2b4) zijn nog niet te decompileren (punt 4 hierboven). Daar moet de cachevulling zitten, en dus de splitsing op compressietype en de 0x01-decoder. Een open puzzel: er is geen bruikbare zlib buiten de vier modules, terwijl 0x02-pagina's (zlib) wel overal gelezen worden. Of die pagina's worden via een route uitgepakt die ik nog niet zie, of de cache vult zich via `db_bh_read`/`db_con` op een manier die nog onbekend is.

**Hypotheses / volgende stappen 0x01**
1. Een rewriter voor sprongen naar delay slots (in `tools/mipsfix.py`: tak B → D, met D = delay slot van P; voor het geval `lui rX,0` + `addu rX,rX,gp` exact: B → D+4 en D+4 → `addu rX,zero,gp`). Daarna `db_con` 0x6148/0x4424 en de grote `dbpa`-functies decompileren, en daarin het compressieveld (pagina +6) of `descriptor`-velden zoeken.
2. Bytes 0x74/0x75: parameter van een delta-/entropiecodering, bijv. Rice/Golomb-k of bitbreedte voor x- en y-deltas. Dunne tegels (weinig wegen, grote sprongen tussen knopen) hebben hogere waarden. Toetsbaar zodra de stroomindeling bekend is.
3. De randknopen zijn waarschijnlijk gecodeerd als (zijde, positie langs de zijde), omdat één coördinaat altijd op de rand ligt; dat zou ~2+10 bits per knoop schelen.
4. Het descriptorschema in blok 0 (`(id, grootte)`-lijst vanaf 0xa2) volledig koppelen aan de descriptorvelden (+0x74 = kop, enz.). Dan zijn ook de recordindelingen van andere paginatypes bekend.

**Bijvangst:** type 0x0b (sectie 12) = index van landenlijsten per beginletter (10-byte-records: paginapointer, teken, offset, aantal); type 0x0a (sectie 11) = landnamen. Tekst is **Latin-1** (`0xf6` = ö).

## Volgende stappen
1. **Compressie 0x01** kraken (zie de sectie hierboven voor de stand en de hypotheses): 92 % van de wegtegels gebruikt die. Firmwarespoor: sprongen naar delay slots herschrijven en de cachevulling in `db_con` decompileren. Dataspoor: `tools/diff01.py` levert per 0x01-tegel exacte verwachte P6-records.
2. Overige velden van lijnen/knopen (wegklasse, richting, snelheid, naam-index) via OSM-vergelijking.
3. Andere lagen (types 0x04, 0x03, 0x02, 0x01, 0x06, 0x16, ...) bekijken: vermoedelijk dezelfde tegelstructuur op grotere schaal (zoomniveaus).
4. Naamtabellen (straten/plaatsen) en tekencodering.
5. Firmware (V_2/RR) verder: sprongen naar delay slots herschrijven, daarna de cachevulling in `db_con` en de grote `dbpa`-functies decompileren.
