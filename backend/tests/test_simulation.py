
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
    assert rezultat["simulation_horizon"] == 48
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

    assert len(evolutie) == 4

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

    assert evolutie[3] == {
        "time": 48,
        "tower_id": None,
        "disconnected": 0,
        "reconnected": 0,
        "disconnected_services": 0,
        "reconnected_services": 0
    }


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


def test_all_towers_inaccessible():

    scenariu = load_scenario()
    for antena in scenariu["towers"]:
        antena.status = "offline"
        antena.accessible = False

    comparatie = compare_strategies(
        scenariu["towers"],
        scenariu["population_zones"],
        scenariu["critical_services"]
    )

    assert comparatie["simulation_horizon"] == 48
    for strategie in ("conventional", "optimized", "priority"):
        rezultat = comparatie[strategie]
        assert rezultat["repair_order"] == []
        assert rezultat["total_repair_time"] == 0
        assert rezultat["simulation_horizon"] == 48
        assert rezultat["person_hours_lost"] == 5000 * 48
        assert rezultat["service_hours_lost"] == 48
        assert rezultat["weighted_service_hours_lost"] == 5 * 48
        assert [punct["time"] for punct in rezultat["timeline"]] == [0, 48]
        assert rezultat["timeline"][-1]["disconnected"] == 5000
        assert rezultat["timeline"][-1]["disconnected_services"] == 1


def test_fully_operational_network():

    scenariu = load_scenario()
    for antena in scenariu["towers"]:
        antena.status = "operational"

    rezultat = simulate_recovery(
        scenariu["towers"],
        scenariu["population_zones"],
        [],
        scenariu["critical_services"]
    )

    assert rezultat["total_repair_time"] == 0
    assert rezultat["simulation_horizon"] == 48
    assert rezultat["person_hours_lost"] == 0
    assert rezultat["service_hours_lost"] == 0
    assert rezultat["weighted_service_hours_lost"] == 0
    assert [punct["time"] for punct in rezultat["timeline"]] == [0, 48]


def test_population_still_disconnected_after_repairs():

    scenariu = load_scenario()
    scenariu["towers"][0].accessible = False
    scenariu["towers"][0].repair_time = 100

    comparatie = compare_strategies(
        scenariu["towers"], scenariu["population_zones"]
    )
    rezultat = comparatie["optimized"]

    assert comparatie["simulation_horizon"] == 48
    assert rezultat["repair_order"] == ["T2"]
    assert rezultat["total_repair_time"] == 1
    assert rezultat["final_disconnected"] == 1000
    assert rezultat["person_hours_lost"] == 3000 + 1000 * 47
    assert rezultat["timeline"][-1]["disconnected"] == 1000


def test_critical_services_still_disconnected_after_repairs():

    scenariu = load_scenario()
    scenariu["critical_services"][0].zone_id = "Z1"

    rezultat = simulate_recovery(
        scenariu["towers"],
        scenariu["population_zones"],
        ["T2"],
        scenariu["critical_services"]
    )

    assert rezultat["final_disconnected_services"] == 1
    assert rezultat["service_hours_lost"] == 48
    assert rezultat["weighted_service_hours_lost"] == 5 * 48
    assert rezultat["timeline"][-1]["disconnected_services"] == 1
    assert rezultat["timeline"][-1]["reconnected_services"] == 0


def test_repairs_longer_than_default_horizon():

    scenariu = load_scenario()
    scenariu["towers"][0].repair_time = 50

    rezultat = simulate_recovery(
        scenariu["towers"], scenariu["population_zones"], ["T1"]
    )

    assert rezultat["total_repair_time"] == 50
    assert rezultat["simulation_horizon"] == 50
    assert rezultat["person_hours_lost"] == 3000 * 50
    assert rezultat["timeline"][-1]["time"] == 50
    assert rezultat["timeline"][-1]["tower_id"] == "T1"

    comparatie = compare_strategies(
        scenariu["towers"], scenariu["population_zones"]
    )

    assert comparatie["simulation_horizon"] == 51
    for strategie in ("conventional", "optimized", "priority"):
        rezultat = comparatie[strategie]
        assert rezultat["simulation_horizon"] == 51
        assert rezultat["total_repair_time"] == 51
        assert rezultat["timeline"][-1]["time"] == 51


@pytest.mark.parametrize("orizont", [5, 8])
def test_explicit_horizon(orizont):

    scenariu = load_scenario()
    comparatie = compare_strategies(
        scenariu["towers"], scenariu["population_zones"], orizont=orizont
    )

    assert comparatie["simulation_horizon"] == orizont
    for strategie in ("conventional", "optimized", "priority"):
        rezultat = comparatie[strategie]
        assert rezultat["total_repair_time"] == 5
        assert rezultat["simulation_horizon"] == orizont
        assert rezultat["timeline"][-1]["time"] == orizont


def test_insufficient_explicit_horizon():

    scenariu = load_scenario()
    with pytest.raises(ValueError, match="Invalid simulation horizon"):
        compare_strategies(
            scenariu["towers"], scenariu["population_zones"], orizont=4.99
        )


def test_fractional_repair_times():

    scenariu = load_scenario()
    scenariu["towers"][0].repair_time = 0.1
    scenariu["towers"][1].repair_time = 0.2

    rezultat = simulate_recovery(
        scenariu["towers"],
        scenariu["population_zones"],
        ["T2", "T1"],
        orizont=0.3
    )

    assert rezultat["total_repair_time"] == pytest.approx(0.3)
    assert rezultat["simulation_horizon"] == 0.3
    assert rezultat["person_hours_lost"] == pytest.approx(700)
    assert [punct["time"] for punct in rezultat["timeline"]] == [0, 0.2, 0.3]
    assert rezultat["timeline"][-1]["tower_id"] == "T1"
