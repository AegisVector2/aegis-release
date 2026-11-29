import numpy as np
import pytest
import main

from fastapi.testclient import TestClient
from services import fire


@pytest.fixture
def client():

    return TestClient(main.app)


def test_fire_info_lists_greece_aois(client):

    raspuns = client.get("/api/intel/fire/info")

    assert raspuns.status_code == 200
    date = raspuns.json()
    assert "grecia" in date["regions"]
    assert "galati" not in date["regions"]
    aois = {a["id"] for a in date["regions"]["grecia"]["aois"]}
    assert {"EMSR692_ALL", "EMSR692_AOI03"} <= aois


def test_fire_run_rejects_region_without_fire_model(client):

    raspuns = client.post("/api/intel/regions/galati/fire/run", json={})

    assert raspuns.status_code == 404


def test_fire_run_rejects_unknown_aoi(client):

    raspuns = client.post("/api/intel/regions/grecia/fire/run", json={"aoi": "NOPE"})

    assert raspuns.status_code == 422


def test_fire_run_status_idle_or_known(client):

    raspuns = client.get("/api/intel/regions/grecia/fire/run")

    assert raspuns.status_code == 200
    assert raspuns.json()["state"] in {"idle", "running", "done", "error"}


def test_fire_run_starts_background_job(client, monkeypatch):

    def fals(region, aoi, model=None, progress=None):
        progress("inference", 0.5, "test")
        return {"region": region, "aoi": aoi}

    monkeypatch.setattr(fire, "run_region", fals)
    monkeypatch.setattr(main, "_fire_model", object())
    main._fire_jobs.pop("grecia", None)

    raspuns = client.post("/api/intel/regions/grecia/fire/run", json={"aoi": "EMSR692_AOI03"})

    assert raspuns.status_code == 202
    for _ in range(100):
        stare = client.get("/api/intel/regions/grecia/fire/run").json()
        if stare["state"] != "running":
            break
    assert stare["state"] == "done"
    assert stare["summary"] == {"region": "grecia", "aoi": "EMSR692_AOI03"}
    main._fire_jobs.pop("grecia", None)


def test_input_channels_match_training():

    stack = np.full((12, 4, 4), 1000.0, dtype=np.float32)
    stack[7], stack[10], stack[11] = 3000.0, 2000.0, 1000.0  # B8, B11, B12
    mean = np.zeros(15, dtype=np.float32)
    std = np.ones(15, dtype=np.float32)

    x, nbr, swir = fire.build_input(stack, mean, std)

    assert x.shape == (15, 4, 4)
    assert np.allclose(nbr, (3000 - 1000) / (3000 + 1000 + 1e-5))
    assert np.allclose(swir, (1000 - 2000) / (1000 + 2000 + 1e-5))
    assert np.allclose(x[13], nbr) and np.allclose(x[14], swir)


def test_severity_classes():

    p = np.array([0.1, 0.25, 0.5, 0.75, 0.99])

    assert fire.severity_of(p).tolist() == [0, 1, 2, 3, 3]


def test_noisy_or():

    assert fire.noisy_or(0.5, 0.5) == pytest.approx(0.75)
    assert fire.noisy_or(None, 0.2) == pytest.approx(0.2)
