# Aegis Vector, Network Resilience
### *Predict. Protect. Reconnect.*

> **We predict which cell towers are about to fail, why they will fail, and where new infrastructure should be built so the same failure never happens twice.**
> Aegis Vector turns European space data, power-grid data and road networks into one forecast of network risk, then into restoration and planning decisions.

---

## The Problem

Telecom networks fail in chains. A flood cuts a road, the road isolates a crew, a substation goes under water, the tower behind it loses power and a whole district loses connectivity. Operators find out after it happens, restore sites in the order they were reported, and rebuild in the same vulnerable places.

What operators need is to know **before the event**:

- Which towers are most likely to fail in the next hours and days?
- What will cause the failure: water on the site, a flooded power line, a burning corridor or a cut access road?
- How many people lose service if that tower goes down?
- Where should new towers or backup power go so the network stops depending on exposed locations?
- Can the data behind all of this be trusted?

---

## Our Solution: Predictability First

Aegis Vector is a B2B resilience platform. Its core is a **predictive risk engine** that scores every tower, every power asset and every access road for flood and wildfire exposure, then feeds those scores into three modules.

| Module | Role | What it does |
|---|---|---|
| **Aegis Watch** | Predict | Next-day flood forecasts and wildfire boundary detection, converted into a failure score for each tower, cell and power asset. |
| **Aegis Trust** | Protect | Authenticated telemetry, timestamp validation, replay protection and provenance. If data cannot be trusted, the last verified state is kept. |
| **Aegis Recover** | Reconnect | A restoration optimiser that minimises person-hours of lost connectivity, using crew access, power state and population served. |

Operators stay in control: Aegis recommends, people decide.

---

## What We Predict, and From What

### 1. Flood exposure and tower failure

An ensemble of **3 LightGBM + 3 XGBoost models plus a linear model**, stacked and calibrated, predicts flood probability for hexagonal cells and for individual towers. The inputs are:

| Group | Parameters |
|---|---|
| **Terrain** | Elevation, slope, topographic position (500 m and 2 km), local relief (1 km), distance to waterway, distance to river, HAND (height above nearest drainage) |
| **Weather and hydrology** | 7-day rainfall, 7-day water balance, soil moisture (0-7 cm and 7-28 cm), GloFAS river-discharge anomaly, storm intensity. Forecast mode uses the next-day weather forecast. |
| **Telecom assets** | Physical masts (OpenStreetMap), cell records (OpenCelliD), estimated coverage, operator, radio type |
| **Power grid** | Substations and power lines, scored for flood exposure along their whole corridor. A tower inherits a **power cascade risk** from the line and substation that feed it. |
| **Roads and access** | Road network cut by predicted floods or fire, passable or isolated status for repair crews, distance from the nearest dry route |
| **People** | Estimated population within 1 km of each site (GHSL), so risk is weighted by who is affected |
| **Ground movement** | EGMS ground-motion signals used as inspection-priority indicators |

Each tower gets a **risk score and tier**, a list of **failure causes** (direct flooding, upstream power, cut roads) and an **explanation** of the top drivers using SHAP, so a field team can see why a site is ranked where it is.

### 2. Wildfire boundary prediction

A segmentation network (**ResNet34 encoder, ASPP bottleneck and attention-gated U-Net decoder**) reads **Sentinel-2 imagery** and draws the **fire boundary** at 30 m resolution.

- **Input, 15 channels:** the 12 Sentinel-2 spectral bands, a Sentinel-5P aerosol channel, and two physics-based indices (Normalized Burn Ratio and SWIR fire ratio).
- **Output:** a per-pixel fire probability map, four severity classes (none, low, moderate, extreme) and **predicted fire perimeters** as vector polygons.
- **Network impact:** the perimeters are overlaid on towers, cells, power lines and roads to find assets and **access routes that fire would cut**. Fire and flood risk are fused into a single per-site probability, so one tower carries one combined risk number.
- Demonstrated zero-shot on the Thessaly, Greece area (Copernicus EMSR692 activation, Sentinel-2 pass of 27 July 2023).

### 3. Where to build next

