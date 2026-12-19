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
- `0x01nn`: **geen zlib** (106.518). `nn*512` lijkt weer de uitgepakte grootte (verhouding ~1,5 t.o.v. de opslag). Eigen bitstroomcodering per paginatype, **gekraakt voor type 0x00** (zie "Compressie 0x01"). Komt vooral voor bij type 0x00 (91.651), 0x16, 0x15, 0x0e (642), 0x1c.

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
- De kop (0x00..0x73, inclusief de box) staat bij 0x01-gecodeerde pagina's letterlijk.

### Wegtegel type 0x00: indeling (bewezen voor ruwe en zlib-pagina's) — `tools/page0.py`
- 0x08..0x43: 15 × `(u16 offset, u16 aantal)` → tabellen P0..P14 (offsets in de uitgepakte pagina, inclusief de 8-byte kop).
- 0x44: box (zie boven). 0x54..0x73: nog onbekend (bevat soms een paginapointer, bijv. naar sectie 30).
- **Lokale coördinaten: u16, eenheid = 64 globale eenheden** (≈ 1,15·10⁻⁵°), relatief t.o.v. (x0, y0); bereik 0 … grootte/64 (bijv. 0..0xc00 voor een tegel van 0x30000). Gecontroleerd op 315 pagina's van alle groottes.
- P3 (klassen): `aantal+1` × `(u16 lijn-offset, u16 knoop-offset)`; de laatste is een sentinel. Vermoeden: wegklasse (7 klassen); de veerverbindingen in de IJsselmeer-tegel zitten allemaal in de laatste klasse.
- P4 (lijnen): `aantal+1` × 32 bytes, de laatste is een sentinel. `u16 beginknoop-offset, u16 eindknoop-offset, u16 vertex-offset`; de vertices lopen tot de vertex-offset van het volgende record. Bytes 6..31 nog onbekend (bevatten o.a. waarden als `053e`, `4620`, `0290`, `1000`).
- P5 (lokale knopen): 8 bytes, `u16 x, u16 y, ?, ?`.
- P6 (randknopen): 16 bytes, `u16 x, u16 y, u32 ?, u32 pointer naar buurpagina, u16 offset in die pagina, u16 ?`. x of y ligt precies op 0 of op het maximum (de tegelrand).
- P7 (vertices): 6 bytes, `u16 x, u16 y, u16 ?` (derde veld meestal 0); de tabel wordt opgevuld tot een veelvoud van 4.
- P14 en verderop: strings (`\0`-gescheiden, kleine letters, Latin-1; zie het tekstblok bij "Compressie 0x01"): land, plaats, provincie in veel talen, straatnamen.
- Polylijn = beginknoop + vertices + eindknoop. Gevalideerd tegen OSM (zie boven).

### Andere verwijzingen
- Type-0x0e-pagina's (sectie 15) bevatten paginapointers naar type-0x00-pagina's (bijv. `50653b21`, `5186551b`; bewezen geldig). Vermoeden: zoek-/naamindex naar wegtegels.
- Type-0x09-pagina's (indexknopen): tabel van u16-offsets gevolgd door paginapointers naar type 0x00. Vermoeden: rasterindex per laag.
- Type-0x08-pagina's: op `00 10 2f fc 00 18` na leeg (96 blokken). Vermoeden: een tabel die bij het laden gevuld wordt.

