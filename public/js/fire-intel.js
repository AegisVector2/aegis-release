// Wildfire part of the demo: fire zones on the map, the numbers on top,
// and the card that runs the wildfire model on the backend.

import { makeEl, fmt, pct, makeRows, matchExpression } from "./utils.js";
import * as api from "./services/regions.js";

export const FIRE_COLORS = { Low: "#fbbf24", Moderate: "#f97316", Extreme: "#b91c1c" };

const kpiPanel = document.getElementById("intel-kpis");
const rightPanel = document.getElementById("right-panel");
const card = document.getElementById("intel-fire-card");
const aoiSelect = document.getElementById("intel-fire-aoi");
const runButton = document.getElementById("intel-fire-run");
const result = document.getElementById("intel-fire-result");

const EMPTY = { type: "FeatureCollection", features: [] };

// the zones are drawn weakest first (Low contains Moderate contains Extreme)
const FIRE_LAYERS = [
  {
    id: "intel-fire-zones",
    source: "fire_zones",
    type: "fill",
    paint: {
      "fill-color": matchExpression(["get", "severity"], FIRE_COLORS, FIRE_COLORS.Low),
      "fill-opacity": ["match", ["get", "severity"], "Low", 0.18, "Moderate", 0.28, 0.42]
    }
  },
  {
    id: "intel-fire-perimeter",
    source: "fire_perimeter",
    type: "line",
    paint: {
      "line-color": "#7f1d1d",
      "line-width": ["interpolate", ["linear"], ["zoom"], 8, 0.6, 13, 1.8]
    }
  }
];

let map = null;
let active = false;     // the fire layers are only shown in wildfire mode
let info = null;        // what /fire/info said (null = backend not running)
let region = null;
let fireData = null;    // { summary, exposure, zones, perimeter } of the region
let pollTimer = null;


// 404 means "not there yet", so it is not an error
function optional(promise) {
  return promise.catch(function (error) {
    if (error.status === 404) {
      return null;
    }
    throw error;
  });
}

function imageryDate(summary) {
  if (summary && summary.imagery_datetime) {
    return summary.imagery_datetime.slice(0, 10);
  }
  return "—";
}

function hasFireModel() {
  return info !== null && info.regions[region] !== undefined;
}


// copies the fire numbers of every asset into its properties
// (masts and cells are found by site_id, power lines by id)
export function withFireExposure(collection, scores, key) {
  if (!scores) {
    return collection;
  }
  if (!key) {
    key = "site_id";
  }
  const features = [];
  for (const feature of collection.features) {
    const props = feature.properties || {};
    const score = scores[props[key]];
    if (score) {
      features.push({ ...feature, properties: { ...props, ...score } });
    } else {
      features.push(feature);
    }
  }
  return { ...collection, features: features };
}

export function fireDetailRows(properties) {
  if (properties.direct_fire_prob == null) {
    return [];
  }
  let severity = properties.fire_severity_class;
  if (!severity) {
    severity = "—";
  }
  return [
    ["Direct Wildfire", pct(properties.direct_fire_prob, 1) + " · " + severity],
    ["Flood + Fire (Noisy-OR)", pct(properties.p_direct_combined, 1)]
  ];
}


function updateVisibility() {
  if (!map) {
    return;
  }
  const show = fireData !== null && active;
  for (const layer of FIRE_LAYERS) {
    map.setLayoutProperty(layer.id, "visibility", show ? "visible" : "none");
  }
}

function updateMapData() {
  if (!map) {
    return;
  }
  if (fireData && fireData.zones) {
    map.getSource("intel-fire_zones").setData(fireData.zones);
  } else {
    map.getSource("intel-fire_zones").setData(EMPTY);
  }
  if (fireData && fireData.perimeter) {
    map.getSource("intel-fire_perimeter").setData(fireData.perimeter);
  } else {
    map.getSource("intel-fire_perimeter").setData(EMPTY);
  }
  updateVisibility();
}

function updateCard() {
  card.hidden = !(active && hasFireModel());
}

function fillAoiSelect() {
  aoiSelect.replaceChildren();
  if (!hasFireModel()) {
    return;
  }
  const cfg = info.regions[region];
  for (const aoi of cfg.aois) {
    aoiSelect.add(new Option(aoi.name, aoi.id));
  }
  if (fireData) {
    aoiSelect.value = fireData.summary.aoi;
  } else {
    aoiSelect.value = cfg.default_aoi;
  }
}


