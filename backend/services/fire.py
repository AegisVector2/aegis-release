"""
Aegis Vector - wildfire perimeter prediction (Sen2Fire boundary U-Net).

Runs the trained WildfireResNet34ASPPUNet on a real Sentinel-2 L2A mosaic and
writes map layers the backend serves. Mirrors the Colab notebook
(greecefire/firepred.ipynb, cells UDvjGQ0JkynZ / A-B_pmv3rhDa / o_qQ2-X7sFm4):

  1. Fetch the 12 Sen2Fire bands (B1..B9, B8A, B11, B12) for the configured
     same-pass Sentinel-2 L2A tiles from the public Earth Search STAC/COG
     archive (no API key), resampled onto a 30 m UTM grid over the region.
     Reads are decimated so GDAL uses the COG overviews. The mosaic is cached
     on disk, so only the first run downloads anything.
  2. Build the 15 model channels exactly like training: 12 bands, the
     Sentinel-5P aerosol channel, NBR and the SWIR fire ratio. No aerosol
     product is fetched, so (like the notebook) that channel is held at its
     training mean, i.e. it contributes nothing.
  3. Normalise with the checkpoint's ch_mean/ch_std, run 512x512 sliding-window
     inference with 50% overlap blending, threshold at the calibrated 0.60.
  4. Export: fire_prob.tif (float32), fire_zones.geojson (severity polygons),
     fire_perimeter.geojson (p >= threshold), fire_exposure.json (masts, cells
     and power lines scored against the fire map and Noisy-OR fused with their
     flood probability) and fire.json (run summary).

Used by POST /api/regions/{region}/fire/run, and also runnable:
  .venv/bin/python -m services.fire                 # full EMSR692 extent
  .venv/bin/python -m services.fire --aoi EMSR692_AOI03
"""
import argparse
import hashlib
import json
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
WEIGHTS = DATA_DIR / "model" / "fire" / "sen2fire_boundary_unet.pt"
CACHE_DIR = DATA_DIR / "cache" / "fire"
REGIONS_DIR = DATA_DIR / "regions"

STAC_ITEM = "https://earth-search.aws.element84.com/v1/collections/sentinel-2-l2a/items/{}"
# Sen2Fire 12-band order: B1, B2, B3, B4, B5, B6, B7, B8, B8A, B9, B11, B12
S2_ASSET_KEYS = [
    "coastal", "blue", "green", "red", "rededge1", "rededge2", "rededge3",
    "nir", "nir08", "nir09", "swir16", "swir22",
]
TARGET_RES = 30.0
SEVERITY = [(0.75, 3, "Extreme"), (0.50, 2, "Moderate"), (0.25, 1, "Low")]
SEVERITY_LABELS = {0: "None", 1: "Low", 2: "Moderate", 3: "Extreme"}