## Compressie 0x01 — GEKRAAKT voor wegtegels type 0x00, `tools/dec01.py`
**Waar (bewezen, firmware `V_2/RR` 0101, module `db_pub`):** `db_pub` 0x2a48 (Ghidra `FUN_2a50`) is de paginalader. Die doet een switch op `comp & 0xf00`:
- `0x200` → kop van 8 bytes kopiëren + zlib-`uncompress` (0x6ee8) van byte 8 naar `nn·blokgrootte − 8` bytes;
- `0x100` → bitlezer initialiseren (0x2d60) en dan een switch op het **paginatype** (u16 op +4, 42 gevallen, PIC-switch op 0x2aa4):
  - type 0x00 → 0x5e6c (wegtegel, uitgewerkt hieronder);
  - type 0x0e → 0x3c9c als descriptor+0x193 gezet is, anders 0x3a3c;
  - types 0x14, 0x15, 0x16, 0x1c, 0x1d, 0x1e → 0x4b88 (generieke tabeldecoder 0x4228 per tabel);
  - type 0x29 → 0x3e18;
  - alle andere types (en ≥ 0x2a) → pagina met nullen gevuld, alleen type behouden;
  - na afloop wordt het compressieveld van de uitgepakte pagina op 0 gezet;
- anders (0x00) → `nn` blokken kopiëren.

Dat past precies op de database: compressie 0x01 komt alleen voor bij type 0x00 (91.651), 0x0e (642), 0x14 (250), 0x15 (2.265), 0x16 (11.049), 0x1c (544), 0x1d (103) en 0x1e (14). Mijn eerdere notitie "db_pub kopieert alleen blokken, zlib ongebruikt" was **fout**: de dispatch zat in een functie die Ghidra door een sprong naar een delay slot niet kon decompileren.

**Bitlezer (bewezen, 0x319c):** MSB-first; `read(n)` geeft de volgende n bits (maskertabel `(1<<n)−1`, n = 0..16). Na de letterlijke delen begint de bitstroom op de eerstvolgende byte. `W = bits(nn·blokgrootte)` (bitbreedte van een offset in de uitgepakte pagina, blokgrootte 0x200). `bits(n)` (0x2dd4) = 1 als n = 1, anders het aantal bits van n−1.

**Descriptor (bewezen):** `descriptor + 0x1e + 2·id` = de grootte uit de lijst `(u16 id, u16 grootte)` in blok 0 (vanaf 0xa2). Voor wegtegels: kop 0x74 (id 0x0b), tabelparen op +8 (id 5), P0–P2 10 bytes (id 0x40), P3 4 (0x12), P4 0x20 (8), extra velden in P4 vanaf +0x1a (9), P5 8 (0x10), P6 0x10 (6), P7 6 (0x0c), P9 8 (0x0f), P10 8 (0x14), P11 6 (0x13), P12 6 (0x15), P13 8 (0x4c), P14 4 (0x59). **Niet** in de lijst: de versie (descriptor+0x14) en descriptor+0x16. Empirisch: versie ≥ 0x1b (alle versietakken actief) en +0x16 ≥ 9 (P6-buuroffset 16 bits); met lagere waarden loopt de stroom niet uit op het paginaeinde.