// the numbers on top of the page
export function showFireKpis() {
  const old = kpiPanel.querySelector(".intel-fire-block");
  if (old) {
    old.remove();
  }
  if (!active) {
    return;
  }

  if (!fireData) {
    let text = "No wildfire model for this region.";
    if (hasFireModel()) {
      text = "No wildfire prediction for this region yet. Run the wildfire model.";
    }
    kpiPanel.append(makeEl("p", text, "intel-forecast-check intel-fire-block"));
    return;
  }

  const s = fireData.summary;
  const severity = s.severity_area_km2 || {};
  const exposure = s.exposure || {};

  const fields = [
    ["Predicted fire area (p ≥ 0.6)", fmt(s.fire_area_km2, 1) + " km²"],
    ["Extreme severity", fmt(severity.Extreme, 1) + " km²"],
    ["Masts / cells inside fire", fmt(exposure.masts_fire_cut, 1) + " / " + fmt(exposure.cells_fire_cut, 1)],
    ["Power lines / substations in fire", fmt(exposure.power_lines_fire_cut, 1) + " of " + fmt(exposure.power_lines_scored, 1)],
    ["Peak fire probability", pct(s.max_fire_prob, 1)]
  ];

  const block = makeEl("div", null, "intel-forecast-block intel-fire-block");
  block.append(makeEl("h4", "Wildfire · Sentinel-2 pass " + imageryDate(s) + " · " + s.aoi_name, "intel-forecast-title"));

  const grid = makeEl("dl", null, "intel-kpi-grid");
  for (const field of fields) {
    const box = makeEl("div", null, "intel-kpi intel-kpi-fire");
    box.append(makeEl("dt", field[0]), makeEl("dd", field[1]));
    grid.append(box);
  }
  block.append(grid);
  block.append(makeEl("p", s.model + ". Inputs: " + s.inputs + ". Fire share of the scene: " + pct(s.fire_share, 1) + ".",
    "intel-forecast-check"));
  kpiPanel.append(block);
}

// text under the run button
function showResult(summary) {
  if (!summary) {
    result.replaceChildren(makeEl("p", "No wildfire prediction yet. Pick an area and run the model."));
    return;
  }
  const severity = summary.severity_area_km2 || {};
  const timing = summary.timing_s || {};
  let tiles = "?";
  if (summary.source_scenes) {
    tiles = summary.source_scenes.length;
  }

  result.replaceChildren(
    makeEl("p", summary.aoi_name + ": " + fmt(summary.fire_area_km2, 1) + " km² predicted burning or burnt ("
      + fmt(severity.Extreme, 1) + " km² extreme).", "intel-run-headline"),
    makeEl("p", summary.perimeter_polygons + " perimeter polygons from " + tiles + " Sentinel-2 tiles ("
      + imageryDate(summary) + "). Run took " + fmt(timing.total, 1) + " s (download " + fmt(timing.download, 1)
      + " s, inference " + fmt(timing.inference, 1) + " s on " + summary.device + ").")
  );
}

function showZoneDetail(properties) {
  const s = fireData.summary;
  const section = makeEl("section", null, "glass-panel panel-block intel-detail");

  const badge = makeEl("span", properties.severity + " · p ≥ " + properties.min_prob, "intel-chip");
  badge.style.borderColor = FIRE_COLORS[properties.severity] || "#8a94a6";

  section.append(makeEl("h3", "Predicted wildfire zone"), badge);
  section.append(makeEl("p", "Segmented by the Sen2Fire boundary U-Net from the Sentinel-2 pass of " + imageryDate(s) + "."));

  section.append(makeRows([
    ["Zone area", fmt(properties.area_km2, 1) + " km²"],
    ["Severity band", properties.severity + " (fire probability ≥ " + pct(properties.min_prob, 1) + ")"],
    ["Fire-cut threshold", pct(s.fire_cut_threshold, 1)]
  ]));
  rightPanel.replaceChildren(section);
}


// loads the stored fire results of a region, returns the exposure of its assets
export async function loadFire(newRegion) {
  region = newRegion;
  fireData = null;
  updateMapData();

  try {
    const results = await Promise.all([
      optional(api.getRegionFire(region)),
      optional(api.getRegionFireExposure(region)),
      optional(api.getRegionLayer(region, "fire_zones")),
      optional(api.getRegionLayer(region, "fire_perimeter"))
    ]);
    if (region !== newRegion) {
      return null;  // the user already picked another region
    }
    if (results[0]) {
      fireData = { summary: results[0], exposure: results[1], zones: results[2], perimeter: results[3] };
    }
  } catch (error) {
    console.error(error);
    fireData = null;
  }

  fillAoiSelect();
  updateMapData();
  updateCard();
  showResult(fireData ? fireData.summary : null);

  if (fireData) {
    return fireData.exposure;
  }
  return null;
}

