# Aegis Vector — Backend

Backend REST API pentru platforma Aegis Vector, dezvoltată în cadrul
CASSINI Hackathon.

Sistemul este organizat în trei componente principale:

- **Watch** — evaluarea riscurilor infrastructurii de telecomunicații.
- **Trust** — verificarea integrității datelor și autentificarea telemetriei.
- **Recover** — simularea și optimizarea restaurării conectivității.

## 1. Backend Overview

| Caracteristică | Valoare |
|---|---|
| Limbaj | Python 3.12 |
| Framework | FastAPI |
| Server | Uvicorn |
| Validarea datelor | Pydantic |
| Procesare geospațială | Shapely |
| Testare | Pytest |
| Endpointuri REST | 18 |
| Teste automate | 300 |
| Regiuni integrate | Galați, România / Grecia |
| Straturi GeoJSON | 14 |
| Strategii de restaurare | 3 |
| Containerizare | Docker |

## 2. Project Structure

```text
backend/
├── main.py
├── models.py
├── requirements.txt
├── requirements-dev.txt
├── Dockerfile
├── .dockerignore
├── implementare.txt
│
├── services/
│   ├── __init__.py
│   ├── loader.py
│   ├── watch.py
│   ├── trust.py
│   ├── recover.py
│   ├── simulation.py
│   ├── regions.py
│   ├── regional_watch.py
│   ├── regional_scenario.py
│   └── regional_recover.py
│
├── scripts/
│   ├── __init__.py
│   ├── simulate_telemetry.py
│   └── import_regions.py
│
├── data/
│   ├── scenario.json
│   └── regions/
│       ├── galati/
│       └── grecia/
│
└── tests/
    ├── test_loader.py
    ├── test_watch.py
    ├── test_trust.py
    ├── test_recover.py
    ├── test_simulation.py
    ├── test_api.py
    ├── test_simulate_telemetry.py
    ├── test_regions.py
    ├── test_regions_api.py
    ├── test_regional_watch.py
    ├── test_regional_watch_api.py
    ├── test_regional_scenario.py
    ├── test_regional_recover.py
    ├── test_regional_recover_api.py
    └── test_deployment.py
```

## 3. Application Core

### `main.py`

Punctul de intrare al aplicației FastAPI.

Implementare:

- Inițializarea aplicației FastAPI.
- Definirea celor 18 endpointuri REST.
- Conectarea endpointurilor cu serviciile din `services/`.
- Serializarea răspunsurilor JSON.
- Livrarea fișierelor GeoJSON.
- Validarea datelor regionale la startup prin mecanismul lifespan.
- Configurarea CORS pentru comunicarea cu Frontendul.
- Tratarea excepțiilor și returnarea codurilor HTTP corespunzătoare.
- Generarea automată a documentației OpenAPI.
- Configurarea serviciului Trust prin variabile de mediu.
- Separarea mediilor development și production.
- Autorizarea endpointurilor Trust prin Bearer token în production.
- Compararea tokenurilor în timp constant.
- Limitarea corpului cererilor HTTP la 16.384 octeți.
- Verificarea dimensiunii efective a corpului înainte de parsarea JSON.

Coduri HTTP utilizate:

| Cod | Semnificație |
|---|---|
| 200 | Cerere procesată |
| 401 | Acces neautorizat |
| 404 | Resursă inexistentă |
| 413 | Corp HTTP prea mare |
| 422 | Date de intrare invalide |
| 500 | Eroare internă sau date inconsistente |
| 503 | Artefact regional indisponibil |

### `models.py`

Definește structurile de date utilizate în Backend prin modele Pydantic.

#### Modele principale

| Model | Responsabilitate |
|---|---|
| `Tower` | Reprezentarea unui nod de telecomunicații |
| `PopulationZone` | Zonă de populație și nodurile care o acoperă |
| `RepairCrew` | Echipă de intervenție |
| `CriticalService` | Spital sau alt serviciu critic |
| `Hazard` | Pericol geospațial |
| `TowerRisk` | Date de risc asociate unui nod |
| `Telemetry` | Mesaj de telemetrie semnat |
| `Scenario` | Scenariu complet de simulare |

#### Validări implementate

- Latitudine între -90 și 90.
- Longitudine între -180 și 180.
- Rază de acoperire strict pozitivă.
- Populație nenegativă.
- Durată de reparație nenegativă.
- Probabilități și severități între 0 și 1.
- Prioritatea serviciilor critice între 1 și 5.
- Stări operaționale definite prin valori permise.
- Timestampuri nenegative.
- Câmpuri de telemetrie nevide.
- Maximum 128 de caractere pentru tower_id, nonce și signature.

Fișierul include și modelele pentru:

- Regional Watch.
- Cererile Regional Recover.
- Răspunsurile Regional Recover.
- Proveniența datelor.
- Rezultatele strategiilor de restaurare.

Parametrii Regional Recover sunt validați strict:

- Seed întreg între 0 și 4294967295.
- Profil de simulare enumerat.
- Orizont finit, pozitiv și de maximum 720 de ore.
- Respingerea câmpurilor necunoscute.

## 4. Services

### `services/__init__.py`

Marchează directorul `services/` drept pachet Python.

Permite importarea și organizarea separată a componentelor Backendului.

### `services/loader.py`

Responsabil pentru încărcarea și validarea scenariilor JSON.

