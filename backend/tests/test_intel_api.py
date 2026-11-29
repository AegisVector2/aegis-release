import pytest
import main

from fastapi.testclient import TestClient


# Initializam clientul pentru fiecare test
@pytest.fixture
def client():

    return TestClient(main.app)


def test_get_regions(client):

    raspuns = client.get("/api/intel/regions")

    assert raspuns.status_code == 200
    assert raspuns.json() == {
        "regions": [
            {"id": "galati", "name": "Galați Floods — EMSR758"},
            {"id": "grecia", "name": "Storm Daniel — EMSR692"}
        ]
    }


@pytest.mark.parametrize("region", ["galati", "grecia"])
def test_get_region_manifest(client, region):

    raspuns = client.get(f"/api/intel/regions/{region}/manifest")

    assert raspuns.status_code == 200
    date = raspuns.json()
    assert date["region"] == region
    assert set(date) == {"region", "manifest", "weights", "metrics"}
    assert f"{region}_kpis" in date["manifest"]
    assert date["weights"]
    assert date["metrics"]


def test_get_unknown_region_manifest(client):

    raspuns = client.get("/api/intel/regions/doesnotexist/manifest")

    assert raspuns.status_code == 404


def test_get_region_layer(client):

    raspuns = client.get("/api/intel/regions/galati/layers/cell_points")

    assert raspuns.status_code == 200
    date = raspuns.json()
    assert date["type"] == "FeatureCollection"
    assert len(date["features"]) > 0


def test_get_unknown_layer_region(client):

    raspuns = client.get("/api/intel/regions/doesnotexist/layers/cell_points")

    assert raspuns.status_code == 404


def test_get_unknown_region_layer(client):

    raspuns = client.get("/api/intel/regions/galati/layers/not_a_real_layer")

    assert raspuns.status_code == 404
    assert raspuns.json() == {"detail": "Unknown layer"}


def test_layer_path_traversal(client):

    # Segmentul codificat ajunge la validarea stratului.
    raspuns = client.get("/api/intel/regions/galati/layers/%2e%2e")

    assert raspuns.status_code == 404
    assert raspuns.json() == {"detail": "Unknown layer"}

    # Calea catre un fisier din alta regiune este respinsa.
    raspuns = client.get("/api/intel/regions/galati/layers/%2e%2e%2fgrecia%2fcell_points")

    assert raspuns.status_code == 404
    assert raspuns.json() == {"detail": "Not Found"}


@pytest.mark.parametrize("region", ["galati", "grecia"])
def test_get_region_forecast(client, region):

    raspuns = client.get(f"/api/intel/regions/{region}/forecast")

    assert raspuns.status_code == 200
    date = raspuns.json()
    assert date["region"] == region
    assert date["target_date"]
    assert date["aois"]

    strat = client.get(f"/api/intel/regions/{region}/layers/forecast_flood_zones")
    assert strat.status_code == 200
    assert strat.json()["type"] == "FeatureCollection"


def test_missing_forecast_returns_404(client, tmp_path, monkeypatch):

    (tmp_path / "regions" / "galati").mkdir(parents=True)
    monkeypatch.setattr(main, "DATA_PATH", tmp_path)

    assert client.get("/api/intel/regions/galati/forecast").status_code == 404
    assert client.get("/api/intel/regions/galati/layers/forecast_flood_zones").status_code == 404


def test_run_forecast_rejects_bad_input(client):

    assert client.post("/api/intel/regions/nope/forecast/run", json={}).status_code == 404
    assert client.post("/api/intel/regions/galati/forecast/run", json={"date": "x"}).status_code == 422
    assert client.post("/api/intel/regions/galati/forecast/run", json={"date": "2999-01-01"}).status_code == 422


def test_run_forecast_writes_result(client, tmp_path, monkeypatch):

    import pandas as pd
    import geopandas as gpd
    from shapely.geometry import Point
    from services import forecast

    (tmp_path / "regions" / "galati").mkdir(parents=True)
    monkeypatch.setattr(main, "DATA_PATH", tmp_path)

    # Fara retea: inlocuim calculul cu un rezultat fix
    puncte = pd.DataFrame({"lon": [27.8], "lat": [45.6], "forecast_prob": [0.7]})
    hexuri = gpd.GeoDataFrame({"zone_tier": ["High"], "forecast_prob": [0.7]}, geometry=[Point(27.8, 45.6).buffer(0.01)], crs="EPSG:4326")
    rezumat = {"region": "galati", "target_date": "2026-01-02", "tier_hex_counts": {"High": 1}, "aois": [{"aoi": "EMSR758_AOI03"}]}
    monkeypatch.setattr(forecast, "compute_region", lambda *a, **k: (dict(rezumat), hexuri, puncte))
    monkeypatch.setattr(main, "get_flood_model", lambda: None)

    raspuns = client.post("/api/intel/regions/galati/forecast/run", json={"date": "2026-01-02"})

    assert raspuns.status_code == 200
    assert raspuns.json()["zones"]["features"][0]["properties"]["zone_tier"] == "High"
    assert client.get("/api/intel/regions/galati/forecast").json()["target_date"] == "2026-01-02"
