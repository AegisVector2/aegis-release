"""
Aegis Vector - next-day flood forecast.

Runs the trained v4 flood ensemble (3x LightGBM + 3x XGBoost + Adam-GD linear,
meta-stacked and Platt/isotonic calibrated) on a weather forecast for a target
date (default: tomorrow), and writes the result where the backend serves it.

Pipeline, per flood AOI:
  1. Static terrain: the 8 terrain features already computed at the AOI's
     sample points (datas/data/<region>/processed/flood_susceptibility_samples.parquet).
  2. Weather for the target date T from Open-Meteo, computed exactly like the
     training features (verified against the raw ERA5/GloFAS files):
       era5_precip_7d_mm         sum of daily precipitation, T-6..T
       era5_water_balance_7d_mm  precip_7d - sum of daily ET0, T-6..T
       era5_soil_moisture_*      mean of hourly soil moisture, T-2..T
       glofas_anomaly_ratio      max discharge T..T+6 / median of the ~2-month window
     Future dates use the ECMWF IFS forecast; past dates use the ERA5 archive,
     so a historical event can be replayed to check the pipeline.
  3. Domain matching (same as training): terrain is Rank-Gauss'd against the
     AOI's own samples; weather is placed on the AOI's dry-baseline (-1) to
     flood-event (+1) scale learned from the training rows.
     Weather regime (default): in training every AOI has exactly one dry day and
     one flood day, so the 5 weather features were always all -1 or all +1
     together. The model never saw them disagree, and one out-of-range input
     (e.g. naturally wet November soil) can flip it on its own. So each matched
     weather value is clipped to [-1, +1] and their mean is fed to all of them,
     staying on the only direction the model was trained on.
     --per-feature-weather disables this.
  4. Ensemble prediction -> hex grid -> GeoJSON + summary JSON.

Backend copy: used by POST /api/regions/{region}/forecast/run, and also runnable:
  .venv/bin/python -m services.forecast                     # tomorrow, all regions
  .venv/bin/python -m services.forecast --date 2024-09-14 --region galati
Model weights and terrain samples live in data/model/ (copied from aegis-model).
"""
import argparse
import json
import math
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import geopandas as gpd
import joblib
import numpy as np
import pandas as pd
from scipy.special import expit, logit
from scipy.stats import norm
from shapely.geometry import Point, Polygon

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
WEIGHTS = DATA_DIR / "model"
SAMPLES = DATA_DIR / "model" / "samples"
DEFAULT_OUT = DATA_DIR / "regions"

TERRAIN_COLS = [
    "elevation_m", "slope_deg", "tpi_500m", "tpi_2km",
    "local_relief_1km", "dist_to_waterway_m", "dist_to_river_m", "hand_approx_m",
]
WEATHER_COLS = [
    "era5_soil_moisture_0_7cm", "era5_soil_moisture_7_28cm",
    "era5_precip_7d_mm", "era5_water_balance_7d_mm", "glofas_anomaly_ratio",
]
LOG_COLS = {"era5_precip_7d_mm", "era5_water_balance_7d_mm", "glofas_anomaly_ratio"}

# Galați's training weather came from fixed points (raw/*_open_meteo/pechea_galati_2024.json);
# other AOIs use the centroid of their sample points.
REGIONS = {
    "galati": {
        "samples": SAMPLES / "galati.parquet",
        "aois": {"EMSR758_AOI03": {"weather": (45.65905, 27.77953), "river": (45.625, 27.77501)}},
    },
    "grecia": {
        "samples": SAMPLES / "grecia.parquet",
        "aois": {f"EMSR692_AOI0{i}": {} for i in (2, 3, 4, 5)},
    },
}

HEX_RADIUS_M = 400.0
# Absolute tiers on the calibrated probability (a calm day should show no zones).
TIERS = [(0.75, "Critical"), (0.50, "High"), (0.25, "Medium"), (0.0, "Low")]


# --------------------------------------------------------------------------- weather
def get_json(url, params):
    full = f"{url}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(full, timeout=60) as res:
        return json.load(res)


