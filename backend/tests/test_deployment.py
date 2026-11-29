import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient

import main
from models import Telemetry
from services.trust import TrustService, sign_telemetry


_TOKEN_TEST = "deployment-test-token"
_CHEIE_TEST = b"deployment-test-key"
_ORIGINE = "https://aegis.bogdan-gabriel-mogos.workers.dev"
_RUTE_TRUST = (
    ("POST", "/api/trust/telemetry", 200),
    ("GET", "/api/trust/state/T1", 404),
    ("GET", "/api/trust/events", 200),
)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "mediu_aplicatie", "production")
    monkeypatch.setattr(main, "token_acces_trust", _TOKEN_TEST)
    monkeypatch.setattr(main, "trust", TrustService({"T1": _CHEIE_TEST}))
    return TestClient(main.app)


def _telemetrie():
    return {
        "tower_id": "T1", "status": "operational", "timestamp": int(time.time()),
        "nonce": "deployment-nonce", "signature": "invalid",
    }


def _antet_autorizare():
    return {"Authorization": f"Bearer {_TOKEN_TEST}"}


def test_default_development_configuration(monkeypatch):
    for variabila in ("AEGIS_ENV", "AEGIS_TRUST_KEYS", "AEGIS_TRUST_ACCESS_TOKEN"):
        monkeypatch.delenv(variabila, raising=False)
    assert main._incarca_configuratia() == ("development", {}, None)


def test_explicit_production_configuration(monkeypatch):
    monkeypatch.setenv("AEGIS_ENV", "production")
    monkeypatch.setenv("AEGIS_TRUST_KEYS", '{"T1":"test-key"}')
    monkeypatch.setenv("AEGIS_TRUST_ACCESS_TOKEN", _TOKEN_TEST)
    assert main._incarca_configuratia() == ("production", {"T1": b"test-key"}, _TOKEN_TEST)


