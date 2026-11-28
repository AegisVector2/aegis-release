#!/usr/bin/env python3
"""Build event-specific tower feature tables from local geospatial sources.

The script deliberately leaves damage, outage, and repair labels unknown unless
the source includes an observed flood extent. Pixels outside a mapping AOI are
unknown, not negative examples.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Iterable

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.warp import transform
from shapely.geometry import Point

OPENCELLID_COLUMNS = [
    "radio", "mcc", "net", "area", "cell", "unit", "lon", "lat", "range",
    "samples", "changeable", "created", "updated", "averageSignal",
]


def read_towers(path: Path) -> gpd.GeoDataFrame:
    """Read OpenCelliD headerless CSV (optionally gzipped) or a vector file."""
    suffixes = "".join(path.suffixes).lower()
    if suffixes.endswith(".csv") or suffixes.endswith(".csv.gz"):
        frame = pd.read_csv(path, header=None, names=OPENCELLID_COLUMNS, compression="infer")
        frame["lon"] = pd.to_numeric(frame["lon"], errors="coerce")
        frame["lat"] = pd.to_numeric(frame["lat"], errors="coerce")
        frame = frame.dropna(subset=["lon", "lat"])
        frame = frame[frame.lon.between(-180, 180) & frame.lat.between(-90, 90)].copy()
        frame["site_id"] = frame.apply(
            lambda r: f"{r.get('mcc','')}:{r.get('net','')}:{r.get('area','')}:{r.get('cell','')}:{r.get('unit','')}",
            axis=1,
        )
        return gpd.GeoDataFrame(frame, geometry=gpd.points_from_xy(frame.lon, frame.lat), crs="EPSG:4326")
    sites = gpd.read_file(path)
    if sites.crs is None:
        raise ValueError(f"Tower layer has no CRS: {path}")
    sites = sites.to_crs("EPSG:4326")
    if "site_id" not in sites:
        sites["site_id"] = sites.index.astype(str)
    if not sites.geometry.geom_type.isin(["Point", "MultiPoint"]).all():
        sites["geometry"] = sites.geometry.representative_point()
    return sites


def read_vector(path: Path, layer: str | None) -> gpd.GeoDataFrame:
    data = gpd.read_file(path, layer=layer) if layer else gpd.read_file(path)
    if data.crs is None:
        raise ValueError(f"Vector layer has no CRS: {path} {layer or ''}")
    return data.to_crs("EPSG:4326")


def raster_samples(paths: Iterable[Path], points: gpd.GeoDataFrame, prefix: str) -> pd.DataFrame:
    """Sample one or more rasters; use the first valid pixel in listed order."""
    out = pd.DataFrame(index=points.index)
    values = np.full(len(points), np.nan, dtype=float)
    names = np.full(len(points), "", dtype=object)
    for path in paths:
        with rasterio.open(path) as ds:
            coords = points.geometry
            xs, ys = transform("EPSG:4326", ds.crs, [p.x for p in coords], [p.y for p in coords])
            samples = np.array([v[0] for v in ds.sample(zip(xs, ys), masked=True)], dtype=float)
            if ds.nodata is not None:
                samples[samples == ds.nodata] = np.nan
            take = np.isnan(values) & np.isfinite(samples)
            values[take] = samples[take]
            names[take] = path.name
    out[f"{prefix}_value"] = values
    out[f"{prefix}_source"] = pd.Series(names, index=points.index).replace("", pd.NA)
    return out


def make_event(args: argparse.Namespace) -> tuple[gpd.GeoDataFrame, dict]:
    sites = read_towers(args.towers)
    sites = sites.reset_index(drop=True)
    n_sites = len(sites)
    result = sites.copy()
    result["event_code"] = args.event_code
    result["event_date"] = args.event_date
    result["flood_label"] = pd.Series(pd.NA, index=result.index, dtype="Int64")
    result["flood_class"] = pd.NA
    result["mapping_coverage"] = False

    if args.coverage:
        coverage = read_vector(args.coverage, args.coverage_layer)
        coverage_geom = coverage.geometry.union_all()
        result["mapping_coverage"] = result.geometry.intersects(coverage_geom)
        result.loc[result.mapping_coverage, "flood_label"] = 0
    if args.flood:
        flood = read_vector(args.flood, args.flood_layer)
        flood = flood[flood.geometry.notna() & ~flood.geometry.is_empty]
        if not flood.empty:
            # Keep the source's class/depth classification where available.
            class_col = next((c for c in flood.columns if any(k in c.lower() for k in ("class", "depth", "severity", "code"))), None)
            flood_geom = flood.geometry.union_all()
            hits = result.geometry.intersects(flood_geom)
            result.loc[hits, "flood_label"] = 1
            if class_col:
                joined = gpd.sjoin(result.loc[hits, ["geometry"]], flood[[class_col, "geometry"]], how="left", predicate="intersects")
                first = joined[~joined.index.duplicated(keep="first")][class_col]
                result.loc[first.index, "flood_class"] = first.astype(str)
            if not args.coverage:
                # Flood observations alone define positive labels, not negatives.
                result["mapping_coverage"] = hits

    for prefix, files in (("rainfall", args.rainfall), ("forecast_precip", args.forecast_rainfall), ("elevation", args.dem), ("population", args.population), ("egms", args.egms)):
        if files:
            result = result.join(raster_samples(files, result, prefix))
    if args.flood_depth:
        result = result.join(raster_samples(args.flood_depth, result, "flood_depth"))

    # Keep labels and predictors distinct for downstream leakage control.
    if "flood_depth_value" in result:
        result["flood_depth_value"] = result["flood_depth_value"].where(result.flood_label.eq(1))
    positive = int(result.flood_label.eq(1).sum())
    negative = int(result.flood_label.eq(0).sum())
    report = {
        "event_code": args.event_code,
        "event_date": args.event_date,
        "tower_rows": n_sites,
        "label_positive_flood": positive,
        "label_negative_inside_coverage": negative,
        "label_unknown_outside_coverage": int(result.flood_label.isna().sum()),
        "feature_missing_counts": {c: int(result[c].isna().sum()) for c in result.columns if c.endswith("_value")},
        "sources": {"towers": str(args.towers), "flood": str(args.flood) if args.flood else None, "coverage": str(args.coverage) if args.coverage else None,
                    "rainfall": [str(p) for p in args.rainfall], "forecast_rainfall": [str(p) for p in args.forecast_rainfall],
                    "dem": [str(p) for p in args.dem], "population": [str(p) for p in args.population], "egms": [str(p) for p in args.egms]},
        "target_warning": "Flood exposure labels are not observed tower outage, damage, severity, or repair-resource labels.",
    }
    return result, report


def cli() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--towers", required=True, type=Path)
    p.add_argument("--flood", type=Path, help="Observed/modelled flood polygon layer")
    p.add_argument("--flood-layer")
    p.add_argument("--coverage", type=Path, help="AOI in which mapped non-flood sites may be labeled zero")
    p.add_argument("--coverage-layer")
    p.add_argument("--flood-depth", action="append", type=Path, default=[])
    p.add_argument("--rainfall", action="append", type=Path, default=[])
    p.add_argument("--forecast-rainfall", action="append", type=Path, default=[])
    p.add_argument("--dem", action="append", type=Path, default=[])
    p.add_argument("--population", action="append", type=Path, default=[])
    p.add_argument("--egms", action="append", type=Path, default=[])
    p.add_argument("--event-code", required=True)
    p.add_argument("--event-date", required=True, help="ISO date (YYYY-MM-DD)")
    p.add_argument("--out", required=True, type=Path)
    return p


def main() -> None:
    args = cli().parse_args()
    for path in [args.towers, *args.rainfall, *args.forecast_rainfall, *args.dem, *args.population, *args.egms, *args.flood_depth]:
        if not path.exists():
            raise FileNotFoundError(path)
    if args.flood and not args.flood.exists():
        raise FileNotFoundError(args.flood)
    if args.coverage and not args.coverage.exists():
        raise FileNotFoundError(args.coverage)
    table, report = make_event(args)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    table.to_parquet(args.out, index=False)
    report_path = args.out.with_suffix(".report.json")
    report_path.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    print(f"Wrote {len(table)} rows to {args.out} and {report_path}")


if __name__ == "__main__":
    main()