Funcții principale:

| Funcție | Responsabilitate |
|---|---|
| `load_scenario()` | Încarcă scenariul din directorul data |
| `validate_scenario()` | Verifică consistența internă a scenariului |

Implementare:

1. Construirea căii către directorul `data/` relativ la fișierul Python.
2. Citirea fișierului JSON.
3. Conversia datelor în modele Pydantic.
4. Verificarea identificatorilor unici.
5. Verificarea relațiilor dintre entități.
6. Validarea geometriilor prin Shapely.
7. Returnarea scenariului validat.

Sunt detectate:

- Noduri cu identificatori duplicați.
- Zone de populație duplicate.
- Echipe și servicii critice duplicate.
- Pericole geospațiale duplicate.
- Evaluări de risc duplicate.
- Referințe către noduri inexistente.
- Referințe către zone inexistente.
- Geometrii goale, invalide sau imposibil de interpretat.

Nu sunt utilizate căi absolute dependente de calculatorul dezvoltatorului.

---

### `services/watch.py`

Motorul inițial de evaluare a riscurilor.

Funcții principale:

| Funcție | Responsabilitate |
|---|---|
| `tower_intersects_hazard()` | Verifică intersecția nod-pericol |
| `exposed_towers()` | Identifică nodurile expuse |
| `classify_risk()` | Clasifică probabilitatea de risc |
| `assess_tower()` | Construiește evaluarea unui nod |
| `assess_network()` | Evaluează întreaga rețea |
| `watch_summary()` | Calculează statisticile agregate |

#### Implementarea geospațială

Pentru fiecare nod:

1. Se construiește un obiect Shapely `Point(longitude, latitude)`.
2. Geometria pericolului este convertită prin `shape()`.
3. Se verifică intersecția dintre punct și geometrie.
4. Se colectează pericolele intersectate și sursele acestora.

#### Clasificarea riscului

| Probabilitate | Nivel |
|---|---|
| Necunoscută | Unknown |
| [0, 0.25) | Low |
| [0.25, 0.50) | Medium |
| [0.50, 0.75) | High |
| [0.75, 1] | Critical |

Evaluarea combină:

- Probabilitatea de inundare.
- Expunerea observată, dacă există.
- Adâncimea estimată a apei.
- Intersecțiile geospațiale.
- Proveniența informațiilor.

Riscul este separat de starea operațională a nodului.

Un nod cu risc Critical nu este declarat automat nefuncțional.

---

### `services/trust.py`

Implementează verificarea integrității datelor și autentificarea
telemetriei.

#### Integritatea fișierelor

| Funcție | Responsabilitate |
|---|---|
| `file_sha256()` | Calculează digestul SHA-256 |
| `verify_file_integrity()` | Compară digestul cu valoarea așteptată |
| `verify_manifest()` | Verifică fișierele unui manifest |

Implementare:

- Citirea fișierelor în blocuri de 65.536 octeți.
- Actualizarea incrementală a digestului SHA-256.
- Verificarea dimensiunii fișierelor.
- Compararea digesturilor calculate cu cele din manifest.
- Rezolvarea căilor și verificarea încadrării în directorul autorizat.

#### Autentificarea telemetriei

| Funcție | Responsabilitate |
|---|---|
| `telemetry_payload()` | Construiește mesajul canonic |
| `sign_telemetry()` | Generează semnătura HMAC |
| `verify_signature()` | Verifică semnătura |

Mesajul semnat conține:

- tower_id
- status
- timestamp
- nonce

Serializarea JSON utilizează chei sortate și separatori compacți,
astfel încât emițătorul și receptorul să obțină același mesaj.

Semnătura este calculată prin HMAC-SHA256 folosind cheia secretă
asociată nodului.

#### `TrustService`

Clasă responsabilă pentru verificarea mesajelor și menținerea stării.

Structuri interne:

- Dicționar de chei secrete per nod.
- Dicționar de nonce-uri utilizate.
- Dicționar cu ultima stare verificată per nod.
- Jurnal limitat la 1.000 de evenimente.
- Lock pentru sincronizarea operațiilor concurente.

Fluxul de verificare:

1. Verificarea existenței nodului.
2. Verificarea semnăturii HMAC.
3. Verificarea vechimii timestampului.
4. Verificarea timestampurilor din viitor.
5. Verificarea reutilizării nonce-ului.
6. Verificarea ordinii cronologice a stărilor.
7. Actualizarea ultimei stări verificate.
8. Înregistrarea rezultatului în jurnal.

| Parametru | Valoare |
|---|---|
| Vechime maximă mesaj | 300 secunde |
| Toleranță pentru viitor | 30 secunde |
| Dimensiune jurnal | 1.000 evenimente |

Motive de respingere:

- `unknown_tower`
- `invalid_signature`
- `expired_timestamp`
- `future_timestamp`
- `replay_detected`
- `outdated_state`

Nonce-urile expirate sunt eliminate pentru a limita acumularea lor.

Verificarea și actualizarea stării sunt executate sub același lock.

Starea este păstrată în memoria procesului, nu într-o bază de date.

---

### `services/recover.py`

Implementează algoritmii inițiali de prioritizare a reparațiilor.

Funcții principale:

