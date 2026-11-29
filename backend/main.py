
import os
import json
import threading
from datetime import date, datetime, timedelta, timezone

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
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
    "physical_masts",
    "forecast_flood_zones",
    "fire_zones",
    "fire_perimeter",
    "flood_cut_roads",
    "fire_cut_roads"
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

    fisier = cale / f"{layer}.geojson"

    # Stratul de prognoza exista doar dupa rularea forecast.py
    if not fisier.exists():
        raise HTTPException(status_code=404, detail="Layer not available")

    return FileResponse(fisier, media_type="application/geo+json")


# Rezumatul prognozei pentru ziua urmatoare (generat de aegis-model/forecast.py)
@app.get("/api/regions/{region}/forecast")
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


@app.get("/api/forecast/info")
def get_forecast_info():

    azi = datetime.now(timezone.utc).date()

    return {
        "today": azi.isoformat(),
        "tomorrow": (azi + timedelta(days=1)).isoformat(),
        "max_date": (azi + timedelta(days=9)).isoformat(),
        "events": FORECAST_EVENTS
    }


@app.post("/api/regions/{region}/forecast/run")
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


@app.get("/api/fire/info")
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
@app.get("/api/regions/{region}/fire")
def get_region_fire(region: str):

    fisier = get_region_path(region) / "fire.json"

    if not fisier.exists():
        raise HTTPException(status_code=404, detail="No wildfire prediction available")

    with open(fisier, "r", encoding="utf-8") as f:
        return json.load(f)


# Expunerea antenelor, celulelor si liniilor electrice la incendiu
@app.get("/api/regions/{region}/fire/exposure")
def get_region_fire_exposure(region: str):

    fisier = get_region_path(region) / "fire_exposure.json"

    if not fisier.exists():
        raise HTTPException(status_code=404, detail="No wildfire prediction available")

    with open(fisier, "r", encoding="utf-8") as f:
        return json.load(f)


# Probabilitatea de incendiu intr-un punct (lat, lon)
@app.get("/api/regions/{region}/fire/score")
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
@app.post("/api/regions/{region}/fire/run", status_code=202)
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


@app.get("/api/regions/{region}/fire/run")
def get_region_fire_run(region: str):

    get_fire_region(region)
    job = _fire_jobs.get(region)

    if not job:
        return {"region": region, "state": "idle"}

    return job
