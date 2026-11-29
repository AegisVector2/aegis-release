from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
from services import regions
from services.regional_recover import STRATEGIES, compare_regional_recovery
from services.regional_scenario import build_regional_scenario, load_regional_snapshot
from services.regional_watch import list_regional_watch_assets


CALE = "/api/regions/{region}/recover/compare"


@pytest.fixture(scope="module")
def client():
    with TestClient(main.app) as client_api:
        yield client_api


def test_valori_implicite_si_orizont_automat(client):
    cale = CALE.format(region="galati")
    raspuns = client.post(cale, json={})
    assert raspuns.status_code == 200
    date = raspuns.json()
    assert date["schema_version"] == 1
    assert (date["seed"], date["profile"]) == (42, "watch_correlated-v1")
    assert date["simulation_horizon"] == max(48, date["strategies"]["conventional"]["total_repair_time"])
    explicit = {"seed": 42, "profile": "watch_correlated-v1", "simulation_horizon": None}
    assert client.post(cale, json=explicit).json() == date


@pytest.mark.parametrize(
    "regiune,profil,persoane_ore,ore_nod",
    [
        ("galati", "independent-v1", (114031, 56141, 56638), (580, 589, 588)),
        ("galati", "watch_correlated-v1", (116739, 62296, 63778), (585, 603, 603)),
        ("grecia", "independent-v1", (461550, 62230, 65602), (14032, 14097, 14099)),
        ("grecia", "watch_correlated-v1", (468522, 65233, 68605), (14087, 14247, 14249)),
    ],
)
def test_seed_42_sectiunea_33_si_concordanta_cu_motorul(client, regiune, profil, persoane_ore, ore_nod):
    raspuns = client.post(CALE.format(region=regiune), json={"seed": 42, "profile": profil})
    assert raspuns.status_code == 200
    date = raspuns.json()
    instantaneu = load_regional_snapshot(regiune)
    rezultat = compare_regional_recovery(instantaneu, profil, 42)
    assert {cheie: date[cheie] for cheie in rezultat} == rezultat
    assert tuple(date["strategies"]) == STRATEGIES
    assert tuple(date["strategies"][cheie]["person_hours_lost"] for cheie in STRATEGIES) == persoane_ore
    assert tuple(date["strategies"][cheie]["simulated_asset_hours_unavailable"] for cheie in STRATEGIES) == ore_nod

    scenariu = build_regional_scenario(instantaneu, profil, 42)
    parametri = asdict(scenariu.parameters)
    parametri["base_hours"] = list(parametri["base_hours"])
    parametri["supplement_hours"] = list(parametri["supplement_hours"])
    assert date["parameters"] == parametri
    eligibile = {nod.asset_id: nod.repair_hours for nod in scenariu.nodes if nod.failed and nod.accessible}
    statistici = {
        "galati": (45, 14, 1, 13),
        "grecia": (255, 77, 8, 69),
    }
    noduri, defecte, blocate, reparabile = statistici[regiune]
    conventional = rezultat["strategies"]["conventional"]
    assert date["initial_statistics"] == {
        "total_nodes": noduri,
        "operational_nodes": noduri - defecte,
        "failed_nodes": defecte,
        "inaccessible_nodes": blocate,
        "repairable_nodes": reparabile,
        "covered_zones": len(scenariu.zones),
        "initial_disconnected": conventional["initial_disconnected"],
        "critical_services": 0,
    }
    for strategie in date["strategies"].values():
        assert len(strategie["repair_order"]) == len(eligibile)
        assert set(strategie["repair_order"]) == eligibile.keys()
        assert strategie["timeline"][0] == conventional["timeline"][0]
        assert strategie["final_disconnected"] == conventional["final_disconnected"]
        assert strategie["simulation_horizon"] == date["simulation_horizon"]
        timp = 0
        for punct, activ in zip(strategie["timeline"][1:], strategie["repair_order"], strict=True):
            timp += eligibile[activ]
            assert (punct["asset_id"], punct["time"]) == (activ, timp)
        assert strategie["total_repair_time"] == timp
    for strategie, ore in zip(STRATEGIES[1:], ore_nod[1:], strict=True):
        diferente = date["deltas_vs_conventional"][strategie]
        indisponibilitate = diferente["simulated_asset_hours_unavailable"]
        assert indisponibilitate["saved"] == ore_nod[0] - ore < 0
        assert indisponibilitate["improvement_percent"] < 0
        for metrica in ("service_hours_lost", "weighted_service_hours_lost"):
            assert diferente[metrica] == {"saved": 0, "improvement_percent": None}


