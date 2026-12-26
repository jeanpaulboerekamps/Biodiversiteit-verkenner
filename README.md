# Biodiversiteit Verkenner 1.25

Een zelfstandige Streamlit-app om de verwachte biodiversiteit van nog niet
bezochte gebieden te verkennen met openbare iNaturalist-waarnemingen.

## Nieuw in 1.25 — stabiele selectie en verversing

- De gewone bestandskiezer toont het geüploade bestand en de mogelijkheid
  om het te verwijderen. Met **Gebied opnieuw kiezen** maak je alleen de
  kiezer leeg, zonder je actieve gebied of je berekeningen te verliezen.
- Het laden van GeoJSON en het starten van een verkenning vragen geen
  gedwongen volledige Streamlit-herstart meer. Alleen het resultatenpaneel
  wordt automatisch bijgewerkt. Zet **Resultaten automatisch bijwerken**
  desgewenst uit; met **Resultaten bijwerken** haal je dan de berekende
  resultaten op. De achtergrondberekeningen gaan gewoon door.
- Ook het zoeken naar een orde of familie gebeurt op de achtergrond.
- Een korte URL-code verwijst naar het bewaarde gebied en de verkenning;
  instellingen van het resultatenpaneel worden intern op schijf bewaard.
  Oude links uit 1.24 blijven bruikbaar zolang de benodigde gegevens
  aanwezig zijn. Als de serveropslag verloren gaat, moet je het gebied
  opnieuw kiezen.

## Achtergrondtaken en hervatten (vanaf 1.24)

1. Kies een gebied, maanden, jaren en soortgroep. Klik **Gebied verkennen**.
2. De status toont de afzonderlijke taken voor gebiedssoorten, je wereldwijde
   soortenlijst en je eigen waarnemingen binnen het gebied. De kaarten
   verschijnen zodra het gebied klaar is; persoonlijke aantallen en randen
   worden aangevuld wanneer de bijbehorende taak klaar is.
3. Je kunt ondertussen de invoer aanpassen, een andere verkenning starten,
   filteren of sorteren. Een nieuwe verkenning stopt de vorige niet.
4. Dezelfde zoekopdracht gebruikt opgeslagen resultaten. Ook gegevens die
   niet van de gekozen periode afhangen, zoals je persoonlijke soortenlijst,
   worden tussen verschillende verkenningen hergebruikt waar de filters gelijk
   zijn. De status toont de laatst opgeslagen datum en tijd.
5. Als een aanvraag mislukt, klik **Opnieuw proberen** bij de betreffende taak.
   Geslaagde API-pagina's zijn al opgeslagen; alleen nog ontbrekende pagina's
   worden opgehaald. Taxonomie en PDF-foto's worden eveneens tussentijds bewaard.
6. Bewaar de URL van de verkenning als bladwijzer. Bij opnieuw openen of na
   verlies van de Streamlit-sessie worden gebied, zoekfilters, sortering,
   minimumaantal, kaartlimiet en opgeslagen taken hersteld. Ontbrekende
   berekeningen worden automatisch opnieuw gestart met hun checkpoints.
7. Wil je bewust een nieuwe momentopname van iNaturalist, klik **Actuele
   gegevens ophalen**. Dat start een nieuwe reeks aanvragen zonder de oude
   zoekopdracht te verwijderen. Dezelfde instellingen openen daarna die
   nieuwere momentopname. Andere eerder bewaarde zoekopdrachten blijven hun
   eigen opgeslagen resultaten gebruiken. Taxonomie en geslaagde PDF-foto's
   worden nog steeds hergebruikt.
8. Taxonomisch sorteren vult ontbrekende taxonomie op de achtergrond aan.
   Terwijl dat loopt zie je de gewone sortering. De PDF wordt op verzoek
   asynchroon gemaakt en blijft voor exact dezelfde weergave downloadbaar.

**Wat hosting wel en niet toestaat.** Achtergrondtaken draaien zolang het
serverproces actief is, onafhankelijk van de Streamlit-browserverbinding.
Als Streamlit Cloud de server echt stopt, kan het proces niet doorrekenen.
Bij het opnieuw openen van de bewaarde URL worden onvoltooide taken hervat
vanuit de checkpoints. Dat lukt alleen zolang de serveropslag behouden is.
Bij een deployment, vervangen container of gewiste tijdelijke schijf kan
Streamlit Cloud de lokale cache verliezen. Een permanent opslagvolume
(zie hieronder) is nodig voor garanties over zulke herstarts heen.

## Mogelijkheden