export function fireAvailable() {
  return fireData !== null || hasFireModel();
}

export function setFireActive(on) {
  active = on;
  updateVisibility();
  updateCard();
}


function progressView(job) {
  const bar = makeEl("div", null, "intel-progress");
  const fill = document.createElement("i");
  if (job.fraction == null) {
    bar.classList.add("is-indeterminate");
    fill.style.width = "0%";
  } else {
    fill.style.width = Math.round(job.fraction * 100) + "%";
  }
  bar.append(fill);

  const stageNames = {
    queued: "Queued",
    model: "Loading model",
    download: "Downloading Sentinel-2",
    inference: "Running the U-Net",
    export: "Writing map layers"
  };
  let stage = stageNames[job.stage];
  if (!stage) {
    stage = job.stage;
  }

  return [makeEl("p", stage, "intel-run-headline"), bar, makeEl("p", job.detail || "")];
}

function runFinished() {
  runButton.disabled = false;
  runButton.textContent = "Run wildfire model";
}

// asks the backend every second how the run is going
async function checkRun(runRegion, onDone) {
  clearTimeout(pollTimer);

  let job;
  try {
    job = await api.getRegionFireRun(runRegion);
  } catch (error) {
    result.replaceChildren(makeEl("p", "Lost contact with the backend: " + error.message, "intel-run-error"));
    runFinished();
    return;
  }

  if (runRegion !== region) {
    runFinished();
    return;
  }

  if (job.state === "running") {
    result.replaceChildren(...progressView(job));
    pollTimer = setTimeout(function () {
      checkRun(runRegion, onDone);
    }, 1000);
    return;
  }

  if (job.state === "error") {
    result.replaceChildren(makeEl("p", "Model run failed: " + job.error, "intel-run-error"));
    runFinished();
    return;
  }

  // done: load the new results
  runFinished();
  const exposure = await loadFire(runRegion);
  if (onDone) {
    onDone(exposure);
  }
}

export async function initFire(onDone) {
  try {
    info = await api.getFireInfo();
  } catch (error) {
    info = null;  // no backend (static site): we can only show the stored results
  }

  runButton.addEventListener("click", async function () {
    if (!region) {
      return;
    }
    runButton.disabled = true;
    runButton.textContent = "Running…";
    try {
      await api.runRegionFire(region, aoiSelect.value);
    } catch (error) {
      // 409 = a run is already going, then we just follow it
      if (error.status !== 409) {
        result.replaceChildren(makeEl("p", "Model run failed: " + error.message, "intel-run-error"));
        runFinished();
        return;
      }
    }
    checkRun(region, onDone);
  });
}

// after a page reload: show the progress if a run is still going
export async function resumeFire(onDone) {
  if (!hasFireModel()) {
    return;
  }
  let job = null;
  try {
    job = await api.getRegionFireRun(region);
  } catch (error) {
    job = null;
  }
  if (job && job.state === "running") {
    runButton.disabled = true;
    runButton.textContent = "Running…";
    checkRun(region, onDone);
  }
}

export function addFireLayers(mapInstance, beforeId) {
  map = mapInstance;
  map.addSource("intel-fire_zones", { type: "geojson", data: EMPTY });
  map.addSource("intel-fire_perimeter", { type: "geojson", data: EMPTY });

  for (const layer of FIRE_LAYERS) {
    const copy = Object.assign({}, layer);
    copy.source = "intel-" + layer.source;
    copy.layout = { visibility: "none" };
    map.addLayer(copy, beforeId);
  }
  updateMapData();
}

// shows the fire zone under a click, returns false if there is none
export function showFireZone(point) {
  if (!map || !fireData) {
    return false;
  }
  const zones = map.queryRenderedFeatures(point, { layers: ["intel-fire-zones"] });
  if (zones.length === 0) {
    return false;
  }

  // the zones lie on top of each other, take the strongest one
  const order = { Low: 1, Moderate: 2, Extreme: 3 };
  let best = zones[0];
  for (const zone of zones) {
    if ((order[zone.properties.severity] || 0) > (order[best.properties.severity] || 0)) {
      best = zone;
    }
  }
  showZoneDetail(best.properties);
  return true;
}