**Indeling van een 0x01-wegtegel (bewezen, decoder 0x5e6c):**
1. Letterlijk: kop 0x00..0x73 (beschrijft de **uitgepakte** indeling), dan 2 bytes `k74, k75`, dan P3 (`aantal+1` × 4), P9, P10 en (als aantal ≠ 0) P12.
2. Bitstroom, in deze volgorde (`prev` = vorig record van dezelfde tabel):
   - **P0** (10 B): `als read(1): read(W), read(W−1)` (gelezen en weggegooid, ook in de assembly); `+0 = read(W)`.
   - **P1, P2** (10 B): `read(1)==0` → +2/+4 van prev, anders `+2 = read(W)`, `+4 = read(W−1)<<1`; dan `+0 = read(W)`.
   - **P4** lijnen (32 B, `aantal` records + sentinel): record = kopie van prev, dan
     `als read(1): +0x12 = P10-offset(read(bits(n10+1))), +0x14 = P12-offset(read(bits(n12+1))), +0x1e = P11-offset(read(bits(n11+1)))`;
     `als read(1): +0x0a, +0x0b, +0x10, +0x11 = read(8) elk, +0x1c = read(16)`;
     `+0 = read(W−1)<<1` (beginknoop-offset), `+2 = read(W−1)<<1` (eindknoop-offset);
     `als read(1): v = P7-offset(read(bits(n7+1)))` → `+4 = v` (vertex-offset, onthouden);
     `+6, +8 = P4-offset(read(bits(n4+1)))`, waarbij de waarde n4 "geen" (0) betekent;
     `+0x0c = read(1)==0 ? read(k74) : read(16)`; `+0x0e, +0x0f = read(8)`;
     `als read(1): w = P2-offset(read(bits(n2)))` → `+0x1a = w` (onthouden).
     Sentinel: alleen de verwijzingen +0x12/+0x14/+0x1e (vlag 0 = van het laatste record) en +4.
   - **P5** knopen (8 B) en **P6** randknopen (16 B): `read(1)==0` → +6/+7 van prev, anders `+6 = read(8), +7 = read(3)`. Dan x en y: eerste record `read(16)`; daarna per coördinaat `0` → prev + `read(k75)`, `10` → prev − `read(k75)`, `11` → `read(16)`. Dan `+4 = P4-offset(read(bits(n4+1)))`. Alleen P6: `+8 = read(32)` (buurpaginapointer), `+0x0c = read(16)` (offset in de buurpagina).
   - **P7** vertices (6 B): x/y als bij P5, `+4 = read(3)`.
   - **P11** (6 B): `read(W), read(W), read(1)`.
   - **Tekstblok** (0x2ec8): `start = read(W), eind = read(W)`; zes woordenboeken (`n = read(5)`, n tekens van 7 bits); dan per byte van start t/m eind een 2-bitprefix: `0` → tabel A[read(1)] (2 tekens), `1` → tabel B[read(2)] (4 tekens), `2` → tabel C[read(3)] (8 tekens), `3` → `v = read(7)`: v ≥ 0x27 letterlijk, v < 0x1c → tabel D[v] (28 tekens), 0x21..0x26 → woordenboek v−0x21. Tabellen A–D (samen 42 bytes) zijn vaste firmwaredata: veelgebruikte kleine letters en spatie in A–C, Latin-1-letters met accenten in D. Ze staan in `db_pub` op gp−0x7f18 … gp−0x7eef, dus direct (0x30 bytes) vóór de maskertabel van de bitlezer (`(1<<n)−1`, n = 0..16; in de 0101_BMWC01S-module op bestandsoffset 0xcf08). De inhoud staat bewust niet in git; `tools/dec01.py` leest ze bij gebruik uit de lokale module. De strings zijn kleine letters, Latin-1.
   - versie > 0x14: P0 `+2` (vlag 0 = prev, anders read(16)); P4 `+0x16` = P13-offset (vlag 0 = prev); **P13** (8 B): `read(32), read(W), read(8), read(8)`.
   - versie > 0x16: **P14** (4 B): `+0 = read(W)`, `+2 = read(8)`, `+3 = read(5)` (elk met vlag 0 = prev); P2 `+6/+8` als lopende som van `read(W−1)<<1` (vlag 0 = vorige delta opnieuw); P1 `+6, +8 = read(W−1)<<1`; P0 `+4 = read(W−1)<<1`; twee optionele tekstblokken (elk na `read(1)==1`).
   - versie > 0x1a: P4 `+0x18, +0x19` (vlag 0 = prev, anders 2 × read(8)).
3. Dus **k75 = bitbreedte van coördinaatdeltas** en **k74 = bitbreedte van P4-veld +0x0c**. Dunne tegels hebben grotere sprongen tussen knopen en dus grotere breedtes; dat verklaart het omgekeerde verband met de paginagrootte.