- Een bewaard GeoJSON-gebied openen of een nieuw gebied tekenen en downloaden.
- Standaard zoeken in de laatste tien kalenderjaren.
- Vóór de zoekactie filteren op kalendermaanden, waarnemingskwaliteit, grote
  soortgroep en een opgezochte orde of familie.
- Dagvlinders, nachtvlinders, libellen, zeenaaktslakken en bloemdieren als rechtstreekse hoofdgroepen selecteren.
- Hoofdgroepen kiezen in hetzelfde raster met ronde keuzes als de maanden;
  daarbij blijft steeds precies één hoofdgroep actief.
- Ordes en families zoeken met een formulier dat zowel op de zoekknop als via
  Enter werkt en Nederlandse, Engelse en wetenschappelijke zoektermen herkent.
- Alleen na een geslaagde zoekactie een concreet zoekresultaat kiezen. De
  gekozen orde of familie vervangt daarbij zichtbaar de hoofdgroep.
- Soorten naar keuze rangschikken op het aantal waarnemingen in het gekozen
  gebied of op taxonomie: rijk, stam, klasse, orde, familie, geslacht en soort.
  Binnen elk niveau staan de wetenschappelijke namen alfabetisch. Zo blijven
  bijvoorbeeld alle vogels bij elkaar, ook wanneer meerdere ordes voorkomen.
- Een minimumaantal waarnemingen per soort instellen. Dit gaat over de
  gebiedswaarnemingen binnen de gekozen zoekperiode en filters, niet over
  persoonlijke waarnemingen. Kaarten, overzichtstellers en CSV gebruiken
  hetzelfde minimum; standaard is dat 1, zodat alle gevonden soorten zichtbaar zijn.
- Taxonomie per taxon op schijf bewaren en hergebruiken bij andere gebieden,
  zoekperiodes en volgende sessies. Alleen ontbrekende taxa worden opgehaald.
  Bij taxonomisch sorteren worden alleen soorten boven het ingestelde minimum
  aangevuld; een lager minimum haalt vervolgens alleen de extra soorten op.
- Foto, Engelse naam, wetenschappelijke naam en iNaturalist-link tonen in
  een responsief raster.
- De schuifregelaar voor het soortenraster tot het volledige aantal gevonden
  soorten laten lopen; de eerdere bovengrens van 250 is verwijderd.
- Engelse iNaturalist-soortnamen gebruiken zonder Nederlandse plaatsvoorkeur.
- Snelle berekening met geaggregeerde soortaantallen en parallel opgehaalde
  taxonomie en persoonlijke soortenpagina's.
- Grote en soortenrijke gebieden automatisch in kleinere kaartvakken verdelen,
  zodat de 10.000-resultatenlimiet geen soorten meer afkapt. De aantallen uit
  alle vakken worden daarna per soort samengevoegd.
- Maanden kiezen met afzonderlijke ronde meerkeuzevakjes.
- De maanden beginnen leeg, zodat bewust minimaal één maand wordt gekozen.
- De cursor staat bij een nieuwe sessie direct in het gebruikersnaamveld.
- Het soortenoverzicht direct tonen, standaard gerangschikt op waarnemingen
  in het gebied, met daarnaast het persoonlijke totale aantal waarnemingen
  per soort. De CSV-download volgt de gekozen sortering.
- Soorten die de gebruiker nog nooit zag krijgen in het persoonlijke
  soortenoverzicht een rode kaartrand.
- De volledige soortkaart blauw omlijnen als alle eigen waarnemingen van de
  soort binnen de getekende gebiedsgrens vallen, en groen als de soort ook
  daarbuiten is waargenomen. De telling omvat alle jaren, gebruikt de exacte
  grens en wordt voor herhaalde weergaven bewaard.
- Geen lege taxonomieregels onderaan de fotokaarten.
- Het actieve gebied automatisch herstellen via de eigen URL wanneer een
  Streamlit-sessie na inactiviteit opnieuw start.
- Persoonlijke vergelijking en gebiedscontrole pas laden na de verkenning.
- De persoonlijke soortenlijst met hetzelfde vooraf gekozen soortgroep-,
  orde- of familiefilter ophalen als de gebiedsverkenning.
- Grote soortgroepen met hun vaste iNaturalist-taxonnummer opvragen. Daardoor
  gebruikt bijvoorbeeld de vissenkeuze zowel voor het gebied als voor de
  persoonlijke vergelijking exact taxon 47178 en kan een tekstfilter niet
  onbedoeld een lege uitkomst veroorzaken.
- Door verschuiven over een wereldkaart kunnen Leaflet-gebieden lengtegraden
  buiten -180 tot 180 graden bevatten (bijvoorbeeld -229 graden voor Raja
  Ampat). De app normaliseert die nu automatisch bij openen, tekenen,
  herstellen, bewaren en zoeken, zodat zulke gebieden niet langer nul
  resultaten opleveren.
