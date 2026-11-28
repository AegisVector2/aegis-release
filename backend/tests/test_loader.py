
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
