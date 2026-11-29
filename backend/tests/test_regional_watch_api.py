import json
from shutil import copytree

import pytest
from fastapi.testclient import TestClient

from main import app
from services import regions


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as client_api:
        yield client_api


@pytest.fixture
def date_locale(tmp_path, monkeypatch):
    director = copytree(regions._ROOT, tmp_path / "regions")
    monkeypatch.setattr(regions, "_ROOT", director)
    return director


@pytest.mark.parametrize("regiune,site_id,total,observatie", [
    ("galati", "GSM_226_10_14807_44287", 51, {}),
    ("grecia", "LTE_202_5_3055_1193988", 289, {"flooded_observed": False}),
])
def test_contract_watch(client, regiune, site_id, total, observatie):
    baza = f"/api/regions/{regiune}/watch"
    rezumat = client.get(f"{baza}/summary")
    inventar = client.get(f"{baza}/assets")
    detalii = client.get(f"{baza}/assets/{regiune}:cell:{site_id}")
    assert rezumat.status_code == inventar.status_code == detalii.status_code == 200
    assert set(rezumat.json()) == {"schema_version", "region", "assets_by_type", "power", "provenance"}
    assert rezumat.json()["provenance"]["manifest_href"] == f"/api/regions/{regiune}/manifest"
    assert inventar.json().keys() == {"schema_version", "region", "assets"}
    assert inventar.json()["schema_version"] == rezumat.json()["schema_version"] == 1
    assert inventar.json()["region"] == rezumat.json()["region"] == regiune
    assert len(inventar.json()["assets"]) == total
    activ = detalii.json()
    assert activ in inventar.json()["assets"]
    assert activ["operational_status"] is None
    assert "osm_id" not in activ
    assert {camp: activ[camp] for camp in ("flooded_observed",) if camp in activ} == observatie


def test_filtre_combinate(client):
    cale = "/api/regions/grecia/watch/assets"
    raspuns = client.get(cale, params={"asset_type": "physical_mast", "risk_tier": "Critical"})
    assert raspuns.status_code == 200
    active = raspuns.json()["assets"]
    assert len(active) == 6
    assert all(activ["asset_type"] == "physical_mast" and activ["risk_tier"] == "Critical" for activ in active)
    assert client.get(cale, params={"risk_tier": "Unknown"}).json()["assets"] == []


@pytest.mark.parametrize("camp,valoare", [("asset_type", "tower"), ("risk_tier", "high"), ("risk_tier", "")])
def test_filtru_invalid(client, camp, valoare):
    raspuns = client.get("/api/regions/grecia/watch/assets", params={camp: valoare})
    assert raspuns.status_code == 422
    assert raspuns.json() == {"detail": f"Invalid {camp} filter"}


@pytest.mark.parametrize("sufix", ["summary", "assets", "assets/id"])
def test_regiune_necunoscuta(client, sufix):
    raspuns = client.get(f"/api/regions/necunoscuta/watch/{sufix}")
    assert raspuns.status_code == 404
    assert raspuns.json() == {"detail": "Region not found"}


@pytest.mark.parametrize("identificator", ["necunoscut", "galati:cell:GSM_226_10_14807_44287"])
def test_activ_necunoscut(client, identificator):
    raspuns = client.get(f"/api/regions/grecia/watch/assets/{identificator}")
    assert raspuns.status_code == 404
    assert raspuns.json() == {"detail": "Asset not found"}


@pytest.mark.parametrize("fisier", ["manifest.json", "galati_cascade_links.geojson"])
def test_artefact_dispare_dupa_incarcare(date_locale, fisier):
    with TestClient(app) as client_api:
        cale = "/api/regions/galati/watch/summary"
        assert client_api.get(cale).status_code == 200
        artefact = date_locale / "galati" / fisier
        continut = artefact.read_bytes()
        artefact.unlink()
        raspuns = client_api.get(cale)
        assert raspuns.status_code == 503
        assert raspuns.json() == {"detail": "Regional data unavailable"}
        artefact.write_bytes(continut)
        assert client_api.get(cale).status_code == 200


@pytest.mark.parametrize("problema", ["json", "tip", "duplicat"])
def test_artefact_invalid_dupa_incarcare(date_locale, problema):
    with TestClient(app) as client_api:
        cale = "/api/regions/galati/watch/assets"
        assert client_api.get(cale).status_code == 200
        artefact = date_locale / "galati" / "galati_cell_points.geojson"
        document = json.loads(artefact.read_bytes())
        if problema == "tip":
            document["features"][0]["properties"]["risk_score"] = "8.6"
        if problema == "duplicat":
            document["features"].append(document["features"][0])
        artefact.write_text("{" if problema == "json" else json.dumps(document))
        raspuns = client_api.get(cale)
        assert raspuns.status_code == 500
        assert raspuns.json() == {"detail": "Regional data invalid"}


def test_null_si_zero_in_json(date_locale):
    with TestClient(app) as client_api:
        artefact = date_locale / "galati" / "galati_cell_points.geojson"
        document = json.loads(artefact.read_bytes())
        proprietati = document["features"][0]["properties"]
        proprietati.update(flooded_observed=None, risk_score=0, crew_isolated=False)
        artefact.write_text(json.dumps(document))
        cale = "/api/regions/galati/watch/assets/galati:cell:" + proprietati["site_id"]
        raspuns = client_api.get(cale)
        assert raspuns.status_code == 200
        activ = raspuns.json()
        assert activ["flooded_observed"] is None
        assert activ["risk_score"] == 0
        assert activ["crew_isolated"] is False


def test_contractele_rest_existente(client):
    existente = {
        "/": "get",
        "/api/health": "get",
        "/api/scenario": "get",
        "/api/regions": "get",
        "/api/regions/{region}/manifest": "get",
        "/api/regions/{region}/layers": "get",
        "/api/regions/{region}/layers/{layer}": "get",
        "/api/watch/towers": "get",
        "/api/watch/summary": "get",
        "/api/recover/status": "get",
        "/api/recover/compare": "get",
        "/api/trust/telemetry": "post",
        "/api/trust/state/{tower_id}": "get",
        "/api/trust/events": "get",
    }
    rute = client.get("/openapi.json").json()["paths"]
    rute.pop("/api/regions/{region}/recover/compare")
    # The /api/intel/* group (flood forecast, wildfire, roads) has its own tests.
    rute = {cale: metode for cale, metode in rute.items() if not cale.startswith("/api/intel/")}
    assert len(rute) == len(existente) + 3
    assert all(metoda in rute[cale] for cale, metoda in existente.items())
