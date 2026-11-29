import json
from pathlib import Path
from shutil import copytree

import pytest
from fastapi.testclient import TestClient

import main
from services import regions


DIRECTOR_DATE = Path(__file__).resolve().parents[1] / "data" / "regions"
REGIUNI = {
    "galati": {
        "id": "galati", "name": "Galați", "country_code": "RO",
        "activation_code": "EMSR758", "aoi_code": "EMSR758_AOI03"
    },
    "grecia": {
        "id": "grecia", "name": "Grecia", "country_code": "GR",
        "activation_code": "EMSR692", "aoi_code": "EMSR692_AOI03"
    }
}
NUMAR_FEATURES = {
    "predicted_flood_zones": (3, 3),
    "flood_extent": (180, 598),
    "telecom_impact_zones": (45, 4),
    "power_grid_scored": (383, 121),
    "cascade_links": (45, 83),
    "cell_points": (45, 255),
    "physical_masts": (6, 34)
}
ID_URI_INVALIDE = ["6", "9", "15", "32", "45", "125", "166", "172"]


@pytest.fixture(scope="module")
def client():
    with TestClient(main.app) as client_api:
        yield client_api


@pytest.fixture
def date_locale(tmp_path, monkeypatch):
    director = copytree(DIRECTOR_DATE, tmp_path / "regions")
    monkeypatch.setattr(regions, "_ROOT", director)
    return director


def test_catalog_regiuni(client):
    raspuns = client.get("/api/regions")

    assert raspuns.status_code == 200
    assert raspuns.json() == {"schema_version": 1, "regions": list(REGIUNI.values())}


@pytest.mark.parametrize(
    "regiune,data_eveniment,numar_celule,numar_structuri,observate,numar_metrici",
    [
        ("galati", "2024-09-14", 45, 6, None, 9),
        ("grecia", None, 255, 34, 49, 6)
    ]
)
def test_manifest(
    client, regiune, data_eveniment, numar_celule, numar_structuri, observate, numar_metrici
):
    raspuns = client.get(f"/api/regions/{regiune}/manifest")

    assert raspuns.status_code == 200
    manifest = raspuns.json()
    assert manifest == json.loads((DIRECTOR_DATE / regiune / "manifest.json").read_bytes())
    assert manifest["schema_version"] == 1
    assert manifest["region"] == REGIUNI[regiune]
    assert manifest["event_date"] == data_eveniment
    assert manifest["source_archive"] == f"{regiune}_export.zip"
    assert manifest["source_manifest"] == "site_export/model_manifest.json"
    assert manifest["availability"]["observed_operational_status"] is False
    assert manifest["kpis"]["cell_points"] == numar_celule
    assert manifest["kpis"]["physical_masts"] == numar_structuri
    assert manifest["kpis"]["observed_flooded_cell_points"] == observate
    assert len(manifest["metrics"]) == numar_metrici
    assert all(metrica["provenance"] == "ml_reported" for metrica in manifest["metrics"])


@pytest.mark.parametrize("index,regiune", list(enumerate(REGIUNI)))
def test_catalog_straturi(client, index, regiune):
    prefix = f"/api/regions/{regiune}/layers"
    raspuns = client.get(prefix)

    assert raspuns.status_code == 200
    catalog = raspuns.json()
    assert catalog["schema_version"] == 1
    assert catalog["region"] == regiune
    assert [strat["id"] for strat in catalog["layers"]] == list(NUMAR_FEATURES)
    for strat in catalog["layers"]:
        nume = strat["id"]
        invalide = ID_URI_INVALIDE if (regiune, nume) == ("galati", "flood_extent") else []
        assert strat["href"] == f"{prefix}/{nume}"
        assert strat["media_type"] == "application/geo+json"
        assert strat["feature_count"] == NUMAR_FEATURES[nume][index]
        assert strat["geometry_types"]
        assert strat["empty_geometry_count"] == 0
        assert strat["invalid_geometry_count"] == len(invalide)
        assert strat["invalid_geometry_ids"] == invalide


@pytest.mark.parametrize("regiune", REGIUNI)
@pytest.mark.parametrize("strat", NUMAR_FEATURES)
def test_strat_geojson(client, regiune, strat):
    raspuns = client.get(f"/api/regions/{regiune}/layers/{strat}")
    cale = DIRECTOR_DATE / regiune / f"{regiune}_{strat}.geojson"

    assert raspuns.status_code == 200
    assert raspuns.headers["content-type"] == "application/geo+json"
    assert raspuns.content == cale.read_bytes()
    assert raspuns.json()["type"] == "FeatureCollection"


