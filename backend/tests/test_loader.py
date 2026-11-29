
import pytest

from models import Scenario
from services.loader import load_scenario, validate_scenario


# Verificam incarcarea scenariului
def test_load_scenario():

    scenariu = load_scenario()

    assert scenariu["source"] == "simulated"
    assert len(scenariu["towers"]) == 3
    assert len(scenariu["population_zones"]) == 4


# Verificam populatia totala
def test_total_population():

    scenariu = load_scenario()

    populatie = 0

    for zona in scenariu["population_zones"]:
        populatie += zona.population

    assert populatie == 5000


# Verificam validarea scenariului initial
def test_valid_scenario():

    scenariu = Scenario(**load_scenario())

    validate_scenario(scenariu)


# Verificam detectarea antenelor duplicate
def test_duplicate_tower():

    scenariu = Scenario(**load_scenario())

    scenariu.towers.append(scenariu.towers[0])

    with pytest.raises(ValueError, match="Duplicate tower"):
        validate_scenario(scenariu)


# Verificam referintele catre antene inexistente
def test_unknown_tower():

    scenariu = Scenario(**load_scenario())

    scenariu.population_zones[0].tower_ids.append("T999")

    with pytest.raises(ValueError, match="Unknown tower"):
        validate_scenario(scenariu)


# Verificam serviciile asociate zonelor inexistente
def test_unknown_zone():

    scenariu = Scenario(**load_scenario())

    scenariu.critical_services[0].zone_id = "Z999"

    with pytest.raises(ValueError, match="Unknown zone"):
        validate_scenario(scenariu)


# Verificam detectarea pericolelor duplicate
def test_duplicate_hazard():

    scenariu = load_scenario()
    pericol = {
        "id": "H1",
        "type": "flood",
        "severity": 0.5,
        "geometry": {"type": "Point", "coordinates": [0, 0]},
        "source": "research"
    }
    scenariu["hazards"] = [pericol, pericol]

    with pytest.raises(ValueError, match="Duplicate hazard: H1"):
        validate_scenario(Scenario(**scenariu))


# Verificam geometriile care nu pot fi interpretate, goale sau invalide
@pytest.mark.parametrize(
    ("geometrie", "mesaj"),
    [
        ({"type": "Point"}, "Uninterpretable"),
        ({"type": "Point", "coordinates": []}, "Empty"),
        (
            {"type": "Polygon", "coordinates": [
                [[0, 0], [2, 2], [2, 0], [0, 2], [0, 0]]
            ]},
            "Invalid"
        ),
    ],
)
def test_invalid_hazard_geometry(geometrie, mesaj):

    scenariu = load_scenario()
    scenariu["hazards"] = [{
        "id": "H1",
        "type": "flood",
        "severity": 0.5,
        "geometry": geometrie,
        "source": "research"
    }]

    with pytest.raises(ValueError, match=f"{mesaj} geometry for hazard: H1"):
        validate_scenario(Scenario(**scenariu))


# Verificam ca o antena are o singura evaluare de risc pe scenariu
def test_duplicate_tower_risk():

    scenariu = load_scenario()
    id_antena = scenariu["towers"][0].id
    scenariu["tower_risks"] = [
        {"tower_id": id_antena, "source": "research", "event_code": "E1"},
        {"tower_id": id_antena, "source": "ml", "event_code": "E2"},
    ]

    with pytest.raises(ValueError, match=f"Duplicate tower risk: {id_antena}"):
        validate_scenario(Scenario(**scenariu))


# Verificam ca listele goale sunt acceptate
def test_empty_hazards_and_tower_risks():

    scenariu = load_scenario()
    scenariu["hazards"] = []
    scenariu["tower_risks"] = []

    validate_scenario(Scenario(**scenariu))


# Verificam incarcarea geometriei valide si pastrarea valorilor necunoscute
def test_load_scenario_with_unknown_flood_values(tmp_path, monkeypatch):

    scenariu = load_scenario()
    geometrie = {"type": "Point", "coordinates": [0, 0]}
    scenariu["hazards"] = [{
        "id": "H1",
        "type": "flood",
        "severity": 0.5,
        "geometry": geometrie,
        "source": "research"
    }]
    scenariu["tower_risks"] = [{
        "tower_id": scenariu["towers"][0].id,
        "flood_label": None,
        "flood_probability": None,
        "flood_depth": None,
        "source": "research"
    }]
    cale = tmp_path / "research.json"
    cale.write_text(Scenario(**scenariu).model_dump_json(), encoding="utf-8")
    monkeypatch.setattr("services.loader.DATA_PATH", tmp_path)

    rezultat = load_scenario(cale.name)

    assert rezultat["hazards"][0].geometry == geometrie
    risc = rezultat["tower_risks"][0]
    assert risc.flood_label is None
    assert risc.flood_probability is None
    assert risc.flood_depth is None
