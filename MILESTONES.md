# MK4-Nav (`mk4-nav`) — Milestones & Status

Regels: geen firmwarebytes in Git (ook geen nieuwe in commits), `3bc4553` ongemoeid laten, en bij elke run expliciet scheiden wat **bewezen** is vs. **hypothese**.

## Overzicht per fase

| Fase | Onderwerp | Status | Bewijs / Kern | Nog open |
| :--- | :--- | :--- | :--- | :--- |
| M1 | Firmware-fixes & Ghidra-basis | Gedeeltelijk klaar | `mipsfix.py` (`mult`/`multu` + `--ds` met `.log`), `os9calls.py` (`bal`), `db_con` `0x4424`/`0x6148` decompileren | Crashes in `db_con` (8) en `dbpa` (8/11 mislukt); `navboot`, `gsw_tools`, `ssw_tools`, `0102`, `BMWM01S` |
| M2 | Dispatch & cache-architectuur | Gedeeltelijk klaar | `db_pub` (`0x2a48`) dispatch op `comp & 0xf00` (`0x200` zlib, `0x100` bitstroom, anders copy) | Exacte `0x02` (zlib)-aanroeppad voor kaartpagina's |
| M3 | Plaats- & coördinatenlogica | Klaar (basis) | `(blok << 8) \| n`, `DB_1` op `2^31`, `P6`-koppeling, 217.740 randknopen kloppen; descriptor bewezen uit blok 0: versie = `blok0[0x1a]` (0x22), d16 = `blok0[0x22]` (0x60), groottes/typevlaggen (`db_bh_read` 0x2ec8/0x4198 → `db_info` → `db_con` → `db_pub`) | Betekenis van `blok0[0x22]` (hypothese: subversie) |
| M4 | Compressie `0x01` (type `0x00`) | Klaar | 91.651/91.651 wegtegels uitgepakt (`16c3a24`), `0x74`/`0x75`, staarten verklaard als `1`-bit + nul-opvulling; snelle bitlezer (300/300 byte-identiek) en `check --sample/--limit/--types` (lokale P6-buurtest: 8.229/8.229 in steekproef 200) | — |
| M5 | Repo-hygiëne & docs | Bijna klaar | Tekentabel uit code/docs (`36b8ef9`), leest lokaal uit `db_pub`, `README.md` aanwezig | Tabel zit nog in historie van `16c3a24` (nog niet pushen) |
| M6 | Rest-types `0x0e` en `0x14–0x1e` | Klaar (hypothese open) | `decode0e` (0x3a3c + 0x32c0 uit asm) 642/642, `decode14` (0x4b88 + 0x4228, fase = 5e arg op 8(sp)) 14.225/14.225: geen fout, verwijzingsinvarianten goed (ook op alle 86.936 ruwe/zlib-pagina's) | Staart na V32-einde bij 0x14–0x1e: vermoedelijk T2+0x0e (nieuwere formaatversie), 7.634/7.634 consistent, niet bewezen |
| M7 | Round-trip & OSM-export | Test C, D en E bewezen in de emulator (toevoegen uit OSM, meerdere tegels, nieuwe namen) | `tools/osmcmp.py`: tegel ↔ OSM (Overpass), op 2 tegels data-bevestigd: P4 +0x0c lengte (m), +0x0e peiling, +0x0b rijrichting, +0x10 klasse (= P3-groep, 1.073/1.073), +0x0a snelheidscategorie; OpenCarin heeft schrijfregels/encoders, maar alleen op een CNI1 (cd 2952) getest, niet op een MK4-DVD | Verliesvrije heropbouw, in-place patchtest in NavX Tools, OSM-exporter |
| M8 | Vergelijking OpenCarin | Klaar | `work/opencarin` (`5509b30`, buiten git); `tools/cmp_opencarin.py`: CF=1-uitvoer byte-identiek op deze schijf (0x0e en 0x14–0x1e 14.867/14.867, 0x00 volledig 91.651/91.651); wij sluiten hun FW-0011 (descriptorketen) en de RR-0x0e-variant | Advies: referentie/orakel, eigen tools behouden, gerichte overnames (orakelchecks, pointercatalogus, schrijfregels) |

## Gedetailleerde checklist voor Claude

### Al gedaan
- [x] `tools/mipsfix.py` uitgebreid met `--ds` en `.log`-uitvoer (zonder originele modules te overschrijven).
- [x] `tools/os9calls.py` gerepareerd voor `bal`-aanroepen.
- [x] `db_pub` (`0x2a48`) dispatch uit ruwe disassembly gehaald en eerdere foutieve notitie gecorrigeerd.
- [x] `tools/dec01.py` gevalideerd op alle 91.651 wegtegels en 217.740 randknopen (`16c3a24`).
- [x] `tools/page0.py` gekoppeld aan automatische `0x01`-lezers.
- [x] Tekentabel verwijderd uit actieve code en `notes/FORMAT.md`; dynamisch uitlezen via `MK4_DB_PUB` (`36b8ef9`).
- [x] `README.md` aangemaakt met status, scripts en lokale `V_2/RR/`-vereisten.

### Nog te doen / lopend
- [ ] Beschikbaarheid van `16c3a24`-blobs in git-historie afhandelen vóór een eventuele publieke push (schone export / aparte remote).
- [x] Snelle `--sample` / `--limit` / `--types` optie in `tools/dec01.py`, snellere bitlezer getest tegen referentie (300/300).
- [x] Descriptorvelden geverifieerd in de `V_2/RR/`-disasm: versie = `blok0[0x1a]`, d16 = `blok0[0x22]` (`db_bh_read`; `db_info`).
- [x] Decoders voor `0x01` bij types `0x0e` en `0x14–0x1e` nagebouwd en op alle pagina's gevalideerd.
- [ ] Staartveld bij `0x14–0x1e` (hypothese T2+0x0e) bevestigen, bijv. via een nieuwere firmware of vergelijking met dezelfde pagina in een andere kaartversie.
- [x] OpenCarin gekloond en vergeleken (`tools/cmp_opencarin.py`, notes/FORMAT.md "Vergelijking met OpenCarin"); geen bestanden of firmwarebytes overgenomen.
- [ ] Orakelchecks uit OpenCarin overnemen in `dec01.invariants` (S2+0x0e: eerste record expliciet, nooit gelijk aan vorige, terminator 0; S3 binnen bbox; namen op stringbegin; S2+8 op e4-grens).
- [x] Eerste OSM-vergelijking (`tools/osmcmp.py`, Utrecht en Oudenrijn).
- [ ] OSM-vergelijking schijfbreed (veel tegels, ook buiten NL) en namen/bruggen/kruisingstypes uitzoeken.
- [x] Testimages gebouwd (`tools/patchimg.py`): `work/img/test_a_zlib.bin` (zlib-tegel opnieuw ingepakt) en `test_b_01naarzlib.bin` (0x01-tegel als zlib).
- [x] Test A in de NavX-emulator (`test_a2_wetzlar.iso`): opnieuw ingepakte zlib-tegel geaccepteerd, `TEST A …` zichtbaar als straatnaam en wegnummer (2026-12-19).
- [x] Test B (`test_b2_usingen.iso`): route naar een straat in de omgezette 0x01→zlib-tegel wordt berekend, zonder crash (2026-12-19).
- [ ] Test B visueel: `TEST B` op de kaart bij Usingen zien (inzoomen bij de bestemming).
- [x] Ordeningsregels van OpenCarin (CNI1) op onze schijf getoetst (`tools/tile0edit.py check`, 300 tegels): R1 beginknoop laagste (x, y) 139.552/139.552, R2 P5 gesorteerd 2.100/2.100, P5-cycli met de klok mee 86.059/86.059; P6-ketens zijn lijsten die op 0 eindigen (117/117).
- [x] `tools/tile0edit.py move`: straat verschuiven met herberekende lengte, peilingen, P5-volgorde en cycli; testimage `work/img/test_c_geometrie.iso` (hans sachs strasse 80 m noord, `0x599d2f`).
- [x] Test C in de emulator: verschoven Hans-Sachs-Straße wordt op de nieuwe plek getekend, aansluitende straten mee uitgerekt, geen crash (pixelvergelijking met test A, 2026-12-19).
- [x] Test C: route (0,5 km) en begeleiding naar Hans-Sachs-Straße lopen over de nieuwe geometrie en eindigen op de nieuwe ligging (2026-12-19).
- [ ] Test C: label `verschoven noord` bij maximaal inzoomen.
- [x] Ordeningsregels schijfbreed (46 mln segmenten): R1 46.090.612/46.090.619, R2 695.485/695.485; P6-ketens hebben geen klokregel (9.522/40.874).
- [x] `tools/overpass.py`: Overpass met meerdere endpoints, lock, cache en luide fouten (ook HTML-fouten met HTTP 200).
- [x] `tools/tile0lay.py`: pointercatalogus op onze schijf getoetst (1.672.567/1.672.569), herbouw round-trip 2.301/2.301 byte-identiek.
- [x] `tools/xref0.py`: alle externe verwijzingen naar een wegtegel (0x04, 0x0e, 0x10, 0x17, buren).
- [x] Test D gebouwd (`tools/osminject.py`): Am Kellerkopf (0x599d56) met 258 m uit OSM verlengd als nieuw segment + knoop; 31 pagina's (incl. in-place 16-bit-patch in een CF=1-buur), validatie voor/na schrijven geslaagd; `work/img/test_d_kellerkopf.iso`.
- [x] Test D2 gebouwd: OSM-serviceweg (klasse 6, 71 m) vlak bij de startpositie in `0x599d2f`; `work/img/test_d2_service.iso`.
- [x] Test D in de emulator: het nieuwe stuk Am Kellerkopf wordt getekend, het origineel toont daar niets (zelf bediend met `tools/emu/`, 2026-12-19). Let op: na het wisselen van schijf blijft oude kaartdata in beeld, dus per image een verse sessie.
- [x] Test D: route vanaf de nieuwe eindknoop naar Aßlar (2,5 km) loopt over het ingevoegde segment (2026-12-19).
- [x] `tools/emu/server.mjs` hing: oorzaak was een relatief kaartpad (CDP wil absolute paden), niet het profiel. Opgelost; `tools/emu/png.py` voor vergelijken/vergroten.
- [x] `tools/osmgap.py`: ontbrekende OSM-autowegen per gebied, ingedeeld naar benodigde injectorfunctie (Wetzlar: 80,7 km in 698 componenten).
- [x] `tools/tile0ins.py` + `tools/osmaanvul.py`: meerdere segmenten/knopen/nieuwe straatnamen per tegel, meerdere tegels per run.
- [x] S2 +8 = S14-pointer (stadsdeellijst); `tile0lay` rekent hem om. Test D/D2 hebben hier nog de oude, verschoven waarden.
- [x] Test E (`test_e_aanvul.iso`, 9 componenten, 3 tegels): Galgenbergring getekend en routeerbaar in de emulator (2026-12-19).
- [ ] Knoop naar andere klassegroep verplaatsen (woonstraat aan serviceknoop).
- [x] Klasse C benaderd: aansluiten op het dichtstbijzijnde segmenteind (`--snap`, UI standaard 40 m); stuk aan een serviceknoop krijgt klasse 6 (dry-run Parklaan Venray groen: 14 segmenten, 1,17 km, 2 namen).
- [ ] Emulatortest van een snap-image (Parklaan Venray).
- [ ] Klasse C echt: bestaand segment splitsen (0x04/0x0e/0x10/0x17-gevolgen).
- [ ] Knoop van klassegroep laten wisselen (dan hoeft een woonstraat aan een serviceknoop niet naar klasse 6).
- [ ] Klasse E: nieuwe randknopen + twins in de buurtegel.
- [x] Nieuwe straatnaam vindbaar via adresinvoer: `tools/namen0e.py` (0x0E-rij + 0x0F-blad); Test G: GALGENBERGRING in de Wetzlar-lijst, te kiezen, route berekend (2026-12-19).
- [ ] Namenindex vervolg: landelijke lijst ("naam, stad"), stadsdeelrijen, huisnummers, overlopende pagina's.
- [x] 0x01-encoder voor type 0x00: `tools/enc01.py`; round-trip 1.000/1.000 tegels byte-identiek, kleiner dan het origineel; `patchimg.pack` kiest 0x01/zlib (2026-12-19).
- [x] Test H, #42 Rentmeester (`0x582fe9`, `test_h_groesbeek.bin`): als 0x01 ingepakt (74 B rest), nacontrole in orde, getekend en gerouteerd in de emulator (2026-12-19).
- [x] Ghidra/data: 0x09-index = cel → pointerbereik, lijsten ongesorteerd (5.781), geen sectiecontrole gevonden; tegel achteraan DB_1 lijkt mogelijk (2026-12-19).
- [x] Verhuis-dry-run: `tools/ptrscan.py` (volledige scan, 167 s, cache) + `tools/verplaats.py`; op `0x582fe9` (image H) 508 verwijzingen in 9 soorten, nacontrole en isoinfo in orde, grenzen getest (2026-12-19).
- [x] Test I: tegel `0x582fe9` verhuisd naar het eind van DB_1 (`verplaats.py --out`, `cpr.py`/`walk.index_voor` met dynamische groottes); nacontroles op schijf groen; emulator: tekenen, route bij 0x68d4, zoeken (Bellevue) ok; controleproef met de oude pagina gewist ok.
- [x] Pipeline `tools/kaartbouw.py` (voorcheck, OSM via Overpass of `.osm`/`.pbf`/JSON, gaten, plan, namen, verhuizen, schrijven, nacontrole) en webinterface `webapp/` (stdlib-server, jobs met live log, rapport JSON/HTML, Leaflet lokaal); API-test 27/27, bouw Groesbeek en Wetzlar (met namen) groen op schijf.
- [ ] Verwijzers 0x15 en TMC-variant (x, y, 0, ptr) uitzoeken, zodat meer tegels kunnen verhuizen.
- [ ] 0x19 bevestigen (Ghidra) als verbindingsnet zonder tegel-offsets.
- [ ] Emulatortest van een `kaartbouw`-image met de 0x0c-omzetting (Wetzlar).
- [x] Test F, proef #67 Dillfeld (`0x599d2f`, `test_f_dillfeld.iso`): nacontrole ok; getekend en gerouteerd vanaf het nieuwe stuk in de emulator (2026-12-19).
- [x] Gepusht naar `origin` (publiek, GitHub) op 2026-12-19: de lokale commits vanaf de oude `16c3a24` zijn herschreven zonder de tekentabel (nu `f50811c`); `3bc4553` en de commits die al op origin stonden zijn ongewijzigd, geen force-push. De oude historie staat alleen lokaal in branch `backup-voor-opschoning` (**nooit pushen**).
- [ ] Test D2 in de emulator: serviceweg ten noorden van de auto getekend?
- [ ] 7 R1-uitzonderingen en 2 P5-klokuitzonderingen bekijken.
- [ ] `0x02` (zlib)-pad voor kaartpagina's lokaliseren.
- [ ] Round-trip-test bouwen en eerste kleine patch in NavX Tools verifiëren.

## Update-instructie voor Claude
Bij elke commit die de status wijzigt:
1. Vink voltooide items aan en vul ontbrekende bewijzen/commits in de tabel in.
2. Verplaats aannames pas naar **Bewezen** als er een reproduceerbare check of xref tegenstaat.
3. Laat `3bc4553` ongemoeid en noteer eventuele nieuwe crashes in `db_con`/`dbpa`.

Nieuw gedecompileerd (na `mipsfix.py --ds`): `db_bh_read` en `dbd`, geen nieuwe crashes in `db_con`/`dbpa`.