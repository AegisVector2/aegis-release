# Next-day flood forecast with the v4 flood model.
#
# Steps for every flood area (AOI):
#   1. take the 8 terrain values of its sample points (data/model/samples/<region>.parquet)
#   2. download the weather for the target day from Open-Meteo:
#        - rain of the last 7 days
#        - rain minus evaporation of the last 7 days (water balance)
#        - soil moisture of the last 3 days (two depths)
#        - river discharge (GloFAS): biggest value in the next 7 days compared to the normal level
#      for a day in the future we use the forecast, for a day in the past we use ERA5 (so we can replay old floods)
#   3. put the values on the same scale as the training data (terrain: rank -> normal distribution,
#      weather: -1 = dry day, +1 = flood day)
#   4. run the models (3 LightGBM + 3 XGBoost + a linear model), calibrate
#   5. group the points in hexagons and save them as GeoJSON + a small summary
#
# The weather note: in the training data the 5 weather values were always all -1 or all +1,
# so the model never saw them disagree. By default we use the average of the 5 for all of them
# ("regime" mode). --per-feature-weather turns that off.
#
# Run it:
#   python -m services.forecast
#   python -m services.forecast --date 2024-09-14 --region galati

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
from shapely.geometry import Polygon

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
WEIGHTS = DATA_DIR / "model"
SAMPLES = DATA_DIR / "model" / "samples"
DEFAULT_OUT = DATA_DIR / "regions"

TERRAIN_COLS = ["elevation_m", "slope_deg", "tpi_500m", "tpi_2km",
                "local_relief_1km", "dist_to_waterway_m", "dist_to_river_m", "hand_approx_m"]
WEATHER_COLS = ["era5_soil_moisture_0_7cm", "era5_soil_moisture_7_28cm",
                "era5_precip_7d_mm", "era5_water_balance_7d_mm", "glofas_anomaly_ratio"]
LOG_COLS = ["era5_precip_7d_mm", "era5_water_balance_7d_mm", "glofas_anomaly_ratio"]

# For Galati the training weather came from fixed points, the other areas use the middle of their sample points.
REGIONS = {
    "galati": {
        "samples": SAMPLES / "galati.parquet",
        "aois": {"EMSR758_AOI03": {"weather": (45.65905, 27.77953), "river": (45.625, 27.77501)}},
    },
    "grecia": {
        "samples": SAMPLES / "grecia.parquet",
        "aois": {
            "EMSR692_AOI02": {},
            "EMSR692_AOI03": {},
            "EMSR692_AOI04": {},
            "EMSR692_AOI05": {},
        },
    },
}

HEX_RADIUS_M = 400.0

# tiers on the calibrated probability (a calm day should show no zones)
TIERS = [(0.75, "Critical"), (0.50, "High"), (0.25, "Medium"), (0.0, "Low")]


# ---------------------------------------------------------------- weather

def get_json(url, params):
    full_url = url + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(full_url, timeout=60) as response:
        return json.load(response)


