
from models import Tower, PopulationZone, CriticalService


# Determinam identificatorii antenelor operationale
def operational_tower_ids(
    antene: list[Tower]
) -> set[str]:

    id_uri = set()

    for antena in antene:
        if antena.status == "operational":
            id_uri.add(antena.id)

    return id_uri


# Verificam daca o zona are conectivitate
def is_connected(
    zona: PopulationZone,
    id_uri_operationale: set[str]
) -> bool:

    for id_antena in zona.tower_ids:
        if id_antena in id_uri_operationale:
            return True

    return False


# Calculam populatia fara conectivitate
def disconnected_population(
    antene: list[Tower],
    zone: list[PopulationZone]
) -> int:

    id_uri_operationale = operational_tower_ids(antene)

    populatie_deconectata = 0

    for zona in zone:
        if not is_connected(zona, id_uri_operationale):
            populatie_deconectata += zona.population

    return populatie_deconectata


# Calculam beneficiul repararii unei antene
def marginal_benefit(
    antena: Tower,
    antene: list[Tower],
    zone: list[PopulationZone]
) -> int:

    id_uri_operationale = operational_tower_ids(antene)

    beneficiu = 0

    for zona in zone:

        # Verificam daca antena acopera zona
        if antena.id in zona.tower_ids:

            # Verificam daca zona este deconectata
            if not is_connected(zona, id_uri_operationale):
                beneficiu += zona.population

    return beneficiu


# Calculam beneficiul pentru serviciile esentiale
def critical_service_benefit(
    antena: Tower,
    antene: list[Tower],
    zone: list[PopulationZone],
    servicii: list[CriticalService]
) -> int:

    id_uri_operationale = operational_tower_ids(antene)

    zone_reconectate = set()

    # Determinam zonele care ar fi reconectate
    for zona in zone:
        if antena.id in zona.tower_ids:
            if not is_connected(zona, id_uri_operationale):
                zone_reconectate.add(zona.id)

    beneficiu = 0

    # Adunam prioritatile serviciilor reconectate
    for serviciu in servicii:
        if serviciu.zone_id in zone_reconectate:
            beneficiu += serviciu.priority

    return beneficiu


# Selectam antenele care pot fi reparate
def repairable_towers(
    antene: list[Tower]
) -> list[Tower]:

    antene_reparabile = []

    for antena in antene:
        if (
            antena.status != "operational"
            and antena.accessible
        ):
            antene_reparabile.append(antena)

    return antene_reparabile


# Calculam scorul unei interventii
def recovery_score(
    beneficiu: float,
    durata: float
) -> float:

    if durata == 0:
        if beneficiu > 0:
            return float("inf")

        return 0

    return beneficiu / durata


# Strategia conventionala de recuperare
def conventional_strategy(
    antene: list[Tower]
) -> list[str]:

    antene_reparabile = repairable_towers(antene)

    antene_reparabile.sort(
        key=lambda antena: antena.id
    )

    return [
        antena.id for antena in antene_reparabile
    ]


# Strategia de recuperare bazata pe algoritmul greedy
def optimized_strategy(
    antene: list[Tower],
    zone: list[PopulationZone]
) -> list[str]:

    return priority_strategy(
        antene, zone, [], 0
    )


# Strategia de recuperare cu servicii esentiale
def priority_strategy(
    antene: list[Tower],
    zone: list[PopulationZone],
    servicii: list[CriticalService],
    pondere_servicii: float = 500
) -> list[str]:

    if pondere_servicii < 0:
        raise ValueError("Invalid service weight")

    antene_simulate = [
        antena.model_copy() for antena in antene
    ]

    ordine_reparatii = []

    while True:

        antene_reparabile = repairable_towers(
            antene_simulate
        )

        if not antene_reparabile:
            break

        # Asiguram o ordine determinista
        antene_reparabile.sort(
            key=lambda antena: antena.id
        )

        antena_selectata = None
        scor_maxim = -1

        for antena in antene_reparabile:

            beneficiu_populatie = marginal_benefit(
                antena, antene_simulate, zone
            )

            beneficiu_servicii = critical_service_benefit(
                antena, antene_simulate, zone, servicii
            )

            beneficiu_total = (
                beneficiu_populatie
                + pondere_servicii * beneficiu_servicii
            )

            scor = recovery_score(
                beneficiu_total, antena.repair_time
            )

            if scor > scor_maxim:
                scor_maxim = scor
                antena_selectata = antena

        # Simulam repararea antenei selectate
        antena_selectata.status = "operational"
        antena_selectata.status_source = "simulated"

        ordine_reparatii.append(antena_selectata.id)

    return ordine_reparatii
