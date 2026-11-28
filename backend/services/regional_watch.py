from collections import Counter
from functools import lru_cache
from stat import S_ISREG

from models import (
    RegionalAssetStatistics,
    RegionalPowerStatistics,
    RegionalWatchAsset,
    RegionalWatchInventory,
    RegionalWatchProvenance,
    RegionalWatchSummary,
)
from services import regions


_CATEGORII = {
    "cell": ("cell_points", "OpenCelliD", "site_id"),
    "physical_mast": ("physical_masts", "OSM", "osm_id"),
}
_STRATURI = ("cell_points", "physical_masts", "power_grid_scored", "cascade_links")
_NIVELURI = ("Low", "Medium", "High", "Critical", "Unknown")
_ACCES = ("Passable", "Degraded", "Isolated", "Unconnected", "Unknown")
_CAMPURI = (
    "site_id", "osm_id", "radio", "risk_score", "risk_tier", "direct_flood_prob",
    "power_cascade_risk", "flooded_observed", "road_access_status", "crew_isolated",
    "dispatch_squad", "tactical_action", "failure_causes", "why",
)


class InvalidWatchFilterError(ValueError):
    """Filtru Regional Watch invalid."""


def _normalizeaza(regiune, tip, date, legatura):
    strat, sursa, camp_id = _CATEGORII[tip]
    proprietati = date["properties"]
    identificator = proprietati[camp_id]
    longitudine, latitudine = date["geometry"]["coordinates"]
    return RegionalWatchAsset.model_validate({
        **{camp: proprietati[camp] for camp in _CAMPURI if camp in proprietati},
        "asset_id": f"{regiune}:{tip}:{identificator}",
        "source_id": identificator,
        "asset_type": tip,
        "longitude": longitudine,
        "latitude": latitudine,
        "operational_status": None,
        "provenance": {"source": sursa, "layer": strat, "layer_href": legatura},
    }, strict=True)


def _statistici(active):
    niveluri = dict.fromkeys(_NIVELURI, 0)
    acces = dict.fromkeys(_ACCES, 0)
    cauze = Counter()
    date_cauze = False
    inundate = uscate = 0
    for activ in active:
        niveluri[activ.risk_tier or "Unknown"] += 1
        eticheta = (activ.road_access_status or "").split(" ", 1)[0]
        acces[eticheta if eticheta in acces else "Unknown"] += 1
        inundate += activ.flooded_observed is True
        uscate += activ.flooded_observed is False
        if activ.failure_causes is not None:
            date_cauze = True
            cauze.update(set(activ.failure_causes))
    return RegionalAssetStatistics(
        total=len(active),
        risk_tiers=niveluri,
        high_or_critical=niveluri["High"] + niveluri["Critical"],
        observed_flooded=inundate,
        observed_not_flooded=uscate,
        unknown_flood_exposure=len(active) - inundate - uscate,
        estimated_road_access=acces,
        failure_causes=dict(sorted(cauze.items())) if date_cauze else None,
        unknown_operational_status=sum(activ.operational_status is None for activ in active),
    )


def _statistici_energie(straturi, celule):
    tipuri = Counter()
    identificatori = set()
    linii = set()
    intersectii = 0
    for date in straturi["power_grid_scored"]:
        proprietati = date["properties"]
        identificator = proprietati["id"]
        tip = proprietati["power"]
        intersectie = proprietati["flood_intersects_extent"]
        if (not isinstance(identificator, str) or not identificator
                or identificator in identificatori
                or tip not in ("line", "transformer", "substation")
                or type(intersectie) is not bool):
            raise ValueError("Proprietati energetice invalide")
        identificatori.add(identificator)
        tipuri[tip] += 1
        if tip == "line":
            linii.add(identificator)
            intersectii += intersectie

    for date in straturi["cascade_links"]:
        proprietati = date["properties"]
        if proprietati["site_id"] not in celule or proprietati["nearest_line_id"] not in linii:
            raise ValueError("Referinta estimata de cascada invalida")

    return RegionalPowerStatistics(
        total=len(identificatori),
        by_type={tip: tipuri[tip] for tip in ("line", "substation", "transformer")},
        lines_flagged_as_intersecting_flood=intersectii,
        estimated_cascade_links=len(straturi["cascade_links"]),
    )


