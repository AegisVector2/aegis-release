
from models import Tower, Hazard, TowerRisk
from shapely.geometry import Point, shape


# Verificam daca antena intersecteaza zona de pericol
def tower_intersects_hazard(
    antena: Tower,
    pericol: Hazard
) -> bool:

    # GeoJSON foloseste ordinea longitudine, latitudine
    punct = Point(
        antena.longitude,
        antena.latitude
    )

    geometrie = shape(pericol.geometry)

    if not geometrie.is_valid:
        raise ValueError(
            f"Invalid hazard geometry: {pericol.id}"
        )

    return geometrie.intersects(punct)


# Identificam antenele expuse unui pericol
def exposed_towers(
    antene: list[Tower],
    pericol: Hazard
) -> list[Tower]:

    antene_expuse = []

    for antena in antene:
        if tower_intersects_hazard(antena, pericol):
            antene_expuse.append(antena)

    return antene_expuse


# Clasificam probabilitatea de expunere
def classify_risk(
    probabilitate: float | None
) -> str:

    if probabilitate is None:
        return "unknown"

    if not 0 <= probabilitate <= 1:
        raise ValueError("Invalid risk probability")

    if probabilitate < 0.25:
        return "low"

    if probabilitate < 0.50:
        return "medium"

    if probabilitate < 0.75:
        return "high"

    return "critical"


# Evaluam expunerea unei antene
def assess_tower(
    antena: Tower,
    pericole: list[Hazard],
    risc: TowerRisk | None = None
) -> dict:

    pericole_detectate = []
    surse = set()

    expunere_observata = None
    probabilitate = None
    adancime = None

    # Verificam intersectia cu zonele de pericol
    for pericol in pericole:

        if tower_intersects_hazard(antena, pericol):

            pericole_detectate.append({
                "id": pericol.id,
                "type": pericol.type,
                "severity": pericol.severity,
                "source": pericol.source
            })

            surse.add(pericol.source)

    # Preluam rezultatele Research si ML
    if risc is not None:

        if risc.tower_id != antena.id:
            raise ValueError("Tower risk mismatch")

        expunere_observata = risc.flood_label
        probabilitate = risc.flood_probability
        adancime = risc.flood_depth

        surse.add(risc.source)

    nivel_risc = classify_risk(probabilitate)

    return {
        "tower_id": antena.id,
        "name": antena.name,
        "latitude": antena.latitude,
        "longitude": antena.longitude,
        "status": antena.status,
        "status_source": antena.status_source,
        "risk_level": nivel_risc,
        "flood_probability": probabilitate,
        "flood_label": expunere_observata,
        "flood_depth": adancime,
        "hazard_intersection": (
            len(pericole_detectate) > 0
        ),
        "hazards": pericole_detectate,
        "sources": sorted(surse)
    }


# Evaluam intreaga retea de telecomunicatii
def assess_network(
    antene: list[Tower],
    pericole: list[Hazard],
    riscuri: list[TowerRisk]
) -> list[dict]:

    riscuri_antene = {}

    # Asociem fiecare evaluare cu antena corespunzatoare
    for risc in riscuri:

        if risc.tower_id in riscuri_antene:
            raise ValueError(
                f"Multiple risks for tower: {risc.tower_id}"
            )

        riscuri_antene[risc.tower_id] = risc

    rezultate = []

    for antena in antene:

        risc = riscuri_antene.get(antena.id)

        evaluare = assess_tower(
            antena,
            pericole,
            risc
        )

        rezultate.append(evaluare)

    return rezultate


# Generam indicatorii generali ai componentei Watch
def watch_summary(
    evaluari: list[dict]
) -> dict:

    niveluri = {
        "low": 0,
        "medium": 0,
        "high": 0,
        "critical": 0,
        "unknown": 0
    }

    antene_expuse = 0
    antene_intersectate = 0
    antene_necunoscute = 0

    for evaluare in evaluari:

        nivel = evaluare["risk_level"]

        niveluri[nivel] += 1

        if evaluare["flood_label"] == 1:
            antene_expuse += 1

        if evaluare["flood_label"] is None:
            antene_necunoscute += 1

        if evaluare["hazard_intersection"]:
            antene_intersectate += 1

    return {
        "total_towers": len(evaluari),
        "observed_flood_exposure": antene_expuse,
        "hazard_intersections": antene_intersectate,
        "unknown_flood_exposure": antene_necunoscute,
        "high_risk_towers": (
            niveluri["high"] + niveluri["critical"]
        ),
        "risk_distribution": niveluri
    }