def fetch_weather(lat, lon, target, today):
    start = target - timedelta(days=8)
    params = {
        "latitude": lat,
        "longitude": lon,
        "timezone": "GMT",
        "start_date": start.isoformat(),
        "end_date": target.isoformat(),
        "daily": "precipitation_sum,et0_fao_evapotranspiration",
        "hourly": "soil_moisture_0_to_7cm,soil_moisture_7_to_28cm",
    }

    if target < today - timedelta(days=6):
        source = "ERA5 reanalysis (Open-Meteo archive)"
        data = get_json("https://archive-api.open-meteo.com/v1/archive", params)
    else:
        source = "ECMWF IFS 0.25° forecast (Open-Meteo)"
        params["models"] = "ecmwf_ifs025"
        data = get_json("https://api.open-meteo.com/v1/forecast", params)

    daily = pd.DataFrame(data["daily"]).set_index("time")

    # soil moisture is hourly, so first make one average per day
    hourly = pd.DataFrame(data["hourly"])
    hourly["date"] = hourly["time"].str[:10]
    soil = hourly.groupby("date")[["soil_moisture_0_to_7cm", "soil_moisture_7_to_28cm"]].mean()

    target_text = target.isoformat()
    last_7_days = daily.loc[(target - timedelta(days=6)).isoformat():target_text]
    last_3_days = soil.loc[(target - timedelta(days=2)).isoformat():target_text]

    if len(last_7_days) < 7 or last_7_days.isna().any().any() or last_3_days.isna().any().any():
        raise RuntimeError("Incomplete weather data for " + target_text + " at " + str(lat) + "," + str(lon))

    rain = float(last_7_days["precipitation_sum"].sum())
    evaporation = float(last_7_days["et0_fao_evapotranspiration"].sum())

    return source, {
        "era5_precip_7d_mm": rain,
        "era5_et0_7d_mm": evaporation,
        "era5_water_balance_7d_mm": rain - evaporation,
        "era5_soil_moisture_0_7cm": float(last_3_days["soil_moisture_0_to_7cm"].mean()),
        "era5_soil_moisture_7_28cm": float(last_3_days["soil_moisture_7_to_28cm"].mean()),
        "precip_target_day_mm": float(daily.loc[target_text, "precipitation_sum"]),
    }


def fetch_river(lat, lon, target):
    params = {
        "latitude": lat,
        "longitude": lon,
        "daily": "river_discharge",
        "start_date": (target - timedelta(days=54)).isoformat(),
        "end_date": (target + timedelta(days=6)).isoformat(),
    }
    data = get_json("https://flood-api.open-meteo.com/v1/flood", params)

    discharge = pd.Series(data["daily"]["river_discharge"], index=data["daily"]["time"], dtype=float).dropna()
    next_week = discharge.loc[target.isoformat():(target + timedelta(days=6)).isoformat()]
    if next_week.empty:
        raise RuntimeError("No GloFAS discharge for " + str(target) + " at " + str(lat) + "," + str(lon))

    normal = max(float(discharge.median()), 1e-3)
    peak = float(next_week.max())
    return {
        "glofas_7d_max_m3s": peak,
        "glofas_baseline_median_m3s": normal,
        "glofas_anomaly_ratio": peak / normal,
        "glofas_point": [data["latitude"], data["longitude"]],
    }


# ---------------------------------------------------------------- model

class FloodEnsemble:
    def __init__(self):
        self.lgb = joblib.load(WEIGHTS / "flood_v4_lgb_ensemble.joblib")
        self.xgb = joblib.load(WEIGHTS / "flood_v4_xgb_ensemble.joblib")
        self.cal = joblib.load(WEIGHTS / "flood_v4_calibrators_and_gd.joblib")
        self.features = self.lgb["features"]

    def predict(self, X):
        X = np.asarray(X, dtype=np.float64)

        # average of the 3 LightGBM models and of the 3 XGBoost models
        lgb_probs = []
        for m in self.lgb["models"]:
            lgb_probs.append(m.predict_proba(X)[:, 1])
        p_lgb = np.mean(lgb_probs, axis=0)

        xgb_probs = []
        for m in self.xgb["models"]:
            xgb_probs.append(m.predict_proba(X)[:, 1])
        p_xgb = np.mean(xgb_probs, axis=0)

        # linear model
        cal = self.cal
        weights = []
        for name in self.features:
            weights.append(cal["adam_gd_feature_weights"][name])
        weights = np.array(weights)
        p_gd = expit(X @ weights + cal["adam_gd_bias"])

        # stack the three models
        both = np.column_stack([p_lgb, p_xgb, p_gd])
        Z = logit(np.clip(both, 1e-5, 1 - 1e-5))
        alpha = np.array([cal["meta_stack_alpha"]["lgb"], cal["meta_stack_alpha"]["xgb"],
                          cal["meta_stack_alpha"]["gd_linear"]])
        raw = expit(Z @ alpha + cal["meta_stack_bias"])

        # calibrate
        raw_logit = logit(np.clip(raw, 1e-5, 1 - 1e-5)).reshape(-1, 1)
        platt = cal["platt_calibrator"].predict_proba(raw_logit)[:, 1]
        iso = cal["isotonic_calibrator"].predict(raw)
        blend = cal["blend_weights"]
        return blend["raw_stack"] * raw + blend["platt"] * platt + blend["isotonic"] * iso


