import pytest
import main

from fastapi.testclient import TestClient


# Initializam clientul pentru fiecare test
@pytest.fixture
def client():

    return TestClient(main.app)


def test_get_regions(client):

    raspuns = client.get("/api/regions")

    assert raspuns.status_code == 200
    assert raspuns.json() == {
        "regions": [
            {"id": "galati", "name": "Galați Floods — EMSR758"},
            {"id": "grecia", "name": "Storm Daniel — EMSR692"}
        ]
    }


@pytest.mark.parametrize("region", ["galati", "grecia"])
def test_get_region_manifest(client, region):

    raspuns = client.get(f"/api/regions/{region}/manifest")

    assert raspuns.status_code == 200
    date = raspuns.json()
    assert date["region"] == region
    assert set(date) == {"region", "manifest", "weights", "metrics"}
    assert f"{region}_kpis" in date["manifest"]
    assert date["weights"]
    assert date["metrics"]


def test_get_unknown_region_manifest(client):

    raspuns = client.get("/api/regions/doesnotexist/manifest")

    assert raspuns.status_code == 404


def test_get_region_layer(client):

    raspuns = client.get("/api/regions/galati/layers/cell_points")

    assert raspuns.status_code == 200
    date = raspuns.json()
    assert date["type"] == "FeatureCollection"
    assert len(date["features"]) > 0


def test_get_unknown_layer_region(client):

    raspuns = client.get("/api/regions/doesnotexist/layers/cell_points")

    assert raspuns.status_code == 404


def test_get_unknown_region_layer(client):

    raspuns = client.get("/api/regions/galati/layers/not_a_real_layer")

    assert raspuns.status_code == 404
    assert raspuns.json() == {"detail": "Unknown layer"}


def test_layer_path_traversal(client):

    # Segmentul codificat ajunge la validarea stratului.
    raspuns = client.get("/api/regions/galati/layers/%2e%2e")

    assert raspuns.status_code == 404
    assert raspuns.json() == {"detail": "Unknown layer"}

    # Calea catre un fisier din alta regiune este respinsa.
    raspuns = client.get("/api/regions/galati/layers/%2e%2e%2fgrecia%2fcell_points")

    assert raspuns.status_code == 404
    assert raspuns.json() == {"detail": "Not Found"}
