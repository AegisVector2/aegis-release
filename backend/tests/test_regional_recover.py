from dataclasses import FrozenInstanceError, asdict, replace

import pytest

from services import regional_recover
from services.regional_recover import (
    PlanningJob,
    PlanningView,
    build_planning_view,
    compare_regional_recovery,
    evaluate_regional_scenario,
    plan_recovery,
)
from services.regional_scenario import (
    RegionalCell,
    RegionalParameters,
    RegionalSnapshot,
    SimulationTruth,
    SyntheticNode,
    SyntheticService,
    SyntheticZone,
    load_regional_snapshot,
)


_A = "galati:cell:A"
_B = "galati:cell:B"


def _nod(identificator, durata=1, accesibil=True, defect=True):
    return SyntheticNode(identificator, 27.8, 45.5, defect, accesibil, (durata, 0, 0, 0))


def _zona(identificator, persoane, *ids):
    return SyntheticZone(identificator, (0, 0, 1000, 1000), 27.8, 45.5, persoane, ids)


def _scenariu(noduri, zone, servicii=()):
    return SimulationTruth(
        "fixture", "galati", "independent-v1", 42, "fixture",
        RegionalParameters(), (27.8, 45.5), noduri, zone, servicii,
    )


def _sursa(*celule):
    return RegionalSnapshot("galati", celule)


def test_planning_views_do_not_carry_effective_durations():
    adevar = _scenariu((_nod(_A, 29), _nod(_B, 93, False)), (_zona("z", 10, _A),))
    sursa = _sursa(RegionalCell(_A, 27.8, 45.5))
    schimbat = replace(adevar, nodes=(_nod(_A, 17), _nod(_B, 5, False)))
    for strategie in regional_recover.STRATEGIES:
        vedere = build_planning_view(adevar, sursa, strategie)
        assert vedere == build_planning_view(schimbat, sursa, strategie)
        assert asdict(vedere)["jobs"] == ({
            "asset_id": _A, "estimated_hours": None if strategie == "conventional" else 5,
        },)
        assert plan_recovery(vedere) == [_A]
    conventional = build_planning_view(adevar, sursa, "conventional")
    assert conventional.zones == conventional.services == ()
    with pytest.raises(FrozenInstanceError):
        adevar.nodes[0].failed = False


def test_space_replaces_marginal_components_and_falls_back_on_missing_signal():
    adevar = _scenariu((_nod(_A), _nod(_B)), ())
    sursa = _sursa(
        RegionalCell(_A, 27.8, 45.5, "Isolated (Flood-Cut)", 0, None),
        RegionalCell(_B, 27.8, 45.5, "Unconnected / Off-Network"),
    )
    assert build_planning_view(adevar, sursa, "network_optimized").jobs == (
        PlanningJob(_A, 5), PlanningJob(_B, 5),
    )
    assert build_planning_view(adevar, sursa, "space_enabled").jobs == (
        PlanningJob(_A, 5), PlanningJob(_B, 5),
    )
    sursa = _sursa(RegionalCell(_A, 27.8, 45.5, "Isolated", None, None))
    assert build_planning_view(adevar, sursa, "space_enabled").jobs[0].estimated_hours == 5.5


def test_redundant_coverage_is_counted_once_and_recomputed():
    zone = (_zona("comuna", 100, _A, _B), _zona("doar-b", 10, _B))
    adevar = _scenariu((_nod(_A), _nod(_B)), zone)
    rezultat = evaluate_regional_scenario(adevar, _sursa())["strategies"]["network_optimized"]
    assert rezultat["repair_order"] == [_B, _A]
    assert rezultat["initial_disconnected"] == rezultat["total_reconnected"] == 110
    assert [punct["reconnected"] for punct in rezultat["timeline"]] == [0, 110, 0, 0]
    adevar = replace(adevar, nodes=(_nod(_A, defect=False), _nod(_B)))
    rezultat = evaluate_regional_scenario(adevar, _sursa())["strategies"]["network_optimized"]
    assert rezultat["initial_disconnected"] == rezultat["total_reconnected"] == 10


def test_critical_services_are_secondary_and_weighted():
    zone = (_zona("a", 100, _A), _zona("b", 100, _B))
    adevar = _scenariu((_nod(_A), _nod(_B)), zone, (SyntheticService("s", "b", 4),))
    rezultat = evaluate_regional_scenario(adevar, _sursa())["strategies"]["network_optimized"]
    assert rezultat["repair_order"] == [_B, _A]
    assert rezultat["service_hours_lost"] == 1
    assert rezultat["weighted_service_hours_lost"] == 4


def test_zero_duration_and_zero_benefit():
    zone = (_zona("z", 5, _B),)
    vedere = PlanningView("network_optimized", (PlanningJob(_A, 0), PlanningJob(_B, 0)), zones=zone)
    assert plan_recovery(vedere) == [_B, _A]
    adevar = _scenariu((_nod(_A, 0), _nod(_B, 0)), zone)
    rezultat = evaluate_regional_scenario(adevar, _sursa())["strategies"]["network_optimized"]
    assert rezultat["person_hours_lost"] == rezultat["simulated_asset_hours_unavailable"] == 0
    assert [punct["time"] for punct in rezultat["timeline"]] == [0, 0, 0, 48]
    assert rezultat["total_reconnected"] == 5


