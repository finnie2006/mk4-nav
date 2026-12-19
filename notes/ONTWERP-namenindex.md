# Ontwerp: een nieuwe straatnaam vindbaar maken (0x0E + 0x0F)

Status: **ontwerp, nog geen code**. Voorbeeld: `galgenbergring` (Test E, tegel `0x599d7e`).
Bronnen: eigen metingen op deze schijf (2026-12-19, scratch-scripts, origineel image) en, waar aangegeven, de beschrijving van OpenCarin (`docs/carindb/01-architecture.md` §4.4.1, `03-road-network.md` §6.3; alleen gelezen, niets overgenomen).

## Keten bij adresinvoer

Land (`0x0A`) → stadstrie `0x0D` → stad (`0x0C`) → straattrie `0x0F` → straatrecord (`0x0E` T0) → T1 → T2-link → run van S4-segmenten in een `0x00`-tegel → huisnummers per segment (`0x04`).
De keten komt uit OpenCarin (ROAD-0050, *partial*). Op deze schijf is het laatste stuk gecontroleerd: de 0x0F-bladeren wijzen naar T0-records in 0x0E en de T2-links naar S4-runs (zie hieronder).

Om een nieuwe straat in een bestaande stad te zetten, zijn alleen **0x0E** en **0x0F** nodig.
- `0x0A`, `0x0D` en `0x0C` veranderen niet: de stad bestaat al en de wortel van de trie blijft staan.
- `0x11` is de POI-trie en speelt hier geen rol.
- `0x04` is al geregeld: tile0ins geeft elk nieuw segment een record `7fff×4, 0` (geen huisnummers).

## Wat er op deze schijf staat (gemeten)

- **Lijst van Wetzlar:** 0x0E-pagina `0x6233d` (zlib, `comp 0x025c`).
  - Uitgepakt 47.104 B, waarvan 46.967 B gebruikt. Op de schijf neemt hij 34 blokken in (17.408 B). De zlib-stroom eindigt na 17.314 B, dus er is **94 B vrij**.
  - Kop 0x30 B met tabelparen op +8: T0 (48, 1522), T1 (12.224, 631) en T2 (16.012, 896). Daarna volgt de tekst.
  - Op +0x28/+0x2c staan pointers naar de vorige en de volgende 0x0E-pagina.
- **Eén pagina bevat de lijsten van meerdere steden.** T0 bestaat uit 66 gesorteerde deellijsten achter elkaar; die van Wetzlar loopt van T0[1448] tot T0[1521], tot het einde van T0.
- **T0-rij (8 B):** +0 naam, +2 vlaggen, +3 B (=4), +4 stadsdeel (0 = geen), +6 T1.
  - De vlaggen zijn 0 voor de eigen naam, 1 voor een alternatieve spelling (`gaensweide` naast `gänsweide`) en +16 voor de vorm met omgedraaide woorden (`geilberg am`). Dat komt overeen met OpenCarin ROAD-0041.
  - Een naam die in meerdere stadsdelen voorkomt, krijgt een rij zonder stadsdeel plus één rij per stadsdeel. Al die rijen delen hetzelfde T1-record. Een unieke naam heeft één rij met stadsdeel 0 (bv. `gabelsbergerstrasse`).
- **T1 (6 B):** +0 T2, +2 aantal links, +3 = 1 als er huisnummers zijn.
- **T2 (24 B):** +0/+4 middelpunt van de tegel, +8..+e huisnummerbereiken (`7fff` = geen), +0x10 BLOCK_ID van de 0x00-tegel, +0x14 S4-offset, +0x16 aantal.
  - Voorbeeld: `gabelsbergerstrasse` heeft 3 links naar `0x599d2f`.
- **Sortering:** op naam met accenten gevouwen (ä→a, ü→u), dezelfde sleutel als S2 in de wegtegel (`tile0ins.sorteer`). `galgenbergring` komt dus tussen T0[1450] `gaensweide` en T0[1451] `gänsweide`.
- **0x0F:** 214 bladeren in de 0x0F-pagina's wijzen naar `0x6233d`.
  - Voor Wetzlar-`g` is er één blad, `0x30020+0x7f98`: letter `g`, offset T0[1448], aantal 74 (`gabelsbergerstrasse` .. `gutleutstrasse`).
  - Een blad bestaat uit 12 bytes: BLOCK_ID, letter, leaf, offset, aantal, vlaggen.
