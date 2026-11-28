import hashlib
import json
import math
from pathlib import Path

from shapely.errors import ShapelyError
from shapely.geometry import shape


_ROOT = Path(__file__).resolve().parents[1] / "data" / "regions"

_REGIONS = {
    "galati": {
        "id": "galati", "name": "Galați", "country_code": "RO",
        "activation_code": "EMSR758", "aoi_code": "EMSR758_AOI03",
    },
    "grecia": {
        "id": "grecia", "name": "Grecia", "country_code": "GR",
        "activation_code": "EMSR692", "aoi_code": "EMSR692_AOI03",
    },
}
_LAYERS = {
    "predicted_flood_zones": {"Polygon", "MultiPolygon"},
    "flood_extent": {"Polygon", "MultiPolygon"},
    "telecom_impact_zones": {"Polygon", "MultiPolygon"},
    "power_grid_scored": {"Point", "LineString", "Polygon"},
    "cascade_links": {"LineString"},
    "cell_points": {"Point"},
    "physical_masts": {"Point"},
}
_SOURCES = ("model_manifest.json", "flood_v2_metrics.json")
_INVALID_IDS = {
    ("galati", "flood_extent"): ("6", "9", "15", "32", "45", "125", "166", "172"),
}
_TIERS = ("Low", "Medium", "High", "Critical")


class UnknownRegionError(ValueError):
    """Regiunea nu figureaza in registru."""


class UnknownLayerError(ValueError):
    """Stratul nu figureaza in registru."""


class RegionalDataUnavailableError(OSError):
    """Artefactul regional nu poate fi citit in siguranta."""


class RegionalDataValidationError(ValueError):
    """Datele nu respecta contractul sau dovezile de integritate."""


def _regional_path(region, cale_relativa):
    if region not in _REGIONS:
        raise UnknownRegionError(region)
    radacina = _ROOT.resolve()
    director = radacina / region
    try:
        cale = (director / cale_relativa).resolve()
        if radacina != _ROOT or director.resolve() != director or not cale.is_relative_to(director):
            raise RegionalDataUnavailableError(f"{region}: cale regionala nesigura")
    except (OSError, RuntimeError) as eroare:
        raise RegionalDataUnavailableError(f"{region}: cale regionala indisponibila") from eroare
    return cale


def _read(region, cale_relativa):
    cale = _regional_path(region, cale_relativa)
    try:
        return cale.read_bytes()
    except OSError as eroare:
        raise RegionalDataUnavailableError(f"{region}/{cale_relativa}") from eroare


def _layer_filename(region, layer):
    if region not in _REGIONS:
        raise UnknownRegionError(region)
    if layer not in _LAYERS:
        raise UnknownLayerError(layer)
    return f"{_REGIONS[region]['id']}_{layer}.geojson"


def _storage_region(regiune, cale):
    # Exporturile livreaza aceeasi sursa de metrici Flood v2.
    if cale == "sources/flood_v2_metrics.json":
        return "galati"
    return regiune


def _reject_constant(valoare):
    raise ValueError(f"Constanta JSON nepermisa: {valoare}")


