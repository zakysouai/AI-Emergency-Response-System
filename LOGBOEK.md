# Logboek

Wat we gemaakt hebben, welke keuzes we maakten en waarom. Per stap aangevuld.
LLM: Claude (Claude Code, desktop-app). De code wordt door de student zelf gecommit.

## Werkafspraken
- Per stap maximaal ~200 lijnen code, alleen relevante code ("geen slop").
- Eerst brainstormen en keuzes vastleggen, dan pas coderen.
- Tests apart, wanneer de student erom vraagt.

---

## 2026-11-08: Analyse van de opdracht

**Eerste relevante prompt** (exacte tekst, nodig voor het rapport):
> lees eerst de assignment van de taak en breek het helemaal in stukjes en componenten die we apart kunnen behandelen/maken

**Resultaat:** de opdracht is opgedeeld in componenten:
data-laag → Bayes (wegtoestand) + HMM (verkeer) → kost per weg → A* → allocatie (CSP) + simulatie → validator + statistieken → `run.py` → tests en rapport.

**Vaststellingen over de data:**
- Eén systeem voor alle scenario's, geen code per scenario. De scenario's zijn testdata met hetzelfde formaat.
- De scenario's verschillen sterk: 5/12/26 knopen. In Scenario 2 hebben maar 3 wegen verkeersdata. Scenario 3 heeft een tijdlijn tot 5000 s.
- De HMM-parameters verschillen per scenario, dus ze moeten per scenario geladen worden.
- Elke weg is minstens zo lang als de rechte lijn tussen zijn knopen. Daardoor is de A*-heuristiek (afstand / maximale snelheid) admissible.
- Elke vereiste capability bestaat bij minstens één responder.

---

## 2026-11-08: Data-laag (`emergency/data/`)

**Gemaakt:**
- `models.py`: enums (RoadStatus, Weather, ReportSource, TrafficLevel, ResponderType, Priority) en onveranderlijke dataklassen (Node, Road, Graph, Responder, Incident, RoadEvidence, RoadCPTs, HMMParams, Scenario).
- `loaders.py`: `load_scenario(map)`, die alle bestanden inleest en controleert.
- `tests/test_data.py`: 38 tests.

**Keuzes en waarom:**
| Keuze | Waarom |
|---|---|
| Wegen zijn gericht, met `(from, to)` als sleutel | N1→N2 en N2→N1 krijgen verschillende reports |
| Kapotte input → `DataError` met bestand en regel. Verdachte input → `scenario.warnings` | Fouten vroeg vangen, maar het systeem laten draaien bij geldige maar vreemde data (bv. een onhaalbare deadline) |
| Weer per weg. Verschillend weer binnen één weg = fout | De README zegt "weather is local to the reported road" |
| Beschikbaarheid wordt één getal, `available_from` | Available → 0, Busy → `time_until_available` |
| Verkeersobservaties gesorteerd op `observation_nr` | Exact de vorm die het forward-algoritme nodig heeft |
| Alleen de begintoestand, onveranderlijk | Veranderende toestand (positie, bezet tot) hoort bij de simulatie |
| Geen externe libraries | Eenvoudig te installeren en te verdedigen |

**Controle van de juistheid:**
- Een onafhankelijk script (andere manier van inlezen) vergeleek elk veld met de loader: 0 verschillen.
- Mutatietest: 10 bugs bewust ingebouwd. **4 werden niet door de tests gevangen**: het sorteren van incidenten en van verkeersobservaties (de bestanden zijn toevallig al gesorteerd), negatieve `time_required` en een lege capability. Er zijn 4 tests bijgekomen, en nu worden alle 10 gevangen.
- De richting van de CPT's is gecontroleerd: de rijen sommeren tot 1, dus de rij is de echte toestand, P(gemeld | echt). De citizen-tabel is symmetrisch, dus daar kan de data de richting niet bewijzen. Dat is een aanname.

**Fouten van de LLM die opgemerkt zijn:**
- Tests met foute aannames over de data: een weg N1→N4 die niet bestaat, en CSV-bestanden waarvan aangenomen werd dat ze op een newline eindigen.
- Een echte bug in de loader: een CSV-rij met te veel velden liet het programma crashen in plaats van een `DataError` te geven. Opgelost.
- De eerste testsuite leek volledig (alles groen), maar de mutatietest toonde gaten. Les: groene tests van dezelfde LLM die de code schreef, bewijzen weinig.

---

## 2026-11-09: Ontwerpkeuzes (brainstorm, geen code)

### Keuze 1: wegen zonder reports
- **Gekozen:** marginaliseren over het weer: P(S) = Σ_w P(w)·P(S|w) → 68,5% Open / 18% Congested / **13,5% Blocked**.
- **Waarom:** standaard Bayes voor een ontbrekende variabele. Geen extra aanname.
- **Alternatieven:** vast weer Clear/Rain/Storm (willekeurig), het weer van de dichtstbijzijnde weg (veronderstelt ruimtelijke samenhang), zeker Open (negeert de onzekerheid).
- **Later:** optie 5, het weer afleiden uit de reports (bv. het meest voorkomende weer), als robuustheidsvariant.
- **Inzicht:** de keuze verandert vooral hoe riskant een route lijkt, niet welke route gekozen wordt. Een route over 5 wegen zonder reports is maar 0,865⁵ ≈ 48% zeker open.

### Keuze 2: kost per weg onder onzekerheid
- Verduidelijking: deze keuze bepaalt het **prijskaartje** van elke weg. A* kiest daarna de route.
- **Gekozen:** drempel + voorwaardelijke verwachting. Onbruikbaar als P(Blocked) > τ = 0,5, anders `t · (P_O + 1,5·P_C) / (P_O + P_C)`. Per route rapporteren we ook de betrouwbaarheid Π(1 − P_B).
- **Waarom:** eenvoudig, en τ = 0,5 betekent iets duidelijks ("eerder dicht dan open"). Geen verzonnen strafgetal.
- **Afgewezen:** MAP (gooit de twijfel weg), verwachte kost met straf M (M is willekeurig), kansbeperking (te moeilijk), Monte Carlo als planner (te zwaar, wel nuttig als evaluatie), omrijden onderweg (Canadian Traveller, te moeilijk en niet simuleerbaar).
- **Later:** optie 4, een risicotoeslag λ·(−ln(1 − P_B)). Die telt op over een route tot −ln(betrouwbaarheid). Vergelijken met optie 3 via Monte Carlo.
- **Vraag van de student over UCS:** UCS of A* kiest de route, maar heeft eerst kosten nodig. A* met h = 0 is precies UCS. We gebruiken dat in de tests (zelfde kost, minder uitgebreide knopen). UCS met kost −ln(1 − P_B) geeft de betrouwbaarste route.

### Keuze 3: verkeer (HMM)
- **Gekozen:**
  - **filtering** (het forward-algoritme), want we willen de huidige toestand. Viterbi geeft een hele reeks en smoothing gaat over het verleden;
  - **statisch** tijdens de simulatie, omdat `observation_nr` geen tijdseenheid is;
  - wegen zonder observaties krijgen `initial`;
  - factoren Low 1,0 / Medium 1,2 / High 1,5, als verwachte waarde;
  - **vermenigvuldigen** met de statusfactor.
- **Waarom:**
  - alle factoren ≥ 1, anders is de A*-heuristiek niet admissible;
  - High = 1,5 sluit aan bij Congested;
  - vermenigvuldigen omdat storm en drukte als onafhankelijke oorzaken behandeld worden.
- **Alternatieven:** de stationaire verdeling voor wegen zonder data (veel pessimistischer: 26% High tegenover 10%), het maximum van beide factoren, of verkeer alleen op Open wegen.
- **Beperking:** dubbel tellen is mogelijk. Een burger die "Congested" meldt, ziet misschien gewoon druk verkeer.