@pytest.mark.parametrize("orizont", [1, 0, -1, float("nan"), float("inf")])
def test_rejects_insufficient_or_invalid_horizon(orizont):
    adevar = _scenariu((_nod(_A, 2),), ())
    with pytest.raises(ValueError, match="Invalid simulation horizon"):
        evaluate_regional_scenario(adevar, _sursa(), orizont)


def test_inaccessible_assets_and_residual_losses_through_horizon():
    adevar = _scenariu(
        (_nod(_A, 2), _nod(_B, 3, False)),
        (_zona("a", 100, _A), _zona("b", 60, _B)),
        (SyntheticService("s", "b", 3),),
    )
    sursa = _sursa(RegionalCell(_B, 27.8, 45.5, "Passable"))
    rezultate = evaluate_regional_scenario(adevar, sursa, 10)["strategies"]
    for rezultat in rezultate.values():
        assert rezultat["repair_order"] == [_A]
        assert rezultat["person_hours_lost"] == 100 * 2 + 60 * 10
        assert rezultat["service_hours_lost"] == 10
        assert rezultat["weighted_service_hours_lost"] == 30
        assert rezultat["simulated_asset_hours_unavailable"] == 12
        assert rezultat["timeline"][-1]["disconnected"] == rezultat["final_disconnected"] == 60


def test_all_strategies_use_one_truth_and_identical_effective_conditions(monkeypatch):
    sursa = load_regional_snapshot("galati")
    construieste = regional_recover.build_regional_scenario
    simuleaza = regional_recover.simulate_recovery
    capturi = []
    adevaruri = []

    def construieste_o_data(*argumente):
        adevar = construieste(*argumente)
        adevaruri.append(adevar)
        return adevar

    def captureaza(noduri, zone, ordine, servicii, orizont):
        capturi.append((
            [nod.model_dump() for nod in noduri], [zona.model_dump() for zona in zone],
            [serviciu.model_dump() for serviciu in servicii], set(ordine), orizont,
        ))
        return simuleaza(noduri, zone, ordine, servicii, orizont)

    monkeypatch.setattr(regional_recover, "build_regional_scenario", construieste_o_data)
    monkeypatch.setattr(regional_recover, "simulate_recovery", captureaza)
    rezultat = compare_regional_recovery(sursa)
    assert len(adevaruri) == 1
    assert len(capturi) == 3 and capturi[0] == capturi[1] == capturi[2]
    adevar = adevaruri[0]
    durata = sum(nod.repair_hours for nod in adevar.nodes if nod.failed and nod.accessible)
    assert rezultat["simulation_horizon"] == max(48, durata)
    assert adevar == construieste(sursa)


def test_evaluation_order_does_not_change_metrics(monkeypatch):
    sursa = load_regional_snapshot("galati")
    initial = compare_regional_recovery(sursa)
    monkeypatch.setattr(regional_recover, "STRATEGIES", regional_recover.STRATEGIES[::-1])
    efectiv = compare_regional_recovery(sursa)
    assert efectiv == initial


def test_non_permutation_is_rejected(monkeypatch):
    adevar = _scenariu((_nod(_A), _nod(_B)), ())
    monkeypatch.setattr(regional_recover, "plan_recovery", lambda vedere: [_A, _A])
    with pytest.raises(ValueError, match="permute"):
        evaluate_regional_scenario(adevar, _sursa())


def test_space_enabled_loses_and_signed_comparison_is_preserved():
    adevar = _scenariu((_nod(_A), _nod(_B)), (_zona("a", 100, _A), _zona("b", 60, _B)))
    sursa = _sursa(
        RegionalCell(_A, 27.8, 45.5, "Isolated", 1, 1),
        RegionalCell(_B, 27.8, 45.5, "Passable", 0, 0),
        RegionalCell("galati:cell:C", 27.8, 45.5, "Passable", 0.5, 0.5),
    )
    rezultat = evaluate_regional_scenario(adevar, sursa)
    assert rezultat["strategies"]["network_optimized"]["person_hours_lost"] == 220
    assert rezultat["strategies"]["space_enabled"]["person_hours_lost"] == 260
    assert rezultat["deltas_vs_conventional"]["space_enabled"]["person_hours_lost"]["saved"] == -40


def test_space_enabled_ties_without_signals_and_zero_baseline_has_null_percent():
    adevar = _scenariu((_nod(_A), _nod(_B)), ())
    rezultat = evaluate_regional_scenario(adevar, _sursa())
    assert rezultat["strategies"]["network_optimized"] == rezultat["strategies"]["space_enabled"]
    assert rezultat["deltas_vs_conventional"]["space_enabled"]["person_hours_lost"] == {
        "saved": 0, "improvement_percent": None,
    }
