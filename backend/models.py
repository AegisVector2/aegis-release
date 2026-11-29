from pydantic import ConfigDict, FiniteFloat
from pydantic import BaseModel, Field
from typing import Literal


# Antena de telecomunicatii
class Tower(BaseModel):
    id: str
    name: str
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    status: Literal["operational", "damaged", "offline"]
    coverage_radius: float = Field(gt=0)
    repair_time: float = Field(ge=0)
    accessible: bool = True

    # Provenienta datelor despre infrastructura
    source: str = "simulated"

    # Provenienta starii operationale
    status_source: Literal[
        "simulated", "observed", "unknown"
    ] = "simulated"


# Zona de populatie
class PopulationZone(BaseModel):
    id: str
    name: str
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    population: int = Field(ge=0)
    tower_ids: list[str] = Field(default_factory=list)
    source: str = "simulated"


# Echipa de interventie
class RepairCrew(BaseModel):
    id: str
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    available: bool = True

    # Viteza medie de deplasare in km/h
    travel_speed: float = Field(default=40, gt=0)


# Serviciu esential
class CriticalService(BaseModel):
    id: str
    name: str
    type: str
    zone_id: str
    priority: int = Field(default=1, ge=1, le=5)


# Pericol natural
class Hazard(BaseModel):
    id: str
    type: str
    severity: float = Field(ge=0, le=1)
    geometry: dict
    source: str
    observation_date: str | None = None


# Mesaj de telemetrie
class Telemetry(BaseModel):
    tower_id: str = Field(max_length=128)
    status: Literal["operational", "damaged", "offline"]
    timestamp: int = Field(ge=0)
    nonce: str = Field(min_length=1, max_length=128)
    signature: str = Field(min_length=1, max_length=128)


# Evaluarea expunerii unei antene la inundatii
class TowerRisk(BaseModel):
    tower_id: str

    # Expunerea observata la inundatii
    flood_label: Literal[0, 1] | None = None

    # Probabilitatea estimata de modelul ML
    flood_probability: float | None = Field(
        default=None, ge=0, le=1
    )

    # Adancimea apei in metri
    flood_depth: float | None = Field(
        default=None, ge=0
    )

    source: str
    event_code: str | None = None


# Scenariu complet de simulare
class Scenario(BaseModel):
    name: str
    source: str

    towers: list[Tower]
    population_zones: list[PopulationZone]

    repair_crews: list[RepairCrew] = Field(
        default_factory=list
    )

    critical_services: list[CriticalService] = Field(
        default_factory=list
    )

    hazards: list[Hazard] = Field(
        default_factory=list
    )

    tower_risks: list[TowerRisk] = Field(
        default_factory=list
    )


class RegionalAssetProvenance(BaseModel):
    source: Literal["OpenCelliD", "OSM"]
    layer: Literal["cell_points", "physical_masts"]
    layer_href: str


class RegionalWatchAsset(BaseModel):
    asset_id: str
    source_id: str = Field(min_length=1, pattern=r"^[A-Za-z0-9_-]+$")
    site_id: str | None = None
    osm_id: str | None = None
    asset_type: Literal["cell", "physical_mast"]
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    radio: str | None = None
    risk_score: float | None = Field(default=None, allow_inf_nan=False)
    risk_tier: Literal["Low", "Medium", "High", "Critical", "Unknown"] | None = None
    direct_flood_prob: float | None = Field(default=None, ge=0, le=1)
    power_cascade_risk: float | None = Field(default=None, ge=0, le=1)
    flooded_observed: bool | None = None
    road_access_status: str | None = None
    crew_isolated: bool | None = None
    dispatch_squad: str | None = None
    tactical_action: str | None = None
    failure_causes: list[str] | None = None
    why: list[str] | None = None
    operational_status: None
    provenance: RegionalAssetProvenance


class RegionalAssetStatistics(BaseModel):
    total: int
    risk_tiers: dict[str, int]
    high_or_critical: int
    observed_flooded: int
    observed_not_flooded: int
    unknown_flood_exposure: int
    estimated_road_access: dict[str, int]
    failure_causes: dict[str, int] | None
    unknown_operational_status: int


class RegionalPowerStatistics(BaseModel):
    total: int
    by_type: dict[str, int]
    lines_flagged_as_intersecting_flood: int
    estimated_cascade_links: int


class RegionalWatchProvenance(BaseModel):
    manifest_href: str
    source_archive: str
    source_manifest: str
    event_date: str | None
    declared_active_flood_model: str | None
    layers: dict[str, str]


class RegionalWatchSummary(BaseModel):
    schema_version: Literal[1]
    region: str
    assets_by_type: dict[str, RegionalAssetStatistics]
    power: RegionalPowerStatistics
    provenance: RegionalWatchProvenance


