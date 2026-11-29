
import os
import json
import threading
from datetime import date, datetime, timedelta, timezone
import logging
import re
from contextlib import asynccontextmanager
from dataclasses import asdict
from hmac import compare_digest
from math import isfinite

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.routing import APIRoute
from pydantic import BaseModel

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

from services.loader import DATA_PATH, load_scenario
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


_ORIGINI_CORS = (
    "http://localhost:3000",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8787",
    "http://127.0.0.1:8787",
    "https://aegis.bogdan-gabriel-mogos.workers.dev",
)


def _incarca_configuratia():
    mediu = os.getenv("AEGIS_ENV", "development")
    if mediu not in {"development", "production"}:
        raise RuntimeError("AEGIS_ENV must be development or production")

    mesaj_chei = "AEGIS_TRUST_KEYS must be a JSON object with non-empty text IDs and keys"
    try:
        chei_configurate = json.loads(os.getenv("AEGIS_TRUST_KEYS", "{}"))
        if not isinstance(chei_configurate, dict):
            raise ValueError
        chei = {}
        for identificator, cheie in chei_configurate.items():
            if not identificator.strip() or not isinstance(cheie, str) or not cheie.strip():
                raise ValueError
            identificator.encode("utf-8")
            chei[identificator] = cheie.encode("utf-8")
    except (ValueError, RecursionError):
        raise RuntimeError(mesaj_chei) from None

    token = os.getenv("AEGIS_TRUST_ACCESS_TOKEN") or None
    if mediu == "production" and token is not None:
        if not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", token):
            raise RuntimeError("AEGIS_TRUST_ACCESS_TOKEN must use valid Bearer token characters")
    return mediu, chei, token


mediu_aplicatie, chei_trust, token_acces_trust = _incarca_configuratia()
trust = TrustService(chei_trust)


class RequestBodyLimitMiddleware:
    def __init__(self, app, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Masuram octetii primiti chiar daca lipseste Content-Length.
        corp = bytearray()
        while True:
            mesaj = await receive()
            if mesaj["type"] == "http.disconnect":
                return
            fragment = mesaj.get("body", b"")
            if len(corp) + len(fragment) > self.max_bytes:
                # Pastram CORS pentru raspunsul emis inaintea middleware-ului CORS.
                origine = next(
                    (valoare.decode("latin-1") for nume, valoare in scope["headers"] if nume == b"origin"),
                    None,
                )
                antete = {}
                if origine in _ORIGINI_CORS:
                    antete = {"Access-Control-Allow-Origin": origine, "Vary": "Origin"}
                raspuns = JSONResponse(
                    status_code=413, content={"detail": "Request body too large"}, headers=antete,
                )
                await raspuns(scope, receive, send)
                return
            corp.extend(fragment)
            if not mesaj.get("more_body", False):
                break

        async def primeste_corp():
            nonlocal corp
            if corp is None:
                return await receive()
            mesaj = {"type": "http.request", "body": bytes(corp), "more_body": False}
            corp = None
            return mesaj

        await self.app(scope, primeste_corp, send)


class TrustRoute(APIRoute):
    def get_route_handler(self):
        raspunde = super().get_route_handler()

        async def verifica_accesul(cerere: Request):
            if mediu_aplicatie == "production":
                antete = cerere.headers.getlist("authorization")
                parti = antete[0].split() if len(antete) == 1 else []
                if (
                    token_acces_trust is None
                    or len(parti) != 2
                    or parti[0].lower() != "bearer"
                    or not compare_digest(parti[1].encode("utf-8"), token_acces_trust.encode("utf-8"))
                ):
                    raise HTTPException(
                        status_code=401,
                        detail="Unauthorized",
                        headers={"WWW-Authenticate": "Bearer"},
                    )
            return await raspunde(cerere)

        return verifica_accesul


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
    allow_origins=_ORIGINI_CORS,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"]
)
app.add_middleware(RequestBodyLimitMiddleware, max_bytes=16384)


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

