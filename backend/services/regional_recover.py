from collections import Counter, defaultdict
from dataclasses import dataclass
from math import fsum, isclose, isfinite
from statistics import mean

from models import CriticalService, PopulationZone, Tower
from services.recover import recovery_score
from services.regional_scenario import (
    RegionalSnapshot,
    SimulationTruth,
    SyntheticService,
    SyntheticZone,
    build_regional_scenario,
    watch_signal_classes,
)
from services.simulation import improvement_percent, simulate_recovery


STRATEGIES = ("conventional", "network_optimized", "space_enabled")
_METRICI = (
    "person_hours_lost", "service_hours_lost", "weighted_service_hours_lost",
    "simulated_asset_hours_unavailable",
)


@dataclass(frozen=True)
class PlanningJob:
    asset_id: str
    estimated_hours: float | None


@dataclass(frozen=True)
class PlanningView:
    strategy: str
    jobs: tuple[PlanningJob, ...]
    operational_ids: frozenset[str] = frozenset()
    zones: tuple[SyntheticZone, ...] = ()
    services: tuple[SyntheticService, ...] = ()


def build_planning_view(
    truth: SimulationTruth, snapshot: RegionalSnapshot, strategy: str,
) -> PlanningView:
    """Project only the information available to the selected planner."""
    if strategy not in STRATEGIES:
        raise ValueError("Unknown regional strategy")

    parametri = truth.parameters
    baza = mean(parametri.base_hours)
    marginala = mean(parametri.supplement_hours)
    clase = watch_signal_classes(snapshot) if strategy == "space_enabled" else ()
    # Tabel fix pe clase; amestecul atenueaza extremele la potrivire partiala.
    fractie = parametri.rank_match_percent / 100
    tabel = tuple(
        (1 - fractie) * marginala + fractie * valoare
        for valoare in parametri.supplement_hours
    )

    lucrari = []
    for nod in truth.nodes:
        if not nod.failed or not nod.accessible:
            continue
        ore = None
        if strategy != "conventional":
            ore = baza + 3 * marginala
        if strategy == "space_enabled":
            ore = baza + sum(
                tabel[categorie] if (categorie := semnal.get(nod.asset_id)) is not None else marginala
                for semnal in clase
            )
        lucrari.append(PlanningJob(nod.asset_id, ore))

    if strategy == "conventional":
        return PlanningView(strategy, tuple(lucrari))
    operationale = frozenset(nod.asset_id for nod in truth.nodes if not nod.failed)
    return PlanningView(strategy, tuple(lucrari), operationale, truth.zones, truth.services)


def plan_recovery(view: PlanningView) -> list[str]:
    """Produce an order using only the supplied planning view."""
    lucrari = sorted(view.jobs, key=lambda lucrare: lucrare.asset_id)
    if view.strategy == "conventional":
        return [lucrare.asset_id for lucrare in lucrari]

    prioritati = Counter()
    for serviciu in view.services:
        prioritati[serviciu.zone_id] += serviciu.priority

    ramase = {
        zona.zone_id for zona in view.zones if view.operational_ids.isdisjoint(zona.covering_ids)
    }
    zone_pe_nod = defaultdict(list)
    for zona in view.zones:
        if zona.zone_id in ramase:
            for identificator in zona.covering_ids:
                zone_pe_nod[identificator].append(zona)

    def scor(lucrare):
        zone = [zona for zona in zone_pe_nod[lucrare.asset_id] if zona.zone_id in ramase]
        persoane = sum(zona.population for zona in zone)
        servicii = sum(prioritati[zona.zone_id] for zona in zone)
        return (
            recovery_score(persoane, lucrare.estimated_hours),
            recovery_score(servicii, lucrare.estimated_hours),
            persoane, servicii,
        )

    ordine = []
    while lucrari:
        aleasa = max(lucrari, key=scor)
        lucrari.remove(aleasa)
        ordine.append(aleasa.asset_id)
        ramase.difference_update(zona.zone_id for zona in zone_pe_nod[aleasa.asset_id])
    return ordine


