import json

import httpx
import pytest

from models import Telemetry
from scripts.simulate_telemetry import main
from services.loader import load_scenario
from services.trust import TrustService, verify_signature


# Simulam API-ul prin httpx si verificam mesajele cu serviciul Trust.
def test_simulate_telemetry(monkeypatch, capsys):

    chei = {"T1": "test-key-1", "T3": "test-key-3", "T999": "unused-key"}
    monkeypatch.setenv("AEGIS_TRUST_KEYS", json.dumps(chei))
    monkeypatch.setenv("AEGIS_API_URL", "http://example.test")
    trust = TrustService({
        id_antena: cheie.encode() for id_antena, cheie in chei.items()
    })

    scenariu = load_scenario()
    antene = [antena.model_dump() for antena in scenariu["towers"]]
    mesaje = []

    def api(cerere):

        assert cerere.url.host == "example.test"

        if cerere.method == "GET":
            assert cerere.url.path == "/api/scenario"
            return httpx.Response(200, json={
                "name": scenariu["name"],
                "source": scenariu["source"],
                "towers": antene,
                "population_zones": []
            })

        assert cerere.method == "POST"
        assert cerere.url.path == "/api/trust/telemetry"
        mesaj = Telemetry.model_validate_json(cerere.content)
        mesaje.append(mesaj)

        return httpx.Response(200, json=trust.verify_telemetry(mesaj))

    assert main(httpx.MockTransport(api)) == 0
    valid1, valid2, replay, invalid, expirat = mesaje
    assert [(mesaj.tower_id, mesaj.status) for mesaj in (valid1, valid2)] == [
        (antena["id"], antena["status"])
        for antena in antene
        if antena["id"] in chei
    ]
    assert replay == valid1
    assert len({mesaj.nonce for mesaj in (valid1, valid2, invalid, expirat)}) == 4
    assert verify_signature(expirat, chei[expirat.tower_id].encode())

    iesire = capsys.readouterr().out
    for motiv in ("verified", "replay_detected", "invalid_signature", "expired_timestamp"):
        assert f"{motiv} - OK" in iesire
    assert all(cheie not in iesire for cheie in chei.values())


@pytest.mark.parametrize("configuratie", [None, "secret-invalid-json", '{"T1": 42}'])
def test_configuratie_invalida(monkeypatch, capsys, configuratie):

    monkeypatch.delenv("AEGIS_TRUST_KEYS", raising=False)
    if configuratie is not None:
        monkeypatch.setenv("AEGIS_TRUST_KEYS", configuratie)

    def api(cerere):
        pytest.fail("Simulatorul a apelat API-ul fara configuratie valida.")

    assert main(httpx.MockTransport(api)) == 1
    iesire = capsys.readouterr().out
    assert "AEGIS_TRUST_KEYS" in iesire
    assert "secret-invalid-json" not in iesire


def test_eroare_http(monkeypatch, capsys):

    monkeypatch.setenv("AEGIS_TRUST_KEYS", '{"T1": "test-key"}')
    monkeypatch.delenv("AEGIS_API_URL", raising=False)

    def api(cerere):
        assert str(cerere.url) == "http://127.0.0.1:8000/api/scenario"
        return httpx.Response(503, text="test-key")

    assert main(httpx.MockTransport(api)) == 1
    iesire = capsys.readouterr().out
    assert "HTTP 503" in iesire
    assert "test-key" not in iesire


def test_fara_chei_pentru_antenele_din_scenariu(monkeypatch, capsys):

    monkeypatch.setenv("AEGIS_TRUST_KEYS", '{"T999": "test-key"}')

    def api(cerere):
        assert cerere.method == "GET"
        return httpx.Response(200, json={
            "name": "Test",
            "source": "simulated",
            "towers": [],
            "population_zones": []
        })

    assert main(httpx.MockTransport(api)) == 1
    assert "Nicio antena" in capsys.readouterr().out
