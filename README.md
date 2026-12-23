# liveaux

liveaux heeft twee helften:

- **Out** – alles wat er te doen is in de stad (voor nu alleen Berlijn): concerten, clubavonden, tentoonstellingen,
  films, theater, dans, comedy, lezingen en meer. Met een persoonlijk logboek van waar je bent geweest.
- **In** – een persoonlijke bibliotheek van wat je thuis kijkt, leest, speelt en luistert: films, series, anime,
  boeken, comics, manga, games, bordspellen, albums en podcasts. Een eigen versie van
  [Floppy](https://github.com/dannyvfilms/Floppy) (een eigen Trakt, Letterboxd en Goodreads), ingebouwd in liveaux.

De voorpagina (`/`) brengt beide samen: je week in de stad naast je volgende aflevering, wat je bezig bent en
wat er uitkomt.

## Starten

Vereist [uv](https://docs.astral.sh/uv/).

```bash
uv sync                                      # virtualenv + Django installeren
uv run python manage.py migrate              # tabellen aanmaken
uv run python manage.py createsuperuser      # admin-account
uv run python manage.py loaddata berlin_events   # optioneel, alleen lokaal: voorbeeldzalen en verzonnen evenementen
uv run python manage.py runserver
```

Daarna:

- <http://127.0.0.1:8000/> – de voorpagina (Out en In)
- <http://127.0.0.1:8000/whats-on/> – de hele agenda
- <http://127.0.0.1:8000/week/> – deze week, per stad
- <http://127.0.0.1:8000/library/> – je bibliotheek
- <http://127.0.0.1:8000/admin/> – beheer (backend)

Tests draaien: `uv run python manage.py test`

## Huisstijl

- Kleuren, maten en letters staan als variabelen bovenaan `events/static/events/style.css`. Live is blauw licht, Aux is
  groen licht, oranje (`--action`) is alleen voor wat je kunt doen, roze (`--danger`) voor verwijderen.
- De letter is Archivo (SIL OFL 1.1, `events/static/events/fonts/archivo-OFL.txt`), zelf gehost.
- De schuif op de voorpagina staat in `events/static/events/evening.js`; de uren in `EVENING` in `config/views.py`.
- Het deelbeeld maak je met `design/share.html`, de iconen uit `events/static/events/icons/icon.svg`.

## Accounts

Iedereen logt in met e-mail en wachtwoord (django-allauth). Je blijft een jaar ingelogd (handig op de
iPhone), tot je zelf uitlogt; `SESSION_COOKIE_AGE` (seconden) verandert dat.

E-mail en bevestiging:

- **Zonder mailserver** (`EMAIL_HOST` leeg, of een voorbeeldadres als `smtp.example.com`) gaan mails
  alleen naar de terminal of de logs. Bevestigen is dan *optional*: nieuwe mensen zijn na het
  aanmelden meteen binnen. *Wachtwoord vergeten* zegt dan eerlijk dat er geen mail kan komen en
  noemt `LIVEAUX_CONTACT_EMAIL`. Lokaal (`DEBUG` aan) werkt het wel: de link staat in de terminal.
- **Met een echte SMTP-server** (`EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`) moeten nieuwe
  mensen eerst hun adres bevestigen (*mandatory*).
- `ACCOUNT_EMAIL_VERIFICATION` (`mandatory`, `optional` of `none`) zet dat zelf vast.

- **Fans:** evenementen opslaan en zalen, artiesten en organisatoren volgen → *My liveaux* (`/me/`)
- **Zalen, organisatoren, artiesten:** een account kan lid zijn van zo'n pagina, als *owner* of *editor*.
  Zalen en organisatoren plaatsen hun eigen evenementen; artiesten beheren hun profiel.
- Artiest- en organisatorpagina's maken gebruikers zelf aan. Toegang tot een **zaal** geef je in de
  admin: open de zaal en voeg iemand toe onder *Venue members*.

## Soorten evenementen

Elk evenement heeft een **categorie** (Music, Club night, Exhibition, Film, Theatre, Dance, Comedy,
Talk & reading, Festival, Kids & family, Other). Categorieën beheer je in de admin (*Categories*):
toevoegen, hernoemen, of de volgorde van de filterknoppen aanpassen met *position*.

Een evenement kan ook een **einddatum** hebben. Dat is voor dingen die meerdere dagen lopen, zoals
een tentoonstelling of een filmreeks. Zolang die loopt staat ze bovenaan onder *On now*, en op de
weekpagina één keer onder *All week* in plaats van elke dag opnieuw. Zo'n evenement kun je
opslaan zolang het loopt, en in je logboek zetten zodra het begonnen is.

Bestaande evenementen krijgen bij de migratie de categorie *Music*.

## Logboek

Op elke evenementpagina van iets dat al begonnen is staat **Ik was erbij** (*I was there*).
Daarna kun je een cijfer (1–10) en een korte notitie toevoegen. Onder *My log* (`/me/log/`) staan
al je bezoeken, met per jaar een jaaroverzicht (`/me/log/2026/`).

Privacy:

- Het logboek is standaard **privé**. In de instellingen kun je het openbaar maken; dan staat het
  op `/people/<id>/` met je naam, nooit je e-mailadres.
- Gebruikers downloaden al hun gegevens (JSON) en verwijderen hun account zelf, onder *Account settings*.
- Privacyverklaring: `/privacy/`. Het contactadres daarin komt uit `LIVEAUX_CONTACT_EMAIL`
  (standaard `privacy@liveaux.eu`; zorg dat dat adres bestaat of stel een ander in).
- Gebruiksvoorwaarden: `/terms/` (`templates/terms.html`). Wie zich aanmeldt, gaat akkoord; versie en tijdstip
  staan bij het account. Wijzig je de tekst, zet dan ook `TERMS_VERSION` in `config/settings.py` op de nieuwe datum
  en mail gebruikers minstens 15 dagen vooraf. De nummers van de regels staan ook in `events/grounds.py`.
- Lettertypes worden vanaf liveaux zelf geserveerd, niet via Google Fonts.

## Bibliotheek (In)

Zoeken en toevoegen via `/library/search/`. De gegevens komen van:

| Soort | Zonder sleutel | Met sleutel |
|---|---|---|
| Films | Wikidata + Wikipedia (titel, jaar, regisseur, genres, duur, samenvatting, vrije afbeelding) | TMDB (`TMDB_API_KEY`, v3-sleutel of v4-token) |
| Series (met seizoenen en afleveringen) | TVmaze (afleveringen met datum en duur, status, volgende aflevering) | TMDB |
| Anime, manga | Wikidata + Wikipedia (jaar, studio of maker, afleveringen, vrije afbeelding) | – |
| Boeken | Open Library (Engelse titel en cover als die er is) | – |
| Albums | MusicBrainz | – |
| Podcasts | Apple Podcasts-directory (zonder cover) | – |
| Games | Wikidata + Wikipedia (jaar, ontwikkelaar, genres, vrije afbeelding) | IGDB (`IGDB_CLIENT_ID` + `IGDB_CLIENT_SECRET`, Twitch-app) |
| Comics, bordspellen | met de hand | – |

Alles werkt dus zonder sleutels. Met een sleutel neemt TMDB of IGDB het over voor nieuwe zoekopdrachten;
wat al in je bibliotheek staat blijft bij zijn bron. Zoekresultaten zeggen waar ze vandaan komen.
Met de hand toegevoegde titels koppel je later met *Find details*.
Onder een samenvatting uit Wikipedia staat een eigen regel met een link naar het artikel en de licentie
(CC BY-SA 4.0), ook in de RSS-feed van lijsten (`Item.wikipedia_credit`). De zoekfunctie van Apple (iTunes)
geeft geen films meer terug, daarom komen films zonder sleutel van Wikidata.

Alle verzoeken gaan via de server (met een User-Agent met `LIVEAUX_CONTACT_EMAIL`, korte time-outs en een cache van een
uur voor zoekopdrachten), en covers worden door liveaux zelf opgeslagen en geserveerd: de browser
van bezoekers praat nooit met die diensten.

**Bronnen en licenties** staan op `/sources/`, met het contactadres voor rechthebbenden. De lijst komt uit
`library/sources.py` en staat ook in de privacyverklaring; TMDB en IGDB alleen als hun sleutel is ingesteld.
Komt er een bron bij of haalt liveaux iets anders op, werk hem dan daar bij.

**MusicBrainz** staat één verzoek per seconde toe. Alle processen samen houden zich daaraan via een rij in de
database (`RequestSlot`): elk verzoek krijgt daar zijn eigen moment.

**Podcasts** hebben geen cover: Apple staat zijn afbeeldingen alleen toe om de winkel te promoten.

**Afbeeldingen van Wikipedia** komen alleen van Wikimedia Commons, en alleen als maker en licentie bekend zijn;
die staan op de titelpagina. Posters die Wikipedia onder *fair use* toont, slaat liveaux over.
Logo's en brede beelden ook: die passen niet in het vak van een cover. Dan staat er een vlak met de titel.

**AniList** staat uit: de voorwaarden sluiten trackers uit. Titels die er nog vandaan kwamen, zet
`refresh_library` om naar Wikidata. Kent Wikidata een titel niet, heeft het er meerdere seizoenen onder, of staat de titel er al, dan blijft die staan als met de hand
toegevoegd. Wat mensen erbij bewaarden, blijft altijd.

**Een rechthebbende vraagt een cover weg te halen:** kies de titel in de admin onder *Items* en voer
*Take the cover down* uit. De cover verdwijnt en wordt niet meer opgehaald. Browsers die hem al hadden,
kunnen hem nog 30 dagen uit hun eigen cache tonen.

### Elsewhere: scores van andere sites

Op elke titelpagina staat onder de gegevens het blok **Elsewhere**: wat andere sites ervan vinden, met
score, aantal beoordelingen, een link naar de bron en wanneer liveaux het ophaalde. Daarboven het
gemiddelde cijfer van mensen op liveaux zelf.

- **Wikidata** (CC0): de review-scores die daar staan (Rotten Tomatoes, Metacritic, IMDb, OpenCritic…),
  met aantal reviews en de datum van de meting. liveaux vindt de titel op Wikidata via de id bij de bron
  (TMDB, TVmaze, Open Library, MusicBrainz, IGDB, Apple Podcasts).
- **TVmaze**, **Open Library** (cijfer en *want to read / reading /
  read*), **MusicBrainz**, en met sleutel **TMDB** en **IGDB**.
- Alleen officiële API's en open data. IMDb, Letterboxd, Rotten Tomatoes en Metacritic zelf worden nooit
  bezocht of gescrapet; er wordt alleen naar ze gelinkt.

De pagina laadt meteen met wat er is opgeslagen (model `ExternalRating`). Is dat ouder dan zes uur, dan haalt
een klein script (`liveaux.js`) `/library/items/<id>/elsewhere/` op; de server vraagt de bronnen opnieuw
(korte time-outs, een bron die faalt valt stil weg) en het blok wordt vervangen. Zonder JavaScript zie je de
opgeslagen scores. *Refresh details* en `refresh_library` halen ze ook op.

Wat er in zit:

- **Status, score, voortgang, data en notities** per titel; per soort telt voortgang anders
  (afleveringen, pagina's, hoofdstukken, sessies).
- **Inchecken** (*Watched it*, *Read a chapter*, *Log a session*…), met datum, minuten en notitie. Per aflevering of
  een heel seizoen tegelijk. Opnieuw kijken telt als herhaling. *Undo* draait een check-in terug.
- **Up next**: van elke serie die je kijkt de volgende aflevering en hoeveel tijd je nog hebt.
- **Diary** (`/me/diary/`): alle check-ins én de evenementen uit je logboek, op volgorde.
- **Kalender** (`/library/calendar/`): nieuwe afleveringen, releases en je opgeslagen evenementen, ook als
  iCal-feed voor je telefoon.
- **Stats** (`/library/stats/`): uren per soort, check-ins per dag en uur, streaks, genres, makers, beste
  titels en jaar-op-jaar. Inclusief je avonden uit.
- **Lijsten** (`/lists/`): privé of openbaar (met RSS), of *smart*: ze vullen zich met regels
  (soort, status, minimale score, genre, jaren).
- **Collectie**: welke exemplaren je hebt (Blu-ray, vinyl, paperback…).
- **Discover**: aanbevelingen op basis van wat je hoog scoorde (alleen met TMDB-sleutel), wat populair is op liveaux, en je planning.
- **Import/export** (`/library/import/`): CSV van Letterboxd, Goodreads, IMDb of liveaux zelf; export als CSV.
  Alles staat ook in de JSON-download onder *Account settings*.
- **Koppelen** (`/library/connect/`): webhooks voor Plex en Jellyfin (bekeken films en afleveringen worden
  automatisch ingecheckt), en een kleine JSON-API onder `/api/v1/` (`entries/`, `plays/`, `calendar/`) met
  `Authorization: Bearer <token>`. Het token is ook het geheim in de kalender- en webhook-adressen; je maakt
  zelf een nieuw aan als het uitlekt.
- **Privacy**: de bibliotheek is standaard privé. Met *Public library* in de instellingen staat hij op
  `/people/<id>/library/`.

Nieuwe afleveringen, releasedata en scores van elders ophalen (dagelijks):

```bash
uv run python manage.py refresh_library            # --no-ratings: zonder scores; --ratings-limit 300
```

Met docker-compose gebeurt dat vanzelf (service `refresh`).

## Recensies, reacties en delen

Op elke evenement- en titelpagina staan onderaan **recensies** en **reacties**.

- **Recensie:** één per persoon per evenement of titel, met tekst en eventueel een spoilervlag (dan is de
  tekst wazig tot je op *Spoilers · show* tikt). Het cijfer wordt niet dubbel opgeslagen: bij een titel is het
  je score in de bibliotheek, bij een evenement je cijfer in het logboek. Wie een recensie schrijft zonder
  dat de titel in de bibliotheek staat, krijgt hem erbij (als *Completed*); bij een evenement komt er een
  logboekregel bij. Evenementen recenseer je pas als ze begonnen zijn, net als bij *Ik was erbij*.
  Het gemiddelde op de pagina telt alleen cijfers uit recensies, want die zijn openbaar.
- **Reacties:** plat, zonder draadjes: op een recensie (`/reviews/<id>/`) of direct op een evenement of titel
  ("gaat er nog iemand?"). Je eigen reacties en recensies verwijder je zelf.
- **Likes** op recensies: één per persoon, nog een keer tikken haalt hem weg. Je eigen recensie kun je niet liken.
- **Namen:** overal staat `public_name`, nooit het e-mailadres. Heb je nog geen naam, dan vraagt het formulier
  er eerst om (*Your name, as others see it*).
- **Openbaar:** recensies en reacties zijn openbaar, ook als logboek en bibliotheek privé zijn. Iemands recensies
  staan op `/people/<id>/reviews/`. Uitzondering: over met de hand toegevoegde titels ziet alleen wie ze
  heeft of maakte iets.
- **Nieuwste recensies** staan onderaan *Live* (evenementen) en de bibliotheek (titels).
- **Delen:** de knop *Share* opent op de telefoon het deelmenu (Web Share API) en kopieert elders de link.
  Pagina's hebben Open Graph- en Twitter-tags (titel, beschrijving, cover), zodat gedeelde links een voorbeeld tonen.

Moderatie:

- Alleen ingelogde gebruikers schrijven, liken en melden. Er is een limiet per gebruiker (standaard 5 reacties
  per minuut, 5 nieuwe recensies per 10 minuten, 10 meldingen per uur), geteld in de database. Aan te passen met
  `SOCIAL_LIMITS` in de settings, bijvoorbeeld `{"comment": (5, 60)}`.
- Een gemelde recensie of reactie staat in de admin onder *Reports*. Kies *Hide* (weg voor iedereen behalve
  staff; alle open meldingen erover worden afgesloten) of *Dismiss*. Staff kan ook direct op de pagina
  op *Hide* drukken, en in de admin onder *Reviews* en *Comments* verbergen of weer tonen.
- Bij het verwijderen van een account gaan recensies, reacties, likes en meldingen mee; ze staan ook in de JSON-export.

## Steden

Steden beheer je in de admin (*Cities*). Elke zaal hoort bij een stad. De weekpagina's staan op
`/week/<stad>/`, bijvoorbeeld `/week/berlin/`. Voor nu staat alleen Berlijn erin.

## Evenementen indienen door zalen

Zalen, musea, bioscopen en theaters zonder eigen liveaux-pagina dienen evenementen in via `/submit/` (inloggen vereist).
Die komen in de admin onder *Event submissions*. Selecteer ze en kies de actie
*Approve and publish* of *Reject*; de indiener krijgt een e-mail. Een nieuwe zaal uit een
inzending wordt bij goedkeuring automatisch aangemaakt. Wil je bij elke nieuwe inzending
gemaild worden, zet dan `DJANGO_ADMIN_EMAILS`.

> Heb je al een `db.sqlite3` van vóór de accounts? Verwijder die en draai `migrate`,
> `createsuperuser` en `loaddata berlin_events` opnieuw. Het User-model is veranderd.

## Structuur

- `config/` – projectinstellingen (tijdzone `Europe/Berlin`)
- `accounts/` – eigen User-model (inloggen met e-mail), *My liveaux* en instellingen
- `events/` – steden, zalen, organisatoren (in de code: Promoter), artiesten, evenementen, inzendingen, en de beheerpagina's (`views_manage.py`)
- `logbook/` – het logboek (*Ik was erbij*), openbare logboeken en jaaroverzichten
- `social/` – recensies, reacties, likes en meldingen; de blokken voor andere pagina's staan in
  `social/templates/social/_*.html` (één `{% include %}` per pagina)
- `library/` – de bibliotheek: modellen (`Item`, `Episode`, `Entry`, `Play`, `MediaList`, `Copy`, `ExternalRating`),
  bronnen (`providers.py`), scores van elders (`ratings.py`), inchecken en kalender (`services.py`), stats, import/export, Plex/Jellyfin (`scrobble.py`)
  en de API (`views_api.py`)
- `config/views.py` – de voorpagina
- `templates/` – gedeelde layout en de opgemaakte inlogpagina's van allauth
- `events/fixtures/` – voorbeelddata: echte zalen in Berlijn, verzonnen programma

## Online zetten (productie)

Het project draait in productie via de `Dockerfile`: Gunicorn als webserver,
WhiteNoise voor CSS/afbeeldingen en PostgreSQL als database. Bij elke start
worden migraties automatisch uitgevoerd.

Stel deze omgevingsvariabelen in bij je hostingplatform (zie `.env.example`):

| Variabele | Voorbeeld |
|---|---|
| `DJANGO_SECRET_KEY` | lange willekeurige string (zie hieronder) |
| `DJANGO_ALLOWED_HOSTS` | `liveaux.eu,www.liveaux.eu` |
| `DATABASE_URL` | wordt meestal door het platform zelf ingevuld |
| `LIVEAUX_CONTACT_EMAIL` | adres voor privacyvragen, staat in de privacyverklaring |
| `DJANGO_ADMIN_EMAILS` | wie een mail krijgt bij een nieuwe inzending (optioneel) |
| `EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | echte SMTP-server voor bevestigings- en resetmails (optioneel) |
| `ACCOUNT_EMAIL_VERIFICATION` | `mandatory`, `optional` of `none` (optioneel, zie *Accounts*) |
| `TMDB_API_KEY` | films en series via TMDB in plaats van Wikidata/TVmaze (optioneel) |
| `IGDB_CLIENT_ID`, `IGDB_CLIENT_SECRET` | games via IGDB in plaats van Wikidata (optioneel) |

Een secret key maken:

```bash
uv run python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
```

Lokaal verandert er niets: zonder deze variabelen draait alles met SQLite en `DEBUG` aan.

Op een eigen server naast andere sites: zie [`deploy/README.md`](deploy/README.md).

## Wat Pieter nog moet doen

Dingen die alleen jij kunt regelen (alles werkt ook zonder):

1. **SMTP instellen** in `.env` op de server: `EMAIL_HOST` (nu `smtp.example.com`, dat telt als geen
   server), `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, eventueel `EMAIL_PORT`/`EMAIL_USE_TLS`. Bijvoorbeeld de
   SMTP van je mailprovider of een dienst als Postmark/Brevo, met `noreply@liveaux.eu` als afzender
   (SPF/DKIM voor liveaux.eu). Daarna is bevestigen weer *mandatory* en werkt *Wachtwoord vergeten*.
2. **Gratis TMDB-sleutel** (optioneel): account op themoviedb.org → Settings → API → *Request an API key*
   (persoonlijk gebruik), en `TMDB_API_KEY` in `.env`. Dan: TMDB voor films en series, TMDB-scores en Discover.
3. **IGDB** (optioneel): een Twitch-developer-app op dev.twitch.tv → `IGDB_CLIENT_ID` en `IGDB_CLIENT_SECRET`.
4. Controleer dat `LIVEAUX_CONTACT_EMAIL` bestaat: de resetpagina verwijst ernaar zolang er geen SMTP is.