def _date_motor(adevar):
    noduri = [
        Tower(
            id=nod.asset_id, name=nod.asset_id, latitude=nod.latitude, longitude=nod.longitude,
            status="offline" if nod.failed else "operational", status_source="simulated",
            coverage_radius=adevar.parameters.coverage_radius_m / 1000,
            repair_time=nod.repair_hours, accessible=nod.accessible,
        )
        for nod in adevar.nodes
    ]
    zone = [
        PopulationZone(
            id=zona.zone_id, name=zona.zone_id, latitude=zona.latitude, longitude=zona.longitude,
            population=zona.population, tower_ids=list(zona.covering_ids),
        )
        for zona in adevar.zones
    ]
    servicii = [
        CriticalService(
            id=serviciu.service_id, name=serviciu.service_id, type="synthetic",
            zone_id=serviciu.zone_id, priority=serviciu.priority,
        )
        for serviciu in adevar.services
    ]
    return noduri, zone, servicii


def evaluate_regional_scenario(
    truth: SimulationTruth, snapshot: RegionalSnapshot, horizon_hours: float | None = None,
) -> dict:
    """Evaluate each strategy against the same effective conditions and horizon."""
    noduri, zone, servicii = _date_motor(truth)
    defecte = {nod.asset_id for nod in truth.nodes if nod.failed}
    eligibile = {nod.asset_id for nod in truth.nodes if nod.failed and nod.accessible}
    durata_totala = fsum(nod.repair_hours for nod in truth.nodes if nod.asset_id in eligibile)
    orizont = max(48.0, durata_totala) if horizon_hours is None else horizon_hours
    if not isfinite(orizont) or orizont <= 0 or (
        orizont < durata_totala and not isclose(orizont, durata_totala, rel_tol=1e-12)
    ):
        raise ValueError("Invalid simulation horizon")

    ordini = {}
    for strategie in STRATEGIES:
        vedere = build_planning_view(truth, snapshot, strategie)
        ordine = plan_recovery(vedere)
        if len(ordine) != len(eligibile) or set(ordine) != eligibile:
            raise ValueError("Repair order must permute the eligible jobs")
        ordini[strategie] = ordine

    rezultate = {}
    for strategie, ordine in ordini.items():
        rezultat = simulate_recovery(noduri, zone, ordine, servicii, orizont)
        terminari = {
            punct["tower_id"]: punct["time"]
            for punct in rezultat["timeline"] if punct["tower_id"] is not None
        }
        rezultat["simulated_asset_hours_unavailable"] = fsum(
            terminari.get(identificator, orizont) for identificator in sorted(defecte)
        )
        # Adaptorul Tower este privat; cronologia regionala pastreaza ID-ul celulei.
        for punct in rezultat["timeline"]:
            punct["asset_id"] = punct.pop("tower_id")
        rezultate[strategie] = rezultat

    baza = rezultate["conventional"]
    diferente = {
        strategie: {
            metrica: {
                "saved": baza[metrica] - rezultate[strategie][metrica],
                "improvement_percent": improvement_percent(baza[metrica], rezultate[strategie][metrica]),
            }
            for metrica in _METRICI
        }
        for strategie in STRATEGIES if strategie != "conventional"
    }
    return {
        "scenario_id": truth.scenario_id,
        "region": truth.region,
        "profile": truth.profile,
        "seed": truth.seed,
        "simulation_horizon": orizont,
        "strategies": rezultate,
        "deltas_vs_conventional": diferente,
    }


def compare_regional_recovery(
    snapshot: RegionalSnapshot, profile: str = "independent-v1", seed: int = 42,
    horizon_hours: float | None = None,
) -> dict:
    """Build one scenario and compare all three regional strategies."""
    adevar = build_regional_scenario(snapshot, profile, seed)
    return evaluate_regional_scenario(adevar, snapshot, horizon_hours)