| Funcție | Responsabilitate |
|---|---|
| `operational_tower_ids()` | Identifică nodurile operaționale |
| `is_connected()` | Verifică dacă o zonă este conectată |
| `disconnected_population()` | Calculează populația deconectată |
| `marginal_benefit()` | Calculează beneficiul unei reparații |
| `critical_service_benefit()` | Calculează beneficiul pentru servicii |
| `repairable_towers()` | Selectează nodurile reparabile |
| `recovery_score()` | Calculează scorul de prioritizare |
| `conventional_strategy()` | Construiește ordinea convențională |
| `optimized_strategy()` | Optimizează după populație |
| `priority_strategy()` | Include prioritatea serviciilor critice |

#### Modelul conectivității

O zonă este conectată dacă minimum unul dintre nodurile care
o acoperă este operațional.

Populația unei zone este numărată o singură dată, indiferent
de numărul nodurilor operaționale care o acoperă.

Astfel, modelul ia în considerare redundanța acoperirii.

#### Conventional Strategy

- Selectează nodurile nefuncționale și accesibile.
- Sortează nodurile după identificator.
- Returnează ordinea reparațiilor.

Reprezintă un baseline determinist pentru comparații.

#### Optimized Strategy

Algoritm greedy care maximizează beneficiul marginal per oră.

```text
score = newly_connected_population / repair_time
```

La fiecare iterație:

1. Se determină nodurile eligibile.
2. Se calculează populația reconectată prin fiecare reparație.
3. Se calculează scorul fiecărui nod.
4. Se selectează nodul cu scorul maxim.
5. Nodul este marcat operațional în copia scenariului.
6. Beneficiile sunt recalculate pentru următoarea iterație.

Recalcularea este necesară deoarece repararea unui nod poate
reduce beneficiul marginal al altor noduri.

#### Priority Strategy

Extinde algoritmul greedy prin includerea serviciilor critice.

```text
score = (population_benefit + weight * service_benefit)
        / repair_time
```

Beneficiul serviciilor este calculat folosind suma priorităților
serviciilor nou reconectate.

Ponderea implicită este 500.

Egalitățile sunt rezolvate determinist prin identificatorul nodului.

Algoritmii lucrează pe copii ale datelor și nu modifică scenariul
original.

---

### `services/simulation.py`

Motorul comun de simulare și evaluare a strategiilor Recover.

Funcții principale:

| Funcție | Responsabilitate |
|---|---|
| `disconnected_services()` | Identifică serviciile deconectate |
| `service_weight()` | Calculează suma priorităților |
| `simulate_recovery()` | Simulează o ordine de reparații |
| `improvement_percent()` | Calculează îmbunătățirea procentuală |
| `compare_strategies()` | Compară strategiile inițiale |

#### Simulare bazată pe evenimente

Simularea avansează direct între momentele finalizării reparațiilor.

Nu utilizează o buclă pentru fiecare oră din orizontul temporal.

Pentru fiecare reparație:

1. Se determină populația și serviciile deconectate.
2. Se acumulează pierderile pe durata reparației.
3. Nodul este marcat operațional.
4. Se recalculează conectivitatea.
5. Se actualizează cronologia.

#### Metrici

**Person-hours lost**

```text
person_hours_lost =
    sum(disconnected_population * interval_duration)
```

**Service-hours lost**

```text
service_hours_lost =
    sum(disconnected_services * interval_duration)
```

**Weighted service-hours lost**

```text
weighted_service_hours_lost =
    sum(disconnected_service_priorities * interval_duration)
```

Dacă orizontul depășește durata reparațiilor, pierderile
reziduale sunt acumulate până la finalul orizontului.

Orizontul automat este:

```text
max(48 hours, total_eligible_repair_time)
```

Toate strategiile comparate utilizează același orizont.

Rezultatele includ:

- Ordinea reparațiilor.
- Populația inițial deconectată.
- Populația final deconectată.
- Populația reconectată.
- Durata totală a reparațiilor.
- Metricile de pierdere.
- Cronologia restaurării conectivității.

---

### `services/regions.py`

Serviciul de administrare a datelor regionale exportate de ML.

Funcții principale:

| Funcție | Responsabilitate |
|---|---|
| `list_regions()` | Returnează regiunile disponibile |
| `get_region_manifest()` | Returnează manifestul regional |
| `list_region_layers()` | Construiește catalogul straturilor |
| `get_region_layer()` | Returnează fișierul GeoJSON |
| `validate_regional_data()` | Validează artefactele regionale |

Regiunile implementate:

| ID | Regiune | Activare Copernicus |
|---|---|---|
| galati | Galați, România | EMSR758 |
| grecia | Grecia | EMSR692 |

#### Implementare

- Registru fix de regiuni și straturi acceptate.
- Rezolvarea sigură a căilor către fișiere.
- Verificarea SHA-256 a artefactelor.
- Verificarea dimensiunilor fișierelor.
- Validarea structurii GeoJSON.
- Inspectarea geometriilor prin Shapely.
- Verificarea coordonatelor WGS84.
- Numărarea entităților și tipurilor geometrice.
- Verificarea consistenței manifestelor.
- Raportarea geometriilor invalide.
- Separarea erorilor de disponibilitate și validare.

Fișierele GeoJSON sunt returnate direct ca octeți, fără
reserializare sau modificarea datelor originale.

Tipul răspunsului HTTP este `application/geo+json`.

Geometriile invalide cunoscute sunt documentate și păstrate
pentru conservarea exporturilor originale.

