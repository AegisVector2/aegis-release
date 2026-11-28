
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


# Zona de populatie
class PopulationZone(BaseModel):
    id: str
    name: str
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    population: int = Field(ge=0)
    tower_ids: list[str] = Field(default_factory=list)


# Echipa de interventie
class RepairCrew(BaseModel):
    id: str
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    available: bool = True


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


# Mesaj de telemetrie
class Telemetry(BaseModel):
    tower_id: str
    status: Literal["operational", "damaged", "offline"]
    timestamp: int
    nonce: str
    signature: str