def _cheie_prioritate(activ):
    return activ.risk_score is None, -activ.risk_score if activ.risk_score is not None else 0, activ.asset_id


def _amprenta(regiune):
    cai = ("manifest.json", *(regions._layer_filename(regiune, strat) for strat in _STRATURI))
    amprenta = []
    for nume in cai:
        cale = regions._regional_path(regiune, nume)
        try:
            stare = cale.stat()
            if not S_ISREG(stare.st_mode):
                raise OSError("Artefactul nu este un fisier")
        except OSError as eroare:
            raise regions.RegionalDataUnavailableError(regiune) from eroare
        amprenta.append((cale, stare.st_ino, stare.st_size, stare.st_mtime_ns, stare.st_ctime_ns))
    return tuple(amprenta)


@lru_cache(maxsize=2)
def _incarca(regiune, amprenta):
    try:
        manifest = regions.get_region_manifest(regiune)
        if type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1:
            raise ValueError("Versiune de manifest nepermisa")
        if manifest["region"]["id"] != regiune:
            raise ValueError("Identificator regional inconsistent")
        legaturi = {strat: f"/api/regions/{regiune}/layers/{strat}" for strat in _STRATURI}
        provenienta = RegionalWatchProvenance.model_validate({
            "manifest_href": f"/api/regions/{regiune}/manifest",
            "source_archive": manifest["source_archive"],
            "source_manifest": manifest["source_manifest"],
            "event_date": manifest["event_date"],
            "declared_active_flood_model": manifest["declared_active_flood_model"],
            "layers": legaturi,
        }, strict=True)
        straturi = {}
        for strat in _STRATURI:
            continut = regions.get_region_layer(regiune, strat)
            _, straturi[strat] = regions._inspect_layer(regiune, strat, continut)

        inventar = []
        statistici = {}
        for tip, (strat, _, _) in _CATEGORII.items():
            active = [_normalizeaza(regiune, tip, date, legaturi[strat]) for date in straturi[strat]]
            inventar.extend(active)
            statistici[tip] = _statistici(active)
        index = {activ.asset_id: activ for activ in inventar}
        if len(index) != len(inventar):
            raise ValueError("Identificator de activ duplicat")
        celule = {activ.source_id for activ in inventar if activ.asset_type == "cell"}
        energie = _statistici_energie(straturi, celule)
        rezumat = RegionalWatchSummary(
            schema_version=1, region=regiune, assets_by_type=statistici,
            power=energie, provenance=provenienta,
        )
        if amprenta != _amprenta(regiune):
            raise regions.RegionalDataUnavailableError(regiune)
        return rezumat, tuple(sorted(inventar, key=_cheie_prioritate)), index
    except (KeyError, TypeError, ValueError, OverflowError) as eroare:
        raise regions.RegionalDataValidationError(regiune) from eroare


def get_regional_watch_summary(region):
    """Returneaza statisticile si provenienta exportului regional."""
    rezumat, _, _ = _incarca(region, _amprenta(region))
    return rezumat.model_copy(deep=True)


def list_regional_watch_assets(region, asset_type=None, risk_tier=None):
    """Returneaza inventarul filtrat, in ordinea descrescatoare a scorului."""
    if region not in {date["id"] for date in regions.list_regions()["regions"]}:
        raise regions.UnknownRegionError(region)
    if asset_type is not None and asset_type not in _CATEGORII:
        raise InvalidWatchFilterError("Invalid asset_type filter")
    if risk_tier is not None and risk_tier not in _NIVELURI:
        raise InvalidWatchFilterError("Invalid risk_tier filter")
    _, inventar, _ = _incarca(region, _amprenta(region))
    active = [
        activ.model_copy(deep=True) for activ in inventar
        if (asset_type is None or activ.asset_type == asset_type)
        and (risk_tier is None or (activ.risk_tier or "Unknown") == risk_tier)
    ]
    return RegionalWatchInventory(schema_version=1, region=region, assets=active)


def get_regional_watch_asset(region, asset_id):
    """Returneaza activul regional sau None pentru un ID necunoscut."""
    _, _, index = _incarca(region, _amprenta(region))
    activ = index.get(asset_id)
    return activ.model_copy(deep=True) if activ is not None else None
