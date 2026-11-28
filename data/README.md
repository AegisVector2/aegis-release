# Aegis Vector data preparation

This Python layer prepares event-specific rows for later flood-exposure modeling of cell sites. It combines OpenCelliD locations with mapped flood observations, mapping coverage, rainfall, forecast rainfall, terrain, population, EGMS, and optional modelled depth rasters. The preparation script writes GeoParquet plus a JSON quality report.

## Data currently available

The supplied workspace had no raw datasets or project source files, only a conversation export. I restored 1.1 GB of public source inputs: seven CHIRPS v3 observed-rainfall pentads, three CHIRPS3-GEFS lead-0 forecasts, seven Copernicus GLO-30 tiles, three EMSR293 observed-flood vector packages, and the EMSN224 geospatial archive plus its AOI01 geodatabase and modeled depth raster. See [raw/README.md](raw/README.md) and [raw/manifest.csv](raw/manifest.csv) for inventory and checksums.

The prior EMSR758 Pechea vector package and the OpenCelliD Romania export could not be restored. The source files for the 2018 and 2025 event areas are present, but no site-level feature tables have been regenerated because the tower inventory is missing. Once an OpenCelliD CSV export is placed at `data/raw/opencellid/ro.csv.gz`, use the commands in the raw-source notes to rebuild per-event tables.

The earlier audit reported 117 current OpenCelliD records inside mapped event coverage and one record intersecting a mapped flood. These are sparse, present-day estimated cell records, not confirmed historical towers. Thus the data can support an exploratory exposure/inspection-priority prototype, not a validated tower failure predictor.

## Setup and use

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-data.txt
python python/data_prep.py \
  --towers data/raw/opencellid/ro.csv.gz \
  --flood data/raw/copernicus_emsr758/flood_depth.shp \
  --coverage data/raw/copernicus_emsr758/aoi.shp \
  --rainfall data/raw/chirps3/pentads/chirps-v3.0.2024.09.1.tif \
  --forecast-rainfall data/raw/chirps_gefs/pentad_lead_0/c3g_2024.09.3.tif \
  --dem data/raw/copernicus_dem/tile.tif \
  --event-code EMSR758_AOI03 --event-date 2024-09-14 \
  --out data/processed/romania_2024_emsr758_site_event.parquet
```

Add `--flood-layer` or `--coverage-layer` for GeoPackages/geodatabases with named layers. Repeat raster arguments for additional tiles. For the 2025 EMSN224 product, use the `P01_MOD_InundationExtent` flood layer and `EMSN224_AOI_UTM35N` coverage layer. For EMSR293, run each mapped AOI as its own event-area table.

## Labels and modeling limits

- `flood_label=1` means a site point intersects a mapped flood polygon. `0` means it is within the provided mapping AOI and outside the polygon. Outside-AOI sites remain null.
- These labels are flood exposure, not observed telecom outage, equipment damage, severity, or repair-resource needs. Never use flood-depth/model outputs as an observed damage label.
- Separate predictors available before an event from event outcome layers to prevent target leakage. Flood extent and modelled depth are outcomes or post-event evidence, not pre-event predictors.
- Missing raster samples remain null. A flood depth of zero is not inferred from missing data.
- Public tower coordinates, coverage radii, population overlays, and hazard maps are approximations. Operator inventories, alarms, outage history, topology, and maintenance records are needed to train operational failure and repair models.
- GNSS jamming/spoofing receiver datasets belong in a separate receiver-integrity workflow; they do not indicate cellular site damage or cellular RF interference.
