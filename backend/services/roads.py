"""
Aegis Vector - damaged / inaccessible roads.

Cuts the OpenStreetMap road network against each hazard layer and writes the
road stretches that are blocked, for the map's "Blocked roads" overlay:

  flood_cut_roads.geojson   stretches inside the observed Copernicus flood
                            extent ("Flooded (observed)") or inside predicted
                            High/Critical flood zones ("At risk (predicted)")
  fire_cut_roads.geojson    stretches inside the predicted fire perimeter
                            (p >= threshold), rebuilt after every fire run

Each feature is the clipped stretch (not the whole OSM way), with the road's
name, class, the cut length and the full way length.

Road networks live in data/roads/<region>_osm_roads.parquet (osm_id, name,
highway, geometry in EPSG:4326):
  grecia  OSM extract from the data pipeline (grecia_osm_roads.parquet)
  galati  Overpass API export, imported with --import-overpass

  .venv/bin/python -m services.roads                      # rebuild all layers
  .venv/bin/python -m services.roads --import-overpass galati export.json
"""
import argparse
import json
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
ROADS_DIR = DATA_DIR / "roads"
REGIONS_DIR = DATA_DIR / "regions"

# Drivable network a repair crew would use; footpaths, cycleways and service alleys are left out.
DRIVABLE = {
    "motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential",
    "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link",
    "living_street", "road", "track",
}
MAJOR = {"motorway", "trunk", "primary", "secondary", "motorway_link", "trunk_link", "primary_link",
         "secondary_link"}
SIMPLIFY_M = 5.0


def road_path(region):
    return ROADS_DIR / f"{region}_osm_roads.parquet"


def load_roads(region):
    import geopandas as gpd
    path = road_path(region)
    if not path.exists():
        return None
    roads = gpd.read_parquet(path)
    roads = roads[roads["highway"].isin(DRIVABLE)]
    return roads[["osm_id", "name", "highway", "geometry"]].reset_index(drop=True)


def import_overpass(region, export_json):
    """Overpass `out tags geom;` JSON -> data/roads/<region>_osm_roads.parquet."""
    import geopandas as gpd
    from shapely.geometry import LineString
    data = json.loads(Path(export_json).read_text(encoding="utf-8"))
    rows = []
    for el in data.get("elements", []):
        geom = el.get("geometry") or []
        if el.get("type") != "way" or len(geom) < 2:
            continue
        tags = el.get("tags", {})
        rows.append({"osm_id": str(el["id"]), "name": tags.get("name"), "highway": tags.get("highway"),
                     "geometry": LineString([(p["lon"], p["lat"]) for p in geom])})
    gdf = gpd.GeoDataFrame(rows, crs="EPSG:4326")
    ROADS_DIR.mkdir(parents=True, exist_ok=True)
    gdf.to_parquet(road_path(region))
    return len(gdf)


def cut_roads(roads, hazard, cause, utm):
    """Clip roads to hazard polygons; returns the blocked stretches in EPSG:4326."""
    import geopandas as gpd
    import pandas as pd
    if roads is None or hazard is None or hazard.empty:
        return gpd.GeoDataFrame(columns=["osm_id", "name", "highway", "cause", "cut_km", "road_km", "geometry"],
                                geometry="geometry", crs="EPSG:4326")
    r = roads.to_crs(utm)
    h = hazard.to_crs(utm)[["geometry"]]
    h = h[h.is_valid | True].copy()
    h["geometry"] = h.buffer(0)
    hit = gpd.sjoin(r, h, predicate="intersects", how="inner")
    if hit.empty:
        return cut_roads(None, None, cause, utm)
    zone = h.union_all() if hasattr(h, "union_all") else h.unary_union
    cand = r.loc[hit.index.unique()].copy()
    cand["road_km"] = (cand.length / 1000).round(3)
    cand["geometry"] = cand.intersection(zone).simplify(SIMPLIFY_M)
    cand = cand[~cand.is_empty & cand.geom_type.isin(["LineString", "MultiLineString"])]
    cand["cut_km"] = (cand.length / 1000).round(3)
    cand = cand[cand["cut_km"] >= 0.02]
    cand["cause"] = cause
    cand["major"] = cand["highway"].isin(MAJOR)
    cand["name"] = cand["name"].where(pd.notna(cand["name"]), None)
    return cand.to_crs("EPSG:4326")[["osm_id", "name", "highway", "major", "cause", "cut_km", "road_km", "geometry"]]


def _read(region, name):
    import geopandas as gpd
    path = REGIONS_DIR / region / f"{name}.geojson"
    if not path.exists():
        return None
    gdf = gpd.read_file(path)
    return gdf if len(gdf) else None


def _write(gdf, path):
    import pandas as pd
    if len(gdf):
        gdf.to_file(path, driver="GeoJSON")
    else:
        path.write_text(json.dumps({"type": "FeatureCollection", "features": []}))
    return {"stretches": int(len(gdf)), "km": round(float(pd.to_numeric(gdf["cut_km"]).sum()), 1) if len(gdf) else 0.0}


def write_flood_cut_roads(region, roads=None):
    import pandas as pd
    import geopandas as gpd
    roads = load_roads(region) if roads is None else roads
    if roads is None:
        return None
    utm = roads.estimate_utm_crs()
    observed = cut_roads(roads, _read(region, "flood_extent"), "Flooded (observed)", utm)
    zones = _read(region, "predicted_flood_zones")
    if zones is not None and "zone_tier" in zones:
        zones = zones[zones["zone_tier"].isin(["High", "Critical"])]
    predicted = cut_roads(roads, zones, "At risk (predicted)", utm)
    # A stretch already under observed water is reported once, as observed.
    if len(observed) and len(predicted):
        predicted = predicted[~predicted["osm_id"].isin(set(observed["osm_id"]))]
    both = gpd.GeoDataFrame(pd.concat([observed, predicted], ignore_index=True), crs="EPSG:4326")
    return _write(both, REGIONS_DIR / region / "flood_cut_roads.geojson")


def write_fire_cut_roads(region, roads=None):
    roads = load_roads(region) if roads is None else roads
    if roads is None:
        return None
    if not (REGIONS_DIR / region / "fire_perimeter.geojson").exists():
        return None  # no wildfire model for this region
    perimeter = _read(region, "fire_perimeter")
    cut = cut_roads(roads, perimeter, "Fire-cut", roads.estimate_utm_crs())
    return _write(cut, REGIONS_DIR / region / "fire_cut_roads.geojson")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--region", action="append", help="region(s) (default: every region with a road network)")
    ap.add_argument("--import-overpass", nargs=2, metavar=("REGION", "EXPORT_JSON"))
    args = ap.parse_args()
    if args.import_overpass:
        region, path = args.import_overpass
        print(f"imported {import_overpass(region, path)} OSM ways for {region}")
    regions = args.region or sorted(p.name.replace("_osm_roads.parquet", "") for p in ROADS_DIR.glob("*_osm_roads.parquet"))
    for region in regions:
        roads = load_roads(region)
        print(f"[{region}] {len(roads)} drivable OSM ways")
        print("  flood-cut:", write_flood_cut_roads(region, roads))
        print("  fire-cut: ", write_fire_cut_roads(region, roads))


if __name__ == "__main__":
    main()
