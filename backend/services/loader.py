
import json
from pathlib import Path

from models import (
    Tower,
    PopulationZone,
    RepairCrew,
    CriticalService,
    Hazard
)


DATA_PATH = Path(__file__).resolve().parent.parent / "data"


def load_scenario(filename="scenario.json"):
    path = DATA_PATH / filename

    with open(path, "r", encoding="utf-8") as file:
        data = json.load(file)

    return {
        "name": data["name"],
        "source": data["source"],
        "towers": [
            Tower(**t) for t in data["towers"]
        ],
        "population_zones": [
            PopulationZone(**z)
            for z in data["population_zones"]
        ],
        "repair_crews": [
            RepairCrew(**c)
            for c in data["repair_crews"]
        ],
        "critical_services": [
            CriticalService(**s)
            for s in data["critical_services"]
        ],
        "hazards": [
            Hazard(**h) for h in data["hazards"]
        ]
    }
