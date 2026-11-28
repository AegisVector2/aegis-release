
import os
import json
import logging
from contextlib import asynccontextmanager
from dataclasses import asdict
from math import isfinite

from fastapi import FastAPI, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from models import (
    RegionalRecoveryComparison,
    RegionalRecoveryError,
    RegionalRecoveryProvenance,
    RegionalRecoveryRequest,
    RegionalRecoveryValidationError,
    RegionalWatchAsset,
    RegionalWatchInventory,
    RegionalWatchSummary,
    Telemetry,
)

from services.loader import load_scenario
from services.regions import (
    RegionalDataUnavailableError,
    RegionalDataValidationError,
    UnknownLayerError,
    UnknownRegionError,
    get_region_layer,
    get_region_manifest,
    list_region_layers,
    list_regions,
    validate_regional_data
)

from services.recover import (
    disconnected_population,
    repairable_towers
)

from services.regional_recover import evaluate_regional_scenario
from services.regional_scenario import BUILDER_VERSION, build_regional_scenario, load_regional_snapshot
from services.regional_watch import (
    InvalidWatchFilterError,
    get_regional_watch_asset,
    get_regional_watch_summary,
    list_regional_watch_assets,
)
from services.simulation import compare_strategies

from services.watch import (
    assess_network,
    watch_summary
)

from services.trust import TrustService


@asynccontextmanager
async def lifespan(aplicatie: FastAPI):
    # Oprim pornirea daca datele regionale nu trec validarea.
    validate_regional_data()
    yield


