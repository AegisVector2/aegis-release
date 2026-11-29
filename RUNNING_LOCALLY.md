# Running Aegis Vector locally

This branch (`all-in-one`) has everything in one checkout:

```
backend/     FastAPI: Watch / Trust / Recover (README.md) + the Intel part (flood forecast, wildfire model, blocked roads)
public/      the website and the Aegis Command demo (plain HTML / CSS / JS)
src/         Cloudflare Worker that serves the site and the stored Intel results
data/, python/   data preparation scripts
```

You need Python 3.12 and about 3 GB of free disk (PyTorch and the Sentinel-2 cache).

## 1. Backend (port 8000)

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt          # API + tests
```

The Intel part (flood forecast, wildfire model, blocked roads) needs more packages. They are in a separate file
so the small production Docker image stays small:

```bash
.venv/bin/pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision   # CPU build, ~200 MB
.venv/bin/pip install -r requirements-intel.txt
```

**Wildfire weights:** `sen2fire_boundary_unet.pt` is 105 MB, too big for GitHub, so it is not in the repo.
Copy it (from the team Drive export `aegis_greece_fire_export/`) to:

```
backend/data/model/fire/sen2fire_boundary_unet.pt
```

Without it everything works except running the wildfire model. The demo still shows the stored fire results.

Start the API:

```bash
.venv/bin/uvicorn main:app --port 8000 --reload
```

Docs: http://127.0.0.1:8000/docs

## 2. Website (port 8787)

In a second terminal:

```bash
cd public
python3 -m http.server 8787
```

Open http://localhost:8787/ (home page) or http://localhost:8787/demo/ (Aegis Command).
On `localhost` the page talks to the backend on `http://127.0.0.1:8000`. To use another address add
`?apiBase=http://host:port` to the URL.

The backend only accepts requests from the origins in its CORS list (`backend/main.py`),
so use port 8787 or 5173 for the website.

### Like production (Cloudflare Worker)

```bash
npm install
npx wrangler dev        # port 8787, needs Node 22
```

The Worker serves the files in `public/data/regions/`, so there is no Python and the "Run model" cards are hidden.

## 3. The two region APIs

There are two sets of regional endpoints and they do not overlap:

| Prefix | What | Code |
|---|---|---|
| `/api/regions/...` | Watch / Recover per region, validated region data | `services/regions.py`, `regional_*.py` |
| `/api/intel/...` | Flood forecast, wildfire model, blocked roads (used by the demo) | `services/forecast.py`, `fire.py`, `roads.py` |

Both read from `backend/data/regions/<region>/`. The teammate's `manifest.json` is used by the first one,
the demo's manifest is `intel_manifest.json`.

## 4. Using the demo

- **Region** (top right): Galați (Romania) or Greece (Thessaly).
- **Flood / Wildfire** (top left of the map): one hazard at a time. Cells, masts and power lines change color with it.
- **Legend**: click a level to hide it, or tick "only flooded or cut off" / "only inside the fire".
- **Blocked roads**: roads inside the flood (observed or predicted) or inside the fire perimeter. Click a road for details.
- **Flood model** card: runs the v4 flood model on live weather for tomorrow, any day up to 9 days ahead,
  or replays the training flood and dry days. Needs internet (Open-Meteo).
- **Wildfire model** card (Greece only): runs the Sen2Fire U-Net on the Sentinel-2 pass of 27 Jul 2023,
  for all of Thessaly or one area. The first full run downloads about 200 MB from the public AWS archive
  (3 to 5 minutes), later runs use `backend/data/cache/fire/` and take about a minute on CPU.
  **A run replaces the stored fire results of the region.**

## 5. Running the models from the command line

```bash
cd backend
.venv/bin/python -m services.forecast                          # flood forecast for tomorrow, all regions
.venv/bin/python -m services.forecast --date 2023-09-07 --region grecia
.venv/bin/python -m services.fire                              # wildfire, all of Thessaly
.venv/bin/python -m services.fire --aoi EMSR692_AOI03          # wildfire, Larissa only
.venv/bin/python -m services.roads                             # blocked roads for every region
```

The results go to `backend/data/regions/<region>/` and the API serves them right away. To show new results
on the deployed site, copy `fire.json`, `fire_exposure.json`, `fire_zones.geojson`, `fire_perimeter.geojson`,
`fire_cut_roads.geojson` and `flood_cut_roads.geojson` into `public/data/regions/<region>/`.

The road networks are OpenStreetMap files in `backend/data/roads/`.

## 6. Tests

```bash
cd backend
.venv/bin/python -m pytest -q
```

## Problems

| Problem | Fix |
| --- | --- |
| `address already in use` | Another server is running: `ss -ltnp \| grep -E ':8000\|:8787'`, then stop it. |
| Demo says "Could not load regions" | Backend not running, or the page is on a port that is not in the CORS list. |
| No "Run model" cards | The cards only appear when the backend answers. |
| Wildfire run says "checkpoint not found" | Copy `sen2fire_boundary_unet.pt` to `backend/data/model/fire/`. |
| Wildfire run fails while downloading | It needs internet access to `earth-search.aws.element84.com` and `sentinel-cogs.s3.us-west-2.amazonaws.com`. |
| Backend changes are not visible | Start uvicorn with `--reload` or restart it. |