---

### `services/regional_watch.py`

Transformă exporturile geospațiale ML într-un inventar de
infrastructură și statistici regionale.

Funcții principale:

| Funcție | Responsabilitate |
|---|---|
| `get_regional_watch_summary()` | Calculează statisticile regionale |
| `list_regional_watch_assets()` | Returnează inventarul filtrabil |
| `get_regional_watch_asset()` | Returnează detaliile unui activ |

#### Separarea activelor

Sunt utilizate două categorii distincte:

- `cell` — nod logic de telecomunicații.
- `physical_mast` — structură fizică identificată geospațial.

Identificatorii sunt construiți astfel:

```text
region:asset_type:source_id
```

Această structură evită coliziunile dintre regiuni și categorii.

#### Date procesate

- Scorul compozit de risc.
- Nivelul de risc.
- Probabilitatea directă de inundare.
- Riscul de cascadă energetică.
- Expunerea observată.
- Accesibilitatea rutieră estimată.
- Cauzele estimate ale riscului.
- Recomandările tactice.
- Proveniența informațiilor.

#### Agregare

Pentru fiecare categorie de active sunt calculate:

- Numărul total de active.
- Distribuția nivelurilor de risc.
- Numărul activelor High și Critical.
- Expunerea observată la inundații.
- Numărul activelor cu expunere necunoscută.
- Distribuția accesibilității estimate.
- Distribuția cauzelor de risc.

Sunt calculate separat statisticile infrastructurii energetice
și ale legăturilor de cascadă estimate.

#### Filtrare și sortare

Inventarul poate fi filtrat după:

- Tipul activului.
- Nivelul de risc.

Filtrele pot fi combinate.

Activele sunt sortate descrescător după scorul de risc.
Valorile necunoscute sunt plasate la final, iar egalitățile
sunt rezolvate prin identificator.

#### Cache

- Cache local prin `lru_cache(maxsize=2)`.
- Identificarea versiunii datelor prin metadatele fișierelor.
- Returnarea copiilor datelor către API.
- Verificarea disponibilității artefactelor.

Starea operațională este păstrată necunoscută dacă nu există
date operaționale verificate.

---

### `services/regional_scenario.py`

Construiește scenarii sintetice de restaurare folosind
coordonatele regionale și semnalele ML.

Structuri principale:

| Structură | Responsabilitate |
|---|---|
| `RegionalSnapshot` | Datele regionale utilizate de simulator |
| `SimulationTruth` | Starea și duratele sintetice reale ale simulării |

Funcții principale:

| Funcție | Responsabilitate |
|---|---|
| `load_regional_snapshot()` | Încarcă nodurile și semnalele Watch |
| `watch_signal_classes()` | Clasifică semnalele utilizate |
| `build_regional_scenario()` | Generează scenariul determinist |

#### Generarea scenariului

1. Se încarcă nodurile logice din Regional Watch.
2. Nodurile sunt ordonate determinist.
3. Se construiește o grilă metrică locală.
4. Se generează zone de populație disjuncte.
5. Se asociază zonele cu nodurile care le acoperă.
6. Se selectează nodurile nefuncționale.
7. Se selectează nodurile inaccesibile.
8. Se generează duratele de reparație.
9. Se construiește identificatorul scenariului prin SHA-256.

#### Presetul simulării

| Parametru | Valoare |
|---|---|
| Populație sintetică per regiune | 50.000 |
| Dimensiunea grilei | 1 km |
| Rază sintetică de acoperire | 2 km |
| Proporție noduri nefuncționale | 30% |
| Proporție inaccesibilă dintre cele nefuncționale | 10% |
| Număr echipe | 1 |
| Seed implicit | 42 |
| Durată de bază | 1–3 ore |
| Suplimente de durată | 3 componente de 0–2 ore |
| Durată maximă per lucrare | 9 ore |

Durata sintetică este compusă din:

```text
repair_time = base_time
            + flood_supplement
            + power_supplement
            + access_supplement
```

Sunt utilizate generări deterministe separate pentru
componentele aleatoare ale scenariului.

#### Independent Profile

`independent-v1`

Duratele de reparație sunt generate independent de semnalele Watch.

Acest profil permite evaluarea strategiilor atunci când semnalele
ML nu oferă informații utile despre duratele reparațiilor.

#### Watch-Correlated Profile

`watch_correlated-v1`

O parte dintre suplimentele de durată sunt realocate în funcție
de rangul semnalelor Watch.

Realocarea:

- Utilizează o selecție deterministă de 50%.
- Păstrează distribuțiile suplimentelor.
- Păstrează distribuția duratelor totale.
- Nu schimbă nodurile nefuncționale sau inaccesibile.
- Introduce o asociere sintetică între semnalele Watch și durate.

Nu sunt utilizate date ML drept dovadă a unor întreruperi reale.

---

### `services/regional_recover.py`

Implementează motorul regional de planificare și comparare
a strategiilor de restaurare.

Structura principală:

| Structură | Responsabilitate |
|---|---|
| `PlanningView` | Informațiile disponibile algoritmului de planificare |

Funcții principale:

| Funcție | Responsabilitate |
|---|---|
| `build_planning_view()` | Construiește informațiile planificatorului |
| `plan_recovery()` | Generează ordinea reparațiilor |
| `evaluate_regional_scenario()` | Evaluează ordinea folosind simulatorul |
| `compare_regional_recovery()` | Compară cele trei strategii |