class RegionalWatchInventory(BaseModel):
    schema_version: Literal[1]
    region: str
    assets: list[RegionalWatchAsset]


RegionalRecoveryProfile = Literal["independent-v1", "watch_correlated-v1"]


class RegionalRecoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seed: int = Field(default=42, strict=True, ge=0, le=2**32 - 1)
    profile: RegionalRecoveryProfile = "watch_correlated-v1"
    simulation_horizon: float | None = Field(
        default=None, strict=True, gt=0, le=720, allow_inf_nan=False,
        description="Hours, up to 720. Null selects the automatic horizon.",
    )


class RegionalRecoveryParameters(BaseModel):
    grid_size_m: int
    coverage_radius_m: int
    population: int
    failure_percent: int
    inaccessible_percent: int
    base_hours: list[int]
    supplement_hours: list[int]
    rank_match_percent: int
    crew_count: Literal[1]
    travel_model: Literal["none"]


class RegionalRecoveryInitialStatistics(BaseModel):
    total_nodes: int
    operational_nodes: int
    failed_nodes: int
    inaccessible_nodes: int
    repairable_nodes: int
    covered_zones: int
    initial_disconnected: int
    critical_services: Literal[0]


class RegionalRecoveryProvenance(BaseModel):
    synthetic_simulation: Literal[True]
    coordinates: Literal["regional_exports"]
    risk_signals: Literal["ml"]
    nodes: Literal["simulated_logical_network"]
    population: Literal["synthetic"]
    coverage: Literal["synthetic"]
    failures: Literal["synthetic"]
    repair_durations: Literal["synthetic"]
    effective_access_constraints: Literal["synthetic"]
    crew_model: Literal["single_sequential_crew"]
    travel: Literal["not_modeled"]
    critical_services: Literal["not_included"]
    builder_version: str
    input_fingerprint: str
    manifest_href: str
    source_archive: str
    source_manifest: str
    event_date: str | None
    availability: dict[str, bool] = Field(
        description="Original manifest flags for operational data availability.",
    )


class RegionalRecoveryTimelinePoint(BaseModel):
    time: FiniteFloat
    asset_id: str | None
    disconnected: int
    reconnected: int
    disconnected_services: int
    reconnected_services: int


class RegionalRecoveryStrategy(BaseModel):
    repair_order: list[str]
    initial_disconnected: int
    final_disconnected: int
    total_reconnected: int
    initial_disconnected_services: int
    final_disconnected_services: int
    total_reconnected_services: int
    total_repair_time: FiniteFloat
    simulation_horizon: FiniteFloat
    person_hours_lost: FiniteFloat
    service_hours_lost: FiniteFloat
    weighted_service_hours_lost: FiniteFloat
    simulated_asset_hours_unavailable: FiniteFloat
    timeline: list[RegionalRecoveryTimelinePoint]


class RegionalRecoveryStrategies(BaseModel):
    conventional: RegionalRecoveryStrategy
    network_optimized: RegionalRecoveryStrategy
    space_enabled: RegionalRecoveryStrategy


class RegionalRecoveryMetricDelta(BaseModel):
    saved: FiniteFloat
    improvement_percent: FiniteFloat | None


class RegionalRecoveryMetricDeltas(BaseModel):
    person_hours_lost: RegionalRecoveryMetricDelta
    service_hours_lost: RegionalRecoveryMetricDelta
    weighted_service_hours_lost: RegionalRecoveryMetricDelta
    simulated_asset_hours_unavailable: RegionalRecoveryMetricDelta


class RegionalRecoveryDeltas(BaseModel):
    network_optimized: RegionalRecoveryMetricDeltas
    space_enabled: RegionalRecoveryMetricDeltas


class RegionalRecoveryComparison(BaseModel):
    schema_version: Literal[1]
    region: str
    scenario_id: str
    seed: int
    profile: RegionalRecoveryProfile
    simulation_horizon: FiniteFloat
    parameters: RegionalRecoveryParameters
    initial_statistics: RegionalRecoveryInitialStatistics
    provenance: RegionalRecoveryProvenance
    strategies: RegionalRecoveryStrategies
    deltas_vs_conventional: RegionalRecoveryDeltas
    limitations: list[str]


class RegionalRecoveryError(BaseModel):
    detail: str


class RegionalRecoveryValidationDetail(BaseModel):
    loc: list[str | int]
    msg: str
    type: str
    input: object = None
    ctx: dict[str, object] | None = None


class RegionalRecoveryValidationError(BaseModel):
    detail: str | list[RegionalRecoveryValidationDetail]