router_trust = APIRouter(route_class=TrustRoute)


# Verificam mesajele de telemetrie
@router_trust.post("/api/trust/telemetry")
def receive_telemetry(telemetrie: Telemetry):

    rezultat = trust.verify_telemetry(telemetrie)

    return rezultat


# Returnam ultima stare verificata
@router_trust.get("/api/trust/state/{tower_id}")
def get_verified_state(tower_id: str):

    stare = trust.get_last_verified_state(tower_id)

    if stare is None:
        raise HTTPException(
            status_code=404,
            detail="No verified state available"
        )

    return stare

# Returnam jurnalul verificarilor de telemetrie
@router_trust.get("/api/trust/events")
def get_trust_events():

    return {"events": trust.get_events()}


app.include_router(router_trust)


# ---------------------------------------------------------------------------
# INTEL: flood forecast, wildfire model and blocked roads (served under /api/intel)
# ---------------------------------------------------------------------------

# Datele regionale disponibile pentru frontend
INTEL_REGIONS = {
    "galati": "Galați Floods — EMSR758",
    "grecia": "Storm Daniel — EMSR692"
}

INTEL_LAYERS = {
    "predicted_flood_zones",
    "flood_extent",
    "telecom_impact_zones",
    "power_grid_scored",
    "cascade_links",
    "cell_points",
    "physical_masts",
    "forecast_flood_zones",
    "fire_zones",
    "fire_perimeter",
    "flood_cut_roads",
    "fire_cut_roads"
}


# Validam regiunea inainte de a construi calea catre director
def get_region_path(region: str):

    if region not in INTEL_REGIONS:
        raise HTTPException(status_code=404, detail="Unknown region")

    return DATA_PATH / "regions" / region


@app.get("/api/intel/regions")
def intel_list_regions():

    return {
        "regions": [
            {"id": region, "name": nume}
            for region, nume in INTEL_REGIONS.items()
        ]
    }


# Citim metadatele modelului si rezultatele validarii
@app.get("/api/intel/regions/{region}/manifest")
def intel_region_manifest(region: str):

    cale = get_region_path(region)
    rezultat = {"region": region}

    for cheie, nume_fisier in (
        ("manifest", "intel_manifest.json"),
        ("weights", "weights_v4.json"),
        ("metrics", "metrics.json")
    ):
        with open(cale / nume_fisier, "r", encoding="utf-8") as fisier:
            rezultat[cheie] = json.load(fisier)

    return rezultat


# Servim fisierul GeoJSON direct dupa validarea stratului
@app.get("/api/intel/regions/{region}/layers/{layer}")
def intel_region_layer(region: str, layer: str):

    cale = get_region_path(region)

    if layer not in INTEL_LAYERS:
        raise HTTPException(status_code=404, detail="Unknown layer")

    fisier = cale / f"{layer}.geojson"

    # Stratul de prognoza exista doar dupa rularea forecast.py
    if not fisier.exists():
        raise HTTPException(status_code=404, detail="Layer not available")

    return FileResponse(fisier, media_type="application/geo+json")


