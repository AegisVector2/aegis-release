# Wildfire prediction with the Sen2Fire U-Net.
#
# What it does (same steps as the notebook firepred.ipynb):
#   1. download the 12 Sentinel-2 bands for the 5 tiles from the Earth Search archive (no API key)
#      and put them on a 30 m grid. The result is cached in data/cache/fire so the second run is fast.
#   2. build the 15 channels the model was trained on (12 bands + aerosol + NBR + SWIR ratio)
#   3. run the network over the picture in 512x512 tiles (50% overlap) and average the overlaps
#   4. save fire_prob.tif, fire_zones.geojson, fire_perimeter.geojson, fire_exposure.json,
#      fire_cut_roads.geojson and fire.json
#
# Run it:
#   python -m services.fire
#   python -m services.fire --aoi EMSR692_AOI03

import argparse
import hashlib
import json
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
WEIGHTS = DATA_DIR / "model" / "fire" / "sen2fire_boundary_unet.pt"
CACHE_DIR = DATA_DIR / "cache" / "fire"
REGIONS_DIR = DATA_DIR / "regions"

STAC_ITEM = "https://earth-search.aws.element84.com/v1/collections/sentinel-2-l2a/items/{}"

# the 12 bands in the order the model expects: B1, B2, B3, B4, B5, B6, B7, B8, B8A, B9, B11, B12
BAND_NAMES = ["coastal", "blue", "green", "red", "rededge1", "rededge2", "rededge3",
              "nir", "nir08", "nir09", "swir16", "swir22"]

PIXEL_SIZE = 30.0  # metres

# fire probability limits for the severity classes
LOW_LIMIT = 0.25
MODERATE_LIMIT = 0.50
EXTREME_LIMIT = 0.75
SEVERITY_NAMES = {0: "None", 1: "Low", 2: "Moderate", 3: "Extreme"}

REGIONS = {
    "grecia": {
        "event_code": "GR_EMSR692_THESSALY_WILDFIRE_20230727",
        "event_name": "Thessaly wildfire season, Sentinel-2 pass of 27 Jul 2023",
        "crs": "EPSG:32634",
        # 5 tiles from the same Sentinel-2A pass
        "scenes": [
            "S2A_34SEJ_20230727_0_L2A", "S2A_34SFJ_20230727_0_L2A", "S2A_34SGJ_20230727_0_L2A",
            "S2A_34TEK_20230727_0_L2A", "S2A_34TFK_20230727_0_L2A",
        ],
        # areas: (name, (min_lon, min_lat, max_lon, max_lat))
        "aois": {
            "EMSR692_ALL": ("All EMSR692 AOIs (Thessaly)", (21.3975, 39.0722, 23.5506, 40.0392)),
            "EMSR692_AOI02": ("Palamas", (22.0383, 39.1608, 22.3526, 39.6745)),
            "EMSR692_AOI03": ("Larissa", (22.2818, 39.4401, 22.7035, 39.8704)),
            "EMSR692_AOI04": ("Stefanovikio", (22.5124, 39.4034, 22.9263, 39.9736)),
            "EMSR692_AOI05": ("Karditsa", (21.7426, 39.1934, 22.0392, 39.6772)),
            "EMSR692_AOI06": ("Keramidi", (22.0176, 39.4732, 22.4315, 39.6774)),
            "EMSR692_AOI07": ("Kalamaki", (22.3606, 39.4108, 22.9010, 39.8632)),
        },
        "default_aoi": "EMSR692_ALL",
    },
}

# settings so GDAL can read the cloud geotiffs faster
os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
os.environ.setdefault("CPL_VSIL_CURL_ALLOWED_EXTENSIONS", ".tif")
os.environ.setdefault("GDAL_HTTP_MULTIPLEX", "YES")
os.environ.setdefault("GDAL_HTTP_MERGE_CONSECUTIVE_RANGES", "YES")
os.environ.setdefault("GDAL_HTTP_MAX_RETRY", "4")
os.environ.setdefault("GDAL_HTTP_RETRY_DELAY", "2")


def no_progress(stage, fraction=None, detail=None):
    pass


# ---------------------------------------------------------------- model

