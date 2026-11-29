import geopandas as gpd
import pytest

from shapely.geometry import LineString, box
from services import roads


def test_cut_roads_keeps_only_the_stretch_inside_the_hazard():

    # A 0.02° road; the hazard covers its western half.
    drum = gpd.GeoDataFrame({"osm_id": ["1"], "name": ["Test"], "highway": ["primary"]},
                            geometry=[LineString([(22.40, 39.60), (22.42, 39.60)])], crs="EPSG:4326")
    zona = gpd.GeoDataFrame(geometry=[box(22.39, 39.59, 22.41, 39.61)], crs="EPSG:4326")

    taiat = roads.cut_roads(drum, zona, "Flooded (observed)", drum.estimate_utm_crs())

    assert len(taiat) == 1
    rand = taiat.iloc[0]
    assert rand["cause"] == "Flooded (observed)"
    assert bool(rand["major"])
    assert rand["cut_km"] == pytest.approx(rand["road_km"] / 2, rel=0.05)


def test_cut_roads_without_hazard_is_empty():

    assert roads.cut_roads(None, None, "Fire-cut", "EPSG:32634").empty