REGIONS = {
    "grecia": {
        "event_code": "GR_EMSR692_THESSALY_WILDFIRE_20230727",
        "event_name": "Thessaly wildfire season, Sentinel-2 pass of 27 Jul 2023",
        "crs": "EPSG:32634",
        # Same 5-tile, same-pass Sentinel-2A overpass the notebook used.
        "scenes": [
            "S2A_34SEJ_20230727_0_L2A", "S2A_34SFJ_20230727_0_L2A", "S2A_34SGJ_20230727_0_L2A",
            "S2A_34TEK_20230727_0_L2A", "S2A_34TFK_20230727_0_L2A",
        ],
        # Copernicus EMSR692 AOI bounding boxes (min_lon, min_lat, max_lon, max_lat).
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

os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
os.environ.setdefault("CPL_VSIL_CURL_ALLOWED_EXTENSIONS", ".tif")
os.environ.setdefault("GDAL_HTTP_MULTIPLEX", "YES")
os.environ.setdefault("GDAL_HTTP_MERGE_CONSECUTIVE_RANGES", "YES")
os.environ.setdefault("GDAL_HTTP_MAX_RETRY", "4")
os.environ.setdefault("GDAL_HTTP_RETRY_DELAY", "2")


def _noop(stage, fraction=None, detail=None):
    pass


# --------------------------------------------------------------------------- model
def build_model(in_ch=15):
    """WildfireResNet34ASPPUNet, identical layer layout to the training notebook."""
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
    from torchvision.models import resnet34

    class ASPP(nn.Module):
        def __init__(self, in_c, out_c, rates=(1, 2, 4, 8)):
            super().__init__()
            self.branches = nn.ModuleList([
                nn.Sequential(
                    nn.Conv2d(in_c, out_c, 1 if r == 1 else 3, padding=0 if r == 1 else r, dilation=r, bias=False),
                    nn.BatchNorm2d(out_c), nn.SiLU(inplace=True),
                ) for r in rates
            ])
            self.global_pool = nn.Sequential(
                nn.AdaptiveAvgPool2d(1), nn.Conv2d(in_c, out_c, 1, bias=False),
                nn.BatchNorm2d(out_c), nn.SiLU(inplace=True),
            )
            self.proj = nn.Sequential(
                nn.Conv2d(out_c * (len(rates) + 1), out_c, 1, bias=False),
                nn.BatchNorm2d(out_c), nn.SiLU(inplace=True), nn.Dropout2d(0.2),
            )

        def forward(self, x):
            h, w = x.shape[2:]
            feats = [b(x) for b in self.branches]
            feats.append(F.interpolate(self.global_pool(x), size=(h, w), mode="bilinear", align_corners=False))
            return self.proj(torch.cat(feats, dim=1))

    class AttentionGate(nn.Module):
        def __init__(self, g_ch, x_ch, inter_ch):
            super().__init__()
            self.Wg = nn.Sequential(nn.Conv2d(g_ch, inter_ch, 1, bias=False), nn.BatchNorm2d(inter_ch))
            self.Wx = nn.Sequential(nn.Conv2d(x_ch, inter_ch, 1, bias=False), nn.BatchNorm2d(inter_ch))
            self.psi = nn.Sequential(nn.SiLU(inplace=True), nn.Conv2d(inter_ch, 1, 1), nn.Sigmoid())

        def forward(self, g, x):
            return x * self.psi(self.Wg(g) + self.Wx(x))

    class DecoderBlock(nn.Module):
        def __init__(self, in_c, skip_c, out_c):
            super().__init__()
            self.att = AttentionGate(in_c, skip_c, max(out_c // 2, 16))
            self.conv = nn.Sequential(
                nn.Conv2d(in_c + skip_c, out_c, 3, padding=1, bias=False), nn.BatchNorm2d(out_c), nn.SiLU(inplace=True),
                nn.Conv2d(out_c, out_c, 3, padding=1, bias=False), nn.BatchNorm2d(out_c), nn.SiLU(inplace=True),
            )

        def forward(self, x, skip):
            x = F.interpolate(x, size=skip.shape[2:], mode="bilinear", align_corners=False)
            return self.conv(torch.cat([x, self.att(x, skip)], dim=1))

    class WildfireResNet34ASPPUNet(nn.Module):
        def __init__(self):
            super().__init__()
            backbone = resnet34(weights=None)
            conv1 = nn.Conv2d(in_ch, 64, kernel_size=7, stride=2, padding=3, bias=False)
            self.stem = nn.Sequential(conv1, backbone.bn1, backbone.relu)
            self.maxpool = backbone.maxpool
            self.enc1, self.enc2 = backbone.layer1, backbone.layer2
            self.enc3, self.enc4 = backbone.layer3, backbone.layer4
            self.aspp = ASPP(512, 256)
            self.dec3 = DecoderBlock(256, 256, 192)
            self.dec2 = DecoderBlock(192, 128, 128)
            self.dec1 = DecoderBlock(128, 64, 64)
            self.dec0 = DecoderBlock(64, 64, 48)
            self.head = nn.Sequential(
                nn.Conv2d(48, 32, 3, padding=1, bias=False), nn.BatchNorm2d(32), nn.SiLU(inplace=True),
                nn.Conv2d(32, 1, 1),
            )

        def forward(self, x):
            h, w = x.shape[2:]
            s0 = self.stem(x)
            e1 = self.enc1(self.maxpool(s0))
            e2 = self.enc2(e1)
            e3 = self.enc3(e2)
            e4 = self.enc4(e3)
            d3 = self.dec3(self.aspp(e4), e3)
            d2 = self.dec2(d3, e2)
            d1 = self.dec1(d2, e1)
            d0 = self.dec0(d1, s0)
            return F.interpolate(self.head(d0), size=(h, w), mode="bilinear", align_corners=False)

    return WildfireResNet34ASPPUNet()


class FireModel:
    def __init__(self, weights=WEIGHTS):
        import torch
        if not Path(weights).exists():
            raise FileNotFoundError(f"Fire model checkpoint not found at {weights}")
        ckpt = torch.load(weights, map_location="cpu", weights_only=False)
        self.in_ch = int(ckpt.get("in_ch", 15))
        self.model = build_model(self.in_ch)
        self.model.load_state_dict(ckpt["model_state_dict"])
        self.model.eval()
        self.ch_mean = np.asarray(ckpt["ch_mean"], dtype=np.float32)
        self.ch_std = np.asarray(ckpt["ch_std"], dtype=np.float32)
        self.threshold = float(ckpt.get("fire_cut_threshold", 0.60))
        self.arch = ckpt.get("arch", "WildfireResNet34ASPPUNet")
        self.n_params = sum(p.numel() for p in self.model.parameters())
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.model.to(self.device)

    def predict_tiled(self, x_norm, tile=512, stride=256, batch_size=4, progress=_noop):
        """Sliding-window inference with 50% overlap blending (notebook: predict_tiled_raster)."""
        import torch
        _, H, W = x_norm.shape
        pad_h, pad_w = max(0, tile - H), max(0, tile - W)
        x_pad = np.pad(x_norm, ((0, 0), (0, pad_h), (0, pad_w)), mode="reflect") if (pad_h or pad_w) else x_norm
        _, Hp, Wp = x_pad.shape
        prob_sum = np.zeros((Hp, Wp), dtype=np.float32)
        weight_sum = np.zeros((Hp, Wp), dtype=np.float32)
        ys = sorted(set(list(range(0, Hp - tile + 1, stride)) + [Hp - tile]))
        xs = sorted(set(list(range(0, Wp - tile + 1, stride)) + [Wp - tile]))
        coords = [(y0, x0) for y0 in ys for x0 in xs]
        with torch.inference_mode():
            for i in range(0, len(coords), batch_size):
                batch = coords[i:i + batch_size]
                patches = np.stack([x_pad[:, y0:y0 + tile, x0:x0 + tile] for y0, x0 in batch])
                probs = torch.sigmoid(self.model(torch.from_numpy(patches).to(self.device))).squeeze(1).cpu().numpy()
                for (y0, x0), p in zip(batch, probs):
                    prob_sum[y0:y0 + tile, x0:x0 + tile] += p
                    weight_sum[y0:y0 + tile, x0:x0 + tile] += 1.0
                progress("inference", min(1.0, (i + len(batch)) / len(coords)),
                         f"{i + len(batch)}/{len(coords)} tiles of 512×512 px")
        return (prob_sum / np.maximum(weight_sum, 1.0))[:H, :W]


# --------------------------------------------------------------------------- data
def target_grid(bbox_wgs84, crs):
    from rasterio.transform import from_origin
    from rasterio.warp import transform_bounds
    minx, miny, maxx, maxy = transform_bounds("EPSG:4326", crs, *bbox_wgs84)
    # Snap to the 30 m lattice so repeated runs share the same pixels.
    minx, miny = np.floor(minx / TARGET_RES) * TARGET_RES, np.floor(miny / TARGET_RES) * TARGET_RES
    maxx, maxy = np.ceil(maxx / TARGET_RES) * TARGET_RES, np.ceil(maxy / TARGET_RES) * TARGET_RES
    width, height = int((maxx - minx) / TARGET_RES), int((maxy - miny) / TARGET_RES)
    return from_origin(minx, maxy, TARGET_RES, TARGET_RES), height, width, (minx, miny, maxx, maxy)


def fetch_stac(scene_ids):
    items = []
    for sid in scene_ids:
        with urllib.request.urlopen(STAC_ITEM.format(sid), timeout=30) as res:
            items.append(json.load(res))
    return items


def _read_band_tile(href, offset_negative, bounds, transform, height, width, crs):
    """Read one band of one tile onto its overlap with the target grid (decimated -> COG overviews)."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.warp import transform_bounds
    from rasterio.windows import Window, from_bounds

    minx, miny, maxx, maxy = bounds
    with rasterio.open(href) as src:
        tb = transform_bounds(src.crs, crs, *src.bounds)
        ix0, iy0, ix1, iy1 = max(minx, tb[0]), max(miny, tb[1]), min(maxx, tb[2]), min(maxy, tb[3])
        if ix1 <= ix0 or iy1 <= iy0:
            return None
        dst_win = from_bounds(ix0, iy0, ix1, iy1, transform=transform).round_offsets().round_lengths()
        r0, c0 = max(0, int(dst_win.row_off)), max(0, int(dst_win.col_off))
        r1, c1 = min(height, r0 + int(dst_win.height)), min(width, c0 + int(dst_win.width))
        if r1 <= r0 or c1 <= c0:
            return None
        sub_tf = rasterio.windows.transform(Window(c0, r0, c1 - c0, r1 - r0), transform)
        x0, y1 = sub_tf * (0, 0)
        x1, y0 = sub_tf * (c1 - c0, r1 - r0)
        if str(src.crs) == crs:
            src_win = from_bounds(x0, y0, x1, y1, transform=src.transform)
            buf = src.read(1, window=src_win, out_shape=(r1 - r0, c1 - c0), boundless=True, fill_value=0,
                           resampling=Resampling.average).astype(np.float32)
        else:  # different UTM zone: warp (slower, not needed for the configured tiles)
            from rasterio.warp import reproject
            buf = np.zeros((r1 - r0, c1 - c0), dtype=np.float32)
            reproject(rasterio.band(src, 1), buf, src_transform=src.transform, src_crs=src.crs, src_nodata=0,
                      dst_transform=sub_tf, dst_crs=crs, dst_nodata=0, resampling=Resampling.average)
    valid = buf > 0
    if offset_negative:  # processing baseline >= 04.00 stores reflectance*10000 + 1000
        buf[valid] = np.maximum(buf[valid] - 1000.0, 0.0)
    return r0, r1, c0, c1, buf, valid


def fetch_mosaic(region_cfg, bbox, progress=_noop, workers=12):
    """12-band 30 m mosaic (uint16 reflectance*10000) + valid mask, cached on disk."""
    crs = region_cfg["crs"]
    transform, height, width, bounds = target_grid(bbox, crs)
    key = hashlib.sha1(json.dumps([region_cfg["scenes"], [round(v, 4) for v in bbox], crs, TARGET_RES])
                       .encode()).hexdigest()[:16]
    cache = CACHE_DIR / f"s2_mosaic_{key}.npz"
    if cache.exists():
        progress("download", 1.0, "Sentinel-2 mosaic loaded from local cache")
        with np.load(cache) as d:
            return d["stack"].astype(np.float32), d["valid"], transform, height, width, json.loads(str(d["meta"]))

    progress("download", 0.0, "Fetching Sentinel-2 STAC metadata (Earth Search)")
    items = fetch_stac(region_cfg["scenes"])
    jobs = []
    for b, asset_key in enumerate(S2_ASSET_KEYS):
        for item in items:
            asset = item["assets"][asset_key]
            offset = (asset.get("raster:bands") or [{}])[0].get("offset", 0.0) or 0.0
            jobs.append((b, asset["href"], offset < 0))

    band_sum = np.zeros((12, height, width), dtype=np.float32)
    band_cnt = np.zeros((12, height, width), dtype=np.uint8)
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futures = {ex.submit(_read_band_tile, href, neg, bounds, transform, height, width, crs): b
                   for b, href, neg in jobs}
        from concurrent.futures import as_completed
        for fut in as_completed(futures):
            b = futures[fut]
            res = fut.result()
            if res is not None:
                r0, r1, c0, c1, buf, valid = res
                band_sum[b, r0:r1, c0:c1][valid] += buf[valid]
                band_cnt[b, r0:r1, c0:c1][valid] += 1
            done += 1
            progress("download", done / len(jobs), f"{done}/{len(jobs)} band reads ({len(items)} tiles × 12 bands)")

    stack = np.where(band_cnt > 0, band_sum / np.maximum(band_cnt, 1), 0.0).astype(np.float32)
    valid = (band_cnt > 0).all(axis=0)
    meta = {
        "scenes": region_cfg["scenes"],
        "datetime": items[1 if len(items) > 1 else 0]["properties"]["datetime"],
        "cloud_cover": {it["id"]: it["properties"].get("eo:cloud_cover") for it in items},
    }
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(cache, stack=np.clip(stack, 0, 65535).astype(np.uint16), valid=valid, meta=json.dumps(meta))
    return stack, valid, transform, height, width, meta


def build_input(stack, ch_mean, ch_std):
    """15 channels exactly as in training: 12 bands + aerosol + NBR + SWIR fire ratio."""
    b8, b11, b12 = stack[7], stack[10], stack[11]
    nbr = (b8 - b12) / (b8 + b12 + 1e-5)
    swir = (b12 - b11) / (b12 + b11 + 1e-5)
    aerosol = np.full(stack.shape[1:], ch_mean[12], dtype=np.float32)  # no S5P product: training mean
    x = np.concatenate([stack, aerosol[None], nbr[None], swir[None]], axis=0)
    x -= ch_mean[:, None, None]
    x /= ch_std[:, None, None]
    return x.astype(np.float32), nbr, swir


def severity_of(prob):
    sev = np.zeros(prob.shape, dtype=np.uint8)
    for cut, cls, _ in reversed(SEVERITY):
        sev[prob >= cut] = cls
    return sev


# --------------------------------------------------------------------------- export
def vectorize(mask, transform, crs, min_area_km2, simplify_m, props=None):
    import geopandas as gpd
    from rasterio.features import shapes
    from shapely.geometry import shape
    rows = []
    for geom, _ in shapes(mask.astype(np.uint8), mask=mask, transform=transform):
        poly = shape(geom)
        area = poly.area / 1e6
        if area >= min_area_km2:
            rows.append({"geometry": poly.simplify(simplify_m, preserve_topology=True),
                         "area_km2": round(area, 4), **(props or {})})
    if not rows:
        return gpd.GeoDataFrame(columns=["geometry", "area_km2", *(props or {})], geometry="geometry", crs=crs)
    return gpd.GeoDataFrame(rows, crs=crs)


def severity_zones(prob, transform, crs, threshold):
    """Nested severity polygons (each class includes the stronger ones) at 60 m for a light map layer."""
    import geopandas as gpd
    from affine import Affine
    h, w = (prob.shape[0] // 2) * 2, (prob.shape[1] // 2) * 2
    p2 = prob[:h, :w].reshape(h // 2, 2, w // 2, 2).max(axis=(1, 3))
    tf2 = transform * Affine.scale(2)
    parts = []
    for cut, cls, label in reversed(SEVERITY):
        g = vectorize(p2 >= cut, tf2, crs, 0.05, 45.0, {"severity": label, "severity_class": cls, "min_prob": cut})
        parts.append(g)
    zones = gpd.GeoDataFrame(pd_concat(parts), crs=crs)
    return zones.to_crs("EPSG:4326")


def pd_concat(frames):
    import pandas as pd
    frames = [f for f in frames if len(f)]
    return pd.concat(frames, ignore_index=True) if frames else frames


class FireRaster:
    """Point/corridor scoring on the exported probability grid (notebook: AegisFirePredictor)."""

    def __init__(self, prob, transform, crs, threshold):
        from pyproj import Transformer
        self.prob, self.transform, self.crs, self.threshold = prob, transform, crs, threshold
        self.to_utm = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        self.to_wgs = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
        self.inv = ~transform

    def sample(self, x, y, radius_px=1):
        col, row = self.inv * (x, y)
        row, col = int(row), int(col)
        H, W = self.prob.shape
        if not (0 <= row < H and 0 <= col < W):
            return None
        win = self.prob[max(0, row - radius_px):row + radius_px + 1, max(0, col - radius_px):col + radius_px + 1]
        return float(win.max())

    def score_point(self, lat, lon):
        x, y = self.to_utm.transform(lon, lat)
        p = self.sample(x, y)
        if p is None:
            return {"direct_fire_prob": None, "fire_severity_class": "Outside fire grid", "fire_cut": False}
        return {"direct_fire_prob": round(p, 4), "fire_severity_class": SEVERITY_LABELS[int(severity_of(np.array(p)))],
                "fire_cut": p >= self.threshold}

    def score_line(self, coords_lonlat, step_m=250.0):
        from shapely.geometry import LineString
        line = LineString([self.to_utm.transform(lon, lat) for lon, lat in coords_lonlat])
        n = max(2, int(np.ceil(line.length / step_m)) + 1)
        best = None
        for d in np.linspace(0.0, line.length, n):
            pt = line.interpolate(d)
            p = self.sample(pt.x, pt.y)
            if p is not None and (best is None or p > best):
                best = p
        return best


def noisy_or(*probs):
    q = 1.0
    for p in probs:
        q *= 1.0 - float(p or 0.0)
    return 1.0 - q


def score_assets(region, raster):
    """Score masts, cells and power lines against the fire map and fuse with their flood risk."""
    out = {"masts": {}, "cells": {}, "power_lines": {}}
    rdir = REGIONS_DIR / region
    for key, fname in (("masts", "physical_masts.geojson"), ("cells", "cell_points.geojson")):
        path = rdir / fname
        if not path.exists():
            continue
        for f in json.loads(path.read_text(encoding="utf-8"))["features"]:
            g, pr = f.get("geometry") or {}, f.get("properties") or {}
            if g.get("type") != "Point":
                continue
            lon, lat = g["coordinates"][:2]
            s = raster.score_point(lat, lon)
            if s["direct_fire_prob"] is None:
                continue
            flood = pr.get("direct_flood_prob") or 0.0
            out[key][pr.get("site_id")] = {
                **s, "direct_flood_prob": flood,
                "p_direct_combined": round(noisy_or(flood, s["direct_fire_prob"]), 4),
            }
    grid = rdir / "power_grid_scored.geojson"
    if grid.exists():
        for f in json.loads(grid.read_text(encoding="utf-8"))["features"]:
            g, pr = f.get("geometry") or {}, f.get("properties") or {}
            kind = g.get("type")
            best = None
            if kind in ("Point", "Polygon", "MultiPolygon"):  # substations: score the site itself
                from shapely.geometry import shape
                c = shape(g).centroid
                best = raster.score_point(c.y, c.x)["direct_fire_prob"]
            else:
                lines = [g["coordinates"]] if kind == "LineString" else (
                    g["coordinates"] if kind == "MultiLineString" else [])
                for coords in lines:
                    p = raster.score_line(coords)
                    if p is not None and (best is None or p > best):
                        best = p
            if best is None:
                continue
            lid = str(pr.get("osm_id") or pr.get("line_id") or pr.get("id") or len(out["power_lines"]))
            out["power_lines"][lid] = {
                "power_fire_prob": round(best, 4), "fire_cut": best >= raster.threshold,
                "power_flood_prob": pr.get("power_flood_prob"),
                "p_power_combined": round(noisy_or(pr.get("power_flood_prob"), best), 4),
            }
    return out


def rescore_exposure(region, out_dir=REGIONS_DIR):
    """Re-score assets against the stored fire_prob.tif (no imagery download or inference)."""
    import rasterio
    rdir = out_dir / region
    with rasterio.open(rdir / "fire_prob.tif") as ds:
        prob, transform, crs = ds.read(1), ds.transform, str(ds.crs)
        thr = float(ds.tags().get("threshold", 0.6))
    exposure = score_assets(region, FireRaster(prob, transform, crs, thr))
    (rdir / "fire_exposure.json").write_text(json.dumps(exposure, indent=1), encoding="utf-8")
    summary_path = rdir / "fire.json"
    if summary_path.exists():
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        summary["exposure"] = exposure_counts(exposure)
        from services import roads
        summary["fire_cut_roads"] = roads.write_fire_cut_roads(region) if out_dir == REGIONS_DIR else None
        summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return exposure


def exposure_counts(exposure):
    def count(group):
        return sum(1 for v in exposure[group].values() if v.get("fire_cut"))
    return {
        "masts_scored": len(exposure["masts"]), "masts_fire_cut": count("masts"),
        "cells_scored": len(exposure["cells"]), "cells_fire_cut": count("cells"),
        "power_lines_scored": len(exposure["power_lines"]), "power_lines_fire_cut": count("power_lines"),
    }


def write_prob_tif(path, prob, transform, crs, tags):
    import rasterio
    profile = {"driver": "GTiff", "height": prob.shape[0], "width": prob.shape[1], "count": 1, "dtype": "float32",
               "crs": crs, "transform": transform, "compress": "deflate", "tiled": True, "nodata": -1.0}
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(prob.astype(np.float32), 1)
        dst.update_tags(**{k: str(v) for k, v in tags.items()})


# --------------------------------------------------------------------------- run
def run_region(region, aoi=None, model=None, progress=_noop, out_dir=REGIONS_DIR):
    cfg = REGIONS[region]
    aoi = aoi or cfg["default_aoi"]
    if aoi not in cfg["aois"]:
        raise ValueError(f"Unknown AOI {aoi}")
    aoi_name, bbox = cfg["aois"][aoi]
    crs = cfg["crs"]
    t_start = time.time()

    progress("model", None, "Loading the wildfire U-Net checkpoint")
    model = model or FireModel()

    t0 = time.time()
    stack, valid, transform, height, width, s2meta = fetch_mosaic(cfg, bbox, progress)
    t_download = time.time() - t0

    progress("inference", 0.0, f"Building 15-channel input for a {height}×{width} px grid")
    x_norm, nbr, swir = build_input(stack, model.ch_mean, model.ch_std)
    t0 = time.time()
    prob = model.predict_tiled(x_norm, progress=progress).astype(np.float32)
    del x_norm
    prob[~valid] = 0.0
    t_infer = time.time() - t0

    progress("export", None, "Vectorising fire perimeters and severity zones")
    thr = model.threshold
    sev = severity_of(prob)
    rdir = out_dir / region
    rdir.mkdir(parents=True, exist_ok=True)
    tags = {"event_code": cfg["event_code"], "aoi": aoi, "threshold": thr, "source_scenes": ",".join(cfg["scenes"]),
            "forecast_valid_utc": s2meta["datetime"]}
    write_prob_tif(rdir / "fire_prob.tif", prob, transform, crs, tags)

    perim = vectorize(prob >= thr, transform, crs, 0.02, 30.0, {"threshold": thr})
    perim_wgs = perim.to_crs("EPSG:4326") if len(perim) else perim
    zones = severity_zones(prob, transform, crs, thr)

    px_km2 = TARGET_RES ** 2 / 1e6
    valid_px = int(valid.sum())
    sev_area = {label: round(float(((sev == cls) & valid).sum()) * px_km2, 2) for _, cls, label in SEVERITY}
    aoi_summary = []
    from rasterio.warp import transform_bounds
    from rasterio.windows import from_bounds
    for code, (name, bb) in cfg["aois"].items():
        if code == "EMSR692_ALL":
            continue
        try:
            w = from_bounds(*transform_bounds("EPSG:4326", crs, *bb), transform=transform)
        except Exception:
            continue
        r0, c0 = max(0, int(w.row_off)), max(0, int(w.col_off))
        r1, c1 = min(height, int(w.row_off + w.height)), min(width, int(w.col_off + w.width))
        if r1 <= r0 or c1 <= c0:
            continue
        sub = prob[r0:r1, c0:c1]
        aoi_summary.append({"aoi": code, "aoi_name": name, "max_fire_prob": round(float(sub.max()), 4),
                            "fire_area_km2": round(float((sub >= thr).sum()) * px_km2, 2),
                            "fire_share": round(float((sub >= thr).mean()), 4)})

    raster = FireRaster(prob, transform, crs, thr)
    exposure = score_assets(region, raster)
    py, px = np.unravel_index(int(np.argmax(prob)), prob.shape)
    peak_lon, peak_lat = raster.to_wgs.transform(*(transform * (px + 0.5, py + 0.5)))

    summary = {
        "region": region,
        "event_code": cfg["event_code"],
        "event_name": cfg["event_name"],
        "aoi": aoi,
        "aoi_name": aoi_name,
        "bbox_wgs84": list(bbox),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "imagery_datetime": s2meta["datetime"],
        "source_scenes": s2meta["scenes"],
        "scene_cloud_cover": s2meta.get("cloud_cover"),
        "imagery_source": "Sentinel-2 L2A COGs, Earth Search (AWS Open Data)",
        "model": f"{model.arch} ({model.n_params / 1e6:.1f}M params), Sen2Fire-trained, zero-shot",
        "inputs": "12 Sentinel-2 bands + aerosol (held at training mean: no Sentinel-5P product fetched) + NBR + SWIR fire ratio",
        "device": str(model.device),
        "crs": crs,
        "resolution_m": TARGET_RES,
        "grid_shape": [height, width],
        "valid_coverage": round(valid_px / valid.size, 4),
        "fire_cut_threshold": thr,
        "severity_thresholds": {label: cut for cut, _, label in SEVERITY},
        "fire_area_km2": round(float(((prob >= thr) & valid).sum()) * px_km2, 2),
        "fire_share": round(float(((prob >= thr) & valid).sum()) / max(valid_px, 1), 4),
        "severity_area_km2": sev_area,
        "perimeter_polygons": int(len(perim_wgs)),
        "max_fire_prob": round(float(prob.max()), 4),
        "peak": {"lat": round(peak_lat, 5), "lon": round(peak_lon, 5), "prob": round(float(prob.max()), 4)},
        "aois": aoi_summary,
        "exposure": exposure_counts(exposure),
        "timing_s": {"download": round(t_download, 1), "inference": round(t_infer, 1),
                     "total": round(time.time() - t_start, 1)},
    }

    zones.to_file(rdir / "fire_zones.geojson", driver="GeoJSON")
    if len(perim_wgs):
        perim_wgs.to_file(rdir / "fire_perimeter.geojson", driver="GeoJSON")
    else:
        (rdir / "fire_perimeter.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": []}))
    (rdir / "fire_exposure.json").write_text(json.dumps(exposure, indent=1), encoding="utf-8")
    progress("export", None, "Cutting the road network against the fire perimeter")
    from services import roads
    summary["fire_cut_roads"] = roads.write_fire_cut_roads(region) if out_dir == REGIONS_DIR else None
    (rdir / "fire.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    progress("done", 1.0, f"Finished in {summary['timing_s']['total']} s")
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--region", default="grecia", choices=sorted(REGIONS))
    ap.add_argument("--aoi", help="AOI code (default: the region's full extent)")
    args = ap.parse_args()

    def progress(stage, fraction=None, detail=None):
        pct = "" if fraction is None else f" {fraction:5.1%}"
        print(f"[{stage}]{pct} {detail or ''}", flush=True)

    s = run_region(args.region, args.aoi, progress=progress)
    print(json.dumps({k: s[k] for k in ("aoi", "fire_area_km2", "fire_share", "severity_area_km2",
                                        "perimeter_polygons", "exposure", "timing_s")}, indent=2))


if __name__ == "__main__":
    main()
