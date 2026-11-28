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
