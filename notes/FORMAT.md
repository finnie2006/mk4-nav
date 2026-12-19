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
- 0x00: eigen pagina (type 0x12, compressie 0).
- **Velden die de firmware leest (bewezen, `db_bh_read` 0x2ec8 en 0x4198; zie "Descriptor" bij Compressie 0x01):**
  | offset | waarde hier | betekenis |
  |---|---|---|
  | 0x1a | 0x0022 | formaatversie → descriptor+0x14 |
  | 0x22 | 0x0060 | → descriptor+0x16 (decoders: `< 9` → kortere offsetvelden) |
  | 0x24 / 0x26 | 0x0068 / 31 | offset / aantal van een lijst u16-ids → vlag descriptor+0x16a+id = 1 (alleen id < 0x2d). Hier: paginatypes 0..0x1e zonder 5. |
  | 0x28 / 0x2a | 0x00a6 / 93 | offset / aantal van de lijst `(u16 id, u16 grootte)` → descriptor+0x1e+2·id (alleen id < 0x97) |
  | 0x2c | 0x0200 | blokgrootte → descriptor+0x18 (alleen als versie > 0x18, anders 0x800) |
- De lijst `(id, grootte)` loopt dus van 0xa6 tot 0xa6+93·4 = 0x21a (de eerdere notitie "0x60..0x21f" was te ruim: 0x60..0xa5 zijn de velden hierboven en de typelijst).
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
- P3 (klassen): `aantal+1` × `(u16 lijn-offset, u16 knoop-offset)`; de laatste is een sentinel. Groep k bevat de lijnen met wegklasse k (`P4 +0x10 & 0xf`): **1.073 van 1.073** gekoppelde lijnen op twee tegels (zie "OSM-vergelijking"). De veerverbindingen in de IJsselmeer-tegel zitten allemaal in de laatste klasse.
- P4 (lijnen): `aantal+1` × 32 bytes, de laatste is een sentinel. `u16 beginknoop-offset, u16 eindknoop-offset, u16 vertex-offset`; de vertices lopen tot de vertex-offset van het volgende record. Bytes 6..31: zie "OSM-vergelijking van wegtegels" (lengte, peiling, richting, klasse en snelheid zijn tegen OSM getoetst; de rest is nog hypothese).
- P5 (lokale knopen): 8 bytes, `u16 x, u16 y, ?, ?`.
- P6 (randknopen): 16 bytes, `u16 x, u16 y, u32 ?, u32 pointer naar buurpagina, u16 offset in die pagina, u16 ?`. x of y ligt precies op 0 of op het maximum (de tegelrand).
- P7 (vertices): 6 bytes, `u16 x, u16 y, u16 ?` (derde veld meestal 0); de tabel wordt opgevuld tot een veelvoud van 4.
- P14 en verderop: strings (`\0`-gescheiden, kleine letters, Latin-1; zie het tekstblok bij "Compressie 0x01"): land, plaats, provincie in veel talen, straatnamen.
- Polylijn = beginknoop + vertices + eindknoop. Gevalideerd tegen OSM (zie boven).

### Andere verwijzingen
- Type-0x0e-pagina's (sectie 15) bevatten paginapointers naar type-0x00-pagina's (bijv. `50653b21`, `5186551b`; bewezen geldig). Vermoeden: zoek-/naamindex naar wegtegels.
- Type-0x09-pagina's (indexknopen): tabel van u16-offsets gevolgd door paginapointers naar type 0x00. Vermoeden: rasterindex per laag.
- Type-0x08-pagina's: op `00 10 2f fc 00 18` na leeg (96 blokken). Vermoeden: een tabel die bij het laden gevuld wordt.

## Compressie 0x01 — GEKRAAKT voor alle types die het gebruiken (0x00, 0x0e, 0x14–0x1e), `tools/dec01.py`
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

**Descriptor (bewezen):** `descriptor + 0x1e + 2·id` = de grootte uit de lijst `(u16 id, u16 grootte)` in blok 0. Voor wegtegels: kop 0x74 (id 0x0b), tabelparen op +8 (id 5), P0–P2 10 bytes (id 0x40), P3 4 (0x12), P4 0x20 (8), extra velden in P4 vanaf +0x1a (9), P5 8 (0x10), P6 0x10 (6), P7 6 (0x0c), P9 8 (0x0f), P10 8 (0x14), P11 6 (0x13), P12 6 (0x15), P13 8 (0x4c), P14 4 (0x59).

**Herkomst van de descriptor, versie en d16 (bewezen, uit de code):**
- `db_pub` leest versie en d16 via twee getters: 0x2930 = `lhu v0,0x14(desc)` en 0x2980 = `lhu v0,0x16(desc)`, met `desc` = gp−0x7f24. Die pointer zet 0x2508 op `basis + basis[0x24]`, waarbij `basis` (gp−0x7f38) de gedeelde datamodule is waaraan `db_pub` bij het starten koppelt (0xb0e0).
- Die datamodule maakt `db_con` 0x6148 aan. Woord [9] van de modulekop = offset van een blok van 0x1e8 bytes: de descriptor. `db_con` FUN_c964 vult die door 0x1ec bytes te lezen uit het bestand **`/c0/_129_/pm/compunit/nav/data/db_info`** (vast geheugen van de navcomputer, niet op de dvd) en te kopiëren met 0x13118.
- `db_info` wordt geschreven door **`db_bh_read`** (aanroepen van de schrijffunctie 0x540c op 0x36a4 en 0x592c). Die module bouwt de descriptor bij het openen van de database uit **blok 0 van DB_0** (0x2ec8, Ghidra FUN_2ec8 → 0x4198):
  - `desc+0x14 = blok0[0x1a]` (u16, hier **0x22**), `desc+0x16 = blok0[0x22]` (u16, hier **0x60**);
  - `desc+0x18 = blok0[0x2c]` (blokgrootte; alleen als versie > 0x18, anders 0x800);
  - `desc+0x1e+2·id = grootte` uit de lijst op blok0[0x28] (blok0[0x2a] paren, alleen id < 0x97);
  - `desc+0x16a+id = 1` voor elke id in de lijst op blok0[0x24] (blok0[0x26] ids, alleen id < 0x2d). **desc+0x193** (de keuze tussen 0x3a3c en 0x3c9c voor type 0x0e) is dus de vlag voor id **0x29**. Die staat niet in de lijst, dus 0 → type 0x0e gaat via 0x3a3c.
  - de overige velden (`desc+0`, `+4`/`+8`, `+0xc..+0x13`, `+0x197..+0x199`, `+0x19a` = 0x4c bytes tekst) komen uit andere bronnen (o.a. de eerste datapagina); niet verder uitgezocht. `db_bh_read` kiest daarbij zelf takken op versie < 0x1d en < 0x1f.
  - `dbd` leest en schrijft hetzelfde bestand ook, maar past alleen het u16 op +0x1e8 aan (standaard 0xb).
- **Gevolg voor de decoders:** alle versietakken in `db_pub` (> 0x13, > 0x14, > 0x16, > 0x1a, > 0x1c) zijn actief, want 0x22 is groter. Ook `d16 < 9` is onwaar: de P6-buuroffset (type 0) is 16 bits, T2+0x14 (type 0x0e) is `read(15)<<1`. De eerdere empirische waarden (versie ≥ 0x1b, d16 ≥ 9) kloppen daarmee; `tools/dec01.py` leest ze nu met `desc()` uit blok 0.
- **Checks en maskers erbij (bewezen):** in `db_pub` alleen `slti` na de getters: versie tegen 0x14, 0x15, 0x17, 0x1b en 0x1d (7 plekken), d16 tegen 9 (3 plekken: 0x3978, 0x4198, 0x676c); geen maskers. `db_bh_read` begrenst de ids (< 0x97 en < 0x2d), past de blokgrootte alleen toe bij versie > 0x18 (0 → 0x800) en controleert verder niets aan de versie. `db_con` stopt alleen als de blokgrootte kleiner is dan 0x200.
- **Hypothese:** blok0[0x22] (0x60) is gezien de naam in de code (d16, in `db_pub` alleen `< 9`) een tweede versienummer (subversie). Een betekenis als "offset van de lijst" klopt niet: die lijsten staan op 0x68 en 0xa6.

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

**Validatie type 0x00 (bewezen):** alle **91.651** 0x01-wegtegels pakken zonder fout uit. **217.740 van de 217.740** randknopen die ruwe/zlib-buurtegels naar een 0x01-tegel opgeven, komen exact overeen met de uitgepakte P6 (globale coördinaat `x0 + 64·x`, `y0 + 64·y`; 0 fout). De stroom eindigt bij 87.753 pagina's in het laatste blok, en bij 3.898 in het voorlaatste (daarna alleen opvulling). **Opvulling (bewezen, 91.651 van 91.651):** na het laatste veld volgt een stopbit `1` en dan nullen (bij een stroom die op een bytegrens eindigt is dat één byte `0x80`). Daardoor hebben 11.618 pagina's een staart die niet nul is.

