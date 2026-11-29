
import json
from pathlib import Path

from shapely.errors import ShapelyError
from shapely.geometry import shape

from models import Scenario


# Calea catre directorul cu scenarii
DATA_PATH = Path(__file__).resolve().parent.parent / "data"


# Validarea relatiilor dintre componente
def validate_scenario(scenariu: Scenario):

    id_uri_antene = set()
    id_uri_zone = set()
    id_uri_echipe = set()
    id_uri_servicii = set()
    id_uri_pericole = set()
    id_uri_antene_evaluate = set()

    # Verificam identificatorii antenelor
    for antena in scenariu.towers:
        if antena.id in id_uri_antene:
            raise ValueError(f"Duplicate tower: {antena.id}")

        id_uri_antene.add(antena.id)

    # Verificam zonele si antenele asociate
    for zona in scenariu.population_zones:
        if zona.id in id_uri_zone:
            raise ValueError(f"Duplicate zone: {zona.id}")

        id_uri_zone.add(zona.id)

        for id_antena in zona.tower_ids:
            if id_antena not in id_uri_antene:
                raise ValueError(f"Unknown tower: {id_antena}")

    # Verificam echipele de interventie
    for echipa in scenariu.repair_crews:
        if echipa.id in id_uri_echipe:
            raise ValueError(f"Duplicate crew: {echipa.id}")

        id_uri_echipe.add(echipa.id)

    # Verificam serviciile esentiale
    for serviciu in scenariu.critical_services:
        if serviciu.id in id_uri_servicii:
            raise ValueError(f"Duplicate service: {serviciu.id}")

        id_uri_servicii.add(serviciu.id)

        if serviciu.zone_id not in id_uri_zone:
            raise ValueError(f"Unknown zone: {serviciu.zone_id}")

    # Verificam antenele asociate evaluarilor de risc
    for risc in scenariu.tower_risks:
        if risc.tower_id not in id_uri_antene:
            raise ValueError(f"Unknown tower: {risc.tower_id}")

        if risc.tower_id in id_uri_antene_evaluate:
            raise ValueError(f"Duplicate tower risk: {risc.tower_id}")

        id_uri_antene_evaluate.add(risc.tower_id)

    # Verificam identificatorii si geometriile pericolelor
    for pericol in scenariu.hazards:
        if pericol.id in id_uri_pericole:
            raise ValueError(f"Duplicate hazard: {pericol.id}")

        id_uri_pericole.add(pericol.id)

        try:
            geometrie = shape(pericol.geometry)
        except (
            AttributeError, IndexError, KeyError, OverflowError,
            ShapelyError, TypeError, ValueError
        ) as eroare:
            raise ValueError(
                f"Uninterpretable geometry for hazard: {pericol.id}"
            ) from eroare

        if geometrie.is_empty:
            raise ValueError(f"Empty geometry for hazard: {pericol.id}")

        if not geometrie.is_valid:
            raise ValueError(f"Invalid geometry for hazard: {pericol.id}")


# Incarcarea unui scenariu din fisierul JSON
def load_scenario(filename="scenario.json"):

    cale = DATA_PATH / filename

    with open(cale, "r", encoding="utf-8") as fisier:
        date = json.load(fisier)

    # Validam structura datelor
    scenariu = Scenario(**date)

    # Validam relatiile dintre componente
    validate_scenario(scenariu)

    # Pastram compatibilitatea cu implementarea anterioara
    return {
        "name": scenariu.name,
        "source": scenariu.source,
        "towers": scenariu.towers,
        "population_zones": scenariu.population_zones,
        "repair_crews": scenariu.repair_crews,
        "critical_services": scenariu.critical_services,
        "hazards": scenariu.hazards,
        "tower_risks": scenariu.tower_risks
    }
