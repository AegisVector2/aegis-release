from models import Tower, PopulationZone


def disconnected_population(
    towers: list[Tower],
    zones: list[PopulationZone]
) -> int:

    operational_ids = {
        tower.id
        for tower in towers
        if tower.status == "operational"
    }

    population = 0

    for zone in zones:
        connected = False

        for tower_id in zone.tower_ids:
            if tower_id in operational_ids:
                connected = True
                break

        if not connected:
            population += zone.population

    return population

def marginal_benefit(
    tower: Tower,
    towers: list[Tower],
    zones: list[PopulationZone]
) -> int:

    before = disconnected_population(towers, zones)

    simulated_towers = [
        t.model_copy() for t in towers
    ]

    for t in simulated_towers:
        if t.id == tower.id:
            t.status = "operational"
            break

    after = disconnected_population(
        simulated_towers, zones
    )

    return before - after

def repairable_towers(towers: list[Tower]) -> list[Tower]:

    result = []

    for tower in towers:
        if (
            tower.status != "operational"
            and tower.accessible
        ):
            result.append(tower)

    return result

def conventional_strategy(towers: list[Tower]) -> list[str]:

    candidates = repairable_towers(towers)

    candidates.sort(key=lambda t: t.id)

    return [t.id for t in candidates]

def optimized_strategy(
    towers: list[Tower],
    zones: list[PopulationZone]
) -> list[str]:

    simulated_towers = [
        t.model_copy() for t in towers
    ]

    repair_order = []

    while True:

        candidates = repairable_towers(simulated_towers)

        if not candidates:
            break

        best_tower = None
        best_score = -1

        for tower in candidates:

            benefit = marginal_benefit(
                tower, simulated_towers, zones
            )

            if tower.repair_time == 0:
                score = float("inf") if benefit > 0 else 0
            else:
                score = benefit / tower.repair_time

            if score > best_score:
                best_score = score
                best_tower = tower

        best_tower.status = "operational"

        repair_order.append(best_tower.id)

    return repair_order