# Raw data sources and rebuild notes

Place source downloads under `data/raw/` using the layout below. Source files are intentionally excluded from version control; retain each provider's attribution and terms alongside local copies.

| Data | Suggested location | Purpose / limitation |
|---|---|---|
| OpenCelliD Romania export | `opencellid/ro.csv.gz` | Estimated, crowd-sourced cell locations and radii; requires a token/account. Not a verified historical tower inventory. |
| Copernicus EMS EMSR758 package | `copernicus_emsr758/` | September 2024 Pechea flood depth and AOI vector layers. |
| Copernicus EMS EMSN224 geospatial package | `copernicus_emsn224/` | July 2025 Suceava–Neamț mapped inundation extent, AOI, and model depth. The full archive is large; extract only needed vectors/rasters. |
| Copernicus EMS EMSR293 vectors | `copernicus_emsr293/` | 2018 Botoșani, Trotuș, and Ozun observed flood and AOI layers. |
| CHIRPS v3 pentads | `chirps3/pentads/` | Historical observed precipitation around event windows. |
| CHIRPS3-GEFS lead-0 | `chirps_gefs/pentad_lead_0/` | Forecast precipitation snapshots; not a long forecast archive. |
| Copernicus GLO-30 DEM | `copernicus_dem/` | Terrain elevation features. |
| EFAS/GloFAS river series | `efas_glofas/` | High-value next addition for river discharge/stage; historical access may require an ECMWF account. Keep raw GRIB/NetCDF with metadata. |
| EGMS | `egms/` | Ground-motion features; access and product selection may require EU Login. |
| GHSL population | `ghsl/` | Population context; not a direct measure of subscribers served. |

The previous working environment recorded five prepared event-area tables, but those binaries and the OpenCelliD export were not present in the supplied workspace. The rebuild has restored CHIRPS observed rain and CHIRPS3-GEFS lead-0 snapshots for the event windows, seven Copernicus GLO-30 tiles, three EMSR293 vector packages, and the EMSN224 geospatial archive with its AOI01 geodatabase and modeled depth raster. `manifest.csv` records checksums for downloaded source archives/rasters. EMSR758 vectors and the OpenCelliD export are still missing, so event Parquet tables cannot yet be regenerated. No damage/outage/repair labels were created.

## Event preparation

Run `python/data_prep.py` once sources have been placed locally. Repeat the relevant raster options to pass multiple tiles. A mapped AOI is required to create negative flood-exposure labels; towers outside the AOI remain null/unknown. Flood-depth values are retained only for positive flood intersections to avoid treating missing depth as zero.

Useful source portals: [Copernicus EMS Rapid Mapping](https://mapping.emergency.copernicus.eu/), [CHIRPS](https://www.chc.ucsb.edu/data/chirps), [Copernicus DEM](https://spacedata.copernicus.eu/collections/copernicus-digital-elevation-model), [EFAS/GloFAS downloads](https://european-flood.emergency.copernicus.eu/data-download), [EGMS](https://egms.land.copernicus.eu/), [GHSL](https://human-settlement.emergency.copernicus.eu/download.php), [OpenCelliD](https://www.opencellid.org/downloads.php).