@pytest.mark.parametrize("seed", [0, 4294967295])
def test_seed_la_limite(client, seed):
    raspuns = client.post(CALE.format(region="galati"), json={"seed": seed})
    assert raspuns.status_code == 200
    assert raspuns.json()["seed"] == seed


@pytest.mark.parametrize(
    "corp,camp",
    [
        ('{"seed":-1}', "seed"),
        ('{"seed":4294967296}', "seed"),
        ('{"seed":1.5}', "seed"),
        ('{"seed":42.0}', "seed"),
        ('{"seed":true}', "seed"),
        ('{"seed":"42"}', "seed"),
        ('{"seed":NaN}', "seed"),
        ('{"profile":"other"}', "profile"),
        ('{"population":60000}', "population"),
        ('{"simulation_horizon":-1}', "simulation_horizon"),
        ('{"simulation_horizon":0}', "simulation_horizon"),
        ('{"simulation_horizon":true}', "simulation_horizon"),
        ('{"simulation_horizon":"100"}', "simulation_horizon"),
        ('{"simulation_horizon":NaN}', "simulation_horizon"),
        ('{"simulation_horizon":Infinity}', "simulation_horizon"),
        ('{"simulation_horizon":-Infinity}', "simulation_horizon"),
        ('{"simulation_horizon":1e999}', "simulation_horizon"),
    ],
)
def test_validare_request(client, corp, camp):
    raspuns = client.post(
        CALE.format(region="galati"), content=corp, headers={"Content-Type": "application/json"},
    )
    assert raspuns.status_code == 422
    eroare, = raspuns.json()["detail"]
    assert eroare["loc"] == ["body", camp]
    assert eroare["msg"] and eroare["type"]


def test_corp_obligatoriu(client):
    raspuns = client.post(CALE.format(region="galati"))
    assert raspuns.status_code == 422
    assert raspuns.json()["detail"][0]["loc"] == ["body"]


def test_orizont_insuficient(client):
    raspuns = client.post(CALE.format(region="galati"), json={"simulation_horizon": 1})
    assert raspuns.status_code == 422
    assert raspuns.json() == {"detail": "Insufficient simulation horizon"}


def test_orizont_explicit_si_pierderi_reziduale(client):
    cale = CALE.format(region="galati")
    automat = client.post(cale, json={"seed": 0}).json()
    ore = 20.5
    raspuns = client.post(cale, json={"seed": 0, "simulation_horizon": automat["simulation_horizon"] + ore})
    assert raspuns.status_code == 200
    explicit = raspuns.json()
    assert explicit["simulation_horizon"] == automat["simulation_horizon"] + ore
    assert explicit["scenario_id"] == automat["scenario_id"]

    for cheie, strategie in explicit["strategies"].items():
        baza = automat["strategies"][cheie]
        final = strategie["timeline"][-1]
        assert final["time"] == explicit["simulation_horizon"]
        assert final["asset_id"] is None
        assert final["disconnected"] == strategie["final_disconnected"] > 0
        assert final["reconnected"] == 0
        assert strategie["person_hours_lost"] == baza["person_hours_lost"] + ore * final["disconnected"]
        assert strategie["simulated_asset_hours_unavailable"] == (
            baza["simulated_asset_hours_unavailable"] + ore * explicit["initial_statistics"]["inaccessible_nodes"]
        )


@pytest.mark.parametrize(
    "eroare,cod,mesaj",
    [
        (regions.RegionalDataUnavailableError, 503, "Regional data unavailable"),
        (regions.RegionalDataValidationError, 500, "Regional data invalid"),
    ],
)
def test_erori_artefact(client, monkeypatch, eroare, cod, mesaj):
    def citeste(regiune, cale):
        raise eroare("/cale/privata")

    monkeypatch.setattr(regions, "_read", citeste)
    raspuns = client.post(CALE.format(region="galati"), json={})
    assert raspuns.status_code == cod
    assert raspuns.json() == {"detail": mesaj}


