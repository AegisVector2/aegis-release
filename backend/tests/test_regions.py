import hashlib
import json
import shutil
from zipfile import ZipFile

import pytest

from scripts import import_regions
from services import regions


REGIUNI = ("galati", "grecia")
STRATURI = {
    "predicted_flood_zones": ((3, 3), (("MultiPolygon",), ("MultiPolygon",))),
    "flood_extent": ((180, 598), (("Polygon",), ("Polygon",))),
    "telecom_impact_zones": ((45, 4), (("Polygon",), ("MultiPolygon",))),
    "power_grid_scored": ((383, 121), (("LineString", "Point", "Polygon"), ("LineString", "Point"))),
    "cascade_links": ((45, 83), (("LineString",), ("LineString",))),
    "cell_points": ((45, 255), (("Point",), ("Point",))),
    "physical_masts": ((6, 34), (("Point",), ("Point",))),
}


@pytest.fixture(scope="module")
def cataloage():
    return regions.validate_regional_data()


@pytest.fixture
def date_locale(tmp_path, monkeypatch):
    radacina = tmp_path / "regions"
    shutil.copytree(regions._ROOT, radacina)
    monkeypatch.setattr(regions, "_ROOT", radacina)
    return radacina


def test_list_regions():
    catalog = regions.list_regions()
    assert catalog["schema_version"] == 1
    assert [regiune["id"] for regiune in catalog["regions"]] == list(REGIUNI)
    assert [regiune["aoi_code"] for regiune in catalog["regions"]] == [
        "EMSR758_AOI03", "EMSR692_AOI03",
    ]


@pytest.mark.parametrize(
    "regiune,data,model,observate,categorii,linii,accuracy",
    [
        ("galati", "2024-09-14", "gd_tuned_ensemble", None, [3, 16, 16, 10], 6, 0.890625),
        ("grecia", None, None, 49, [36, 136, 60, 23], 27, 0.780625),
    ],
)
def test_manifest(regiune, data, model, observate, categorii, linii, accuracy, cataloage):
    manifest = regions.get_region_manifest(regiune)
    assert set(manifest) == {
        "schema_version", "region", "event_date", "source_archive", "source_manifest",
        "declared_active_flood_model", "kpis", "availability", "metrics",
    }
    assert manifest["schema_version"] == 1
    assert manifest["region"] in regions.list_regions()["regions"]
    assert manifest["region"]["id"] == regiune
    assert manifest["event_date"] == data
    assert manifest["declared_active_flood_model"] == model
    assert manifest["source_archive"] == f"{regiune}_export.zip"
    assert manifest["source_manifest"] == "site_export/model_manifest.json"

    numaratori = {strat["id"]: strat["feature_count"] for strat in cataloage[regiune]["layers"]}
    assert manifest["kpis"] == {
        "cell_points": numaratori["cell_points"],
        "physical_masts": numaratori["physical_masts"],
        "cell_risk_tiers": dict(zip(("Low", "Medium", "High", "Critical"), categorii)),
        "high_or_critical_cell_points": sum(categorii[2:]),
        "observed_flooded_cell_points": observate,
        "power_assets": numaratori["power_grid_scored"],
        "power_lines_flagged_as_intersecting_flood": linii,
        "flood_extent_features": numaratori["flood_extent"],
    }

    assert {metrica["provenance"] for metrica in manifest["metrics"]} == {"ml_reported"}
    acuratete = [metrica for metrica in manifest["metrics"] if metrica["name"] == "accuracy"]
    assert len(acuratete) == 1
    assert acuratete[0]["value"] == accuracy
    assert acuratete[0]["scope"] == manifest["region"]["aoi_code"]
    assert acuratete[0]["evaluation"] == "loeo_event_day"
    spatiala = next(m for m in manifest["metrics"] if m["evaluation"] == "spatial_hex")
    assert spatiala["scope"] == regiune


@pytest.mark.parametrize("regiune", REGIUNI)
def test_catalog_si_disponibilitate(regiune, cataloage):
    catalog = regions.list_region_layers(regiune)
    assert catalog == cataloage[regiune]
    assert catalog["region"] == regiune
    assert catalog["schema_version"] == 1
    assert [strat["id"] for strat in catalog["layers"]] == list(STRATURI)
    assert regions.get_region_manifest(regiune)["availability"] == dict.fromkeys(
        (
            "population_zones", "cell_mast_mapping", "observed_operational_status",
            "repair_durations", "verified_accessibility", "critical_services",
        ),
        False,
    )


@pytest.mark.parametrize("strat", STRATURI)
@pytest.mark.parametrize("regiune", REGIUNI)
def test_strat_octeti_si_geometrie(regiune, strat, cataloage):
    index = REGIUNI.index(regiune)
    catalog = next(d for d in cataloage[regiune]["layers"] if d["id"] == strat)
    numere, tipuri = STRATURI[strat]
    assert catalog["href"] == f"/api/regions/{regiune}/layers/{strat}"
    assert catalog["media_type"] == "application/geo+json"
    assert catalog["feature_count"] == numere[index]
    assert catalog["geometry_types"] == list(tipuri[index])
    assert catalog["empty_geometry_count"] == 0

    invalide = []
    if (regiune, strat) == ("galati", "flood_extent"):
        invalide = ["6", "9", "15", "32", "45", "125", "166", "172"]
    assert catalog["invalid_geometry_ids"] == invalide
    assert catalog["invalid_geometry_count"] == len(invalide)

    continut = regions.get_region_layer(regiune, strat)
    nume = f"{regiune}_{strat}.geojson"
    director = regions._ROOT / regiune
    dovezi = json.loads((director / "provenance.json").read_bytes())["files"][nume]
    assert isinstance(continut, bytes)
    assert continut == (director / nume).read_bytes()
    assert dovezi == {
        "stored_in_region": regiune,
        "zip_member": f"site_export/{nume}",
        "sha256": hashlib.sha256(continut).hexdigest(),
        "size_bytes": len(continut),
    }