@pytest.mark.parametrize(
    ("variabila", "valoare"),
    [
        ("AEGIS_ENV", "invalid-test-environment"),
        ("AEGIS_TRUST_KEYS", "{invalid-test-secret"),
        ("AEGIS_TRUST_KEYS", '["invalid-test-secret"]'),
        ("AEGIS_TRUST_KEYS", '{"":"invalid-test-secret"}'),
        ("AEGIS_TRUST_KEYS", '{"  ":"invalid-test-secret"}'),
        ("AEGIS_TRUST_KEYS", '{"T1":""}'),
        ("AEGIS_TRUST_KEYS", '{"T1":"  "}'),
        ("AEGIS_TRUST_KEYS", '{"T1":123}'),
        ("AEGIS_TRUST_KEYS", '{"T1":"\\ud800"}'),
        ("AEGIS_TRUST_ACCESS_TOKEN", "invalid test token"),
    ],
)
def test_invalid_configuration(monkeypatch, variabila, valoare):
    monkeypatch.setenv("AEGIS_ENV", "production")
    monkeypatch.delenv("AEGIS_TRUST_KEYS", raising=False)
    monkeypatch.delenv("AEGIS_TRUST_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv(variabila, valoare)
    with pytest.raises(RuntimeError, match=variabila) as eroare:
        main._incarca_configuratia()
    assert valoare not in str(eroare.value)
    assert eroare.value.__suppress_context__ or eroare.value.__context__ is None


@pytest.mark.parametrize(("metoda", "cale", "status"), _RUTE_TRUST)
def test_development_trust_without_token(client, monkeypatch, metoda, cale, status):
    monkeypatch.setattr(main, "mediu_aplicatie", "development")
    argumente = {"json": _telemetrie()} if metoda == "POST" else {}
    assert client.request(metoda, cale, **argumente).status_code == status


@pytest.mark.parametrize(("metoda", "cale", "status"), _RUTE_TRUST)
def test_production_trust_access(client, monkeypatch, metoda, cale, status):
    for antete in ({}, {"Authorization": "Bearer wrong-token"}, {"Authorization": "Basic wrong-token"}):
        raspuns = client.request(metoda, cale, headers=antete)
        assert raspuns.status_code == 401
        assert raspuns.json() == {"detail": "Unauthorized"}
        assert raspuns.headers["WWW-Authenticate"] == "Bearer"

    argumente = {"json": _telemetrie()} if metoda == "POST" else {}
    assert client.request(metoda, cale, headers=_antet_autorizare(), **argumente).status_code == status

    monkeypatch.setattr(main, "token_acces_trust", None)
    assert client.request(metoda, cale, headers=_antet_autorizare()).status_code == 401
    assert client.get("/api/regions/galati/watch/summary").status_code == 200
    assert client.post("/api/regions/galati/recover/compare", json={}).status_code == 200


def test_authorized_telemetry_still_requires_hmac(client):
    cale = "/api/trust/telemetry"
    date = _telemetrie()
    raspuns = client.post(cale, json=date, headers=_antet_autorizare())
    assert raspuns.status_code == 200
    assert raspuns.json() == {"accepted": False, "reason": "invalid_signature"}

    date["signature"] = sign_telemetry(Telemetry(**date), _CHEIE_TEST)
    raspuns = client.post(cale, json=date, headers=_antet_autorizare())
    assert raspuns.status_code == 200
    assert raspuns.json()["accepted"] is True
    raspuns = client.get("/api/trust/state/T1", headers=_antet_autorizare())
    assert raspuns.json()["tower_id"] == "T1"
    raspuns = client.post(cale, json=date, headers=_antet_autorizare())
    assert raspuns.json() == {"accepted": False, "reason": "replay_detected"}


@pytest.mark.parametrize("camp", ["tower_id", "nonce", "signature"])
def test_telemetry_string_limits(client, camp):
    date = _telemetrie()
    date[camp] = "x" * 128
    cale = "/api/trust/telemetry"
    assert client.post(cale, json=date, headers=_antet_autorizare()).status_code == 200
    date[camp] += "x"
    assert client.post(cale, json=date, headers=_antet_autorizare()).status_code == 422


@pytest.mark.parametrize(("dimensiune", "status"), [(1024, 200), (16384, 200), (16385, 413)])
def test_body_size_boundary(client, dimensiune, status):
    corp = json.dumps(_telemetrie()).encode().ljust(dimensiune)
    raspuns = client.post(
        "/api/trust/telemetry", content=corp,
        headers={**_antet_autorizare(), "Content-Type": "application/json", "Origin": _ORIGINE},
    )
    assert raspuns.status_code == status
    assert raspuns.headers["Access-Control-Allow-Origin"] == _ORIGINE
    if status == 413:
        assert raspuns.json() == {"detail": "Request body too large"}


@pytest.mark.parametrize(
    ("lungime", "dimensiune", "status"),
    [(None, 16384, 200), (None, 16385, 413), (b"1", 16385, 413), (b"99999", 16384, 200)],
)
def test_body_size_measured_across_asgi_chunks(client, lungime, dimensiune, status):
    # Trimitem evenimente ASGI direct pentru a pastra antetul exact.
    corp = json.dumps(_telemetrie()).encode().ljust(dimensiune)
    antete = [(b"content-type", b"application/json"), (b"authorization", f"Bearer {_TOKEN_TEST}".encode())]
    if lungime is not None:
        antete.append((b"content-length", lungime))
    cerere = {
        "type": "http", "method": "POST", "path": "/api/trust/telemetry",
        "headers": antete, "query_string": b"", "scheme": "http",
    }
    fragmente = iter((
        {"type": "http.request", "body": corp[:8192], "more_body": True},
        {"type": "http.request", "body": corp[8192:], "more_body": False},
    ))
    mesaje = []

    async def primeste():
        return next(fragmente)

    async def trimite(mesaj):
        mesaje.append(mesaj)

    asyncio.run(main.app(cerere, primeste, trimite))
    assert mesaje[0]["status"] == status
    if status == 413:
        assert json.loads(mesaje[1]["body"]) == {"detail": "Request body too large"}


def test_cors_preflight_in_production(client):
    antete = {
        "Origin": _ORIGINE,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization, content-type",
    }
    cale = "/api/trust/telemetry"
    raspuns = client.options(cale, headers=antete)
    assert raspuns.status_code == 200
    assert raspuns.headers["Access-Control-Allow-Origin"] == _ORIGINE
    assert client.request("OPTIONS", cale, headers=antete, content=b"x" * 16385).status_code == 413


@pytest.mark.parametrize(("orizont", "status"), [(720, 200), (720.001, 422), (1e308, 422)])
def test_explicit_recovery_horizon(client, orizont, status):
    raspuns = client.post("/api/regions/galati/recover/compare", json={"simulation_horizon": orizont})
    assert raspuns.status_code == status
    if status == 200:
        assert raspuns.json()["simulation_horizon"] == 720


@pytest.mark.parametrize(
    ("regiune", "profil", "orizont", "persoane_ore", "ore_nod"),
    [
        ("galati", "independent-v1", 73, (114031, 56141, 56638), (580, 589, 588)),
        ("galati", "watch_correlated-v1", 73, (116739, 62296, 63778), (585, 603, 603)),
        ("grecia", "independent-v1", 325, (461550, 62230, 65602), (14032, 14097, 14099)),
        ("grecia", "watch_correlated-v1", 325, (468522, 65233, 68605), (14087, 14247, 14249)),
    ],
)
def test_seed_42_automatic_recovery_results(client, regiune, profil, orizont, persoane_ore, ore_nod):
    raspuns = client.post(
        f"/api/regions/{regiune}/recover/compare",
        json={"seed": 42, "profile": profil, "simulation_horizon": None},
    )
    assert raspuns.status_code == 200
    rezultat = raspuns.json()
    assert rezultat["simulation_horizon"] == orizont
    strategii = [rezultat["strategies"][nume] for nume in ("conventional", "network_optimized", "space_enabled")]
    assert [strategie["person_hours_lost"] for strategie in strategii] == pytest.approx(persoane_ore)
    assert [strategie["simulated_asset_hours_unavailable"] for strategie in strategii] == pytest.approx(ore_nod)


def test_public_api_route_contract(client):
    rute = client.get("/openapi.json").json()["paths"]
    assert {metoda: {cale for cale in rute if metoda in rute[cale]} for metoda in ("get", "post")} == {
        "get": {
            "/", "/api/health", "/api/scenario", "/api/regions",
            "/api/regions/{region}/manifest", "/api/regions/{region}/layers", "/api/regions/{region}/layers/{layer}",
            "/api/regions/{region}/watch/summary", "/api/regions/{region}/watch/assets",
            "/api/regions/{region}/watch/assets/{asset_id}", "/api/watch/towers", "/api/watch/summary",
            "/api/recover/status", "/api/recover/compare", "/api/trust/state/{tower_id}", "/api/trust/events",
            # Intel: flood forecast, wildfire model, blocked roads
            "/api/intel/regions", "/api/intel/regions/{region}/manifest", "/api/intel/regions/{region}/layers/{layer}",
            "/api/intel/regions/{region}/forecast", "/api/intel/forecast/info", "/api/intel/fire/info",
            "/api/intel/regions/{region}/fire", "/api/intel/regions/{region}/fire/exposure",
            "/api/intel/regions/{region}/fire/score", "/api/intel/regions/{region}/fire/run",
        },
        "post": {
            "/api/regions/{region}/recover/compare", "/api/trust/telemetry",
            "/api/intel/regions/{region}/forecast/run", "/api/intel/regions/{region}/fire/run",
        },
    }