The same risk layers answer the planning question. Sites that score high on flood, fire, power-dependence or road isolation are flagged as **structurally weak**, and the layers show where **low-risk ground with road access, a robust power feed and nearby population** exists. That ranks candidate locations for new towers, relocations and backup power or battery upgrades, so investment goes where it prevents the next outage instead of repeating the last one.

---

## EU Space Technologies

| Programme / Dataset | Use |
|---|---|
| **Copernicus Sentinel-2** | Wildfire boundary detection (12 bands, NBR, SWIR ratio) |
| **Copernicus Sentinel-1 and CEMS** | Mapped flood extents used as ground truth for training and validation |
| **Copernicus DEM GLO-30** | Terrain features: slope, relief, HAND, drainage distances |
| **ERA5 and GloFAS** | Soil moisture, rainfall, water balance, river discharge |
| **Sentinel-5P** | Aerosol channel for the fire model |
| **EGMS** | Ground motion as an inspection-priority signal |
| **GHSL** | Population exposure |
| **Galileo HAS / OSNMA** | Future work: authenticated timing and positioning for the Trust layer |

---

## Validation

- **9 real Copernicus-mapped flood events** (Romania and Greece), tested with leave-one-event-out validation: **mean ROC-AUC about 0.95**.
- **Galati spatial hold-out: ROC-AUC about 0.93**, and the top 18 ranked hexagons capture **about 84% of flooded cells**.
- **Greece spatial check: ROC-AUC about 0.85.**
- Next-day forecast mode can replay a past event, such as the 2024 Galati flood, to check the pipeline end to end.
- Backend: FastAPI, 18 REST endpoints, 14 GeoJSON layers, 300 automated tests, Docker-ready.
- Recovery simulation compares three strategies on a historical Romanian flood with real Copernicus products on a clearly labelled simulated telecom network: conventional, network-optimised, and space-enabled optimised.

**Honest limits:** flood labels mark tower exposure to mapped floods, not confirmed outages, and public tower coordinates are approximations. The fire model is applied zero-shot, so its output is a prediction to be validated against operator data and local fire services. Operator inventories and outage history are the next step to a fully validated failure predictor.

---

## What Makes It Different

1. **Prediction before the event**, not mapping after it
2. **Cascade-aware:** towers fail because of power and roads, not only water
3. **Multi-hazard:** flood and wildfire fused into one risk per site
4. **Explainable:** every score comes with its causes and drivers
5. **Population-weighted:** people, not just poles
6. **Trust layer:** resilience that does not assume the data is honest
7. **From response to planning:** the same forecast guides where to build

---

## Business Model

- **Customers:** mobile operators, tower companies, field-service providers, resilience and civil-protection teams
- **Revenue:** enterprise licensing, regional pilots, integration services
- **Expansion:** from telecom to electricity, rail and utilities, where the same predict-protect-recover loop applies

---

## European Strategic and Societal Impact

- Supports **NIS2** critical-infrastructure resilience obligations
- Strengthens **civil communications resilience**, aligned with NATO priorities
- **Civilian first, dual use:** faster reconnection of hospitals, emergency services and communities during floods and fires, and a hardened network in hybrid-threat scenarios
- Built on **open European space data**

---

## The Team

Six people, one pipeline: from satellite pixels to the map an operator actually uses.

| Member | Role | Contribution |
|---|---|---|
| **Bogdan Gabriel Mogos** | Team lead and pitch | Sets the product direction, holds the team together and presents Aegis Vector to judges, operators and partners. |
| **Andrei-Catalin Radulescu** | Machine learning | Builds and trains the flood and wildfire models, from feature engineering to calibrated ensembles and forecasts. |
| **Alexandru Radu** | ML research | Designs the validation: leave-one-event-out testing, spatial hold-outs and leakage control, so the accuracy numbers can be trusted. |
| **Andrei-Daniel Ungureanu** | Backend engineering | Builds the FastAPI services, the Watch, Trust and Recover logic, the GeoJSON layers and the automated test suite. |
| **Rares Pana** | Frontend | Builds the interactive risk map and the panels that turn model output into decisions an operator can act on. |
| **Bogdan-Costas Preda** | Business and economics | Shapes the business model, market and customers, and the cost of lost connectivity that Recover optimises. |

---

## Our Vision

**We don't just monitor infrastructure. We predict where it will fail and help build it so it does not.**

*Predict. Protect. Reconnect.*