class FireModel:
    def __init__(self, weights=WEIGHTS):
        # torch is imported here because it is slow and only needed when the model really runs
        import torch
        from services.fire_model import WildfireResNet34ASPPUNet

        if not Path(weights).exists():
            raise FileNotFoundError("Fire model checkpoint not found at " + str(weights))

        checkpoint = torch.load(weights, map_location="cpu", weights_only=False)
        self.in_ch = int(checkpoint.get("in_ch", 15))
        self.model = WildfireResNet34ASPPUNet(self.in_ch)
        self.model.load_state_dict(checkpoint["model_state_dict"])
        self.model.eval()

        # the checkpoint also has the mean and std used for training
        self.ch_mean = np.asarray(checkpoint["ch_mean"], dtype=np.float32)
        self.ch_std = np.asarray(checkpoint["ch_std"], dtype=np.float32)
        self.threshold = float(checkpoint.get("fire_cut_threshold", 0.60))
        self.arch = checkpoint.get("arch", "WildfireResNet34ASPPUNet")

        self.n_params = 0
        for p in self.model.parameters():
            self.n_params += p.numel()

        if torch.cuda.is_available():
            self.device = torch.device("cuda")
        else:
            self.device = torch.device("cpu")
        self.model.to(self.device)

    def predict_tiled(self, x, tile=512, stride=256, batch_size=4, progress=no_progress):
        # x has the shape (channels, height, width). The picture is cut in 512x512 tiles
        # that overlap by half, and the probabilities of the overlaps are averaged.
        import torch

        _, height, width = x.shape

        # pad the picture if it is smaller than one tile
        pad_h = max(0, tile - height)
        pad_w = max(0, tile - width)
        if pad_h > 0 or pad_w > 0:
            x = np.pad(x, ((0, 0), (0, pad_h), (0, pad_w)), mode="reflect")
        _, full_h, full_w = x.shape

        prob_sum = np.zeros((full_h, full_w), dtype=np.float32)
        count = np.zeros((full_h, full_w), dtype=np.float32)

        # top-left corner of every tile (the last one is moved back so it touches the edge)
        ys = list(range(0, full_h - tile + 1, stride))
        if ys[-1] != full_h - tile:
            ys.append(full_h - tile)
        xs = list(range(0, full_w - tile + 1, stride))
        if xs[-1] != full_w - tile:
            xs.append(full_w - tile)

        corners = []
        for y in ys:
            for x0 in xs:
                corners.append((y, x0))

        with torch.inference_mode():
            for i in range(0, len(corners), batch_size):
                batch = corners[i:i + batch_size]

                patches = []
                for y, x0 in batch:
                    patches.append(x[:, y:y + tile, x0:x0 + tile])
                patches = np.stack(patches)

                tensor = torch.from_numpy(patches).to(self.device)
                probs = torch.sigmoid(self.model(tensor)).squeeze(1).cpu().numpy()

                for j in range(len(batch)):
                    y, x0 = batch[j]
                    prob_sum[y:y + tile, x0:x0 + tile] += probs[j]
                    count[y:y + tile, x0:x0 + tile] += 1.0

                done = i + len(batch)
                progress("inference", done / len(corners),
                         str(done) + "/" + str(len(corners)) + " tiles of 512×512 px")

        result = prob_sum / np.maximum(count, 1.0)
        return result[:height, :width]


# ---------------------------------------------------------------- satellite data

def make_grid(bbox, crs):
    # the 30 m grid that covers the bounding box
    from rasterio.transform import from_origin
    from rasterio.warp import transform_bounds

    min_x, min_y, max_x, max_y = transform_bounds("EPSG:4326", crs, *bbox)

    # snap to multiples of 30 m so every run uses the same pixels
    min_x = np.floor(min_x / PIXEL_SIZE) * PIXEL_SIZE
    min_y = np.floor(min_y / PIXEL_SIZE) * PIXEL_SIZE
    max_x = np.ceil(max_x / PIXEL_SIZE) * PIXEL_SIZE
    max_y = np.ceil(max_y / PIXEL_SIZE) * PIXEL_SIZE

    width = int((max_x - min_x) / PIXEL_SIZE)
    height = int((max_y - min_y) / PIXEL_SIZE)
    transform = from_origin(min_x, max_y, PIXEL_SIZE, PIXEL_SIZE)
    return transform, height, width, (min_x, min_y, max_x, max_y)


def get_stac_items(scene_ids):
    items = []
    for scene_id in scene_ids:
        with urllib.request.urlopen(STAC_ITEM.format(scene_id), timeout=30) as response:
            items.append(json.load(response))
    return items