def _json(continut, eticheta):
    try:
        return json.loads(continut, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as eroare:
        raise RegionalDataValidationError(f"{eticheta}: JSON invalid") from eroare


def _check_coordinates(coordonate):
    if not isinstance(coordonate, list):
        raise ValueError("coordonate invalide")
    if not coordonate:
        return
    if isinstance(coordonate[0], list):
        for element in coordonate:
            _check_coordinates(element)
        return
    if len(coordonate) != 2 or any(
        type(valoare) not in (int, float) or not math.isfinite(valoare)
        for valoare in coordonate
    ):
        raise ValueError("pozitie bidimensionala invalida")
    lon, lat = coordonate
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError("coordonate in afara limitelor WGS84")


def _inspect_layer(region, layer, continut):
    eticheta = f"{region}/{layer}"
    document = _json(continut, eticheta)
    if (
        not isinstance(document, dict)
        or document.get("type") != "FeatureCollection"
        or not isinstance(document.get("features"), list)
    ):
        raise RegionalDataValidationError(f"{eticheta}: se asteapta FeatureCollection")

    tipuri = set()
    invalide = []
    goale = 0
    for index, feature in enumerate(document["features"]):
        try:
            if feature["type"] != "Feature" or not isinstance(feature["properties"], dict):
                raise ValueError("structura Feature invalida")
            geometrie = feature["geometry"]
            tip = geometrie["type"]
            if tip not in _LAYERS[layer]:
                raise ValueError(f"tip de geometrie nepermis: {tip}")
            _check_coordinates(geometrie["coordinates"])
            forma = shape(geometrie)
            tipuri.add(tip)
            if forma.is_empty:
                goale += 1
            elif not forma.is_valid:
                invalide.append(feature.get("id", index))
        except (KeyError, TypeError, ValueError, OverflowError, RecursionError, ShapelyError) as eroare:
            raise RegionalDataValidationError(f"{eticheta}, feature {index}: {eroare}") from eroare

    asteptate = _INVALID_IDS.get((region, layer), ())
    if goale or sorted(invalide, key=str) != sorted(asteptate, key=str):
        raise RegionalDataValidationError(
            f"{eticheta}: {goale} geometrii goale, ID-uri invalide {invalide}; "
            f"exceptii cunoscute {list(asteptate)}"
        )

    return {
        "id": layer,
        "href": f"/api/regions/{region}/layers/{layer}",
        "media_type": "application/geo+json",
        "feature_count": len(document["features"]),
        "geometry_types": sorted(tipuri),
        "invalid_geometry_count": len(invalide),
        "empty_geometry_count": goale,
        "invalid_geometry_ids": invalide,
    }, document["features"]


def _count_kpis(straturi):
    categorii = dict.fromkeys(_TIERS, 0)
    observate = []
    for celula in straturi["cell_points"]:
        proprietati = celula["properties"]
        categorii[proprietati["risk_tier"]] += 1
        if "flooded_observed" in proprietati:
            observate.append(proprietati["flooded_observed"])

    linii = 0
    for activ in straturi["power_grid_scored"]:
        proprietati = activ["properties"]
        if proprietati["power"] == "line" and proprietati["flood_intersects_extent"] is True:
            linii += 1

    return {
        "cell_points": len(straturi["cell_points"]),
        "physical_masts": len(straturi["physical_masts"]),
        "cell_risk_tiers": categorii,
        "high_or_critical_cell_points": categorii["High"] + categorii["Critical"],
        "observed_flooded_cell_points": observate.count(True) if observate else None,
        "power_assets": len(straturi["power_grid_scored"]),
        "power_lines_flagged_as_intersecting_flood": linii,
        "flood_extent_features": len(straturi["flood_extent"]),
    }


def _build_manifest(regiune, arhiva, continuturi, straturi):
    cale_manifest = "sources/model_manifest.json"
    cale_metrici = "sources/flood_v2_metrics.json"
    original = _json(continuturi[cale_manifest], cale_manifest)
    evaluari = _json(continuturi[cale_metrici], cale_metrici)
    regiune_info = _REGIONS[regiune]
    aoi = regiune_info["aoi_code"]
    metrici = []

    def adauga(model, nume, valoare, domeniu, protocol, cale, camp):
        if type(valoare) not in (int, float) or not 0 <= valoare <= 1:
            raise ValueError(f"metrica invalida: {camp}")
        metrici.append({
            "model": model, "name": nume, "value": valoare, "unit": "ratio",
            "scope": domeniu, "evaluation": protocol,
            "source_file": f"site_export/{Path(cale).name}",
            "source_field": camp, "provenance": "ml_reported",
        })

    camp = "mean_9event_loeo_roc_auc"
    adauga("flood_v2", "roc_auc", evaluari[camp], "9_events", "loeo_mean", cale_metrici, camp)
    camp = f"{regiune}_hex_spatial_auc"
    adauga("flood_v2", "roc_auc", evaluari[camp], regiune, "spatial_hex", cale_metrici, camp)
    for index, eveniment in enumerate(evaluari["per_event"]):
        if eveniment["event_code"] != aoi:
            continue
        for camp, nume, protocol in (
            ("v2_all_roc_auc", "roc_auc", "loeo_all"),
            ("v2_evday_roc_auc", "roc_auc", "loeo_event_day"),
            ("v2_evday_acc", "accuracy", "loeo_event_day"),
            ("v2_evday_f1", "f1", "loeo_event_day"),
        ):
            adauga(
                "flood_v2", nume, eveniment[camp], aoi, protocol,
                cale_metrici, f"per_event[{index}].{camp}",
            )

    if regiune == "galati":
        prefix = "flood_model.galati_holdout_emsr758"
        for nume in ("roc_auc", "pr_auc", "brier_score"):
            adauga(
                "flood_lgbm_model", nume, original["flood_model"]["galati_holdout_emsr758"][nume],
                "EMSR758", "holdout", cale_manifest, f"{prefix}.{nume}",
            )

    date = {celula["properties"].get("event_date") for celula in straturi["cell_points"]}
    return {
        "schema_version": 1,
        "region": regiune_info.copy(),
        "event_date": date.pop() if len(date) == 1 else None,
        "source_archive": arhiva,
        "source_manifest": "site_export/model_manifest.json",
        "declared_active_flood_model": original.get("active_flood_model"),
        "kpis": _count_kpis(straturi),
        "availability": {
            "population_zones": False,
            "cell_mast_mapping": False,
            "observed_operational_status": False,
            "repair_durations": False,
            "verified_accessibility": False,
            "critical_services": False,
        },
        "metrics": metrici,
    }


def list_regions():
    """Returneaza catalogul regiunilor."""
    return {"schema_version": 1, "regions": [date.copy() for date in _REGIONS.values()]}


def get_region_manifest(region):
    """Returneaza manifestul normalizat al regiunii."""
    return _json(_read(region, "manifest.json"), f"{region}/manifest.json")


def list_region_layers(region):
    """Returneaza catalogul straturilor si rezultatele validarii geometrice."""
    if region not in _REGIONS:
        raise UnknownRegionError(region)
    catalog = []
    for strat in _LAYERS:
        detalii, _ = _inspect_layer(region, strat, get_region_layer(region, strat))
        catalog.append(detalii)
    return {"schema_version": 1, "region": region, "layers": catalog}


def get_region_layer(region, layer):
    """Returneaza octetii originali ai stratului autorizat."""
    return _read(region, _layer_filename(region, layer))


def validate_regional_data():
    """Verifica integritatea, geometria si KPI-urile. Returneaza cataloagele."""
    cataloage = {}
    for regiune in _REGIONS:
        dovezi = _json(_read(regiune, "provenance.json"), f"{regiune}/provenance.json")
        cai = [_layer_filename(regiune, strat) for strat in _LAYERS]
        cai.extend(f"sources/{nume}" for nume in _SOURCES)
        try:
            if dovezi["schema_version"] != 1:
                raise ValueError("versiune de provenienta nepermisa")
            fisiere = dovezi["files"]
            if set(fisiere) != set(cai):
                raise ValueError("lista fisierelor de provenienta difera de registru")
            continuturi = {}
            for cale in cai:
                stocare = _storage_region(regiune, cale)
                continut = _read(stocare, cale)
                asteptat = {
                    "stored_in_region": stocare,
                    "zip_member": f"site_export/{Path(cale).name}",
                    "sha256": hashlib.sha256(continut).hexdigest(),
                    "size_bytes": len(continut),
                }
                if fisiere[cale] != asteptat:
                    raise ValueError(f"integritate esuata pentru {cale}")
                continuturi[cale] = continut
        except (KeyError, TypeError, ValueError) as eroare:
            raise RegionalDataValidationError(f"{regiune}: {eroare}") from eroare

        catalog = []
        straturi = {}
        for strat in _LAYERS:
            cale = _layer_filename(regiune, strat)
            detalii, straturi[strat] = _inspect_layer(regiune, strat, continuturi[cale])
            catalog.append(detalii)

        try:
            arhiva = dovezi["source_archive"]
            if not isinstance(arhiva, str) or arhiva != Path(arhiva).name:
                raise ValueError("nume de arhiva invalid")
            manifest_asteptat = _build_manifest(regiune, arhiva, continuturi, straturi)
        except (KeyError, TypeError, ValueError) as eroare:
            raise RegionalDataValidationError(f"{regiune}: manifest nereproductibil") from eroare
        if get_region_manifest(regiune) != manifest_asteptat:
            raise RegionalDataValidationError(f"{regiune}: manifest inconsistent")
        cataloage[regiune] = {"schema_version": 1, "region": regiune, "layers": catalog}
    return cataloage
