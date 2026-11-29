
import time
import pytest
import main

from fastapi.testclient import TestClient

from models import Telemetry
from services.trust import TrustService, sign_telemetry


CHEIE_TEST = b"demo-key"


# Initializam un client API independent pentru fiecare test
@pytest.fixture
def client(monkeypatch):

    serviciu = TrustService({"T1": CHEIE_TEST})

    monkeypatch.setattr(main, "trust", serviciu)

    return TestClient(main.app)


# Construim un mesaj de telemetrie semnat
def create_telemetry():

    mesaj = Telemetry(
        tower_id="T1",
        status="damaged",
        timestamp=int(time.time()),
        nonce="12345",
        signature="placeholder"
    )

    mesaj.signature = sign_telemetry(mesaj, CHEIE_TEST)

    return mesaj.model_dump()


# Verificam endpointul principal
def test_root(client):

    raspuns = client.get("/")

    assert raspuns.status_code == 200
    assert raspuns.json()["project"] == "Aegis Vector"


# Verificam starea serverului
def test_health(client):

    raspuns = client.get("/api/health")

    assert raspuns.status_code == 200
    assert raspuns.json()["status"] == "healthy"


# Verificam datele scenariului
def test_scenario(client):

    raspuns = client.get("/api/scenario")

    assert raspuns.status_code == 200

    date = raspuns.json()

    assert date["source"] == "simulated"
    assert len(date["towers"]) == 3
    assert len(date["population_zones"]) == 4


# Verificam evaluarea antenelor
def test_watch_towers(client):

    raspuns = client.get("/api/watch/towers")

    assert raspuns.status_code == 200

    date = raspuns.json()

    assert len(date["towers"]) == 3

    for antena in date["towers"]:
        assert antena["risk_level"] == "unknown"


# Verificam statisticile Watch
def test_watch_summary(client):

    raspuns = client.get("/api/watch/summary")

    assert raspuns.status_code == 200

    date = raspuns.json()

    assert date["total_towers"] == 3
    assert date["risk_distribution"]["unknown"] == 3


# Verificam starea initiala a retelei
def test_recover_status(client):

    raspuns = client.get("/api/recover/status")

    assert raspuns.status_code == 200

    date = raspuns.json()

    assert date["total_towers"] == 3
    assert date["operational_towers"] == 1
    assert date["repairable_towers"] == 2

    assert date["total_population"] == 5000
    assert date["disconnected_population"] == 3000
    assert date["connected_population"] == 2000


# Verificam compararea strategiilor
def test_recover_compare(client):

    raspuns = client.get("/api/recover/compare")

    assert raspuns.status_code == 200

    date = raspuns.json()

    assert date["conventional"]["person_hours_lost"] == 12000
    assert date["optimized"]["person_hours_lost"] == 7000
    assert date["priority"]["person_hours_lost"] == 7000

    assert date["person_hours_saved"] == 5000
    assert date["improvement_percent"] == 41.67


# Verificam acceptarea telemetriei
def test_trust_telemetry(client):

    mesaj = create_telemetry()

    raspuns = client.post(
        "/api/trust/telemetry",
        json=mesaj
    )

    assert raspuns.status_code == 200
    assert raspuns.json()["accepted"] is True


# Verificam respingerea unei semnaturi invalide
def test_trust_invalid_signature(client):

    mesaj = create_telemetry()
    mesaj["signature"] = "invalid"

    raspuns = client.post(
        "/api/trust/telemetry",
        json=mesaj
    )

    assert raspuns.status_code == 200
    assert raspuns.json()["accepted"] is False
    assert raspuns.json()["reason"] == "invalid_signature"


# Verificam detectarea unui mesaj retransmis
def test_trust_replay(client):

    mesaj = create_telemetry()

    raspuns1 = client.post(
        "/api/trust/telemetry",
        json=mesaj
    )

    raspuns2 = client.post(
        "/api/trust/telemetry",
        json=mesaj
    )

    assert raspuns1.json()["accepted"] is True
    assert raspuns2.json()["accepted"] is False
    assert raspuns2.json()["reason"] == "replay_detected"


# Verificam ultima stare autentificata
def test_trust_verified_state(client):

    mesaj = create_telemetry()

    client.post(
        "/api/trust/telemetry",
        json=mesaj
    )

    raspuns = client.get("/api/trust/state/T1")

    assert raspuns.status_code == 200
    assert raspuns.json()["status"] == "damaged"


# Verificam absenta unei stari autentificate
def test_trust_missing_state(client):

    raspuns = client.get("/api/trust/state/T999")

    assert raspuns.status_code == 404


# Verificam validarea datelor primite
def test_invalid_telemetry(client):

    raspuns = client.post(
        "/api/trust/telemetry",
        json={"tower_id": "T1"}
    )

    assert raspuns.status_code == 422


# Verificam comunicarea cu Frontend
@pytest.mark.parametrize("origine", [
    "https://aegis.bogdan-gabriel-mogos.workers.dev",
    "http://localhost:8787",
    "http://127.0.0.1:8787"
])
def test_cors(client, origine):

    raspuns = client.options(
        "/api/scenario",
        headers={
            "Origin": origine,
            "Access-Control-Request-Method": "GET"
        }
    )

    assert raspuns.status_code == 200

    assert raspuns.headers[
        "access-control-allow-origin"
    ] == origine


# Verificam jurnalul Trust expus prin API
def test_trust_events(client):

    raspuns = client.get("/api/trust/events")
    assert raspuns.status_code == 200
    assert raspuns.json() == {"events": []}

    mesaj = create_telemetry()
    client.post("/api/trust/telemetry", json=mesaj)
    client.post("/api/trust/telemetry", json=mesaj)
    client.post("/api/trust/telemetry", json={"tower_id": "T1"})

    raspuns = client.get("/api/trust/events")
    assert raspuns.status_code == 200

    date = raspuns.json()
    assert set(date) == {"events"}
    assert [
        (eveniment["accepted"], eveniment["reason"])
        for eveniment in date["events"]
    ] == [(True, "verified"), (False, "replay_detected")]

    for eveniment in date["events"]:
        assert set(eveniment) == {"tower_id", "timestamp", "accepted", "reason"}
        assert eveniment["tower_id"] == "T1"
        assert isinstance(eveniment["timestamp"], int)