def read_band(href, has_offset, bounds, transform, height, width, crs):
    # reads one band of one tile, only the part that overlaps our grid
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.warp import transform_bounds
    from rasterio.windows import Window, from_bounds

    min_x, min_y, max_x, max_y = bounds

    with rasterio.open(href) as src:
        tile_bounds = transform_bounds(src.crs, crs, *src.bounds)
        x0 = max(min_x, tile_bounds[0])
        y0 = max(min_y, tile_bounds[1])
        x1 = min(max_x, tile_bounds[2])
        y1 = min(max_y, tile_bounds[3])
        if x1 <= x0 or y1 <= y0:
            return None  # the tile does not touch our area

        window = from_bounds(x0, y0, x1, y1, transform=transform).round_offsets().round_lengths()
        row0 = max(0, int(window.row_off))
        col0 = max(0, int(window.col_off))
        row1 = min(height, row0 + int(window.height))
        col1 = min(width, col0 + int(window.width))
        if row1 <= row0 or col1 <= col0:
            return None

        small = rasterio.windows.transform(Window(col0, row0, col1 - col0, row1 - row0), transform)
        left, top = small * (0, 0)
        right, bottom = small * (col1 - col0, row1 - row0)

        if str(src.crs) == crs:
            # reading with a smaller out_shape makes GDAL use the overviews, which is much faster
            src_window = from_bounds(left, bottom, right, top, transform=src.transform)
            data = src.read(1, window=src_window, out_shape=(row1 - row0, col1 - col0),
                            boundless=True, fill_value=0, resampling=Resampling.average)
            data = data.astype(np.float32)
        else:
            # tile is in another UTM zone, so it has to be reprojected
            from rasterio.warp import reproject
            data = np.zeros((row1 - row0, col1 - col0), dtype=np.float32)
            reproject(rasterio.band(src, 1), data, src_transform=src.transform, src_crs=src.crs,
                      src_nodata=0, dst_transform=small, dst_crs=crs, dst_nodata=0,
                      resampling=Resampling.average)

    valid = data > 0
    if has_offset:
        # newer Sentinel-2 files have +1000 added to the values
        data[valid] = np.maximum(data[valid] - 1000.0, 0.0)
    return row0, row1, col0, col1, data, valid


def get_mosaic(cfg, bbox, progress=no_progress):
    # returns the 12 bands as one picture, plus a mask of the pixels that have data
    crs = cfg["crs"]
    transform, height, width, bounds = make_grid(bbox, crs)

    # cache file name depends on tiles + area
    key_text = json.dumps([cfg["scenes"], [round(v, 4) for v in bbox], crs, PIXEL_SIZE])
    key = hashlib.sha1(key_text.encode()).hexdigest()[:16]
    cache_file = CACHE_DIR / ("s2_mosaic_" + key + ".npz")

    if cache_file.exists():
        progress("download", 1.0, "Sentinel-2 mosaic loaded from local cache")
        with np.load(cache_file) as data:
            stack = data["stack"].astype(np.float32)
            valid = data["valid"]
            meta = json.loads(str(data["meta"]))
        return stack, valid, transform, height, width, meta

    progress("download", 0.0, "Fetching Sentinel-2 STAC metadata (Earth Search)")
    items = get_stac_items(cfg["scenes"])

    # one job for every band of every tile
    jobs = []
    for band in range(12):
        for item in items:
            asset = item["assets"][BAND_NAMES[band]]
            raster_info = asset.get("raster:bands") or [{}]
            offset = raster_info[0].get("offset", 0.0) or 0.0
            jobs.append((band, asset["href"], offset < 0))

    band_sum = np.zeros((12, height, width), dtype=np.float32)
    band_count = np.zeros((12, height, width), dtype=np.uint8)

    done = 0
    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = {}
        for band, href, has_offset in jobs:
            future = pool.submit(read_band, href, has_offset, bounds, transform, height, width, crs)
            futures[future] = band

        for future in as_completed(futures):
            band = futures[future]
            result = future.result()
            if result is not None:
                row0, row1, col0, col1, data, valid = result
                band_sum[band, row0:row1, col0:col1][valid] += data[valid]
                band_count[band, row0:row1, col0:col1][valid] += 1
            done += 1
            progress("download", done / len(jobs),
                     str(done) + "/" + str(len(jobs)) + " band reads (" + str(len(items)) + " tiles × 12 bands)")

    # where two tiles overlap we take the average
    stack = np.zeros((12, height, width), dtype=np.float32)
    has_data = band_count > 0
    stack[has_data] = band_sum[has_data] / band_count[has_data]
    valid = has_data.all(axis=0)

    if len(items) > 1:
        date_item = items[1]
    else:
        date_item = items[0]
    clouds = {}
    for item in items:
        clouds[item["id"]] = item["properties"].get("eo:cloud_cover")
    meta = {"scenes": cfg["scenes"], "datetime": date_item["properties"]["datetime"], "cloud_cover": clouds}

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    small_stack = np.clip(stack, 0, 65535).astype(np.uint16)
    np.savez_compressed(cache_file, stack=small_stack, valid=valid, meta=json.dumps(meta))
    return stack, valid, transform, height, width, meta