# Initializam aplicatia FastAPI
app = FastAPI(
    title="Aegis Vector API",
    description="Predict. Protect. Reconnect.",
    version="0.2.0",
    lifespan=lifespan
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


# REGIONS


@app.exception_handler(UnknownRegionError)
async def handle_unknown_region(cerere, eroare):
    return JSONResponse(status_code=404, content={"detail": "Region not found"})


@app.exception_handler(UnknownLayerError)
async def handle_unknown_layer(cerere, eroare):
    return JSONResponse(status_code=404, content={"detail": "Layer not found"})


@app.exception_handler(RegionalDataUnavailableError)
async def handle_regional_unavailability(cerere, eroare):
    return JSONResponse(status_code=503, content={"detail": "Regional data unavailable"})


@app.exception_handler(RegionalDataValidationError)
async def handle_regional_validation_error(cerere, eroare):
    return JSONResponse(status_code=500, content={"detail": "Regional data invalid"})


@app.get("/api/regions")
def get_regions():
    return list_regions()


@app.get("/api/regions/{region}/manifest")
def get_manifest(region: str):
    return get_region_manifest(region)


@app.get("/api/regions/{region}/layers")
def get_layers(region: str):
    return list_region_layers(region)


@app.get(
    "/api/regions/{region}/layers/{layer}",
    response_class=Response,
    responses={200: {"content": {"application/geo+json": {}}}}
)
def get_layer(region: str, layer: str):
    return Response(
        content=get_region_layer(region, layer),
        media_type="application/geo+json"
    )


# REGIONAL WATCH


@app.get("/api/regions/{region}/watch/summary", response_model=RegionalWatchSummary)
def get_watch_region_summary(region: str):
    return get_regional_watch_summary(region)


@app.get(
    "/api/regions/{region}/watch/assets",
    response_model=RegionalWatchInventory,
    response_model_exclude_unset=True,
)
def get_watch_region_assets(region: str, asset_type: str | None = None, risk_tier: str | None = None):
    try:
        return list_regional_watch_assets(region, asset_type, risk_tier)
    except InvalidWatchFilterError as eroare:
        raise HTTPException(status_code=422, detail=str(eroare)) from eroare


@app.get(
    "/api/regions/{region}/watch/assets/{asset_id}",
    response_model=RegionalWatchAsset,
    response_model_exclude_unset=True,
)
def get_watch_region_asset(region: str, asset_id: str):
    activ = get_regional_watch_asset(region, asset_id)
    if activ is None:
        raise HTTPException(status_code=404, detail="Asset not found")
    return activ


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


@app.exception_handler(RequestValidationError)
async def handle_request_validation(cerere, eroare):
    if cerere.scope.get("endpoint") is compare_region_recovery:
        # JSON nu poate reda valorile nefinite primite in campul input.
        detalii = jsonable_encoder(
            eroare.errors(),
            custom_encoder={float: lambda valoare: valoare if isfinite(valoare) else str(valoare)},
        )
        return JSONResponse(status_code=422, content={"detail": detalii})
    return await request_validation_exception_handler(cerere, eroare)


@app.post(
    "/api/regions/{region}/recover/compare",
    response_model=RegionalRecoveryComparison,
    responses={
        404: {"model": RegionalRecoveryError, "description": "Unknown region"},
        422: {"model": RegionalRecoveryValidationError, "description": "Invalid request or insufficient horizon"},
        500: {"model": RegionalRecoveryError, "description": "Invalid regional data or internal error"},
        503: {"model": RegionalRecoveryError, "description": "Regional artifact unavailable"},
    },
)
def compare_region_recovery(region: str, cerere: RegionalRecoveryRequest) -> RegionalRecoveryComparison:
    """Compare three repair strategies on one synthetic regional scenario."""
    try:
        try:
            instantaneu = load_regional_snapshot(region)
            scenariu = build_regional_scenario(instantaneu, cerere.profile, cerere.seed)
            manifest = get_region_manifest(region)
            provenienta = RegionalRecoveryProvenance.model_validate({
                "synthetic_simulation": True,
                "coordinates": "regional_exports",
                "risk_signals": "ml",
                "nodes": "simulated_logical_network",
                "population": "synthetic",
                "coverage": "synthetic",
                "failures": "synthetic",
                "repair_durations": "synthetic",
                "effective_access_constraints": "synthetic",
                "crew_model": "single_sequential_crew",
                "travel": "not_modeled",
                "critical_services": "not_included",
                "builder_version": BUILDER_VERSION,
                "input_fingerprint": scenariu.input_fingerprint,
                "manifest_href": f"/api/regions/{region}/manifest",
                "source_archive": instantaneu.source_archive,
                "source_manifest": instantaneu.source_manifest,
                "event_date": instantaneu.event_date,
                "availability": manifest["availability"],
            }, strict=True)
        except (UnknownRegionError, RegionalDataUnavailableError, RegionalDataValidationError):
            raise
        except (KeyError, TypeError, ValueError) as eroare:
            raise RegionalDataValidationError(region) from eroare

        try:
            rezultat = evaluate_regional_scenario(scenariu, instantaneu, cerere.simulation_horizon)
        except ValueError as eroare:
            if str(eroare) == "Invalid simulation horizon":
                raise HTTPException(status_code=422, detail="Insufficient simulation horizon") from eroare
            raise

        defecte = sum(nod.failed for nod in scenariu.nodes)
        inaccesibile = sum(nod.failed and not nod.accessible for nod in scenariu.nodes)
        return RegionalRecoveryComparison(
            **rezultat,
            schema_version=1,
            parameters=asdict(scenariu.parameters),
            initial_statistics={
                "total_nodes": len(scenariu.nodes),
                "operational_nodes": len(scenariu.nodes) - defecte,
                "failed_nodes": defecte,
                "inaccessible_nodes": inaccesibile,
                "repairable_nodes": defecte - inaccesibile,
                "covered_zones": len(scenariu.zones),
                "initial_disconnected": rezultat["strategies"]["conventional"]["initial_disconnected"],
                "critical_services": len(scenariu.services),
            },
            provenance=provenienta,
            limitations=[
                "Logical cells have no physical mast mapping or modeled RF propagation, capacity, or backhaul.",
                "One sequential crew models no travel, failed attempts, or changing access.",
                "The regional preset includes no critical services.",
                "Watch rank correlation is experimental. Results do not demonstrate real-world strategy superiority.",
                "Synthetic simulation availability is independent of operational data availability.",
            ],
        )
    except (UnknownRegionError, RegionalDataUnavailableError, RegionalDataValidationError, HTTPException):
        raise
    except Exception as eroare:
        logging.getLogger(__name__).exception("Eroare interna Regional Recover")
        raise HTTPException(status_code=500, detail="Internal recovery error") from eroare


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