**Validatie (bewezen, `python3 tools/dec01.py check`):** alle **91.651** 0x01-wegtegels pakken zonder fout uit. **217.740 van de 217.740** randknopen die ruwe/zlib-buurtegels naar een 0x01-tegel opgeven, komen exact overeen met de uitgepakte P6 (globale coördinaat `x0 + 64·x`, `y0 + 64·y`; 0 fout). De stroom eindigt bij 87.753 pagina's in het laatste blok, en bij 3.898 in het voorlaatste (daarna alleen opvulling). **Opvulling (bewezen, 612 van 612 in een steekproef):** na het laatste veld volgt een stopbit `1` en dan nullen (bij een stroom die op een bytegrens eindigt is dat één byte `0x80`). Daardoor hebben 11.618 pagina's een staart die niet nul is. De volledige controle duurt ~32 minuten (de bitlezer leest bit voor bit).

**Eerder data-onderzoek (blijft geldig):** de 41.453 buurverwijzingen landen allemaal op een P6-recordgrens; van elke randknoop ligt één coördinaat op de tegelrand; de waarden staan niet letterlijk of met vaste bitafstand in de stroom (klopt: x/y zijn deltas met prefixcode, en records hebben variabele lengte).

**Open:**
- Decoders voor type 0x0e (0x3a3c/0x3c9c) en types 0x14–0x1e (0x4b88/0x4228) zijn gevonden, maar nog niet nagebouwd. In 0x4228 verliest de decompiler een faseparameter (`local_res8`: 0xe/0x14/0x17); dat moet uit de assembly komen.
- Betekenis van de velden (P4 +0x0a..+0x1c, P5/P6 +6/+7, P11, P13, P14) via OSM-vergelijking.
- Waar descriptor+0x14 (versie) en +0x16 vandaan komen (vermoedelijk de kop van blok 0 of `nav_db.tib`).

**Firmware-onderzoek (Ghidra 12.2 headless, MIPS:BE:32; tools: `tools/os9mod.py`, `tools/os9calls.py`, `tools/mipsfix.py`)**
- De MK4 draait de familie **`V_2/RR`** (keuze van de gebruiker). Varianten: `0101/BMWC01S`, `0101/BMWM01S`, `0102/BMWOCN`, `0103/BMWOCN`. `bsw2` is in 0101/0103 byte-identiek (md5 `5629889d…`) aan het eerder geanalyseerde `mod_bsw2`. Daarnaast `navboot` (120–152 modules, met o.a. kaarttekenaar `drawer`), `gsw_tools`, `ssw_tools`, `bsw_tools` en `loader.ini` (OS-9-bootimage: kernel, drivers, shell; 107–111 modules, niets DB-gerelateerd). `V_2/PSH4` is Windows CE op SH4 (`Nk.fli`), niet de MIPS-navcomputer.
- Moduletypes (header +0x12): geen trap- of subroutinebibliotheken met DB-code. Wel `Sbrtn`-modules `csl` (C-bibliotheek), `lib_coord` en `picsub`.
- **DB-architectuur in `bsw2` (bewezen uit strings en aanroepen):**
  - clients (`dbpa`, `rpmod`, `mm`, `taxi`, `dp`, `gd_*`, `hdl*`, `supervisor`) → `/pipe/dbc_request_pipe` (`dbc`) en `/pipe/db_con_req` (`db_con`).
  - `db_con` = blokcache en "smart cache" (`pdpu`-partities, route-"corridor", instellingen uit `nav_db.tib`) → `/pipe/db_read_req` → `db_bh_read`.
  - `db_bh_read` = bestandslezer: verzoek {bestand-id, offset, lengte} → tabel van 25 open bestanden (0x1c bytes per item) → seek + read (0x6864 → 0x64d0). Optioneel loopt dat via **transparante chunkcompressie van een heel bestand** (vlag +8, tabel met chunk-offsets +0xc, chunkgrootte +0x10): de enige zlib-aanroep in deze module. CPR-paginakoppen worden hier niet gelezen.
  - `db_pub` = **paginalader met de dispatch op het compressieveld** (zie "Compressie 0x01" hierboven): kopiëren, zlib of de eigen bitstroomdecoders per paginatype.
  - `dbq` en `tpd` = **TPD**-query-engine (POI, HTML-templates, `compr-type`/`uncompr-max-size` zijn TPD-sleutels). zlib alleen voor TPD-recordbestanden (kop van 4 bytes: u16 lengte, vlagbyte `&7==1` = zlib, bit 3 = bytes inverteren).
  - zlib-tabellen (lengte-, afstand- en volgordetabel) staan in **alle** RR-varianten alleen in `db_bh_read`, `db_pub`, `dbq` en `tpd` (zlib 1.1.3), plus `drawer`/`ghandler` (zlib 1.2-stijl, voor PNG). Er bestaat geen tweede (eigen) inflate.