# ---------------------------------------------------------------- features

def log_transform(col, values):
    values = np.asarray(values, dtype=float)
    if col in LOG_COLS:
        return np.sign(values) * np.log1p(np.abs(values))
    return values


def match_features(ref, points, weather, regime=True):
    # puts the points and the weather on the same scale as the training data of this area
    out = pd.DataFrame(index=points.index)
    flood_rows = ref[~ref["is_dry_baseline"]]

    # terrain: rank inside the flood rows, then turn the rank into a normal distribution value
    for c in TERRAIN_COLS:
        sorted_values = np.sort(flood_rows[c].dropna().values)
        values = points[c].fillna(np.median(sorted_values)).values
        ranks = (np.searchsorted(sorted_values, values) + 0.5) / (len(sorted_values) + 1.0)
        ranks = np.clip(ranks, 0.005, 0.995)
        out["m_" + c] = norm.ppf(ranks)

    # weather: -1 is the dry day, +1 is the flood day
    matched_weather = {}
    for c in WEATHER_COLS:
        dry_mean = float(np.mean(log_transform(c, ref.loc[ref["is_dry_baseline"], c].fillna(0.0))))
        flood_mean = float(np.mean(log_transform(c, ref.loc[~ref["is_dry_baseline"], c].fillna(0.0))))
        middle = 0.5 * (dry_mean + flood_mean)
        half = max(0.5 * abs(flood_mean - dry_mean), 1e-4)
        matched_weather[c] = float((log_transform(c, weather[c]) - middle) / half)
        out["m_" + c] = matched_weather[c]

    if regime:
        clipped = []
        for c in WEATHER_COLS:
            clipped.append(np.clip(matched_weather[c], -1.0, 1.0))
        average = float(np.mean(clipped))
        matched_weather["regime"] = average
        for c in WEATHER_COLS:
            out["m_" + c] = average

    # two combined features that the model uses
    out["m_basin_x_river"] = -0.5 * out["m_elevation_m"] - 0.5 * out["m_dist_to_river_m"]
    out["m_storm_intensity"] = (0.4 * out["m_era5_soil_moisture_0_7cm"]
                                + 0.3 * out["m_era5_precip_7d_mm"]
                                + 0.3 * out["m_glofas_anomaly_ratio"])
    matched_weather["storm_intensity"] = float(out["m_storm_intensity"].iloc[0])
    return out, matched_weather


def tier_for(p):
    for limit, name in TIERS:
        if p >= limit:
            return name


