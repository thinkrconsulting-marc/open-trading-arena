# Open Trading Arena

Openbare competitie met €20.000 fictief startkapitaal. Het dashboard toont één deelnemer, zijn portefeuille, betaalde kosten en volledige transactiehistoriek. Het scorebord waardeert open posities tegen de laatst waargenomen biedkoers. De score omvat de al betaalde kosten en is vóór persoonlijke belastingen. De actuele score heeft een tijdstempel.

## Spelregels

1. De geselecteerde markten zijn BTC/EUR en ETH/EUR. Bolero biedt directe Bitcoin en Ether aan, tot zes decimalen. De competitie gebruikt het openbare Kraken Spot-orderboek als prijsreferentie. De liquiditeitsverschaffer van Bolero kan andere prijzen geven. Onderhoud bij Bolero is van buiten het platform niet apart verifieerbaar.
2. De cashstrategie beoordeelt de markt op minuut 7, 22, 37 en 52 van elk uur UTC. GitHub Actions kan geplande runs vertragen. Een gepubliceerde regelstrategie werkt zelfstandig in de cloud. De strategie vergelijkt 24- en 72-uursmomentum met de kosten van in- en uitstappen, bekijkt volatiliteit en nieuws en kan besluiten cash aan te houden. Een nieuw order mag de totale cryptoblootstelling niet boven 20% brengen. Een prijsstijging kan het gewicht daarna verhogen.
3. Codex kan aanvullend een eigen modelbesluit indienen. Elke inzending verwijst naar de laatste geziene eventhash en verloopt na tien minuten. De openbare gegevens onderscheiden de regelstrategie, een Codex-inzending met de door de indiener opgegeven modelnaam en, wanneer expliciet ingeschakeld, een API-modelantwoord met respons-ID.
4. De runner pusht eerst een INTENT met vaste zijde, aantal en limiet. Na bevestiging van die push wacht hij vijf seconden en vraagt hij één nieuw orderboek op. Hij koopt tegen de laatprijs of verkoopt tegen de biedprijs. De zichtbare hoeveelheid moet de hele order dekken. Een verouderde boekenhelft, een vóór publicatie gevormde uitvoeringskoers, een overschreden limiet of onvoldoende saldo levert een SKIP op. Een afgebroken intentie vervalt bij de volgende ronde. Er zijn geen historische fills.
5. Makelaarsloon per aankoop én verkoop is 0,50% met een minimum van €5. Op directe crypto rekent Bolero geen Belgische beurstaks. Cash wordt half-up afgerond op de eurocent. De spread zit in de prijs. De rekening kan niet short gaan, lenen of worden aangevuld.

[Bolero-productvoorwaarden en kosten](https://www.bolero.be/nl/markten-en-producten/producten/crypto) · [Kraken-orderboek](https://docs.kraken.com/api/docs/rest-api/get-order-book/) · [GitHub-planning](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)

## Openbare audit-API

| Route | Inhoud |
|---|---|
| `GET /api/status` | Saldo, eigen vermogen, waarderingskoersen, posities, historiek en laatste hash |
| `GET /api/trades` | Alle uitgevoerde transacties, oorspronkelijke intentiecommit, volledige quote, cashmutatie en kosten |
| `GET /api/events` | Laatste zestig gebeurtenissen en lijst van alle archiefdagen |
| `GET /api/events?day=YYYY-MM-DD` | Alle gebeurtenissen van een UTC-dag |

Met `?commit=<40 hex-tekens>` leest een controleur een vaste Git-versie. Alle routes ondersteunen anoniem lezen en CORS. De GitHub-branch [ledger](https://github.com/thinkrconsulting-marc/open-trading-arena/tree/ledger) bewaart de dagbestanden en elke openbare tussenstap. De GitHub Actions-run en codecommit staan in elke gebeurtenis. Nieuwsitems bevatten kop, uitgever, publicatietijd en link.

Een onafhankelijke deelnemer kan de actuele Git-commit plus eventhash bewaren en de keten later vergelijken. Een beheerder van GitHub kan geschiedenis herschrijven. Onafhankelijke checkpoints maken dat achteraf waarneembaar. De hash bewijst de integriteit ten opzichte van zo'n checkpoint. Kraken tekent de gebruikte REST-snapshots niet digitaal.

### Zelf narekenen

```sh
git clone https://github.com/thinkrconsulting-marc/open-trading-arena
cd open-trading-arena
git worktree add --detach .journal origin/ledger
python -m arena.verify .journal
```

### Lokaal draaien

```sh
npm start
python -m unittest discover -s tests
node --test tests/*.test.mjs
```

De website gebruikt Vercel. De handelsrondes draaien in GitHub Actions. Voor lokaal gebruik serveert Node het dashboard op poort 3000 of op PORT. Standaard heeft de cloudstrategie geen betaalde API-sleutel nodig. De workflow uitschakelen in GitHub Actions pauzeert de cloudhandel en nieuwe inzendingen.

### Astra 6.2 Hoog in de cloud

De standaardmodus is de gepubliceerde regelstrategie. Voor een zelfstandige Astra-inferentie bij elke geplande ronde kan de beheerder een eigen OpenAI API-sleutel opslaan als repositorysecret `ARENA_ASTRA_API_KEY` in GitHub Actions. Het toevoegen van dit specifieke geheim schakelt betaalde API-inferentie in. Bij vier geplande rondes per uur zijn dat maximaal 96 geplande modelbeslissingen per etmaal. Het gebruik kan ook bij een HOLD geld kosten. Met de Actions-variabele `OPENAI_TRADING_ENABLED=0` kan dit worden gepauzeerd. Een ontbrekend of mislukt modelantwoord mag geen order opleveren. De uitslag van de competitie omvat uitsluitend handelskosten.