def build_input(stack, ch_mean, ch_std):
    # the 15 channels used for training: 12 bands, aerosol, NBR and SWIR fire ratio
    b8 = stack[7]
    b11 = stack[10]
    b12 = stack[11]
    nbr = (b8 - b12) / (b8 + b12 + 1e-5)
    swir = (b12 - b11) / (b12 + b11 + 1e-5)

    # we have no aerosol data, so use the training mean (it adds nothing to the result)
    aerosol = np.full(stack.shape[1:], ch_mean[12], dtype=np.float32)

    x = np.concatenate([stack, aerosol[None], nbr[None], swir[None]], axis=0)
    x = x - ch_mean[:, None, None]
    x = x / ch_std[:, None, None]
    return x.astype(np.float32), nbr, swir


def severity_of(prob):
    sev = np.zeros(prob.shape, dtype=np.uint8)
    sev[prob >= LOW_LIMIT] = 1
    sev[prob >= MODERATE_LIMIT] = 2
    sev[prob >= EXTREME_LIMIT] = 3
    return sev


# ---------------------------------------------------------------- vectors

def vectorize(mask, transform, crs, min_area_km2, simplify_m, props):
    # turns a True/False picture into polygons
    import geopandas as gpd
    from rasterio.features import shapes
    from shapely.geometry import shape

    rows = []
    for geom, value in shapes(mask.astype(np.uint8), mask=mask, transform=transform):
        polygon = shape(geom)
        area_km2 = polygon.area / 1e6
        if area_km2 >= min_area_km2:
            row = {"geometry": polygon.simplify(simplify_m, preserve_topology=True),
                   "area_km2": round(area_km2, 4)}
            row.update(props)
            rows.append(row)

    if len(rows) == 0:
        columns = ["geometry", "area_km2"] + list(props.keys())
        return gpd.GeoDataFrame(columns=columns, geometry="geometry", crs=crs)
    return gpd.GeoDataFrame(rows, crs=crs)