**Snelle controle (`tools/dec01.py check`):**
- `python3 tools/dec01.py check --sample 200` — 200 willekeurige pagina's per type (vaste seed), ~1,5 min, waarvan ~85 s voor de buurtest van type 0. Zonder type 0: `--types e,14,15,16,1c,1d,1e` (~5 s).
- `--limit N` (de eerste N per type), `--types` (hex, kommagescheiden), `--no-p6` (buurtest overslaan), `--raw` (draai de invarianten op ruwe/zlib-pagina's: controle van de test zelf), `-v`.
- De buurtest voor type 0 werkt nu lokaal en in beide richtingen: volg de eigen P6-verwijzingen (buurpagina, offset) van de uitgepakte tegel en vergelijk de globale coördinaat met het P6-record in de buurtegel (ruw, zlib of zelf 0x01). Steekproef 200: 8.229 van de 8.229 goed (7.764 naar 0x01-buren, 465 naar ruwe/zlib-buren).
- De bitlezer leest nu met `int.from_bytes` in plaats van bit voor bit. Byte-identiek aan de oude versie (300 van 300 tegels, inclusief eindpositie); de 32 minuten van de oude volledige controle zaten vooral in het verzamelen van verwachtingen over alle tegels (`diff01.collect`).

### 0x01 bij type 0x0e (bewezen uit de assembly, `decode0e`)
Decoder `db_pub` 0x3a3c (type 0x0e als typevlag 0x29 niet gezet is, zie Descriptor) met tabeldecoder **0x32c0** (Ghidra crasht hierop, dus uit de assembly; mode = 4e argument, switchtabel op 0x3358 met index mode−0x69; fase = 5e argument op 8(sp)). Ten opzichte van type 0x00:
- **Letterlijk:** kop `sz[0x2b]` = 0x30 bytes (tabelparen op +8: T0, T1, T2), dan **u16 n** en een **opzoektabel van n × 12 bytes** die in de bron blijft staan (0x2ea0 geeft alleen een pointer en schuift op), dan 2 breedtebytes `w2c, w2b`. Geen P3/P9/P10/P12-achtige letterlijke tabellen.
- **Bitstroom** (`w09 = bits(aantal T1)`, `w11 = bits(aantal T2)`, `w1d = bits(n)`, geen sentinels):
  - **T0** (mode 0x69, `sz[0x2d]` = 8 B): `+0 = read(W)`; `+2 = read(2) + (read(1)<<4)` (byte); `als read(1): +3 = read(3), +4 = read(W)`, anders +3..+5 van prev; `+6 = T1-offset + read(w09)·6`.
  - **T1** (mode 0x94, `sz[0x41]` = 6 B, fase 0x1c): `+0 = T2-offset + read(w11)·0x18`; `+2 = read(1) ? read(w11)+2 : 1` (byte, aantal T2-records); `+3 = read(1)`.
  - **T2** (mode 0x95, `sz[0x42]` = 0x18 B): `v = read(w1d)`; +0..+7 en +0x10..+0x13 = de 12 bytes van opzoekrecord v; `als read(1)`: +8, +0xa, +0xc, +0xe elk `read(1) ? read(16) : read(w2c)`, anders alle vier 0x7fff; `+0x14 = read(d16<9 ? 13 : 15) << 1`; `+0x16 = read(w2b)`.
  - **Tekstblok** (0x2ec8, zelfde als type 0).
  - versie > 0x1c: **T1** nogmaals, fase 0x1d: `+4 = read(16)`.
- Niet nagebouwd: 0x3c9c (bij typevlag 0x29; dan T1 met grootte `sz[0x84]`, T2 via `sz[0x128]`, mode 0x8f/0x96). Komt in deze database niet voor.
- **Validatie (bewezen, alle 642 pagina's):** geen fout; de stroom eindigt altijd in het laatste blok; daarna **alleen nullen, zonder stopbit** (642 van 642; anders dan bij type 0). T1+4 is overal 0, zowel in 0x01 als in 700 zlib-pagina's, dus de laatste read slokt geen stopbit op. **Invarianten** (gelden ook op alle 78.162 ruwe/zlib-pagina's van type 0x0e): de T1-records `(u16 T2-offset, u8 aantal)` zijn uitgelijnd, niet-dalend, zonder gaten (bereiken mogen in elkaar liggen) en dekken T2 precies; T0+6 wijst naar een T1-record. 642 van 642 goed.

### 0x01 bij types 0x14, 0x15, 0x16, 0x1c, 0x1d, 0x1e (bewezen uit de assembly, `decode14`)
Decoder `db_pub` 0x4b88 met tabeldecoder **0x4228**. De fase die de decompiler kwijtraakte is het 5e argument op 8(sp): **0xe** in de eerste ronde, **0x14** in de ronde bij versie > 0x13 en **0x17** bij versie > 0x16 (uit `li t0,..; sw t0,0x8(sp)` vóór elke aanroep). Ten opzichte van type 0x00:
- **Letterlijk:** kop `sz[0x3d]` = 0x34 bytes (zes tabelparen op +8), dan 4 breedtebytes `w04, w03, w02, w01` (w01 ongebruikt). Geen letterlijke tabellen.
- **Kopveld +0x30** (`8 + sz[0x3f] + 0x10`): ≠ 0 → T3 = u16-coördinaten (4 B, deltacodering als bij type 0), 0 → T3 = 2 × u32 (8 B). Ook de stap voor verwijzingen naar T3 is 4 of 8.
- **Bitstroom** (`w05 = bits(aantal T3 + 1)`; T0, T1 en T2 hebben aantal+1 records, met sentinel):
  1. **T0** (mode 0x80, `sz[0x3b]` = 4 B): `+0 = read(7)`, `+1 = read(1)`, `+2 = read(W−1)<<1`.
  2. **T1** (mode 0x7f, `sz[0x3a]` = 0x14 B): `+0 = read(W)`; `+2 = T3-offset + read(w05)·stap`; `+4 = read(1) ? read(32) : read(w03)`; `+8 = read(32)`; `+0xc = read(32)`.
  3. **T2** (mode 0x81, `sz[0x3c]` = 0x10 B): `+0 = read(W)`; `+2` als bij T1; `+4 = read(1) ? read(32) : read(w04)`.
  4. **T3** (mode 0xac of 0xae): x/y met prefixcode `0` = +read(w02), `10` = −read(w02), `11` = read(16) (eerste record read(16)); of 2 × read(32).
  5. **Tekstblok.**
  6. versie > 0x13: 5 × read(8) = breedtes `w00, wff, wfe, wfd, wfc`; **T4** (mode 0x17, `sz[0x15]` = 6 B, fase 0x14): +0/+2/+4 elk `read(1) ? read(16) : read(wfe/wfd/wfc)`; **T1** fase 0x14: `+0x10 = read(W−1)<<1`, daarna `read(read(1) ? 16 : w00)` **gelezen en weggegooid** (ook in de assembly: geen opslag vóór de sprong naar het luseinde); **T2** fase 0x14: `+8 = read(W−1)<<1`, `+0xa = read(1) ? read(16) : read(wff)`.
  7. versie > 0x16: **T5** (mode 0x10, `sz[0x59]` = 4 B, fase 0x17): `+0 = read(W)`, `+2 = read(8)`, `+3 = read(5)`, elk met vlag 0 = prev (als P14 van type 0); **T1** fase 0x17: `+0x12 = read(W−1)<<1`; **T2** fase 0x17: `+0xc = read(W−1)<<1`; twee optionele tekstblokken (elk na `read(1) == 1`).
- **Validatie (bewezen, alle 14.225 pagina's: 250 + 2.265 + 11.049 + 544 + 103 + 14):** geen fout; de stroom eindigt in 14.188 gevallen in het laatste blok, in 37 eerder (daarna alleen opvulling of de staart hieronder). **Invarianten** (gelden ook op alle 8.774 ruwe/zlib-pagina's van deze types, 0 fout): T1+2 en T2+2 (inclusief sentinel) wijzen uitgelijnd en niet-dalend in T3; T1+0x12 wijst uitgelijnd in T5, of is een waarde kleiner dan de kop (gezien: 4, in ruwe én 0x01-pagina's; "geen verwijzing"). 14.225 van 14.225 goed. Voorbeeld van een uitgepakte 0x16-pagina: T1+0x12 = T5-offset + 4·i, T2+8 = T4-offset, T5+0 = stringoffsets in het tekstblok (de strings zijn leesbare plaatsnamen).
- **Na de laatste read van V32 (bewezen, alle 0x01-pagina's van deze types)** staat altijd een van drie vormen:
  - aantal T2 = 0 → alleen nullen (geen stopbit);
  - aantal T2 > 0 → een `1` direct na het eind en dan nullen;
  - aantal T2 > 0 → **extra data**: n2 records × (`vlag 0` = vorige waarde, `vlag 1` = read(16)) en dan een stopbit `1` en nullen. Bij alle 7.634 pagina's met extra data komt deze lezing precies uit op stopbit + nullen.
- **Hypothese:** die extra data is het veld **T2+0x0e**. Dat veld wordt door V32 niet uit de 0x01-stroom gelezen (blijft 0), maar is in zlib-pagina's van 0x15/0x16 in 83–92 % van de records niet-nul (alleen de lage byte; maximum 246 in een steekproef van 800 zlib-pagina's van type 0x16). De waarden uit de staart (o.a. 0, 73, 81, 105, 196, 150, 21, 14) overlappen sterk met die in zlib-pagina's. Waarschijnlijk is het een veld van een nieuwere formaatversie (data 0x22, hoogste versietak in V32 0x1d) dat V32 overslaat. `decode14(..., ext=True)` vult het in (gemarkeerd als buiten de firmware); `check` gebruikt dat om te laten zien dat de hele stroom verbruikt wordt.
- **Kleinste set checks om een 0x01-decoder voor deze types te valideren:** (1) geen uitzondering en geen overloop; (2) einde in het laatste blok, met daarna een van de staartvormen hierboven (0x0e: alleen nullen); (3) de verwijzingsinvarianten (0x0e: T1-dekking van T2 en T0→T1; 0x14–0x1e: T1/T2→T3 en T1→T5), eerst gecontroleerd op ruwe/zlib-pagina's met `--raw`. Een verkeerde breedte of veldvolgorde laat de stroom ontsporen; dan falen (2) en (3) bijna altijd tegelijk.

**Eerder data-onderzoek (blijft geldig):** de 41.453 buurverwijzingen landen allemaal op een P6-recordgrens; van elke randknoop ligt één coördinaat op de tegelrand; de waarden staan niet letterlijk of met vaste bitafstand in de stroom (klopt: x/y zijn deltas met prefixcode, en records hebben variabele lengte).

**Open:**
- Betekenis van de velden (P4 +0x0a..+0x1c, P5/P6 +6/+7, P11, P13, P14; bij 0x0e en 0x14–0x1e alle velden) via OSM-vergelijking.
- T2+0x0e bij types 0x14–0x1e: zie de hypothese hierboven. Ook nog onbekend: waarom 93 pagina's alleen een `1` na het eind hebben.
- 0x3c9c (type 0x0e met typevlag 0x29) en 0x3e18 (type 0x29) zijn niet nagebouwd: komen in deze database niet voor.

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
- **`db_info` (bewezen):** de DB-descriptor staat als bestand van 0x1ec bytes in `/c0/_129_/pm/compunit/nav/data/db_info`. `db_bh_read`, `db_con`, `dbd` en `dbq` bevatten elk dezelfde lees- en schrijffunctie (open modus 1, resp. 3 of aanmaken met modus 2). Alleen `db_bh_read` schrijft een nieuwe inhoud (gebouwd uit blok 0, zie "Herkomst van de descriptor"); `dbd` past alleen +0x1e8 aan. `db_bh_read` en `dbd` zijn na `mipsfix.py --ds` (82 + 37 sprongen in `dbd`) met Ghidra gedecompileerd.
- `db_con` 0x4424 (na de patches leesbaar) = toestandsmachine van openstaande verzoeken (toestand op +0x1c: 0..6; soort op +0x15: 0/1/2/5), en 0x6148 = initialisatie van het gedeelde cachegeheugen (indeling, opslaan en terugladen van de cache). Geen van beide kijkt naar het compressieveld: dat gebeurt in `db_pub`.

**Bijvangst:** type 0x0b (sectie 12) = index van landenlijsten per beginletter (10-byte-records: paginapointer, teken, offset, aantal); type 0x0a (sectie 11) = landnamen. Tekst is **Latin-1** (`0xf6` = ö).

## OSM-vergelijking van wegtegels (`tools/osmcmp.py`, 2026-12-19)

`osmcmp.py <lat> <lon>` zoekt de kleinste wegtegel die het punt bevat en pakt die uit. Daarna haalt het de OSM-wegen in dezelfde bbox op via Overpass; alleen de bbox wordt verstuurd en het antwoord wordt gecachet in `work/osm/`. Elk segment wordt gekoppeld aan de OSM-weg met de kleinste gemiddelde afstand (≤ 8 m). Het script schrijft kruistabellen en twee GeoJSON-lagen. De veldnamen komen uit OpenCarin (`03-road-network.md` §6.7). Hieronder staat wat **op onze schijf** klopt.

Getoetst op twee tegels:

| Tegel | Gebied | Compressie | Segmenten | Gekoppeld |
|---|---|---|---|---|
| `0x586ef8` | Utrecht-centrum | 0x01 | 806 | 758 |
| `0x586df4` | knooppunt Oudenrijn (A2/A12) | zlib | 390 | 315 |

**Data-bevestigd (deze twee tegels; nog niet schijfbreed):**
- **P4 +0x0c = lengte in meters.** De verhouding tot de geometrische lengte heeft mediaan 1,004 en 1,005 (p10–p90 0,99–1,02).
- **P4 +0x0e = peiling bij het vertrek uit de beginknoop**, in 1/256 slag (0 = noord, met de klok mee). Mediaan fout 1,0°; 859 van 877 binnen 10°.
- **P4 +0x0b bits 4–5 = rijrichting:**
  - 1 = alleen in opgeslagen richting: 167 van 200 eenrichting mee;
  - 2 = alleen tegen: 165 van 208;
  - 0 = tweerichting;
  - 3 = gesloten voor auto's (voetgangersgebied).
  - Afwijkingen zijn vooral fiets- en buspaden en kleine OSM-verschillen (HERE 2017 tegenover OSM 2026).
- **P4 +0x10 & 0xf = wegklasse**, gelijk aan de P3-groep (1.073 van 1.073):

  | Klasse | OSM `highway` |
  |---|---|
  | 0 | motorway en motorway_link |
  | 1–2 | primary/secondary |
  | 3 | tertiary |
  | 4 | unclassified |
  | 5 | residential |
  | 6 | pedestrian, footway, path, steps en service |

- **P4 +0x0a bits 0–4 = snelheidscategorie** (geen km/h). Hoe de categorie overeenkomt met OSM `maxspeed`:

  | Categorie | OSM `maxspeed` |
  |---|---|
  | 2 | voetgangers |
  | 5 | 30 |
  | 11 | 50 (soms 30) |
  | 22 | 80 |
  | 26 | 100 |
  | 31 | 130 |

**Hypothese (zwak of maar deels getoetst):**
- **P4 +0x1a → P2-record → +0 = naamoffset.** Bij 689 van 882 segmenten met een naam is die gelijk aan de OSM-naam. De rest:
  - alternatieve namen (brugnamen, wegnummers zoals `a12`);
  - koppelfouten;
  - een paar onzinstrings: daar wijst het P2-record kennelijk niet naar een naam (nog uitzoeken).
- **P4 +0x1c bit 3 = brug:** 27 van de 33 gekoppelde OSM-bruggen hebben bit 3, maar slechts 27 van de 60 segmenten met bit 3 zijn in OSM een brug (zonder bit 3: 6 bruggen tegen 1.007 andere segmenten). De richting klopt, de precisie is laag.
- **P4 +0x11 & 0xf = 9: korte verbinding binnen een kruispunt.** Gezien op 38 segmenten; geen OSM-tag om dit te toetsen. Rotondes (5/6) komen in deze tegels niet voor.

Uitvoer staat in `work/osm_utrecht.txt`, `work/osm_oudenrijn.txt` en `work/osm/<blk>_{schijf,osm}.geojson`. Die bestanden blijven buiten git, omdat het schijfdata zijn.

## Schrijftest voor de emulator (`tools/patchimg.py`, 2026-12-19, nog niet getest)

`patchimg.py` kopieert het image en vervangt in één wegtegel een straatnaam door een even lange naam. De offsets schuiven dus niet, en pointer, type en lengte van de pagina blijven gelijk. Daarna zet het de pagina terug als zlib (`0x02nn`, nn = aantal uitgepakte blokken), leest hem uit het nieuwe image terug en vergelijkt hem. Met `cmp` gecontroleerd: alle verschillen met het origineel liggen binnen de gepatchte pagina.

Twee images, in `work/img/`:

| Image | Tegel | Wijziging | Wat het test |
|---|---|---|---|
| `test_a_zlib.bin` | `0x586df4` (Oudenrijn, was al zlib) | `mercatorlaan` → `testlaan mk4`; zlib 13.892 van 14.328 bytes | Accepteert de unit een opnieuw ingepakte zlib-tegel? Hebben pagina's geen checksum? |
| `test_b_01naarzlib.bin` | `0x586e35` (Kanaleneiland/Oog in Al, was 0x01) | `beethovenlaan` → `testlaan mk4b`; zlib 19.080 van 19.448 bytes | Kan een 0x01-tegel als zlib terug (onze uitgepakte bytes zijn wat de firmware verwacht)? |

Derde image, `test_a2_wetzlar.bin`: het is lastig om in de emulator naar Utrecht te navigeren (de standaardpositie ligt bij Wetzlar, 50°34′07″N 8°30′26″O). Daarom zijn in de zlib-tegel `0x599d2f` op die positie alle **102 straatnamen** vervangen door `test a test a …` (`--alle-namen`, via P4 +0x1a → P2 → naamoffset). Zlib past: 19.400 van 19.960 bytes. Rond Wetzlar zijn alle wegtegels zlib; de dichtstbijzijnde 0x01-tegel die als zlib past (`0x599d9c`) ligt 25 km zuidelijker.

**Resultaat in de NavX-emulator (2026-12-19, bewezen):** `test_a2_wetzlar.iso` start normaal. De kaart bij de startpositie toont de straatnaam `TEST A TEST A TES` en een wegnummerschild `TEST`. De rest van de tegel wordt normaal getekend; route en begeleiding naar Utrecht werken. Daarmee is bewezen:
- de MK4-software (in de emulator) accepteert een wegtegel die wij hebben aangepast en opnieuw met zlib hebben ingepakt;
- er is geen checksum per pagina die dat tegenhoudt;
- straatnamen én wegnummerschilden op de kaart komen uit de namen van de wegtegel (P4 +0x1a → P2).

Test B in deze vorm: `test_b2_usingen.bin`. Tegel `0x599d9c` (Usingen, ~25 km zuidelijk van de start) stond op de schijf als 0x01. Hij gaat nu als zlib terug (`0x0157` → `0x0257`, zlib 22.435 van 23.544 bytes, 198 namen), met alle straatnamen vervangen door `test b …`. **Resultaat (2026-12-19):** de route van de startpositie naar een straat in Usingen wordt berekend (50 km) en de bestemmingsvlag staat in Usingen, zonder crash of hangen.
- **Sterk bewijs:** de routeplanner moet het bestemmingssegment uit deze omgezette tegel lezen.
- **Nog niet gezien:** de namen `TEST B` op de kaart. Op de getoonde schaal staan geen straatnamen of K-wegnummers, en inzoomen bij de bestemming lukte (nog) niet.

Beperkingen:
- 0x01 pakt ongeveer twee keer zo goed in als zlib. Van de 68 0x01-tegels rond Utrecht passen er maar 4 als zlib in hun eigen blokken.
- Groeien kan alleen door verwijzingen te herschrijven: in 0x0e, P6-buren, het rooster 0x09 en 0x03 S8.
- Naar verwachting verandert alleen het kaartlabel. Zoeken op straatnaam loopt via 0x0e en de tries en toont dus nog de oude naam.

## Geometrietest: ordeningsregels en verplaatsen (`tools/tile0edit.py`, 2026-12-19)

`tile0edit.py check` toetst op een uitgepakte wegtegel de schrijfregels die OpenCarin op een Renault CNI1 vond (`03-road-network.md` §6.7; daar crashte de unit als R1 of R2 niet klopte). `tile0edit.py move` verplaatst een straat zonder een offset te veranderen.

**Bewezen op deze schijf** (300 willekeurige wegtegels, seed 7: 139.552 segmenten, 108.802 lokale knopen; plus `0x599d2f`, `0x599d9c`, `0x586df4` en `0x586ef8` los):
- **R1: beginknoop (+0x00) = het einde met de laagste (x, y), lexicografisch met x eerst.** Klopt bij 139.552 van 139.552. Met y eerst klopt het maar bij 52 %, dus de volgorde is echt (x, y).
- **R2: P5 is binnen elke P3-groep op (x, y) gesorteerd.** 2.100 van 2.100 groepen. P3 +2 is de eerste knoop van de groep.
- **R4: de P3-groep van een knoop = de laagste klasse van zijn segmenten**, 108.802 van 108.802. De segmentgroep = klasse (+0x10 & 0xf), 139.552 van 139.552.
- **R3: knoopcycli.**
  - P5 +4 = eerste segment. Daarna loopt de keten via +0x06 (de knoop is het begin) of +0x08 (de knoop is het einde).
  - De leden zijn precies de segmenten met die knoop: 108.802 van 108.802 P5- en 12.566 van 12.566 P6-knopen.
  - **P5:** de cyclus sluit naar het eerste lid (86.059 van 86.059) en een enkel segment wijst naar zichzelf (22.743 van 22.743). Elke cyclus loopt met de klok mee op vertrekpeiling (+0x0e bij een beginknoop, +0x0f bij een eindknoop), kleinste peiling eerst (86.059 van 86.059).
  - **P6 (randknoop): geen cyclus maar een lijst die op 0 eindigt.** 117 van 117 meerledige lijsten, en een enkel segment heeft 0 (12.449 van 12.449). Van de meerledige lijsten lopen er 97 met de klok mee en 20 niet (in 19 tegels). Dat past bij OpenCarins uitzonderingen op de tegelrand.
- **Afgeleide velden tegenover onze geometrie** (sferisch, R = 6.371.008,8 m, lokale meter-schaal in het midden van de tegel):
  - +0x0c / lengte heeft mediaan 1,001–1,002 (p10–p90 0,97–1,03);
  - +0x0e is de peiling van de beginknoop naar het **eerste** volgende punt, en +0x0f die van de eindknoop naar het voorlaatste punt. Mediaanfout 0,8–1,0°, en 98–99,6 % ligt binnen 10°.
- **Schijfbreed (alle 99.355 wegtegels, `work/ref/tile0_regels_alle.txt`):**
  - R1 klopt bij 46.090.612 van 46.090.619 segmenten. Er zijn 7 uitzonderingen in 7 tegels, nog niet bekeken.
  - R2 klopt bij 695.485 van 695.485 groepen en R4 bij 35.917.221 van 35.917.221 knopen.
  - De P5-cycli kloppen qua leden bij 35.917.221 van 35.917.221, en 28.523.359 van 28.523.361 lopen met de klok mee (2 uitzonderingen).
  - De meerledige P6-lijsten lopen bij 31.352 met de klok mee en bij 9.522 niet. Daarvoor geldt dus geen ordeningsregel.
- Een knoopvlag (P5 +6) met bits 15–14 < 3 heeft ook een grof niveau (twin in 0x01–0x03, zie OpenCarin §6.7). De lage byte 1/2 markeert de twee knopen van een kruising zonder verbinding (zelfde x,y).
- Het P2-record (10 bytes: naamoffset, 0, verwijzing naar een P1-record, twee plaatsnaamoffsets) bevat geen coördinaten.
- **Idempotentie:** P5 sorteren en alle cycli opnieuw leggen volgens de regels hierboven laat 274 van 274 tegels zonder P6-uitzondering byte-identiek. Alleen de 28 tegels met niet-kloksgewijze P6-lijsten veranderen. `move` legt daarom alleen knopen opnieuw waarvan een vertrekpeiling echt verandert.

**Wat `move BLK:NAAM:DX,DY` doet:**
- Het verplaatst de vertices (P7) van de straat en de lokale knopen (P5).
- Knopen met een grof niveau, kruisingsknopen en randknopen (P6) blijven staan.
- Voor elk geraakt segment wordt de lengte herberekend, met de eigen verhouding +0x0c/geometrie van dat segment. Bij een zuivere verschuiving blijft de lengte staan.
- De peiling wordt alleen herberekend als de eerste poot verandert.
- Daarna wordt P5 per groep opnieuw gesorteerd (records verwisselen, S4 +0x00/+0x02 bijwerken) en worden de cycli opnieuw gelegd.
- Zou een segment moeten omkeren (R1), dan stopt het script.
- `check` vooraf en achteraf mag geen nieuwe fouten tonen. Daarna gaat de pagina als zlib terug (`patchimg.schrijf`).

**Test C: `work/img/test_c_geometrie.iso`.** In tegel `0x599d2f` is `hans sachs strasse` **80 m naar het noorden** geschoven (+62 lokale eenheden in y). Zijn naam is `verschoven noord v`, zodat hij herkenbaar is.
- Geraakt: 4 segmenten van de straat en 5 verplaatste knopen. Daardoor ook 9 aansluitende segmenten van 6 andere straten (gabriel-, rathenau-, georg-lauber- en hans-breuer-strasse, untergasse, niedergirmeser weg), die worden uitgerekt. 10 knoopcycli zijn opnieuw gelegd en P5 hoefde niet opnieuw gesorteerd.
- De straat ligt nu ongeveer op 50,5717–50,5725° N, 8,5026–8,5078° O; het origineel ligt 80 m zuidelijker. De auto staat op 50,5686° N, 8,5072° O, dus ~330 m noordwestelijk van de auto.
- Zlib: 19.893 van 19.960 bytes. Met `cmp` gecontroleerd: alle 19.736 verschillende bytes liggen in de pagina.
- **Resultaat in de NavX-emulator (2026-12-19, bewezen):** het image start normaal en de kaart rond de auto wordt getekend. Twee schermafbeeldingen met dezelfde uitsnede en schaal, één van test A (originele geometrie) en één van test C, zijn pixel voor pixel vergeleken (`work/ref/test_c_diff.png`, buiten git). Het enige echte verschil is Hans-Sachs-Straße:
  - de straat ligt ~25 schermpixels (= 80 m) noordelijker;
  - de aansluitende dwarsstraten zijn mee uitgerekt;
  - linksboven loopt een schuin verbindingsstuk.

  Precies wat de tool berekende. Daarmee is bewezen dat de MK4-software de kaart tekent uit P5-knopen en P7-vertices (via S4 +0x00/+0x02/+0x04) en een tegel met verplaatste knopen, herberekende lengte en peilingen en opnieuw gelegde cycli zonder crash accepteert. Het label werd op deze schaal niet getoond.
- **Route (2026-12-19, bewezen):** bestemming Hans-Sachs-Straße in Wetzlar, op de oude naam gezocht via 0x0e. De unit berekent een route van 0,5 km en geeft begeleiding (pijl, afstand). De routelijn uit de schermafbeelding is uitgelijnd op dezelfde uitsnede (`work/ref/test_c_route.png`):
  - de route loopt vanaf de gele weg naar het noorden over een dwarsstraat;
  - hij kruist de **oude** ligging zonder af te slaan en volgt het uitgerekte stuk van de dwarsstraat;
  - hij slaat pas op de **nieuwe** ligging af en eindigt daar; de voet van de vlag staat op de nieuwe lijn.

  De routeplanner gebruikt dus de verplaatste knopen, de nieuwe lengtes/peilingen en de opnieuw gelegde cycli. De oude ligging bestaat voor hem niet meer.
- **Nog te testen in de emulator:**
  - het label `verschoven noord` bij inzoomen;

## Test D: segment + knoop toevoegen uit OSM (`tools/osminject.py`, 2026-12-19)

Am Kellerkopf (Wetzlar-west, tegel `0x599d56`) eindigt bij HERE (Q4 2017) doodlopend in knoop `0x5ab4`. In OSM loopt de straat nog 276 m door (way 692948577, nieuwbouw). Die verlenging is uit de OSM-coördinaten als **één nieuw segment met een nieuwe eindknoop** toegevoegd. Het image is `work/img/test_d_kellerkopf.iso`; in de emulator wordt het nieuwe stuk getekend (zie hieronder).

### 1. Inventaris: wat verandert er bij één extra segment + knoop (bewezen tenzij anders vermeld)
**Binnen de tegel** (`tools/tile0lay.py`; catalogus getoetst op 300 tegels: 1.672.567 van 1.672.569 pointers geldig):

| Wat | Velden |
|---|---|
| Nieuw S4-record (32 bytes) | +0/+2 knopen, +4 eerste vertex, +6/+8 cyclus, +0x0c lengte, +0x0e/+0x0f peilingen, +0x12/+0x14/+0x16/+0x1e lege bereiken (= waarde van het volgende record), +0x1a straatrecord (S2); overige velden van een voorbeeldsegment, +0x1d bit 0 (huisnummers) = 0 |
| Nieuwe P5-knoop (8 bytes) | x, y, +4 eerste segment, +6 vlaggen `0xd100` (niveau 3, bit 12, N = 1 = doodlopend) |
| Bestaande knoop | N (bits 8–11) 1 → 5 bij graad 2; cyclus opnieuw met de klok mee |
| P7 | vertices aan het eind van het vertexbereik van de klassegroep |
| Plaats in S4 | eind van de eigen klassegroep. S4 heeft binnen een groep **geen** andere ordening: S2, beginknoop en (x, y) zijn niet gesorteerd, alleen +4 loopt mee (755 groepen) |
| Plaats in P5 | op (x, y) binnen de groep (R2) |
| Daarna schuiven op | S3, de S4-records erachter, S5, S6, S7, S9, S8, S10–S14 en de tekstblob. Elke pointer wordt per doelsectie omgerekend |
| Opvulling | na elke sectie nullen tot een veelvoud van 4 (300 van 300 tegels). De tegel blijft minstens zo lang als het origineel (kop +7 = aantal sectoren) |
| Niet aangeraakt | kopwoorden 0x54–0x73 (+0x58 = oudertegel; 0x60–0x6a onbekend, geen pointers volgens de steekproef). ~~S2 +8 is geen pointer~~ **Gecorrigeerd in Test E:** S2 +8 is wél een S14-pointer (stadsdeellijst); de waarde 4 betekent "geen lijst". In Test D/D2 is +8 daardoor niet meegeschoven (wijst 0x70 bytes te vroeg); tekenen en routeren hadden daar geen last van |

**Round-trip:** parse en herbouw zonder wijziging geven 2.301 van 2.301 tegels byte-identiek.

**Buiten de tegel** (`tools/xref0.py`, volledige scan van 0x04, 0x0e, 0x10 en 0x17 plus de buren uit S9/S6). Bij `0x599d56`:

| Verwijzing | Aantal | Effect van invoegen aan het eind van klasse 5 (S4 `0x49a4`) |
|---|---|---|
| 0x04 huisnummers (kop +0x0c, record i = S4-record i, aantal op +0x0a) | 1 blok | record `7fff×4, 0` invoegen op index 603, aantal +1 |
| 0x0e straatnamenindex (BLOCK_ID, u16 S4-offset, u16 aantal) | 540 runs in ~200 pagina's | 60 runs (klasse 6) +32, in 25 zlib-pagina's; geen run over de grens |
| 0x10 (BLOCK_ID, u16 S4-offset, u16 vlag) | 66 | geen (alle vóór het invoegpunt) |
| 0x17 TMC | 11 | geen (hoofdwegen, offsets vóór het invoegpunt) |
| P6-twins in de buren (+8 BLOCK_ID, +12 S6-offset) | 52 in 4 tegels | alle 52 verschuiven (S6 schuift op) |
| S10/S13 van de buren (+4 S4-offset) | 0 | — |
| Alleen BLOCK_ID (0x03 S8, 0x09, kop +0x58, S9) | — | geen: de tegel houdt zijn blokken |

**Herpakken:**
- Gewijzigde zlib-pagina's worden opnieuw met zlib (niveau 9) ingepakt, in hun eigen blokken (`patchimg.pack`).
- Buurtegel `0x59a41f` is **CF=1** en past niet als zlib (17.379 > 15.864). De P6-twin-offset staat in de 0x01-stroom als vaste `read(16)` (d16 ≥ 9; `dec01` geeft nu de bitpositie terug in `info["p6twin"]`). Die 16 bits zijn op hun plek overschreven: geen encoder nodig, de stroom wordt niet langer.
- Controle: opnieuw uitpakken geeft precies de verwachte pagina. Het einde van de bitstroom (bit 123.819) en de staart (stopbit + nullen) zijn gelijk gebleven.
- Een CF=1-pagina waarin iets anders dan zo'n vast veld verandert, kan nog niet (dan is een encoder nodig).

**Variant D2 (zichtbaar vanaf de startpositie):** `work/img/test_d2_service.iso`.
- In `0x599d2f` is OSM-way 1147588017 (`highway=service`, 71 m, 3 vertices) toegevoegd als klasse-6-segment. Hij begint bij knoop `0x5af0` (Gabelsbergerstraße); voorbeeldsegment `0x4500`.
- Hij ligt 110–170 m ten noorden van de auto. HERE heeft hier geen weg.
- Omdat klasse 6 de laatste groep is, komt het segment vóór de S4-sentinel. Er verschuift dus geen enkele S4-offset van een ander segment: 0x0e (681 runs) en 0x10 (135) blijven gelijk.
- Wel aangepast: het 0x04-record en 67 twins in 4 buren (6 zlib-pagina's).
- Alle controles na het schrijven slagen. Met `cmp` gecontroleerd: 72.924 bytes, alleen in die 6 pagina's.
- Klasse 6 is niet routeerbaar voor auto's (OpenCarin: `can_traverse`), dus D2 toetst alleen het tekenen.

### 2. Tegenover OpenCarin (`carin/parser/cf1/tile00.py`, `03-road-network.md` §6.7; alleen gelezen)
- **Komt overeen:**
  - de pointercatalogus;
  - de fysieke volgorde 0 1 2 3 4 5 6 7 9 8 10 11 12 13 14;
  - S2 +8 is geen pointer;
  - de lijst van externe verwijzers (0x0e, 0x10, 0x17, 0x04, P6-twins, S10/S13; alleen BLOCK_ID: 0x03 S8, 0x09, +0x58, S9).
- **Preciezer bij ons:**
  - "na S11 en S12 twee nulbytes" is in feite opvulling tot 4 na élke sectie;
  - P6-ketens zijn lijsten die op 0 eindigen, ook met meerdere leden, en 9.522 van 40.874 lopen niet met de klok mee;
  - S4 heeft binnen een groep geen ordening.
- **Wat OpenCarin niet heeft:** in-place patchen van een CF=1-buur. Hun `encode_type00` geeft nooit dezelfde bytes (CODEC-0027) en op de DVD schreven ze alleen zlib-tegels met ≥ 142 bytes vrij.
- `carin/serializer/` is leeg en hun DVD-writer is "design only". Niets daarvan is op een MK4 getest; dat geldt (nog) ook voor Test D.

### 3. Het script en zijn validatie
- **Commando:** `python3 tools/osminject.py --blk 599d56 --way 692948577 --knoop 5ab4 --out work/img/test_d_kellerkopf.bin`.
- **Koppeling aan de bestaande straat:** het OSM-punt dat het dichtst bij de knoop ligt wordt het aansluitpunt; de punten ervoor overlappen het HERE-stuk en vallen weg. Ligt dat punt binnen 5 m van de knoop, dan vervangt de knoop het.
- **Afgeleide velden:** snelheid uit `maxspeed`, rijrichting uit `oneway`, lengte en peilingen uit de geometrie.
- **Resultaat:**
  - 12 vertices; nieuwe knoop op lokaal (1012, 628);
  - lengte 258 m (OSM 276 m minus het overlappende stuk); peilingen 66/165;
  - snelheidscategorie 5 (zone 30), klasse 5 en het straatrecord van `am kellerkopf`.
- **Validatie vóór het schrijven:** secties en opvulling, alle 7.318 pointers, de monotone dekkingen en S3, R1/R2/R4 en de cycli (geen nieuwe fouten), en de 603 oude segmenten (vorm, naam en velden gelijk).
- **Validatie na het schrijven** (uit het image):
  - 30 zlib-stromen zijn afgesloten en de opvulling is nul; kop +7 klopt;
  - de 0x01-staart is `stop1`, net als vóór de patch;
  - 52 van 52 twins kloppen heen en terug (zelfde absolute coördinaat, wijzen terug);
  - het 0x04-aantal is gelijk aan S4;
  - 540 van 540 0x0e-runs en 66 van 66 0x10-verwijzingen wijzen nog naar hetzelfde segment (naam en vorm);
  - met `cmp`: alle 332.410 verschillende bytes liggen in de 31 geschreven pagina's.

**In de emulator (2026-12-19, zelf bediend via `tools/emu/`, headless Chrome + CDP, uploadblokkade aan):**
- **Bewezen:** het image start, de kaart opent zonder fout, en op schaal 100 m bij GPS 50,5826 / 8,4611 wordt Am Kellerkopf ten oosten van het oude doodlopende eind doorgetrokken tot de nieuwe eindknoop. De vorm volgt OSM. Het origineel toont op dezelfde plek niets, en de omliggende straten zijn gelijk (schermafdrukken in `work/emu/`, `vgl_d.png`). De adreszoeker vond "AM KELLERKOPF" al eerder (handmatige test).
- Daarmee is ook aangetoond dat de grotere 0x04-telling en de in-place gepatchte CF=1-buur geen leesfout geven bij het tekenen.
- **Valkuil:** na het wisselen van schijf (Eject + nieuw image) toont de nav nog de oude kaartdata: het eerste "origineel" was pixel-identiek aan test D. Vergelijk dus altijd vanuit een verse emulatorsessie per image.
- **Routeren bewezen:** auto (vaste GPS) op de nieuwe eindknoop (50,58243 / 8,46222), bestemming Deutschland → Aßlar (centrum). De nav berekent een route van 2,5 km met als eerste instructie "0 m links". Op 100 m loopt de witte routelijn vanaf de auto over het nieuwe segment naar het westen en dan via het oude Am Kellerkopf verder; niet-gebruikte straten (Wilhelmstraße) blijven bruin (`work/emu/d_route_*.png`). Het ingevoegde segment, de nieuwe knoop en de herschreven P5-cyclus worden dus door de routeplanner gebruikt, zonder eigen 0x0e-run.
- **Nog open:** D2 (tekenen van de serviceweg).

**Hypothesen en risico's (nog niet getoetst):**
- dat de firmware de kopwoorden 0x60–0x6a niet als tellers gebruikt;
- dat een groter aantal records in 0x04 ook bij huisnummerzoeken geaccepteerd wordt (bij tekenen wel);

### 4. Wat er nog ontbreekt voor een hele regio
- **Grove niveaus 0x01–0x03:**
  - samengevoegde klasse 0–2-segmenten (kortste pad van dezelfde klasse), knoopvlaggen bits 15–14, het S8-rooster en de kop +0x58;
  - nodig voor uitgezoomde kaarten en voor routes over lange afstand (NavX #52).
- **Ruimtelijke index:** 0x07 (laagdescriptoren), 0x08 en 0x09 (raster → BLOCK_ID's) en de quadtree-wortel. Nodig zodra er tegels bijkomen, verdwijnen of opsplitsen (dichte gebieden: NavX #29).
- **Tegels die niet meer passen:**
  - verplaatsen naar nieuwe blokken betekent alle BLOCK_ID-verwijzingen herschrijven (0x03 S8, 0x09, +0x58, S9, S6 +8, S10/S13 +0, 0x0e, 0x10, 0x04 +0x0c, 0x17);
  - of de hele database opnieuw indelen;
  - of een CF=1-encoder voor betere compressie.
- **Zoeken op naam en adres:** 0x0e (gesorteerde runs met huisnummerbereiken), de tries 0x0d/0x0f/0x11 en de 0x04-huisnummers voor nieuwe straten.
- **Overige lagen:**
  - POI's (0x06, NavX #72) en TMC (0x17/0x19);
  - de achtergrond- en labellagen 0x14–0x16 en 0x1c–0x1e: water, bebouwing, plaatsnamen.
- **ISO-mastering:**
  - de database staat als één ISO 9660-bestand met DB_1 op 2³¹ (gat tussen DB_0 en DB_1);
  - een dual-layer DVD-9 met laagovergang, volumelabel `NAV_DB_21734`, blok 0-kop (versie, descriptors);
  - eventuele controles van de unit op schijf-ID of versie zijn niet uitgezocht;
  - branden en testen op echte hardware (de emulator is geen unit).

## Test E: OSM-aanvulling over een gebied (`tools/osmgap.py`, `tools/tile0ins.py`, `tools/osmaanvul.py`, 2026-12-19)
**Doel:** ontbrekende OSM-autowegen automatisch in de bestaande HERE-tegels zetten (de HERE-kaart blijft het skelet).

### Analyse (`osmgap.py`, Wetzlar 8,42–8,56 × 50,52–50,61; 13 tegels, 8.490 segmenten, 7.179 OSM-autowegen)
- Een OSM-monster (om de 3 m) is gedekt binnen 12 m van een HERE-segment. Niet-gedekte stukken van ≥ 25 m zijn gaten; gaten die een OSM-knoop delen vormen een component.
- Overgeslagen: `service=parking_aisle/driveway/drive-through/emergency_access`, `access=private/no`, `area=yes` (1.942 wegen).
- Resultaat: 980 gaten, 698 componenten, 80,7 km. Daarvan is 69,5 km `service`; `residential` 6,3 km, `secondary` 2,8 km.

| Klasse | Betekenis | Componenten | km |
|---|---|---|---|
| A | aanbouw aan 1 bestaande P5-knoop | 108 | 9,7 |
| B | tussen bestaande knopen | 25 | 2,9 |
| C | splitsen van een bestaand segment nodig | 422 | 41,9 |
| D | geen aansluiting | 28 | 2,2 |
| E | over een tegelgrens / randknoop | 37 | 13,9 |
| V | vormafwijking van dezelfde straat (geen nieuwe weg) | 78 | 10,3 |

### Nieuw bewezen of afgeleid
- **S14 (4 B):** per S2-record één eigen record `(tekst, 4, 8)` op S2 +6 (bij wegnummers `(tekst, 4, 16)`). Achteraan in S14 staat een lijst met stadsdeelnamen `(tekst, 4, 0)`.
- **S2 +8 = S14-pointer naar die stadsdeellijst** (bewezen op 400 tegels): waar S2 +2 een stadsdeel noemt, staat op +8 dezelfde tekst (13.543/13.543); +8 loopt monotoon op. In 127 van de 400 tegels zijn er geen stadsdelen en staat +8 overal op 4. `tile0lay` rekent +8 nu mee om (pointercontrole: +26.178 geldige pointers, geen nieuwe fouten; round-trip 300/300).
- **S2 is gesorteerd op naam** met accenten als grondletter (ü = u, ö = o); ongenoemde records staan vooraan en het slotrecord achteraan.
- **Tekstblob:** `Lay.blob_end` = laatste niet-nul byte + 1, dus zonder de afsluitende nul van de laatste tekst. Nieuwe tekst moet met een scheidingsnul beginnen.
- **Highway → klasse/snelheid** (uit de gedekte segmenten rond Wetzlar; meest voorkomend): residential 5/5, living_street 5/2, service 6/2, unclassified 4/11, tertiary 3, secondary 2, primary 1, trunk/motorway 0.
- **zlib:** de unit leest elke geldige stroom; `patchimg.pack` kiest nu de kleinste over een paar zlib-instellingen.

### Invoegen (`tile0ins.py` + `osmaanvul.py`)
- Per tegel één herbouw met alle componenten: knopen op OSM-kruispunten, lussen geknipt met een extra knoop, vorm vereenvoudigd (Douglas-Peucker 1,5 m), bestaande S2 hergebruikt of een nieuwe straat (S2 + S14 + tekst) toegevoegd.
- Externe verwijzingen in drie stappen over alle tegels samen (gedeelde 0x0e-pagina's; twins tussen twee herbouwde buren via de mapper van die buur).
- Nog niet: een knoop naar een andere klassegroep verplaatsen (bv. een woonstraat aan een serviceknoop), splitsen van segmenten (C), tegelgrenzen (E).
- Benadering voor C (2026-12-20, alleen gereedschap, geen formaatkennis): `osmgap --snap N` zet een aansluiting midden op een segment op het dichtstbijzijnde segmenteind binnen N m (voorkeur voor een eind waarvan de knoopgroep ≤ de klasse van de nieuwe weg); `osmaanvul` geeft een stuk dat op een knoop van een hogere groep aansluit de klasse van die groep. Er verandert niets aan bestaande segmenten, dus geen gevolgen voor 0x04/0x0c/0x0e/0x10. Parklaan Venray (tegel 0x5822da): verschuivingen 19–34 m, dry-run groen; nog niet in de emulator getest (**vermoed** goed, want het is technisch klasse A/B).

### Test E (`work/img/test_e_aanvul.iso`): 9 componenten in 3 tegels
- `0x599d56` (8 segmenten, o.a. Herderstraße, Sudetenweg, Schulstraße), `0x599cdd` (5, o.a. Hans-Joachim-Danckworth-Straße als lus), `0x599d7e` (4, Galgenbergring met nieuwe naam).
- 216 zlib-pagina's + 3 in-place 0x01-pagina's; alle controles vóór en ná het schrijven slagen.
- **Emulator (bewezen):** Galgenbergring wordt getekend als lus met aftakking aan de bestaande wijk; het origineel toont daar niets (`work/emu/vgl_e_galgenberg.png`). Op 100 m staan hier in beide images geen labels. Route vanaf de lus naar Aßlar (1,4 km) loopt over de nieuwe segmenten (`work/emu/e_route_*.png`).
- **Nog niet getoetst:** of de nieuwe naam ergens wordt getoond (op deze schaal geen labels; niet vindbaar via adresinvoer zonder 0x0e).

### Test F (`work/img/test_f_dillfeld.iso`): proef #67 Dillfeld, 1 tegel
- **Wat er is ingevoegd:** component #67 in `0x599d2f`, klasse A: 3 segmenten, 3 nieuwe knopen, 220 m, geen nieuwe naam.
  - OSM-way 122243429 (`residential`, Dillfeld) verlengt de doodlopende Dillfeld vanaf knoop `0x5c48` naar het zuiden.
  - OSM-way 1562177942 (`service`, zonder naam) takt daarvan af naar het oosten, als klasse 6.
- **Controles, alle in orde:**
  - in de tegel: 638 oude segmenten ongewijzigd, R-regels in orde;
  - buiten de tegel: 164 runs in 0x0e en 26 verwijzingen in 0x10 verschoven, 67 twins, 3 records in 0x04;
  - na het schrijven: 66 zlib-pagina's ok, twins heen en terug 67, 681 runs in 0x0e en 135 verwijzingen in 0x10 naar dezelfde straat, 0x04 ok.
- **Emulator (bewezen, 2026-12-19, verse sessie per image, GPS 50,5636 / 8,4870, 100 m):**
  - **Tekenen:** in Test F loopt Dillfeld door tot voorbij de auto, met de dunne serviceweg naar het oosten. Het origineel heeft daar niets (326 pixels verschil; `work/emu/vgl_f_x3.png`). Het kaartbeeld op 1 km is pixelgelijk.
  - **Routeren:** met de auto op het nieuwe zuidelijke stuk (50,56345 / 8,48657) en bestemming Aßlar toont de nav als huidige straat "DILLFELD, WETZLAR", 600 m tot een rotonde (links) en 2,5 km in totaal. De witte routelijn begint bij de auto op het nieuwe segment (`work/emu/f_route_op_nieuw_x3.png`). De serviceweg wordt niet gebruikt, zoals verwacht bij klasse 6.
  - Op het uiterste eindpunt (50,56310 / 8,48672) koppelt de nav de auto aan de nabije B49-oprit, terwijl de route toch over Dillfeld loopt (`work/emu/f_route_x3.png`). Dat is map-matching, geen fout in de kaart.

### Test G (`work/img/test_g_namen.iso`, op basis van Test E): Galgenbergring vindbaar via adresinvoer (`tools/namen0e.py`)
- **Opzet:** stap 1 uit `notes/ONTWERP-namenindex.md`.
  - In de Wetzlar-lijst (0x0E `0x6233d`) is één T0-rij ingevoegd op index 1451, tussen `gaensweide` en `gänsweide`. Daarbij horen één T1 (op 577, +3 = 0) en één T2 (op 829): de run `0x599d7e` S4 `0x2cc4`, 4 segmenten, huisnummers `7fff×4`. De naam staat achteraan in de tekst (+15 B).
  - 0x0F: het Wetzlar-`g`-blad (`0x30020+0x7f98`) krijgt aantal 74 → 75. Van de 214 bladeren naar deze pagina hoeft er geen te verschuiven.
- **Bewezen op deze pagina:**
  - Parsen en opnieuw opbouwen zonder wijziging is byte-identiek. De tekst begint direct na T2, de tekstpointers zijn absolute pagina-offsets en tussen T1 en T2 zit opvulling tot een veelvoud van 4.
  - Test E had deze pagina al gewijzigd (verschoven runs), dus de bouw moet op dat image voortbouwen.
- **Ruimte:** de 0x0E-pagina wordt 17.324 van 17.400 B zlib (76 B over), de 0x0F-pagina 17.979 van 19.448 B.
- **Controles vóór en na het schrijven, alle in orde:**
  - alle 1.522 oude rijen zijn ongewijzigd (naam, vlag, B, stadsdeel, links);
  - de T1-invarianten gelden en het blad is gesorteerd;
  - de nieuwe T2 wijst naar 4 segmenten met de naam `galgenbergring`;
  - alle 214 bladeren dekken dezelfde namen, plus de nieuwe.
- **Emulator (bewezen, 2026-12-19):**
  - Deutschland → WETZLAR → Road → `G` geeft de lijst GABELSBERGERSTRASSE, GABRIELSTRASSE, GAENSWEIDE NAUBORN, **GALGENBERGRING** (`work/emu/g_lijst_gal_x3.png`).
  - Kiezen werkt zonder crash; Destination input toont dan WETZLAR / GALGENBERGRING (`g_bestemming.png`).
  - Dest. guide berekent een route vanaf de standaardpositie (3,8 km). Met de auto ~200 m westelijker staat de vlag op het overzicht bij de lus (`g_vlag_overzicht_x3.png`). Op 100 m staat de lus in beeld; de vlag is daar niet apart vastgelegd.
- **Nog niet:** de landelijke lijst ("galgenbergring, wetzlar"), stadsdeelrijen, huisnummers en pagina's die overlopen.

### Groesbeek (osmgap 5,90–6,00 × 51,74–51,80; 2026-12-19): geblokkeerd door 0x01
- **osmgap:** 14 tegels, 7.812 segmenten, 1.055 OSM-autowegen. Er zijn 87 gaten in 72 componenten, samen 8,0 km.
  - Per klasse: A 9 (0,66 km), B 5 (0,39), C 34 (3,40), D 2 (0,94), E 6 (0,94), V 16 (1,63).
  - Per highway: service 4,73 km, unclassified 1,89, residential 1,25, tertiary 0,10.
- **Beste kandidaat:** #42 Rentmeester in `0x582fe9`.
  - 56 m residential, bestaande naam, aansluiting op knoop `0x68d4` (graad 2 → 3).
  - De xref-scan is in orde: 383 runs in 0x0e, 51 verwijzingen in 0x10, 1 in 0x04, 2 in 0x17, 58 S6-twins, geen ongeldige.
  - De dry-run herbouwt de tegel correct: 731 oude segmenten gelijk, R-regels in orde.
  - De tegel past daarna echter niet meer: als zlib 18.051 B, terwijl er 15.864 B ruimte is.
- **Oorzaak:** alle 6 tegels met componenten van klasse A of B zijn **0x01**, en geen ervan past als zlib, ook ongewijzigd niet:

  | Tegel | Tekort als zlib (B) |
  |---|---|
  | `0x582f9e` | 731 |
  | `0x582fac` | 1.255 |
  | `0x582fcd` | 1.498 |
  | `0x582fe9` | 2.190 |
  | `0x583015` | 627 |
  | `0x583ece` | 1.369 |

- **Conclusie:** buiten de zlib-gebieden (zoals Wetzlar) is aanvullen pas mogelijk met een **0x01-encoder voor type 0x00**, of door een tegel naar grotere blokken te verplaatsen. Dat laatste betekent alle BLOCK_ID-verwijzingen herschrijven.

### 0x01-encoder voor wegtegels (`tools/enc01.py`, 2026-12-19)
- **Werking:** het spiegelbeeld van `dec01.decode0`. Voor elk veld dat de decoder leest, kiest de encoder de bits zo dat decode0 exact de gegeven uitgepakte pagina teruggeeft:
  - "kopieer van vorige" waar dat kan, anders het veld zelf;
  - verwijzingen worden terug omgerekend naar een index (bijv. P4 +0x12 → index in P10). Een verwijzing die geen recordgrens is, of een P4-verwijzing naar de sentinel (die decodeert als 0), geeft een fout;
  - de bits die de decoder weggooit (P0 modus 0x14) worden 0.
- **Vrije keuzes:** `b74` (breedte van P4 +0x0c) en `b75` (breedte van de xy-delta's) staan alleen in de stroom, direct na de 0x74-byte kop. De encoder kiest ze los van elkaar op minimale bitkosten. Tekst: één blok van het eind van de laatste tabel tot en met de nul na de laatste niet-nulbyte. Daarbij tot 6 woordenboekwoorden, gretig gekozen op bitwinst, plus een kortste ontleding (DP) over de directe codes. Tekens zonder code moeten via een woord (alleen < 0x80).
- **Stopbit (bewezen, 400 van 400 originele tegels):** type-0-stromen eindigen met een 1-bit en daarna nullen. De encoder doet hetzelfde en controleert het.
- **Tekstbereiken:** bij ~5 % van de tegels gebruikt het origineel het tweede extra tekstblok (versie > 0x16) voor de laatste paar namen. Eén samengevoegd blok decodeert identiek.
- **Round-trip (bewezen):**
  - 1.000 van 1.000 willekeurige 0x01-wegtegels plus de 6 Groesbeek-tegels zijn byte-identiek na `decode0(encode0(u))`, zowel met de bronbereiken als met het automatische bereik;
  - de nieuwe stroom is steeds iets **kleiner** dan het origineel, met gemiddeld 359 B restruimte in de bestaande blokken. Voor `0x582fe9`: 15.778 B tegen 15.813 B in het origineel, dus 94 B over.
- **Inpakken:** `patchimg.pack` pakt een wegtegel die al 0x01 was weer als 0x01 in, met zlib als terugval. Een zlib-tegel gaat eerst als zlib, met 0x01 als terugval. `schrijf` leest elke pagina met de juiste decoder terug.

### Test H (`work/img/test_h_groesbeek.bin`): #42 Rentmeester in een 0x01-tegel
- **Bouw:** `osmaanvul.py --naam groesbeek --comp 42`, vanaf het origineel. 1 segment (73 m) en 1 nieuwe knoop, aangesloten op `0x68d4`. De tegel is herbouwd (731 oude segmenten gelijk, R-regels in orde) en als **0x01** ingepakt: 15.790 van 15.864 B, dus **74 B rest**.
- **Buiten de tegel:** 69 runs in 0x0e en 4 verwijzingen in 0x10 verschoven, plus 58 S6-twins. 27 zlib-pagina's en 4 in-place 0x01-pagina's.
- **Nacontrole:** 27 keer zlib_ok, 5 keer 0x01 met stopbit, twins heen en terug, 383 runs in 0x0e en 51 verwijzingen in 0x10 naar dezelfde straat, 0x04 in orde.
- **Emulator (bewezen, 2026-12-19, `work/emu/vgl_h_x3.png`):** in het origineel eindigt de routelijn op het oude doodlopende eind en staat de auto naast de weg. In Test H buigt de routelijn bij `0x68d4` af naar het oosten en loopt door de auto: de nav map-matcht op het nieuwe stuk en routeert vanaf daar. Het oude zuidelijke stompje is als gewone straat getekend.

### Verplaatsen naar meer blokken: inventaris (2026-12-19, deels bewezen)
- **Geen vrije ruimte:** pagina's liggen aaneengesloten en elke sectie `[B, C]` heeft één type. Groeien kan dus alleen door de tegel elders neer te zetten en alle `(blok<<8)|n`-verwijzingen om te zetten.
- **Schijf:** DB_1 is het laatste bestand; het image eindigt precies op de laatste pagina (`0x6e2916`, type 6). Een DVD5 (2.298.496 sectoren) heeft nog ~32 MB over. Blok 0 bevat **geen** veld met de databasegrootte of het laatste blok (gezocht op eindblok, groottes en aantal pagina's).
- **Ruimtelijke index (bewezen voor `0x582fe9`):** index-knoop `0x3415c1` (type 0x09, sectie 1, zlib, 2 blokken) bevat de tegelpointer `582fe91f`. De eerdere notitie "oplopend gesorteerd" klopte niet; zie hieronder.
- **Groottegrens (vermoed):** de grootste uitgepakte pagina is bij bijna elk type exact 96 blokken; `0x60` staat in blok 0 op +0x08 en +0x22 (`d16`). Vermoedelijk de maximale paginagrootte (buffer). Dat `d16` een subversie is, blijft ook mogelijk; we houden 96 blokken aan als harde grens.

### Kan een tegel achteraan DB_1 staan? Ghidra- en data-onderzoek (2026-12-19)
- **Opbouw van een 0x09-knoop (bewezen op `0x3415c1`):** het tabelpaar op +8 is `(0x14, 0x400)`: 1.024 u16 = 512 cellen `(begin, eind)`, elk een **inclusief offsetbereik** in de pointerlijst. Het tabelpaar op +0xc is `(0x814, 0x63)`: 99 tegelpointers van 4 B. Een cel wijst dus direct naar zijn pointers; de lijst wordt niet op pointerwaarde doorzocht.
- **Volgorde (bewezen, alle 29.909 0x09-pagina's):** van de knopen met ≥ 2 pointers zijn er **5.781 niet gesorteerd** en 1.157 wel. Binair zoeken op blok of pointer zou het origineel al breken, dus de firmware rekent niet op die volgorde.
- **Pointerbits (bewezen, `dbpa`/`db_con`):** bestand = bits 31–30 plus bit 7, blok = bits 29–8 (22 bits, per bestand), aantal = bits 6–0 (max 127). Er zijn geen andere vlaggen. In DB_1 (bestand 1) is blok `0x2e2917..0x3fffff` vrij in de pointerruimte (~585 MB bij 512-byteblokken).
- **Sorteren in de firmware:** `dbpa` heeft vergelijkingsfuncties op (bestand, blok, u16) (`FUN_0001acec`; `s8+0x12cfc` / `+0x12cb8`). Die worden alleen meegegeven aan `0x2b088(verzameling, 8, cmp)`: een gesorteerde verzameling **in RAM** van op te halen pagina's. Dat werkt voor elke pointerwaarde.
- **Bereikcontrole op bloknummer:** de enige gevonden is het "venster" in `dbpa` (`FUN_00030720/00030924/00030b48`, gp−0x72c8 +0x30/+0x38/+0x3c). Als het venster actief is en de pagina erbinnen valt, volgt een apart pad; anders gaat de pagina via de gewone blokcache. Het venster wordt gezet door `FUN_0002cb28`, samen met `desc+0x0c..0x12`, bij het wisselen van gegevensbron. Het is geen sectiegrens.
- **Sectietabel (blok 0 +0x220):** de descriptorbouw (`db_bh_read` `FUN_000041a0`) gebruikt hem niet. `0x220` komt in `db_pub/db_con/dbpa/dbc/dbq` alleen voor als OS-9-opstartargument. Er is geen code gevonden die secties van B tot C afloopt. Lijsten zijn expliciet gekoppeld (0x0e +0x28/+0x2c volgende/vorige, S6-buren, 0x09-cellen).
- **Boomwandeling in `dbpa` (`FUN_00005bbc`):** records van `desc+0x70` (= id 0x29, 12 B) met de pointer op +0 en de vlag knoop/blad op +5. De wandeling is lineair en recursief, zonder zoeken op waarde.
- **Firmware-tekstdecoder:** codes `0x1c..0x20` geven een index (v−0x21)·0x20 vóór de woordenboekbuffer. `enc01` gebruikt alleen `0x21..0x26`.
- **Conclusie (sterk vermoed, niet bewezen):** er is geen blokkade gevonden voor een tegel achteraan DB_1. De index wijst via expliciete pointers, de volgorde is vrij en er is geen sectiecontrole gevonden. Voorbehoud:
  - niet alle modules zijn gedecompileerd (`navboot`, `gsw_tools`, `ssw_tools`, `0102`, delen van `BMWM01S`);
  - de 0x02-dispatch in `db_pub` (0x2a48) en enkele functies in `db_con`/`dbpa` crashen de decompiler;
  - het definitieve bewijs is een test in de emulator, die de echte firmware draait.

### Verhuis-dry-run (`tools/ptrscan.py` + `tools/verplaats.py`, 2026-12-19)
- **Volledige pointerscan:** alle 365.339 pagina's worden uitgepakt en op elke byte-offset (4 uitlijningen) doorzocht op geldige paginapointers. Dat kost 167 s op 14 kernen; 0 pagina's zijn niet uit te pakken. Cache: `work/ref/ptrscan_<image>.bin`.
  - Voor een testimage gaat het incrementeel (`--basis`): byte-gelijke pagina's nemen het resultaat over. Gecontroleerd op image H: 1 entry verschilt (de herbouwde tegel); een verse scan van die pagina plus 300 willekeurige geeft 0 afwijkingen.
- **Verwijzers naar een wegtegel (bewezen voor `0x582fe9`, 508 + eigen kop):**

  | Soort | Aantal | Controle |
  |---|---|---|
  | 0x0e T2 +0x10 (straatnaamrun) | 383 | S4-offset en aantal geldig |
  | 0x10 record van 8 B | 51 | S4-offset geldig, vlag 0/1 |
  | 0x00 buur S6 +8 | 58 | twin = S6-record van de doeltegel |
  | 0x03 S8 (rooster van 256 × 4 B, één per bedekte cel) | 8 | in de tabel, uitgelijnd |
  | eigen S10 (+ S4-offset) | 6 | S4-offset geldig |
  | 0x00 buur S9 (8 B) | 4 | in de tabel |
  | 0x17 TMC (x, y, pointer) | 2 | coördinaat binnen het tegelkader |
  | 0x09 indexlijst | 1 | in de pointerlijst |
  | 0x04 kop +0x0c | 1 | vaste plek |

  `xref0.py` kende 0x09, S8 en S9 nog niet (ze bevatten geen S4-offset, dus voor herbouwen in place maakte het niet uit). De S10-records zitten in de tegel zelf en worden door `tile0ins` meegeschoven.
  - Buiten DB_0/DB_1 (TPD, CARINET, …) is de pointer niet gevonden. Gecomprimeerde TPD-inhoud is alleen ruw doorzocht.
- **Verhuizen (dry-run, in het geheugen):** de tegel gaat naar het eerste vrije blok na de database (`0x6e2917` → pointer `6e29171f`, bestand 1). De oude pagina blijft liggen. Alle verwijzers krijgen de nieuwe pointer en gaan opnieuw ingepakt in hun eigen blokken:
  - 83 keer 0x0e, 3 keer 0x10, en 0x09, 0x04, 0x03 en 0x17 (alle zlib);
  - 4 buurtegels als 0x01 via `enc01`.
  - Past een verwijzer niet meer, dan verhuist hij recursief mee, met een diepte- en luslimiet; de keten staat in het rapport.
- **Nacontrole (in het geheugen):** alles opnieuw uitgepakt. De oude pointer komt 0 keer voor buiten de oude kop, de nieuwe 508 keer, en de eigen verwijzingen (7) zijn omgezet.
- **ISO:** DB_1 groeit met 16.896 B en het volume van 2.282.594 naar 2.282.602 sectoren. Op een DVD5 blijft 32,6 MB over. `isoinfo -l/-d` op een kopie van de systeemsectoren toont de nieuwe groottes.
- **Grenzen getest:**
  - 97 blokken → STOP;
  - `--test-krap 0x10` → doorverhuizen van 0x10-pagina `0x31e405`, die stopt op een onbekende verwijzer (type 0x11 `0x2c3654` offset `0xa590`);
  - `--diepte 0` → STOP op de dieptelimiet.
- **Nog niet:**
  - verwijzers naar andere paginatypes dan wegtegels (die staan niet op de witte lijst, dus STOP);
  - in-place bitpatch voor 0x01-pagina's zonder encoder (0x0e/0x14–0x1e; die gaan als zlib als het past, anders STOP);
  - schrijven van het image, inclusief dynamische DB-groottes in `cpr.py`.

### Test I (`work/img/test_i_verhuisd.bin`): tegel verhuisd naar het eind van DB_1 (2026-12-19, bewezen)
- **Gereedschap:** `cpr.py` leest extent en grootte van DB_0/DB_1 per image uit de ISO-directory (`iso_db`). `walk.index_voor(src)` maakt een pagina-index per image (snel pad: originele index + koppen controleren + verder lopen voorbij het oude eind). `verplaats.py --out` schrijft het image: een kopie, de gewijzigde pagina's op hun plek, de nieuwe pagina's aaneengesloten achteraan DB_1, en de grootte van DB_1 (directoryrecord, LE+BE) en het volume (PVD) bijgewerkt. **DB_1 krijgt de exacte bytegrootte** (31 × 512); die hoeft geen veelvoud van 2048 te zijn, ook in het origineel niet.
- **Image I** = image H + tegel `0x582fe9` (met #42) verhuisd naar `6e29171f` (31 blokken, 0x01). Er zijn 94 verwijzers opnieuw ingepakt; DB_1 is 1.548.905.472 bytes en het volume 2.282.602 sectoren.
- **Nacontrole op schijf (bewezen):**
  - `isoinfo -l/-d` is ok, en `isoinfo -x /DB/DB_1` levert de nieuwe grootte, met de staart `6e29171f 0000 0145`;
  - een byte-vergelijking van het hele image laat 706 verschillende sectoren zien, allemaal verwacht;
  - alle geschreven pagina's zijn teruggelezen en uitgepakt, en kloppen;
  - de index telt 365.340 pagina's (+1);
  - een volledige pointerscan van image I (incrementeel) geeft: de oude pointer 0 keer buiten de oude pagina, de nieuwe pointer 508 keer + 7 keer eigen.
- **Emulator (bewezen):**
  - het beeld en de route bij `0x68d4` zijn gelijk aan Test H (`work/emu/vgl_hi_x3.png`);
  - zoeken naar Groesbeek → Bellevue (een straat in de verhuisde tegel) geeft direct een route van 0,1 km met de vlag op Bellevue;
  - het console-log toont geen fouten of paniek, en alle DB-processen leven.
- **Controleproef I0** (`test_i0_oudgewist.bin`, de oude pagina `0x582fe9` op nul gezet): de kaart wordt volledig getekend, dus de firmware leest de tegel van de nieuwe plek. De route is in I0 niet opnieuw doorlopen.

### Verwijzers naar wegtegels: aanvullingen (2026-12-20)
- **0x0c (stad) verwijst naar segmenten (bewezen in de data):** 53.279 van de 53.333 tegelpointers in 150 willekeurige 0x0c-pagina's worden gevolgd door een geldige S4-offset van die tegel (u16 op +4); de rest is toeval. `xref0` (type 0x0c, veld "stad"), `tile0ins.extern` (S4 omzetten) en `osminject.post_check` nemen 0x0c nu mee, en `verplaats` heeft 0x0c op de witte lijst.
  - **Gevolg voor oudere tests:** Test E/G herbouwden tegel `0x599d7e` zonder de 9 0x0c-verwijzingen om te zetten. Die bleven dus op oude S4-offsets staan. In de emulator viel dat niet op, maar het was niet correct. De Wetzlar-bouw via `kaartbouw` zet ze om (`0x0c_zelfde_straat: 9`). Test H/I (`0x582fe9`) hebben geen 0x0c-verwijzingen.
- **0x10, vlag 2:** naast 0 en 1 komt ook vlag 2 voor (1.900 van 25.163 records in 60 pagina's), altijd met een geldige S4-offset. De witte lijst staat nu 0/1/2 toe.
- **0x19 = verbindingsnet tussen tegels (vermoed):** alle 282 pagina's zijn zlib. 82.965 van de 83.011 tegelpointers staan 4-uitgelijnd met u16 `0x0001` op +14, meestal naast pointers naar andere 0x19-pagina's. De u16 op +12 (bijv. `0x34b0`) valt niet op een recordgrens van een tegeltabel. Daarom vermoed: geen tegel-offsets. `kaartbouw` staat tegels met 0x19-verwijzers toe, met een waarschuwing. `verplaats` herschrijft de pointer alleen bij dit recordpatroon.
- **Nog onbekend (harde stop):** 0x15 (gezien bij `0x582f72`) en TMC-records (0x17) met de indeling x, y, 0, pointer en een punt buiten de tegel (bij `0x582fac`).
- **Toevallige treffers:** bij 365.000 pagina's komt een 4-byte pointerwaarde ook toevallig voor in bitstromen of tekst. Een vondst op een **oneven** offset kan geen MIPS-pointerveld zijn: `verplaats` deelt die in als "toeval", herschrijft hem niet en telt hem apart. De nacontroles staan de oude pointer alleen op precies die offsets toe. Even, onbekende vondsten blijven een harde stop.

### Meerdere verhuizingen in één run (`verplaats`/`kaartbouw`, 2026-12-20, bewezen op schijf)
- `Verhuizing` werkt met een overlay: pagina's die al in het geheugen gewijzigd zijn (herbouwde tegel, 0x0e na `extern`/`namen0e`) gelden als uitgangspunt. Na elke verhuizing worden de index en de DB_1-lengte (`vrij`) bijgewerkt.
- Een verwijzer die in dezelfde run al verhuisd is, wordt op zijn nieuwe plek bijgewerkt. Zijn eerdere in-place versie vervalt, want de oude plek blijft ongewijzigd en is dood.
- **Proef** `0x582fe9` + `0x582f72` (buren) op image H, geschreven:
  - op schijf 508/508 + 7 eigen en 157/157 + 1 eigen;
  - 0 onverwachte verschillen;
  - de index telt +2 pagina's.
  - De oude pagina's verwijzen nog naar elkaar, maar niets verwijst meer naar hen (gecontroleerd op hun eigen pointer).
- `walk.verhuiskaart(image)`: een nieuwe type-0-pagina achter het oude eind hoort bij de originele tegel met dezelfde bbox (kop +0x44). Zo werken `osmgap` en `kaartbouw` ook op een image met eerder verhuisde tegels (image I: `0x582fe9 -> 0x6e2917`, en het gat #42 is weg).
- **Namenlaag en verwijzingsoffsets:** het invoegen van T2-records in een 0x0E-pagina verschuift de offsets van de bestaande T2-verwijzingen. `kaartbouw.verschuif_hits` lijnt de oude en nieuwe T2-lijst uit, en de nacontrole leest daarna de juiste velden.
- **Keuze van de stadslijst:** een stadslijst kan over meerdere 0x0E-pagina's verdeeld zijn; Wetzlar staat in `0x6233d` (a–g) en `0x6235f` (h–w). Een pagina kan ook lijsten van meerdere plaatsen bevatten. `namen0e.kies_pagina` kiest daarom het **blad** met de meeste rijen naar de tegel. Voor `galgenbergring` is dat `0x6233d`, zoals in Test G; daar wordt ingevoegd op T0[1451].

## Vergelijking met OpenCarin (2026-12-19)

[fdemusso/OpenCarin](https://github.com/fdemusso/OpenCarin) (MIT) is een groot Engelstalig/Italiaans project voor hetzelfde CARiN-formaat (MK3/MK4, Renault CNI1, VDO). Het is gekloond in `work/opencarin` (commit `5509b30`, buiten git). Let op: die repo bevat zelf firmwarebinaries (`firmware_extracted/`, `*.asm`) en een hardcoded tekentabel (`CHARMAP` in `carin/parser/cf1/constants.py`). Daarom nemen we er **geen bestanden of blobs** uit over. Hun "DVD 21734" is onze schijf (`11-writer-design.md` noemt `High_2019_WE_SC_SL.bin`; de aantallen per type zijn gelijk).

**Bewezen (eigen run, `tools/cmp_opencarin.py`):** hun Python-decoders (`carin/parser/cf1`) krijgen onze descriptor mee (versie 0x22, d16 0x60, groottes uit blok 0) en geven dan **byte-identieke** uitvoer met `dec01.decode(ext=True)`. Kopbytes 6–7 zijn niet vergeleken, omdat OpenCarin daar eigen breedtes zet. Resultaten:

| Type | Identiek |
|---|---|
| 0x00 | 91.651 van 91.651 (volledige run, 52 min, `work/ref/cmp_oc_type0.txt`) |
| 0x0e | 642 van 642 |
| 0x14 | 250 van 250 |
| 0x15 | 2.265 van 2.265 |
| 0x16 | 11.049 van 11.049 |
| 0x1c | 544 van 544 |
| 0x1d | 103 van 103 |
| 0x1e | 14 van 14 |

De T2+0x0e-staart is meegerekend. `carindb-rs` (Rust) is niet gedraaid: er is geen Rust-toolchain en we installeren niets zonder toestemming. Hun eigen claims (91.651 van 91.651 en dezelfde aantallen per type, `04-cf1-codec.md` §9.11.11–12) komen overeen met de onze.

**Descriptorvelden: stand in OpenCarin tegenover de onze**
- **Versie (`blok0[0x1a]`, DB-REL 34 = 0x22):**
  - OpenCarin leest de versie ook van +0x1A (FW-0009 en FW-0010 *verified* op instructieniveau).
  - Hun pass 0x1B ("DB-REL ≥ 27") staat op CODEC-0019 *partial*. Bij ons staat de `slti`-check 0x1b in de assembly van `db_pub`.
- **d16 (`blok0[0x22]` = 0x60):**
  - OpenCarin noemt dit de "sub-revision". Ze kozen de waarde aanvankelijk data-gedreven (`calibrate()` geeft 9); de check is `< 9`.
  - Dezelfde twee breedtes als bij ons: P6 14/16 bits (`0x676c`) en 0x0e T2+0x14 13/15 bits (`0x3978`).
  - Dat de buffer in `db_bh_read` blok 0 is, staat bij hen nog op **FW-0011 *partial***. Bij ons is de keten bewezen: blok 0 → `db_bh_read` 0x2ec8/0x4198 → `db_info` → `db_con` → `db_pub`. Daarmee is hun open punt gesloten.
  - Hypothese bij beide: het is een (sub)versienummer en geen offset.
- **Opvulling na pass 0x1B (type 0):** bij hen CODEC-0006 *partial*. Bij ons bewezen op deze schijf: 91.651 van 91.651 eindigen op stopbit + nullen. Geen firmware leest dat bit.
- **Type 0x0e:**
  - Hun decoder is een port van de **m68k-firmware (CC-93 `pbp`)**, niet van de RR-firmware. Het verschil tussen RR en Mk3 is bij hen open (CODEC-0017 *partial*: 10 blokken; CODEC-0016 *partial*). Ook de keuze 0x3a3c/0x3c9c via `L+0x193` is daar open.
  - Bij ons komt `decode0e` rechtstreeks uit RR 0x3a3c/0x32c0, en de keuze volgt uit typevlag 0x29 in blok 0 (= 0 → 0x3a3c).
  - Bij ons is er ook de **fase 0x1d** (T1+4 = read(16) bij versie > 0x1c). Die ontbreekt bij hen ("+4-5 sconosciuti, lasciati a 0"). Op deze schijf geeft dat hetzelfde resultaat, omdat T1+4 overal 0 is.
- **Types 0x14–0x1e:**
  - Beide decoders zijn een transcriptie van RR `sub_004b88`/`sub_004228`, met dezelfde passes.
  - De **S2+0x0e-staart** (onze T2+0x0e) leiden ze ook uit de data af en niet uit de firmware (`decoder_14._s2_tail`): "no available RR build reads it, meaning unknown". De status is bij beide gelijk: **hypothese**.
  - Ze hebben extra checks die wij nog niet draaien, en die zijn de moeite waard om over te nemen:
    - het eerste record is altijd expliciet;
    - een expliciete waarde is nooit gelijk aan de vorige;
    - de terminator is 0;
    - S3-punten liggen binnen de bbox;
    - namen beginnen op het begin van een string;
    - S2+8 ligt op een recordgrens in e4.

**Routering en serializer volgens OpenCarin (gelezen, niet nagekeken)**
- **Wegnet:**
  - Types 0x00–0x03 vormen samen de routeerbare graaf: 0x00 is het straatniveau, 0x01–0x03 zijn grovere niveaus. Grove tegels zijn op de DVD zlib en hebben S4-records van 26 bytes.
  - 0x0e is de straatnaamdirectory: S2 wijst naar runs van S4-segmenten in 0x00, plus huisnummers.
  - Veldbetekenissen staan in `03-road-network.md` §6.7. Bekend zijn knooppointers, volgende-segment-ringen, lengte, richting, klasse, verboden afslagen en TMC. Veel daarvan is bij hen *partial*.
- **0x02 (zlib):**
  - De dispatch is dezelfde als in onze lezing (`& 0xf00 == 0x200` → `sub_006ee8`). Het exacte pad voor kaartpagina's staat bij hen niet verder uitgewerkt.
  - CF=0 en CF=2 zijn bit-voor-bit terug te schrijven, met zlib level 9 (CODEC-0026 *verified*).
- **Serializer:** `carin/serializer/` is leeg. De encoders staan in `cf1`:
  - `encode_type00`: de round-trip decodeert gelijk, maar de bytes zijn nooit identiek (CODEC-0027);
  - `encode_type0E`: alleen in Python, 10 van 10;
  - voor 0x14–0x1e is er geen encoder (CODEC-0028);
  - `tile00.py` parset een uitgepakte 0x00-tegel en bouwt hem weer op. De docstring dient als pointercatalogus.
- **CNI1 tegenover MK4-DVD:**
  - Alle hardwaretests met eigen wegen, grove tegels en POI's draaiden op een **Renault CNI1 met cd 2952**: DB-REL 22, sectoren van 2048 bytes, subrevisie 8, ruwe CF=0-tegels. Daar geldt:
    - de startknoop moet de laagste (x,y) hebben;
    - S5 moet per niveaugroep op (x,y) gesorteerd zijn; anders crasht de unit;
    - knoopcycli lopen met de klok mee op peiling.
  - Op de MK4-DVD (21708/21734) is **niets op een unit getest**:
    - de rotonde-edit op 21708 is "not run on a unit";
    - de writer voor 21734 is "design only";
    - er is geen brander of blanco disc.
  - Hun stelling "voor een DVD volstaan CF=0 + CF=2" komt overeen met onze dispatch-lezing, maar is op MK4-hardware onbewezen.

**Advies:** gebruik OpenCarin als **referentie en vergelijkingsorakel**, niet als upstream-basis. Behoud onze eigen tools en neem gericht over.
- **Waarom niet als basis:**
  - De decoders zijn op onze schijf byte-identiek, dus overstappen levert niets op.
  - Hun repo bevat firmwarebinaries en de tekentabel. Dat botst met onze regel "geen firmwarebytes in git": een fork of vendoring zou die meenemen.
  - Zij gebruiken externe pakketten (osmium, shapely, click); wij alleen de stdlib.
- **Wat het overnemen waard is (met bronvermelding, MIT):**
  - de extra orakelchecks hierboven;
  - de pointercatalogus en schrijfregels voor 0x00 (`tile00.py`, §6.7);
  - de veldbetekenissen van het wegnet als hypothesen om zelf tegen OSM te toetsen;
  - later eventueel de encoderlogica (zonder `CHARMAP`).
- **Wat wij kunnen teruggeven** (als de gebruiker dat wil):
  - de bewezen descriptorketen (hun FW-0011);
  - de RR-structuur van 0x0e (0x3a3c, fase 0x1d, keuze via typevlag 0x29);
  - de volledige P6-buurtest (217.740).

## Volgende stappen
1. ~~0x01-decoders voor 0x0e en 0x14–0x1e~~ (klaar, `tools/dec01.py`; open: T2+0x0e).
2. Velden van lijnen/knopen (`tools/osmcmp.py`; lengte, peiling, richting, klasse en snelheid zijn al data-bevestigd op twee tegels; nu schijfbreed en de rest: P4 +0x0a..+0x1c, P5/P6 +6/+7, P11, P13, P14) via OSM-vergelijking; nu ook op 0x01-tegels (92 % van de wegtegels).
3. Andere lagen (types 0x04, 0x03, 0x02, 0x01, 0x06, 0x16, ...) bekijken: vermoedelijk dezelfde tegelstructuur op grotere schaal (zoomniveaus).
4. Naamtabellen (straten/plaatsen): codering bekend voor 0x01-tegels (zie tekstblok); ook ruwe/zlib-tegels hiermee vergelijken.
5. Voor zelf bouwen: een encoder (het omgekeerde van `tools/dec01.py`). De firmware leest ook ruwe (0x00) en zlib-pagina's (0x02), dus een eigen kaart kan zonder 0x01.
