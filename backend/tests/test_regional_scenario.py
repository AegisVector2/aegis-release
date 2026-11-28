from collections import Counter
from dataclasses import replace

import pytest

from services.regional_scenario import (
    RegionalCell,
    RegionalSnapshot,
    build_regional_scenario,
    load_regional_snapshot,
    watch_signal_classes,
)
from services.regional_watch import list_regional_watch_assets


@pytest.fixture(scope="module", params=("galati", "grecia"))
def sursa(request):
    return load_regional_snapshot(request.param)


def test_reproducible_and_independent_of_input_order(sursa):
    inversat = replace(sursa, cells=sursa.cells[::-1])
    rezultat = build_regional_scenario(sursa, "watch_correlated-v1")
    assert rezultat == build_regional_scenario(inversat, "watch_correlated-v1", 42)
    altul = build_regional_scenario(sursa, "watch_correlated-v1", 43)
    assert rezultat.scenario_id != altul.scenario_id
    assert {nod.asset_id for nod in rezultat.nodes if nod.failed} != {
        nod.asset_id for nod in altul.nodes if nod.failed
    }


def test_zones_disjoint_and_population_conserved(sursa):
    adevar = build_regional_scenario(sursa)
    pas = adevar.parameters.grid_size_m
    origini = set()
    ids = {nod.asset_id for nod in adevar.nodes}
    for zona in adevar.zones:
        x, y, dreapta, sus = zona.bounds_m
        assert x % pas == y % pas == 0
        assert (dreapta - x, sus - y) == (pas, pas)
        assert (x, y) not in origini
        origini.add((x, y))
        assert zona.covering_ids
        assert set(zona.covering_ids) <= ids
        assert len(set(zona.covering_ids)) == len(zona.covering_ids)
    assert sum(zona.population for zona in adevar.zones) == 50_000
    assert max(zona.population for zona in adevar.zones) - min(
        zona.population for zona in adevar.zones
    ) <= 1
    assert adevar.services == ()


def test_profiles_preserve_failures_access_and_marginal_durations(sursa):
    numar_defecte, numar_blocate = {"galati": (14, 1), "grecia": (77, 8)}[sursa.region]
    independent = build_regional_scenario(sursa)
    corelat = build_regional_scenario(sursa, "watch_correlated-v1")
    assert independent.scenario_id != corelat.scenario_id
    assert independent.zones == corelat.zones
    assert len([nod for nod in independent.nodes if nod.failed]) == numar_defecte
    assert len([nod for nod in independent.nodes if not nod.accessible]) == numar_blocate
    assert {
        nod.asset_id: (nod.failed, nod.accessible, nod.effort_hours[0])
        for nod in independent.nodes
    } == {
        nod.asset_id: (nod.failed, nod.accessible, nod.effort_hours[0])
        for nod in corelat.nodes
    }
    for accesibil in (False, True):
        initiale = [nod for nod in independent.nodes if nod.failed and nod.accessible == accesibil]
        modificate = [nod for nod in corelat.nodes if nod.failed and nod.accessible == accesibil]
        assert Counter(nod.repair_hours for nod in initiale) == Counter(
            nod.repair_hours for nod in modificate
        )
        for index in range(4):
            assert Counter(nod.effort_hours[index] for nod in initiale) == Counter(
                nod.effort_hours[index] for nod in modificate
            )
    assert any(a.effort_hours != b.effort_hours for a, b in zip(independent.nodes, corelat.nodes))


def test_watch_signal_changes_leave_independent_truth_unchanged(sursa):
    modificate = tuple(replace(
        celula, road_access_status="Isolated", direct_flood_prob=None,
        power_cascade_risk=None,
    ) for celula in sursa.cells)
    initial = build_regional_scenario(sursa)
    actual = build_regional_scenario(replace(sursa, cells=modificate))
    assert actual.nodes == initial.nodes
    assert actual.zones == initial.zones
    assert actual.scenario_id != initial.scenario_id


def test_builder_leaves_watch_and_snapshot_unchanged(sursa):
    inventar = list_regional_watch_assets(sursa.region).model_dump()
    copie = load_regional_snapshot(sursa.region)
    build_regional_scenario(sursa, "watch_correlated-v1")
    assert list_regional_watch_assets(sursa.region).model_dump() == inventar
    assert sursa == copie
    assert all(celula.asset_id.startswith(f"{sursa.region}:cell:") for celula in sursa.cells)
    assert all(activ["operational_status"] is None for activ in inventar["assets"])


def test_colocated_ids_remain_distinct_and_cover_same_zones():
    sursa = RegionalSnapshot("grecia", (
        RegionalCell("grecia:cell:A", 22.5, 39.6),
        RegionalCell("grecia:cell:B", 22.5, 39.6),
    ))
    adevar = build_regional_scenario(sursa)
    ids = tuple(celula.asset_id for celula in sursa.cells)
    assert tuple(nod.asset_id for nod in adevar.nodes) == ids
    assert all(zona.covering_ids == ids for zona in adevar.zones)


def test_missing_and_zero_watch_signals_are_distinct():
    sursa = RegionalSnapshot("grecia", (
        RegionalCell("grecia:cell:A", 22.5, 39.6, "Unconnected / Off-Network", 0),
        RegionalCell("grecia:cell:B", 22.5, 39.6, "Passable"),
    ))
    drum, mediu, energie = watch_signal_classes(sursa)
    assert drum == {"grecia:cell:B": 0}
    assert mediu == {"grecia:cell:A": 0}
    assert energie == {}
    assert build_regional_scenario(sursa, "watch_correlated-v1").zones


@pytest.mark.parametrize("seed", [-1, 2**32, True, 0.5])
def test_invalid_seed(seed):
    with pytest.raises(ValueError, match="Invalid seed"):
        build_regional_scenario(RegionalSnapshot("galati", ()), seed=seed)


def test_rejects_mast_and_duplicate_ids():
    celula = RegionalCell("galati:cell:A", 27.8, 45.5)
    catarg = replace(celula, asset_id="galati:physical_mast:A")
    for celule in ((celula, celula), (celula, catarg), ()):
        with pytest.raises(ValueError, match="Invalid regional cell inventory"):
            build_regional_scenario(RegionalSnapshot("galati", celule))