#### Separarea planificării de evaluare

`SimulationTruth` conține duratele sintetice efective.

`PlanningView` conține numai informațiile disponibile strategiei.

Algoritmii de planificare nu primesc direct duratele efective
utilizate ulterior de evaluator.

Această separare previne utilizarea unor informații viitoare
indisponibile planificatorului.

#### Conventional

- Utilizează ordinea deterministă a identificatorilor.
- Nu optimizează beneficiul marginal.
- Nu utilizează semnalele Watch pentru prioritizare.

#### Network-Optimized

- Utilizează topologia acoperirii sintetice.
- Calculează populația marginal reconectată.
- Utilizează o durată estimată constantă de 5 ore.
- Selectează greedy nodul cu beneficiul maxim per oră estimată.
- Recalculează beneficiile după fiecare selecție.

```text
score = marginal_population / estimated_repair_time
```

#### Space-Enabled

Extinde strategia Network-Optimized prin utilizarea
semnalelor Watch pentru estimarea duratelor.

Durata de bază estimată este 2 ore.

Pentru fiecare dintre cele trei componente de risc sunt
utilizate suplimente estimate:

| Clasă semnal | Supliment estimat |
|---|---|
| Redus | 0.5 ore |
| Mediu | 1 oră |
| Ridicat | 1.5 ore |
| Necunoscut | 1 oră |

```text
estimated_repair_time =
    2 + estimated_flood_supplement
      + estimated_power_supplement
      + estimated_access_supplement
```

Strategia utilizează aceeași metodă greedy de prioritizare,
dar cu durate estimate diferit pentru fiecare nod.

#### Evaluarea strategiilor

Pentru fiecare comparație:

1. Se generează un singur scenariu.
2. Se construiesc informațiile disponibile strategiilor.
3. Se calculează cele trei ordini de reparație.
4. Se verifică validitatea ordinilor.
5. Se evaluează fiecare ordine folosind duratele efective.
6. Se utilizează același orizont pentru toate strategiile.
7. Se calculează diferențele absolute și procentuale.

Este reutilizat motorul din `simulation.py`.

#### Metrică suplimentară

```text
simulated_asset_hours_unavailable =
    sum(unavailable_assets * interval_duration)
```

Această metrică măsoară indisponibilitatea cumulată a nodurilor,
separat de impactul asupra populației.

Reducerea numărului de persoane-ore pierdute nu implică
automat reducerea orelor-nod de indisponibilitate.

## 5. Scripts

### `scripts/__init__.py`

Permite organizarea și executarea scripturilor ca module Python.

### `scripts/import_regions.py`

Importă exporturile regionale primite de la departamentul ML.

Implementare:

- Citirea arhivelor ZIP.
- Selectarea fișierelor printr-o listă explicită de artefacte.
- Importarea celor șapte straturi GeoJSON per regiune.
- Păstrarea conținutului original octet cu octet.
- Calcularea digesturilor SHA-256.
- Generarea manifestelor normalizate.
- Înregistrarea provenienței.
- Păstrarea manifestelor originale ML.
- Evitarea duplicării metadatelor comune.
- Verificarea fișierelor deja existente.
- Respingerea suprascrierii cu artefacte diferite.

Importarea repetată a acelorași exporturi nu creează
fișiere suplimentare.

Modelele ML binare nu sunt executate de Backend.

### `scripts/simulate_telemetry.py`

Simulator pentru testarea serviciului Trust prin HTTP.

Implementare:

- Citirea configurației din variabile de mediu.
- Încărcarea scenariului disponibil prin API.
- Selectarea nodurilor pentru care există chei configurate.
- Generarea mesajelor de telemetrie.
- Semnarea mesajelor prin HMAC-SHA256.
- Transmiterea cererilor prin httpx.
- Verificarea rezultatelor returnate de Backend.

Cazuri simulate:

- Mesaj valid.
- Retransmiterea unui mesaj valid.
- Mesaj cu semnătură invalidă.
- Mesaj cu timestamp expirat.

Cheile secrete nu sunt afișate în rezultatele simulatorului.

## 6. Data

### `data/scenario.json`

Scenariul sintetic inițial utilizat pentru dezvoltarea
și verificarea algoritmilor.

Conține:

- 3 noduri de telecomunicații.
- 4 zone de populație.
- 5.000 de persoane.
- 1 echipă de intervenție.
- 1 serviciu critic.

Este utilizat pentru verificarea:

- Redundanței acoperirii.
- Calculului populației deconectate.
- Beneficiului marginal al reparațiilor.
- Strategiilor de restaurare.
- Metricilor temporale.
- Serviciului Trust.

### `data/regions/`

Conține exporturile regionale pentru Galați și Grecia.

Datele sunt separate de codul algoritmilor.

Fiecare regiune conține șapte straturi GeoJSON, manifeste
și informații de proveniență.

#### Straturi GeoJSON