def test_proprietati_regionale_si_null():
    galati = json.loads(regions.get_region_layer("galati", "cell_points"))
    grecia = json.loads(regions.get_region_layer("grecia", "cell_points"))
    assert galati["features"][0]["properties"]["osm_height_m"] is None
    assert "flooded_observed" not in galati["features"][0]["properties"]
    assert grecia["features"][0]["properties"]["flooded_observed"] is False
    assert "osm_height_m" not in grecia["features"][0]["properties"]


@pytest.mark.parametrize("regiune", ["necunoscuta", "../galati", "galati/../grecia", "/galati"])
def test_regiune_nepermisa(regiune):
    for functie in (regions.get_region_manifest, regions.list_region_layers):
        with pytest.raises(regions.UnknownRegionError):
            functie(regiune)
    with pytest.raises(regions.UnknownRegionError):
        regions.get_region_layer(regiune, "cell_points")


@pytest.mark.parametrize("strat", ["unknown", "../manifest.json", "sources/model_manifest.json", "/cell_points"])
def test_strat_nepermis(strat):
    with pytest.raises(regions.UnknownLayerError):
        regions.get_region_layer("galati", strat)


def test_legatura_in_afara_regiunii(date_locale, tmp_path):
    cale = date_locale / "galati" / "galati_cell_points.geojson"
    exterior = tmp_path / "exterior.geojson"
    cale.rename(exterior)
    cale.symlink_to(exterior)
    with pytest.raises(regions.RegionalDataUnavailableError):
        regions.get_region_layer("galati", "cell_points")


def test_strat_lipsa(date_locale):
    (date_locale / "galati" / "galati_cell_points.geojson").unlink()
    with pytest.raises(regions.RegionalDataUnavailableError):
        regions.get_region_layer("galati", "cell_points")
    with pytest.raises(regions.RegionalDataUnavailableError):
        regions.validate_regional_data()


@pytest.mark.parametrize("nume", ["galati_cell_points.geojson", "sources/model_manifest.json"])
def test_fisier_modificat(date_locale, nume):
    cale = date_locale / "galati" / nume
    cale.write_bytes(cale.read_bytes() + b" ")
    with pytest.raises(regions.RegionalDataValidationError, match="integritate"):
        regions.validate_regional_data()


def test_kpi_modificat(date_locale):
    cale = date_locale / "galati" / "manifest.json"
    manifest = json.loads(cale.read_bytes())
    manifest["kpis"]["cell_points"] += 1
    cale.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(regions.RegionalDataValidationError, match="manifest inconsistent"):
        regions.validate_regional_data()


@pytest.mark.parametrize(
    "tip,coordonate,mesaj",
    [
        ("Point", [], "geometrii goale"),
        ("Point", [181, 45], "WGS84"),
        ("Point", [20, 91], "WGS84"),
        ("Point", [float("inf"), 45], "JSON invalid"),
        ("LineString", [[20, 40], [21, 41]], "tip de geometrie nepermis"),
        ("Polygon", [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]], "ID-uri invalide"),
    ],
)
def test_geometrie_neasteptata(tip, coordonate, mesaj):
    strat = "flood_extent" if tip == "Polygon" else "cell_points"
    date = {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature", "id": "test", "properties": {},
            "geometry": {"type": tip, "coordinates": coordonate},
        }],
    }
    with pytest.raises(regions.RegionalDataValidationError, match=mesaj):
        regions._inspect_layer("grecia", strat, json.dumps(date).encode())


def test_import_reproductibil_si_conflict(date_locale, tmp_path, monkeypatch):
    arhive = []
    for regiune in REGIUNI:
        director = date_locale / regiune
        dovezi = json.loads((director / "provenance.json").read_bytes())
        arhiva = tmp_path / dovezi["source_archive"]
        with ZipFile(arhiva, "w") as arhiva_zip:
            for nume, date in dovezi["files"].items():
                sursa = date_locale / date["stored_in_region"] / nume
                arhiva_zip.writestr(date["zip_member"], sursa.read_bytes())
            arhiva_zip.writestr("../in_afara.txt", "membru nepermis")
        arhive.append(str(arhiva))
    destinatie = tmp_path / "import"
    monkeypatch.setattr(regions, "_ROOT", destinatie)
    monkeypatch.setattr("sys.argv", ["import_regions", *arhive])
    import_regions.main()
    import_regions.main()

    fisiere = [cale.relative_to(destinatie) for cale in destinatie.rglob("*") if cale.is_file()]
    assert len(fisiere) == 21
    assert not (tmp_path / "in_afara.txt").exists()
    for cale in fisiere:
        assert (destinatie / cale).read_bytes() == (date_locale / cale).read_bytes()

    conflict = destinatie / "grecia" / "manifest.json"
    conflict.write_bytes(b"diferit")
    lipsa = destinatie / "galati" / "manifest.json"
    lipsa.unlink()
    with pytest.raises(SystemExit, match="1"):
        import_regions.main()
    assert conflict.read_bytes() == b"diferit"
    assert not lipsa.exists()