- **Clientkant (bewezen, `dbpa`):** `0x2b4c4` = "pagina vergrendelen" (retour 499 = ok). Die functie rekent de pointer om naar (bestand, offset, lengte) en zoekt de pagina in de gedeelde blokcache (`0x30720`, op bestand + offset). Bij een misser gaat verzoektype 6 naar `db_con`; daarna volgt een pointer in de cache. **Alle 57 aanroepers gebruiken de buffer direct als `pagina + descriptor[0x28]` (de tabelparen)**, zonder naar het compressieveld te kijken. Dus: **in de blokcache staan al uitgepakte pagina's**, en het uitpakken moet gebeuren bij het vullen van de cache (in `db_con` of in de afhandeling van een `db_con`-verzoek).
- **DB-descriptor (bewezen dat die bestaat, deels ingevuld):** `dbpa` (`gp-0x72c4`) en `db_con` (`gp-0x7e2c`) gebruiken een descriptor met o.a. +4/+8 pointers (wortels), +0x18 blokgrootte, +0x28 offset van de tabelparen in een pagina (= 8), +0x74 kopgrootte, +0x78/+0xa0/+0xa2/+0x166 recordgroottes en +0x197/+0x198/+0x199 vlaggen. Vermoedelijk opgebouwd uit blok 0: vanaf 0xa2 staat daar een lijst `(u16 id, u16 grootte)` met o.a. id 0x0b = 0x74 (precies de kopgrootte van een wegtegel), id 8 = 0x20 (lijnrecord), id 0x0a/0x0c = 6 (vertex) en id 3/5/7 = 8 (knoop).
- `dbpa` 0xb528 bouwt zelf pagina's op (kop: pointer, type, compressie 0) voor de corridorcache; `dbpa` 0x279ec haalt polylijnen uit een uitgepakte wegpagina, met coördinaten via een functiepointer (`gp-0x7ce4`). Dezelfde bibliotheekfuncties staan statisch gelinkt in `rpmod`, `dbq` en `mm`.
- **Ghidra-valkuilen die eerdere analyses verstoorden (opgelost/omzeild):**
  1. De CPU gebruikt `mult`/`multu` met drie operanden (rd≠0, TX39/R4650-stijl). Ghidra ziet dat als ongeldig en kapt de functie af (`halt_baddata`: 59 functies in `dbq`, 46 in `dbpa`, 74 in `rpmod`, …). `tools/mipsfix.py` herschrijft ze naar MIPS32 `mul rd,rs,rt`; daarna 0 afgekapte functies.
  2. Nabije aanroepen gaan via **`bal`** (PC-relatief). De oude `tools/os9calls.py` miste die, dus de eerdere aanroepgraaf was onvolledig (bijv. de route main → 0x524 → 0xc6c → 0xd10 → 0x6864 → 0x64d0 in `db_bh_read`). De tool is nu uitgebreid.
  3. PIC-switches (`sltiu ra,t0,N; beq ra,zero,…; bal .+8; sll; addu t0,ra,t0; lw t0,0x14(t0); addu ra,ra,t0; jr ra; nop; N offsets`): Ghidra leest de offsettabel als code. Script `FixSwitch.java` (buiten de repo, in `~/tools/gscripts`) markeert de tabel als data en schrijft jumptable-overrides.
  4. Sprongen naar de delay slot van een andere sprong (Ultra-C-optimalisatie, vaak `lui rX,0` + `addu rX,rX,gp`): Ghidra breekt daar grote functies op af ("Bad instruction count exceeded"). `tools/mipsfix.py --ds` herschrijft de exact te herschrijven gevallen (zie de docstring; elke patch en elk overgeslagen geval staat in `<uitvoer>.log`):
     a. instructie op het doel is `nop` → doel + 4;
     b. eigen delay slot is `nop` → likely-vorm naar doel + 4, met de doelinstructie in de eigen slot;
     c. doel = `lui rX,0` gevolgd door `addu rX,rX,gp`, de sprong ervoor springt altijd weg, en niets springt naar doel + 4 → `addu rX,zero,gp` op doel + 4 en alle sprongen naar doel + 4.
     Controles: de verplaatste instructie is nooit een sprong (geen PC-relatieve code), switch-tabellen worden herkend, en een slot die zelf sprongdoel is wordt niet aangeraakt. Zonder `--ds` is de uitvoer byte-identiek aan de oude versie. `db_con`: 77 sprongen herschreven, 72 niet (gevulde eigen slot met een andere instructie dan in patroon c); `dbpa`: 337 en 297; `db_pub`: 30 en 162.
     Resultaat: `db_con` 0x4424 en 0x6148 decompileren nu (geen "Bad instruction count" meer in `db_con`; 8 functies laten de decompiler nog crashen); `dbpa` van 16 naar 11 mislukte functies (3 met nog een ongepatchte sprong, 8 crashes).
  5. **Aanroepdoelen:** een aanroep `lui at,hi; addiu at,at,lo; addu at,at,s8; jalr at` landt op **X + 0x7ff0** (bewezen: in `db_pub`, `db_con` en `dbpa` staat daar in 1.335 van de 1.958 aanroepen `sw ra,0(sp)` of `lui t0,0`; bij +0x7ff8 in 5). Ghidra laat de functie 8 bytes later beginnen (na `sw ra,0(sp); or t0,sp,zero`), dus `unaff_s8 + X` ↔ Ghidra-naam `FUN_(X+0x7ff8)`.
