from collections import defaultdict
from dataclasses import asdict, dataclass
from hashlib import sha256
from json import dumps
from math import cos, floor, radians

from services.regions import get_region_manifest
from services.regional_watch import list_regional_watch_assets


BUILDER_VERSION = "1"
PROFILES = ("independent-v1", "watch_correlated-v1")
_SEMNALE = ("road_access_status", "direct_flood_prob", "power_cascade_risk")
_RAZA_PAMANT_M = 6_371_008.8


@dataclass(frozen=True)
class RegionalParameters:
    grid_size_m: int = 1000
    coverage_radius_m: int = 2000
    population: int = 50_000
    failure_percent: int = 30
    inaccessible_percent: int = 10
    base_hours: tuple[int, ...] = (1, 2, 3)
    supplement_hours: tuple[int, ...] = (0, 1, 2)
    rank_match_percent: int = 50
    crew_count: int = 1
    travel_model: str = "none"


@dataclass(frozen=True)
class RegionalCell:
    asset_id: str
    longitude: float
    latitude: float
    road_access_status: str | None = None
    direct_flood_prob: float | None = None
    power_cascade_risk: float | None = None


@dataclass(frozen=True)
class RegionalSnapshot:
    region: str
    cells: tuple[RegionalCell, ...]
    source_archive: str | None = None
    source_manifest: str | None = None
    event_date: str | None = None


@dataclass(frozen=True)
class SyntheticNode:
    asset_id: str
    longitude: float
    latitude: float
    failed: bool
    accessible: bool
    effort_hours: tuple[float, float, float, float]

    @property
    def repair_hours(self) -> float:
        return sum(self.effort_hours)


@dataclass(frozen=True)
class SyntheticZone:
    zone_id: str
    bounds_m: tuple[int, int, int, int]
    longitude: float
    latitude: float
    population: int
    covering_ids: tuple[str, ...]


@dataclass(frozen=True)
class SyntheticService:
    service_id: str
    zone_id: str
    priority: int = 1


@dataclass(frozen=True)
class SimulationTruth:
    scenario_id: str
    region: str
    profile: str
    seed: int
    input_fingerprint: str
    parameters: RegionalParameters
    origin: tuple[float, float]
    nodes: tuple[SyntheticNode, ...]
    zones: tuple[SyntheticZone, ...]
    services: tuple[SyntheticService, ...] = ()


def load_regional_snapshot(region: str) -> RegionalSnapshot:
    """Read source coordinates and the three planning signals from Regional Watch."""
    inventar = list_regional_watch_assets(region, asset_type="cell")
    manifest = get_region_manifest(region)
    celule = tuple(sorted((
        RegionalCell(
            activ.asset_id, activ.longitude, activ.latitude,
            activ.road_access_status, activ.direct_flood_prob, activ.power_cascade_risk,
        )
        for activ in inventar.assets
    ), key=lambda celula: celula.asset_id))
    return RegionalSnapshot(
        region, celule, manifest["source_archive"],
        manifest["source_manifest"], manifest["event_date"],
    )


