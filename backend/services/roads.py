# Blocked roads: cut the OpenStreetMap road network with the hazard areas.
#
# flood_cut_roads.geojson = roads inside the observed flood or inside predicted High/Critical flood zones
# fire_cut_roads.geojson  = roads inside the predicted fire perimeter
#
# The road networks are in data/roads/<region>_osm_roads.parquet.
#
# Run:
#   python -m services.roads
#   python -m services.roads --import-overpass galati export.json

import argparse
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
ROADS_DIR = DATA_DIR / "roads"
REGIONS_DIR = DATA_DIR / "regions"

# road types a crew can drive on (no footpaths or cycleways)
DRIVABLE = ["motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential",
            "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link",
            "living_street", "road", "track"]
MAJOR = ["motorway", "trunk", "primary", "secondary", "motorway_link", "trunk_link",
         "primary_link", "secondary_link"]

COLUMNS = ["osm_id", "name", "highway", "major", "cause", "cut_km", "road_km", "geometry"]


def road_file(region):
    return ROADS_DIR / (region + "_osm_roads.parquet")


def load_roads(region):
    path = road_file(region)
    if not path.exists():
        return None
    roads = gpd.read_parquet(path)
    roads = roads[roads["highway"].isin(DRIVABLE)]
    roads = roads[["osm_id", "name", "highway", "geometry"]]
    return roads.reset_index(drop=True)


def import_overpass(region, json_path):
    # turns an Overpass "out tags geom" export into the parquet file
    with open(json_path, encoding="utf-8") as f:
        data = json.load(f)

    rows = []
    for element in data["elements"]:
        if element["type"] != "way":
            continue
        points = element.get("geometry", [])
        if len(points) < 2:
            continue
        coords = []
        for p in points:
            coords.append((p["lon"], p["lat"]))
        tags = element.get("tags", {})
        rows.append({
            "osm_id": str(element["id"]),
            "name": tags.get("name"),
            "highway": tags.get("highway"),
            "geometry": LineString(coords),
        })

    roads = gpd.GeoDataFrame(rows, crs="EPSG:4326")
    ROADS_DIR.mkdir(parents=True, exist_ok=True)
    roads.to_parquet(road_file(region))
    return len(roads)


def empty_roads():
    return gpd.GeoDataFrame(columns=COLUMNS, geometry="geometry", crs="EPSG:4326")


def cut_roads(roads, hazard, cause, utm):
    # returns only the part of each road that is inside the hazard
    if roads is None or hazard is None or hazard.empty:
        return empty_roads()

    roads_m = roads.to_crs(utm)
    hazard_m = hazard.to_crs(utm)[["geometry"]].copy()
    hazard_m["geometry"] = hazard_m.buffer(0)  # fixes broken polygons

    touching = gpd.sjoin(roads_m, hazard_m, predicate="intersects", how="inner")
    if touching.empty:
        return empty_roads()

    area = hazard_m.union_all()
    result = roads_m.loc[touching.index.unique()].copy()
    result["road_km"] = (result.length / 1000).round(3)
    result["geometry"] = result.intersection(area).simplify(5.0)

    # keep only real lines
    result = result[~result.is_empty]
    result = result[result.geom_type.isin(["LineString", "MultiLineString"])]
    result["cut_km"] = (result.length / 1000).round(3)
    result = result[result["cut_km"] >= 0.02]  # ignore tiny bits

    result["cause"] = cause
    result["major"] = result["highway"].isin(MAJOR)
    result = result.to_crs("EPSG:4326")
    return result[COLUMNS]


def read_layer(region, name):
    path = REGIONS_DIR / region / (name + ".geojson")
    if not path.exists():
        return None
    layer = gpd.read_file(path)
    if len(layer) == 0:
        return None
    return layer


def save(roads, path):
    if len(roads) > 0:
        roads.to_file(path, driver="GeoJSON")
        km = float(pd.to_numeric(roads["cut_km"]).sum())
    else:
        path.write_text(json.dumps({"type": "FeatureCollection", "features": []}))
        km = 0.0
    return {"stretches": len(roads), "km": round(km, 1)}


def write_flood_cut_roads(region, roads=None):
    if roads is None:
        roads = load_roads(region)
    if roads is None:
        return None
    utm = roads.estimate_utm_crs()

    observed = cut_roads(roads, read_layer(region, "flood_extent"), "Flooded (observed)", utm)

    zones = read_layer(region, "predicted_flood_zones")
    if zones is not None and "zone_tier" in zones.columns:
        zones = zones[zones["zone_tier"].isin(["High", "Critical"])]
    predicted = cut_roads(roads, zones, "At risk (predicted)", utm)

    # a road that is already flooded is only listed once, as observed
    if len(observed) > 0 and len(predicted) > 0:
        already = list(observed["osm_id"])
        predicted = predicted[~predicted["osm_id"].isin(already)]

    both = pd.concat([observed, predicted], ignore_index=True)
    both = gpd.GeoDataFrame(both, geometry="geometry", crs="EPSG:4326")
    return save(both, REGIONS_DIR / region / "flood_cut_roads.geojson")


def write_fire_cut_roads(region, roads=None):
    if roads is None:
        roads = load_roads(region)
    if roads is None:
        return None
    if not (REGIONS_DIR / region / "fire_perimeter.geojson").exists():
        return None  # this region has no fire model

    perimeter = read_layer(region, "fire_perimeter")
    cut = cut_roads(roads, perimeter, "Fire-cut", roads.estimate_utm_crs())
    return save(cut, REGIONS_DIR / region / "fire_cut_roads.geojson")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--region", action="append")
    parser.add_argument("--import-overpass", nargs=2, metavar=("REGION", "JSON_FILE"))
    args = parser.parse_args()

    if args.import_overpass:
        region = args.import_overpass[0]
        count = import_overpass(region, args.import_overpass[1])
        print("imported", count, "roads for", region)

    regions = args.region
    if not regions:
        regions = []
        for file in sorted(ROADS_DIR.glob("*_osm_roads.parquet")):
            regions.append(file.name.replace("_osm_roads.parquet", ""))

    for region in regions:
        roads = load_roads(region)
        print(region, len(roads), "roads")
        print("  flood:", write_flood_cut_roads(region, roads))
        print("  fire: ", write_fire_cut_roads(region, roads))


if __name__ == "__main__":
    main()
