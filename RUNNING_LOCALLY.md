# Running Aegis Vector locally

The site (frontend) and the API (backend) live on two branches of the same repo.
Check them out side by side as worktrees:

```bash
git clone git@github.com:AegisVector2/aegis.git aegis
cd aegis
git worktree add ../aegis-frontend feat/liquid-glass-authentic   # static site + Cloudflare Worker
git worktree add ../aegis-backend  backend-regions-api           # FastAPI + flood & wildfire models
```

You need Python 3.12 and about 3 GB of free disk (PyTorch, Sentinel-2 cache). Node is only needed for `wrangler`.

## 1. Backend (FastAPI on :8000)

```bash
cd aegis-backend/backend
python3 -m venv .venv
.venv/bin/pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision   # CPU build, ~200 MB
.venv/bin/pip install -r requirements.txt
```

**Wildfire weights:** the checkpoint is 105 MB, over GitHub's file limit, so it is not in git.
Copy `sen2fire_boundary_unet.pt` (from the team Drive export `aegis_greece_fire_export/`) to:

```
backend/data/model/fire/sen2fire_boundary_unet.pt
```

Without it everything still works except running the wildfire model; the demo still shows the stored fire results.
The flood model weights are already in git (`backend/data/model/`).

Start the API:

```bash
.venv/bin/uvicorn main:app --port 8000 --reload
```

Check it at http://127.0.0.1:8000/docs.

## 2. Frontend (static site on :8787)

In a second terminal:

```bash
cd aegis-frontend/public
python3 -m http.server 8787
```

Open http://localhost:8787/ (homepage) or http://localhost:8787/demo/ (Aegis Command).
On `localhost` the site talks to the backend on `http://127.0.0.1:8000` automatically.
To point it somewhere else, add `?apiBase=http://host:port` to the URL.

The backend only accepts requests from origins listed in `backend/main.py` (CORS):
`localhost:8787`, `127.0.0.1:8787`, `localhost:5173`, `127.0.0.1:5173`, `localhost:3000` and the deployed site.

### Optional: run it like the deployed site

```bash
cd aegis-frontend
npm install
npx wrangler dev        # serves on :8787 through the Cloudflare Worker
```

This is how production behaves: the Worker serves the stored region results from `public/data/regions/`,
and there is no Python, so the "Run model" cards are hidden. Stop the `http.server` first; both use port 8787.

## 3. Using the demo

- **Region** (top right): Galați (Romania) or Greece (Thessaly).
- **Flood / Wildfire** (top left of the map): the map shows one hazard at a time.
  Cells, masts and power lines are recoloured by the selected hazard.
- **Flood model** card: runs the v4 flood ensemble on live weather for tomorrow, any date up to 9 days ahead,
  or replays the training flood/dry days. It takes a few seconds and needs internet (Open-Meteo).
- **Wildfire model** card (Greece only): runs the Sen2Fire U-Net on the 27 Jul 2023 Sentinel-2 pass,
  for all of Thessaly or one EMSR692 area. The first full run downloads about 200 MB of imagery from
  the public AWS archive (about 3 to 5 min). After that it is cached in `backend/data/cache/fire/`,
  and a full run takes about 1.5 min on CPU (a single area, a few seconds). Each run replaces the stored
  fire results for the region.

Click a cell, mast or coloured zone on the map to see its details on the right.

## 4. Running the models from the command line

```bash
cd aegis-backend/backend
.venv/bin/python -m services.forecast                          # flood: tomorrow, all regions
.venv/bin/python -m services.forecast --date 2023-09-07 --region grecia
.venv/bin/python -m services.fire                              # wildfire: all of Thessaly
.venv/bin/python -m services.fire --aoi EMSR692_AOI03          # wildfire: Larissa only
.venv/bin/python -m services.roads                             # blocked roads (flood + fire) for every region
```

Road networks are OpenStreetMap extracts in `backend/data/roads/`. A wildfire run rebuilds the
fire-cut roads by itself; run `services.roads` after changing flood layers or the road data.

Outputs go to `backend/data/regions/<region>/` and the API serves them straight away.
To publish new results on the deployed site, copy `fire.json`, `fire_exposure.json`,
`fire_zones.geojson`, `fire_perimeter.geojson`, `fire_cut_roads.geojson` and `flood_cut_roads.geojson`
into `aegis-frontend/public/data/regions/<region>/`.

## 5. Tests

```bash
cd aegis-backend/backend
.venv/bin/python -m pytest -q
```

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `address already in use` on 8000 or 8787 | Another server is still running: `ss -ltnp \| grep -E ':8000\|:8787'`, then stop it. |
| Demo says "Could not load regions" | The backend isn't running, or the page is on an origin that isn't in the CORS list. |
| No "Run model" cards | The backend isn't reachable (cards only appear when it is). |
| Wildfire run fails with "checkpoint not found" | Copy `sen2fire_boundary_unet.pt` into `backend/data/model/fire/`. |
| Wildfire run fails while downloading | Needs internet access to `earth-search.aws.element84.com` and `sentinel-cogs.s3.us-west-2.amazonaws.com`. |
| Backend code changes don't show up | Start uvicorn with `--reload`, or restart it. |
