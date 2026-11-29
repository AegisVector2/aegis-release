from math import fsum, isclose

from models import Tower, PopulationZone, CriticalService

from services.recover import (
    disconnected_population,
    operational_tower_ids,
    is_connected,
    conventional_strategy,
    optimized_strategy,
    priority_strategy,
    repairable_towers
)


_ORIZONT_IMPLICIT = 48.0


# Determinam serviciile esentiale deconectate
def disconnected_services(
    antene: list[Tower],
    zone: list[PopulationZone],
    servicii: list[CriticalService]
) -> list[CriticalService]:

    id_uri_operationale = operational_tower_ids(antene)

    zone_deconectate = set()

    for zona in zone:
        if not is_connected(zona, id_uri_operationale):
            zone_deconectate.add(zona.id)

    servicii_deconectate = []

    for serviciu in servicii:
        if serviciu.zone_id in zone_deconectate:
            servicii_deconectate.append(serviciu)

    return servicii_deconectate


# Calculam suma prioritatilor serviciilor
def service_weight(
    servicii: list[CriticalService]
) -> int:

    pondere = 0

    for serviciu in servicii:
        pondere += serviciu.priority

    return pondere


# Simulam recuperarea retelei
def simulate_recovery(
    antene: list[Tower],
    zone: list[PopulationZone],
    ordine_reparatii: list[str],
    servicii: list[CriticalService] | None = None,
    orizont: float | None = None
) -> dict:

    if servicii is None:
        servicii = []

    antene_simulate = [
        antena.model_copy() for antena in antene
    ]

    populatie_initial_deconectata = disconnected_population(
        antene_simulate, zone
    )

    populatie_deconectata = populatie_initial_deconectata

    servicii_deconectate = disconnected_services(
        antene_simulate, zone, servicii
    )

    numar_initial_servicii = len(servicii_deconectate)

    timp_scurs = 0.0
    durate_reparatii = []
    persoana_ore_pierdute = 0.0
    serviciu_ore_pierdute = 0.0
    serviciu_ore_ponderate = 0.0

    # Starea initiala a retelei
    evolutie = [
        {
            "time": 0.0,
            "tower_id": None,
            "disconnected": populatie_deconectata,
            "reconnected": 0,
            "disconnected_services": len(
                servicii_deconectate
            ),
            "reconnected_services": 0
        }
    ]

    # Parcurgem ordinea reparatiilor
    for id_antena in ordine_reparatii:

        antena_selectata = None

        # Identificam antena
        for antena in antene_simulate:
            if antena.id == id_antena:
                antena_selectata = antena
                break

        # Validam antena selectata
        if antena_selectata is None:
            raise ValueError(f"Unknown tower: {id_antena}")

        if antena_selectata.status == "operational":
            raise ValueError(
                f"Already operational: {id_antena}"
            )

        if not antena_selectata.accessible:
            raise ValueError(
                f"Inaccessible tower: {id_antena}"
            )

        durata = antena_selectata.repair_time
        durate_reparatii.append(durata)

        # Calculam impactul asupra populatiei
        persoana_ore_pierdute += (
            populatie_deconectata * durata
        )

        # Calculam impactul asupra serviciilor esentiale
        serviciu_ore_pierdute += (
            len(servicii_deconectate) * durata
        )

        serviciu_ore_ponderate += (
            service_weight(servicii_deconectate) * durata
        )

        timp_scurs += durata

        # Finalizam reparatia
        antena_selectata.status = "operational"
        antena_selectata.status_source = "simulated"

        # Recalculam populatia deconectata
        populatie_ramasa = disconnected_population(
            antene_simulate, zone
        )

        populatie_reconectata = (
            populatie_deconectata - populatie_ramasa
        )

        populatie_deconectata = populatie_ramasa

        # Recalculam serviciile deconectate
        servicii_ramase = disconnected_services(
            antene_simulate, zone, servicii
        )

        numar_servicii_reconectate = (
            len(servicii_deconectate)
            - len(servicii_ramase)
        )

        servicii_deconectate = servicii_ramase

        # Salvam rezultatele intermediare
        evolutie.append({
            "time": timp_scurs,
            "tower_id": id_antena,
            "disconnected": populatie_deconectata,
            "reconnected": populatie_reconectata,
            "disconnected_services": len(
                servicii_deconectate
            ),
            "reconnected_services": (
                numar_servicii_reconectate
            )
        })

    # Stabilim orizontul simularii
    timp_total_reparatii = fsum(durate_reparatii)

    if orizont is None:
        orizont = max(_ORIZONT_IMPLICIT, timp_total_reparatii)

    if orizont < timp_total_reparatii:
        if not isclose(orizont, timp_total_reparatii, rel_tol=1e-12):
            raise ValueError("Invalid simulation horizon")

        timp_total_reparatii = orizont

    # Aliniem finalul reparatiilor cu suma precisa a duratelor
    if durate_reparatii:
        for punct in evolutie:
            punct["time"] = min(punct["time"], timp_total_reparatii)
        evolutie[-1]["time"] = timp_total_reparatii

    # Calculam pierderile dupa ultima reparatie
    timp_ramas = orizont - timp_total_reparatii

    if timp_ramas > 0:

        persoana_ore_pierdute += (
            populatie_deconectata * timp_ramas
        )

        serviciu_ore_pierdute += (
            len(servicii_deconectate) * timp_ramas
        )

        serviciu_ore_ponderate += (
            service_weight(servicii_deconectate)
            * timp_ramas
        )

        evolutie.append({
            "time": orizont,
            "tower_id": None,
            "disconnected": populatie_deconectata,
            "reconnected": 0,
            "disconnected_services": len(
                servicii_deconectate
            ),
            "reconnected_services": 0
        })

    return {
        "repair_order": ordine_reparatii,
        "initial_disconnected": (
            populatie_initial_deconectata
        ),
        "final_disconnected": populatie_deconectata,
        "total_reconnected": (
            populatie_initial_deconectata
            - populatie_deconectata
        ),
        "initial_disconnected_services": (
            numar_initial_servicii
        ),
        "final_disconnected_services": len(
            servicii_deconectate
        ),
        "total_reconnected_services": (
            numar_initial_servicii
            - len(servicii_deconectate)
        ),
        "total_repair_time": timp_total_reparatii,
        "simulation_horizon": orizont,
        "person_hours_lost": persoana_ore_pierdute,
        "service_hours_lost": serviciu_ore_pierdute,
        "weighted_service_hours_lost": (
            serviciu_ore_ponderate
        ),
        "timeline": evolutie
    }