def fetch_weather(lat, lon, target: date, today: date):
    start = target - timedelta(days=8)
    params = {
        "latitude": lat, "longitude": lon, "timezone": "GMT",
        "start_date": start.isoformat(), "end_date": target.isoformat(),
        "daily": "precipitation_sum,et0_fao_evapotranspiration",
        "hourly": "soil_moisture_0_to_7cm,soil_moisture_7_to_28cm",
    }
    if target < today - timedelta(days=6):
        source = "ERA5 reanalysis (Open-Meteo archive)"
        js = get_json("https://archive-api.open-meteo.com/v1/archive", params)
    else:
        source = "ECMWF IFS 0.25° forecast (Open-Meteo)"
        js = get_json("https://api.open-meteo.com/v1/forecast", {**params, "models": "ecmwf_ifs025"})

    daily = pd.DataFrame(js["daily"]).set_index("time")
    hourly = pd.DataFrame(js["hourly"])
    hourly["date"] = hourly["time"].str[:10]
    soil = hourly.groupby("date")[["soil_moisture_0_to_7cm", "soil_moisture_7_to_28cm"]].mean()

    t = target.isoformat()
    week = daily.loc[(target - timedelta(days=6)).isoformat():t]
    soil3 = soil.loc[(target - timedelta(days=2)).isoformat():t]
    if len(week) < 7 or week.isna().any().any() or soil3.isna().any().any():
        raise RuntimeError(f"Incomplete weather data for {t} at {lat},{lon}")

    precip = float(week["precipitation_sum"].sum())
    et0 = float(week["et0_fao_evapotranspiration"].sum())
    return source, {
        "era5_precip_7d_mm": precip,
        "era5_et0_7d_mm": et0,
        "era5_water_balance_7d_mm": precip - et0,
        "era5_soil_moisture_0_7cm": float(soil3["soil_moisture_0_to_7cm"].mean()),
        "era5_soil_moisture_7_28cm": float(soil3["soil_moisture_7_to_28cm"].mean()),
        "precip_target_day_mm": float(daily.loc[t, "precipitation_sum"]),
    }


def fetch_river(lat, lon, target: date):
    js = get_json("https://flood-api.open-meteo.com/v1/flood", {
        "latitude": lat, "longitude": lon, "daily": "river_discharge",
        "start_date": (target - timedelta(days=54)).isoformat(),
        "end_date": (target + timedelta(days=6)).isoformat(),
    })
    q = pd.Series(js["daily"]["river_discharge"], index=js["daily"]["time"], dtype=float).dropna()
    ahead = q.loc[target.isoformat():(target + timedelta(days=6)).isoformat()]
    if ahead.empty:
        raise RuntimeError(f"No GloFAS discharge for {target} at {lat},{lon}")
    baseline = max(float(q.median()), 1e-3)
    peak = float(ahead.max())
    return {
        "glofas_7d_max_m3s": peak,
        "glofas_baseline_median_m3s": baseline,
        "glofas_anomaly_ratio": peak / baseline,
        "glofas_point": [js["latitude"], js["longitude"]],
    }


# --------------------------------------------------------------------------- model
class FloodEnsemble:
    def __init__(self):
        self.lgb = joblib.load(WEIGHTS / "flood_v4_lgb_ensemble.joblib")
        self.xgb = joblib.load(WEIGHTS / "flood_v4_xgb_ensemble.joblib")
        self.cal = joblib.load(WEIGHTS / "flood_v4_calibrators_and_gd.joblib")
        self.features = self.lgb["features"]

    def predict(self, X):
        X = np.asarray(X, dtype=np.float64)
        p_lgb = np.mean([m.predict_proba(X)[:, 1] for m in self.lgb["models"]], axis=0)
        p_xgb = np.mean([m.predict_proba(X)[:, 1] for m in self.xgb["models"]], axis=0)
        cal = self.cal
        w = np.array([cal["adam_gd_feature_weights"][f] for f in self.features])
        p_gd = expit(X @ w + cal["adam_gd_bias"])
        Z = logit(np.clip(np.column_stack([p_lgb, p_xgb, p_gd]), 1e-5, 1 - 1e-5))
        alpha = np.array([cal["meta_stack_alpha"][k] for k in ("lgb", "xgb", "gd_linear")])
        raw = expit(Z @ alpha + cal["meta_stack_bias"])
        platt = cal["platt_calibrator"].predict_proba(logit(np.clip(raw, 1e-5, 1 - 1e-5)).reshape(-1, 1))[:, 1]
        iso = cal["isotonic_calibrator"].predict(raw)
        b = cal["blend_weights"]
        return b["raw_stack"] * raw + b["platt"] * platt + b["isotonic"] * iso


# --------------------------------------------------------------------------- features
def log_t(col, v):
    v = np.asarray(v, dtype=float)
    return np.sign(v) * np.log1p(np.abs(v)) if col in LOG_COLS else v