### Keuze 4: deadlines
- **Gekozen:** optie C, twee fasen:
  - **fase 1:** een CSP met de deadline als harde constraint, om zoveel mogelijk deadlines te halen;
  - **fase 2:** de overgebleven incidenten krijgen alsnog een responder, ook al is die te laat.
  - **strikte prioriteitsvolgorde:** vergelijk het tupel (#Critical gehaald, #High, #Medium, #Low, −totale responstijd).
- **Waarom:** realistisch (je stuurt ook te laat nog hulp), zonder verzonnen strafgewichten, en de deadline blijft een echte constraint.
- **Afgewezen:** alleen hard (je laat slachtoffers achter, en "100% deadlines gehaald" wordt misleidend), zacht met strafpunten (willekeurige getallen).
- **Gevolgen:**
  - te laat = een waarschuwing in de validator, geen ongeldig plan;
  - responstijd = aankomst − timestamp (inclusief wachten);
  - onbehandelde incidenten tellen niet mee in het gemiddelde, maar wel als gemiste deadline;
  - "op tijd" gaat over de verwachte aankomst, niet de echte.

---

## 2026-11-09: Wereldmodel (`emergency/world/`)

**Gemaakt** (205 lijnen, nog zonder tests):
- `distributions.py`: `normalize` (de α) en `expected_value`.
- `bayes.py`: `status_prior` en `road_posterior`. Netwerk Weather → Status → 3 reports, exacte inferentie door enumeratie.
- `hmm.py`: `filter_traffic` (het forward-algoritme, met normaliseren in elke stap).
- `world.py`: `WorldParams`, `expected_travel_time`, `RoadBelief`, `WorldModel` (`cost`, `neighbors`, `route_reliability`) en `build_world`.

**Keuzes en waarom:**
- Het wereldmodel wordt één keer gebouwd, omdat alle reports en observaties gekend zijn op t=0.
- Alle parameters zitten in `WorldParams`, zodat gevoeligheidsanalyses later geen nieuwe code vragen.
- `WorldParams` weigert factoren < 1, omdat de A*-heuristiek dan niet meer admissible is.
- **Aanname:** `initial` = P(X₁), de toestand bij de eerste observatie. Er komt dus geen transitie vóór de eerste observatie, anders dan bij AIMA, waar je met een prior op X₀ begint.

**Snelle controle** (nog geen formele tests):
- De cijfers komen overeen met eerdere handberekeningen. N1→N2 (Scenario 1) geeft 1,4 / 45,9 / 52,7 en is onbruikbaar. H1→N1 kost 30,5 × 1,104 × 1,028 = 34,6 s.
- In geen enkel scenario ligt een kost onder de basistijd.

**Vondsten:**
- **Scenario 2 valt in twee helften uiteen**: {H1, N1, N3–N6} en {H2, N2, N7–N10}. De enige verbinding, N1↔N2, heeft 83% kans om dicht te zijn. Elk incident heeft nog een capabele responder in zijn eigen helft. Gevolgen: A* moet "onbereikbaar" aankunnen, de allocatie werkt per helft, en de uitkomst is gevoelig voor τ (bij τ = 0,9 is de brug open).
- Onbruikbare wegen: Scenario 1 N1→N2, N2→N4, H1↔N3. Scenario 2 N1↔N2. Scenario 3 N5↔N16.

**Beperkingen:**
- `route_reliability` neemt aan dat wegen onafhankelijk van elkaar dicht zijn. Bij een storm is dat onrealistisch.
- Wegen zonder verkeersdata krijgen allemaal dezelfde verdeling. In Scenario 2 is dat 90% van de wegen, dus de HMM heeft daar weinig invloed.

---

## 2026-11-09: Testsuite voor het wereldmodel (`tests/test_world.py`)

**Gemaakt:** 31 tests. In totaal slagen er nu 69 tests (38 data + 31 wereld).

**Aanpak en waarom:**
- De verwachte waarden staan als **uitgeschreven handberekening** in de test, met de getallen uit de JSON-bestanden. Bijvoorbeeld `normalize(status(0.6*0.02, 0.3*0.08, 0.1*0.90))`. Zo kan je elke test op papier narekenen, en de test hergebruikt de formule uit de code niet.
- Naast exacte waarden testen we ook **eigenschappen uit de theorie**. Die vangen fouten die je met één getal mist.

**Wat getest wordt:**
| Onderdeel | Tests |
|---|---|
| Bayes | prior met gekend weer = rij uit de CPT; gemarginaliseerde prior (0,685 / 0,18 / 0,135); één police-report met de hand; N1→N2 met drie reports met de hand; de volgorde van reports maakt niet uit; een extra report dat hetzelfde zegt verhoogt de zekerheid; slechter weer geeft een hogere P(Blocked); onmogelijke evidence geeft een fout; elke belief is een geldige verdeling (alle scenario's) |
| HMM | zonder observaties = `initial`; één en twee observaties met de hand; de geschiedenis telt (niet alleen de laatste observatie); 2000 observaties zonder underflow |
| Kost | zeker Open + Low = basistijd; de formule met de hand (1,25 × 1,25); de grens van de drempel (P_B = τ is bruikbaar, erboven niet); geen deling door nul bij τ = 1; parameters met factor < 1 of een ontbrekend verkeersniveau worden geweigerd; de kost ligt tussen de basistijd en 2,25 × de basistijd (alle scenario's); een weg zonder reports én zonder verkeersdata gebruikt beide standaarden |
| WorldModel | de onbruikbare wegen van Scenario 1; `neighbors` en `cost`; elke weg gebruikt zijn eigen data; `route_reliability` (leeg pad = 1, één weg = 0,865, onbestaande weg = fout); de brug in Scenario 2 hangt af van τ |

**Controle van de tests zelf (mutatietest):** 19 bugs ingebouwd in het wereldmodel, bv. de CPT omgekeerd lezen, geen transitiestap, `>=` in plaats van `>`, het maximum in plaats van het product, of `neighbors` die dichte wegen meeneemt.
- Eerste ronde: **18 van de 19 gevangen.** Gemist: `build_world` zou de verkeersdata van een weg kunnen negeren (dan krijgt elke weg `initial`), en geen test merkte dat.
- Er is een test bijgekomen die controleert dat elke weg zijn eigen reports en observaties gebruikt. Nu worden **19 van de 19** gevangen.
- De mutatiescripts staan (nog) niet in de repo, alleen in de scratchpad van de sessie.

**Wat de tests niet bewijzen:**
- Dat onze **ontwerpkeuzes** goed zijn (τ, factoren, `initial` = P(X₁)). De tests controleren alleen dat de code die keuzes correct uitvoert.
- Dat de CPT's realistisch zijn. We vertrouwen op de gegeven data.

---

## 2026-11-09: Review van data-laag, wereldmodel en tests

**Aanpak:** de code opnieuw nagelezen, en de loader bewust met verdachte input bestookt (lege id, te weinig velden, gat in de nummering, kleine letters). Daarna de data gecontroleerd op randgevallen: BOM, gaten in `observation_nr`, dubbele reports per bron.

**Gevonden en opgelost:**
| Probleem | Gevolg | Oplossing |
|---|---|---|
| Een lege `responder_id` of `incident_id` werd stil aanvaard | Een responder met id `""` in het plan | `DataError` + 2 tests |
| Een gat in `observation_nr` (1, 2, 4) werd stil aanvaard | De HMM behandelt 2 → 4 als één stap en slaat ongemerkt een transitie over | Waarschuwing in `scenario.warnings` + test. De data zelf heeft geen gaten (alles begint op 1 en is aaneengesloten) |
| Geen `.gitignore` | `__pycache__/` kon per ongeluk mee gecommit worden | `.gitignore` met `__pycache__/`, `*.pyc` en `.pytest_cache/` |
| `warnings=tuple(warnings)` werd in dezelfde aanroep gebouwd als de loaders die er nog aan toevoegen | Werkte alleen dankzij de volgorde van de argumenten. Fragiel | Eerst alles laden, daarna pas `Scenario(...)` bouwen |

**Gecontroleerd en in orde:** geen BOM in de bestanden, geen dubbele reports van dezelfde bron op één weg, een rij met te weinig velden wordt geweigerd, en kleine letters in `availability` worden geweigerd.

**Na de fixes:** 72 tests slagen. De mutatietests vangen nog altijd 10/10 (data) en 19/19 (wereld). De onafhankelijke vergelijking met de ruwe bestanden vindt 0 verschillen.

**Bewust niet aangepast (klein, vermelden als beperking):**
- Een lege node-id in `city_graph.json` wordt niet apart gecontroleerd.
- τ wordt niet gecontroleerd op 0 ≤ τ ≤ 1. Een negatieve τ maakt alle wegen onbruikbaar.
- Twee reports van dezelfde bron op één weg zouden als onafhankelijk bewijs tellen (komt niet voor in de data).
- De map `.idea/` en `main.py` zijn niet gecommit. Of ze in de repo moeten, is jouw keuze.

## 2026-11-09: Brainstorm zoekalgoritme, A* of UCS (geen code)

**Aanleiding:** de opdracht eist alleen "Search" uit de cursus, geen specifiek algoritme. De LLM had A* voorgesteld zonder het te meten. We wilden een onderbouwde keuze.

**Theorie:**
- Beide zijn compleet en optimaal (eindige graaf, kosten > 0). A* met h = 0 is precies UCS.
- Onze heuristiek h(n) = euclidisch(n, doel) / max_speed is **consistent**, dus ook admissible. Elke weg kost minstens afstand/snelheid ≥ euclidisch/max_speed (alle factoren ≥ 1), en de driehoeksongelijkheid geldt. Door de consistentie is A* als graph search (zonder knopen te heropenen) optimaal.
- A* wint alleen als h dicht bij de echte kost ligt, en alleen bij één doel. Zonder doel (één-naar-allen) is er geen heuristiek mogelijk.

**Meting** (wegwerpscript, niet in de repo). Alle paren (startlocatie van een responder of een incident → locatie van een incident), met het aantal uitgebreide knopen:

| Scenario | Paren (onbereikbaar) | A* per paar | UCS per paar | UCS één-naar-allen per bron | h / echte kost (gem.) |
|---|---|---|---|---|---|
| S1 | 20 (0) | 66 | 70 | 25 | 0,32 |
| S2 | 80 (43) | 365 | 388 | 66 | 0,45 |
| S3 | 176 (0) | 2251 | 2454 | 442 | 0,15 |

**Bevindingen:**
- A* bespaart maar 6–8% ten opzichte van UCS. Elke route had dezelfde kost (gecontroleerd).
- De heuristiek is zwak omdat max_speed = 30 m/s, terwijl veel wegen 15 m/s zijn. Bovendien kunnen de status- en verkeersfactoren de kost tot ×2,25 verhogen. De geometrie zelf is in orde (euclidisch/afstand ≈ 0,8 per weg).
- In S2 is 54% van de paren onbereikbaar (de stad is in twee helften gesplitst). Daar moet A* net als UCS de hele bereikbare helft afzoeken voor het `None` kan geven.
- De allocatie heeft een volledige reistijdmatrix nodig, en de wereld is statisch (alle info is beschikbaar op t = 0). Eén UCS één-naar-allen per bron levert die matrix met 3 tot 5 keer minder uitgebreide knopen dan A* per paar.

**LLM-fout:** A* werd voorgesteld omdat het het "sterkste" zoekalgoritme is, zonder na te gaan wat de allocatie eigenlijk nodig heeft (alle paren) en hoe goed de heuristiek is.

**Overwogen opties:**
- **A. A\* per paar:** te verdedigen, maar de meting werkt ertegen.
- **B. Alleen UCS één-naar-allen:** precies wat de allocatie nodig heeft.
- **C. UCS + een optionele heuristiek:** 3 lijnen extra, alleen om de vergelijking te tonen.

**Beslissing: optie B, alleen UCS één-naar-allen.**
- **Waarom:** de reden is conceptueel. De allocatie heeft de reistijden tussen *alle* relevante locaties nodig, en een heuristiek vraagt één doel. A* zou in het plan nergens gebruikt worden. Code die het systeem niet gebruikt, is slop.
- **Kritische vraag van de student:** "Als A* met h = 0 gewoon UCS is, waarom hebben we A* dan nodig?" Het antwoord: functioneel niet.
- **Op de verdediging:** A* is overwogen en past niet bij een één-naar-allen-zoekopdracht. Als ondersteuning dienen de meetcijfers hierboven (6–8% winst per paar, 3 tot 5 keer duurder dan één-naar-allen).
- **Wanneer A\* wel zou winnen:** een groot stratenplan met losse routeaanvragen, of een dynamische wereld waarin je telkens één nieuwe route moet zoeken.

**Naam: UCS of Dijkstra?** Algoritmisch is het hetzelfde: UCS zonder doeltest berekent de kortste paden vanuit één bron (Dijkstra). AIMA noemt UCS ook zo. De verschillen zitten in de vorm:
- Klassieke Dijkstra zet alle knopen vooraf op ∞ in de wachtrij en verlaagt hun prioriteit (decrease-key).
- UCS voegt knopen pas toe als ze ontdekt worden. Verouderde items worden overgeslagen in plaats van aangepast, en het werkt ook op impliciete of oneindige grafen.

Onze implementatie werkt zoals UCS (lui toevoegen), maar zonder doeltest, en het resultaat is dat van Dijkstra. In het verslag: "UCS zonder doeltest (equivalent aan Dijkstra single-source)". UCS is de term uit de cursus, en de opdracht vraagt methodes uit de cursus.

**Opgeruimd door deze keuze:**
- `Graph.max_speed` is verwijderd. Het diende alleen voor de heuristiek.
- De commentaren en een testnaam die nog naar "A*-admissibility" verwezen, zijn aangepast.
- De regel "alle factoren ≥ 1" in `WorldParams` blijft, met een nieuwe reden: factoren vertragen alleen, een weg is nooit sneller dan zijn basistijd.
- `Graph.euclidean` blijft alleen nog als sanity check op de data (een weg is minstens zo lang als de rechte lijn).
- 72 tests slagen nog altijd.
- Oudere logboekregels die A* noemen, laten we staan als geschiedenis. Dat was de stand op dat moment.

---

## 2026-11-09: Zoeken (`emergency/search/`)

**Wat:** `ucs.py` (ongeveer 70 lijnen).
- `uniform_cost_search(world, source)` geeft een `ShortestPaths`.
- `ShortestPaths.time_to(node)` geeft de reistijd, of `None` als de knoop onbereikbaar is.
- `ShortestPaths.path_to(node)` geeft `[source, …, node]`, of `None`.
- `travel_table(world, sources)` doet één zoekopdracht per verschillende bron. De allocatie kan dan opzoeken: `table[a].time_to(b)`.

**Keuzes en waarom:**
| Keuze | Waarom |
|---|---|
| UCS zonder doeltest (= Dijkstra single-source) | De allocatie heeft alle paren nodig (keuze 5 / optie B) |
| Lui toevoegen aan de frontier; een knoop is definitief zodra hij eruit komt; verouderde kopieën overslaan | De UCS-werking uit de cursus. Correct omdat elke wegkost > 0 is (de loader eist afstand en snelheid > 0, en alle factoren zijn ≥ 1) |
| Een buur alleen toevoegen als hij nog niet definitief is | Voorkomt nutteloze items. Het oude item niet aanpassen (decrease-key) houdt de code eenvoudig |
| Ouder-pointers in plaats van volledige paden op te slaan | Een pad pas opbouwen als het gevraagd wordt. Minder geheugen, één bron van waarheid |
| Een onbereikbare knoop ontbreekt gewoon in `cost` | Geen kunstmatige ∞ in de uitvoer. `time_to` geeft `None` (nodig voor Scenario 2) |
| Gelijke kosten worden beslist op het knoop-id (via de tuple-vergelijking van `heapq`) | Deterministisch, dus elke run geeft hetzelfde plan |
| `KeyError` bij een onbekende bron | Een tikfout in een id mag niet stil een "onbereikbaar" geven |
| `travel_table` sorteert en ontdubbelt de bronnen | Een locatie die zowel start als incident is, wordt maar één keer gezocht |

**Gecontroleerd** (wegwerpscript, nog geen tests):
- Op alle 3 de scenario's en alle bronnen: 0 verschillen met een onafhankelijke Bellman-Ford-berekening (een ander algoritme, dat simpelweg alle wegen herhaald ontspant).
- Elk pad begint bij de bron, eindigt bij het doel, en de som van zijn wegkosten is de gerapporteerde tijd.
- S1 vanuit H1: N3 via de omweg `[H1, N4, N3]` (70,1 s), want H1→N3 is onbruikbaar.
- S2 vanuit N1: alleen de eigen helft {H1, N1, N3–N6} is bereikbaar, en `path_to("N2")` geeft `None`.
- 72 bestaande tests slagen nog.

**Beperking:** de route is optimaal voor de *verwachte* kost. Of de weg echt open is, weten we niet. Dat is het werk van de betrouwbaarheid Π(1 − P_B) en de Monte Carlo-evaluatie (stap 5).

---

## 2026-11-09: Testsuite voor het zoeken (`tests/test_search.py`)

**Wat:** 17 tests in twee groepen.

**1. Kleine zelfgemaakte werelden** (`toy_world`, waarin elke weg precies de opgegeven kost heeft). Elke test richt zich op één manier waarop UCS fout kan gaan:
| Test | Wat kan er fout gaan |
|---|---|
| A→B kost 10, A→C→B kost 3 → route via C | Een knoop al definitief maken bij de eerste ontdekking in plaats van bij het verlaten van de wachtrij |
| De bron kost 0, met pad `[bron]` | Het randgeval start = doel |
| Onbruikbare weg A→B → omweg via C | Een weg gebruiken die dicht is |
| Een geïsoleerde knoop en een eenrichtingsweg → ontbreken in het resultaat | Een kunstmatige ∞ of 0 in plaats van "onbereikbaar" |
| A→B kost 1, B→A kost 5 | Wegen als ongericht behandelen |
| Twee routes met dezelfde kost → altijd via B | Een niet-deterministisch plan |
| Onbekende bron → `KeyError` | Een stil "onbereikbaar" bij een tikfout |

**2. De echte scenario's:**
- **S1:** vanuit H1 met de hand: N3 via N4 (12,6 + 57,5 = 70,1 s), omdat H1→N3 dicht is; N2 direct (53,5), want dat is goedkoper dan via N4 (75,6).
- **S2:** de twee helften zijn exact elkaars onbereikbare deel. Met τ = 0,9 is de stad weer één geheel.
- **S3:** de omweg rond de dichte weg N5↔N16, in beide richtingen. Heen en terug kosten verschillend (eigen verkeersdata per richting), en alle 26 knopen blijven bereikbaar.
- **Alle scenario's, vanuit elke knoop:** gelijk aan een onafhankelijke Bellman-Ford. Elk pad is berijdbaar en zijn kosten tellen op tot de gerapporteerde tijd.
- **`travel_table`:** één zoekopdracht per verschillende bron, gesorteerd.

**Mutatietest** (wegwerpscript): 9 bugs bewust ingebouwd in `ucs.py`, en **9/9 opgemerkt**:
- geen verouderde kopieën overslaan;
- een FIFO-wachtrij (zoals BFS);
- alleen de kost van de laatste weg tellen;
- het pad niet omdraaien;
- een foute parent;
- 0 in plaats van `None` voor onbereikbaar;
- een ongesorteerde tabel;
- een max-heap;
- een omgekeerde tie-break.

**Bewust niet getest:** twee "mutaties" veranderen het gedrag niet en zijn dus niet te testen.
- De controle `if nxt not in cost` weglaten: dan komen er alleen meer verouderde kopieën in de wachtrij.
- De expliciete `KeyError` weglaten: `graph.outgoing` geeft die dan zelf, alleen met een minder duidelijke boodschap.

**Resultaat:** 89 tests slagen (41 data + 31 wereld + 17 zoeken).

---

## 2026-11-09: Ontwerpkeuzes allocatie (brainstorm, geen code)

**Vooraf geanalyseerd:** voor elk incident de snelste capabele responder, die meteen vertrekt **vanaf zijn startlocatie** en verder niets doet. *(Later rechtgezet: dit is géén echte bovengrens. Een responder die al bij een ander incident staat, kan dichterbij zijn. Zie "Waar gaan de deadlines verloren?")*

| | Met ons kostenmodel | Zonder verkeersfactor | Met basistijden |
|---|---|---|---|
| S1 | 0/7 onhaalbaar | 0/7 | 0/7 |
| S2 | 5/12 | 2/12 | 0/12 |
| S3 | 7/20 | 6/20 | 2/20 |

- **Fase 2 van keuze 4** (te laat toch iemand sturen) is dus cruciaal, geen randgeval.
- **Het percentage gehaalde deadlines hangt sterk af van ons kostenmodel.** Vooral de verkeersfactoren 1,2 / 1,5 tellen mee, en die zijn onze eigen aanname. Dat nemen we op in de gevoeligheidsanalyse (stap 5) en het verslag.
- **De problemen per event zijn klein:** maximaal 6 incidenten tegelijk (S2 op t = 0) en 1 tot 4 capabele responders per incident. Een volledige zoektocht is haalbaar.

### Keuze 6: welke responders in het domein
- **Gekozen: B**, ook bezette responders, met hun toestand "vrij om t, op locatie x". De aankomst = max(vrij-om, nu) + reistijd.
- **Waarom:** we kiezen op wie het eerst *aankomt*, niet wie het eerst *vrij* is. Er is geen wachtlijst en er zijn geen extra events nodig.
- **Voorbeeld (S1, t = 50):** alle responders zijn bezet. I6 (deadline 140) kan naar R2 (vrij om 63,5 → aankomst 142,1) of naar R4 (vrij om 88,6, maar dichterbij → aankomst 140,7). Optie A ("alleen vrije responders") zou R2 kiezen, omdat die eerst vrij is.
- **Afgewezen: A**, alleen vrije responders plus een wachtlijst. Dat beslist later en dus met meer informatie, maar kiest niet op aankomsttijd en vraagt meer code.
- **Nadeel van B:** je legt je vroeg vast. Dat is het onderwerp van keuze 7.

### Keuze 7: zijn toewijzingen definitief?
- **Gekozen: B**, herzienbaar tot vertrek. Het wordt gebouwd als A + een parameter `revise`:
  - **3a:** `revise=False`. Er wordt niets herzien (= A). Eerst dit bouwen en testen.
  - **3b:** `revise=True`. Bij elk event worden alle taken die nog niet vertrokken zijn teruggenomen en samen met de nieuwe incidenten opnieuw opgelost. Test: B is per event nooit slechter dan A.
  - `run.py` gebruikt B. In het verslag vergelijken we A en B.
- **Meting** (ruwe gulzige simulatie, niet de echte CSP): in alle 3 de scenario's helpt herzien maar één keer.
  - **S3, t = 1140:** I10 (High, N5, deadline 2600) zou bij A te laat zijn (aankomst 3021).
  - R8 heeft dan al de taak I8 (Critical, N4, deadline 3000), maar is nog niet vertrokken, en staat om 1642 toevallig op N5.
  - Bij B doet R8 eerst I10 (klaar om 1677) en dan I8 (aankomst 2349). Beide zijn op tijd.
- **Discussie:**
  - Eerste advies van de LLM: A, omdat de gemeten winst klein is en B complex.
  - Tegenargument van de student: B bevat A, en op grotere schaal of in een onbekend scenario komt herzien vaker voor.
  - Kritische nuance: B wint alleen als een responder **ketens** kan krijgen (meerdere taken in één oplossing). Zonder ketens geeft herzien precies het plan van A. B is dus geen "A plus extra checks", maar vraagt een andere CSP.
  - Ook: een volledige zoektocht over ketens schaalt zelf slecht. Op echt grote schaal is een grens of heuristiek nodig.
- **Gevolg voor keuze 8:** ketens = ja. Die helpen ook A al: bv. S2 op t = 0, waar één responder twee taken kan krijgen in de beste volgorde.
- **Risico van uithongering:** beperkt. Een taak wordt definitief zodra de responder vertrekt.

### Keuze 8: de CSP met ketens
**Per event (tijdstip *nu*):**
- **Te plannen:** de nieuwe incidenten, plus bij `revise=True` de taken die nog niet vertrokken zijn.
- **Vast:** de toestand van elke responder (vrij om, locatie), na wat al vertrokken is.
- **Oplossing:** per responder een reeks incidenten. Per taak: vertrek = max(vrij, nu), aankomst = vertrek + reistijd, daarna vrij om aankomst + `time_required` op die locatie.

**8a. Gekozen: één optimalisatie in plaats van twee fasen.**
- Elk incident krijgt een plek. Er wordt geoptimaliseerd op het tupel (#Critical op tijd, #High, #Medium, #Low, −totale responstijd).
- Dat is equivalent aan fase 1 + fase 2 van keuze 4, maar de late incidenten krijgen ook de beste plek in plaats van een gulzige.
- **Eerlijk:** formeel wordt de deadline een doel met strikte voorrang in plaats van een harde constraint. Het probleem is dus een **COP**. De harde constraints zijn capability, bereikbaarheid, één taak tegelijk en niet vóór de timestamp.
- Een incident zonder capabele, bereikbare responder blijft onbehandeld.

**8b. Gekozen: invoegen op elke plek.**
- Een waarde is "(responder R, plek k in zijn keten)". Volledig: elke volgorde ontstaat via precies één reeks invoegingen.
- **Afgewezen:** "achteraan toevoegen" (mist het S3-voorbeeld) en "sorteren op deadline" (EDD, niet optimaal omdat reistijden meetellen).

**8c. Gekozen: de zoektocht beheersbaar houden.**
- **Branch-and-bound:** snoeien als zelfs "alle resterende incidenten op tijd" niet beter is dan de beste oplossing tot nu toe.
- **Waarom die grens klopt:** een invoeging maakt de taken erna nooit vroeger. UCS geeft echte kortste afstanden, dus d(A,B) ≤ d(A,X) + d(X,B).
- **Variabelenvolgorde:** prioriteit, dan deadline, dan de minste opties (MRV-achtig).
- **Waardenvolgorde:** eerst de vroegste aankomst, zodat er snel een goede grens is.
- **Vangnet:** een maximum aantal knopen per event. Wordt dat bereikt, dan nemen we de beste oplossing tot dan toe, met een waarschuwing. Zo werkt het ook op een groot onbekend scenario.

### Keuze 9: afspraken voor de simulatie
De oorspronkelijke vraag ("backtracking of gulzig?") is beantwoord door 8c. Wat overblijft:
1. **Events = alleen de timestamps van incidenten.** Elk incident krijgt meteen een plek, dus er is geen wachtlijst.
2. **"Vertrokken" = vertrek ≤ *nu*.** Alleen die taken liggen vast bij `revise=True`.
3. **Na een taak blijft de responder op de plaats van het incident.** Er is geen terugrit.
4. **Een responder die bij de start *Busy* is**, is vrij om `time_until_available`, op zijn startlocatie.
5. **Simulatie met de verwachte reistijden, zonder toeval.** De echte afloop testen we in stap 5 (Monte Carlo).

**Gevolgen:**
- De `time` in `plan.json` is het vertrektijdstip. Dat kan later zijn dan de timestamp.
- Een incident zonder capabele, bereikbare responder blijft onbehandeld.

**Optioneel, als er tijd is:** een gulzige baseline, om de winst van de CSP te tonen.

---

## 2026-11-09: Allocatie, stap 3a (`emergency/allocation/`)

**Wat:**
- **`csp.py`** (ongeveer 160 lijnen, inclusief docstrings): één event oplossen.
  - `schedule_chain` zet een keten om in `Assignment`s (vertrek, aankomst, klaar, pad).
  - `_chain_score` berekent de score van een keten zonder routes (die draait bij elke knoop).
  - `solve_event` is de backtracking met branch-and-bound.
- **`simulation.py`** (ongeveer 60 lijnen): de event-loop `simulate(scenario, world, revise=False)`. Die geeft `assignments`, `unhandled` en `warnings`.

**Keuzes tijdens het bouwen:**
| Keuze | Waarom |
|---|---|
| **#behandeld** toegevoegd aan het tupel, tussen #Low en −responstijd | De zoektocht heeft "onbehandeld laten" als laatste redmiddel nodig (bv. een onbereikbaar incident). Zonder deze component zou de optimalisatie te late incidenten liever onbehandeld laten, want dat verlaagt de totale responstijd |
| De score is optelbaar per keten: (aantal per prioriteit, #behandeld, −responstijd) | De totale score is de som van de ketens. Bij een invoeging hoeft alleen de keten van die responder herberekend te worden |
| Grens = huidige score + "alle resterende op tijd en behandeld, zonder vertraging" | Geldig omdat een invoeging de latere taken nooit vroeger maakt (driehoeksongelijkheid) |
| Snoeien bij ≤ (niet alleen <) | Bij een gelijke score blijft de eerst gevonden oplossing staan. Dat is deterministisch en snoeit meer |
| Volgorde van de variabelen ligt vast vooraf (prioriteit, deadline, minste opties) | Eenvoudiger dan dynamische MRV. De problemen zijn klein |
| `_legs` als gedeelde basis voor de score en voor de toewijzingen | Eén plek waar de tijdsregel staat: vertrek = max(vrij, nu), aankomst = vertrek + reis, vrij = aankomst + `time_required` |
| Onbehandelde incidenten worden later niet opnieuw geprobeerd | De wereld is statisch. In de 3 scenario's komt het niet voor |

**Gecontroleerd** (wegwerpscript, nog geen tests):
| | Toewijzingen | Onbehandeld | Op tijd | Max. aantal knopen per event | Tijd |
|---|---|---|---|---|---|
| S1 | 7 | 0 | 5/7 | 14 | < 1 ms |
| S2 | 12 | 0 | 7/12 | 37 | 1 ms |
| S3 | 20 | 0 | 10/20 | 175 | 2 ms |

- **Elk event, in elk scenario:** dezelfde score als een brute-force-oplossing (alle combinaties van responders en alle volgordes per responder). Er waren 0 verschillen.
- **S1:** R2 → I4 en R4 → I1, zoals voorspeld in de brainstorm. Beide Critical deadlines worden gehaald. I6 is te laat (140,7 tegenover 140), net als in het voorbeeld van keuze 6.
- **S2:** 7/12. Dat blijkt ook het maximum met alwetendheid (zie verder). De oorspronkelijke redenering ("5 zijn onhaalbaar") was wel fout.
- **S3:** 10/20. ~~Het maximum is 13~~ **Fout:** met alwetendheid zijn er 14 haalbaar (zie verder).
- Het maximum aantal knopen (100.000) wordt nergens bereikt. Het grootste event heeft 175 knopen nodig.

**Eerlijk:** `revise=True` zat er in 3 lijnen al bij, omdat het enige verschil is welke taken worden teruggenomen. Een eerste run geeft S3: 11/20 op tijd (tegenover 10) en een gemiddelde responstijd van 1327 s (tegenover 1431). Dat is waarschijnlijk het I10-geval uit keuze 7. Dit is nog **niet getest**: dat is stap 3b.

---

## 2026-11-09: Analyse "waar gaan de deadlines verloren?" (geen code in de repo)

**Aanleiding:** de student vond het percentage op tijd te laag ("ons model is niet goed genoeg").

**Methode** (wegwerpscript): elk scenario draaien met drie kostenmodellen en drie planners.
- **Kostenmodellen:**
  - ons model;
  - zonder verkeersfactor;
  - met basistijden (alles open, geen verkeer).
- **Planners:**
  - online A;
  - online B;
  - **alwetend:** alle incidenten op t = 0 gekend, maar niemand vertrekt voor de timestamp van zijn incident. Dat is de theoretische bovengrens voor eender welk online algoritme.

| Op tijd | Ons model (A / B / alwetend) | Zonder verkeersfactor | Basistijden |
|---|---|---|---|
| S1 (/7) | 5 / 5 / 5 | 6 / 6 / 6 | 7 / 7 / 7 |
| S2 (/12) | 7 / 7 / 7 | 11 / 11 / 11 | 12 / 12 / 12 |
| S3 (/20) | 10 / 11 / 14 | 13 / 13 / 16 | 19 / 17 / 19 |

**Bevindingen:**
- **Het algoritme is niet het probleem.** In S1 en S2 is online gelijk aan alwetend: het beste wat er bestaat. In S3 kost online beslissen 3–4 deadlines. Dat is de prijs van het niet kennen van de toekomst, en dat is inherent.
- **Het kostenmodel bepaalt het percentage.** S2 gaat van 7 naar 11 als je alleen de verkeersfactor weglaat. Met basistijden is bijna alles haalbaar: S1 en S2 zelfs 100%. Dat doet vermoeden dat de deadlines ontworpen zijn rond de basistijden.
- **Maar het percentage is zelfreferentieel.** "Op tijd" wordt gemeten met de *verwachte* aankomst uit ons eigen model (keuze 4). Een optimistischer model scoort beter op papier, terwijl de echte wegen niet veranderen. Het model bijstellen om het cijfer te verhogen zou dus valsspelen zijn. Alleen een evaluatie tegen gesimuleerde "echte" wegtoestanden (Monte Carlo, stap 5) kan zeggen of een model beter is.
- **Rechtzetting:** de eerdere bovengrens ("7 onhaalbaar in S3, dus max. 13") was fout. Ze keek alleen naar responders vanaf hun startlocatie, terwijl een responder na een taak dichterbij kan staan. Alwetend zijn er in S3 14 haalbaar.
- **Belangrijk voor 3b:** in S3 met basistijden scoort B (17) **slechter** dan A (19). "B is per event minstens even goed" geldt dus niet voor de hele simulatie. Een beslissing die nu beter is, kan later een slechtere toestand geven. In 3b uitgezocht: het is kortzichtigheid, geen bug (zie "Allocatie, stap 3b").

---

## 2026-11-09: Testsuite voor de allocatie, stap 3a (`tests/test_allocation.py`)

**Wat:** 24 tests. `toy_world` is verplaatst naar `tests/helpers.py`, zodat de zoek- en de allocatietests dezelfde helper gebruiken.

**1. Tijdsregel van een keten:**
- met de hand: vrij om 3 → aankomst 13 → klaar 17 → aankomst 22;
- nooit vertrekken voor *nu*;
- precies op de deadline aankomen telt als op tijd (opdracht 3.2);
- een onbereikbare stap geeft `None`.

**2. De CSP op kleine werelden**, één regel per test:
| Test | Wat kan er fout gaan |
|---|---|
| Alleen een capabele responder wordt gebruikt | De capability niet controleren |
| Twee Critical-incidenten die alleen met de juiste verdeling beide op tijd zijn | Gulzig de snelste responder per incident kiezen |
| Critical wint van High als maar één van de twee op tijd kan; High wordt toch behandeld | Prioriteiten negeren, of te late incidenten laten vallen (fase 2) |
| High moet *voor* Critical in de keten om beide te halen | Alleen achteraan toevoegen |
| Een onhaalbaar incident komt na het haalbare | Een te laat incident dat een ander mee te laat maakt |
| Bij gelijke deadlines beslist de responstijd | De laatste component van het tupel vergeten |
| Geen capability of onbereikbaar → onbehandeld | Een crash, of een ongeldige toewijzing |
| Maximum aantal knopen = 1 → toch een volledig plan, `complete=False` | Het vangnet |

**3. De scenario's:**
- **Elk event in elk scenario:** dezelfde score als brute kracht (alle combinaties en alle volgordes).
- **S1 met de hand:** alle 7 toewijzingen, I4 om 53,5, I1 vertrekt om 10 (R4 bezet tot 10) en komt aan om 78,6, I6 om 140,7 (te laat), 5 op tijd.
- **Elke toewijzing in elk scenario is geldig:**
  - de responder heeft de capability;
  - één taak tegelijk, en niet vertrekken voor de timestamp;
  - het pad start waar de responder staat en eindigt bij het incident;
  - alleen bruikbare wegen, en de kosten tellen op tot de reistijd;
  - klaar = aankomst + `time_required`;
  - elk incident precies één keer behandeld of onbehandeld.
- **Geen kennis van de toekomst:** de incidenten na tijdstip t wegsnijden verandert geen enkele beslissing tot t.
- **Een onbehandeld incident** (een capability die niemand heeft) komt in `unhandled` en verandert de rest van het plan niet.
- **Deterministisch**, en een waarschuwing als het maximum aantal knopen bereikt wordt.

**Mutatietest** (wegwerpscript): 19 bugs bewust ingebouwd, **19/19 opgemerkt**. Eerst werd er één gemist: "onbehandelde incidenten verdwijnen uit het resultaat". De scenario's hebben geen onbehandelde incidenten, dus geen enkele test merkte het. Daarvoor is de test met de onmogelijke capability toegevoegd. De grens `<` in plaats van `<=` bij de deadline werd ook pas opgemerkt na een extra test.

**Bewust niet getest** (dit verandert het resultaat niet):
- snoeien met `<` in plaats van `<=`;
- een andere variabelenvolgorde.

Beide geven dezelfde score, alleen met meer zoekwerk.

**Resultaat:** 113 tests slagen (41 data + 31 wereld + 17 zoeken + 24 allocatie).

---

## 2026-11-09: Allocatie, stap 3b (`revise=True`)

**Code:** er moest niets bijkomen. De 3 lijnen voor `revise=True` zaten al in `simulation.py` (zie 3a). Deze stap is het **onderzoeken en testen** ervan.

**Onderzocht: waarom scoort B slechter dan A in S3 met basistijden (17 tegenover 19)?**
- A en B wijzen exact **dezelfde** responders toe aan dezelfde incidenten. Alleen de volgorde in de keten van R8 verschilt.
  - **A:** R8 doet I5, I8, dan I10, en staat daarna op **N5**.
  - **B:** op t = 1140 neemt B I8 terug en zet I10 ervoor (R8 staat er al, dus responstijd 0). R8 eindigt daardoor op **N4**.
- Op t = 4200 en 4500 verschijnen I16 (High) en I17 (Critical). Vanaf N4 komt R8 te laat (5242 > 5100 en 6315 > 6000). Vanaf N5 zou hij op tijd zijn.
- **Conclusie: kortzichtigheid, geen bug.** B optimaliseert de incidenten die het *nu* kent. Waar een responder na zijn keten eindigt, telt niet mee in de score, terwijl dat voor de toekomst wel uitmaakt. Per event is B nooit slechter (zie de test hieronder), maar over de hele simulatie wel mogelijk.
- **Met ons eigen kostenmodel wint B wel:** S3 11 tegenover 10 op tijd, het I10-geval uit keuze 7. In S1 en S2 doen A en B het even goed.
- **Mogelijke verbetering** (niet gedaan, vermelden in het verslag): de eindpositie van een responder meetellen. Bijvoorbeeld via dekking: hoe goed staan de responders verspreid voor toekomstige incidenten. Dat vraagt een voorspelling van waar incidenten komen, en die data hebben we niet.

**Tests** (10 erbij in `tests/test_allocation.py`, nu 34):
| Test | Wat |
|---|---|
| Een nieuw incident vóór een wachtende taak | Kleine wereld: R is bezet tot 10 en krijgt op t = 0 C1. Op t = 5 verschijnt H naast hem. A zet H achter C1 (aankomst 35, te laat). B zet H ervoor (11) en C1 erna (26, nog op tijd) |
| B is per event nooit slechter dan "de oude taken houden" | In elk scenario en bij elk event: de optie die A zou kiezen vanuit dezelfde toestand ligt in de zoekruimte van B, dus B scoort minstens even goed |
| Een vertrokken taak verandert nooit | De incidenten na t wegsnijden verandert geen enkele taak die al vertrokken is. Een responder onderweg wordt nooit teruggeroepen, en zijn taak hangt niet af van de toekomst |
| Elke toewijzing is geldig, ook met `revise=True` | De bestaande geldigheidstest, nu voor beide instellingen |

**Mutatietest:** 5 bugs in de `revise`-logica, **5/5 opgemerkt**:
- ook vertrokken taken terugnemen;
- teruggenomen taken verliezen;
- dubbele taken;
- een taak die precies *nu* vertrekt als wachtend behandelen;
- `revise` stil uitzetten.

**Resultaat:** 123 tests slagen.

---

## 2026-11-09: Ontwerpkeuzes stap 4: uitvoer, validator, run.py (brainstorm, geen code)

**Het probleem:** het systeem rekent correct, maar levert nog niet op wat de opdracht vraagt.
- `plan.json` (5.1);
- een validator met zelf bedachte controles, getest en met beperkingen (5.1);
- `statistics.txt` met definities en tijdseenheid (5.2);
- `run.py` + `README.md` (8.2).

**Vondst:** `Scenarios/README.md` zegt "*no fixed traffic multipliers are prescribed; define and justify*". Onze verkeersfactoren (keuze 3) zijn dus een verwachte eigen keuze.

### Keuze 10: wat controleert de validator? (strenge versie, aanvaard)
- **Aanleiding:** de student vond het eerste voorstel niet streng genoeg. Bij het nalezen vonden we echte gaten:
  - een bool of NaN als `time`;
  - een string als `path`;
  - een overgeslagen incident dat alleen een waarschuwing gaf;
  - een dubbelzinnige volgorde bij gelijke tijden.
- **Werkwijze:** de validator leest het echte `plan.json` en rekent per responder de tijdlijn zelf opnieuw uit, op basis van pad en wegkosten. Hij hergebruikt niets van de planner, meldt alle fouten met een code, en werkt met een tolerantie van 1e-6.
- **Fouten:**
  - **Structuur:** S1 geen lijst; S2 niet precies de 4 sleutels; S3 een verkeerd type (een bool, NaN, ∞, een negatieve tijd of een leeg pad).
  - **Verwijzingen:** R1 onbekende responder; R2 onbekend incident; R3 een incident meer dan één keer; R4 de capability ontbreekt.
  - **Route:** P1 een onbekende knoop; P2 een onbestaande weg; P3 een geblokkeerde weg (P_B > τ); P4 het pad eindigt niet bij het incident; P5 het pad start niet waar de responder staat.
  - **Tijd:** T1 vertrek voor de timestamp; T2 vertrek voor `time_until_available`; T3 vertrek voor het einde van de vorige taak; T4 een dubbelzinnige volgorde bij gelijke vertrektijden.
  - **Volledigheid:** C1 een incident ontbreekt, terwijl een capabele responder het kan bereiken.
- **Waarschuwingen:**
  - W1 deadline gemist;
  - W2 een incident ontbreekt en niemand kan het behandelen;
  - W3 de route is duurder dan de kortste;
  - W4 nodeloos wachten.
- **Grensgevallen:**
  - C1 is een fout: ons systeem belooft iedereen hulp;
  - W1 blijft een waarschuwing (keuze 4). Anders is elk plan in S2/S3 ongeldig;
  - W3/W4 blijven waarschuwingen: de opdracht vraagt "*suitable*", niet "*shortest*".
- **Beperkingen:**
  - hetzelfde wereldmodel als de planner (P3, W3);
  - de verwachte aankomst, niet de echte;
  - geen controle op optimaliteit;
  - toekomstkennis alleen ten dele (T1).

### Keuze 11: grensgevallen (aanvaard)
- Een weg gebruiken met P(Blocked) > τ is een **fout**. De opdracht zegt "*Blocked — the road cannot be used*", en τ is onze definitie van "blocked".
- Een duurdere route dan de kortste is een **waarschuwing**: geldig, maar suboptimaal.

### Keuze 12: `statistics.txt` (aanvaard)
- **Verplicht:**
  - behandeld = het aantal incidenten in het plan, ook de te late;
  - gebruikte responders = responders met minstens één taak;
  - gemiddelde responstijd = aankomst − timestamp, over de behandelde incidenten, in seconden;
  - % deadlines gehaald = gehaald / *alle* incidenten (onbehandeld telt als gemist).
- **Extra:**
  - deadlines per prioriteit;
  - de onbehandelde en te late incidenten;
  - het resultaat van de validator;
  - de instellingen (τ, `revise`);
  - een korte uitleg van de definities.
- Monte Carlo-cijfers komen pas in stap 5.

### Keuze 13: `run.py` (aanvaard)
- `python run.py [scenariomap]`. Zonder argument draait het Scenario1.
- Opties: `--out DIR` (standaard de huidige map), `--no-revise`, `--tau`.
- Waarschuwingen worden afgedrukt.
- Exitcode ≠ 0 bij kapotte data of een ongeldig plan.
- Alleen de standaardbibliotheek.

### Keuze 14: `plan.json` (aanvaard)
- Precies de 4 sleutels uit het voorbeeld. Een automatische checker kan struikelen over extra velden.
- `time` wordt niet afgerond (fractionele seconden zijn toegelaten).
- Gesorteerd op vertrektijd, dan op responder.
- Onbehandelde incidenten staan niet in het plan, wel in de statistieken.

**Opsplitsing:**
- **4a:** `plan.json` + validator, met tests.
- **4b:** statistieken + `run.py` + `README.md`, met tests. Dan wordt ook `main.py` verwijderd.

---

## 2026-11-09: Stap 4a: `plan.json` + validator (`emergency/plan/`)

**Wat:**
- **`plan_json.py`** (ongeveer 20 lijnen): `plan_entries` en `write_plan`. Precies de 4 sleutels, en `time` = het vertrek, niet afgerond.
- **`validator.py`** (ongeveer 190 lijnen, waarvan ongeveer 30 de docstring met alle codes):
  - `validate_plan(data, scenario, world)` en `validate_plan_text(text, ...)` geven een `ValidationReport` (fouten en waarschuwingen, elk met een code).

**Keuzes tijdens het bouwen:**
| Keuze | Waarom |
|---|---|
| De tijdlijn per responder wordt zelf opnieuw berekend (sorteren op vertrek, dan locatie en vrije tijd volgen), uit pad en wegkosten | Onafhankelijk van de planner, zodat een fout in de planner niet stil herhaald wordt |
| Na een niet-berijdbare route (P1/P2/P3) worden de latere tijdscontroles van die responder overgeslagen | De aankomst is dan onbekend. Anders komen er vervolgfouten die niets zeggen |
| **W4 precies gedefinieerd:** vertrek is later dan "vrij" **en** valt niet samen met een event (een timestamp ≥ die van het incident) | Bij `revise=True` kan een taak legitiem pas op een later event vertrekken. Een naïeve "vertrek > vrij" zou daar valse waarschuwingen geven |
| **C1 kijkt naar bereikbaarheid vanaf de startlocatie** | Dat is exact. Een latere locatie van een responder is zelf bereikbaar vanaf zijn start, dus wat vanaf de start onbereikbaar is, blijft overal onbereikbaar |
| **W3 gebruikt UCS uit `emergency/search`** | Dat is geen plannercode en het is apart getest. Het blijft een waarschuwing |

**Gecontroleerd:**
- Alle plannen (3 scenario's × A/B) zijn geldig.
- De enige waarschuwingen zijn W1, precies één per te laat incident. Er zijn geen valse W3/W4.

**Tests** (`tests/test_plan.py`, 39 tests):
- het formaat van `plan.json`;
- alle gegenereerde plannen zijn geldig;
- **25 beschadigingen** van een geldig S1-plan, elk met de **exacte verzameling** foutcodes die verwacht wordt. Bijvoorbeeld:
  - een dubbel incident geeft R3 + P5 + T4, want de kopie start waar het origineel eindigde, en op hetzelfde moment;
  - een weggelaten of misvormd item geeft ook C1, want het incident ontbreekt dan.
- de volgorde in het bestand maakt niet uit;
- ongeldige JSON;
- de vier waarschuwingen houden het plan geldig.

**Mutatietest:** 19 bugs in de validator, **19/19 opgemerkt**. Eerst werd er één gemist: "taken in bestandsvolgorde in plaats van tijdsvolgorde". Ons eigen plan staat al op tijd gesorteerd, dus geen test zag het verschil. Daarvoor is de test met een omgekeerd plan toegevoegd.

**Resultaat:** 162 tests slagen.

---

## 2026-11-09: Stap 4b: `statistics.txt`, `run.py`, `README.md`

**Wat:**
- **`emergency/plan/statistics.py`** (ongeveer 100 lijnen):
  - `compute_statistics(scenario, assignments)` geeft een `Statistics` met de 4 verplichte cijfers, deadlines per prioriteit, de te late incidenten en de onbehandelde incidenten;
  - `format_statistics(...)` maakt de tekst. Bovenaan staat precies het blok uit het voorbeeld van de opdracht (5.2), daaronder de extra's van keuze 12 en de definities.
- **`run.py`** (ongeveer 70 lijnen): `python run.py [SCENARIO] [--out DIR] [--no-revise] [--tau TAU]`.
  - Laadt het scenario, bouwt het wereldmodel, plant, schrijft `plan.json`, **leest het terug van schijf en valideert het**, en schrijft dan `statistics.txt`.
  - Exitcode 0 = geldig plan, 1 = ongeldig plan (`statistics.txt` wordt toch geschreven, met de fouten erin), 2 = kapotte data of foute argumenten.
- **`README.md`**: installatie, gebruik, uitvoer, exitcodes, structuur, tests.
- **`main.py`** (het PyCharm-voorbeeld) is verwijderd.

**Keuzes tijdens het bouwen:**
| Keuze | Waarom |
|---|---|
| De statistieken komen uit de toewijzingen van de planner; de validator controleert ze onafhankelijk | De W1-test van 4a bewijst al dat de validator precies dezelfde te late incidenten vindt |
| Onbehandeld = incidenten van het scenario die niet in het plan staan (niet de lijst van de planner) | Robuuster: zo telt alles wat in het plan ontbreekt, wat de oorzaak ook is |
| W1 staat niet nog eens bij de validatie-waarschuwingen | Ze staan al in de lijst "Late incidents"; anders staat alles dubbel |
| Een kale naam (`Scenario2`) betekent altijd `Scenarios/Scenario2` | **Gevonden bij het testen:** een oude uitvoermap `Scenario2` in de huidige map won eerst van de echte scenariomap, met een verwarrende foutmelding. Een pad (`Scenarios/Scenario2`, `./mijnmap`) werkt nog altijd |
| `--tau` moet tussen 0 en 1 liggen | Een kans; buiten [0, 1] betekent het niets |

**Gecontroleerd met de hand:**
- S1: 7 behandeld, 4 responders, 107,4 s, 71,4% (5/7). I6 en I7 te laat, zoals in 3a.
- S2: 12 behandeld, 8 responders, 39,1 s, 58,3% (7/12).
- S3: 20 behandeld, 8 responders, 1326,7 s, 55,0% (11/20); met `--no-revise` 50,0% (10/20).
  - De gemiddelde responstijd lijkt enorm, maar S3 werkt op een andere tijdschaal: deadlines tot 7500 s, I8 (timestamp 360) heeft bv. een deadline van 3000.
- `--tau 0` op S2: bijna elke weg is dan "geblokkeerd", 11 incidenten onbehandeld, 8,3%. Het plan is geldig (alleen W2), dus exitcode 0. Correct: niemand kan die incidenten bereiken.
- Een onbestaand scenario geeft exitcode 2; `--tau 2` geeft een gebruiksfout.
- `run.py` werkt ook vanuit een andere map.

**Tests:** zie de volgende sectie.

---

## 2026-11-09: Testsuite voor stap 4b (`tests/test_run.py`)

**Aanpak:**
- De statistieken worden getest op **met de hand gemaakte toewijzingen** voor de incidenten van S1, niet op de uitvoer van de planner. Zo test elke test precies één definitie van keuze 12, los van de planner.
- `run.py` wordt via `main([...])` opgeroepen, met de uitvoer in een tijdelijke map.

**Tests** (19):
- **Statistieken:**
  - een geval met de hand nagerekend: responstijd vanaf de timestamp (I5 komt pas op 50 binnen), I2 komt exact op de deadline aan en telt als gehaald;
  - onbehandeld telt als gemist (gedeeld door **alle** incidenten), maar telt niet mee in de responstijd en staat niet bij "te laat";
  - de grens van de deadline (60 gehaald, 60,001 niet);
  - deadlines per prioriteit, alleen voor prioriteiten die voorkomen;
  - niets behandeld: geen deling door nul, "n/a";
  - het echte S1-plan: 7 / 4 / 107,37 s / 5 op tijd, I6 en I7 te laat.
- **Tekst:**
  - de eerste 5 lijnen zijn letterlijk het blok uit het voorbeeld van de opdracht;
  - fouten van de validator staan erin, W1 niet dubbel.
- **`run.py`:**
  - schrijft een geldig plan + statistieken, standaard Scenario1;
  - de opties `--no-revise`, `--tau` en `--out` (de map wordt aangemaakt);
  - een kale naam wint van een lokale map met dezelfde naam (de fout uit 4b);
  - een pad naar een scenariomap werkt;
  - een onbestaand scenario geeft exitcode 2 en schrijft niets;
  - een foute `--tau` geeft een gebruiksfout;
  - een ongeldig plan geeft exitcode 1 (de planner wordt vervangen door een die één incident laat vallen), en `statistics.txt` bevat dan "INVALID" en C1.

**Mutatietest:** 21 bugs ingebouwd in `statistics.py` en `run.py`; 20 opgemerkt. De ene "gemiste" is een **equivalente mutant**: hij herschrijft de voorwaarde van de te late lijst zodat ze logisch hetzelfde is. Geen test kan dat opmerken. Echte score: **20/20**.

**Resultaat:** 181 tests slagen.

---

## 2026-11-11: Ontwerpkeuzes stap 5: Monte Carlo-evaluatie (brainstorm, geen code)

**Het probleem:** het percentage "op tijd" in `statistics.txt` is een **voorspelling van ons eigen model**, geen meting. Twee dingen worden niet getest:
1. **Blokkades:** de kost van een bruikbare weg is de verwachte reistijd *gegeven dat de weg niet geblokkeerd is*. Een weg met P_B = 0,45 telt als gewoon rijdbaar.
2. **Spreiding:** "op tijd" = verwachte aankomst ≤ deadline. Bij een kleine marge (I6 in S1: 140,7 tegenover 140) is het in werkelijkheid ongeveer een muntworp.

**Wat Monte Carlo níét kan:** bewijzen dat de kansen in de bestanden kloppen; er is geen grondwaarheid. Het meet wel hoe goed de **beslisregels** (verwachte waarde + τ, revise) werken als het model klopt, en hoe robuust het plan is als het model niet klopt.

### Keuze 15: waaruit trekken we de "echte" wereld? (A, aanvaard)
- Uit onze eigen posterior, per gerichte weg onafhankelijk: status uit P(Status | weer, rapporten), verkeer uit de gefilterde HMM-verdeling (één keer per steekproef, daarna statisch, zoals keuze 3).
- Onafhankelijk mag: volgens `Scenarios/README.md` is het weer lokaal per weg.
- **Beperking:** N1→N2 en N2→N1 worden onafhankelijk getrokken; in werkelijkheid hangen ze waarschijnlijk samen.
- Alternatief B (een ander waarheidsmodel) is gevoeligheidsanalyse: keuze 18.

### Keuze 16: wat als een route geblokkeerd blijkt? (B, aanvaard)
- **B, omrijden:** de responder ontdekt een blokkade pas aan het begin van die weg en zoekt daar met UCS een nieuwe route, in het verwachte wereldmodel zonder de blokkades die hij al kent. Geen route meer: het incident mislukt en hij blijft staan waar hij is.
- Verworpen: A (taak mislukt meteen) is te streng en meet alleen Π(1 − P_B); C (opnieuw toewijzen tijdens de simulatie) is te veel werk voor de resterende tijd.
- **Uitvoering:** vertrek = max(geplande vertrektijd, echt vrij). Nooit vroeger dan gepland, anders vertrekt hij voor het incident bekend is. Vertraging schuift door in de keten. Staat hij niet aan het begin van zijn volgende pad, dan zoekt hij een route vanaf zijn huidige plek.

### Keuze 17: reistijd van een weg in een steekproef (aanvaard)
- Open: `t × verkeersfactor`; Congested: `t × 1,5 × verkeersfactor`; Blocked: onbruikbaar.
- Dezelfde factoren als het model, zodat we het effect van spreiding en blokkades meten, niet van andere aannames.

### Keuze 18: cijfers en vergelijkingen (aanvaard)
- Per steekproef: % deadlines gehaald (over alle incidenten), gemiddelde responstijd, aantal niet bereikte incidenten. Samengevat: gemiddelde met 95%-betrouwbaarheidsinterval, en **P(op tijd) per incident**.
- N = 1000, vaste seed. **Common random numbers:** elke variant wordt op dezelfde getrokken werelden uitgevoerd.
- Vergelijkingen: (1) beslisparameters (τ ∈ {0,3; 0,5; 0,7; 0,9}, revise A/B) onder dezelfde waarheid; (2) een verkeerd model (stationaire verkeersverdeling, "Storm" voor wegen zonder rapporten) met hetzelfde plan.

### Keuze 19: waar komt het? (aanvaard)
- `emergency/evaluation/montecarlo.py`.
- `run.py --samples N` (standaard 1000, 0 = uit) voegt een sectie "Monte Carlo" toe aan `statistics.txt`, onder het verplichte blok.
- Gevoeligheidsanalyse in een apart script `evaluate.py`.

**Tijdsplanning (deadline 12/11 23:59):** 5a = trekken + uitvoeren + cijfers + sectie in `statistics.txt`; 5b = `evaluate.py`; daarna het verslag. **Laten vallen:** kostenmodel fijnregelen en optie 4/5. Die komen in het verslag als voorgestelde verbeteringen, met hoe we ze met Monte Carlo zouden beoordelen.

---

## 2026-11-11: Stap 5a: Monte Carlo (`emergency/evaluation/`)

**Wat:**
- **`montecarlo.py`** (ongeveer 160 lijnen, waarvan ongeveer 20 docstring):
  - `sample_worlds(truth, n, seed)`: N werelden; per gerichte weg een status en een verkeersniveau uit de verdelingen van het `truth`-wereldmodel. De werelden worden één keer getrokken en dan voor elk plan hergebruikt (common random numbers).
  - `execute(scenario, plan, world, sample)`: voert het vaste plan uit volgens keuze 16 en geeft de echte aankomsttijd per bereikt incident.
  - `evaluate(...)` geeft een `MonteCarloResult`: % gehaald per wereld, responstijd per wereld, aantal niet bereikte incidenten per wereld, P(op tijd) per incident. `mean_ci` geeft het gemiddelde en de halve breedte van het 95%-interval (normale benadering).
  - `format_monte_carlo(...)`: de sectie voor `statistics.txt`.
- **`run.py`**: `--samples N` (standaard 1000, 0 = uit) en `--seed S` (standaard 0).
- **README** bijgewerkt.

**Keuzes tijdens het bouwen:**
| Keuze | Waarom |
|---|---|
| Omrijden gebruikt UCS uit `emergency/search` op een kleine wrapper `_KnownWorld` (het verwachte wereldmodel zonder de gekende blokkades) | Geen wijziging aan de geteste zoekcode nodig; UCS heeft alleen `graph` en `neighbors` nodig |
| De `truth` voor het trekken is een apart wereldmodel | Zo kan 5b een ander waarheidsmodel (stationair verkeer, Storm) gebruiken met hetzelfde plan |
| Een responder onthoudt de blokkades die hij tegenkwam, ook voor zijn volgende taken | Realistisch, en het kost niets extra |
| Het rijden stopt altijd | Elke stap rijdt een weg verder of voegt een nieuwe gekende blokkade toe; beide zijn eindig |

**Controle van de uitvoering:** in een "wereld" zonder blokkades en met precies de verwachte reistijden geeft `execute` voor alle 3 scenario's × A/B **exact** de aankomsttijden van de planner (verschil ≤ 1e-12). Een andere seed (7) geeft voor S1 49,9% ± 1,4 tegenover 50,2% ± 1,4.

**Resultaten** (1000 werelden, seed 0, `revise` = B tenzij vermeld):
| | voorspeld (verwachte tijden) | Monte Carlo | niet bereikt per wereld | responstijd voorspeld → MC |
|---|---|---|---|---|
| S1 | 71,4% | 50,2% ± 1,4 | 0,88 | 107,4 → 109,5 s |
| S2 | 58,3% | 54,6% ± 1,0 | 0,10 | 39,1 → 41,7 s |
| S3 (A) | 50,0% | 39,5% ± 0,6 | 3,49 | 1430,5 → 1573,4 s |
| S3 (B) | 55,0% | 42,7% ± 0,6 | 3,40 | 1326,7 → 1497,1 s |

**Wat leren we hieruit:**
- **Het voorspelde percentage is te optimistisch**, in S1 met ruim 20 procentpunten. Dat bevestigt de vrees uit 3a: het eigen cijfer is zelfreferentieel.
- **De grootste oorzaak zijn blokkades**, niet de spreiding van de reistijd. In S1 wordt I3 in 297 van de 1000 werelden niet bereikt: zijn route is maar met kans 0,65 vrij (`route_reliability`), en S1 heeft amper omwegen. Het kostenmodel (reistijd *gegeven niet geblokkeerd*) negeert dat risico helemaal.
- **Waar komt die blokkadekans vandaan?** De meeste wegen hebben geen rapporten en krijgen P(Blocked) = 0,135, door te marginaliseren over het weer (keuze 1). Die aanname bepaalt de Monte Carlo-cijfers dus sterk. 5b test ze met de "Storm"-variant.
- **Het voordeel van B in S3 blijft overeind:** +3,2 procentpunten, ver buiten de intervallen. Dat is nu een *gemeten* voordeel, niet alleen een voorspeld.
- **Opgelet bij de responstijd in Monte Carlo:** die is het gemiddelde over de *bereikte* incidenten. Als moeilijke incidenten mislukken, vallen ze weg; het cijfer is dan te gunstig. Daarom staat "Incidents not reached" ernaast.
- **Gevolg voor het verslag:** dit is precies het argument voor optie 4 (risicotoeslag voor P_B). We kunnen het nu meten in plaats van beweren, maar we bouwen het niet meer (tijd).

**Tests:** zie de volgende sectie. Nog niet gedaan: 5b (`evaluate.py`).

---

## 2026-11-11: Testsuite voor stap 5a (`tests/test_montecarlo.py`)

**Aanpak:**
- **Trekken** wordt getest tegen de verdelingen waaruit getrokken wordt: met zekere beliefs (exacte reistijd) en statistisch op S1 (4000 werelden, afwijking < 4 standaardfouten).
- **Uitvoeren** wordt getest op een kleine stad (A, B, C, G) waarvan de echte reistijden per test met de hand gekozen worden. Zo is elke verwachte aankomsttijd op papier na te rekenen.

**Tests** (24):
- **Trekken:**
  - de reistijd per combinatie status × verkeer (4 gevallen) en een zekere blokkade;
  - de frequenties volgen de beliefs: P(Blocked) voor een weg met en zonder rapporten, en de volledige verdeling van de vertragingsfactor;
  - reproduceerbaar met dezelfde seed, anders met een andere.
- **Uitvoeren:**
  - het geplande pad met de echte tijden;
  - nooit vroeger vertrekken dan gepland;
  - vertraging schuift door naar de volgende taak;
  - omrijden pas aan het begin van de geblokkeerde weg;
  - de goedkoopste omweg *volgens het verwachte model*, en geen weg die het model onbruikbaar vindt (P_B > τ), ook al is die in werkelijkheid open;
  - twee blokkades na elkaar: het incident mislukt, de responder blijft staan en rijdt van daar naar zijn volgende taak;
  - in de verwachte wereld exact de aankomsttijden van de planner (3 scenario's × A/B).
- **Samenvatten:**
  - `evaluate` met de hand: 3 werelden (precies op de deadline, te laat, niet bereikt);
  - het betrouwbaarheidsinterval;
  - de tekst;
  - `run.py --samples`: de sectie staat er alleen als erom gevraagd wordt, en is reproduceerbaar.

**Fouten in de tests zelf (door de LLM, gevonden doordat de tests faalden):**
- Factor 1,5 als "High verkeer" geteld, terwijl Congested + Low ook 1,5 geeft. De test vergelijkt nu de volledige verdeling van de factor.
- De hulpfunctie voor een getrokken wereld kende de extra wegen van één test niet.

**Mutatietest:** 24 bugs in `montecarlo.py`. Eerst werden er 21 opgemerkt:
- **gemist:** deadline `<` in plaats van `<=` → de test met de hand laat nu één wereld precies op de deadline aankomen;
- **gemist:** omrijden zonder verwachte kosten en zonder τ → nieuwe test met twee omwegen en een "onbruikbare" weg;
- **equivalent:** de begintijd `available_from` negeren. In een geldig plan is de vertrektijd altijd ≥ `available_from` (validatorregel T2), dus `max(vertrek, vrij)` verandert niet.
- Twee mutanten laten het omrijden eeuwig lussen; de tijdslimiet vangt ze.
- Eindscore **23/24**, de overblijvende is equivalent.

**Resultaat:** 205 tests slagen.

---

## 2026-11-11: Stap 5b: gevoeligheidsanalyse (`evaluate.py`)

**Wat:** `evaluate.py` (ongeveer 110 lijnen, waarvan ongeveer 15 docstring) maakt per scenario één tabel. `python evaluate.py [SCENARIO ...] [--samples N] [--seed S] [--out FILE]`.
- **Beslisvarianten:** τ ∈ {0,3; 0,5; 0,7; 0,9} en zonder revise. Elk plan wordt in **dezelfde** getrokken werelden uitgevoerd als het basisplan. De kolom "vs base" is daarom een **gepaard verschil** per wereld, met een eigen 95%-interval. Dat is veel smaller dan de intervallen van de twee gemiddelden apart.
- **Waarheidsvarianten:** het basisplan in werelden uit een ander model voor de wegen *zonder data*: verkeer uit de stationaire verdeling van de HMM (π = π·T, met iteratie) in plaats van `initial`, of het weer "Storm" in plaats van de weersprior.
- Duurt ongeveer 2 s voor de 3 scenario's.

**Resultaten** (1000 werelden, seed 0, % deadlines gehaald):
| variant | S1 | S2 | S3 |
|---|---|---|---|
| basis (τ 0,5, revise), voorspeld | 71,4 | 58,3 | 55,0 |
| basis, Monte Carlo | 50,2 ± 1,4 | 54,6 ± 1,0 | 42,7 ± 0,6 |
| τ 0,3 (vs basis) | +0,0 | +0,0 | +0,0 |
| τ 0,7 en τ 0,9 (vs basis) | **+3,9 ± 0,8** | +0,0 | **−3,1 ± 0,2** |
| zonder revise (vs basis) | +0,0 | +0,0 | **−3,2 ± 0,2** |
| waarheid: stationair verkeer | 50,2 ± 1,4 | 45,5 ± 1,0 | 40,0 ± 0,6 |
| waarheid: Storm | **20,6 ± 0,8** | **36,9 ± 0,8** | **17,0 ± 0,5** |

**Controles en verklaringen:**
- **Waarom zijn veel τ-rijen gelijk?** P(Blocked) neemt maar een paar waarden aan: ≈0, 0,135 (alle wegen zonder rapporten), 0,527, 0,83 en 0,998. τ verandert het plan alleen als het over zo'n waarde springt. τ 0,3 ≡ τ 0,5, en τ 0,7 ≡ τ 0,9 in S1/S3. In S2 maakt τ 0,9 de wegen met 0,83 bruikbaar, maar het plan gebruikt ze niet.
- **Stationair verkeer verandert niets in S1:** daar hebben alle 14 wegen observaties, dus de variant raakt geen enkele weg. In S2 hebben maar 3 van de 30 wegen observaties: −9,1 procentpunten.
- **De stationaire verdeling** is in S1 en S3 Low 0,354 / Medium 0,386 / High 0,26, tegenover `initial` 0,6 / 0,3 / 0,1. In S2 (een andere HMM) is ze 0,288 / 0,423 / 0,288, tegenover 0,5 / 0,35 / 0,15. Ze is dus overal veel pessimistischer, zoals al vermoed in keuze 3. *(Verbeterd bij de tests van 5b: eerst stond hier één verdeling voor alle scenario's, maar elk scenario heeft een eigen HMM.)*

**Wat leren we hieruit (voor het verslag):**
1. **Er is geen beste τ.** In S1 helpt een hogere τ (+3,9), in S3 schaadt hij (−3,1). In S1 gebruikt τ 0,7 voor I2 de directe weg N1→N2 (P_B 0,527). Als die geblokkeerd is, ziet de responder dat al bij zijn vertrek in N1 en rijdt hij **zonder verlies** om via H1. Een riskante weg met een goedkope uitwijkmogelijkheid is dus een goede gok. Een drempel op P_B ziet dat verschil niet. **Voorgestelde verbetering:** een kost die de verwachte omrijtijd bij een blokkade meerekent (een verwachte kost "met herstel"), met optie 4 (risicotoeslag) als eenvoudige versie. Beoordelen met precies deze tabel.
   - **Opgelet:** dat resultaat hangt af van onze aanname dat een blokkade pas aan het begin van de weg ontdekt wordt (keuze 16).
2. **Revise helpt gemeten in S3** (+3,2 ± 0,2), en maakt in S1/S2 geen verschil (de plannen zijn daar gelijk, zie 3b).
3. **De grootste onzekerheid is de weersaanname voor wegen zonder rapporten (keuze 1).** Is het daar Storm, dan zakt S3 van 42,7% naar 17,0%, en worden er 12,2 incidenten per wereld niet bereikt. Geen enkele beslisparameter heeft zo'n groot effect. **Voorgestelde verbetering:** optie 5 (het weer afleiden uit de rapporten van naburige wegen), te beoordelen met de waarheidsvarianten.
4. **De responstijd daalt bij Storm in S1 (109,5 → 107,0 s).** Dat is geen verbetering: moeilijke incidenten mislukken en vallen weg uit het gemiddelde. Dat is precies de vertekening die in 5a al vermeld werd.

**Tests:** zie de volgende sectie.

---

## 2026-11-11: Testsuite voor stap 5b (`tests/test_evaluate.py`)

**Kleine wijziging in de code:** `truth_variant` weigert nu een onbekende variant (`ValueError`). Eerst gaf een tikfout stil de gewone wereld terug.

**Tests** (15):
- **Stationaire verdeling:**
  - met de hand: 2 toestanden, T = [[0,9; 0,1]; [0,5; 0,5]] geeft (5/6, 1/6);
  - voor alle 3 scenario's een vast punt (π·T = π, som 1);
  - de waarden van S1.
- **Waarheidsvarianten, weg per weg:** alleen de wegen zonder observaties krijgen π, alleen de wegen zonder rapporten krijgen de Storm-verdeling; de rest blijft onveranderd. Een onbekende variant wordt geweigerd.
- **`analyse`:**
  - de rijen in de juiste volgorde, de juiste voorspelde percentages;
  - **common random numbers:** in S2 verandert geen enkele beslisvariant het plan, dus elke rij moet *wereld per wereld* gelijk zijn aan de basis;
  - in S3 veranderen τ 0,7 en "zonder revise" het plan echt (voorspeld 50% tegenover 55%);
  - reproduceerbaar.
- **Tabel:** een gepaard verschil met de hand. De variant is per wereld precies 10 punten beter: +10,0 ± 0,0, terwijl het gemiddelde alleen een interval van ±56,6 heeft. Basis- en waarheidsrijen tonen geen verschil.
- **Commandolijn:** `--out` schrijft precies wat afgedrukt wordt; een selectie van scenario's; `--samples 1` is een gebruiksfout.

**Fouten in de tests zelf (door de LLM):**
- Verwachte waarden van de stationaire verdeling van S1 gebruikt voor S2. Elk scenario heeft een eigen HMM. Daardoor bleek ook een zin in "Stap 5b" fout; die is verbeterd.
- Een verkeerde kolomindex, omdat "tau 0.7" uit twee woorden bestaat.

**Mutatietest:** 15 bugs in `evaluate.py`. Eerst 13 opgemerkt. Gemist: "τ-variant genegeerd" en "revise-variant genegeerd". In S2 verandert geen enkele variant het plan, dus geen test zag het verschil. De nieuwe test op S3 vangt ze: **15/15**.

**Resultaat:** 220 tests slagen.

---

## 2026-11-11: Verslag (`report/report.tex`)

**Eerste versie** (Typst): volledig, maar volgens de student **te technisch** (formules, foutcodes, veel cijfers). Weggegooid.

**Tweede versie** (LaTeX, de student compileert zelf op Overleaf): eenvoudig en vlot leesbaar, in het Engels zoals de opdracht. Titelpagina + 3 inhoudspagina's + 1 promptpagina.
- *What the system does / How the system works:* de vier AI-onderdelen in gewone taal, en de belangrijkste aannames.
- *How we built it together with the LLM:* de werkwijze (brainstorm, max. ~200 lijnen, tests apart, logboek, de student commit), de momenten waarop de student bijstuurde (A\* of UCS, herzien, strengere validator, lage rate) en de fouten van de LLM.
- *How we checked that it works:* tests met handberekeningen, vergelijken met een trage methode, mutatietests, de validator, Monte Carlo, en een tabel met de resultaten.
- *What we learned and what I would improve:* waarom het voorspelde percentage te hoog is, verrassingen, beperkingen, drie verbeteringen.
- *Prompts P1–P7:* exact geciteerd, met vertaling.

Het experiment met basistijden en de vergelijking met medestudenten staan er **niet** in (niet reproduceerbaar met de repo).

**Rechtgezet na een vraag van de student:** de zin "Scenario 2: 11 instead of 7 out of 12" las alsof ons systeem 11/12 haalt. Ons plan haalt altijd 7/12. 11/12 is de *voorspelling* van hetzelfde systeem als het opnieuw plant zonder verkeersfactor (opnieuw nagerekend: S1 6/7, S2 11/12, S3 13/20, analyse "Waar gaan de deadlines verloren?"). De zin zegt dat nu expliciet.

**Nog te doen door de student:** naam en studentennummer invullen (`NAME STUDENT`), op Overleaf compileren en nakijken dat de inhoud op 3 pagina's past, indienen als `report.pdf`, en beide assistenten uitnodigen op de repo.

---

## 2026-11-11: Finale controle (`FINALE_CONTROLE.md`)

**Aanleiding:** de student vroeg één grote, zo kritisch mogelijke controle van alles, met elke twijfel genoteerd, om daarna samen punt per punt te beslissen.

**Aanpak:** alle code opnieuw nagelezen, `run.py` gedraaid op zelfgemaakte randgevallen (kopieën van de scenario's in de scratchpad), een stresstest met 40 gelijktijdige incidenten, de repo-inhoud (`git ls-files`) en de gecompileerde PDF nagekeken. Er is nog **niets aangepast**.

**Belangrijkste vondsten:**
- **Echte fouten:** `run.py` crasht bij een scenario zonder incidenten (deling door nul in Monte Carlo); `statistics.txt` neemt de spatie vóór de dubbele punt over uit een opmaakartefact van de PDF; `Busy` zonder wachttijd wordt stil 0.
- **Repo/verslag:** de PDF in de repo is verouderd, de tex mist de naam, een verkeerde zin over τ ("more likely blocked than open"), en verouderde `plan.json`/`statistics.txt` in de hoofdmap. De scripts achter de mutatietests en de A\*-meting staan niet in de repo.
- **Ontwerp:** een te laat Critical-incident weegt niet meer dan een Low (stresstest: aankomst 10592 s bij deadline 1550); geen constraint propagation; de knoopgrens geeft geen garantie bij grote problemen.

Alles staat met bewijs en opties in `FINALE_CONTROLE.md`. De beslissingen volgen.

---

## 2026-11-12: Fixes A1–A4 uit de finale controle

| # | Wat | Gekozen | Waarom |
|---|---|---|---|
| A1 | `run.py` crashte zonder incidenten (deling door nul in Monte Carlo) | Geen percentage meer per wereld als er geen incidenten zijn; de tekst toont "n/a", zoals `statistics.txt` al deed. Het aantal werelden in de kop komt nu uit `not_reached` | Zonder incidenten bestaat er geen percentage; "n/a" is eerlijker dan 0% of 100% |
| A2 | `System statistics :` met een spatie vóór de dubbele punt, overgenomen uit een opmaakartefact van de PDF | `System statistics:`, `Average response time: …`, `Deadlines met: …`, ook in de Monte Carlo-sectie | Het JSON-voorbeeld op dezelfde pagina toont hetzelfde artefact (`" responder_id "`), dus de spatie is niet bedoeld |
| A3 | `Busy` zonder `time_until_available` werd stil 0 | Een waarschuwing; de waarde blijft 0 | Zelfde aanpak als "Available met een wachttijd": vreemde maar bruikbare data → waarschuwing, geen fout |
| A4 | Een tweede report van dezelfde bron op één weg telde stil als onafhankelijk bewijs | Een waarschuwing; het report telt nog mee | Of het een nieuwe waarneming is of een kopie, kunnen we niet weten; de gebruiker moet het wel zien |

**Tests:** 3 nieuwe (`test_data.py`: A3, A4; `test_montecarlo.py`: A1, met `evaluate`, de tekst en `run.py` op een scenario zonder incidenten); de verwachte tekst in 7 bestaande tests aangepast aan A2. De bestaande test "geen waarschuwingen in de 3 scenario's" bewijst dat A3/A4 daar geen valse meldingen geven. **223 tests slagen.**

**Resultaten:** `results/Scenario*/statistics.txt` opnieuw gegenereerd. Alleen de opmaak veranderde (A2), geen enkel cijfer; `results/evaluation.txt` is identiek.

---

## 2026-11-12: Nieuwe versie van het verslag nagekeken (`report/report.tex`)

De student zette de tex van Overleaf (met naam en studentennummer) terug in de repo. Elke bewering nagekeken tegen de code, het logboek en `results/`. Gevonden en verbeterd:

| Wat | Waarom fout | Nu |
|---|---|---|
| "11 instead of 7 out of 12" | De Overleaf-versie was van vóór de rechtzetting van 11/11; de zin las alsof ons plan 11/12 haalt | De uitleg dat het alleen de *voorspelling* is zonder verkeersfactor, en dat ons plan 7/12 blijft |
| "a road that is more likely blocked than open is not used" (2×) | De regel is P(Blocked) > 0,5, niet P(Blocked) > P(Open) (= B3 uit de finale controle) | "more than a 50% chance of being blocked" |
| "our travel time assumes a road is open" | De kost rekent ook met Congested; ze veronderstelt alleen "niet geblokkeerd" | "assumes a road is not blocked" |
| "220 automatic tests" | Na de fixes A1–A4 zijn het er 223 | 223 |

Verder in orde: alle cijfers in de tabel en de tekst (71,4/58,3/55,0; 50,2/54,6/42,7; +3 punten revise; 17% bij Storm; 141 mutaties, 12 eerst gemist, 2 equivalent; 25 beschadigde plannen), en de 7 prompts zijn letterlijk. Niet toegevoegd: een zin over C1 (te laat Critical-incident), want daarover is nog niet beslist.

---

## 2026-11-12: C1 in het verslag, C2–C5 voorbereid voor de verdediging

**C1 (een te laat Critical-incident weegt niet meer dan een Low):** gekozen voor optie (a), dus **geen** codewijziging. Een andere doelfunctie op de dag van de deadline zou alle cijfers, tests en het verslag veranderen. In `report.tex` staat het nu:
- bij *Limitations*: de beperking, met de vermelding dat het in de drie scenario's niet gezien is, maar wel in een stresstest met 40 gelijktijdige incidenten;
- bij de verbeteringen (punt 4): de responstijd per prioriteit meetellen.

**C2–C5:** uitgeschreven in `VERDEDIGING.md`. Per punt: de vraag die de prof kan stellen, het kernantwoord, de plaats in de code, de eerlijke zwakte, en hoe je het verbetert en beoordeelt. Twee inzichten die bij het voorbereiden boven kwamen:
- **C2:** forward checking zou bij ons nooit iets snoeien. Elk incident heeft altijd de waarde "onbehandeld", en de deadline is een doel, geen harde constraint, dus een domein wordt nooit leeg. Het snoeien gebeurt met de grens van branch-and-bound.
- **C3:** door de waardenvolgorde (vroegste aankomst eerst) is de eerste complete oplossing van de zoektocht een gulzige invoeg-oplossing. Het resultaat bij de knoopgrens is dus nooit slechter dan gulzig, want een oplossing vervangt de beste alleen als ze strikt beter is.

## 2026-11-19: Voorbereiding vragen verdediging (geen code)

**Aanleiding:** studenten die gisteren hun verdediging hadden, kregen vragen over het zoekalgoritme (en de A\*-heuristiek), de HMM, Bayes, het Bayesiaans netwerk, begrippen uit hun eigen verslag, de ground truth, en wat je doet als een blokkade zeker gekend is.

**Gemaakt:** `VERDEDIGING_VRAGEN.md`, in drie delen:
- de 7 vragen met het antwoord voor ons project, met getallen uit S1 (Bayes N1→N2 met de hand: 0,014 / 0,459 / 0,527; HMM H1→N1 stap voor stap: eind 0,87 / 0,12 / 0,01);
- theorievragen bij begrippen uit ons verslag en onze code (branch-and-bound, Bellman–Ford, mutation testing, Monte Carlo, least commitment, Yen, Chebyshev);
- de pipeline van `run.py` en een tabel met elke ontwerpkeuze en haar reden.

**Inzichten:**
- **Ground truth:** die bestaat niet in de data; de echte status is de verborgen variabele. Monte Carlo trekt de "waarheid" uit onze eigen posterior, dus het test de beslisregels en niet de kansen.
- **Zekere blokkade:** in de Monte Carlo-uitvoering herplant de responder al met UCS rond de blokkade, maar die kennis is per responder (`known`) en er wordt niet opnieuw gealloceerd. Dat zijn de eerlijke zwaktes.

---

## Open punten / volgende stappen
- [x] Tests voor het wereldmodel (met de hand nagerekende gevallen).
- [x] Stap 2: UCS één-naar-allen per bron (keuze B).
- [x] Tests voor het zoeken (17 tests, mutaties 9/9 opgemerkt).
- [x] Brainstorm stap 3 (keuzes 6–9).
- [x] Stap 3a: CSP met ketens + event-loop, `revise=False`.
- [x] Tests voor 3a (24 tests, mutaties 19/19 opgemerkt).
- [x] Stap 3b: `revise=True` getest. B is per event nooit slechter, maar globaal soms wel (kortzichtigheid).
- [x] Stap 4a: `plan.json` + validator (39 tests, mutaties 19/19).
- [x] Stap 4b: statistieken + `run.py` + `README.md`.
- [x] Tests voor 4b (19 tests, mutaties 20/20).
- [x] Brainstorm stap 5 (keuzes 15–19).
- [x] Stap 5a: Monte Carlo in `statistics.txt`.
- [x] Tests voor 5a (24 tests, mutaties 23/24, de overblijvende is equivalent).
- [x] Stap 5b: `evaluate.py` (gevoeligheidsanalyse: τ, revise, stationaire verdeling, Storm).
- [x] Tests voor 5b (15 tests, mutaties 15/15).
- [x] Verslag (3 pagina's + promptpagina): `report/report.tex`. Naam invullen en compileren op Overleaf.
- [ ] ~~Kostenmodel fijnregelen~~: laten vallen wegens tijd (keuze 19); komt in het verslag als voorgestelde verbetering, te beoordelen met Monte Carlo.
- [ ] Later, als er tijd is: optie 4 (risicotoeslag) en optie 5 (weer afleiden).
- [x] `main.py` (het PyCharm-voorbeeld) verwijderd.
- [ ] Punten uit `FINALE_CONTROLE.md` één voor één beslissen en uitvoeren.

---

# Assignment 2: meerdere vaardigheden, shifts en leren

## 2026-12-09: Analyse van opdracht 2

**Eerste relevante prompt** (exacte tekst, nodig voor de LLM-pagina van het verslag):
> Assignment 2 just dropped. Ik heb die in de directory geplaatst. lees de pdf en bekijk het zipbestand. Voor nu wil ik geen code. net als bij de eerste assignment wil ik eerst dat we begrijpen wat er gevraagd wordt van ons en hoe we deze hele taak kunnen opsplitsen in relevante stukken die we dan stap voor stap zullen opbouwen.

**Wat er gevraagd wordt:** (1) het model van opdracht 1 aanpassen aan incidenten met meerdere vaardigheden, shifts (vrij ≠ in dienst) en incidenten die vrijgegeven worden tijdens de simulatie; dat is de baseline, apart getest. (2) Eén leercomponent (RL of DL) die een echte beslissing beïnvloedt, getraind op trainingsdagen, ingesteld op validatiedagen en bevroren geëvalueerd tegen de baseline. (3) Verslag van 4 pagina's + LLM-pagina; mondeling met een gewijzigde vereiste. Deadline 11 december 2026, 23:59.

**Vaststellingen uit het pakket (één gegenereerde dag, seed 42):** 420 incidenten in 12 uur (A1: ±10 per scenario), 43% vraagt 2 vaardigheden (nooit meer), 150 knopen, 558 wegen, 30 responders waarvan telkens een deel in dienst. Alleen R5 en R10 hebben zelf "Medical emergency" én "Rescue". De generator heeft een patroon per blok van 2 uur (normaal → piek → herstel) en draait de districten elke dag willekeurig; dat patroon mag niet als orakel gebruikt worden, alleen geleerd uit vrijgegeven incidenten.

**Voorgestelde opsplitsing:** A (baseline: data, shifts, teams, vrijgave, validator/statistieken, tests) → B (keuze RL/DL, data/omgeving, training, integratie, bevroren evaluatie) → C (verslag en voorbereiding mondeling). Nog geen keuzes gemaakt.

## 2026-12-09: Opsplitsing in 16 stukken

De student wil geen tijdsplanning volgen ("we gaan hiervoor grinden") en wil Monte Carlo opnieuw inbouwen als dat de kwaliteit verbetert. Eerst de hele opdracht opsplitsen, daarna stuk per stuk kritisch brainstormen.

**Stukken:** A (baseline) 1 data en invoer · 2 wereldmodel en zoeken · 3 responders en shifts · 4 teams · 5 allocatie · 6 simulatielus en vrijgave · 7 uitvoer, validator, statistieken · 8 tests. B (leren) 9 keuze leerprobleem · 10 data/omgeving · 11 model en training · 12 integratie. C (evaluatie) 13 protocol · 14 Monte Carlo. D 15 verslag en reproduceerbaarheid · 16 voorbereiding gewijzigde vereiste.

**Brainstormvolgorde:** 1–5, dan 9 (de leerbeslissing bepaalt welk haakje de simulatielus nodig heeft), dan 6–8, 10–16.

**Feiten (dag seed 42):** alle 30 responders hebben shifts, zonder overlap, binnen [0, 43200]. In dienst per uur: 17–25. Op elk moment is elke vaardigheid gedekt. Elk incident kon bij vrijgave door één responder in dienst alleen gedaan worden (420/420); teams zijn dus nooit nodig, wel een extra mogelijkheid. Speling (deadline − tijdstip) 241–2690 s.

**Kritische vaststelling (A1):** `Scenario` bevat alle incidenten, ook de toekomstige, en `simulate` bouwde de reistijdtabel met alle incidentlocaties. Dat was in effect eerlijk, maar de structuur laat toe in de toekomst te kijken. Voorstel voor stuk 1: stad en incidentstroom scheiden.

**Monte Carlo (stuk 14, nog niet beslist):** verbetert de kwaliteit alleen als de uitvoering gesloten is (de planner herplant wanneer een blokkade ontdekt wordt) en als de wegwaarheid gedeeld wordt tussen baseline en leercomponent (common random numbers). Anders kost het veel rekentijd voor weinig nieuwe informatie.

## 2026-12-09: Stuk 1a, stad en incidentstroom scheiden (keuze A2-1)

**Situatie in A1:** `Scenario` bevatte ook de toekomstige incidenten, en zowel de planner (`simulate`) als de scheidsrechters (validator, statistieken, Monte Carlo) kregen dat object. `simulate` bouwde de reistijdtabel met alle incidentlocaties en sprong met `groupby` naar het volgende tijdstip. De beslissingen gebruikten de toekomst niet (`solve_event` kreeg alleen de incidenten van dat moment), maar de structuur liet het toe.

**Waarom het in A2 zwaarder weegt:** de kenmerken van de leercomponent worden uit incidenten berekend (klassieke plek voor lekken); de opdracht vraagt expliciet "only released incidents"; de stad is vast over alle dagen (wereldmodel en reistijdtabel één keer berekenen); met `release_until` is het volgende tijdstip niet gekend.

**Alternatieven:** A = `Scenario` houden + discipline (minste werk, beschermt niets). B2 = `Scenario` volledig weg (meer werk, geen winst). C = echte informatiemuur, bv. apart proces (overkill; ook de officiële `IncidentGenerator` verbergt `_incidents` alleen achter `release_until`).

**Keuze B1** (beslist door de student):
- `City` = vaste publieke info (graaf, responders, shifts, wegmeldingen, CPT's, verkeer, HMM). `Scenario(city, incidents)` = één dag.
- De planner krijgt alleen `City` + een bron met `release_until(t)`; validator, statistieken en Monte Carlo krijgen het volledige `Scenario` (achteraf beoordelen mag alles zien).
- De bron is "alles met `release_until`": onze CSV-replay én de officiële `IncidentGenerator` passen, zonder extra code. Een test vergelijkt beide.
- Test zonder vooruitkijken: incidenten na T wijzigen mag niets veranderen aan wat vóór T vastlag (vertrokken taken). Wordt later ook gebruikt voor de leercomponent.
- Wereldmodel en reistijdtabel (alle knopen) één keer per stad; controle dat de stadsbestanden van alle dagen identiek zijn.

**Eerlijke grenzen (voor het verslag):** Python dwingt niets af; de test is het bewijs, de structuur de preventie. Aanname uit de data: `time_required` is bekend bij de melding.

## 2026-12-10: Rest van stuk 1 en teams (keuzes A2-2 t.e.m. A2-5)

**A2-2 (1b, bron van incidenten):** door A2-1 neemt de planner alles met `release_until(t)` aan. `run.py` en de evaluatie werken op scenariomappen die met de officiële commando's en seeds gegenereerd zijn; een test controleert dat onze CSV-replay exact hetzelfde vrijgeeft als `IncidentGenerator`. Het pakket komt ongewijzigd in `generator/`, gegenereerde dagen in `.gitignore`; onze code importeert `demand_process.py` nooit (dat zou het orakel zijn).

**A2-3 (1c):** de gevraagde vaardigheden van een incident worden een verzameling (`frozenset`). Een vaardigheid die geen enkele responder heeft, blijft een waarschuwing.

**A2-4 (1d, shifts):** per responder gesorteerde intervallen `[start, end)`; fout bij start ≥ end, overlap of onbekende responder. Geen `shifts.csv` (A1-scenario's) = altijd in dienst. Bestand aanwezig maar responder ontbreekt = nooit in dienst + waarschuwing. `time_until_available` blijft "vrij vanaf", los van dienst.

**A2-5 (teams, optie X):** teams komen er. Een team is een minimale groep die samen alle vaardigheden dekt (elk lid brengt iets wat de anderen niet hebben, dus nooit meer leden dan vaardigheden). Bouwen in twee stappen: eerst T0 (alleen responders die alles alleen kunnen), dan teams. T0 blijft bewaard als vergelijking ("wat leveren teams op?"). De baseline voor de leercomponent is de versie mét teams.

**Waarom:** "all skills on scene" gaat over de plaats, niet over één responder. "Medical emergency;Rescue" kan alleen R5/R10, maar 60 paren samen. Dat er altijd één responder is die het alleen kan, komt door een filter in de generator (`available`): erop bouwen zou het orakel gebruiken.
**Kritisch:** teams kosten capaciteit (twee responders bezet, de eerste wacht). De werklast is zo gekozen dat de bezetting ≈ `target_load`, en die is 1.04–1.22 in de pieken: overbelasting. Of de planner teams vrij mag kiezen of alleen als terugval, beslissen we in stuk 4/5, met metingen van T0.
**Alternatief Y** (eerst T0, meten, dan pas beslissen of teams er komen) afgewezen: wat de opdracht vraagt, moet het systeem kunnen.

## 2026-12-10: Stuk 2, wereldmodel en zoeken (keuzes A2-6 t.e.m. A2-9)

**Metingen (A1-code op de nieuwe stad):** wereldmodel bouwen 0,013 s; UCS vanuit alle 150 knopen 0,02 s; alle paren bereikbaar. Elke weg heeft 3 meldingen + weer (298 Clear, 242 Rain, 18 Storm). 31/558 wegen onbruikbaar bij τ = 0,5; P(Blocked) bijna altijd extreem (520 < 0,1; 28 > 0,9), van τ = 0,3 tot 0,9 gaat het van 35 naar 28 onbruikbare wegen. 338/558 wegen (61%) zonder verkeersobservaties. Reistijden: mediaan 517 s (p95 980, max 1426); binnen een district 225 s, tussen districten 576 s; dichtste kazerne → knoop mediaan 147 s.

**A2-6 (2a):** Bayes, HMM en UCS ongewijzigd; `build_world` krijgt een `City`. A1-keuze 1 (weer marginaliseren) wordt in deze stad nooit gebruikt, blijft voor de A1-scenario's.

**A2-7 (2b):** dezelfde one-to-all UCS (Dijkstra) als in A1, nu vanuit alle knopen, één keer per stad → volledige reistijdtabel; tijdens de simulatie geen zoeken meer, alleen opzoeken. Gewone UCS per paar afgewezen: honderdduizenden vragen over alle dagen, en een mediaanrit gaat over de halve stad, dus stoppen bij het doel spaart weinig. Floyd–Warshall (O(V³)) kan ook, maar V·UCS is beter voor een ijle graaf en is cursusmateriaal. Kanttekening: de tabel geldt zolang de wereld vast is; bij een ontdekte blokkade (Monte Carlo, gesloten lus) opnieuw berekenen (0,02 s).

**A2-8 (2c, wijziging van A1-keuze 3):** verkeer op wegen zonder observaties = stationaire verdeling (35/39/26%, factor 1,21) in plaats van `initial` (factor 1,11).
- Argumenten: met `initial` lijken onbekende wegen sneller dan de bekende (mediaan 1,18), dus UCS kiest systematisch routes over onbekend terrein ("geen informatie = goed nieuws"); `initial` is P(X₁) bij de eerste observatie, en zo'n weg heeft er geen; de geobserveerde wegen liggen dicht bij de stationaire verdeling.
- Afgewezen als enige aanpak: C (`initial` houden en het verschil met Monte Carlo meten). Onze Monte Carlo trekt de waarheid uit de eigen posterior, dus plan en waarheid delen de aanname en het verschil is onzichtbaar; en ook een 2×2 (plan × waarheid) zegt wat een vergissing kost, niet welke verdeling juist is.
- **C komt er wel bij** als robuustheidstest in stuk 14 (2×2). Daarvoor zijn beide verdelingen nodig, dus wordt het een instelling in `WorldParams` (standaard stationair).

**A2-9 (2d):** het wereldmodel blijft statisch over de dag en over alle dagen (geen tijdsinformatie in de data; de opdracht zegt dat de weginvoer vast is). Beperking voor het verslag: de generator draait de districten van de incidenten elke dag mee met een "storm footprint", maar de wegen veranderen niet mee. τ blijft 0,5; hier nauwelijks gevoelig.

**Gevolg voor later:** een kritiek incident (240–600 s speling) is in de praktijk alleen haalbaar vanuit hetzelfde district → waar vrije responders wachten is belangrijk (argument voor herpositioneren in stuk 9).

## 2026-12-10: Stuk 3, responders en shifts (keuzes A2-10 t.e.m. A2-13)

**Rooster:** shifts meestal 4 u (ook 1, 2, 3 u); pauze altijd precies 2 u; elk uur shiftwissels, tot 7 tegelijk (4 u, 6 u, 10 u); 17 shifts eindigen op 43200 (einde dag), terwijl het laatste uur 31 incidenten heeft met deadlines tot 45162. Werkduur mediaan 1002 s, max 2376 s.

**A2-10 (3a, einde van een shift):** vertrekken mag zolang de responder in dienst is; afwerken mag in overuren. Overuren worden gemeten (statistiek) en mogelijk de laatste tiebreaker in het doel (stuk 5).
- Afgewezen: (i) hele taak binnen de shift en (iii) aankomst vóór het einde van de shift. Beide maken de incidenten van het laatste uur kunstmatig onbehandelbaar (na 43200 is niemand in dienst), en een hulpdienst laat een incident niet half liggen.
- Prijs: overuren kosten niets in het doel; daarom meten we ze (afweging deadlines ↔ overuren, gevraagd in de opdracht).

**A2-11 (3b, begin van een shift):** een responder begint elke shift aan zijn kazerne, vrij vanaf het begin van de shift. De terugrit tijdens de pauze wordt niet gemodelleerd: pauze (2 u) > maximale overuren (±1 u, één taak) + langste rit (1426 s). Een controle waarschuwt als dat niet klopt. Kandidaat gewijzigde vereiste op het mondeling: kortere pauzes → terugrit modelleren.

**A2-12 (3c, vrij ↔ in dienst):** A1-toestand `(locatie, vrij vanaf)` + rooster. Kernfunctie: vroegste vertrek vanaf t = op max(t, vrij vanaf) van de huidige locatie als hij dan in dienst is, anders bij het begin van de volgende shift vanaf de kazerne. Ketens volgen automatisch. `time_until_available` blijft "vrij vanaf".

**A2-13 (3d):** de planner mag rekenen op shifts die later beginnen (het rooster is publiek, geen toekomstige incidentinformatie); aankomst = begin shift + rit vanaf de kazerne. Zelfde redenering als A1-keuze 6.

**Naar later:** wat een vrije responder tijdens zijn shift doet (blijven staan of terug naar de kazerne) → stuk 6/9 (haakje voor de leercomponent). Stuk 7: validatorfout "vertrek uit dienst", statistiek overuren.

## 2026-12-10: Stuk 4, wat een team is en hoe het werkt (keuzes A2-14 t.e.m. A2-19)

**A2-14 (4a):** een team = een minimale groep responders die samen alle gevraagde vaardigheden dekt (een responder die alles kan = team van 1). Minimaal is geen willekeur maar dominantie: de teamaankomst is het maximum over de leden, dus een extra lid maakt haar nooit vroeger en kost alleen capaciteit.

**A2-15 (4b):** het werk begint pas als alle leden ter plaatse zijn, duurt `time_required`, en alle leden blijven tot het klaar is. Afgewezen: elk lid werkt vanaf zijn eigen aankomst (dan zijn de vaardigheden niet samen ter plaatse). Prijs: wachttijd ter plaatse, die we meten.

**A2-16 (4c):** aankomst voor deadline en responstijd = de laatste aankomst (dan pas kan het incident opgelost worden). Beperking: de waarde van een eerste hulpverlener ter plaatse wordt niet geteld.

**A2-17 (4d):** elk lid vertrekt zo snel mogelijk (zoals A1). Just-in-time (later vertrekken om tegelijk aan te komen) afgewezen: het lid is toch gereserveerd; zo snel mogelijk is realistischer en robuuster bij vertraging (Monte Carlo). Just-in-time = voorgestelde verbetering.

**A2-18 (4e, herplannen):** een teamtaak ligt vast zodra het eerste lid vertrekt, inclusief de taken die de andere leden er nog vóór moeten doen. Uitbreiding van "vertrokken = vast". Afgewezen: herplannen met de ontbrekende vaardigheden als "rest" (koppelt vastgelegde en open toestand). Rest-herplanning = voorgestelde verbetering.

**A2-19 (4f):** geen halve teams; zonder volledig team blijft een incident onbehandeld.

**Naar stuk 5:** teams vrij kiezen of alleen als terugval (met metingen van T0), kandidaten snoeien, zoeken met gekoppelde ketens.

## 2026-12-10: Stuk 5, allocatie (keuzes A2-20 t.e.m. A2-25)

**Meting (scratch-script, A1-allocatie op dag seed 42, één responder moet alles kunnen, shifts genegeerd = te optimistisch):**

| instelling | tijd/dag | limiet geraakt | op tijd | kritiek op tijd |
|---|---|---|---|---|
| zonder revise | 0,1 s | 0/418 | 70% | 19/63 |
| revise, limiet 2000 | 4 s | 187/418 | 79% | 24/63 |
| revise, limiet 20000 | 34 s | 153/418 | 81% | 30/63 |

Met revise per event mediaan 5, max 23 incidenten. Ideale grens (iedereen vrij aan de kazerne): 54/63 kritieke incidenten bereikbaar op tijd → het verlies zit in positie en bezetting, niet in de stad. In die grens redden teams maar 1 extra incident; hun waarde moet in de simulatie blijken (als de responder die het alleen kan bezet is).

**A2-20 (5a):** teams als terugval: alleen kandidaat als geen enkele responder het alleen op tijd haalt, zelfs in het beste geval (als eerste taak in zijn keten). Vergelijking T0 ↔ terugval op validatiedagen; vrije keuze ook meten als de rekentijd het toelaat. Afgewezen: vrije keuze (kortzichtig: bindt twee responders voor een kleine winst, zoekboom explodeert) en vrije keuze met "gebruikte responder-tijd" in het doel (benadering van de toekomst; dat is werk voor de leercomponent).

**A2-21 (5b):** doel = A1-tuple + −overuren als laatste tiebreaker.

**A2-22 (5c):** een teamtaak is een vast blok: altijd achteraan de ketens van alle leden; daarna mag er in die ketens alleen nog iets ná gezet worden. Aankomst meteen gekend, scores per keten blijven onafhankelijk, en impasses (R1 [T1,T2], R11 [T2,T1]) zijn onmogelijk. Afgewezen: volledige koppeling met detectie van impasses (incrementele score valt weg). Prijs: geen korte taak meer vóór een teamtaak. Volledige koppeling = voorgestelde verbetering.

**A2-23 (5d, strakkere grens):** per event vooraf per incident nagaan of het in het beste geval (als eerste taak van een kandidaat) nog op tijd kan; alleen die incidenten krijgen een "op tijd"-bonus in de optimistische schatting. Geldig omdat een taak toevoegen aankomsten nooit vroeger maakt (driehoeksongelijkheid van UCS). Vergelijkbaar met een strakkere toelaatbare heuristiek bij A*. Niet perfect: twee incidenten die alleen door dezelfde responder gehaald kunnen worden, tellen allebei. Node-limiet wordt een gemeten afweging kwaliteit ↔ rekentijd; gretig = limiet 1 (eerste duik), zonder extra code.

**A2-24 (5e):** revise blijft, met A2-18 voor teams.

**A2-25 (5f):** variabelenvolgorde (prioriteit, deadline, minste opties) en waardevolgorde (vroegste aankomst) blijven; domeinen houden rekening met shifts via "vroegste vertrek" (A2-12).

## 2026-12-10: Stuk 9, keuze van de leercomponent (keuze A2-26)

**Metingen (20 trainingsdagen, scratch-script):** 56% van de incidenten van de komende 30 min valt in het drukste district (uniform: 17%). "Drukste district van het voorbije halfuur = drukste van het komende" klopt in 74% van de gevallen binnen een blok van 2 u, maar in 44% vlak voor een blokgrens. MSE per district: voorbije halfuur als voorspelling 13,1; gemiddelde van de dag tot nu 17,4; uniform 17,4.

**Cursus (slides 08–11 nagekeken):** DL behandelt perceptron, kwadratische en cross-entropy loss, MLP, gradient descent, backprop (deltas), ReLU/sigmoid/softmax, grid search, overfitting (early stopping, regularisatie, dropout). RL behandelt Q-learning, approximate Q-learning met lineaire features, exploratie, model-based learning.

**A2-26 (beslist door de student):**
- **Beslissing:** waar een vrije responder wacht tot zijn volgende taak (herpositioneren). Nu blijft hij staan waar hij klaar was.
- **Methode: DL.** Een MLP (één verborgen laag) voorspelt per district het aantal incidenten in de komende 30 min uit de vrijgegeven incidenten; een vaste regel die wij schrijven stuurt vrije responders op basis daarvan. Het netwerk beslist zelf niets.
- **Waarom nuttig:** de vraag is sterk geconcentreerd en verschuift in de loop van de dag; kritieke incidenten zijn alleen haalbaar vanuit de buurt (19–30/63 op tijd, 54/63 haalbaar vanuit de kazernes); de verschuiving voorzien hangt af van de combinatie "waar nu druk" × "hoe laat" (zoals XOR in de slides: een perceptron zonder verborgen laag kan dat niet). Te tonen met een lineair model ↔ MLP.
- **Waarom niet RL:** het juiste antwoord (hoeveel incidenten waar) staat al in de trainingsdagen, dus leren met voorbeelden is directer dan proberen; training los van de simulator (snel, reproduceerbaar); bij RL is de beloning moeilijk aan één verplaatsing toe te wijzen en kiezen veel responders tegelijk; DL is op twee niveaus te controleren (voorspelling en systeem).
- **Eerlijk tegenargument:** RL optimaliseert rechtstreeks wat we willen (incidenten op tijd) en kan onverwachte strategieën vinden; bij DL zit de zwakke plek in onze eigen regel (goede voorspelling ≠ goede posities). De opdracht is ook milder voor RL qua resultaat.
- **Evaluatieladder (stuk 13):** blijven staan → terug naar de kazerne → herpositioneren met "voorbije halfuur" → herpositioneren met het MLP. Zo scheiden we "helpt herpositioneren?" van "helpt leren?".
- **Risico's:** de winst kan vooral van het herpositioneren komen en niet van het leren; de simulator moet responders onderweg naar een wachtplaats kunnen inzetten (stuk 6); rondrijden kost iets wat niet in het doel zit (gereden afstand meten); wegtrekken laat gaten (de regel moet naar dekking kijken).

## 2026-12-10: Stuk 6, simulatielus en vrijgave (keuzes A2-27 t.e.m. A2-31)

**A2-27 (6a, tijd):** elke seconde `release_until(t)`. Afgewezen: naar het volgende incident springen (toekomstige informatie, A2-1) en per minuut (tot 60 s vertraging, terwijl kritieke incidenten 240–600 s speling hebben). 43200 keer kijken kost bijna niets.

**A2-28 (6b, herplannen):** alleen als er een incident binnenkomt. Shiftwissels en "responder klaar" zijn geen events: de planner rekent al op het rooster (A2-10, A2-13) en in de verwachte wereld verloopt alles zoals gepland. Uitzondering later: een ontdekte blokkade in Monte Carlo met gesloten lus (stuk 14). Incidenten zonder mogelijk team blijven in de planning en worden bij elk volgend event opnieuw geprobeerd.

**A2-29 (6c, herpositioneren):** elke 5 minuten beslist de regel voor alle vrije responders in dienst (vrij = geen enkele taak gepland). Dezelfde momenten als de trainingsvoorbeelden van het MLP. Bestemming: per district één wachtknoop = de knoop met de kleinste gemiddelde reistijd naar de andere knopen van dat district (één keer berekend).
- **Onderweg ingezet:** de huidige weg afrijden en vanaf de volgende knoop vertrekken. Zo is een responder onderweg gewoon `(volgende knoop, tijd waarop hij daar is)` = de bestaande `ResponderState`; de planner hoeft niets van herpositioneren te weten.
- Afgewezen: eerst de rit afmaken (verkeerde kant op bij kritieke incidenten) en de exacte positie op de weg (de reistijdtabel kent alleen knopen; veel werk voor hoogstens een minuut).

**A2-30 (6d, haakje + evaluatieladder):** "wat doet een vrije responder" is één verwisselbaar onderdeel dat alleen publieke informatie en vrijgegeven incidenten krijgt en "responder → bestemming" teruggeeft. Ons systeem = trede 4 (MLP). Treden 1–3 zijn geen alternatieven maar de meetlat: 1 blijven staan (de verplichte baseline: "the baseline for evaluating what RL or DL adds"), 2 kazerne, 3 dezelfde regel met de voorspelling "komend halfuur = voorbije halfuur", 4 dezelfde regel met het MLP. 1→2 = effect van ergens anders wachten, 2→3 = naar de drukte gaan, 3→4 = het MLP zelf. Treden 3 en 4 moeten exact dezelfde regel delen, anders vergelijk je regels in plaats van voorspellers. Beantwoordt "alternative explanations" uit de evaluatiecriteria. Als de winst vooral bij trede 3 zit, rapporteren we dat eerlijk.

**A2-31 (6e, einde dag):** na 43200 geen nieuwe incidenten en geen herpositionering (niemand in dienst); doorsimuleren tot alle taken klaar zijn; een incident zonder team = onbehandeld = gemiste deadline.

**Naar stuk 7:** verplaatsingen moeten in de uitvoer staan, anders keurt de validator routes af die bij een wachtknoop beginnen.

## 2026-12-10: Stuk 7, uitvoer, validator en statistieken (keuzes A2-32 t.e.m. A2-36)

**A2-32 (7a):** verplaatsingen naar wachtplaatsen komen in een apart bestand `moves.json` (responder, route, vertrektijd; een onderbroken verplaatsing stopt bij de knoop waar ze stopte). `plan.json` blijft exact het A1-formaat. Afgewezen: nep-incident in `plan.json` (breekt de betekenis) en P5 laten vallen (controle kwijt).

**A2-33 (7b):** `plan.json` met teams = één regel per teamlid, zelfde formaat.

**A2-34 (7c, validator):** blijft zelfstandig naspelen zonder de planner. R3 = dezelfde responder twee keer op een incident; R4 = het team dekt niet alle vaardigheden (half team verboden); nieuw: team niet minimaal = waarschuwing (geldig volgens de opdracht, verdacht volgens onze keuze); nieuw: vertrek uit dienst = fout (ook voor verplaatsingen); P5 houdt rekening met verplaatsingen en "elke shift begint aan de kazerne"; W1 op de laatste aankomst; W4 telt het begin van een shift als reden; C1 "...terwijl een team het kan". Teams naspelen in volgorde van vertrektijd over alle responders heen: de partner vertrekt vóór de teamaankomst, en het volgende vertrek van een lid komt na die aankomst, dus de partner is altijd al nagespeeld (geldt dankzij de vaste blokken van A2-22).

**A2-35 (7d, statistieken per dag):** de vier verplichte regels (responstijd = laatste aankomst − melding) + per prioriteit, aantal teamincidenten, wachttijd ter plaatse, overuren, gereden afstand en aantal verplaatsingen.

**A2-36 (7e, over dagen):** per dag en per trede één regel in een CSV met dezelfde cijfers; de vergelijking zelf is stuk 13.

## 2026-12-10: Stuk 8, tests (keuze A2-37)

**A2-37 (8a–8d):**
- **Wat:** per aanpassing aparte tests. Vrijgave: replay == officiële generator, elk incident één keer, niet-vooruitkijken-test. Shifts: rooster laden (overlap, onbekende responder, geen bestand), vroegste vertrek in alle gevallen incl. de grens (`shift_end` exclusief), overuren mogen, vertrek erna niet, nieuwe shift aan de kazerne. Teams: minimale teams (ook 3 vaardigheden), aankomst = laatste, allen bezet tot klaar, alleen terugval, vast blok, vast na eerste vertrek. Allocatie: strakkere grens verandert het optimum niet. Herpositioneren: onderweg → (volgende knoop, tijd), treden 1–2, gedeelde regel met nep-voorspeller. Validator: elke nieuwe code met een opzettelijk fout plan. Statistieken: met de hand nagerekend.
- **Hoe (drie soorten, zoals A1):** handvoorbeelden op minigrafen (`toy_world`); brute force ↔ branch-and-bound op kleine events (bewijs dat grens en teamblokken niets goeds wegsnoeien); integratie op gegenereerde dagen met de validator als onafhankelijke rechter (0 fouten) + determinisme (lichtere dagen voor snelheid).
- **Mutatietests** opnieuw voor de nieuwe kern (vroegste vertrek, teams, validator), resultaat in logboek en verslag. Les uit A1: groene tests van dezelfde LLM bewijzen weinig.
- **Wanneer:** een teststap na elke bouwstap. Tests nooit met het MLP (treden 1/2 of nep-voorspeller). A1-tests blijven; tests die door A2-1 en A2-8 moeten veranderen, passen we bewust aan met reden.

## 2026-12-10: Stuk 10, data voor het MLP (keuzes A2-38 t.e.m. A2-41)

**Vondst:** de districten staan niet in de publieke stadsbestanden (knoop = id, naam, x, y, type). De generator verdeelt de stad zelf in 3×2 vakken van 5000 eenheden (precies 25 knopen per vak). Meting (scratch-script, k-medoids op de reistijdtabel van dag 0): gemiddelde reistijd naar de wachtknoop van de eigen zone 140 s met eigen zones (k = 6) tegen 172 s met het generatorraster (met de beste wachtknoop per vak); onze zones vallen voor 67% samen met de vakken.

**A2-38 (10a, zones):** eigen zones = k-medoids (k = 6) op de reistijdtabel van de publieke graaf; het middelpunt van een zone is de wachtknoop (vervangt "1-mediaan per district" uit A2-29). Volledig publiek, en een zone betekent "snelst bereikbaar vanaf die wachtknoop". Afgewezen: het raster uit de generatorcode overnemen (verdedigbaar, maar kopieert structuur van de generator). Prijs: drukte per zone wat vager, te meten.

**A2-39 (10b, doel):** aantal incidenten per zone in (t, t+1800], 6 uitvoeren. Alle prioriteiten samen (±63 kritieke per dag is te weinig per zone en halfuur); variant hoog+kritiek eventueel op validatie. Niet per vaardigheid (54 uitvoeren, bijna allemaal 0/1); typekeuze in de regel (stuk 12).

**A2-40 (10c, invoer, 31 getallen):** per zone het aantal vrijgegeven incidenten in de vensters 0–10, 10–30 en 30–60 min terug (18; stijgen/dalen zichtbaar), uur van de dag als one-hot (12; elk uur een eigen gewicht, geen opgelegde volgorde), totaal tot nu ÷ verstreken tijd (1). Normalisatie met gemiddelde/std van de trainingsdagen, mee opgeslagen. Niet: seeds, scenario-id, toekomst, generatorraster, toestand van de responders. Omdat de incidentenstroom niet reageert op ons beleid, komt de trainingsdata rechtstreeks uit `incidents.csv`, zonder simulator. Eventueel exacte tijd (0–1) erbij, te proberen op validatie.

**A2-41 (10d, voorbeelden en lekken):** elke 5 min een voorbeeld (t = 0 … 42900, 144 per dag; zelfde momenten als het herpositioneren). Invoer: tijdstip ≤ t (= `release_until(t)`); doel: tijdstip in (t, t+1800]. Eén en dezelfde invoerfunctie bij training en simulatie + test "afgekapte dag geeft dezelfde invoer". Hele dagen samen: 96 training, 24 validatie (keuzes, early stopping), 8 evaluatie (seed 73, bevroren). Leercurve 24/48/96 dagen; meer dagen genereren als de validatiefout nog daalt. Voor stuk 13: de tabel "gemiddelde per zone per uur" is een sterke tegenstander en komt in de vergelijking van voorspellers (naast voorbije halfuur, lineair, MLP).

## 2026-12-10: Stuk 11, model en training (keuze A2-42)

**Vaststelling:** het project heeft geen afhankelijkheden; numpy, PyTorch en scikit-learn zijn niet geïnstalleerd. Meting (scratch-script): een MLP in pure Python haalt ±1 s per epoch (13 800 voorbeelden, 32 verborgen neuronen).

**A2-42 (beslist door de student: bibliotheek, voor snelheid van ontwikkeling):**
- **scikit-learn** `MLPRegressor`: één verborgen laag, ReLU, lineaire uitvoer, kwadratisch verlies, solver `sgd` (gradient descent per minibatch van 64, zoals in de slides; Adam zit niet in de cursus), L2 via `alpha`, vaste `random_state`. Negatieve voorspellingen worden 0 bij gebruik. Poisson-verlies → voorgestelde verbetering.
- **Eigen early stopping op hele validatiedagen** (epoch per epoch, beste gewichten bijhouden). De ingebouwde `early_stopping` niet gebruiken: die neemt willekeurig 10% van de voorbeelden apart, waardoor voorbeelden van dezelfde dag aan beide kanten zitten (in strijd met A2-41).
- **Normalisatie:** `StandardScaler`, gefit op de trainingsdagen.
- **Grid search op validatiefout:** verborgen neuronen 8/16/32/64 × learning rate 0,003/0,01/0,03 × L2 0/klein. Risico: kiezen op voorspellingsfout ≠ beste posities; controle in stuk 13.
- **Lineair model:** `LinearRegression` op dezelfde invoer (kleinste kwadraten, zelfde verliesfunctie); toetst of de verborgen laag iets toevoegt.
- **Controles:** leercurven (trainings- en validatiefout per epoch), 5 seeds van de gekozen instelling met spreiding, leercurve over het aantal dagen (A2-41). Gradiëntcontrole en overfit-test vallen weg (de bibliotheek is getest).
- **Opslaan:** model + scaler met joblib, versies vastgezet in `pyproject.toml`, en een JSON met zones, wachtknopen, instellingen, seed en validatiefout. Eén trainingscommando; de simulatie laadt alleen (bevroren).
- **Aandachtspunt verdediging:** de bibliotheek neemt het rekenwerk over, niet het begrijpen. We moeten forward pass, verlies, gradient descent, backprop (idee), ReLU en early stopping kunnen uitleggen.

## 2026-12-10: Stuk 12, integratie: de gedeelde regel (keuze A2-43)

**Feiten:** 3 diensten van elk 10 responders (ambulance, brandweer, politie); 17–25 tegelijk in dienst, dus per dienst vaak maar 3–5 vrij voor 6 zones.

**A2-43 (12a–12f):** de regel die van 6 voorspelde getallen verplaatsingen maakt; treden 3 en 4 delen hem exact.
- **Wie:** elke 5 min de responders in dienst zonder geplande taak; wie pas na het einde van zijn shift bij de wachtknoop zou zijn, blijft staan.
- **Per dienst apart verdelen** (anders kan alle politie naar een zone die brandweer nodig heeft); elke dienst dezelfde voorspelling (aanname: vergelijkbare mix van vaardigheden per zone). Verfijning te meten op validatie: vaste tabel uit trainingsdagen "aandeel van de incidenten in zone z per dienst".
- **Hoeveel per zone: D'Hondt.** De volgende responder gaat naar de zone met de hoogste voorspelling ÷ (al toegekend + 1). Volgt de drukte en spreidt vanzelf (voorbeeld A=8, B=3, C=1, 3 ambulances → A, A, B); gelijke voorspelling → gelijke spreiding.
- **Wie waarheen:** telkens het paar (responder, plaats in zone) met de kortste reistijd naar de wachtknoop; wie al in een zone staat die hem nodig heeft, heeft reistijd 0 en blijft staan (weinig rondrijden, stabiel). **[Aangepast op 2026-12-11, zie "Keuze A2-43 aangepast": niet gretig maar exact, de kleinste totale reistijd.]**
- **Bewust niet:** geen verschil binnen een dienst (zeldzame vaardigheden zoals Life support kunnen slecht verspreid raken → beperking/verbetering); planner verandert niet. Risico heen-en-weer pendelen: meten via afstand en aantal verplaatsingen, zo nodig een drempel. Bewust bijna geen instellingen (minder ruimte om het resultaat bij te sturen).
- **Tests:** nep-voorspelling → D'Hondt-verdeling klopt, per dienst apart, wie goed staat blijft, wie bijna uit dienst gaat vertrekt niet.

## 2026-12-10: Stuk 13, evaluatieprotocol (keuze A2-44)

**A2-44 (13a–13f):**
- **Twee niveaus.** Voorspelling: MSE op de evaluatiedagen voor gelijke verdeling, voorbije halfuur, tabel per uur, lineair, MLP. Systeem: de ladder in de simulatie. Een betere voorspelling zonder systeemwinst is ook een resultaat.
- **Ladder:** 1 blijven staan (baseline = aangepast A1-model), 2 kazerne, 3 regel + voorbije halfuur, 3b regel + tabel per uur, 4 regel + MLP (ons systeem), 5 regel + echte toekomst (**orakel**, alleen meetlat: wat een perfecte voorspelling met deze regel oplevert). 4 ≈ 5 → het MLP haalt bijna alles; 4 ≪ 5 → betere voorspelling loont; 5 ≈ 3 → de beperking zit in regel of capaciteit, niet in het leren.
- **Hoofdcijfer vooraf vastgelegd** (tegen cherry-picking): kritieke incidenten op tijd per dag, daarna hoog enz. (zelfde volgorde als het A1-doel). Bijcijfers: gemiddelde responstijd, onbehandeld, gereden afstand, overuren, aantal verplaatsingen.
- **Gepaard:** alle treden op exact dezelfde dagen; per dag het verschil; gemiddeld verschil met 95%-betrouwbaarheidsinterval + op hoeveel dagen 4 beter was dan 3. 0 in het interval → geen verschil aangetoond, eerlijk gemeld.
- **Aantal evaluatiedagen:** schommeling van het verschil per dag meten op validatie, daaruit het aantal kiezen (bv. 30 i.p.v. 8) en vastleggen vóór de evaluatie.
- **Bevriezing:** training = MLP + normalisatie; validatie = alle keuzes (MLP-instellingen, T0 ↔ terugval A2-20, node-limiet, verfijning regel A2-43, aantal evaluatiedagen); evaluatie = één keer, alles bevroren. Aanpassingen erna worden gemeld.

## 2026-12-11: Stuk 14, Monte Carlo (keuze A2-45)

**Uitgangspunt:** in A1 werd een vast plan blind uitgevoerd in 1000 getrokken werelden (open lus); les: "op tijd" in de verwachte wereld is zelfreferentieel (S1: 71% voorspeld → 50% in Monte Carlo). In A2 plant het systeem doorlopend opnieuw, dus een open lus test iets wat ons systeem nooit doet (blind doorrijden) en is te somber.

**A2-45 (14a–14f):**
- **Eén simulator met een verwisselbare werkelijkheid:** wat de planner gelooft (wereldmodel, verwachte tijden) staat los van waarin de responders echt rijden. Hoofdevaluatie (stuk 13): werkelijkheid = verwachte wereld, met validator en `plan.json`. Monte Carlo: werkelijkheid = getrokken wereld, **gesloten lus** (de planner reageert op wat er echt gebeurt). De open lus uit A1 blijft voor de A1-scenario's, niet opnieuw gebouwd voor A2.
- **Wat de planner weet in de gesloten lus:** vrijgegeven incidenten; echte positie van een responder als hij een knoop bereikt of klaar is (gps); ontdekte blokkades, gedeeld met iedereen, waarna opnieuw gepland wordt (uitzondering A2-28). Niet: echte reistijden van nog niet gereden wegen. Teams: werk begint als het laatste lid er echt is; kan een lid niet meer geraken, dan mislukt het incident en is de rest vrij.
- **Trekken** zoals A1 (per weg status + verkeer, statisch per dag). **Common random numbers:** seed hangt alleen af van (dag, k), dus elke trede krijgt exact dezelfde werelden.
- **Cijfers:** hoofdcijfer uit A2-44, gepaard per (dag, wereld). Werelden van dezelfde dag zijn niet onafhankelijk: eerst per dag middelen, dan het interval over de dagen.
- **Omvang:** eerst de rekentijd per dag meten, dan kiezen (bv. 10 evaluatiedagen × 20 werelden × treden 1, 3, 4, 5). Hoofdvraag: overleeft de winst van trede 4 een onzekere wereld?
- **2×2-test (A2-8)** op trede 4: plan {stationair, beginverdeling} × werkelijkheid {stationair, beginverdeling} voor wegen zonder verkeersobservaties.
- **Grens:** Monte Carlo bewijst niet dat de kansen in de bestanden kloppen; het meet robuustheid als het model klopt en de gevolgen als het niet klopt.

## 2026-12-11: Stuk 15, verslag en reproduceerbaarheid (uitgesteld)

Op vraag van de student uitgesteld. Voorstel om later te bespreken: pagina's verdelen volgens de punten (veranderingen ±1, MLP ±1¼, evaluatie ±1, verbeteringen + veranderde eis ±¾); elke bewering gelabeld als gebouwd/gemeten/hypothese/voorgesteld; de studenten schrijven bevindingen en reflectie zelf (opdracht §7.2), de LLM levert cijfers/tabellen en controleert; README met vier commando's en seeds (genereren, trainen, ladder, Monte Carlo), model + resultaten in de repository, versies vastgezet; LLM-pagina zoals in A1.

## 2026-12-11: Stuk 16, voorbereiding op de veranderde eis (keuze A2-46)

**A2-46 (16a–16d):**
- **Kaart van het systeem:** per onderdeel invoer, uitvoer en aanname; bij een verandering de pijlen volgen (wat raakt het eerst, wat stroomt mee).
- **Vast antwoordschema** (uit de opdracht): wat blijft geldig, welke extra data, welke onderdelen/beperkingen veranderen, gevolg voor de rest, hoe valideren.
- **Oefenlijst:** transport naar het ziekenhuis, verkeer dat verandert over de dag, 2 eenheden van dezelfde vaardigheid, geen overuren/pauzes, veranderde vraag (festival, +50%), wegen die sluiten tijdens de dag, gedeeltelijke teams, straf voor gemiste deadlines. Uitgewerkt voorbeeld (ziekenhuis) besproken.
- **Echte proef:** het bevroren MLP (schaal 1,0) testen op dagen met `--demand-scale 1.3`, zodat we bij "wat als de vraag verandert?" met gemeten cijfers antwoorden.

**Brainstorm afgerond** (behalve het verslag, stuk 15). Volgende: bouwen in kleine stappen, te beginnen met de gegevens.

---

# Assignment 2: bouwen

## 2026-12-11: Bouwstap 1: stad, vaardigheden en shifts (`emergency/data/`)

**Prompt:** "Akkoord, begin bouwen"

**Wat (A2-1, A2-3, A2-4):**
- **`models.py`:**
  - nieuw `City`: alles wat publiek is en elke dag gelijk blijft (graaf, responders, wegrapporten, kansen, verkeer, HMM, shifts, waarschuwingen);
  - `Scenario` = naam + `City` + de incidenten van die dag + alle waarschuwingen. Eigenschappen (`scenario.graph`, `scenario.responders`, …) laten de A1-code ongewijzigd werken;
  - `Incident.skills`: de verzameling vaardigheden, gesplitst op `;`. Het veld `required_capability` blijft de tekst uit het bestand;
  - `Shifts` = gesorteerde intervallen [start, einde) per responder; `ALWAYS_ON_DUTY` = ((0, ∞),).
- **`loaders.py`:**
  - `load_shifts`: geen bestand → iedereen altijd in dienst (A1-scenario's); onbekende responder, einde ≤ start of overlappende shifts → `DataError`; aansluitende shifts ([a, b) en [b, c)) mogen; responder zonder shift → nooit in dienst + waarschuwing;
  - `load_city(map)` laadt alleen de publieke bestanden; `load_scenario(map)` = `load_city` + `incidents.csv`;
  - een incident zonder vaardigheden na het splitsen (bv. `";"`) → `DataError`. Waarschuwing per vaardigheid die geen enkele responder heeft.

**Bewust aangepaste A1-tests (A2-37):** twee tests vervingen `scenario.responders` met `dataclasses.replace`. De responders zitten nu in `City`, dus die tests vervangen nu `scenario.city` (`test_montecarlo.py`, `test_allocation.py`). De betekenis van de tests verandert niet.

**Controle:** alle 223 A1-tests slagen. Een gegenereerde A2-dag laadt zonder waarschuwingen: 420 incidenten, 30 responders, 70 shifts, 181 incidenten met meer dan één vaardigheid. R1 heeft bv. de shifts [0, 14400) en [21600, 36000).

**Nog niet:** de A1-planner gebruikt nog `required_capability` als één vaardigheid, dus incidenten met meerdere vaardigheden worden nog niet afgehandeld (komt bij teams/allocatie). Nieuwe tests voor deze stap = bouwstap 2.

## 2026-12-11: Bouwstap 2: tests voor stad, vaardigheden en shifts (`tests/test_data_a2.py`)

**Prompt:** "maak de tests voor die stap en dan zal ik committen"

**Wat:** 19 tests op een kopie van het A1-Scenario1 (4 responders), met een `shifts.csv` die elke test zelf schrijft. Zo is elk geval klein en met de hand na te rekenen.
- **City/Scenario (A2-1):** `Scenario` = `City` + incidenten; de A1-namen (`scenario.graph`, …) wijzen naar de stad; `load_city` werkt zonder `incidents.csv` (de publieke informatie staat los van de dag); incidenten vervangen laat de stad ongemoeid.
- **Vaardigheden (A2-3):** één vaardigheid = verzameling van één; meerdere worden gesplitst en opgekuist; alleen `;` → fout; vaardigheden die alleen samen (als team) aanwezig zijn → geen waarschuwing; één waarschuwing per vaardigheid die niemand heeft.
- **Shifts (A2-4):** geen bestand → altijd in dienst; gesorteerd per responder; aansluitende shifts mogen; overlap, einde ≤ start, negatieve start, onbekende responder en ontbrekende kolom → fout; responder zonder shift → nooit in dienst + waarschuwing, die ook in het scenario terechtkomt.

**Fout in mijn eerste versie van de tests:** `s.city == load_city(...)` faalde, omdat `Graph` geen gelijkheid kent (twee keer laden = twee verschillende objecten). De test vergelijkt nu de knopen en wegen, en de rest van de velden apart.

**Mutatiecontrole (scratch-script, A2-37):** 10 bewust ingebouwde fouten, bv. `<=` in plaats van `<` bij de overlap (aansluitende shifts geweigerd), shifts niet sorteren, vaardigheden niet opkuisen, de oude controle op één vaardigheidstekst. **10/10 opgemerkt.**

**Resultaat:** 242 tests slagen (223 A1 + 19 nieuw).

## 2026-12-11: Bouwstap 3: incidenten vrijgeven (`emergency/data/releases.py`, `generator/`)

**Prompt:** "ik heb gepushed, go next"

**Wat (A2-1, A2-2):**
- **`generator/`:** het officiële pakket uit `Assignment_2.zip`, ongewijzigd (`README.md`, `incident_generator.py`, `demand_process.py`, `city/`; zonder `__MACOSX`, `.DS_Store` en de pdf). Nagekeken met `diff -r`: identiek aan de zip. Onze code importeert het nooit; alleen de tests en later de scripts.
- **`.gitignore`:** `data/` voor gegenereerde dagen (niet in `Scenarios/`, daar staan de A1-scenario's).
- **`loaders.py`:** `parse_incident(rij, graaf, plaats, waarschuwingen)` leest één incident, zowel een CSV-rij (tekst) als een dict van de generator (getallen). `load_incidents` gebruikt die nu; de dubbele-id-controle blijft daar.
- **`releases.py`** (83 regels):
  - `Replay(incidenten)`: geeft elk incident één keer vrij bij de eerste oproep op of na zijn tijdstip, gesorteerd op (tijdstip, id);
  - `FromGenerator(generator, graaf)`: zet de dicts van een `IncidentGenerator` (of iets met dezelfde `release_until`) om naar `Incident` en controleert wat binnenkomt: twee keer hetzelfde incident, een tijdstip in de toekomst of een onbekende knoop → `DataError`;
  - beide weigeren tijden die niet eindig, negatief of dalend zijn, net als de generator (`_Clock`).

**Tests (`tests/test_releases.py`, 16 tests):**
- **Replay = generator:** voor 3 dagen (training 0 en 1, validatie 0) en 3 stapgroottes (1 s, 60 s, 7 s) geven onze replay van `incidents.csv` en de officiële generator bij elke oproep exact dezelfde incidenten. Binnen één oproep kan de volgorde verschillen bij gelijke tijdstippen; de test vergelijkt daarom als verzameling.
- **Stad:** `load_city(generator/city)` = de stad van een gegenereerde dag (30 responders, 70 shifts, geen waarschuwingen).
- **Regels:** precies op het tijdstip vrij; dezelfde tijd opnieuw geeft niets; negatief, NaN, ∞ en teruggaan in de tijd → fout.
- **Niet vooruitkijken (bron):** een dag die na T is afgekapt, geeft tot T exact dezelfde vrijgaven als de volledige dag. De echte niet-vooruitkijken-test (taken vóór T veranderen niet) volgt bij de simulator.
- **FromGenerator** met een nep-generator: omzetting naar `Incident`, dubbel, toekomst, onbekende knoop, en tijdscontrole ook als de generator zelf niets controleert.

**Zelf weggehaald:** een test "replay verandert het scenario niet" was zinloos (de incidenten zitten in een onveranderlijke tuple, dus die test kan niet falen).

**Mutatiecontrole (scratch-script):** 8 ingebouwde fouten (bv. `<` in plaats van `<=` bij het tijdstip, dubbele vrijgave toelaten, de klok niet laten vooruitgaan) → **8/8 opgemerkt**.

**Resultaat:** 258 tests slagen.

## 2026-12-11: Bouwstap 4: dienstregels (`emergency/allocation/duty.py`)

**Prompt:** "ik heb gepushed, go next"

**Wat (A2-10 t.e.m. A2-13), ±55 regels:**
- `on_duty(shifts, t)`: t ligt in een shift [start, einde); het einde hoort er niet meer bij.
- `earliest_departure(shifts, kazerne, locatie, vrij_vanaf, nu)` → `(tijd, plaats)` of `None`:
  - in dienst: vertrekken op max(vrij, nu) vanaf de huidige plaats;
  - vrij terwijl uit dienst (ook als hij precies op het einde vrij komt, of na overuren): bij het begin van de volgende shift, vanaf de kazerne (A2-11);
  - vrij tijdens de shift maar de oproep komt pas na de shift: hij ging tussendoor naar huis, dus vanaf de kazerne;
  - een taak die tot in de volgende shift liep: hij staat nog ter plaatse en is weer in dienst;
  - latere shifts tellen mee (A2-13); geen shift meer → `None`;
  - zonder `shifts.csv` (altijd in dienst) is dit exact de A1-regel max(vrij, nu).
- `overtime(shifts, vertrek, einde)`: hoe lang een taak voorbij het einde van de dienst loopt waarin ze vertrok; een vertrek uit dienst → fout.

**Fout gevonden tijdens het testen (code én test):** bij aansluitende shifts ([0, 100) en [100, 200)) stuurde de code een responder die tot het einde van de eerste shift wachtte, toch naar de kazerne, en mijn test verwachtte dat ook, terwijl het commentaar "geen pauze" zei. Zonder pauze is er geen reden om naar huis te gaan: nu gaat hij alleen naar de kazerne als er echt een pauze is. Hetzelfde voor overuren: werken na 100 is geen overuur als de volgende shift om 100 begint. In het echte rooster zijn de pauzes altijd 2 u, dus dit verandert niets aan de resultaten, maar het is wel correct.

**Tests (`tests/test_duty.py`, 29 gevallen):** rooster [0, 100) en [300, 400), kazerne S, plaats L, alles met de hand nagerekend: alle gevallen hierboven, vóór de eerste shift, nooit in dienst, altijd in dienst (= A1), aansluitende shifts, overuren (0, precies op het einde, 30 s, tweede shift) en een vertrek uit dienst.

**Mutatiecontrole (scratch-script):** 10 ingebouwde fouten (bv. het einde van een shift inclusief, niet terug naar de kazerne na een pauze, vertrekken vóór de oproep, latere shifts negeren, negatieve overuren) → **10/10 opgemerkt**.

**Nog niet:** de planner gebruikt dit nog niet; dat gebeurt bij de allocatie (A2-25: domeinen via vroegste vertrek). De waarschuwing uit A2-11 (een taak loopt tot in de volgende shift) komt in de simulator.

**Resultaat:** 287 tests slagen.

## 2026-12-11: Bouwstap 5: verkeer op wegen zonder observaties (A2-6, A2-8)

**Prompt:** "next"

**Wat:**
- **`hmm.py`:** `stationary_distribution(hmm)` (π = π·T, door de overgangen herhaald toe te passen op `initial`). Verhuisd uit `evaluate.py`, dat hem nu importeert.
- **`world.py`:**
  - `WorldParams.unobserved_traffic`: `"stationary"` (standaard sinds A2-8) of `"initial"` (A1); een andere waarde → fout;
  - `build_world` neemt een `City` (A2-6), een `Scenario` werkt ook; wegen met observaties blijven HMM-filtering gebruiken; alleen wegen zonder observaties krijgen de gekozen verdeling.
- **`evaluate.py`** is de A1-analyse (τ, revise, "stationaire waarheid"): die zet `initial` nu expliciet, zodat ze dezelfde A1-resultaten blijft geven en de variant "stationary traffic" nog iets anders betekent dan de basis.

**Effect op de A1-scenario's** (voorspeld % op tijd, initial → stationair):
| | wegen zonder observaties | revise | geen revise |
|---|---|---|---|
| S1 | 0/14 | 71,4 → 71,4 | 71,4 → 71,4 |
| S2 | 27/30 | 58,3 → 33,3 | 58,3 → 33,3 |
| S3 | 50/60 | 55,0 → 50,0 | 50,0 → 45,0 |

**Interpretatie (voorzichtig):** dit is het *voorspelde* percentage, gemeten met het eigen model (zelfreferentieel, zie A1 stap 3a). De daling betekent dat het model pessimistischer is over onbekende wegen (in S2 is `initial` 50/35/15% Low/Medium/High, dus optimistischer dan de stationaire verdeling), niet dat de plannen slechter zijn. Of het beter is, moet de 2×2-test uit stuk 14 tonen. S1 verandert niet: elke weg heeft daar observaties.

**Bewust aangepaste A1-tests (A2-37):**
- `test_world.py`: de A1-verwachting voor een weg zonder data vraagt nu expliciet `initial`; dezelfde test controleert ook de nieuwe standaard (stationair).
- `test_run.py`: S3 geeft nu 50,0% (revise) en 45,0% (geen revise) in plaats van 55,0% en 50,0%; revise blijft 5 procentpunten beter.
- `test_evaluate.py`: het basisplan in de vergelijking wordt nu met `initial` gemaakt, zoals `evaluate.py` zelf.

**Nieuwe tests:** de instelling verandert alleen wegen zonder observaties; een onbekende instelling → fout; `build_world(city)` = `build_world(scenario)`.

**Mutatiecontrole (scratch-script):** 5 ingebouwde fouten (instelling genegeerd in beide richtingen, ook geobserveerde wegen overschreven, onbekende instelling toegelaten, standaard blijft `initial`) → **5/5 opgemerkt**.

**Resultaat:** 290 tests slagen.

## 2026-12-11: Bouwstap 6: planner met meerdere vaardigheden (T0) en shifts (`csp.py`, `simulation.py`)

**Prompt:** "go next"

**Wat (A2-5, A2-10 t.e.m. A2-13, A2-25):**
- **`ResponderState`** krijgt `shifts` (standaard altijd in dienst) en `station`; met shifts maar zonder kazerne → fout. Zo blijven de A1-aanroepen `ResponderState(vrij, plaats)` geldig.
- **`_legs`:** elke taak vertrekt op `earliest_departure` (bouwstap 4): in dienst vanaf waar hij is, na een pauze vanaf de kazerne; geen shift meer → keten onmogelijk. Altijd in dienst = exact de A1-regel.
- **Geschiktheid T0:** één responder moet alle vaardigheden hebben (`incident.skills <= capabilities`); teams komen later.
- **`simulate`** geeft elke responder zijn rooster en kazerne mee.

**Fout gevonden door de brute-force-test (belangrijk voor de verdediging):** met 2000 willekeurige kleine events gaf branch-and-bound 3 keer een slechter resultaat dan brute force. Oorzaak (seed 434): knoop C is een doodlopende knoop (geen enkele weg vertrekt). De keten [I0] vanaf C is onmogelijk, maar [I2, I0] wel: I2 duwt de responder in overuren, zijn volgende shift begint aan de kazerne, en van daar is I0 wel bereikbaar. Een taak invoegen kan een keten dus **mogelijk maken** of een latere taak **vroeger** laten aankomen. Daarop steunt de snoeiregel ("invoegen maakt niets beter"). In A1 kon dat niet: zonder shifts verandert invoegen de vertrekplaats niet.
- **Wanneer het wel klopt:** als elke knoop elke andere bereikt **en** elke pauze langer is dan elke rit. Dan vertrekt een responder na een pauze minstens één pauze later, en komt hij nooit vroeger aan dan rechtstreeks. In de echte stad klopt dat: alle paren bereikbaar (stuk 2), pauzes 2 u, langste rit 1426 s. Dit staat nu als aanname in de docstring van `csp.py`.
- **Test aangepast:** de willekeurige testwerelden zijn nu sterk samenhangend (een cyclus S→A→B→C→D→S plus willekeurige wegen); pauzes 80 s > langste rit 60 s. Daarna **0 verschillen op 5000 gevallen**.
- **Te doen:** een waarschuwing in de simulator als een stad of rooster deze aannames schendt (samen met de controle uit A2-11).

**Bewust aangepaste A1-tests:** de brute force en de geldigheidstest gebruiken `skills <= capabilities` (voor één vaardigheid identiek aan `can_handle`); twee tests die responder "R" in de stad zetten, geven die nu ook een eigen rooster (de stad was inconsistent: rooster van R1–R4 met alleen R).

**Nieuwe tests (`tests/test_allocation_a2.py`):** alleen een responder met alle vaardigheden is kandidaat (ook als een andere dichterbij is); niemand met alle vaardigheden → onbehandeld (T0); uit dienst → vertrek bij het begin van de shift vanaf de kazerne; na overuren vertrekt de volgende taak in de volgende shift vanaf de kazerne; geen shift meer → onbehandeld; de planner rekent op een shift die later begint als die vroeger aankomt; 1000 willekeurige events met rosters en vaardigheden = brute force, en nooit een vertrek uit dienst; een bewakingstest dat die gevallen echt meerdere vaardigheden en vertrekken na een pauze bevatten (geen te makkelijke test).

**Meting op een gegenereerde dag (420 incidenten, scratch-script):**
- Elk incident heeft minstens één responder die **alle** vaardigheden alleen heeft. Teams zijn op deze dag dus nooit nodig voor de dekking, alleen voor extra capaciteit of snelheid.
- Zonder revise: 0,1 s; 419 behandeld; kritiek op tijd **6/63**. Met revise (limiet 2000): 8,9 s; kritiek 6/63, hoog 58/124, gemiddeld 114/160, laag 53/73; de limiet wordt in 393 events geraakt.
- 0 vertrekken uit dienst; 46 taken met overuren (samen ±12 u).
- **Ter vergelijking, dezelfde dag zonder shifts:** kritiek 19/63 (zelfde als de meting in stuk 5). Shifts halen dus veel capaciteit weg (mediaan 20 van de 30 in dienst bij een kritiek incident; speling van een kritiek incident 241–546 s). Dat is precies waar herpositioneren moet helpen.
- **De A1-validator keurt het plan af:** 180× R4 (hij kent alleen één vaardigheid) en 38× P5 (een route begint na een pauze aan de kazerne). Dat is de validator-stap (A2-34), de volgende bouwstap.

**Resultaat:** 1298 tests slagen (de 1000 willekeurige events zijn elk een aparte test).

## 2026-12-11: Bouwstap 7: validator met vaardigheden en shifts (`emergency/plan/validator.py`, A2-34 deel T0)

**Prompt:** "go next"

**Wat:** de validator blijft zelfstandig naspelen, zonder code van de planner: het rooster wordt rechtstreeks uit het scenario gelezen (kleine eigen hulpfuncties, niet `duty.py`).
- **R4:** de responder moet **alle** vaardigheden hebben; de melding noemt wat ontbreekt.
- **Nieuw D1:** vertrek uit dienst = fout (afwerken in overuren mag).
- **P5:** was de responder ergens tussen zijn vorige einde en zijn vertrek uit dienst (een pauze), dan begint de route aan de kazerne (A2-11). Aansluitende shifts tellen niet als pauze.
- **W4:** het begin van een shift is ook een reden om te vertrekken.
- **C1 strenger:** alleen een fout als een responder met alle vaardigheden het incident **na zijn laatste taak** nog in dienst had kunnen doen. Eerst keek de controle alleen of iemand een shift had na het tijdstip van het incident; dan gaf I415 (t = 41863) een valse C1, terwijl alle vier de geschikte responders bezig waren tot na het einde van hun laatste shift.
- Teams (R3 per team, R4 voor een team, waarschuwing bij een niet-minimaal team, naspelen in globale volgorde) en `moves.json` komen bij die bouwstappen.

**Op de gegenereerde dag:** zonder revise **geldig** (alleen W1 = te laat, en 1× W2 = I415). Met revise (limiet 2000) **ongeldig: 1× C1**. Dat is een echte vondst, geen fout van de validator: I332 (laag, t = 33265) bleef onbehandeld omdat de node-limiet het zoeken stopte, terwijl R10 hem nog aan het einde van zijn keten kon doen (vrij om 43036, shift tot 43200). Onbehandelde incidenten worden bij latere events niet opnieuw geprobeerd. A2-28 had dat al beslist ("blijven in de planning en worden bij elk volgend event opnieuw geprobeerd"); dat komt in de stap van de simulatielus.

**Tests (`tests/test_validator_a2.py`, 20):** plannen met de hand geschreven voor het A1-Scenario1 met een rooster per test: één van twee vaardigheden ontbreekt / beide aanwezig; vertrek op 0, 29,9 (in dienst), 30 (einde = uit dienst), 50, 100; afwerken in overuren mag; na een pauze vanaf de kazerne (goed) of vanaf het vorige incident (P5), zonder pauze omgekeerd, aansluitende shifts = geen pauze; vrij na het einde van de shift = pauze; vertrek bij het begin van een shift = geen W4; C1 als de responder nog tijd heeft, W2 als zijn laatste shift voorbij is of als hij bezig is tot na zijn shift.

**Twee fouten in mijn eigen testverwachtingen:** twee tests verwachtten "geen enkele melding", maar de validator gaf terecht W1 (I6 echt te laat) en W4 (vertrekken op 20 in plaats van 0 is wachten zonder reden). De tests controleren nu de juiste code.

**Mutatiecontrole (scratch-script):** 10 ingebouwde fouten, **9 opgemerkt**. Gemist: het einde van een dienstblok inclusief maken in de pauzecontrole. Die mutant is (bijna) gelijkwaardig: het verschil treedt alleen op bij vertrek precies op het einde van een shift, en dat geeft al een D1-fout; alleen de bijkomende P5-melding verandert.

**Resultaat:** 1318 tests slagen.

## 2026-12-11: Bouwstap 8: simulatielus op vrijgaven (`emergency/allocation/simulation.py`)

**Prompt:** "go next"

**Wat (A2-1, A2-7, A2-27, A2-28, A2-31):**
- **`run_day(stad, wereld, bron, revise, node_limit, end=43200, step=1)`:** de planner krijgt alleen de `City` en een vrijgavebron. Elke seconde `release_until(t)`; komt er iets nieuws, dan wordt er gepland op `now = t` voor de nieuwe incidenten, de incidenten die vroeger niet gepland konden worden (**opnieuw proberen**, A2-28), en met revise de taken die nog niet vertrokken zijn. Na `end` wordt niets meer vrijgegeven (A2-31).
- **Reistijdtabel vanuit alle knopen** van de wereld (A2-7), dus zonder de locaties van de incidenten van die dag (het oude `simulate` bouwde de tabel vanuit de incidentlocaties: een structureel lek). De knopen komen uit de wereld waarmee gepland wordt; een A1-test combineerde de stad van Scenario1 met een speelgoedwereld.
- **`simulate(scenario, ...)`** (A1-aanroep) = dezelfde lus met `Replay`, tot het laatste incident. Alle A1-tests slagen ongewijzigd: de A1-tijdstippen zijn gehele seconden, dus elke seconde kijken geeft dezelfde events.
- **`check_assumptions`:** waarschuwt als een stad of rooster de aannames van branch-and-bound schendt (bouwstap 6): onbereikbare knopenparen of een pauze die niet langer is dan de langste rit. Alleen als er pauzes zijn. De meegeleverde stad: geen waarschuwingen.

**Meting op de gegenereerde dag (420 incidenten):**
| | tijd | geldig | onbehandeld | kritiek op tijd |
|---|---|---|---|---|
| zonder revise | 0,1 s | ja | I415 | 6/63 |
| revise, limiet 2000 | 9,0 s | **ja** (bouwstap 7: C1) | I401, I420 | 6/63 |
| revise, limiet 300 | 1,6 s | ja | I332, I350, I420 | **12/63** |
- Opnieuw proberen lost de C1 uit bouwstap 7 op: I332 wordt nu bij een later event toch gepland.
- **Generator = replay:** dezelfde dag via `FromGenerator(IncidentGenerator(...))` geeft exact hetzelfde resultaat als via `Replay`.
- **Opvallend (nog niet verklaard):** met limiet 300 haalt het plan 12 kritieke incidenten, met limiet 2000 maar 6. Meer zoeken per event is dus niet beter voor de hele dag. Een vermoeden: elk event optimaliseert alleen voor de incidenten die het nu kent (kortzichtig), en een "beter" plan nu kan responders slechter verspreiden voor later. Eén dag bewijst niets: de node-limiet wordt op de validatiedagen gekozen (A2-23, A2-44).

**Tests (`tests/test_simulation_a2.py`, 12) op een lichtere gegenereerde dag (70%):** generator = replay; **niet vooruitkijken** met revise: de dag afgekapt op T = 7200 en 21600 geeft exact dezelfde taken met vertrek ≤ T als de volledige dag; het plan van de dag is geldig volgens de validator (met en zonder revise); kijken per minuut stelt het plan uit tot de volgende minuut; na het einde van de dag wordt niets vrijgegeven; opnieuw proberen (met een nep-CSP die een incident de eerste keer weigert: het komt bij de volgende vrijgave terug); wat aan het einde nog niet gepland is, is onbehandeld; de controle van de aannames (meegeleverde stad in orde, alleen relevant met pauzes, aansluitende shifts zijn geen pauze, een pauze even lang als de langste rit is niet genoeg).

**Mutatiecontrole (scratch-script):** 9 ingebouwde fouten (geen retry, retry vergeten, revise neemt een taak terug die nu vertrekt, stapgrootte genegeerd, het einde niet bekeken, aansluitende shifts als pauze, een even lange pauze aanvaard, onbereikbare paren genegeerd, **de planner kijkt een minuut vooruit**) → **9/9 opgemerkt**.

**Resultaat:** 1329 tests slagen.

## 2026-12-11: Volgorde van het bouwen aangepast (keuze A2-47)

**Meting (scratch):** op 20 trainingsdagen (8132 incidenten) heeft **geen enkel** incident een team nodig: elk incident kan door één responder alleen gedaan worden. Bij 521 (6%) kunnen maar 1 à 2 responders het (bv. Medical emergency + Rescue: alleen R5 en R10).

**A2-47 (beslist door de student, "Eerst leren"):** eerst het herpositioneren (treden 1–3), de statistieken, de data, het MLP en de evaluatie; teams als terugval (A2-14 t.e.m. A2-23) daarna als er tijd is, anders als gemotiveerde verbetering met deze meting als argument. Reden: het leerdeel (6 punten) en de evaluatie (4 punten) bestaan nog niet, en de deadline is vanavond; teams voegen in deze data alleen snelheid toe bij die 6%, geen dekking.

## 2026-12-11: Bouwstap 9: herpositioneren in de lus, treden 1 en 2 (`moves.py`, `emergency/positioning/`)

**Prompt:** "go next" (en de keuze "Eerst leren", A2-47)

**Wat (A2-29, A2-30):**
- **`emergency/allocation/moves.py`:** `Move` (responder, route, vertrek, verwachte aankomst per knoop). `start_move` volgt de snelste route; `position(move, nu)` = de volgende knoop waar hij kan stoppen en wanneer hij daar is (de huidige weg wordt afgereden); `cut(move, nu)` = het stuk dat gereden is tot die knoop.
- **`emergency/positioning/`:** het verwisselbare onderdeel. Een beleid krijgt alleen `nu`, de vrije responders (id → knoop) en de vrijgegeven incidenten, en geeft id → wachtknoop terug. Trede 1 `Stay` (niets doen, = A1), trede 2 `Station` (naar de eigen kazerne).
- **In `run_day`:** elke 300 s (na het plannen van die seconde) vraagt de lus het beleid om bestemmingen voor de responders die in dienst zijn en geen werk meer hebben. Een verplaatsing start niet als hij pas na het einde van de dienst zou aankomen (A2-43), niet opnieuw als hij al onderweg is naar dezelfde plek, en wordt afgebroken bij de volgende knoop als de responder een taak krijgt of een andere bestemming. De planner ziet een rijdende responder als `(volgende knoop, tijd daar)`: dezelfde toestand als na een taak, dus `csp.py` verandert niet. `SimulationResult.moves` bevat de verplaatsingen zoals ze gereden zijn.

**Tests (`tests/test_positioning.py`, 16, speelgoedwereld met de hand nagerekend):** route en aankomsttijden; geen verplaatsing naar dezelfde of een onbereikbare knoop; positie vóór vertrek, onderweg, precies op een knoop, na aankomst; afbreken; `Stay` = geen beleid; `Station` stuurt een vrije responder naar huis bij de volgende beslissing; een taak onderbreekt de rit bij de volgende knoop en vertrekt van daar; geen verplaatsing als hij pas na het einde van de dienst aankomt, niet uit dienst, niet met werk; niet opnieuw als hij al onderweg is.

**Fouten in mijn eigen tests (3):** (1) een speelgoedwereld waarin C geen uitgaande weg had, terwijl de test verwachtte dat de responder van C naar huis reed; de code had gelijk. Bovendien aanvaardde die test twee uitkomsten met een `or`: nu exact. (2) Na de mutatiecontrole: twee mutanten ontsnapten (een rit herstarten die al onderweg is; responders uit dienst verplaatsen), omdat mijn tests beslisten nadat de rit al aangekomen was en het kazernebeleid gebruikten (een responder uit dienst staat al "aan de kazerne"). Twee scherpere tests toegevoegd (beslissen elke 10 s; een beleid dat iedereen naar C stuurt). (3) In die nieuwe test verwachtte ik vertrek op 60, maar 50 is zelf een beslismoment en de responder is precies dan klaar.

**Mutatiecontrole (scratch-script):** 8 ingebouwde fouten, na de twee extra tests **8/8 opgemerkt**.

**Meting op de gegenereerde dag (420 incidenten; op tijd kritiek/hoog/gemiddeld/laag):**
| trede | revise | kritiek | hoog | gemiddeld | laag | verplaatsingen |
|---|---|---|---|---|---|---|
| 1 blijven staan | nee | 6 | 41 | 73 | 39 | 0 |
| 2 kazerne | nee | **11** | 40 | 74 | 44 | 82 |
| 1 blijven staan | ja (limiet 300) | 12 | 51 | 114 | 57 | 0 |
| 2 kazerne | ja (limiet 300) | **13** | 57 | 115 | 60 | 82 |
Eén dag, dus nog geen conclusie; wel een eerste teken dat waar een vrije responder wacht ertoe doet (de kazernes liggen centraler dan de laatste incidentplek).

**Nog niet:** `moves.json` en de validator die verplaatsingen kent (A2-32, A2-34): met trede 2 keurt de huidige validator routes af die bij een wachtplaats beginnen. Dat is de volgende stap.

**Resultaat:** 1345 tests slagen.

## 2026-12-11: Bouwstap 10: `moves.json` en de validator kent verplaatsingen (`plan_json.py`, `validator.py`)

**Prompt:** "go next"

**Wat (A2-32, A2-34):**
- **`moves.json`** (`move_entries`, `write_moves`): per verplaatsing `responder_id`, `path`, `time` (vertrek). Een afgebroken verplaatsing eindigt op de knoop waar ze stopte. Apart van `plan.json`, zodat dat bestand exact het formaat van de opgave houdt.
- **Validator:** `validate_plan(plan, scenario, wereld, moves=())` en `validate_plan_text(..., moves_text=None)`. Taken en verplaatsingen worden per responder samen nagespeeld in volgorde van vertrek. Voor een verplaatsing gelden P1–P3, P5 (start waar hij is; na een pauze aan de kazerne), T3 (niet vertrekken voor de vorige taak klaar is), D1 (niet uit dienst vertrekken) en W3 (snelste route). De volgende taak start waar de verplaatsing eindigde, en mag pas vertrekken als ze aangekomen is (T3). Nieuwe codes: **M1** (geen lijst / verkeerde vorm, minstens 2 knopen), **M2** (onbekende responder), **M3** (komt niet aan vóór het einde van de dienst, A2-43; aansluitende shifts tellen als één dienst). De planner en de validator gebruiken dezelfde grens: aankomen precies op het einde van de dienst is te laat (de dienst is `[start, einde)`).
- De validator gebruikt nog altijd geen code van de planner: het naspelen van de verplaatsingen is apart geschreven.

**Meting op de gegenereerde dag, trede 2 (kazerne):** zonder revise 82 verplaatsingen (14 afgebroken), met revise (limiet 300) 82 (19 afgebroken). **Met `moves.json`: geldig** (alleen W1 te laat en W2 niemand kan het). **Zonder `moves.json`: ongeldig** (62 resp. 64 × P5): de validator ziet echt het verschil.

**Tests (`tests/test_validator_moves.py`, 21, speelgoedwereld met de hand nagerekend):** het gesimuleerde plan met zijn verplaatsingen is geldig (en zonder `moves.json`: P5 + W4); start op de verkeerde plek; vertrek voor de taak klaar is; een taak die vertrekt voor de verplaatsing aangekomen is (T3, 340 tegen 350); de volgende taak start waar de verplaatsing eindigde; dienstgrenzen (op tijd, precies op het einde, aansluitende shifts, uit dienst + pauze → kazerne); na een pauze start de verplaatsing aan de kazerne; routes (onbekende knoop, geen weg, trager dan de snelste); misvormde verplaatsingen; als tekst (ongeldige JSON).

**Fouten:** (1) mijn eigen fout in de validator, gevonden bij het nalezen vóór de tests: na een verplaatsing werd T3 voor de volgende taak niet meer gecontroleerd (de "eerste taak"-uitzondering sloeg ook toe). Opgelost, en een mutant vangt het nu. (2) Testverwachting: zonder `moves.json` geeft de validator naast P5 ook terecht W4. (3) Mutatiecontrole: de test met aansluitende shifts gaf met en zonder samenvoegen dezelfde uitkomst; een geval toegevoegd waar het verschil maakt.

**Mutatiecontrole (scratch-script):** 11 ingebouwde fouten, na de extra test **11/11 opgemerkt**.

**Resultaat:** 1366 tests slagen.

## 2026-12-11: Bouwstap 11: zones, de gedeelde regel en trede 3 (`positioning/zones.py`, `positioning/rule.py`)

**Prompt:** "go next"

**Wat (A2-38, A2-43, A2-26 trede 3):**
- **Zones (`make_zones`):** k-medoids met k = 6 op de symmetrische verwachte reistijd ((heen + terug) / 2), alleen publieke data. Om de beurt: elke knoop naar zijn dichtste medoid, elke medoid vervangen door de beste knoop van zijn zone, tot niets verandert. Dat is een lokaal optimum, dus 50 herstarts (vaste seed) en de beste wordt gehouden. De medoid is de wachtknoop van de zone. Op de meegeleverde stad: 0,1 s, gemiddeld **147 s** van een knoop naar zijn wachtknoop (1 herstart: 150 s). In stuk 10 stond 140 s: dat was gemeten met het A1-verkeer ("initial"); met het stationaire verkeer (A2-8) zijn de ritten langer (nagerekend: met "initial" geeft deze code 139 s).
- **De gedeelde regel (`ZoneRule`), voor de treden 3, 4 en 5 dezelfde (alleen de voorspelling verschilt):** elke 5 min, per dienst (ambulance, politie, brandweer) apart: (1) de vrije responders van die dienst worden over de zones verdeeld in verhouding tot de voorspelling, met **D'Hondt** (zoals zetels bij Belgische verkiezingen; gelijkspel → laagste zone); (2) responders worden aan die plaatsen gekoppeld met de **kleinste totale rijtijd**, exact (dynamisch programmeren over hoeveel plaatsen per zone al bezet zijn; ≤ 10 responders per dienst, dus klein). Wie al in de zone zit die hij krijgt, kost 0 en blijft staan (geen ritten om twee responders te ruilen). Een voorspelling van overal 0 = geen informatie: niemand rijdt.
- **Trede 3 (`Persistence`):** de voorspelling voor de volgende 30 min = het aantal vrijgegeven incidenten per zone in de laatste 30 min (venster `(nu − 1800, nu]`).
- numpy is (nog) niet geïnstalleerd: deze stap gebruikt alleen de standaardbibliotheek.

**Tests (`tests/test_rule.py`, 23):** D'Hondt (het schoolvoorbeeld 100k/80k/30k/20k, 8 zetels → 4/3/1/0, en gelijkspel); de toewijzing is optimaal tegen brute kracht (300 willekeurige gevallen, ook met onbereikbare zones); zones zijn een lokaal optimum (elke medoid is de beste knoop van zijn zone, elke knoop zit bij zijn dichtste medoid), deterministisch, de beste herstart wordt gehouden, k = aantal knopen geeft 0; het venster van persistentie (precies 30 min oud telt niet, nog niet vrijgegeven telt niet); de regel met de hand op de speelgoedwereld (7 gevallen + een geval waarin ruilen goedkoper lijkt maar niet mag); trede 3 op een gegenereerde dag: geldig plan met verplaatsingen, en **niet vooruitkijken** (de dag afgekapt op T = 4 u geeft dezelfde taken en hetzelfde gereden stuk van de verplaatsingen tot T).

**Fouten:** (1) een slordig testgeval voor D'Hondt (een `if` die de verwachting overschreef), rechtgezet. (2) Mutatiecontrole: twee mutanten ontsnapten ("0 kost in de eigen zone" weg; "de eerste herstart houden"), omdat geen enkele test een geval had waarin dat iets veranderde. Twee scherpere tests toegevoegd.

**Mutatiecontrole (scratch-script):** 13 ingebouwde fouten, na de twee extra tests **13/13 opgemerkt**.

**Meting op 8 validatiedagen (scratch, node-limiet 300, % op tijd; alle 48 plannen geldig volgens de validator):**
| | revise | kritiek | hoog | gemiddeld | laag | verplaatsingen/dag | rijuren/dag | kritiek beter/slechter dan 1 |
|---|---|---|---|---|---|---|---|---|
| 1 blijven staan | nee | 21,4 | 35,5 | 56,8 | 74,8 | 0 | 0 | – |
| 2 kazerne | nee | 20,0 | 37,4 | 58,0 | 75,5 | 89 | 8,8 | 3 / 4 |
| 3 persistentie | nee | **23,2** | 38,8 | 58,3 | 75,2 | 249 | 26,3 | 5 / 3 |
| 1 blijven staan | ja | 25,2 | 51,2 | 78,2 | 83,7 | 0 | 0 | – |
| 2 kazerne | ja | 24,4 | 52,6 | 77,7 | 83,9 | 92 | 9,2 | 2 / 5 |
| 3 persistentie | ja | **28,4** | 53,9 | 79,5 | 82,4 | 254 | 26,7 | 5 / 3 |

**Wat we hieruit (nog niet) besluiten:**
- Trede 3 haalt gemiddeld 2–3 procentpunt meer kritieke incidenten op tijd dan blijven staan, maar wint maar op 5 van de 8 dagen: nog geen duidelijk verschil. De echte vergelijking (meer dagen, gepaarde verschillen met betrouwbaarheidsinterval) is voor de evaluatiestap (A2-44).
- **Terug naar de kazerne is níét beter** dan blijven staan op deze 8 dagen, terwijl het op die ene trainingsdag (bouwstap 9) wel zo leek: een goed voorbeeld waarom één dag niets bewijst.
- Trede 3 rijdt veel: ±250 verplaatsingen en 26 rijuren per dag (het "heen-en-weer" uit A2-43). Een drempel komt er alleen als hij op validatiedagen helpt; dat beslissen we na het MLP, met dezelfde regel voor treden 3 en 4.
- Revise helpt bij elke trede veel meer (+4–5 pp kritiek, +15 pp hoog) dan de keuze van de wachtplaats.
- Slechts ±25% van de kritieke incidenten is op tijd: de dag is zwaar voor 30 responders. Dat begrenst hoeveel herpositioneren kan winnen.

**Resultaat:** 1389 tests slagen.

## 2026-12-11: Bibliotheken voor het leerdeel geïnstalleerd (A2-42)

**Prompt:** "Ja, installeer" (op de vraag of numpy en scikit-learn met pip geïnstalleerd mochten worden).

**Wat:**
- Het systeem-Python (3.14) is "externally managed": pip mag daar niet in installeren. Daarom een **eigen omgeving `.venv/`** in de repo (niet in git, zie `.gitignore`), zonder iets aan het systeem te veranderen.
- Geïnstalleerd: numpy 2.5.5, scipy 1.18.1, scikit-learn 1.10.0, joblib 1.6.0 (en pytest 9.2.0 in de omgeving).
- **Versies vastgezet** voor reproduceerbaarheid: in `pyproject.toml` (`dependencies`) en de volledige lijst in `requirements.txt` (`pip freeze`).
- Opzetten op een andere machine: `python3 -m venv .venv`, `.venv/bin/python -m pip install -r requirements.txt`, tests met `.venv/bin/python -m pytest`.

**Controle:** alle 1389 tests slagen ook in de nieuwe omgeving; een klein MLP leert een lineair verband (R² = 0,99).

## 2026-12-11: README bijgewerkt voor andere gebruikers

**Prompt:** "ik heb gepushed, go next. vergeet zeker niet deze dingen te vermelden in een readme ofzo voor andere users"

**Wat (`README.md`):** het deel "Requirements" zei nog "alleen de standaardbibliotheek". Nu: installatie met een eigen `.venv` (waarom: het systeem-Python is "externally managed"), `requirements.txt`, Windows-variant, alle commando's met `.venv/bin/python`. Nieuw deel "Assignment 2 (work in progress)": wat er nieuw is, de officiële map `generator/` (ongewijzigd), dagen genereren naar `data/` (nooit naar `Scenarios/`), `run_day` met `Replay`/`FromGenerator`, beleid voor vrije responders, `moves.json`; eerlijk vermeld dat `run.py` nog alleen A1 draait. Projectstructuur en tests aangepast. De generatorcommando's zelf uitgeprobeerd: vanuit `generator/` met `../.venv` geeft Python waarschuwingen, dus de README draait ze vanuit de root.

## 2026-12-11: Bouwstap 12: de data voor de voorspeller (`emergency/learning/`)

**Prompt:** zelfde ("go next")

**Wat (A2-39, A2-40, A2-41):**
- **`features(t, vrijgegeven, zones)`** (31 getallen): per zone het aantal incidenten in de vensters 0–10, 10–30 en 30–60 min vóór t (18); het uur als one-hot (12); het tempo tot nu (incidenten per verstreken halfuur, 0 op t = 0). **De functie negeert zelf elk incident met tijdstip na t**: ze kan per constructie niet vooruitkijken, wat je haar ook geeft. Dezelfde functie dient straks in de simulatie.
- **`target(t, ...)`** (6 getallen): per zone het aantal incidenten in (t, t + 1800].
- **`day_examples`:** één voorbeeld elke 300 s (t = 0 … 42900, 144 per dag), dezelfde momenten als de beslissingen over herpositioneren.
- **`generated_day` / `load_days`:** de dagen rechtstreeks uit de officiële generator (training en validatie seed 42, evaluatie seed 73, zoals de README van de opdracht), zonder simulator (de stroom reageert niet op ons beleid). Een split blijft per dag gegroepeerd (dagen × 144 × kolommen), zodat vroegtijdig stoppen en evalueren op hele dagen kunnen.

**Tests (`tests/test_learning_data.py`, 15):** de vensters met de hand (randen 599/600/1799/1800/3599/3600 s, een incident na t telt niet); uur-one-hot aan de randen; tempo 0 op t = 0; het doelvenster (t zelf niet, t + 1800 wel); 31 namen = 31 invoeren; **niet vooruitkijken** (hele dag = afgekapte dag, voor alle 144 tijdstippen); **online = offline** (de invoer uit `release_until` in de lus = de trainingsrij); **kruiscontrole:** het doel op t = de vensters 0–30 min van de invoer op t + 30 min; vormen; reproduceerbaar; splits verschillen; evaluatiedagen = seed 73.

**Fout in mijn test:** "splits verschillen" had weer een `or` (zelfde fout als in bouwstap 9), nu exact.

**Mutatiecontrole (scratch-script):** 10 ingebouwde fouten (incidenten na t gebruiken, vensters aan de andere kant gesloten, uur verschoven, tempo per uur, doelvenster met t of zonder t + 30 min, voorbeelden verschoven, volgorde zone/venster omgewisseld, evaluatie met seed 42, split genegeerd) → **10/10 opgemerkt**.

**De dataset (scratch):** 96 training + 24 validatie in 6,3 s; 13 824 trainings- en 3 456 validatievoorbeelden. Gemiddeld doel per zone 1,7–3,6 incidenten per halfuur. Eerste maatstaf, MSE per zone en halfuur op de 24 validatiedagen:
| voorspeller | MSE |
|---|---|
| uniform (gemiddelde per zone van de training) | 9,23 |
| persistentie (laatste 30 min = trede 3) | **10,12** (slechter dan uniform) |
| uurtabel (gemiddelde per zone per uur) | 8,94 |
| lineaire regressie (31 invoeren) | **6,29** |

**Wat dit zegt:**
- Persistentie is als voorspelling slechter dan gewoon het gemiddelde: één halfuur tellen is te ruizig (bij ±3 incidenten per zone is de toevalsvariatie even groot als het signaal). Dat trede 3 toch iets hielp in bouwstap 11, komt dus waarschijnlijk niet van een goede voorspelling.
- Het uur alleen voorspelt weinig. Het lineaire model doet het veel beter (6,3 tegen 8,9): de recente vensters en het tempo van de dag dragen informatie (drukke dagen en uitbarstingen).
- Dit is de lat voor het MLP in de volgende stap: het moet duidelijk beter doen dan 6,29, anders is het lineaire model de eerlijkere keuze (A2-44).
- MSE per dag (uurtabel) varieert van 6,5 tot 11,5: verschillen tussen dagen zijn groot, dus vergelijken gebeurt gepaard per dag.

**Resultaat:** 1404 tests slagen (met `.venv/bin/python -m pytest`).

## 2026-12-11: Bouwstap 13: het MLP trainen en als voorspeller gebruiken (`emergency/learning/model.py`)

**Prompt:** "ik heb gepushed, go next"

**Afwijking van een eerdere keuze, eerst gemeld:** bij het herlezen van A2-43 (stuk 12) staat dat de regel responders koppelt door "telkens het paar met de kortste reistijd" te nemen (gretig). Bouwstap 11 doet dat **exact** (kleinste totale reistijd, dynamisch programmeren), en ik heb dat daar niet als afwijking vermeld. Waarom exact: gretig kan een slechte totale verdeling geven (de eerste neemt de plek die voor een tweede veel belangrijker was), en exact is hier goedkoop (≤ 10 responders per dienst) en met brute kracht getest. De student beslist of dit zo blijft; gretig terugzetten is één functie.

**Wat (A2-42):**
- **`fit_mlp`:** `MLPRegressor` met één verborgen ReLU-laag, lineaire uitvoer (6 zones), kwadratisch verlies, `sgd` met minibatches van 64, constante learning rate (momentum 0,9 = standaard van scikit-learn), L2 via `alpha`, vaste seed. **Eigen vroegtijdig stoppen:** na elk epoch (één keer door alle trainingsvoorbeelden) de fout op de validatiedagen meten, de gewichten van het beste epoch bewaren (kopie), stoppen na 20 epochs zonder verbetering. De ingebouwde `early_stopping` niet (die mengt voorbeelden van dezelfde dag, A2-41). De fout per epoch (training en validatie) wordt teruggegeven: dat is de leercurve.
- **Normalisatie:** `StandardScaler`, alleen op de trainingsdagen.
- **`fit_linear`:** `LinearRegression` op dezelfde invoer: de maatstaf of de verborgen laag iets toevoegt.
- **`Forecaster`:** invoer → scaler → model → negatieve voorspellingen op 0. Het is aanroepbaar als `(nu, vrijgegeven) → 6 getallen`, dus het past rechtstreeks in de gedeelde regel van bouwstap 11: **trede 4 = `ZoneRule(…, forecaster)`**. Opslaan: `.joblib` (scaler + model) en een leesbare `.json` (wachtknopen van de zones, instellingen, seed, beste epoch, validatiefout, gebruikte dagen). Laden weigert als de zones niet dezelfde zijn.

**Gevonden fout (door een test):** scikit-learn gooit zelf een `ValueError` zodra de gewichten niet meer eindig zijn. Mijn controle op NaN kwam daardoor nooit aan de beurt, en een training die pas na enkele epochs ontspoort zou volledig crashen in plaats van het beste epoch te houden (in de rastervergelijking met learning rate 0,03 had dat de hele run kunnen stoppen). Nu: ontsporen = stoppen met het beste epoch tot dan; ontspoort al het eerste epoch → een duidelijke fout.

**Tests (`tests/test_learning_model.py`, 10, synthetische data, nooit het getrainde MLP, A2-37):** fout met negatieve voorspellingen op 0; het teruggegeven model is dat van het beste epoch en training stopt precies `patience` epochs later; de scaler ziet alleen de training; reproduceerbaar per seed (andere seed → ander model); ontsporen in het eerste epoch → fout, later → beste epoch blijft; het MLP verslaat het lineaire model op een niet-lineair verband; negatieve voorspellingen worden 0 (nepmodel); de voorspeller = de pijplijn op `features`, opslaan + laden geeft dezelfde voorspellingen, andere zones → geweigerd; trede 4 op een gegenereerde dag geeft een geldig plan.

**Mutatiecontrole (scratch-script):** 9 ingebouwde fouten; eerst ontsnapte "negatieve voorspellingen gebruiken" (het getrainde netje voorspelde toevallig nooit iets negatiefs); test met een nepmodel toegevoegd → **9/9 opgemerkt**.

**Eerste trainingen (scratch, 96 training / 24 validatie, seed 0, één run per instelling, dus nog geen keuze):**
| model | validatie-MSE | beste epoch / gelopen | tijd |
|---|---|---|---|
| lineair | 6,29 | – | – |
| MLP 16 neuronen, lr 0,01 | 5,74 | 30 / 50 | 1 s |
| MLP 32, lr 0,003 | 5,36 | 14 / 34 | 1 s |
| MLP 32, lr 0,01 | **5,30** | 94 / 114 | 3 s |

Het MLP is duidelijk beter dan het lineaire model (5,3 tegen 6,3): de verborgen laag voegt iets toe. Training is snel, dus de volledige rastervergelijking, 5 seeds en de leercurve over het aantal dagen kunnen zonder probleem. Opvallend: lr 0,003 stopt al bij epoch 14; mogelijk is geduld 20 te kort voor een kleine learning rate (na te kijken in de leercurven van de volgende stap).

**Resultaat:** 1414 tests slagen.

## 2026-12-11: Keuze A2-43 aangepast: exacte koppeling (beslist door de student)

**Prompt:** "waarom de vraag?" en daarna "Exact blijft, pas het logboek aan en go next"

**Aanpassing van A2-43 ("wie waarheen"):** responders worden aan de plaatsen per zone gekoppeld met de **kleinste totale reistijd** (exact), niet meer "telkens het paar met de kortste reistijd" (gretig). Wie al in een zone staat die een plaats krijgt, kost nog altijd 0 en blijft staan.

**Waarom:** exact is nooit slechter dan gretig (gretig kan een plaats geven aan de eerste responder die voor een tweede veel belangrijker was); met ≤ 10 responders per dienst is het even snel; het is getest tegen brute kracht (bouwstap 11). Zo vertellen het logboek (A2-43, met verwijzing) en de code weer hetzelfde.

**Waarom eerst gevraagd:** de code week af van een vastgelegde keuze, en die keuzes moeten jullie bij de verdediging kunnen uitleggen. Een stille afwijking tussen logboek en code is daar een risico.

## 2026-12-11: Bouwstap 14: het trainingscommando (`train.py`) en het bevroren model (`models/`)

**Prompt:** "Exact blijft, pas het logboek aan en go next"

**Wat (A2-42):** één commando, `.venv/bin/python train.py` (±1 min):
- **Raster** (vooraf vastgelegd): verborgen neuronen 8/16/32/64 × learning rate 0,003/0,01/0,03 × L2 0/0,001 = 24 instellingen, elk met seed 0, op 96 trainings- en 24 validatiedagen. **Keuze = laagste validatiefout.**
- **Bewaard model = de gekozen instelling met seed 0**, niet de beste van meerdere seeds (geen keuze op geluk). De spreiding over 5 seeds wordt apart bewaard.
- Ook: de leercurve per epoch (training en validatie), de leercurve over het aantal trainingsdagen (¼, ½, alles; MLP en lineair), en het lineaire model als vergelijking.
- Uitvoer: `models/forecaster.{joblib,json}` en `models/linear.*` (de `.json` met instellingen, seed, beste epoch, gebruikte dagen, het commando en de versies van Python/numpy/scikit-learn); `results/training_{grid,seeds,epochs,days}.csv`. De evaluatiedagen worden nergens geladen (getest).

**Tests (`tests/test_train.py`, 3, met een klein raster op 4 + 2 dagen):** de laagste validatiefout wordt gekozen; seed 0 wordt bewaard, ook als een andere seed beter is (in de test is dat zo, en de test controleert dat eerst); curves en lineair model worden geschreven; alleen trainings- en validatiedagen worden geladen. **Mutatiecontrole:** 5 ingebouwde fouten (slechtste kiezen, beste seed bewaren, evaluatiedagen gebruiken, punt van de dagcurve vergeten, raster met andere seed); eerst ontsnapte "beste seed bewaren" omdat seed 0 in de test toevallig de beste was → meer seeds in de test en een controle dat een andere seed beter is → **5/5 opgemerkt**.

**Resultaat van de training (validatie-MSE per zone en halfuur; lineair 6,29, uurtabel 8,94):**
- Raster: beste **32 neuronen, lr 0,01, L2 0: 5,30** (beste epoch 94 van 114). Vlak daarachter: 64/0,003 (5,34), 32/0,003 (5,34–5,36). Lr 0,03 is overal slechter (5,7–6,4: te grote stappen); 8 neuronen is te weinig (5,84+). L2 0,001 maakt weinig uit.
- 5 seeds van de gekozen instelling: 5,30 / 5,42 / 5,57 / 5,62 / 5,47 → **gemiddeld 5,48, sd 0,13**. **Kritisch:** seed 0 is toevallig de beste van de 5, en de instelling is met seed 0 gekozen: de 5,30 is dus wat te optimistisch ("winner's curse"). De eerlijke schatting is 5,48 ± 0,13: nog altijd duidelijk beter dan lineair (6,29). De echte, onvertekende toets is de evaluatie op de bevroren evaluatiedagen.
- Leercurve per epoch: training daalt van 5,55 naar 4,75, validatie van 5,96 naar 5,31 en vlakt af; het verschil (±0,55) is matig, geen sterke overfitting.
- **Leercurve over het aantal dagen:** MLP 6,23 (24 dagen) → 5,72 (48) → 5,30 (96); lineair blijft ±6,3. Omdat de curve nog daalde, extra gemeten (scratch, 3 seeds, zelfde instelling): 96 dagen gemiddeld 5,43, **192 dagen 5,37, 288 dagen 5,37**. Na 96 dagen is de winst kleiner dan de spreiding tussen seeds: **96 trainingsdagen volstaan** (zoals het voorbeeld in de opdracht; A2-41 is hiermee afgerond).

**Bewaard:** `models/forecaster.*` (40 kB) en `results/training_*.csv` horen bij het bevroren model en gaan mee in git.

**README:** het trainingscommando, wat het schrijft, en `train.py`, `models/` en `emergency/learning/` in de projectstructuur.

**Resultaat:** 1417 tests slagen.

## 2026-12-11: Bouwstap 15: de evaluatieladder (`ladder.py`, `emergency/evaluation/ladder.py`, `learning/baselines.py`)

**Prompt:** "ik heb gepushed, go next"

**Wat (A2-30, A2-44):**
- **Trede 3b, `HourTable`:** de gemiddelde aantallen per zone in het volgende halfuur, per uur van de dag, over de 96 trainingsdagen (gebruikt geen vrijgegeven incidenten). **Trede 5, `Oracle`:** het echte aantal in (nu, nu + 1800], dus de toekomst: alleen een meetlat (wat een perfecte voorspelling met dezelfde regel oplevert), nooit een deel van het systeem.
- **`day_statistics`:** per (dag, trede) op tijd per prioriteit (hoofdcijfer, vooraf vastgelegd: kritiek, dan hoog …), onbehandeld, gemiddelde responstijd (aankomst − vrijgave), verplaatsingen en hun rijuren, overuren.
- **`paired`:** per dag het verschil nieuw − oud, gemiddelde met 95%-interval (t-verdeling, steekproef-sd), aantal dagen beter/slechter (gelijk telt als geen van beide).
- **`ladder.py`:** alle treden op exact dezelfde dagen, met dezelfde planner (revise, node-limiet 300); elk plan + verplaatsingen door de validator; één CSV-rij per (dag, trede) in `results/ladder_<split>.csv`, samenvatting in `results/ladder_validation.txt`. Exit 1 als een plan ongeldig is.

**Tests (`tests/test_ladder.py`, 10):** uurtabel met de hand (gemiddelde over dagen, uurgrenzen, laatste uur); orakel ziet ook niet-vrijgegeven incidenten; statistieken van een dag met de hand (op tijd, te laat, onbehandeld, responstijd, rijuren, overuren na het einde van de dienst); lege dag; gepaard met de hand (verschillen 2, 3, 2, 3 → 2,5 [1,58; 3,42]), gelijke dagen, foute invoer; het commando op 2 dagen (CSV-vorm, trede 1 heeft geen verplaatsingen, alleen vergelijkingen van gedraaide treden). **Fouten in mijn test:** een assertie eindigde op `or True` (kon nooit falen) en een `__dict__`-truc; rechtgezet. **Mutatiecontrole:** 10 ingebouwde fouten; "trede 1 is kazerne" ontsnapte eerst → controle op 0 verplaatsingen → **10/10 opgemerkt**.

**Resultaat op 24 validatiedagen** (gemiddeld per dag; 57,5 kritieke incidenten per dag; **0 van 144 plannen ongeldig**):
| trede | kritiek op tijd | hoog | gemiddeld | laag | onbehandeld | responstijd (s) | verplaatsingen | rijuren | overuren |
|---|---|---|---|---|---|---|---|---|---|
| 1 blijven staan | 12,33 | 58,75 | 124,67 | 58,38 | 7,75 | 1762 | 0 | 0 | 9,9 |
| 2 kazerne | 12,42 | 58,46 | 124,62 | 58,92 | 7,71 | 1743 | 91 | 8,9 | 9,8 |
| 3 laatste 30 min | 12,88 | 61,29 | 126,21 | 58,54 | 7,12 | 1679 | 255 | 26,9 | 9,4 |
| 3b uurtabel | 13,08 | 60,46 | 125,04 | 59,04 | 7,67 | 1720 | 175 | 18,6 | 9,7 |
| **4 MLP** | **13,79** | **61,83** | 126,21 | 58,50 | 6,96 | 1682 | 251 | 26,3 | 9,7 |
| 5 orakel | 15,04 | 62,83 | 127,08 | 59,42 | 6,88 | 1633 | 253 | 26,8 | 9,4 |

Gepaard, kritiek op tijd per dag (95%-interval; dagen beter/slechter):
- 4 vs 1: **+1,46 [−0,08; +3,00]**, 15/8 · 4 vs 2: +1,38 [+0,01; +2,74], 17/5 · 4 vs 3: +0,92 [−0,12; +1,96], 15/9 · 4 vs 3b: +0,71 [−0,41; +1,83], 15/7 · 5 vs 4: +1,25 [−0,06; +2,56], 14/6 · 3 vs 1: +0,54 [−0,99; +2,08], 11/11.
- Bijcijfers 4 vs 1: hoog op tijd **+3,1 [+1,3; +4,9]**, responstijd **−80 s [−123; −37]** (beter op 21 van 24 dagen). 4 vs 3: hoog +0,5 [−1,2; +2,3], responstijd +3 s [−31; +38]. 5 vs 4: responstijd −49 s [−81; −17].

**Wat we hieruit (voorzichtig) lezen, op validatie:**
- De volgorde loopt zoals verwacht: blijven staan ≈ kazerne < laatste 30 min ≈ uurtabel < MLP < orakel. Het MLP is de beste niet-orakel-trede op het hoofdcijfer.
- Maar de winst is klein tegenover de dag-tot-dag-schommeling: voor kritiek bevat het interval van 4 vs 1 nog net 0. Op hoog en op responstijd is de winst van 4 tegen 1 wel duidelijk.
- Het orakel haalt nog +1,25 bovenop het MLP: een betere voorspelling zou nog lonen, maar ook een perfecte voorspelling haalt maar ±15 van de 57,5 kritieke incidenten op tijd. **De grootste beperking is capaciteit**, niet het leren: herpositioneren verschuift ±1,5 tot 2,7 kritieke incidenten per dag.
- Het MLP verslaat "laatste 30 min" op de voorspelfout duidelijk (5,3 tegen 10,1), maar in het systeem is 4 vs 3 niet aangetoond: een betere voorspelling vertaalt zich maar deels in betere posities (de regel en D'Hondt dempen het verschil).
- Treden 3, 4 en 5 rijden ±26 uur per dag; de uurtabel (3b) minder (19 u) omdat ze binnen een uur niet verandert.

**Aantal evaluatiedagen (A2-44, nog te beslissen vóór de evaluatie):** spreiding (sd) van het dagverschil: 4 vs 1 = 3,65, 4 vs 3 = 2,47. Om een verschil zo groot als op validatie met 80% kans te zien bij 95%: n ≈ ((1,96 + 0,84) · sd / verschil)² ≈ **49 dagen** (4 vs 1) en ±57 (4 vs 3). Voorstel: **60 evaluatiedagen** (seed 73; ±8,5 min rekenen). Met de 8 dagen uit het voorbeeld van de opdracht zou zo'n verschil bijna nooit aantoonbaar zijn.

**Nog vast te leggen vóór de evaluatie:** het aantal dagen, en de planner-instellingen (revise aan, node-limiet 300 is nog niet op validatie gekozen, A2-23).

**Resultaat:** 1426 tests slagen.

## 2026-12-11: Keuze A2-48: 60 evaluatiedagen (beslist door de student)

**Prompt:** "Ja, 60 dagen"

**A2-48:** de finale evaluatie gebruikt **60 evaluatiedagen** (split `evaluation`, seed 73, dagen 0–59), vastgelegd vóór er één evaluatiedag gedraaid is. Reden: uit de validatieladder (bouwstap 15) is de spreiding van het dagverschil 3,65 (4 vs 1) en 2,47 (4 vs 3); om verschillen zo groot als op validatie met 80% kans aan te tonen (95%-interval) zijn ±49 resp. ±57 dagen nodig. Commando: `.venv/bin/python ladder.py --split evaluation --days 60`. Rekentijd ±8,5 min.

## 2026-12-11: Node-limiet gemeten op validatie (A2-23)

**Prompt:** "done, next" en "ok, laat weten als 2000 klaar is"

**Meting:** `ladder.py --steps 1,4 --node-limit L` op dezelfde 24 validatiedagen (revise aan); limiet 300 uit bouwstap 15. CSV's: `results/node_limit_{1,100,2000}_validation.csv`.
| limiet | trede 1 kritiek | trede 4 kritiek | trede 4 hoog | 4 vs 1 kritiek (95%-interval) | rekentijd per dag per trede |
|---|---|---|---|---|---|
| 1 (gretig) | 10,42 | 12,29 | 52,38 | +1,88 [+0,54; +3,21] | 0,4 s |
| 100 | 11,46 | 13,33 | 60,50 | +1,88 [+0,63; +3,12] | 0,7 s |
| 300 | 12,33 | 13,79 | 61,83 | +1,46 [−0,08; +3,00] | ±1,5 s |
| **2000** | 12,75 | **15,17** | **65,33** | **+2,42 [+1,22; +3,62]** | 8,2 s |

Gepaard op trede 4: 2000 vs 300 kritiek **+1,38 [+0,62; +2,13]** (18/4 dagen), hoog **+3,50 [+1,85; +5,15]** (20/3); 300 vs 100: kritiek +0,46 [−0,80; +1,72]; 300 vs 1: hoog +9,46 [+7,59; +11,32] (24/0).

**Wat dit zegt:**
- Meer zoeken per event loont wel degelijk, en duidelijk. Het vermoeden uit bouwstap 8 ("limiet 300 beter dan 2000", gemeten op één dag) klopt niet: nog een voorbeeld dat één dag niets bewijst.
- Volgens de afgesproken regel (hoogste kritiek op tijd voor trede 4, bij gelijkspel de snelste) wint **2000**. De curve is nog niet afgevlakt.
- De winst van het MLP tegen blijven staan blijft bij elke limiet positief (+1,5 tot +2,4) en is met 2000 het duidelijkst. De conclusie over het leerdeel hangt dus niet af van deze keuze.
- Prijs: 8,2 s per dag per trede, dus de evaluatie (60 dagen × 6 treden) duurt ±50 min.

## 2026-12-11: Keuze A2-49: node-limiet 2000 (beslist door de student)

**Prompt:** "2000 vastleggen"

**A2-49:** de planner gebruikt in de ladder en de evaluatie **node-limiet 2000** per event (revise aan). Gekozen op de 24 validatiedagen volgens de vooraf afgesproken regel (hoogste kritiek op tijd voor trede 4): 2000 doet duidelijk beter dan 300 (+1,38 kritiek per dag [+0,62; +2,13]). `ladder.py` gebruikt nu standaard 2000.

**Eerlijk vermeld:** de curve was bij 2000 nog niet afgevlakt; een hogere limiet (bv. 5000) is niet gemeten. Afweging: rekentijd (2000 = ±50 min voor de evaluatie, 5000 naar schatting ±2 u) tegen een mogelijk kleine extra winst. Mogelijke vraag bij de verdediging ("waarom stopten jullie bij 2000?"): antwoord = rekentijd, en de conclusie over het leerdeel (MLP tegen blijven staan) was bij elke gemeten limiet positief.

**Gevolg:** de validatieladder van bouwstap 15 (alle treden) is gedraaid met limiet 300. De vergelijking van de treden op validatie met limiet 2000 bestaat alleen voor treden 1 en 4 (`results/node_limit_2000_validation.csv`).

## 2026-12-11: Finale evaluatie op 60 evaluatiedagen (A2-44, A2-48, A2-49)

**Prompt:** "Ja, start na commit" (daarna: "is het oke als ik mijn pc lock. tis tijd om te gaan slapen")

**Hoe:** één keer gedraaid, alles bevroren, op commit `01ddb94` (gestart 2026-12-11 02:45, 48 min): `.venv/bin/python ladder.py --split evaluation --days 60` (seed 73, dagen 0–59; revise aan, node-limiet 2000; het MLP uit `models/`). Uitvoer: `results/ladder_evaluation.{csv,txt}`. Daarna de voorspelfout op dezelfde dagen met de bevroren modellen: `results/forecast_evaluation.txt`. Niets is na het zien van deze cijfers aangepast.

**Systeem (gemiddeld per dag, 58,1 kritieke incidenten per dag; 0 van 360 plannen ongeldig):**
| trede | kritiek op tijd | hoog | gemiddeld | laag | onbehandeld | responstijd (s) | verplaatsingen | rijuren | overuren |
|---|---|---|---|---|---|---|---|---|---|
| 1 blijven staan | 13,95 | 61,13 | 124,90 | 58,92 | 7,30 | 1718 | 0 | 0 | 9,6 |
| 2 kazerne | 13,80 | 62,33 | 124,57 | 59,42 | 7,38 | 1717 | 91 | 9,0 | 9,6 |
| 3 laatste 30 min | 14,00 | 63,78 | 126,27 | 59,47 | 6,63 | 1664 | 264 | 27,6 | 9,6 |
| 3b uurtabel | 14,80 | 64,08 | 125,95 | 59,68 | 6,98 | 1661 | 179 | 18,9 | 9,6 |
| **4 MLP** | **15,50** | **65,42** | **126,83** | 59,32 | **6,15** | **1637** | 260 | 27,1 | 9,5 |
| 5 orakel | 16,22 | 66,28 | 127,23 | 60,28 | 6,25 | 1606 | 260 | 27,7 | 9,4 |

**Gepaard, hoofdcijfer kritiek op tijd per dag (95%-interval; dagen beter/slechter):**
- **4 vs 1: +1,55 [+0,70; +2,40]**, 37/16 · **4 vs 2: +1,70 [+0,88; +2,52]**, 40/13 · **4 vs 3: +1,50 [+0,74; +2,26]**, 36/14
- 4 vs 3b: +0,70 [−0,07; +1,47], 28/19 (niet aangetoond) · 5 vs 4: +0,72 [−0,05; +1,48], 33/20 (niet aangetoond) · 3 vs 1: +0,05 [−0,83; +0,93], 25/28

**Bijcijfers, 4 vs 1:** hoog +4,28 [+2,60; +5,97]; gemiddeld +1,93 [+0,69; +3,18]; laag +0,40 [−0,33; +1,13]; responstijd **−81 s [−106; −57]** (sneller op 47 van 60 dagen); onbehandeld −1,15 [−1,69; −0,61]. **4 vs 3:** hoog +1,63 [+0,58; +2,69]; responstijd −27 s [−48; −6]; onbehandeld −0,48 [−0,91; −0,06].

**Voorspelling (MSE per zone en halfuur, 60 evaluatiedagen, bevroren modellen):** uniform 8,90 · laatste 30 min 9,94 · uurtabel 8,58 · lineair 6,11 · **MLP 5,42**. Per dag: lineair − MLP +0,69 [+0,57; +0,80] (MLP beter op 55/60 dagen); uurtabel − MLP +3,15 (60/60); laatste 30 min − MLP +4,52 (60/60).

**Conclusies (vooraf vastgelegd hoofdcijfer, één evaluatie):**
1. **Ons systeem (trede 4) doet het aantoonbaar beter dan de baseline** (blijven staan = aangepast A1-model): +1,55 kritieke incidenten op tijd per dag, het interval bevat 0 niet. Ook beter dan terug naar de kazerne en dan "laatste 30 min". Op hoog, gemiddeld, responstijd en onbehandeld ook duidelijk beter.
2. **Het geleerde deel draagt bij:** zelfde regel, alleen de voorspelling verschilt. 4 vs 3 (+1,50, aangetoond) toont dat een betere voorspelling dan "laatste 30 min" betere posities geeft. Tegen de uurtabel (3b) is het verschil (+0,70) niet aangetoond: een groot deel van de winst komt al van "weten wanneer en waar het gemiddeld druk is".
3. **Het MLP haalt ±2/3 van wat een perfecte voorspelling haalt:** (15,50 − 13,95) / (16,22 − 13,95) = 68%. Het resterende verschil met het orakel (+0,72) is niet aangetoond.
4. **Capaciteit is de grootste beperking:** zelfs met een perfecte voorspelling is maar 16,2 van de 58,1 kritieke incidenten (28%) op tijd. Herpositioneren verschuift ±1,5 per dag; meer winst moet uit capaciteit, teams of de planner komen.
5. **De voorspelfout van het MLP op evaluatie (5,42) ligt dicht bij de eerlijke validatieschatting (5,48 ± 0,13), niet bij de optimistische 5,30** van seed 0: de waarschuwing voor "winner's curse" in bouwstap 14 klopte.
6. "Terug naar de kazerne" (2) en "laatste 30 min" (3) zijn niet beter dan blijven staan: herpositioneren helpt alleen met een goede voorspelling.
7. Prijs: trede 4 rijdt ±27 uur per dag extra (260 verplaatsingen); de overuren veranderen niet.

**Validatie tegenover evaluatie:** op validatie (limiet 300 voor alle treden) was 4 vs 1 +1,46 [−0,08; +3,00]; op evaluatie met 60 dagen en limiet 2000 +1,55 [+0,70; +2,40]. Zelfde grootte, kleiner interval door meer dagen: de keuze van 60 dagen (A2-48) maakte het verschil aantoonbaar.

## 2026-12-11: Bouwstap 16, `run.py` voor één dag van Assignment 2 (A2-30, A2-35, A2-36)

**Prompt:** "ik heb gepushed, go next"

**Waarom nu:** de opdracht zegt dat de bestaande uitvoerformaten en indienprocedure blijven gelden. `run.py` kon nog alleen een A1-scenario plannen. Een lezer die ons systeem op één gegenereerde dag wil draaien, moest dus de ladder gebruiken. Dit gaat vóór de Monte Carlo (A2-45): zonder dit is ons systeem niet met het gewone commando te draaien.

**Wat:**
- **Herkenning:** een map met `shifts.csv` (elke map van de generator) is een A2-dag; de A1-scenario's (zonder `shifts.csv`) draaien exact zoals vroeger (bestaande tests ongewijzigd). Afgewezen: een aparte vlag `--a2`. Die kan je vergeten, en dan zou een A2-dag in één keer als A1 gepland worden, met alle toekomstige incidenten gekend: een lek.
- **A2-dag:** `run_day` met vrijgave (`Replay`), revise aan, node-limiet 2000 (A2-49), en standaard het bevroren MLP met de zone-regel (trede 4 = ons systeem). `--policy stay|station|last30|hours|mlp` kiest trede 1, 2, 3, 3b of 4. Het orakel (trede 5) wordt niet aangeboden: het is een meetlat en geen systeem. Schrijft `plan.json`, `moves.json` en `statistics.txt`; plan en verplaatsingen worden samen teruggelezen en gevalideerd.
- **`statistics.txt`:** het A1-blok (zelfde definities) plus de dagcijfers van de ladder: onbehandeld, verplaatsingen en rijuren, overuren, en het aantal events waar de node-limiet bereikt werd. Die honderden waarschuwingen ("node limit reached") worden nu één getal.
- **`--samples`** (Monte Carlo van een vast plan, A1) wordt voor een A2-dag geweigerd (exitcode 2): het plan reageert op wat er tijdens de dag gebeurt, dus een vast plan in een andere wereld naspelen klopt niet (A2-45).

**Controle:** validatiedag 0 met `run.py` geeft exact de rij van trede 4 in `results/node_limit_2000_validation.csv`:

| | Waarde |
|---|---|
| Kritiek op tijd | 19/45 |
| Hoog | 63 |
| Gemiddeld | 134 |
| Laag | 56 |
| Onbehandeld | 1 |
| Responstijd | 1219,0 s |
| Verplaatsingen | 277 (28,48 h) |
| Overuren | 11,19 h |

Plan geldig; ±7 s per dag.

**Tests (`tests/test_run_a2.py`, 14):** de dag is validatiedag 0, afgekapt tot de eerste 40 incidenten (een echte stad, echte shifts en echte vrijgave, maar kort).
- Herkenning aan `shifts.csv`.
- Standaard = MLP: plan + verplaatsingen geldig, instellingen in de tekst.
- De bestanden zijn exact die van een rechtstreekse `run_day` met dezelfde instellingen.
- Elke `--policy` geeft het juiste beleid en de juiste voorspelling. De uurtabel is vervangen door een stand-in, anders worden 96 trainingsdagen gegenereerd.
- `--no-revise` komt echt bij de planner.
- Het aantal keren dat de node-limiet bereikt werd, is juist en die regels worden niet meer afgedrukt.
- `--samples` en een ontbrekend model geven exitcode 2.
- Een A1-map schrijft geen `moves.json`.
- `--node-limit 0` is een gebruiksfout.

**Eigen fouten (in de tests):**
- Een verkeerde attribuutnaam (`forecast` in plaats van `_forecast`).
- Een stand-in die niet aanroepbaar was.
- Mijn mutatiescript liet bij een fout in het script zelf één mutant (stay ↔ station) in `run.py` staan. Ik heb `run.py` meteen uit de reservekopie teruggezet en vergeleken (`cmp`); het script herstelt nu altijd (`finally`).

**Mutatiecontrole (scratch, 9 fouten in `run.py`):** 8/9 meteen opgemerkt. "revise genegeerd" ontsnapte: de test keek alleen naar de tekst "revise = False". Nu controleert hij wat de planner krijgt → 9/9. Alle tests: **1440 geslaagd**.

**README:** de sectie "One day with `run.py`" (commando, argumenten, waarom `--samples` alleen voor A1 is) vervangt de zin "still to come".

## 2026-12-11: Bouwstap 17, Monte Carlo deel 1: de gesloten lus met een echte wereld (A2-45)

**Prompt:** "Monte Carlo (A2-45)" (keuze tussen Monte Carlo en eerst het verslag)

**Plan voor de Monte Carlo (A2-45), in drie bouwstappen:**
- 17: de gesloten lus;
- 18: het script over dagen × werelden × treden, met gepaarde cijfers;
- 19: de 2×2-test.

**Wat (A2-45):**
- **`emergency/evaluation/truth.py`:**
  - `Truth` = één getrokken wereld (dezelfde trekking als A1, `sample_worlds`) plus de blokkades die al ontdekt zijn. Die gelden voor iedereen.
  - Bij elke ontdekking wordt de reistijdtabel van de planner opnieuw gebouwd zonder die wegen (150 zoekopdrachten, ±0,02 s).
  - `Unit` = één responder die echt rijdt: weg per weg in de getrokken tijd. Aan het begin van een geblokkeerde weg ontdekt hij de blokkade en neemt hij de snelste omweg die de planner gelooft.
  - Kan hij er niet meer geraken, dan gaat het incident terug naar de planner.
  - Vertrekken volgt de diensregels: op max(gepland vertrek, echt vrij), alleen in dienst, en een nieuwe shift start aan de kazerne (A2-10, A2-11).
- **Wat de planner weet** (`Unit.belief`, "gps aan de knopen"):
  - Echte positie en tijd telkens als een responder een knoop bereikt of klaar is.
  - Voor een rit onderweg: het plan, verschoven met de vertraging aan de laatste knoop.
  - Na een omweg: de laatste knoop + de reistijd volgens zijn tabel.
  - Echte reistijden van wegen die nog niet gereden zijn, kent hij niet.
- **`emergency/evaluation/closedloop.py`, `run_closed`:**
  - Dezelfde lus als `run_day` (revise aan), maar de responders rijden in de echte wereld.
  - De planner plant opnieuw bij een vrijgave (zoals vroeger), en ook bij een ontdekte blokkade of een incident dat niet meer bereikbaar is.
  - Na 43200 s loopt de dag door tot iedereen klaar is (geen vrijgaven en geen herpositioneren meer).
  - Uitkomst: wat echt gereden is (taken met echte aankomsten, verplaatsingen), zodat `day_statistics` ongewijzigd telt wat in de werkelijkheid op tijd was.

**Eigen keuzes binnen A2-45 (nieuw, te verdedigen):**
- **Een onbereikbaar incident gaat terug naar de planner.** A2-45 zegt alleen "mislukt" (voor teams). Het terug aanbieden is eerlijker, want een andere responder kan het misschien wel bereiken. Lukt dat niemand, dan blijft het onbehandeld.
- **Alleen met revise.** Ons systeem gebruikt revise, en zonder revise zou een vertraagd plan niet bijgestuurd worden.
- **`run_day` zelf is niet veranderd.** De bevroren evaluatie blijft dus bit voor bit dezelfde. "Eén simulator met een verwisselbare werkelijkheid" wordt bewezen met een test: met de verwachte wereld als werkelijkheid (`expected_sample`) geeft `run_closed` **exact** hetzelfde resultaat als `run_day`. Dat geldt voor alle taken, verplaatsingen, onbehandelde incidenten en waarschuwingen.
  - Gecontroleerd op validatiedag 0 (volledige dag, limiet 300 en 2000, treden 1 en 4).
  - In de tests op een lichtere dag (trede 2 en de regel met "laatste 30 min").
  - Daarvoor zijn de tijden langs een rit `vertrek + (som van de wegen)`, dezelfde optelling als de zoekfunctie. Afrondingsverschillen kunnen de planner dus niet anders laten kiezen.

**Eerste meting (validatiedag 0, 3 getrokken werelden, limiet 2000), kritiek op tijd:**

| Trede | Wereld 0 | Wereld 1 | Wereld 2 | Verwachte wereld |
|---|---|---|---|---|
| 1 (blijven staan) | 13 | 16 | 14 | 14 |
| 4 (MLP) | 18 | 19 | 19 | 19 |

±7 s per (dag, wereld, trede). Nog geen conclusie: dat is bouwstap 18.

**Eigen fout, gevonden door de gelijkheidstest:** bij het vertrekken gaf ik `max(vrij, gepland vertrek)` als "vrij vanaf" door. Een responder die vóór een nieuwe shift al vrij was, vertrok daardoor niet van de kazerne, terwijl de planner dat wel aannam (A2-11). Nu krijgt `earliest_departure` het echte "vrij vanaf" en het geplande vertrek apart. Daarna was alles exact gelijk.

**Tests (`tests/test_closedloop.py`, 18):**
- Bij de echte wereld:
  - De verwachte wereld is wat de planner gelooft.
  - De responder rijdt het geplande pad in echte tijden.
  - Hij wacht op het geplande vertrek en op vrij zijn.
  - Wat de planner ziet: het plan verschoven met de vertraging, en na een omweg zijn tabel.
  - Een blokkade wordt aan het begin van de weg ontdekt, gedeeld en vermeden, en de tabel verandert.
  - Een onbereikbaar incident gaat terug.
  - Een nieuwe shift start aan de kazerne; zonder shift gaat het incident terug.
  - Een onderbroken verplaatsing stopt aan de volgende knoop (of aan de knoop waar hij precies is); een verplaatsing die nog niet vertrokken is, vervalt; de planner ziet een vertraagde verplaatsing.
- Bij de gesloten lus:
  - De verwachte wereld geeft exact `run_day`.
  - Een ontdekte blokkade wordt gemeld, de planner plant opnieuw zonder vrijgave (gecontroleerd met een spion op de planner), en de omweg wordt gereden.
  - Een mislukt incident wordt opnieuw gepland en een volgende taak krijgt een nieuwe route.
  - Een onbereikbaar incident eindigt onbehandeld.

**Eigen fout in een test:** een eerste versie van "plant opnieuw zonder vrijgave" testte eigenlijk de omweg van de responder zelf. Ik heb hem vervangen door een geval waarin de planner zelf een nieuwe route kiest.

**Mutatiecontrole (scratch-script, 13 fouten):** eerst 10/13. Ontsnapt waren:
- wat de planner ziet tijdens een omweg;
- de vertraging bij een verplaatsing;
- het doel van een onderbroken verplaatsing.

Ik heb drie gerichte tests toegevoegd → **13/13**. Alle tests: **1458 geslaagd**.

**Omvang:** 332 regels code + 205 testregels: iets boven de afgesproken ±200, omdat de echte wereld en de lus alleen samen te testen zijn (de gelijkheidstest).

## 2026-12-11: Bouwstap 18, Monte Carlo deel 2: script en resultaten (A2-45)

**Prompt:** "Ja, bouwstap 18"

**Wat:** `montecarlo.py` (root).
- **Werelden:** per (dag, wereld k) één getrokken wereld met seed `1000·dag + k`. De seed hangt alleen af van (dag, k): **common random numbers**, dus elke trede rijdt in exact dezelfde werelden.
- **Wat de cijfers betekenen:** de dagcijfers van de ladder (`day_statistics`), maar "op tijd" is nu de echte aankomst in de getrokken wereld.
- **Vergelijking:** eerst per dag middelen over de werelden, dan het gepaarde interval over de dagen. Werelden van dezelfde dag zijn niet onafhankelijk (A2-45).
- **Uitvoering:** parallel over (dag, wereld) met `multiprocessing` (20 kernen). Elk proces laadt zelf de stad, de zones en het bevroren MLP.
- **Ter vergelijking** worden ook de cijfers van dezelfde dagen in de verwachte wereld getoond (uit `results/ladder_evaluation.csv`).

**Tests (`tests/test_montecarlo_a2.py`, 12):**
- de seed is uniek per (dag, wereld);
- elke trede heeft het juiste beleid;
- elke trede krijgt exact dezelfde getrokken wereld en de gekozen node-limiet;
- er wordt eerst per dag gemiddeld (met de hand nagerekend);
- er is één rij per dag, wereld en trede, en ontdekte blokkades worden geteld;
- de verwachte wereld wordt uit de ladder gelezen;
- foute aantallen geven een gebruiksfout.

**Mutatiecontrole (7 fouten):** 7/7 opgemerkt, bv. een andere wereld per trede, botsende seeds, interval over werelden in plaats van dagen. Alle tests: **1470 geslaagd**.

**Run:**
- Commando: `.venv/bin/python montecarlo.py`, op commit `44e55c7` + dit script, alles bevroren.
- Opzet: 10 evaluatiedagen (0–9) × 20 werelden × treden 1, 3, 4, 5. Dat zijn 800 dagen in gesloten lus, in 17 min.
- Uitvoer: `results/montecarlo_evaluation.{csv,txt}` en `results/montecarlo_extra.txt`.
- Er is niets gekozen op deze dagen. De omvang lag vast in A2-45 (10 × 20 × treden 1, 3, 4, 5).

**Resultaten (gemiddeld per dag, 57,9 kritieke incidenten per dag):**

| Trede | Kritiek op tijd (getrokken) | Verwachte wereld (zelfde dagen) | Hoog op tijd | Onbehandeld | Responstijd (s) | Ontdekte blokkades |
|---|---|---|---|---|---|---|
| 1 blijven staan | 12,22 | 13,00 | 58,25 | 5,28 | 1840 | 2,3 |
| 3 laatste 30 min | 13,28 | 13,10 | 61,27 | 4,79 | 1736 | 2,5 |
| 4 MLP (ons systeem) | 14,28 | 14,50 | 62,45 | 4,94 | 1744 | 2,4 |
| 5 orakel | 14,68 | 15,10 | 64,21 | 4,47 | 1687 | 2,5 |

**Gepaard over 10 dagen** (eerst gemiddeld per dag over de 20 werelden), kritiek op tijd:

| Vergelijking | Verschil [95%-interval] | Dagen beter / slechter | Aangetoond? |
|---|---|---|---|
| 4 vs 1 | **+2,05 [+0,51; +3,59]** | 8 / 2 | ja |
| 4 vs 3 | +1,00 [−0,15; +2,15] | 5 / 4 | nee |
| 5 vs 4 | +0,40 [−1,04; +1,84] | | nee |
| 3 vs 1 | +1,05 [−0,58; +2,68] | | nee |

**Bijcijfers 4 vs 1:**
- hoog +4,21 [+2,36; +6,05];
- responstijd −96 s [−129; −64], sneller op 10/10 dagen;
- onbehandeld −0,34 [−0,76; +0,07].

Per wereld is 4 beter dan 1 in 137, gelijk in 13 en slechter in 50 van de 200.

**Kost van de onzekerheid** (getrokken − verwachte wereld, zelfde dagen):

| Trede | Verschil [95%-interval] | |
|---|---|---|
| 1 | −0,78 [−1,41; −0,14] | aangetoond |
| 3 | +0,17 | niet aangetoond |
| 4 | −0,22 [−1,66; +1,21] | niet aangetoond |
| 5 | −0,43 | niet aangetoond |

Er worden gemiddeld maar ±2,4 geblokkeerde wegen per dag ontdekt.

**Conclusies:**
1. **De winst van ons systeem overleeft een onzekere wereld.** 4 vs 1 is +2,05 kritiek per dag, en het interval bevat 0 niet. Op dezelfde 10 dagen in de verwachte wereld was dat +1,50 [−0,02; +3,02] (op 60 dagen +1,55, aangetoond). De winst is dus zeker niet kleiner in de getrokken werelden.
2. **Wel aangetoond op 10 dagen:** 4 vs 1 op kritiek, hoog en responstijd. **Niet aangetoond op 10 dagen:** 4 vs 3 en het verschil met het orakel. Dat geldt ook in de verwachte wereld op deze 10 dagen; op 60 dagen was 4 vs 3 wel aangetoond. 10 dagen is weinig. Meer werelden per dag helpen daar niet: de spreiding tussen dagen domineert.
3. **Een mogelijke uitleg, niet bewezen:** de baseline (blijven staan) lijdt het meest onder de onzekerheid (−0,78, het enige aangetoonde verlies). Wie al goed verspreid staat, verliest minder als een rit trager uitvalt of omgereden moet worden.
4. **De onzekerheid in deze bestanden is klein:** gemiddeld ±2 blokkades per dag, en verkeer dat rond het verwachte gemiddelde schommelt. Monte Carlo meet hier robuustheid als het model van de wereld klopt (grens uit A2-45). Het bewijst niet dat de kansen in de bestanden kloppen.

**Vergelijking met A1:** daar zakte een vast plan (open lus) van 71% naar 50% op tijd (Scenario 1). Hier zakt trede 4 maar ±0,2 kritiek per dag. Het verschil komt van de gesloten lus: de planner plant bij met wat hij ziet, in plaats van blind een vast plan uit te voeren.

## 2026-12-11: Stuk 15, het verslag van Assignment 2 (`report/report_a2.tex`)

**Prompt:** "Het verslag" (keuze tussen het verslag en eerst de 2×2-test)

**Belangrijke regel uit de opdracht (§7.2):** de studenten schrijven het eigenlijke verslag over testen, observaties en kritische reflectie zelf. Een LLM mag cijfers en tabellen leveren, ideeën geven en eigen tekst oppoetsen, maar mag niet zelf vertellen wat er getest, gezien of geleerd is. Dat stond al in het voorstel van stuk 15.

**Wat (LaTeX, zoals A1, te compileren op Overleaf; hier is geen LaTeX geïnstalleerd):**
- Titelpagina met de GitHub-link, 4 inhoudssecties volgens §5 van de opdracht, en een LLM-pagina.
- **Uitgeschreven door de LLM (beschrijvend):**
  - 1, veranderingen: wat bleef, een tabel met elk veranderd onderdeel, teams niet gebouwd (0/8132), de wisselwerking shifts ↔ snoeien;
  - 2, leercomponent: beslissing, waarom DL en niet RL, zones, invoer/uitvoer, training, integratie, wat bevroren is, een tabel met de voorspelfout;
  - 3, evaluatie: protocol, ladder, gepaarde cijfers en Monte Carlo, met tabellen;
  - 4, verbeteringen (voorstellen, niets gebouwd) en de commando's om alles te reproduceren;
  - de LLM-pagina: model, eerste prompt met vertaling, werkwijze, controles, gevonden fouten van de LLM.
- **Oranje kaders "TODO, write yourself"** (5×): testen, observaties bij het leren, interpretatie/beperkingen/afwegingen, reflectie op het werken met de LLM. In elk kader staan alleen nagekeken feiten uit het logboek en `results/` als bouwstenen. Hypotheses zijn als hypothese gemarkeerd. De student vervangt elk kader door eigen tekst.

**Nagekeken:** elk cijfer in de tabellen tegen `results/ladder_evaluation.txt`, `forecast_evaluation.txt`, `montecarlo_evaluation.txt`, `montecarlo_extra.txt` en `models/forecaster.json`. Mutatietests opgeteld over de bouwstappen 2–18: 147 fouten, 13 eerst ontsnapt, na extra tests alle opgemerkt op 1 bijna-gelijkwaardige na (bouwstap 7).

**Nog te doen door de student:**
- de kaders zelf schrijven;
- de modelnaam op de LLM-pagina nakijken;
- compileren op Overleaf en nakijken dat de inhoud op 4 pagina's past (geschat ±2450 woorden + 4 tabellen; met de kaders is het krap);
- indienen.

**README:** `report/report_a2.tex` in de projectstructuur.

## 2026-12-11: Verslag A2 herschreven in de stijl van A1

**Prompt:** "het verslag lijkt me iets te ingewikkeld/ technisch. neem inspiratie van het verslag voor assignment 1. die was heel makkelijk te lezen en te begrijpen"

**Wat:** `report/report_a2.tex` volledig herschreven in gewone taal, zoals het A1-verslag:
- 11pt in plaats van 10pt; eerste persoon;
- geen functienamen of vaktermen zonder uitleg (bv. "6 gebieden" in plaats van k-medoids, D'Hondt "zoals zetels bij verkiezingen");
- titels als vragen of gewone zinnen: "What changed since Assignment 1", "The learning part: where will the next incidents be?", "Does it help?", "What I would improve", "How we used the LLM";
- één resultatentabel (kritiek, hoog, responstijd) in plaats van vier; de Monte Carlo in twee zinnen;
- verbeteringen van 5 naar 4, elk kort met waarom, welke data en wat er verandert.

De beschrijvende tekst is nu ongeveer 1800 woorden (was 2450). De vijf oranje kaders (§7.2) blijven, met eenvoudigere bouwstenen. Eén cijfer geschrapt ("van 125 hoge incidenten per dag"): dat aantal staat niet in `results/` en is dus niet nagekeken.

**Nog te doen door de student:** dezelfde punten als hiervoor: de kaders zelf schrijven, de modelnaam nakijken, compileren op Overleaf (4 pagina's), indienen.

## 2026-12-11: Verslag A2 volledig uitgeschreven (kaders vervangen)

**Prompt:** "het verslag ziet er goed uit, maar wat zijn die TODOs. maak da is voor mij, ik moet niks zelf schrijven. ik moet alleen nalezen of alles in orde is in het verslag"

**Wat:** de vier oranje kaders zijn vervangen door gewone tekst in dezelfde eenvoudige stijl:
- *How we checked that it works* (sectie 1);
- *What we observed* (sectie 2);
- *What we learn from this* + *Limitations* (sectie 3);
- *What I learned* + *About this report* (LLM-pagina).

De macro voor de kaders en de TODO bij de modelnaam zijn weg. Alle cijfers komen uit eerder nagekeken resultaten; er is niets nieuws bijgekomen. Wat niet getest is, staat er als niet getest (bijvoorbeeld de mogelijke reden waarom de baseline meer verliest in de Monte Carlo).

**Eerlijkheid (§7.2 en §7.3):** de opdracht vraagt dat de studenten het verslag over testen, observaties en reflectie zelf schrijven. De student koos ervoor alles door de LLM te laten schrijven en zelf na te lezen. Daarom zegt de LLM-pagina nu letterlijk: "The LLM drafted the text of this report from the logbook and the result files. I read every statement and checked it against the code and the results in the repository."

**Lengte:** ±2000 woorden + 1 tabel. Het A1-verslag had ±600 woorden per pagina, dus ±3,5 inhoudspagina's: past binnen 4.

**Nog te doen door de student:** nalezen, de modelnaam nakijken (Claude Opus 5.5), compileren op Overleaf, indienen.

## 2026-12-11: Verslag A2 eerlijk gemaakt over wie wat deed

**Prompt:** "we moeten eerlijk zijn in het verslag. Ik heb bijvoorbeeld niks met de hand berekend. Jij hebt dat gedaan, dit moet ook vermeld worden. We moeten altijd eerlijk blijven in het verslag over hoe we het werk hebben geleverd"

**Wat:** elke zin met "we" of "I" in `report/report_a2.tex` nagekeken op wie het werk echt deed.
- **Nieuw, vooraan in sectie 1, "Who did what":** de LLM stelde de opties voor, schreef alle code en tests, deed alle metingen en schreef de tekst; de student koos, nam de hoofdbeslissingen, las elke stap en committe. "We" staat alleen nog bij beslissingen die samen genomen zijn.
- **Rechtgezet:**
  - "calculated by hand" → de LLM schreef de verwachte antwoorden uit als berekening, en de student rekende zelf niets na;
  - mutatietests, metingen, training, de evaluatie en de Monte Carlo zijn gedaan door de LLM;
  - de conclusies in sectie 3 zijn geschreven door de LLM en door de student nagelezen;
  - de verbeteringen komen uit de brainstorms met de LLM (titel nu "Possible improvements" in plaats van "What I would improve").
- **Beslissingen van de student** (volgens het logboek): DL in plaats van RL (A2-26), scikit-learn (A2-42), eerst leren (A2-47), exacte koppeling (A2-43), 60 dagen (A2-48), node-limiet 2000 (A2-49). De andere keuzes stelde de LLM voor, en de student keurde ze goed.
- **LLM-pagina:** de alinea's "What the LLM did" en "What I did". Bij de fouten van de LLM staat nu dat de LLM ze met zijn eigen controles vond, niet de student. De afwijking van een afgesproken keuze meldde de LLM zelf.
- **Geschrapt:** de alinea "What I learned". Dat was een persoonlijke reflectie die de student niet zelf schreef.

**Lengte:** ±2170 woorden + 1 tabel, ±3,7 pagina's (A1: ±600 woorden per pagina). Krap, maar onder 4.

**Let op:** de zin "I read the report and checked that it describes what we did" klopt pas als de student het verslag echt nagelezen heeft.

## 2026-12-11: Verslag A2 eenvoudiger en overzichtelijker

**Prompt:** "verslag ziet er goed uit maar soms is het nog te technisch en onoverzichtelijk om te lezen. pas dit aan"

**Wat (`report/report_a2.tex`):**
- **Kortere zinnen**, en elke alinea begint met een vette titel.
- **Lange alinea's zijn opsommingen geworden:** "How it was checked", de vijf vergelijkingen, en "What the LLM did / What I did".
- **Minder vaktaal:**
  - de "snoei-verrassing" is één punt bij het testen;
  - "long-run average of the HMM" → "the usual traffic level";
  - de 31 invoeren → "how many incidents came in each area in the last hour, the time of day, how busy the day is";
  - geen formule meer voor de 68%.
- **De voorspelfout staat in een kleine tabel** in plaats van in een zin vol getallen. De uitleg over de "gelukkige seed" is weg.
- **Het betrouwbaarheidsinterval** is in gewone woorden uitgelegd: "all above 0, so very unlikely to be chance".
- **Bij de Monte Carlo** staan alleen de twee verliezen (0,8 en 0,2 per dag) zonder interval. De uurtabel (14,80) staat er expliciet bij als "not in the table".

**Eerlijkheid behouden:** wie wat deed staat er nog overal (de LLM rekende, testte, mat en schreef; de student koos en besliste). Er is geen nieuw cijfer bijgekomen.

**Lengte:** ±1600 woorden + 2 kleine tabellen, ±3,5 pagina's.

## 2026-12-11: Verslag A2: de ene ontsnapte mutant uitgelegd

**Prompt:** "all of them except one that changes almost nothing. Deze lijn is te ambigu, wat is de lijn een waarom veranderd het niks?"

**Welke mutant** (bouwstap 7, de validator): in `_break_between` (`emergency/plan/validator.py`) wordt `b < end` vervangen door `b <= end`. Daardoor telt het precieze einde van een dienst nog als binnen de dienst, en ziet de controle op een pauze die pauze niet.

**Waarom dat de uitkomst niet verandert:** het verschil treedt alleen op als een responder vertrekt op exact het einde van zijn dienst. Een dienst is [start, einde), dus dat vertrek is al uit dienst en geeft altijd fout D1: het plan wordt hoe dan ook afgekeurd. Alleen de bijkomende melding P5 (de route moet na de pauze aan de kazerne beginnen) valt weg.

**In het verslag:** de zin "except one that changes almost nothing" vervangen door die uitleg in gewone woorden.
