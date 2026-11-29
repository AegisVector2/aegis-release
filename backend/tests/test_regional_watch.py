import json

import pytest

from services import regional_watch, regions


@pytest.mark.parametrize(
    "regiune,tip,total,niveluri,prioritare,expunere,acces",
    [
        ("galati", "cell", 45, (3, 16, 16, 10, 0), 26, (0, 0, 45), (30, 5, 4, 6, 0)),
        ("galati", "physical_mast", 6, (4, 1, 1, 0, 0), 1, (0, 0, 6), (5, 1, 0, 0, 0)),
        ("grecia", "cell", 255, (36, 136, 60, 23, 0), 83, (49, 206, 0), (201, 0, 54, 0, 0)),
        ("grecia", "physical_mast", 34, (6, 15, 7, 6, 0), 13, (10, 24, 0), (24, 0, 10, 0, 0)),
    ],
)
def test_statistici_pe_categorii(regiune, tip, total, niveluri, prioritare, expunere, acces):
    statistici = regional_watch.get_regional_watch_summary(regiune).assets_by_type[tip]
    assert statistici.total == statistici.unknown_operational_status == total
    assert statistici.risk_tiers == dict(zip(("Low", "Medium", "High", "Critical", "Unknown"), niveluri))
    assert statistici.high_or_critical == prioritare
    assert (
        statistici.observed_flooded, statistici.observed_not_flooded, statistici.unknown_flood_exposure
    ) == expunere
    assert statistici.estimated_road_access == dict(zip(
        ("Passable", "Degraded", "Isolated", "Unconnected", "Unknown"), acces
    ))
    assert 0 < statistici.failure_causes["Upstream Power Grid Flood Risk"] <= total


@pytest.mark.parametrize("regiune,total,tipuri,intersectii,legaturi", [
    ("galati", 383, (242, 101, 40), 6, 45),
    ("grecia", 121, (104, 12, 5), 27, 83),
])
def test_statistici_energie(regiune, total, tipuri, intersectii, legaturi):
    rezumat = regional_watch.get_regional_watch_summary(regiune)
    assert rezumat.power.model_dump() == {
        "total": total,
        "by_type": dict(zip(("line", "substation", "transformer"), tipuri)),
        "lines_flagged_as_intersecting_flood": intersectii,
        "estimated_cascade_links": legaturi,
    }
    assert rezumat.provenance.source_archive == f"{regiune}_export.zip"


def test_identificatori_si_ordine():
    globali = set()
    for regiune in ("galati", "grecia"):
        active = regional_watch.list_regional_watch_assets(regiune).assets
        assert len({activ.asset_id for activ in active}) == len(active)
        assert not globali.intersection(activ.asset_id for activ in active)
        globali.update(activ.asset_id for activ in active)
        perechi = [(-activ.risk_score, activ.asset_id) for activ in active]
        assert len({scor for scor, _ in perechi}) < len(perechi)
        assert perechi == sorted(perechi)
        for activ in active:
            assert activ.asset_id == f"{regiune}:{activ.asset_type}:{activ.source_id}"
            if activ.asset_type == "cell":
                assert activ.source_id == activ.site_id
                assert activ.provenance.source == "OpenCelliD"
            else:
                assert activ.source_id == activ.osm_id
                assert activ.site_id
                assert activ.provenance.source == "OSM"
            assert activ.operational_status is None


def test_cache_reutilizeaza_normalizarea_si_protejeaza_rezultatele(monkeypatch):
    regional_watch._incarca.cache_clear()
    citeste = regions.get_region_layer
    citiri = []

    def urmareste(regiune, strat):
        citiri.append(strat)
        return citeste(regiune, strat)

    monkeypatch.setattr(regions, "get_region_layer", urmareste)
    rezumat = regional_watch.get_regional_watch_summary("galati")
    rezumat.assets_by_type["cell"].total = 0
    assert regional_watch.get_regional_watch_summary("galati").assets_by_type["cell"].total == 45
    rezultat = regional_watch.list_regional_watch_assets("galati")
    activ = rezultat.assets[0]
    scor = activ.risk_score
    activ.risk_score = None
    assert regional_watch.get_regional_watch_asset("galati", activ.asset_id).risk_score == scor
    assert citiri == ["cell_points", "physical_masts", "power_grid_scored", "cascade_links"]


def test_campuri_optionale_si_ordine_cu_zero(monkeypatch):
    citeste = regions.get_region_layer

    def inlocuieste(regiune, strat):
        continut = citeste(regiune, strat)
        if strat != "cell_points":
            return continut
        document = json.loads(continut)
        primul, al_doilea, al_treilea = [date["properties"] for date in document["features"][:3]]
        primul.update(risk_score=0, direct_flood_prob=0, power_cascade_risk=0, flooded_observed=False)
        al_doilea.update(risk_score=None, risk_tier=None, flooded_observed=None)
        al_treilea.pop("risk_score")
        al_treilea.pop("risk_tier")
        return json.dumps(document).encode()

    regional_watch._incarca.cache_clear()
    monkeypatch.setattr(regions, "get_region_layer", inlocuieste)
    try:
        inventar = regional_watch.list_regional_watch_assets("galati", asset_type="cell")
        zero, *necunoscute = inventar.assets[-3:]
        valori = zero.model_dump(exclude_unset=True)
        assert valori["risk_score"] == valori["direct_flood_prob"] == valori["power_cascade_risk"] == 0
        assert valori["flooded_observed"] is False
        assert all(activ.risk_score is None for activ in necunoscute)
        assert [activ.asset_id for activ in necunoscute] == sorted(activ.asset_id for activ in necunoscute)
        forme = [activ.model_dump(exclude_unset=True) for activ in necunoscute]
        assert sum("risk_score" in forma for forma in forme) == 1
        assert next(forma for forma in forme if "risk_score" in forma)["flooded_observed"] is None
        assert sum("flooded_observed" in forma for forma in forme) == 1
        assert regional_watch.list_regional_watch_assets("galati", risk_tier="Unknown").assets == necunoscute
        statistici = regional_watch.get_regional_watch_summary("galati").assets_by_type["cell"]
        assert (statistici.observed_not_flooded, statistici.unknown_flood_exposure) == (1, 44)
    finally:
        regional_watch._incarca.cache_clear()