def test_eroare_interna(client, monkeypatch):
    def evalueaza(*argumente):
        raise RuntimeError("/cale/privata")

    monkeypatch.setattr(main, "evaluate_regional_scenario", evalueaza)
    raspuns = client.post(CALE.format(region="galati"), json={})
    assert raspuns.status_code == 500
    assert raspuns.json() == {"detail": "Internal recovery error"}


def test_regiune_necunoscuta(client):
    raspuns = client.post(CALE.format(region="necunoscuta"), json={})
    assert raspuns.status_code == 404
    assert raspuns.json() == {"detail": "Region not found"}


def test_provenienta_si_date_regionale_fara_mutatii(client):
    regiune = "galati"
    manifest = regions.get_region_manifest(regiune)
    inventar = list_regional_watch_assets(regiune)
    radacina = Path(regions.__file__).resolve().parents[1] / "data" / "regions"
    fisiere = {cale: cale.read_bytes() for cale in radacina.rglob("*") if cale.is_file()}
    copie = deepcopy(manifest)
    raspuns = client.post(CALE.format(region=regiune), json={})
    assert raspuns.status_code == 200
    date = raspuns.json()
    provenienta = date["provenance"]
    instantaneu = load_regional_snapshot(regiune)
    scenariu = build_regional_scenario(instantaneu, date["profile"], date["seed"])
    assert provenienta == {
        "synthetic_simulation": True,
        "coordinates": "regional_exports",
        "risk_signals": "ml",
        "nodes": "simulated_logical_network",
        "population": "synthetic",
        "coverage": "synthetic",
        "failures": "synthetic",
        "repair_durations": "synthetic",
        "effective_access_constraints": "synthetic",
        "crew_model": "single_sequential_crew",
        "travel": "not_modeled",
        "critical_services": "not_included",
        "builder_version": "1",
        "input_fingerprint": scenariu.input_fingerprint,
        "manifest_href": "/api/regions/galati/manifest",
        "source_archive": manifest["source_archive"],
        "source_manifest": manifest["source_manifest"],
        "event_date": manifest["event_date"],
        "availability": manifest["availability"],
    }
    assert date["limitations"]
    assert regions.get_region_manifest(regiune) == copie
    assert list_regional_watch_assets(regiune) == inventar
    assert {cale: cale.read_bytes() for cale in radacina.rglob("*") if cale.is_file()} == fisiere


def test_toate_rutele_rest_existente(client):
    rute = client.get("/openapi.json").json()["paths"]
    operatie, = rute[CALE].values()
    assert rute[CALE].keys() == {"post"}
    assert operatie["responses"].keys() == {"200", "404", "422", "500", "503"}
    existente = {
        "/": "get",
        "/api/health": "get",
        "/api/scenario": "get",
        "/api/regions": "get",
        "/api/regions/{region}/manifest": "get",
        "/api/regions/{region}/layers": "get",
        "/api/regions/{region}/layers/{layer}": "get",
        "/api/regions/{region}/watch/summary": "get",
        "/api/regions/{region}/watch/assets": "get",
        "/api/regions/{region}/watch/assets/{asset_id}": "get",
        "/api/watch/towers": "get",
        "/api/watch/summary": "get",
        "/api/recover/status": "get",
        "/api/recover/compare": "get",
        "/api/trust/telemetry": "post",
        "/api/trust/state/{tower_id}": "get",
        "/api/trust/events": "get",
    }
    # The /api/intel/* group (flood forecast, wildfire, roads) is covered by test_intel_api.py and test_fire_api.py.
    assert {cale: next(iter(metode)) for cale, metode in rute.items()
            if cale != CALE and not cale.startswith("/api/intel/")} == existente


def test_preflight_cors_post(client):
    raspuns = client.options(
        CALE.format(region="galati"),
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert raspuns.status_code == 200
    assert raspuns.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "POST" in raspuns.headers["access-control-allow-methods"]
    assert "content-type" in raspuns.headers["access-control-allow-headers"].lower()
