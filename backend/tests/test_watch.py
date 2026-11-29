import pytest

from models import Hazard, TowerRisk
from services.loader import load_scenario

from services.watch import (
    classify_risk,
    tower_intersects_hazard,
    exposed_towers,
    assess_network,
    watch_summary
)


# Construim o zona inundata pentru testare
def create_test_hazard():

    return Hazard(
        id="H1",
        type="flood",
        severity=0.8,
        source="simulated",
        geometry={
            "type": "Polygon",
            "coordinates": [[
                [27.99, 45.39],
                [28.01, 45.39],
                [28.01, 45.41],
                [27.99, 45.41],
                [27.99, 45.39]
            ]]
        }
    )


# Verificam clasificarea riscurilor
def test_classify_risk():

    assert classify_risk(None) == "unknown"
    assert classify_risk(0.10) == "low"
    assert classify_risk(0.35) == "medium"
    assert classify_risk(0.60) == "high"
    assert classify_risk(0.85) == "critical"


# Verificam probabilitatile invalide
def test_invalid_probability():

    with pytest.raises(ValueError):
        classify_risk(-0.1)

    with pytest.raises(ValueError):
        classify_risk(1.1)


# Verificam intersectia antenelor cu zona inundata
def test_hazard_intersection():

    scenariu = load_scenario()
    antene = scenariu["towers"]
    pericol = create_test_hazard()

    assert tower_intersects_hazard(antene[0], pericol)
    assert not tower_intersects_hazard(antene[1], pericol)
    assert not tower_intersects_hazard(antene[2], pericol)


# Verificam identificarea antenelor expuse
def test_exposed_towers():

    scenariu = load_scenario()
    pericol = create_test_hazard()

    antene_expuse = exposed_towers(
        scenariu["towers"],
        pericol
    )

    assert len(antene_expuse) == 1


# Verificam evaluarea fara date de risc
def test_unknown_risks():

    scenariu = load_scenario()

    evaluari = assess_network(
        scenariu["towers"],
        [],
        []
    )

    assert len(evaluari) == 3

    for evaluare in evaluari:
        assert evaluare["risk_level"] == "unknown"


# Verificam integrarea rezultatelor ML
def test_ml_risks():

    scenariu = load_scenario()

    riscuri = [
        TowerRisk(
            tower_id="T1",
            flood_probability=0.85,
            source="simulated"
        ),
        TowerRisk(
            tower_id="T2",
            flood_probability=0.60,
            source="simulated"
        ),
        TowerRisk(
            tower_id="T3",
            flood_probability=0.10,
            source="simulated"
        )
    ]

    evaluari = assess_network(
        scenariu["towers"],
        [],
        riscuri
    )

    assert evaluari[0]["risk_level"] == "critical"
    assert evaluari[1]["risk_level"] == "high"
    assert evaluari[2]["risk_level"] == "low"


# Verificam statisticile generale Watch
def test_watch_summary():

    scenariu = load_scenario()

    evaluari = assess_network(
        scenariu["towers"],
        [create_test_hazard()],
        []
    )

    rezumat = watch_summary(evaluari)

    assert rezumat["total_towers"] == 3
    assert rezumat["hazard_intersections"] == 1
    assert rezumat["unknown_flood_exposure"] == 3
    assert rezumat["high_risk_towers"] == 0
    assert rezumat["risk_distribution"]["unknown"] == 3