def hexagonize(points, prob_col):
    # groups the points in hexagons, every hexagon gets the average probability of its points
    utm = points.to_crs(points.estimate_utm_crs())
    x = utm.geometry.x.values
    y = utm.geometry.y.values
    r = HEX_RADIUS_M

    # find the hexagon of every point (axial coordinates, flat top)
    q = (2 / 3 * x) / r
    s = (-1 / 3 * x + math.sqrt(3) / 3 * y) / r
    cube_x = q
    cube_z = s
    cube_y = -cube_x - cube_z

    round_x = np.round(cube_x)
    round_y = np.round(cube_y)
    round_z = np.round(cube_z)

    # after rounding the 3 values must still add up to 0, so fix the one that changed the most
    diff_x = np.abs(round_x - cube_x)
    diff_y = np.abs(round_y - cube_y)
    diff_z = np.abs(round_z - cube_z)
    fix_x = (diff_x > diff_y) & (diff_x > diff_z)
    fix_y = (~fix_x) & (diff_y > diff_z)
    round_x = np.where(fix_x, -round_y - round_z, round_x)
    round_y = np.where(fix_y, -round_x - round_z, round_y)
    round_z = np.where((~fix_x) & (~fix_y), -round_x - round_y, round_z)

    utm = utm.assign(hq=round_x.astype(int), hr=round_z.astype(int))

    rows = []
    for (hq, hr), group in utm.groupby(["hq", "hr"]):
        center_x = r * 1.5 * hq
        center_y = r * math.sqrt(3) * (hr + hq / 2)

        corners = []
        for angle in range(0, 360, 60):
            corner_x = center_x + r * math.cos(math.radians(angle))
            corner_y = center_y + r * math.sin(math.radians(angle))
            corners.append((corner_x, corner_y))

        p = float(group[prob_col].mean())
        rows.append({
            "geometry": Polygon(corners),
            "forecast_prob": round(p, 4),
            "forecast_prob_max": round(float(group[prob_col].max()), 4),
            "zone_tier": tier_for(p),
            "sample_points": int(len(group)),
            "aoi": group["event_code"].iloc[0],
        })

    hexes = gpd.GeoDataFrame(rows, crs=utm.crs)
    return hexes.to_crs("EPSG:4326")


# ---------------------------------------------------------------- run

def compute_region(name, cfg, target, today, model, regime=True):
    # returns (summary, hexagons, points). Does not write any file.
    samples = pd.read_parquet(cfg["samples"])
    all_points = []
    aoi_summaries = []
    sources = set()

    for code, aoi_cfg in cfg["aois"].items():
        ref = samples[samples["event_code"] == code]
        points = ref.drop_duplicates(["lon", "lat"]).copy()

        center = (float(points["lat"].mean()), float(points["lon"].mean()))
        weather_lat, weather_lon = aoi_cfg.get("weather", center)
        river_lat, river_lon = aoi_cfg.get("river", center)

        source, weather = fetch_weather(weather_lat, weather_lon, target, today)
        weather.update(fetch_river(river_lat, river_lon, target))
        sources.add(source)

        matched, matched_weather = match_features(ref, points, weather, regime)
        points["forecast_prob"] = model.predict(matched[model.features])
        all_points.append(points)

        probs = points["forecast_prob"].values

        training_reference = {}
        for c in WEATHER_COLS:
            training_reference[c] = {
                "dry_baseline": round(float(ref.loc[ref["is_dry_baseline"], c].mean()), 4),
                "flood_event": round(float(ref.loc[~ref["is_dry_baseline"], c].mean()), 4),
            }

        rounded_weather = {}
        for k, v in weather.items():
            if isinstance(v, float):
                rounded_weather[k] = round(v, 4)
            else:
                rounded_weather[k] = v

        rounded_matched = {}
        for k, v in matched_weather.items():
            rounded_matched[k] = round(v, 3)

        aoi_summaries.append({
            "aoi": code,
            "aoi_name": str(ref["aoi_name"].iloc[0]),
            "weather_point": [weather_lat, weather_lon],
            "weather": rounded_weather,
            "training_reference": training_reference,
            "weather_matched": rounded_matched,
            "points": int(len(points)),
            "mean_prob": round(float(probs.mean()), 4),
            "max_prob": round(float(probs.max()), 4),
            "share_ge_50pct": round(float((probs >= 0.5).mean()), 4),
        })

        scale_value = matched_weather.get("regime", matched_weather["storm_intensity"])
        print("  " + code + ": " + str(len(points)) + " points | 7d rain " + format(weather["era5_precip_7d_mm"], ".1f")
              + " mm, soil " + format(weather["era5_soil_moisture_0_7cm"], ".3f")
              + ", river x" + format(weather["glofas_anomaly_ratio"], ".2f")
              + " | dry(-1)..flood(+1) " + format(scale_value, "+.2f")
              + " | mean P " + format(probs.mean(), ".1%") + ", max " + format(probs.max(), ".1%"))

    points_all = pd.concat(all_points, ignore_index=True)
    gdf = gpd.GeoDataFrame(points_all, geometry=gpd.points_from_xy(points_all["lon"], points_all["lat"]),
                           crs="EPSG:4326")
    hexes = hexagonize(gdf, "forecast_prob")

    tier_names = []
    for limit, tier in TIERS:
        tier_names.append(tier)
    tier_counts = hexes["zone_tier"].value_counts().reindex(tier_names, fill_value=0)
    hex_area_km2 = (3 * math.sqrt(3) / 2 * HEX_RADIUS_M ** 2) / 1e6

    tier_hex_counts = {}
    tier_area = {}
    for tier in tier_names:
        tier_hex_counts[tier] = int(tier_counts[tier])
        tier_area[tier] = round(int(tier_counts[tier]) * hex_area_km2, 2)

    tier_thresholds = {}
    for limit, tier in TIERS:
        tier_thresholds[tier] = limit

    if regime:
        weather_mode = "regime"
    else:
        weather_mode = "per_feature"

    summary = {
        "region": name,
        "target_date": target.isoformat(),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": "flood_v4 ensemble (3x LightGBM + 3x XGBoost + Adam-GD, meta-stacked, Platt+isotonic)",
        "weather_source": sorted(sources),
        "weather_mode": weather_mode,
        "river_source": "GloFAS v4 (Open-Meteo flood API)",
        "tier_thresholds": tier_thresholds,
        "hex_radius_m": HEX_RADIUS_M,
        "hex_count": int(len(hexes)),
        "tier_hex_counts": tier_hex_counts,
        "tier_area_km2": tier_area,
        "mean_prob": round(float(points_all["forecast_prob"].mean()), 4),
        "max_prob": round(float(points_all["forecast_prob"].max()), 4),
        "aois": aoi_summaries,
    }
    return summary, hexes, gdf