def _amprenta(valoare) -> str:
    continut = dumps(valoare, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(continut.encode("utf-8")).hexdigest()


def _extragere(seed, regiune, componenta, identificator) -> int:
    return int(_amprenta([BUILDER_VERSION, seed, regiune, componenta, identificator]), 16)


def _cota(numar, procent) -> int:
    return (numar * procent + 50) // 100


def _clasa_drum(valoare):
    categorie = (valoare or "").split(" ", 1)[0]
    return {"Passable": 0, "Degraded": 1, "Isolated": 2}.get(categorie)


def _treimi(celule, camp):
    prezente = sorted(
        (celula for celula in celule if getattr(celula, camp) is not None),
        key=lambda celula: (getattr(celula, camp), celula.asset_id),
    )
    return {
        celula.asset_id: 3 * index // len(prezente)
        for index, celula in enumerate(prezente)
    }


def watch_signal_classes(snapshot: RegionalSnapshot) -> tuple[dict[str, int], ...]:
    """Return access classes and regional risk terciles keyed by canonical ID."""
    drumuri = {}
    for celula in snapshot.cells:
        categorie = _clasa_drum(celula.road_access_status)
        if categorie is not None:
            drumuri[celula.asset_id] = categorie
    return (drumuri, *(_treimi(snapshot.cells, camp) for camp in _SEMNALE[1:]))


def _zone(celule, parametri, rang):
    lon_origine = sum(celula.longitude for celula in celule) / len(celule)
    lat_origine = sum(celula.latitude for celula in celule) / len(celule)
    scara_lat = _RAZA_PAMANT_M * radians(1)
    scara_lon = scara_lat * cos(radians(lat_origine))
    pas = parametri.grid_size_m
    raza = parametri.coverage_radius_m
    acoperire = defaultdict(list)
    for celula in celule:
        x = (celula.longitude - lon_origine) * scara_lon
        y = (celula.latitude - lat_origine) * scara_lat
        for i in range(floor((x - raza) / pas), floor((x + raza) / pas) + 1):
            for j in range(floor((y - raza) / pas), floor((y + raza) / pas) + 1):
                distanta_patrata = ((i + 0.5) * pas - x) ** 2 + ((j + 0.5) * pas - y) ** 2
                if distanta_patrata <= raza ** 2:
                    acoperire[i, j].append(celula.asset_id)

    def id_zona(pozitie):
        i, j = pozitie
        return f"grid:{i}:{j}"

    if not acoperire:
        raise ValueError("No covered synthetic zones")
    baza, rest = divmod(parametri.population, len(acoperire))
    ordine = sorted(acoperire, key=lambda pozitie: rang("population", id_zona(pozitie)))
    bonus = set(ordine[:rest])
    zone = tuple(
        SyntheticZone(
            id_zona((i, j)), (i * pas, j * pas, (i + 1) * pas, (j + 1) * pas),
            lon_origine + ((i + 0.5) * pas) / scara_lon,
            lat_origine + ((j + 0.5) * pas) / scara_lat,
            baza + int((i, j) in bonus), tuple(ids),
        )
        for (i, j), ids in sorted(acoperire.items())
    )
    return (lon_origine, lat_origine), zone


def _potriveste_suplimente(efort, eligibile, clase, procent, rang):
    for index, categorii in enumerate(clase, start=1):
        grupe = defaultdict(list)
        for identificator in eligibile:
            if identificator in categorii:
                # Permutarile in aceeasi grupa conserva si duratele totale.
                rest = sum(efort[identificator]) - efort[identificator][index]
                grupe[rest].append(identificator)
        for grup in grupe.values():
            ordine = sorted(grup, key=lambda id_activ: (rang(f"match:{index}", id_activ), id_activ))
            selectate = ordine[:_cota(len(ordine), procent)]
            valori = sorted(efort[id_activ][index] for id_activ in selectate)
            selectate.sort(key=lambda id_activ: (
                categorii[id_activ], rang(f"tie:{index}", id_activ), id_activ,
            ))
            for identificator, valoare in zip(selectate, valori):
                efort[identificator][index] = valoare


def build_regional_scenario(
    snapshot: RegionalSnapshot, profile: str = PROFILES[0], seed: int = 42,
) -> SimulationTruth:
    """Build one immutable synthetic scenario from a canonical source snapshot."""
    if profile not in PROFILES:
        raise ValueError("Unknown regional profile")
    if type(seed) is not int or not 0 <= seed <= 2**32 - 1:
        raise ValueError("Invalid seed")
    celule = tuple(sorted(snapshot.cells, key=lambda celula: celula.asset_id))
    prefix = f"{snapshot.region}:cell:"
    ids = [celula.asset_id for celula in celule]
    if not ids or len(set(ids)) != len(ids) or any(
        not identificator.startswith(prefix) or len(identificator) == len(prefix)
        for identificator in ids
    ):
        raise ValueError("Invalid regional cell inventory")

    parametri = RegionalParameters()

    def rang(componenta, identificator):
        return _extragere(seed, snapshot.region, componenta, identificator)

    def selectie(candidati, procent, componenta):
        ordine = sorted(candidati, key=lambda identificator: (rang(componenta, identificator), identificator))
        return set(ordine[:_cota(len(ordine), procent)])

    defecte = selectie(ids, parametri.failure_percent, "failure")
    blocate = selectie(defecte, parametri.inaccessible_percent, "access")
    eligibile = sorted(defecte - blocate)
    componente = ("duration:base", "duration:access", "duration:environment", "duration:energy")
    distributii = (parametri.base_hours,) + (parametri.supplement_hours,) * 3
    efort = {
        identificator: [
            valori[rang(componenta, identificator) % len(valori)]
            for componenta, valori in zip(componente, distributii)
        ]
        for identificator in sorted(defecte)
    }
    if profile == "watch_correlated-v1":
        _potriveste_suplimente(
            efort, eligibile, watch_signal_classes(snapshot), parametri.rank_match_percent, rang,
        )

    originea, zone = _zone(celule, parametri, rang)
    amprenta = _amprenta([
        snapshot.region, snapshot.source_archive, snapshot.source_manifest,
        snapshot.event_date, [asdict(celula) for celula in celule],
    ])
    scenariu_id = _amprenta([BUILDER_VERSION, profile, seed, asdict(parametri), amprenta])
    noduri = tuple(
        SyntheticNode(
            celula.asset_id, celula.longitude, celula.latitude,
            celula.asset_id in defecte, celula.asset_id not in blocate,
            tuple(efort.get(celula.asset_id, (0, 0, 0, 0))),
        )
        for celula in celule
    )
    return SimulationTruth(
        scenariu_id, snapshot.region, profile, seed, amprenta, parametri, originea, noduri, zone,
    )