def match_features(ref: pd.DataFrame, points: pd.DataFrame, weather: dict, regime=True):
    """Training-identical domain matching, using the AOI's training rows as reference."""
    out = pd.DataFrame(index=points.index)
    ev_ref = ref[~ref["is_dry_baseline"]]
    for c in TERRAIN_COLS:
        r = np.sort(ev_ref[c].dropna().values)
        v = points[c].fillna(np.median(r)).values
        ranks = np.clip((np.searchsorted(r, v) + 0.5) / (len(r) + 1.0), 0.005, 0.995)
        out[f"m_{c}"] = norm.ppf(ranks)

    matched_weather = {}
    for c in WEATHER_COLS:
        m_dry = float(np.mean(log_t(c, ref.loc[ref["is_dry_baseline"], c].fillna(0.0))))
        m_ev = float(np.mean(log_t(c, ref.loc[~ref["is_dry_baseline"], c].fillna(0.0))))
        mid, half = 0.5 * (m_dry + m_ev), max(0.5 * abs(m_ev - m_dry), 1e-4)
        matched_weather[c] = float((log_t(c, weather[c]) - mid) / half)
        out[f"m_{c}"] = matched_weather[c]

    if regime:
        r = float(np.mean([np.clip(matched_weather[c], -1.0, 1.0) for c in WEATHER_COLS]))
        matched_weather["regime"] = r
        for c in WEATHER_COLS:
            out[f"m_{c}"] = r

    out["m_basin_x_river"] = -0.5 * out["m_elevation_m"] - 0.5 * out["m_dist_to_river_m"]
    out["m_storm_intensity"] = (0.4 * out["m_era5_soil_moisture_0_7cm"]
                                + 0.3 * out["m_era5_precip_7d_mm"] + 0.3 * out["m_glofas_anomaly_ratio"])
    matched_weather["storm_intensity"] = float(out["m_storm_intensity"].iloc[0])
    return out, matched_weather


def tier_for(p):
    return next(name for cut, name in TIERS if p >= cut)


def hexagonize(points: gpd.GeoDataFrame, prob_col: str) -> gpd.GeoDataFrame:
    """Bin forecast points into flat-topped hexes; each hex = mean probability of its points."""
    utm = points.to_crs(points.estimate_utm_crs())
    x, y = utm.geometry.x.values, utm.geometry.y.values
    r = HEX_RADIUS_M
    # Axial hex coordinates (flat-top), rounded via cube rounding.
    q = (2 / 3 * x) / r
    s = (-1 / 3 * x + math.sqrt(3) / 3 * y) / r
    cx, cz = q, s
    cy = -cx - cz
    rx, ry, rz = np.round(cx), np.round(cy), np.round(cz)
    dx, dy, dz = np.abs(rx - cx), np.abs(ry - cy), np.abs(rz - cz)
    fix_x = (dx > dy) & (dx > dz)
    fix_y = ~fix_x & (dy > dz)
    rx = np.where(fix_x, -ry - rz, rx)
    ry = np.where(fix_y, -rx - rz, ry)
    rz = np.where(~fix_x & ~fix_y, -rx - ry, rz)
    utm = utm.assign(hq=rx.astype(int), hr=rz.astype(int))

    rows = []
    for (hq, hr), g in utm.groupby(["hq", "hr"]):
        px = r * 1.5 * hq
        py = r * math.sqrt(3) * (hr + hq / 2)
        poly = Polygon([(px + r * math.cos(math.radians(a)), py + r * math.sin(math.radians(a)))
                        for a in range(0, 360, 60)])
        p = float(g[prob_col].mean())
        rows.append({"geometry": poly, "forecast_prob": round(p, 4),
                     "forecast_prob_max": round(float(g[prob_col].max()), 4),
                     "zone_tier": tier_for(p), "sample_points": int(len(g)),
                     "aoi": g["event_code"].iloc[0]})
    return gpd.GeoDataFrame(rows, crs=utm.crs).to_crs("EPSG:4326")


