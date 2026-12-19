# MK4-kaartbouw: lokale webinterface

Met deze interface werk je een eigen MK4-kaartimage (HIGH 2019 West, `NAV_DB_21734`) bij met OSM-wegen voor een plaats of gebied. Alles draait op je eigen computer.

Het rekenwerk doet `tools/kaartbouw.py`. De interface start alleen jobs en toont de logboeken en het rapport.

## Starten

Benodigd: Python 3.10+ en de werkbestanden van deze repo in `work/` (`pages.idx`, `tiles0.pkl` en een eigen kaartimage). Er hoeven geen pakketten geïnstalleerd te worden.

```sh
python3 webapp/server.py            # http://127.0.0.1:8740, alleen deze computer
python3 webapp/server.py --lan      # ook in het eigen netwerk, zonder wachtwoord: alleen in een vertrouwd netwerk
python3 webapp/server.py --poort 9000
```

Open daarna `http://127.0.0.1:8740` in de browser.

## Wat er gebeurt

1. **Inladen en voorcheck.** Geef het pad naar het bronimage (`.iso`/`.bin`), en optioneel naar de firmware-ISO. De voorcheck controleert:
   - ISO 9660 en de database (`/DB/DB_0`, `/DB/DB_1`);
   - of het de juiste schijf is;
   - de ruimte tegen DVD5 en DVD9;
   - of de pointerscan er is. Ontbreekt die, dan wordt hij gebouwd; dat kost eenmalig ongeveer 3 minuten per image.

   Het bronimage wordt nooit gewijzigd, en er wordt niets geüpload.
2. **Selectie.** Kies het gebied op de kaart: zoek een plaats, teken een rechthoek of vlak, of geef tegel-ID's op.
   - **OSM-bron:** Overpass (alleen de bbox en het wegfilter gaan naar buiten; antwoorden worden gecachet) of een lokaal `.osm`-, `.osm.pbf`- of Overpass-`.json`-bestand.
   - **Lagen:** het wegennet, en de zoekindex zodat nieuwe straatnamen via adresinvoer te vinden zijn. Huisnummers worden nog niet ondersteund.
3. **Dry-run en bouwen.** De dry-run laat zien:
   - welke wegen en tegels erbij komen;
   - welke tegels in hun eigen blokken passen en welke naar het eind van DB_1 verhuizen, met de ketting erbij;
   - de groei van DB_1 en de ISO;
   - wat overgeslagen is en waarom.

   Na een geslaagde dry-run met dezelfde instellingen kun je **Bouwen**. Het nieuwe image komt in `work/out/<naam>.bin`, met een `.cue` erbij. Daarna wordt alles uit het geschreven image opnieuw gecontroleerd:
   - `isoinfo`;
   - een byte-vergelijking;
   - het teruglezen en uitpakken van elke gewijzigde pagina;
   - een volledige pointerscan;
   - tegelregels, twins, verwijzingen en namen.

Elke stap eindigt met **OK**, **STOP** of **FOUT**:
- **STOP**: de bouw is bewust gestopt, omdat iets nog niet ondersteund of onbekend is. Een voorbeeld is een verwijzing van een paginatype waarvan niet bekend is hoe hij naar de tegel wijst.
- **FOUT**: een controle faalde.

Het volledige rapport staat in `work/jobs/<id>/rapport.html`, het logboek in `log.jsonl`.

## Voorbeeld: Groesbeek

In de interface:
1. Pad `work/img/origineel.iso`, dan **Voorcheck starten**.
2. Ga naar **Selectie**. Zoek `Groesbeek` of teken een rechthoek rond 5,90–6,00 O, 51,74–51,80 N. Gebiedsnaam `groesbeek`.
3. Kies als OSM-bron Overpass, of het lokale bestand `work/osm/groesbeek_overpass_2026-12-19.json`.
4. Klik **Dry-run starten**. De verwachte uitkomst (OSM-stand 19-12-2026):
   - 2 tegels in place: `0x582fe9` met #42 Rentmeester en #61 Bremstraat (63 B over), en `0x583015` met #0 Cranenburgsestraat (442 B over);
   - 6 nieuwe segmenten, samen 0,96 km;
   - DB_1 groeit niet.
5. Vul als naam `groesbeek_2026` in en klik **Bouwen**. Het resultaat is `work/out/groesbeek_2026.bin`.

Hetzelfde kan op de opdrachtregel:

```sh
python3 tools/kaartbouw.py dryrun --src work/img/origineel.iso --naam groesbeek \
        --bbox 5.90 51.74 6.00 51.80 --osm work/osm/groesbeek_overpass_2026-12-19.json
python3 tools/kaartbouw.py bouw   --src work/img/origineel.iso --naam groesbeek \
        --bbox 5.90 51.74 6.00 51.80 --osm work/osm/groesbeek_overpass_2026-12-19.json --out groesbeek_2026
```

## Testen

```sh
python3 webapp/server.py &
python3 webapp/test_api.py           # 24 controles: beveiliging, validatie, voorcheck, dry-runs (~30 s)
python3 webapp/test_api.py --bouw    # plus een echte bouw met nacontrole (~1 min, ruimt zichzelf op)
```

## Grenzen (stand 20-12-2026)

- Alleen OSM-klassen A (aanbouw aan één knoop), B (tussen bestaande knopen) en D (los). E (over een tegelgrens) wordt overgeslagen.
- Klasse C (nieuwe weg takt halverwege een bestaand segment aan): met "Aansluiten op de dichtstbijzijnde bestaande knoop" (standaard aan, max. 40 m; CLI `--snap 40`) sluit de nieuwe weg aan op het dichtstbijzijnde eind van dat segment. Bestaande wegen blijven ongewijzigd; de aansluiting ligt tot die afstand verschoven (staat per aansluiting in het log). Ligt dat eind aan alleen service-wegen (knoopgroep 6), dan krijgt het aansluitende stuk ook klasse 6. Verder dan de grens: overgeslagen.
- Huisnummers (0x04) worden niet ingebouwd. Nieuwe segmenten krijgen "geen huisnummers".
- Een nieuwe straatnaam komt alleen in een stadslijst (0x0E/0x0F) die als zlib is opgeslagen. Landelijke lijsten, aliassen en lijsten die overlopen worden niet ondersteund.
- Verhuizen stopt bij verwijzers waarvan het veld onbekend is, bijvoorbeeld 0x15 of TMC-records met een andere indeling. Het verbindingsnet 0x19 is toegestaan op basis van metingen, maar dat is nog een vermoeden (zie `notes/FORMAT.md`).
- Er draait één job tegelijk. Een gebied mag hoogstens 0,25 graad² zijn.
- De indexen in `work/` horen bij `NAV_DB_21734`. Voor een andere schijf stopt de voorcheck.