- **Landelijke lijsten** (bv. `0x16cffd`, rijen als `am fels, albig`) bestaan ook. Daar hoort een rij `galgenbergring, wetzlar` in, maar welke pagina dat is, is nog niet uitgezocht.

## Wijzigingen voor één nieuwe straat

1. **0x0E-pagina `0x6233d`:**
   - een T0-rij (naam, vlag 0, B 4, stadsdeel 0) invoegen op index 1451;
   - één T1 met n links en +3 = 0;
   - n T2-records voor de run(s) in `0x599d7e`. Kop en BLOCK_ID neem je over van een bestaande T2 naar `0x599d7e`, met huisnummers `7fff×4`;
   - de naam achteraan de tekst zetten;
   - de tabelkop bijwerken en intern alle pointers verschuiven: T0+0/+4/+6, T1+0 en de teksten.
   - Raming: ongeveer 53 B ongecomprimeerd, dus een paar tientallen bytes zlib, binnen de 94 B. Er blijft ook ruimte in het `nn`-veld (47.104).
2. **Run(s):** de nieuwe segmenten met dezelfde naam moeten in S4 aaneensluiten. Bij tile0ins is dat zo voor één klasse, want hij voegt toe aan het einde van de klassegroep. Bij een straat met meerdere klassen komt er één T2 per groep. De S4-offsets komen uit de herbouwde tegel (`info["s4_nieuw"]`).
3. **0x0F:**
   - het Wetzlar-`g`-blad krijgt aantal +1;
   - elk ander blad naar `0x6233d` met offset ≥ T0[1451] schuift 8 B op. Hier zijn dat er 0, want Wetzlar is de laatste deellijst.
   - Als een groep na de invoeging over twee 0x0E-pagina's verdeeld raakt, moet het blad gesplitst worden (OpenCarin-regel 2). Dat gebeurt hier niet.
4. **Volgorde van de stappen in de tool:** de tegel eerst herbouwen (tile0ins), dan 0x0E, dan 0x0F. Daarna afronden en schrijven op dezelfde manier als `extern`/`afronden`.
5. **Buiten scope voor de eerste proef:** landelijke lijsten, aliassen en omgedraaide vormen, stadsdeelrijen, huisnummers en pagina's die overlopen (verplaatsen of splitsen).

## Controles

- **Vóór het schrijven, in 0x0E:**
  - alle 66 deellijsten zijn nog gesorteerd op de gevouwen sleutel;
  - de T1-invarianten van `dec01` gelden nog (uitgelijnd, niet dalend, dekken T2 precies);
  - T0+6 wijst naar T1;
  - elke bestaande T0-rij geeft dezelfde naam, hetzelfde stadsdeel en dezelfde links als vóór de wijziging;
  - de nieuwe T2 wijst naar een S4-recordgrens in de herbouwde tegel en die segmenten heten `galgenbergring`.
- **Vóór het schrijven, in 0x0F:**
  - het gewijzigde blad en alle andere bladeren naar `0x6233d` dekken dezelfde namen als vóór de wijziging;
  - het Wetzlar-`g`-blad dekt precies `gabelsbergerstrasse` .. `gutleutstrasse` plus de nieuwe naam.
- **Na het schrijven:** de pagina's opnieuw uitlezen en de zlib-opslag controleren (≤ 34 blokken).
- **In de emulator:** Deutschland → Wetzlar → straat, typ `GAL` → `GALGENBERGRING` staat in de lijst, is te kiezen en geeft een route naar de lus. Ter controle moet een bestaande straat in dezelfde lijst nog steeds werken (bv. `GABELSBERGERSTRASSE`).

## Open vragen

- Zijn de 66 deellijsten in `0x6233d` steden of gemeentes, en komt `galgenbergring` in OSM in een stadsdeel dat HERE als aparte rij bijhoudt? Bij een unieke naam is één rij zonder stadsdeel genoeg.
- Gebruikt de unit de landelijke lijst bij het zoeken op straat zonder stad? Als dat zo is, is stap 1 daar ook nodig.
- Wat doet B (=4)? Volgens OpenCarin is het de taalcode.