| Fișier | Conținut | Galați | Grecia |
|---|---|---:|---:|
| predicted_flood_zones.geojson | Zone de inundare prezise | 3 | 3 |
| flood_extent.geojson | Extinderea observată a inundațiilor | 180 | 598 |
| telecom_impact_zones.geojson | Zone de impact telecom estimate | 45 | 4 |
| power_grid_scored.geojson | Infrastructură energetică evaluată | 383 | 121 |
| cascade_links.geojson | Legături energetice estimate | 45 | 83 |
| cell_points.geojson | Noduri logice de telecomunicații | 45 | 255 |
| physical_masts.geojson | Structuri fizice | 6 | 34 |
| **Total** | | **707** | **1098** |

#### `predicted_flood_zones.geojson`

Poligoane rezultate din predicțiile modelelor ML.

Utilizate pentru reprezentarea geospațială a zonelor de risc.

#### `flood_extent.geojson`

Geometrii provenite din cartografierea inundațiilor.

Reprezintă extinderea observată, distinctă de predicțiile ML.

#### `telecom_impact_zones.geojson`

Zone estimate de impact asupra infrastructurii telecom.

Pot conține scoruri de risc, cauze estimate și recomandări tactice.

Zonele se pot suprapune, deci populațiile asociate nu sunt
însumate direct pentru calcularea populației afectate.

#### `power_grid_scored.geojson`

Linii, stații și alte elemente ale infrastructurii energetice.

Conține probabilități de inundare, distanțe față de inundații
și indicatori de intersecție.

#### `cascade_links.geojson`

Legături geospațiale estimate între nodurile telecom
și infrastructura energetică apropiată.

Nu reprezintă conexiuni electrice confirmate.

#### `cell_points.geojson`

Noduri logice provenite din date OpenCelliD și procesarea ML.

Conține coordonate aproximative, scoruri de risc, probabilități,
accesibilitate estimată și cauze ale riscului.

Este sursa nodurilor utilizate de Regional Recover.

#### `physical_masts.geojson`

Structuri fizice identificate prin date geospațiale.

Sunt administrate separat de nodurile logice.

Nu sunt adăugate automat în simularea Recover pentru a evita
numărarea dublă a infrastructurii.

#### Manifeste și proveniență

Fișierele JSON asociate conțin:

- Identificarea regiunii.
- Codul activării Copernicus.
- Sursa exporturilor.
- Numărul entităților.
- Distribuția riscurilor.
- Indicatorii de disponibilitate a datelor.
- Metricile raportate de departamentul ML.
- Dimensiunile și digesturile artefactelor.

Manifestele originale ML sunt păstrate separat de manifestele
normalizate utilizate de API.

`flood_v2_metrics.json` este stocat o singură dată și utilizat
ca sursă comună pentru ambele regiuni.

## 7. REST API

### General

| Metodă | Endpoint |
|---|---|
| GET | `/` |
| GET | `/api/health` |
| GET | `/api/scenario` |

### Watch

| Metodă | Endpoint |
|---|---|
| GET | `/api/watch/towers` |
| GET | `/api/watch/summary` |

### Trust

| Metodă | Endpoint |
|---|---|
| POST | `/api/trust/telemetry` |
| GET | `/api/trust/state/{tower_id}` |
| GET | `/api/trust/events` |

### Recover

| Metodă | Endpoint |
|---|---|
| GET | `/api/recover/status` |
| GET | `/api/recover/compare` |

### Regional Data

| Metodă | Endpoint |
|---|---|
| GET | `/api/regions` |
| GET | `/api/regions/{region}/manifest` |
| GET | `/api/regions/{region}/layers` |
| GET | `/api/regions/{region}/layers/{layer}` |

### Regional Watch

| Metodă | Endpoint |
|---|---|
| GET | `/api/regions/{region}/watch/summary` |
| GET | `/api/regions/{region}/watch/assets` |
| GET | `/api/regions/{region}/watch/assets/{asset_id}` |

### Regional Recover

| Metodă | Endpoint |
|---|---|
| POST | `/api/regions/{region}/recover/compare` |

Parametrii Regional Recover:

| Parametru | Valoare implicită |
|---|---|
| seed | 42 |
| profile | watch_correlated-v1 |
| simulation_horizon | null |

Strategiile returnate:

- conventional
- network_optimized
- space_enabled

Răspunsul include scenariul, parametrii, proveniența,
rezultatele strategiilor, cronologiile și diferențele
față de strategia convențională.

Documentația OpenAPI este disponibilă la `/docs`.

## 8. Automated Testing

Suita finală conține 300 de teste automate.

### `tests/test_loader.py`

Verifică:

- Încărcarea scenariilor.
- Identificatorii duplicați.
- Referințele invalide.
- Evaluările de risc duplicate.
- Validitatea geometriilor.

### `tests/test_watch.py`

Verifică:

- Intersecțiile geospațiale.
- Clasificarea riscurilor.
- Evaluarea nodurilor.
- Agregarea statisticilor.
- Tratarea informațiilor necunoscute.

### `tests/test_trust.py`

Verifică:

- Digesturile SHA-256.
- Integritatea fișierelor.
- Validarea manifestelor.
- Semnăturile HMAC.
- Timestampurile.
- Replay protection.
- Ultima stare verificată.
- Jurnalul evenimentelor.

### `tests/test_recover.py`

Verifică:

- Conectivitatea zonelor.
- Populația deconectată.
- Redundanța acoperirii.
- Beneficiul marginal.
- Prioritatea serviciilor critice.
- Ordinea strategiilor.
- Tratarea duratelor nule.

### `tests/test_simulation.py`

Verifică:

- Simularea reparațiilor.
- Calculul metricilor temporale.
- Cronologia restaurării.
- Orizontul comun.
- Pierderile reziduale.
- Compararea strategiilor.

### `tests/test_api.py`

Verifică:

- Endpointurile inițiale.
- Contractele JSON.
- Codurile HTTP.
- Integrarea serviciilor.
- Configurația CORS.
- Comportamentul Trust.

### `tests/test_simulate_telemetry.py`

Verifică simulatorul Trust folosind transport HTTP simulat.

Testează mesajele valide, semnăturile invalide,
timestampurile expirate și retransmiterile.

### `tests/test_regions.py`

Verifică:

- Registrul regional.
- Manifestele.
- Artefactele GeoJSON.
- Integritatea SHA-256.
- Consistența datelor.
- Erorile de disponibilitate.
- Validarea geometriilor.

### `tests/test_regions_api.py`

Verifică endpointurile regionale, răspunsurile GeoJSON,
manifestele și tratarea erorilor.

### `tests/test_regional_watch.py`

Verifică:

- Separarea nodurilor logice de structurile fizice.
- Identificatorii regionali.
- Statisticile agregate.
- Filtrarea și sortarea.
- Proveniența.
- Valorile necunoscute.
- Comportamentul cache-ului.

### `tests/test_regional_watch_api.py`

Verifică endpointurile Regional Watch, filtrele,
inventarul, detaliile activelor și compatibilitatea API.

### `tests/test_regional_scenario.py`

Verifică:

- Generarea deterministă a scenariilor.
- Reproductibilitatea seed-urilor.
- Populația sintetică.
- Asocierea zonelor cu nodurile.
- Cotele nodurilor nefuncționale.
- Cotele nodurilor inaccesibile.
- Distribuțiile duratelor.
- Profilurile de simulare.

### `tests/test_regional_recover.py`

Verifică:

- Separarea planificării de evaluare.
- Cele trei strategii regionale.
- Validitatea ordinilor de reparație.
- Metricile de restaurare.
- Orizonturile comune.
- Diferențele absolute și procentuale.
- Reproductibilitatea rezultatelor.

### `tests/test_regional_recover_api.py`

Verifică:

- Contractul cererilor Regional Recover.
- Validarea seed-urilor.
- Validarea profilurilor.
- Validarea orizonturilor.
- Ambele regiuni.
- Concordanța cu motorul de simulare.
- Proveniența sintetică.
- Codurile HTTP.
- Compatibilitatea endpointurilor existente.

### `tests/test_deployment.py`

Verifică:

- Configurația development și production.
- Respingerea configurațiilor invalide.
- Autorizarea Bearer.
- Protejarea tuturor endpointurilor Trust.
- Verificarea HMAC după autorizare.
- Limita corpului HTTP.
- Cererile fără Content-Length.
- Cererile fragmentate.
- Orizontul maxim Recover.
- Compatibilitatea API și CORS.

### Test Results

| Etapă | Teste trecute |
|---|---:|
| Implementare inițială | 53 |
| Trust Events | 61 |
| CORS și simulator | 69 |
| Scenario Validation | 76 |
| Recover Horizon | 85 |
| Regional Data | 125 |
| Regional API | 168 |
| Regional Watch | 195 |
| Regional Recover Engine | 228 |
| Regional Recover API | 262 |
| Deployment Preparation | 300 |

## 9. Experimental Results

### Initial Synthetic Scenario

| Metrică | Conventional | Optimized | Priority |
|---|---:|---:|---:|
| Person-hours lost | 12000 | 7000 | 7000 |
| Service-hours lost | 4 | 1 | 1 |
| Weighted service-hours lost | 20 | 5 | 5 |

Reducerea persoanelor-ore pierdute: 41.67%.

### Regional Watch

| Metrică | Galați | Grecia |
|---|---:|---:|
| Noduri logice | 45 | 255 |
| Structuri fizice | 6 | 34 |
| Noduri High/Critical | 26 | 83 |
| Noduri Critical | 10 | 23 |
| Active energetice | 383 | 121 |
| Legături de cascadă estimate | 45 | 83 |

### Regional Recover — Seed 42

Person-hours lost:

| Regiune | Profil | Conventional | Network | Space |
|---|---|---:|---:|---:|
| Galați | Independent | 114031 | 56141 | 56638 |
| Galați | Correlated | 116739 | 62296 | 63778 |
| Grecia | Independent | 461550 | 62230 | 65602 |
| Grecia | Correlated | 468522 | 65233 | 68605 |

### Comparative Experiments

Au fost evaluate:

- 2 regiuni.
- 2 profiluri.
- 11 seed-uri.
- 44 comparații.
- 132 simulări individuale.

Rezultatele pentru person-hours lost:

| Comparație | Câștiguri | Egalități | Pierderi |
|---|---:|---:|---:|
| Network vs Conventional | 44 | 0 | 0 |
| Space vs Conventional | 44 | 0 | 0 |
| Space vs Network | 8 | 12 | 24 |

Ambele strategii optimizate reduc pierderile față de baseline
în toate cele 44 de comparații.

Space-Enabled nu depășește în mod sistematic Network-Optimized.

Rezultatele sunt obținute prin simulări sintetice, nu prin
evaluarea unor operațiuni reale de restaurare.

## 10. Dependencies

### `requirements.txt`