# Calculam imbunatatirea procentuala
def improvement_percent(
    valoare_initiala: float,
    valoare_noua: float
) -> float | None:

    if valoare_initiala == 0:
        return None

    procent = (
        (valoare_initiala - valoare_noua)
        / valoare_initiala * 100
    )

    return round(procent, 2)


# Comparam strategiile de recuperare
def compare_strategies(
    antene: list[Tower],
    zone: list[PopulationZone],
    servicii: list[CriticalService] | None = None,
    pondere_servicii: float = 500,
    orizont: float | None = None
) -> dict:

    if servicii is None:
        servicii = []

    # Determinam ordinea reparatiilor
    ordine_conventionala = conventional_strategy(antene)

    ordine_optimizata = optimized_strategy(
        antene, zone
    )

    ordine_prioritara = priority_strategy(
        antene, zone, servicii, pondere_servicii
    )

    # Stabilim un orizont comun pentru toate strategiile
    if orizont is None:

        durate_reparatii = []

        for antena in repairable_towers(antene):
            durate_reparatii.append(antena.repair_time)

        orizont = max(_ORIZONT_IMPLICIT, fsum(durate_reparatii))

    # Simulam cele trei strategii
    rezultat_conventional = simulate_recovery(
        antene, zone, ordine_conventionala,
        servicii, orizont
    )

    rezultat_optimizat = simulate_recovery(
        antene, zone, ordine_optimizata,
        servicii, orizont
    )

    rezultat_prioritar = simulate_recovery(
        antene, zone, ordine_prioritara,
        servicii, orizont
    )

    # Extragem pierderile de conectivitate
    pierdere_conventionala = (
        rezultat_conventional["person_hours_lost"]
    )

    pierdere_optimizata = (
        rezultat_optimizat["person_hours_lost"]
    )

    pierdere_prioritara = (
        rezultat_prioritar["person_hours_lost"]
    )

    # Calculam imbunatatirile
    return {
        "conventional": rezultat_conventional,
        "optimized": rezultat_optimizat,
        "priority": rezultat_prioritar,

        "person_hours_saved": (
            pierdere_conventionala
            - pierdere_optimizata
        ),

        "improvement_percent": improvement_percent(
            pierdere_conventionala,
            pierdere_optimizata
        ),

        "priority_person_hours_saved": (
            pierdere_conventionala
            - pierdere_prioritara
        ),

        "priority_improvement_percent": improvement_percent(
            pierdere_conventionala,
            pierdere_prioritara
        ),

        "priority_service_hours_saved": (
            rezultat_conventional["service_hours_lost"]
            - rezultat_prioritar["service_hours_lost"]
        ),

        "priority_weighted_service_hours_saved": (
            rezultat_conventional[
                "weighted_service_hours_lost"
            ]
            - rezultat_prioritar[
                "weighted_service_hours_lost"
            ]
        ),

        "service_weight": pondere_servicii,
        "simulation_horizon": orizont
    }
