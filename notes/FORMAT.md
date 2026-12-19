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
  - 0x74: 2 bytes, kleine waarden (7..11, 6..8), bijv. `09 07`. Betekenis onbekend (bitbreedtes?).
  - 0x76: **P3 letterlijk** (`aantal+1` × 4 bytes; offsets komen overeen met P4/P5 in de kop).
  - daarna: **P9 en P10 letterlijk** (8-byte-records `u32 paginapointer, u16, u16`; alle pointers geldig).
  - daarna: de gecodeerde rest. Vaak begint die met 6-byte-groepen (`0006 xxxx yy1d`, `0007 …`, `0008 …`), anders met `8000 0000 …`.
- P0..P2 (ruw) is een boom van 10-byte-records; elk record verwijst naar een ouderrecord in de vorige tabel (P2→P1→P0, offsets zoals 0x74/0x7e/0x88 en 0x94/0x9e/…). Vermoedelijk de gebieds-/naamhiërarchie.

**Firmware-onderzoek (Ghidra 12.2 headless, MIPS:BE:32; tools: `tools/os9mod.py`, `tools/os9calls.py`)**
- `NAV_SW(v32).iso` bevat twee MIPS/OS-9000-families met DB-code: `Mk3/<versie>/BMW*/app_sw/{ssw,bsw,usw}_load` en `V_2/RR/<versie>/BMW*/app_sw/{navboot,bsw2,…}`. **Open vraag: welke daarvan op de MK4 draait.** `V_2/navboot` bevat `dvd`/`dr_atapi`; `Mk3`'s `pbp` rekent pointers om met `(ptr>>8)<<11` (sectoren van 2048 bytes).
- Elk bestand is een reeks OS-9000-modules (sync `4dad`, naam op +0xc). Let op: `isoinfo -x` gaf verkeerde bytes; pak uit met `7z`.
- Aanroepconventie (bewezen): `lui at,hi; addiu at,at,lo; addu at,at,s8; jalr at` met s8 = 0x7ff8 (moduleverschuiving), dus doel = 0x7ff8 + (hi<<16) + lo. Ghidra laat dit zien als `(*(code *)(unaff_s8 + X))(…)`. `tools/os9calls.py` bouwt hiermee een aanroepgraaf uit de ruwe bytes.
- zlib 1.1.3 zit in `V_2`: `db_bh_read`, `db_pub`, `dbq`, `tpd`; in `Mk3`: `db_pub`, `dbq`. Gevolgd via de aanroepgraaf:
  - `db_bh_read`: `uncompress` wordt alleen aangeroepen door een lezer van gecomprimeerde **bestanden** in blokken met een indextabel (0x64d8); dat is niet de paginadecoder.
  - `db_pub`: `uncompress` wordt nergens aangeroepen (meegelinkte bibliotheekcode).
  - `dbq`: `uncompress` wordt aangeroepen door een framelezer (0x3b88c: u16 lengte, vlagbyte met `&7==1` = zlib en bit 3 = bytes inverteren, daarna velden volgens descriptor: type 3 = varint-lengte + bytes, type 0xd = overslaan, anders vaste lengte) en door een codec-wrapper (0x43f10, retourneert 0x6c0 − fout). Geen van beide verwerkt CPR-paginakoppen.
- Een maskertabel `1,3,7,…` (typisch voor bitlezers) komt alleen voor in de zlib-kopieën, in `ghandler` (videodriver, run-length), `pbp`, `cfzip/cfload`, `dr_video` en `drawer`. In `bsw2` en `navboot` zit verder geen generieke bitlezer (de enige `0xffffffff >> n` zijn soft-float-routines).
- **Hier loop ik vast:** de plek waar CPR-pagina's (ook de zlib-pagina's 0x02!) worden uitgepakt en waar compressietype 1/2 wordt gesplitst, is nog niet gevonden. Zoekpatronen die niets opleverden: `lhu x,6(y)`+`srl 8`; `lbu 6`+`lbu 7` (alleen zlib/config); vergelijkingen `>>8 == 1/2`; offsets 0x74/0x76; tabelkop-offsets +0x18/+0x1c/+0x20/+0x24.

**Hypotheses / volgende stappen 0x01**
1. Eerst de MK4-familie vaststellen. Dan in die familie de **ontvanger van `/pipe/db_read_req`** volgen (`db_con` stuurt, `db_bh_read` antwoordt): de code die een pagina na ontvangst verwerkt, moet het compressieveld lezen.
2. Zoeken naar de constante 0x60 (de kop van 0x01-pagina's eindigt op 0x74 = 0x60 + 0x14?) en naar het lezen van de twee bytes op 0x74 gevolgd door shifts met variabele breedte (bitbreedtes?).
3. Aanpak vanuit de data: voor één 0x01-tegel de verwachte uitgepakte tabellen voorspellen uit buurtegels (randknopen in P6 van ruwe/zlib-buren met pointer + offset naar deze tegel geven exacte lokale coördinaten die in de 0x01-stroom moeten zitten) en daarmee de bitbreedte/deltacodering raden.
4. De descriptor-gestuurde framecodering in `dbq` (varints, typecodes) laat zien dat CARiN zulke schema's gebruikt; blok 0 (0x60..0x21f: `(u16 id, u16 grootte)` voor 90 recordtypes) kan het schema voor 0x01 zijn.

**Bijvangst:** type 0x0b (sectie 12) = index van landenlijsten per beginletter (10-byte-records: paginapointer, teken, offset, aantal); type 0x0a (sectie 11) = landnamen. Tekst is **Latin-1** (`0xf6` = ö).

## Volgende stappen
1. **Compressie 0x01** kraken (zie de sectie hierboven voor de stand): 92 % van de wegtegels (en de meeste tegels in Scandinavië) gebruikt die. Waargenomen (type 0x00): de kop 0x00..0x73 is gewoon leesbaar en de tabeloffsets P0..P14 verwijzen naar de *uitgepakte* indeling (grootte `nn*512`). Op 0x74 staat `nn nn` (bijv. `07 07`), direct gevolgd door de klassentabel P3 in letterlijke vorm (bijv. `067c 555c` ×3 …). Daarna komen records met paginapointers + lokale coördinaten (lijkt op P6, compacter). Vermoeden: een veldsgewijze compacte codering van dezelfde tabellen (geen generieke compressor). Aanpak: per tabel de verwachte aantallen uit de kop gebruiken en met ruw/zlib-pagina's van naburige tegels vergelijken.
2. Overige velden van lijnen/knopen (wegklasse, richting, snelheid, naam-index) via OSM-vergelijking.
3. Andere lagen (types 0x04, 0x03, 0x02, 0x01, 0x06, 0x16, ...) bekijken: vermoedelijk dezelfde tegelstructuur op grotere schaal (zoomniveaus).
4. Naamtabellen (straten/plaatsen) en tekencodering.
5. V32-firmware analyseren (eerst toestemming vragen voor Ghidra).