Dependențele directe necesare execuției Backendului:

| Bibliotecă | Versiune | Utilizare |
|---|---|---|
| fastapi | 0.165.0 | REST API |
| uvicorn | 0.54.0 | Server ASGI |
| pydantic | 2.14.4 | Modele și validare |
| shapely | 2.2.0 | Procesare geospațială |

Dependențele directe neutilizate au fost eliminate.

Versiunile dependențelor tranzitive nu sunt toate fixate.

### `requirements-dev.txt`

Include dependențele runtime și:

| Bibliotecă | Versiune | Utilizare |
|---|---|---|
| pytest | 9.2.0 | Testare automată |
| httpx | 0.29.0 | Testarea API și simulatorul Trust |

Separarea reduce dimensiunea mediului necesar deploymentului.

## 11. Deployment Files

### `Dockerfile`

Definește configurația containerului Backend.

Implementare:

- Imagine Python 3.12 slim.
- Director de lucru `/app`.
- Instalarea dependențelor runtime.
- Copierea explicită a codului și datelor.
- Utilizator fără privilegii root.
- UID/GID 10001:10001.
- Dezactivarea generării fișierelor bytecode.
- Output Python fără buffering.
- Port configurabil prin variabila PORT.
- Un singur worker Uvicorn.
- Pornirea serverului prin exec.

Imaginea nu include chei secrete.

### `.dockerignore`

Exclude din contextul Docker:

- Mediile virtuale.
- Cache-urile Python.
- Cache-urile Pytest.
- Fișierele de configurare secretă.
- Testele.
- Scripturile de dezvoltare.
- Dependențele de dezvoltare.
- Documentația locală.

Datele regionale sunt păstrate în contextul de build.

### `implementare.txt`

Documentația cronologică a dezvoltării Backendului.

Conține 35 de secțiuni care descriu:

- Deciziile de arhitectură.
- Modelele de date.
- Implementarea algoritmilor.
- Contractele API.
- Integrarea datelor regionale.
- Rezultatele testelor.
- Experimentele comparative.
- Configurația de securitate.
- Pregătirea deploymentului.

## 12. Running the Backend

Toate comenzile se execută din directorul `backend/`.

### Installation

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

### Start API

```bash
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

### Run Tests

```bash
python -m pytest -q
```

### Production

```bash
pip install -r requirements.txt

AEGIS_ENV=production python -m uvicorn main:app \
    --host 0.0.0.0 \
    --port "${PORT:-8000}" \
    --workers 1
```

### Environment Variables

| Variabilă | Responsabilitate |
|---|---|
| AEGIS_ENV | Development sau production |
| AEGIS_TRUST_KEYS | Cheile HMAC ale nodurilor |
| AEGIS_TRUST_ACCESS_TOKEN | Autorizarea accesului Trust |
| AEGIS_API_URL | Adresa API utilizată de simulator |
| PORT | Portul serverului |

În production, endpointurile Trust sunt inaccesibile fără
un token de acces valid.

## 13. Performance

Măsurători locale raportate în etapa de verificare:

| Caracteristică | Rezultat |
|---|---|
| Teste automate | 300 passed |
| Durata suitei | 3.79 s |
| Pornire Backend | 0.42–0.60 s |
| Memorie RSS | 69–72 MiB |
| Mediu virtual inițial | ~369 MiB |
| Mediu virtual redus verificat | ~125 MiB |
| Regional Recover Galați | ~4–5 ms |
| Regional Recover Grecia | ~27–28 ms |

Timpii Recover reprezintă procesarea locală și serializarea,
cu cache încălzit, fără latența transportului HTTP.

## 14. Limitations

- Starea Trust este păstrată în memoria procesului.
- Restartarea serverului resetează starea și jurnalul Trust.
- Este necesară utilizarea unui singur worker și a unei singure
  replici pentru consistența serviciului Trust.
- Nu există o bază de date persistentă.
- Semnalele ML nu reprezintă întreruperi operaționale confirmate.
- Populația, acoperirea și duratele Regional Recover sunt sintetice.
- Accesibilitatea rutieră ML este separată de accesibilitatea simulată.
- Nu există modelare RF, capacitate sau backhaul.
- Simularea regională utilizează o singură echipă secvențială.
- Deplasarea echipelor nu este modelată.
- Serviciile critice nu sunt incluse în presetul regional.
- Algoritmii greedy nu garantează optimul global.
- Legăturile energetice sunt estimate, nu confirmate.
- Opt geometrii invalide cunoscute din exporturile originale
  Galați sunt păstrate și raportate.
- Buildul și execuția Docker nu au fost verificate.
- Rate limiting trebuie configurat la ingress.
- Drepturile de redistribuire a datelor trebuie confirmate.

## 15. Development Status

| Componentă | Stare |
|---|---|
| Application Core | Completed |
| Data Validation | Completed |
| Watch Engine | Completed |
| Trust Engine | Completed |
| Recover Engine | Completed |
| Simulation Engine | Completed |
| Regional Data Service | Completed |
| Regional API | Completed |
| Regional Watch | Completed |
| Regional Scenario Builder | Completed |
| Regional Recover | Completed |
| Regional Recover API | Completed |
| Automated Testing | Completed |
| Deployment Preparation | Completed |
| Production Deployment | Pending |
| Final Integration | Pending |

Backend development completed through Phase III.7.2.