- Vergelijken met een openbare persoonlijke iNaturalist-soortenlijst.
- Persoonlijke totale waarnemingsaantallen per soort tonen.
- Knoppen voor CSV en PDF boven de soortkaarten. De CSV bevat alle gefilterde
  soorten. De PDF bevat de zichtbare fotokaarten, in dezelfde volgorde en met
  dezelfde rode, groene of blauwe omranding, namen en aantallen. Kies met
  “Aantal soorten tonen” hoeveel kaarten je wilt exporteren.
- Klik op “Fotokaarten als PDF maken” en daarna op “Fotokaarten als PDF downloaden”.
  Foto's worden pas bij het maken opgehaald. Niet-beschikbare foto's krijgen een
  melding in de app en een lege fotoplaats in de PDF. Elke A4-pagina bevat maximaal 16 kaarten in een raster van 4 bij 4.
  De eerste pagina bevat ook de samenvatting met zoekinstellingen en de
  kerncijfers van het volledige gefilterde overzicht.
  Foto's worden voor het PDF-formaat verkleind en als gecomprimeerde JPEG
  bewaard; daardoor blijft ook een overzicht met veel soorten veel kleiner.

## Installatie

Pak de zip uit en plaats de volledige inhoud in een nieuwe GitHub-repository.
`app.py`, `calculations.py`, `background.py`, `jobs.py`, `pdf_export.py`,
`taxonomy.py`, `requirements.txt` en `README.md` horen op het hoogste niveau. Maak daarna een nieuwe
Streamlit Community Cloud-app met `app.py` als startbestand.

Lokaal starten kan vanuit de projectmap met:

```bash
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Er zijn geen wachtwoorden, API-sleutels of Streamlit Secrets nodig.
De app begrenst API-verzoeken tot ongeveer zestig per minuut, overeenkomstig
de richtlijn van iNaturalist. De eerste berekening gebruikt de kleinste
rechthoek om het gekozen gebied en vraagt geen volledige taxonomie of
persoonlijke soortenlijst op. Daarna haalt het soortenoverzicht je openbare
persoonlijke aantallen en de eigen waarnemingen binnen de getekende grens op;
de gebiedssoorten worden onmiddellijk na de eerste afgeronde fase getoond.
Herhaald bekijken met dezelfde instellingen gebruikt bewaarde resultaten.
Zeer soortenrijke gebieden vragen door de automatische kaartvakverdeling meer
API-verzoeken dan kleine gebieden, maar worden niet meer stilzwijgend bij
3.000 of 10.000 soorten afgekapt.

## Opslag en cache

De app maakt automatisch de volgende SQLite-bestanden aan in de map
.cache naast app.py:

- background-v1.sqlite3: bewaarde zoekinstellingen, geaggregeerde soorten,
  openbare persoonlijke tellingen, API-pagina-checkpoints en gemaakte PDF's
  en fotocache.
- taxonomy.sqlite3: herbruikbare taxonomie per taxon en taal.

Beide databases gebruiken dezelfde instelbare map
BIODIVERSITEIT_CACHE_DIR. Kies op een eigen server een blijvend,
afgeschermd opslagvolume en maak een back-up als de verkenningen langdurig
bewaard moeten blijven. De cache bevat openbare iNaturalist-gegevens en
zoekinstellingen (waaronder gebruikersnamen en gebiedsgrenzen), geen
wachtwoorden of API-sleutels. De URL is een sleutel tot een bewaarde
verkenning: deel hem alleen als je die instellingen en resultaten wilt delen.

De cache heeft geen automatische vervaldatum; de app herhaalt geen
iNaturalist-aanvragen alleen omdat je een tijdje niet actief was. De
knop **Actuele gegevens ophalen** geeft een bewuste nieuwe momentopname.
De taxonomie kan incidenteel worden herzien. Om alle opgeslagen gegevens
bewust te wissen: stop de app en verwijder de betreffende SQLite-bestanden
(en eventuele -wal en -shm bestanden), of kies een nieuwe cachemap.
Maak desgewenst eerst een back-up. Upload de privé-cachemap nooit naar
GitHub; .gitignore sluit deze uit.

## Controles

De regressiecontroles voor hervatten na een netwerkfout, taakdeduplicatie,
filtering, herstel van de Streamlit-sessie, taxonomie en PDF draaien zonder
iNaturalist-aanroepen:

```bash
python -m unittest discover -s tests -v
```

## Belangrijk

Historische waarnemingsaantallen geven een kansbeeld. Ze garanderen niet dat een
soort tijdens een bezoek daadwerkelijk aanwezig of waarneembaar is.