- `db_con` 0x4424 (na de patches leesbaar) = toestandsmachine van openstaande verzoeken (toestand op +0x1c: 0..6; soort op +0x15: 0/1/2/5), en 0x6148 = initialisatie van het gedeelde cachegeheugen (indeling, opslaan en terugladen van de cache). Geen van beide kijkt naar het compressieveld: dat gebeurt in `db_pub`.

**Bijvangst:** type 0x0b (sectie 12) = index van landenlijsten per beginletter (10-byte-records: paginapointer, teken, offset, aantal); type 0x0a (sectie 11) = landnamen. Tekst is **Latin-1** (`0xf6` = ö).

## Volgende stappen
1. Decoders voor 0x01 bij types 0x0e en 0x14–0x1e nabouwen (`db_pub` 0x3a3c/0x3c9c, 0x4b88/0x4228).
2. Velden van lijnen/knopen (P4 +0x0a..+0x1c, P5/P6 +6/+7, P11, P13, P14) via OSM-vergelijking; nu ook op 0x01-tegels (92 % van de wegtegels).
3. Andere lagen (types 0x04, 0x03, 0x02, 0x01, 0x06, 0x16, ...) bekijken: vermoedelijk dezelfde tegelstructuur op grotere schaal (zoomniveaus).
4. Naamtabellen (straten/plaatsen): codering bekend voor 0x01-tegels (zie tekstblok); ook ruwe/zlib-tegels hiermee vergelijken.
5. Voor zelf bouwen: een encoder (het omgekeerde van `tools/dec01.py`). De firmware leest ook ruwe (0x00) en zlib-pagina's (0x02), dus een eigen kaart kan zonder 0x01.