# Rezumatul prognozei pentru ziua urmatoare (generat de aegis-model/forecast.py)
@app.get("/api/intel/regions/{region}/forecast")
def get_region_forecast(region: str):

    fisier = get_region_path(region) / "forecast.json"

    if not fisier.exists():
        raise HTTPException(status_code=404, detail="No forecast available")

    with open(fisier, "r", encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# Rulam modelul de inundatii (v4) direct din site
# ---------------------------------------------------------------------------

# Zilele de referinta din antrenare: ziua inundatiei si ziua uscata
FORECAST_EVENTS = {
    "galati": {"flood": "2024-09-14", "dry": "2024-08-10"},
    "grecia": {"flood": "2023-09-07", "dry": "2023-08-10"}
}

_model = None
_model_lock = threading.Lock()


class ForecastRun(BaseModel):
    date: str | None = None
    regime: bool = True


# Incarcam modelul o singura data, la prima cerere
def get_flood_model():

    global _model

    if _model is None:
        from services import forecast
        _model = forecast.FloodEnsemble()

    return _model


# In ziua inundatiei comparam prognoza cu harta Copernicus a inundatiei reale
def score_against_observed(region, target, points):

    if target.isoformat() != FORECAST_EVENTS[region]["flood"]:
        return None

    import numpy as np
    import pandas as pd
    from sklearn.metrics import roc_auc_score
    from services import forecast

    probe = pd.read_parquet(forecast.REGIONS[region]["samples"])
    etichete = probe[~probe["is_dry_baseline"]][["lon", "lat", "flooded_observed"]]
    comb = points[["lon", "lat", "forecast_prob"]].merge(etichete, on=["lon", "lat"])
    y = comb["flooded_observed"].astype(int).values
    p = comb["forecast_prob"].values

    if len(np.unique(y)) < 2:
        return None

    alerta = p >= 0.5

    return {
        "points": int(len(y)),
        "auc": round(float(roc_auc_score(y, p)), 4),
        "flooded_mean_prob": round(float(p[y == 1].mean()), 4),
        "dry_mean_prob": round(float(p[y == 0].mean()), 4),
        "recall_at_50": round(float(alerta[y == 1].mean()), 4),
        "false_alarm_at_50": round(float(alerta[y == 0].mean()), 4)
    }


@app.get("/api/intel/forecast/info")
def get_forecast_info():

    azi = datetime.now(timezone.utc).date()

    return {
        "today": azi.isoformat(),
        "tomorrow": (azi + timedelta(days=1)).isoformat(),
        "max_date": (azi + timedelta(days=9)).isoformat(),
        "events": FORECAST_EVENTS
    }


@app.post("/api/intel/regions/{region}/forecast/run")
def run_region_forecast(region: str, cerere: ForecastRun):

    get_region_path(region)
    from services import forecast

    azi = datetime.now(timezone.utc).date()

    try:
        tinta = date.fromisoformat(cerere.date) if cerere.date else azi + timedelta(days=1)
    except ValueError:
        raise HTTPException(status_code=422, detail="Date must be YYYY-MM-DD")

    if tinta > azi + timedelta(days=9):
        raise HTTPException(status_code=422, detail="Forecast weather only reaches 9 days ahead")

    with _model_lock:
        try:
            rezumat, hexuri, puncte = forecast.compute_region(
                region, forecast.REGIONS[region], tinta, azi, get_flood_model(), cerere.regime
            )
        except Exception as eroare:
            raise HTTPException(status_code=502, detail=f"Forecast failed: {eroare}")

        rezumat["validation"] = score_against_observed(region, tinta, puncte)
        forecast.write_region(DATA_PATH / "regions", rezumat, hexuri)

    return {"summary": rezumat, "zones": json.loads(hexuri.to_json())}


# ---------------------------------------------------------------------------
# Rulam modelul de incendii (Sen2Fire U-Net) direct din site
# ---------------------------------------------------------------------------

_fire_model = None
_fire_lock = threading.Lock()
_fire_jobs = {}


class FireRun(BaseModel):
    aoi: str | None = None


def get_fire_region(region: str):

    get_region_path(region)
    from services import fire

    if region not in fire.REGIONS:
        raise HTTPException(status_code=404, detail="No wildfire model configured for this region")

    return fire.REGIONS[region]


@app.get("/api/intel/fire/info")
def get_fire_info():

    from services import fire

    return {
        "model_available": fire.WEIGHTS.exists(),
        "regions": {
            region: {
                "event_name": cfg["event_name"],
                "scenes": cfg["scenes"],
                "default_aoi": cfg["default_aoi"],
                "aois": [{"id": code, "name": name, "bbox": list(bbox)}
                         for code, (name, bbox) in cfg["aois"].items()]
            }
            for region, cfg in fire.REGIONS.items()
        }
    }


# Rezumatul ultimei rulari a modelului de incendii
@app.get("/api/intel/regions/{region}/fire")
def get_region_fire(region: str):

    fisier = get_region_path(region) / "fire.json"

    if not fisier.exists():
        raise HTTPException(status_code=404, detail="No wildfire prediction available")

    with open(fisier, "r", encoding="utf-8") as f:
        return json.load(f)


# Expunerea antenelor, celulelor si liniilor electrice la incendiu
@app.get("/api/intel/regions/{region}/fire/exposure")
def get_region_fire_exposure(region: str):

    fisier = get_region_path(region) / "fire_exposure.json"

    if not fisier.exists():
        raise HTTPException(status_code=404, detail="No wildfire prediction available")

    with open(fisier, "r", encoding="utf-8") as f:
        return json.load(f)


# Probabilitatea de incendiu intr-un punct (lat, lon)
@app.get("/api/intel/regions/{region}/fire/score")
def score_region_fire(region: str, lat: float, lon: float):

    cale = get_region_path(region)
    get_fire_region(region)
    fisier = cale / "fire_prob.tif"

    if not fisier.exists():
        raise HTTPException(status_code=404, detail="No wildfire prediction available")

    import rasterio
    from pyproj import Transformer

    with rasterio.open(fisier) as ds:
        x, y = Transformer.from_crs("EPSG:4326", ds.crs, always_xy=True).transform(lon, lat)
        b = ds.bounds
        if not (b.left <= x <= b.right and b.bottom <= y <= b.top):
            return {"lat": lat, "lon": lon, "direct_fire_prob": None, "fire_severity_class": "Outside fire grid",
                    "fire_cut": False}
        row, col = ds.index(x, y)
        p = float(ds.read(1, window=((row, row + 1), (col, col + 1)))[0, 0])
        prag = float(ds.tags().get("threshold", 0.6))

    clasa = "Extreme" if p >= 0.75 else "Moderate" if p >= 0.5 else "Low" if p >= 0.25 else "None"

    return {"lat": lat, "lon": lon, "direct_fire_prob": round(p, 4), "fire_severity_class": clasa,
            "fire_cut": p >= prag}


def _run_fire_job(region, aoi):

    global _fire_model
    job = _fire_jobs[region]

    def progres(etapa, fractie=None, detalii=None):
        job.update(stage=etapa, fraction=fractie, detail=detalii)

    try:
        from services import fire

        with _fire_lock:
            if _fire_model is None:
                progres("model", None, "Loading the wildfire U-Net checkpoint")
                _fire_model = fire.FireModel()
            rezumat = fire.run_region(region, aoi, model=_fire_model, progress=progres)

        job.update(state="done", stage="done", fraction=1.0, summary=rezumat,
                   finished_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    except Exception as eroare:
        job.update(state="error", error=str(eroare),
                   finished_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))


# Pornim modelul in fundal: descarcarea Sentinel-2 + inferenta dureaza cateva minute
@app.post("/api/intel/regions/{region}/fire/run", status_code=202)
def run_region_fire(region: str, cerere: FireRun):

    cfg = get_fire_region(region)
    aoi = cerere.aoi or cfg["default_aoi"]

    if aoi not in cfg["aois"]:
        raise HTTPException(status_code=422, detail="Unknown AOI")

    job = _fire_jobs.get(region)

    if job and job["state"] == "running":
        raise HTTPException(status_code=409, detail="A wildfire run is already in progress for this region")

    _fire_jobs[region] = {
        "region": region,
        "aoi": aoi,
        "state": "running",
        "stage": "queued",
        "fraction": None,
        "detail": "Queued",
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds")
    }

    threading.Thread(target=_run_fire_job, args=(region, aoi), daemon=True).start()

    return _fire_jobs[region]


@app.get("/api/intel/regions/{region}/fire/run")
def get_region_fire_run(region: str):

    get_fire_region(region)
    job = _fire_jobs.get(region)

    if not job:
        return {"region": region, "state": "idle"}

    return job
