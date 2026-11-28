
import pytest

from services.loader import load_scenario

from services.simulation import (
    simulate_recovery,
    compare_strategies
)


# Verificam simularea strategiei conventionale
def test_conventional_simulation():

    scenariu = load_scenario()

    rezultat = simulate_recovery(
        scenariu["towers"],
        scenariu["population_zones"],
        ["T1", "T2"]
    )

    assert rezultat["person_hours_lost"] == 12000
    assert rezultat["total_repair_time"] == 5
    assert rezultat["final_disconnected"] == 0


# Verificam simularea strategiei optimizate
def test_optimized_simulation():

    scenariu = load_scenario()

    rezultat = simulate_recovery(
        scenariu["towers"],
        scenariu["population_zones"],
        ["T2", "T1"]
    )

    assert rezultat["person_hours_lost"] == 7000
    assert rezultat["total_repair_time"] == 5
    assert rezultat["total_reconnected"] == 3000


# Verificam compararea strategiilor
def test_compare_strategies():

    scenariu = load_scenario()

    rezultat = compare_strategies(
        scenariu["towers"],
        scenariu["population_zones"],
        scenariu["critical_services"]
    )

    assert rezultat["person_hours_saved"] == 5000
    assert rezultat["improvement_percent"] == 41.67

    assert rezultat["conventional"]["service_hours_lost"] == 4
    assert rezultat["priority"]["service_hours_lost"] == 1


# Verificam evolutia in timp a retelei
def test_recovery_timeline():

    scenariu = load_scenario()

    rezultat = simulate_recovery(
        scenariu["towers"],
        scenariu["population_zones"],
        ["T2", "T1"]
    )

    evolutie = rezultat["timeline"]

    assert len(evolutie) == 3

    assert evolutie[0]["disconnected"] == 3000
    assert evolutie[1]["disconnected"] == 1000
    assert evolutie[2]["disconnected"] == 0

    assert evolutie[0]["time"] == 0
    assert evolutie[1]["time"] == 1
    assert evolutie[2]["time"] == 5

    assert evolutie[1]["tower_id"] == "T2"
    assert evolutie[2]["tower_id"] == "T1"

    assert evolutie[1]["reconnected"] == 2000
    assert evolutie[2]["reconnected"] == 1000


# Verificam ca datele initiale nu sunt modificate
def test_original_data_unchanged():

    scenariu = load_scenario()

    antene = scenariu["towers"]

    stari_initiale = []

    for antena in antene:
        stari_initiale.append(antena.status)

    simulate_recovery(
        antene,
        scenariu["population_zones"],
        ["T2", "T1"]
    )

    for i in range(len(antene)):
        assert antene[i].status == stari_initiale[i]


# Verificam detectarea unei antene inexistente
def test_invalid_tower():

    scenariu = load_scenario()

    with pytest.raises(ValueError):

        simulate_recovery(
            scenariu["towers"],
            scenariu["population_zones"],
            ["T999"]
        )


# Verificam respingerea unei antene inaccesibile
def test_inaccessible_tower():

    scenariu = load_scenario()

    scenariu["towers"][0].accessible = False

    with pytest.raises(ValueError):

        simulate_recovery(
            scenariu["towers"],
            scenariu["population_zones"],
            ["T1"]
        )