# --------------------------------------------------------------------------- main
def compute_region(name, cfg, target, today, model, regime=True):
    """Run the forecast for one region. Returns (summary, hexes, points); writes nothing."""
    samples = pd.read_parquet(cfg["samples"])
    region_points, aoi_summaries = [], []
    sources = set()

    for code, aoi_cfg in cfg["aois"].items():
        ref = samples[samples["event_code"] == code]
        pts = ref.drop_duplicates(["lon", "lat"]).copy()
        centroid = (float(pts["lat"].mean()), float(pts["lon"].mean()))
        w_lat, w_lon = aoi_cfg.get("weather", centroid)
        r_lat, r_lon = aoi_cfg.get("river", centroid)

        source, weather = fetch_weather(w_lat, w_lon, target, today)
        weather.update(fetch_river(r_lat, r_lon, target))
        sources.add(source)

        matched, m_weather = match_features(ref, pts, weather, regime)
        pts["forecast_prob"] = model.predict(matched[model.features])
        region_points.append(pts)

        probs = pts["forecast_prob"].values
        aoi_summaries.append({
            "aoi": code,
            "aoi_name": str(ref["aoi_name"].iloc[0]),
            "weather_point": [w_lat, w_lon],
            "weather": {k: round(v, 4) if isinstance(v, float) else v for k, v in weather.items()},
            "training_reference": {
                c: {"dry_baseline": round(float(ref.loc[ref["is_dry_baseline"], c].mean()), 4),
                    "flood_event": round(float(ref.loc[~ref["is_dry_baseline"], c].mean()), 4)}
                for c in WEATHER_COLS
            },
            "weather_matched": {k: round(v, 3) for k, v in m_weather.items()},
            "points": int(len(pts)),
            "mean_prob": round(float(probs.mean()), 4),
            "max_prob": round(float(probs.max()), 4),
            "share_ge_50pct": round(float((probs >= 0.5).mean()), 4),
        })
        print(f"  {code}: {len(pts)} pts | 7d rain {weather['era5_precip_7d_mm']:.1f} mm, "
              f"soil {weather['era5_soil_moisture_0_7cm']:.3f}, river x{weather['glofas_anomaly_ratio']:.2f} "
              f"| dry(-1)..flood(+1) {m_weather.get('regime', m_weather['storm_intensity']):+.2f} | mean P {probs.mean():.1%}, max {probs.max():.1%}")

    allpts = pd.concat(region_points, ignore_index=True)
    gdf = gpd.GeoDataFrame(allpts, geometry=gpd.points_from_xy(allpts["lon"], allpts["lat"]), crs="EPSG:4326")
    hexes = hexagonize(gdf, "forecast_prob")
    tier_counts = hexes["zone_tier"].value_counts().reindex([t for _, t in TIERS], fill_value=0)
    area_km2 = (3 * math.sqrt(3) / 2 * HEX_RADIUS_M ** 2) / 1e6

    summary = {
        "region": name,
        "target_date": target.isoformat(),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": "flood_v4 ensemble (3x LightGBM + 3x XGBoost + Adam-GD, meta-stacked, Platt+isotonic)",
        "weather_source": sorted(sources),
        "weather_mode": "regime" if regime else "per_feature",
        "river_source": "GloFAS v4 (Open-Meteo flood API)",
        "tier_thresholds": {name_: cut for cut, name_ in TIERS},
        "hex_radius_m": HEX_RADIUS_M,
        "hex_count": int(len(hexes)),
        "tier_hex_counts": {k: int(v) for k, v in tier_counts.items()},
        "tier_area_km2": {k: round(int(v) * area_km2, 2) for k, v in tier_counts.items()},
        "mean_prob": round(float(allpts["forecast_prob"].mean()), 4),
        "max_prob": round(float(allpts["forecast_prob"].max()), 4),
        "aois": aoi_summaries,
    }
    return summary, hexes, gdf


def write_region(out_dir, summary, hexes):
    name = summary["region"]
    region_dir = out_dir / name
    region_dir.mkdir(parents=True, exist_ok=True)
    hexes.to_file(region_dir / "forecast_flood_zones.geojson", driver="GeoJSON")
    (region_dir / "forecast.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"  -> {region_dir}/forecast_flood_zones.geojson ({len(hexes)} hexes: "
          + ", ".join(f"{k} {v}" for k, v in summary["tier_hex_counts"].items()) + ")")
    return region_dir


def run_region(name, cfg, target, today, model, out_dir, regime=True):
    summary, hexes, _ = compute_region(name, cfg, target, today, model, regime)
    write_region(out_dir, summary, hexes)
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", help="target date YYYY-MM-DD (default: tomorrow, UTC)")
    ap.add_argument("--region", choices=sorted(REGIONS), action="append", help="region(s) to run (default: all)")
    ap.add_argument("--per-feature-weather", action="store_true",
                    help="feed each matched weather feature separately (can extrapolate far outside training)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help=f"output root (default: {DEFAULT_OUT})")
    args = ap.parse_args()

    today = datetime.now(timezone.utc).date()
    target = date.fromisoformat(args.date) if args.date else today + timedelta(days=1)
    model = FloodEnsemble()
    print(f"AEGIS VECTOR flood forecast for {target} (models: {len(model.lgb['models'])} LGB + "
          f"{len(model.xgb['models'])} XGB, {len(model.features)} features)")

    for name in args.region or sorted(REGIONS):
        print(f"\n[{name}]")
        try:
            run_region(name, REGIONS[name], target, today, model, args.out, not args.per_feature_weather)
        except Exception as exc:  # keep going with the other regions
            print(f"  FAILED: {exc}", file=sys.stderr)


if __name__ == "__main__":
    main()