def test_proprietati_regionale(client):
    prefix = "/api/regions"
    galati = client.get(f"{prefix}/galati/layers/cell_points").json()
    grecia = client.get(f"{prefix}/grecia/layers/cell_points").json()
    proprietati_galati = galati["features"][0]["properties"]
    proprietati_grecia = grecia["features"][0]["properties"]

    assert proprietati_galati["osm_height_m"] is None
    assert "flooded_observed" not in proprietati_galati
    assert proprietati_grecia["flooded_observed"] is False
    assert "osm_height_m" not in proprietati_grecia

    inundatii = client.get(f"{prefix}/galati/layers/flood_extent").json()
    assert set(ID_URI_INVALIDE) <= {feature["id"] for feature in inundatii["features"]}


@pytest.mark.parametrize("sufix", ["manifest", "layers", "layers/cell_points"])
def test_regiune_necunoscuta(client, sufix):
    raspuns = client.get(f"/api/regions/necunoscuta/{sufix}")

    assert raspuns.status_code == 404
    assert raspuns.json() == {"detail": "Region not found"}


@pytest.mark.parametrize("strat", ["necunoscut", "manifest.json", "galati_cell_points.geojson"])
def test_strat_necunoscut(client, strat):
    raspuns = client.get(f"/api/regions/galati/layers/{strat}")

    assert raspuns.status_code == 404
    assert raspuns.json() == {"detail": "Layer not found"}


@pytest.mark.parametrize("cale", [
    "/api/regions/%2e%2e%2fgalati/manifest",
    "/api/regions/galati/layers/%2e%2e%2fmanifest.json",
    "/api/regions/galati/layers/sources%2fmodel_manifest.json"
])
def test_cale_arbitrara(client, cale):
    raspuns = client.get(cale)

    assert raspuns.status_code == 404
    assert raspuns.json() == {"detail": "Not Found"}


@pytest.mark.parametrize("fisier,sufix", [
    ("manifest.json", "manifest"),
    ("galati_cell_points.geojson", "layers"),
    ("galati_cell_points.geojson", "layers/cell_points")
])
def test_artefact_indisponibil(date_locale, fisier, sufix):
    with TestClient(main.app) as client_api:
        (date_locale / "galati" / fisier).unlink()
        raspuns = client_api.get(f"/api/regions/galati/{sufix}")

    assert raspuns.status_code == 503
    assert raspuns.json() == {"detail": "Regional data unavailable"}


@pytest.mark.parametrize("fisier,sufix", [
    ("manifest.json", "manifest"),
    ("galati_cell_points.geojson", "layers")
])
def test_artefact_invalid(date_locale, fisier, sufix):
    with TestClient(main.app) as client_api:
        (date_locale / "galati" / fisier).write_bytes(b"{")
        raspuns = client_api.get(f"/api/regions/galati/{sufix}")

    assert raspuns.status_code == 500
    assert raspuns.json() == {"detail": "Regional data invalid"}


def test_validare_o_data_la_pornire(monkeypatch):
    apeluri = []
    validare = main.validate_regional_data

    def valideaza():
        apeluri.append(True)
        return validare()

    monkeypatch.setattr(main, "validate_regional_data", valideaza)

    with TestClient(main.app) as client_api:
        assert len(apeluri) == 1
        for sufix in ("", "/galati/manifest", "/galati/layers", "/galati/layers/cell_points"):
            assert client_api.get(f"/api/regions{sufix}").status_code == 200

    assert len(apeluri) == 1


def test_integritate_esueaza_la_pornire(date_locale):
    cale = date_locale / "galati" / "galati_cell_points.geojson"
    cale.write_bytes(cale.read_bytes() + b" ")

    with pytest.raises(regions.RegionalDataValidationError, match="integritate"):
        with TestClient(main.app):
            pytest.fail("Serverul a pornit cu un artefact modificat")


def test_artefact_lipsa_opreste_pornirea(date_locale):
    (date_locale / "galati" / "galati_cell_points.geojson").unlink()

    with pytest.raises(regions.RegionalDataUnavailableError):
        with TestClient(main.app):
            pytest.fail("Serverul a pornit cu un artefact lipsa")


@pytest.mark.parametrize("origine", [
    "http://localhost:3000",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8787",
    "http://127.0.0.1:8787",
    "https://aegis.bogdan-gabriel-mogos.workers.dev"
])
def test_cors_regional(client, origine):
    cale = "/api/regions/grecia/layers/cell_points"
    raspuns = client.options(cale, headers={
        "Origin": origine,
        "Access-Control-Request-Method": "GET"
    })

    assert raspuns.status_code == 200
    assert raspuns.headers["access-control-allow-origin"] == origine
    assert "GET" in raspuns.headers["access-control-allow-methods"]

    raspuns = client.get(cale, headers={"Origin": origine})

    assert raspuns.status_code == 200
    assert raspuns.headers["access-control-allow-origin"] == origine
