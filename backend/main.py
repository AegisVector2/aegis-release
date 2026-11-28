from fastapi import FastAPI

from services.loader import load_scenario

from services.recover import (
    disconnected_population,
    repairable_towers
)

from services.simulation import compare_strategies


app = FastAPI(
    title="Aegis Vector API",
    description="Telecommunication Network Resilience",
    version="0.1.0"
)


# Informatii despre proiect
@app.get("/")
def root():
    return {
        "project": "Aegis Vector",
        "status": "online"
    }


# Verificarea functionarii serverului
@app.get("/api/health")
def health():
    return {
        "status": "healthy"
    }


# Returnam datele scenariului
@app.get("/api/scenario")
def get_scenario():

    scenariu = load_scenario()

    return scenariu


# Determinam starea initiala a retelei
@app.get("/api/recover/status")
def get_network_status():

    scenariu = load_scenario()

    antene = scenariu["towers"]
    zone = scenariu["population_zones"]

    populatie_totala = sum(
        zona.population for zona in zone
    )

    populatie_deconectata = disconnected_population(
        antene, zone
    )

    numar_antene_operationale = 0

    for antena in antene:
        if antena.status == "operational":
            numar_antene_operationale += 1

    return {
        "source": scenariu["source"],
        "total_towers": len(antene),
        "operational_towers": numar_antene_operationale,
        "non_operational_towers": (
            len(antene) - numar_antene_operationale
        ),
        "repairable_towers": len(repairable_towers(antene)),
        "total_population": populatie_totala,
        "disconnected_population": populatie_deconectata,
        "connected_population": (
            populatie_totala - populatie_deconectata
        )
    }


# Comparam strategiile de recuperare
@app.get("/api/recover/compare")
def get_recovery_comparison():

    scenariu = load_scenario()

    rezultat = compare_strategies(
        scenariu["towers"],
        scenariu["population_zones"]
    )

    return {
        "scenario": scenariu["name"],
        "source": scenariu["source"],
        **rezultat
    }
