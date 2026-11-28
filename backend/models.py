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
    tower_id: str
    status: Literal["operational", "damaged", "offline"]
    timestamp: int = Field(ge=0)
    nonce: str = Field(min_length=1)
    signature: str = Field(min_length=1)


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