def write_region(out_dir, summary, hexes):
    name = summary["region"]
    folder = out_dir / name
    folder.mkdir(parents=True, exist_ok=True)

    hexes.to_file(folder / "forecast_flood_zones.geojson", driver="GeoJSON")
    with open(folder / "forecast.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)

    text = ""
    for tier, count in summary["tier_hex_counts"].items():
        text = text + tier + " " + str(count) + ", "
    print("  -> " + str(folder) + "/forecast_flood_zones.geojson (" + str(len(hexes)) + " hexes: " + text.rstrip(", ") + ")")
    return folder


def run_region(name, cfg, target, today, model, out_dir, regime=True):
    summary, hexes, points = compute_region(name, cfg, target, today, model, regime)
    write_region(out_dir, summary, hexes)
    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", help="target date YYYY-MM-DD (default: tomorrow, UTC)")
    parser.add_argument("--region", choices=sorted(REGIONS), action="append", help="region (default: all)")
    parser.add_argument("--per-feature-weather", action="store_true",
                        help="use every weather value on its own (can go far outside the training data)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output folder")
    args = parser.parse_args()

    today = datetime.now(timezone.utc).date()
    if args.date:
        target = date.fromisoformat(args.date)
    else:
        target = today + timedelta(days=1)

    model = FloodEnsemble()
    print("AEGIS VECTOR flood forecast for " + str(target) + " (" + str(len(model.lgb["models"])) + " LGB + "
          + str(len(model.xgb["models"])) + " XGB, " + str(len(model.features)) + " features)")

    regions = args.region
    if not regions:
        regions = sorted(REGIONS)

    for name in regions:
        print("\n[" + name + "]")
        try:
            run_region(name, REGIONS[name], target, today, model, args.out, not args.per_feature_weather)
        except Exception as error:  # one region failing should not stop the others
            print("  FAILED: " + str(error), file=sys.stderr)


if __name__ == "__main__":
    main()