def make_severity_zones(prob, transform, crs):
    # polygons for the Low / Moderate / Extreme areas (each one contains the stronger ones)
    import geopandas as gpd
    import pandas as pd
    from affine import Affine

    # use pixels of 60 m so the file stays small
    h = (prob.shape[0] // 2) * 2
    w = (prob.shape[1] // 2) * 2
    small = prob[:h, :w].reshape(h // 2, 2, w // 2, 2).max(axis=(1, 3))
    small_transform = transform * Affine.scale(2)

    levels = [("Low", 1, LOW_LIMIT), ("Moderate", 2, MODERATE_LIMIT), ("Extreme", 3, EXTREME_LIMIT)]
    parts = []
    for name, number, limit in levels:
        props = {"severity": name, "severity_class": number, "min_prob": limit}
        part = vectorize(small >= limit, small_transform, crs, 0.05, 45.0, props)
        if len(part) > 0:
            parts.append(part)

    if len(parts) == 0:
        return gpd.GeoDataFrame(columns=["geometry"], geometry="geometry", crs="EPSG:4326")
    zones = gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), crs=crs)
    return zones.to_crs("EPSG:4326")


# ---------------------------------------------------------------- scoring towers, cells and power lines

class FireMap:
    def __init__(self, prob, transform, crs, threshold):
        from pyproj import Transformer
        self.prob = prob
        self.transform = transform
        self.crs = crs
        self.threshold = threshold
        self.to_utm = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        self.to_wgs = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
        self.inverse = ~transform

    def sample(self, x, y):
        # highest fire probability in the 3x3 pixels around a point (None if outside the map)
        col, row = self.inverse * (x, y)
        row = int(row)
        col = int(col)
        height, width = self.prob.shape
        if row < 0 or row >= height or col < 0 or col >= width:
            return None
        around = self.prob[max(0, row - 1):row + 2, max(0, col - 1):col + 2]
        return float(around.max())

    def score_point(self, lat, lon):
        x, y = self.to_utm.transform(lon, lat)
        p = self.sample(x, y)
        if p is None:
            return {"direct_fire_prob": None, "fire_severity_class": "Outside fire grid", "fire_cut": False}
        severity = int(severity_of(np.array(p)))
        return {
            "direct_fire_prob": round(p, 4),
            "fire_severity_class": SEVERITY_NAMES[severity],
            "fire_cut": p >= self.threshold,
        }

    def score_line(self, coords, step_m=250.0):
        # highest probability along a line, checked every 250 m
        from shapely.geometry import LineString
        points = []
        for lon, lat in coords:
            points.append(self.to_utm.transform(lon, lat))
        line = LineString(points)

        steps = int(np.ceil(line.length / step_m)) + 1
        steps = max(2, steps)
        best = None
        for distance in np.linspace(0.0, line.length, steps):
            point = line.interpolate(distance)
            p = self.sample(point.x, point.y)
            if p is not None and (best is None or p > best):
                best = p
        return best


def noisy_or(*probs):
    # combines probabilities: 1 - (1-a)(1-b)...
    none_happens = 1.0
    for p in probs:
        if p is None:
            p = 0.0
        none_happens = none_happens * (1.0 - float(p))
    return 1.0 - none_happens


def score_assets(region, fire_map):
    result = {"masts": {}, "cells": {}, "power_lines": {}}
    folder = REGIONS_DIR / region

    # masts and cells are points
    for key, file_name in [("masts", "physical_masts.geojson"), ("cells", "cell_points.geojson")]:
        path = folder / file_name
        if not path.exists():
            continue
        with open(path, encoding="utf-8") as f:
            features = json.load(f)["features"]
        for feature in features:
            geometry = feature.get("geometry") or {}
            props = feature.get("properties") or {}
            if geometry.get("type") != "Point":
                continue
            lon, lat = geometry["coordinates"][:2]
            score = fire_map.score_point(lat, lon)
            if score["direct_fire_prob"] is None:
                continue
            flood = props.get("direct_flood_prob") or 0.0
            score["direct_flood_prob"] = flood
            score["p_direct_combined"] = round(noisy_or(flood, score["direct_fire_prob"]), 4)
            result[key][props.get("site_id")] = score

    # power lines and substations
    path = folder / "power_grid_scored.geojson"
    if path.exists():
        from shapely.geometry import shape
        with open(path, encoding="utf-8") as f:
            features = json.load(f)["features"]
        for feature in features:
            geometry = feature.get("geometry") or {}
            props = feature.get("properties") or {}
            kind = geometry.get("type")
            best = None

            if kind in ("Point", "Polygon", "MultiPolygon"):
                # substation: score the middle of it
                center = shape(geometry).centroid
                best = fire_map.score_point(center.y, center.x)["direct_fire_prob"]
            else:
                if kind == "LineString":
                    lines = [geometry["coordinates"]]
                elif kind == "MultiLineString":
                    lines = geometry["coordinates"]
                else:
                    lines = []
                for coords in lines:
                    p = fire_map.score_line(coords)
                    if p is not None and (best is None or p > best):
                        best = p

            if best is None:
                continue
            line_id = str(props.get("osm_id") or props.get("line_id") or props.get("id") or len(result["power_lines"]))
            flood = props.get("power_flood_prob")
            result["power_lines"][line_id] = {
                "power_fire_prob": round(best, 4),
                "fire_cut": best >= fire_map.threshold,
                "power_flood_prob": flood,
                "p_power_combined": round(noisy_or(flood, best), 4),
            }
    return result


def exposure_counts(exposure):
    counts = {}
    for key, name in [("masts", "masts"), ("cells", "cells"), ("power_lines", "power_lines")]:
        in_fire = 0
        for item in exposure[key].values():
            if item.get("fire_cut"):
                in_fire = in_fire + 1
        counts[name + "_scored"] = len(exposure[key])
        counts[name + "_fire_cut"] = in_fire
    return counts


def write_prob_tif(path, prob, transform, crs, tags):
    import rasterio
    profile = {"driver": "GTiff", "height": prob.shape[0], "width": prob.shape[1], "count": 1,
               "dtype": "float32", "crs": crs, "transform": transform, "compress": "deflate",
               "tiled": True, "nodata": -1.0}
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(prob.astype(np.float32), 1)
        string_tags = {}
        for k, v in tags.items():
            string_tags[k] = str(v)
        dst.update_tags(**string_tags)


def rescore_exposure(region, out_dir=REGIONS_DIR):
    # scores the assets again using the saved fire_prob.tif (no download, no model)
    import rasterio
    from services import roads

    folder = out_dir / region
    with rasterio.open(folder / "fire_prob.tif") as ds:
        prob = ds.read(1)
        transform = ds.transform
        crs = str(ds.crs)
        threshold = float(ds.tags().get("threshold", 0.6))

    exposure = score_assets(region, FireMap(prob, transform, crs, threshold))
    (folder / "fire_exposure.json").write_text(json.dumps(exposure, indent=1), encoding="utf-8")

    summary_file = folder / "fire.json"
    if summary_file.exists():
        summary = json.loads(summary_file.read_text(encoding="utf-8"))
        summary["exposure"] = exposure_counts(exposure)
        if out_dir == REGIONS_DIR:
            summary["fire_cut_roads"] = roads.write_fire_cut_roads(region)
        summary_file.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return exposure


# ---------------------------------------------------------------- the whole run

def run_region(region, aoi=None, model=None, progress=no_progress, out_dir=REGIONS_DIR):
    from rasterio.warp import transform_bounds
    from rasterio.windows import from_bounds

    cfg = REGIONS[region]
    if aoi is None:
        aoi = cfg["default_aoi"]
    if aoi not in cfg["aois"]:
        raise ValueError("Unknown AOI " + aoi)
    aoi_name, bbox = cfg["aois"][aoi]
    crs = cfg["crs"]
    start = time.time()

    progress("model", None, "Loading the wildfire U-Net checkpoint")
    if model is None:
        model = FireModel()

    # 1. satellite picture
    t0 = time.time()
    stack, valid, transform, height, width, s2_meta = get_mosaic(cfg, bbox, progress)
    download_time = time.time() - t0

    # 2. run the network
    progress("inference", 0.0, "Building 15-channel input for a " + str(height) + "×" + str(width) + " px grid")
    x, nbr, swir = build_input(stack, model.ch_mean, model.ch_std)
    t0 = time.time()
    prob = model.predict_tiled(x, progress=progress).astype(np.float32)
    del x
    prob[~valid] = 0.0  # no data = no fire
    inference_time = time.time() - t0

    # 3. save the results
    progress("export", None, "Vectorising fire perimeters and severity zones")
    threshold = model.threshold
    severity = severity_of(prob)
    folder = out_dir / region
    folder.mkdir(parents=True, exist_ok=True)

    tags = {"event_code": cfg["event_code"], "aoi": aoi, "threshold": threshold,
            "source_scenes": ",".join(cfg["scenes"]), "forecast_valid_utc": s2_meta["datetime"]}
    write_prob_tif(folder / "fire_prob.tif", prob, transform, crs, tags)

    perimeter = vectorize(prob >= threshold, transform, crs, 0.02, 30.0, {"threshold": threshold})
    if len(perimeter) > 0:
        perimeter = perimeter.to_crs("EPSG:4326")
    zones = make_severity_zones(prob, transform, crs)

    pixel_km2 = PIXEL_SIZE ** 2 / 1e6
    valid_pixels = int(valid.sum())
    fire_pixels = int(((prob >= threshold) & valid).sum())

    severity_area = {}
    for name, number in [("Extreme", 3), ("Moderate", 2), ("Low", 1)]:
        severity_area[name] = round(float(((severity == number) & valid).sum()) * pixel_km2, 2)

    # numbers for every smaller area
    aoi_summary = []
    for code, (name, box) in cfg["aois"].items():
        if code == "EMSR692_ALL":
            continue
        window = from_bounds(*transform_bounds("EPSG:4326", crs, *box), transform=transform)
        row0 = max(0, int(window.row_off))
        col0 = max(0, int(window.col_off))
        row1 = min(height, int(window.row_off + window.height))
        col1 = min(width, int(window.col_off + window.width))
        if row1 <= row0 or col1 <= col0:
            continue
        part = prob[row0:row1, col0:col1]
        aoi_summary.append({
            "aoi": code,
            "aoi_name": name,
            "max_fire_prob": round(float(part.max()), 4),
            "fire_area_km2": round(float((part >= threshold).sum()) * pixel_km2, 2),
            "fire_share": round(float((part >= threshold).mean()), 4),
        })

    # towers, cells and power lines
    fire_map = FireMap(prob, transform, crs, threshold)
    exposure = score_assets(region, fire_map)

    peak_row, peak_col = np.unravel_index(int(np.argmax(prob)), prob.shape)
    peak_lon, peak_lat = fire_map.to_wgs.transform(*(transform * (peak_col + 0.5, peak_row + 0.5)))

    summary = {
        "region": region,
        "event_code": cfg["event_code"],
        "event_name": cfg["event_name"],
        "aoi": aoi,
        "aoi_name": aoi_name,
        "bbox_wgs84": list(bbox),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "imagery_datetime": s2_meta["datetime"],
        "source_scenes": s2_meta["scenes"],
        "scene_cloud_cover": s2_meta.get("cloud_cover"),
        "imagery_source": "Sentinel-2 L2A COGs, Earth Search (AWS Open Data)",
        "model": arch_text(model),
        "inputs": "12 Sentinel-2 bands + aerosol (held at training mean: no Sentinel-5P product fetched) + NBR + SWIR fire ratio",
        "device": str(model.device),
        "crs": crs,
        "resolution_m": PIXEL_SIZE,
        "grid_shape": [height, width],
        "valid_coverage": round(valid_pixels / valid.size, 4),
        "fire_cut_threshold": threshold,
        "severity_thresholds": {"Extreme": EXTREME_LIMIT, "Moderate": MODERATE_LIMIT, "Low": LOW_LIMIT},
        "fire_area_km2": round(fire_pixels * pixel_km2, 2),
        "fire_share": round(fire_pixels / max(valid_pixels, 1), 4),
        "severity_area_km2": severity_area,
        "perimeter_polygons": len(perimeter),
        "max_fire_prob": round(float(prob.max()), 4),
        "peak": {"lat": round(peak_lat, 5), "lon": round(peak_lon, 5), "prob": round(float(prob.max()), 4)},
        "aois": aoi_summary,
        "exposure": exposure_counts(exposure),
    }

    zones.to_file(folder / "fire_zones.geojson", driver="GeoJSON")
    if len(perimeter) > 0:
        perimeter.to_file(folder / "fire_perimeter.geojson", driver="GeoJSON")
    else:
        empty = {"type": "FeatureCollection", "features": []}
        (folder / "fire_perimeter.geojson").write_text(json.dumps(empty))
    (folder / "fire_exposure.json").write_text(json.dumps(exposure, indent=1), encoding="utf-8")

    progress("export", None, "Cutting the road network against the fire perimeter")
    if out_dir == REGIONS_DIR:
        from services import roads
        summary["fire_cut_roads"] = roads.write_fire_cut_roads(region)
    else:
        summary["fire_cut_roads"] = None

    summary["timing_s"] = {
        "download": round(download_time, 1),
        "inference": round(inference_time, 1),
        "total": round(time.time() - start, 1),
    }
    (folder / "fire.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    progress("done", 1.0, "Finished in " + str(summary["timing_s"]["total"]) + " s")
    return summary


def arch_text(model):
    millions = round(model.n_params / 1e6, 1)
    return model.arch + " (" + str(millions) + "M params), Sen2Fire-trained, zero-shot"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--region", default="grecia")
    parser.add_argument("--aoi", help="area code, default is the whole region")
    args = parser.parse_args()

    def show(stage, fraction=None, detail=None):
        if fraction is None:
            percent = ""
        else:
            percent = " " + str(round(fraction * 100)) + "%"
        print("[" + stage + "]" + percent, detail or "", flush=True)

    summary = run_region(args.region, args.aoi, progress=show)
    for key in ["aoi", "fire_area_km2", "fire_share", "severity_area_km2", "perimeter_polygons", "exposure", "timing_s"]:
        print(key, summary[key])


if __name__ == "__main__":
    main()
