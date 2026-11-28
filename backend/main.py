
import os
import json

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from models import Telemetry

from services.loader import DATA_PATH, load_scenario

from services.recover import (
    disconnected_population,
    repairable_towers
)

from services.simulation import compare_strategies

from services.watch import (
    assess_network,
    watch_summary
)

from services.trust import TrustService


# Initializam aplicatia FastAPI
app = FastAPI(
    title="Aegis Vector API",
    description="Predict. Protect. Reconnect.",
    version="0.2.0"
)


# Permitem comunicarea cu Frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8787",
        "http://127.0.0.1:8787",
        "https://aegis.bogdan-gabriel-mogos.workers.dev"
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"]
)


# Incarcam cheile Trust din variabilele de mediu
chei_configurate = json.loads(
    os.getenv("AEGIS_TRUST_KEYS", "{}")
)

chei = {}

for id_antena, cheie in chei_configurate.items():
    chei[id_antena] = cheie.encode("utf-8")


# Initializam serviciul Trust
trust = TrustService(chei)


# Informatii despre proiect
@app.get("/")
def root():

    return {
        "project": "Aegis Vector",
        "status": "online",
        "version": "0.2.0"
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


# WATCH


# Evaluam riscul pentru fiecare antena
@app.get("/api/watch/towers")
def get_tower_risks():

    scenariu = load_scenario()

    evaluari = assess_network(
        scenariu["towers"],
        scenariu["hazards"],
        scenariu["tower_risks"]
    )

    return {
        "scenario": scenariu["name"],
        "source": scenariu["source"],
        "towers": evaluari
    }


# Generam rezumatul riscurilor
@app.get("/api/watch/summary")
def get_watch_summary():

    scenariu = load_scenario()

    evaluari = assess_network(
        scenariu["towers"],
        scenariu["hazards"],
        scenariu["tower_risks"]
    )

    rezumat = watch_summary(evaluari)

    return {
        "scenario": scenariu["name"],
        "source": scenariu["source"],
        **rezumat
    }


# RECOVER


# Determinam starea initiala a retelei
@app.get("/api/recover/status")
def get_network_status():

    scenariu = load_scenario()

    antene = scenariu["towers"]
    zone = scenariu["population_zones"]

    populatie_totala = 0

    for zona in zone:
        populatie_totala += zona.population

    populatie_deconectata = disconnected_population(
        antene,
        zone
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
        scenariu["population_zones"],
        scenariu["critical_services"]
    )

    return {
        "scenario": scenariu["name"],
        "source": scenariu["source"],
        **rezultat
    }


# TRUST


# Verificam mesajele de telemetrie
@app.post("/api/trust/telemetry")
def receive_telemetry(telemetrie: Telemetry):

    rezultat = trust.verify_telemetry(telemetrie)

    return rezultat


# Returnam ultima stare verificata
@app.get("/api/trust/state/{tower_id}")
def get_verified_state(tower_id: str):

    stare = trust.get_last_verified_state(tower_id)

    if stare is None:
        raise HTTPException(
            status_code=404,
            detail="No verified state available"
        )

    return stare

# Returnam jurnalul verificarilor de telemetrie
@app.get("/api/trust/events")
def get_trust_events():

    return {"events": trust.get_events()}


# Datele regionale disponibile pentru frontend
REGIONS = {
    "galati": "Galați Floods — EMSR758",
    "grecia": "Storm Daniel — EMSR692"
}

REGION_LAYERS = {
    "predicted_flood_zones",
    "flood_extent",
    "telecom_impact_zones",
    "power_grid_scored",
    "cascade_links",
    "cell_points",
    "physical_masts"
}


# Validam regiunea inainte de a construi calea catre director
def get_region_path(region: str):

    if region not in REGIONS:
        raise HTTPException(status_code=404, detail="Unknown region")

    return DATA_PATH / "regions" / region


@app.get("/api/regions")
def get_regions():

    return {
        "regions": [
            {"id": region, "name": nume}
            for region, nume in REGIONS.items()
        ]
    }


# Citim metadatele modelului si rezultatele validarii
@app.get("/api/regions/{region}/manifest")
def get_region_manifest(region: str):

    cale = get_region_path(region)
    rezultat = {"region": region}

    for cheie, nume_fisier in (
        ("manifest", "manifest.json"),
        ("weights", "weights_v4.json"),
        ("metrics", "metrics.json")
    ):
        with open(cale / nume_fisier, "r", encoding="utf-8") as fisier:
            rezultat[cheie] = json.load(fisier)

    return rezultat


# Servim fisierul GeoJSON direct dupa validarea stratului
@app.get("/api/regions/{region}/layers/{layer}")
def get_region_layer(region: str, layer: str):

    cale = get_region_path(region)

    if layer not in REGION_LAYERS:
        raise HTTPException(status_code=404, detail="Unknown layer")

    return FileResponse(cale / f"{layer}.geojson", media_type="application/geo+json")
