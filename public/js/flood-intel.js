// Aegis Command: the map page. Shows the flood or the wildfire layers (one at a time),
// the legend filters, the blocked roads and the model run cards.

import { createTowerLayer } from "./tower-layer.js";
import { makeEl, fmt, pct, makeRows, matchExpression } from "./utils.js";
import * as api from "./services/regions.js";
import {
  FIRE_COLORS, withFireExposure, fireDetailRows, initFire, loadFire, setFireActive,
  fireAvailable, showFireKpis, addFireLayers, showFireZone, resumeFire
} from "./fire-intel.js";

// ---------------------------------------------------------------- page elements

const kpiPanel = document.getElementById("intel-kpis");
const rightPanel = document.getElementById("right-panel");
const regionSelect = document.getElementById("intel-region");
const observedBox = document.getElementById("intel-observed");
const forecastBox = document.getElementById("intel-forecast");
const roadsBox = document.getElementById("intel-roads");
const cascadeSelect = document.getElementById("intel-cascade-tier");
const runPreset = document.getElementById("intel-run-preset");
const runDate = document.getElementById("intel-run-date");
const runButton = document.getElementById("intel-run");
const runResult = document.getElementById("intel-run-result");
const runCard = document.getElementById("intel-run-card");
const statusBox = document.getElementById("intel-status");
const legend = document.getElementById("command-legend");
const floodControls = document.getElementById("intel-flood-controls");
const hazardButtons = document.querySelectorAll("#intel-controls [data-hazard]");

// ---------------------------------------------------------------- colors and sizes

const TIER_COLORS = { Low: "#16a34a", Medium: "#eab308", High: "#f97316", Critical: "#dc2626" };
const GREY = "#8a94a6";
const UNSCORED = "#64748b";
const FIRE_ASSET_COLORS = { None: "#16a34a", Low: FIRE_COLORS.Low, Moderate: FIRE_COLORS.Moderate, Extreme: FIRE_COLORS.Extreme };

const FLOOD_BLUE = "#0284c7";
const ROAD_COLOR = "#d946ef";
const ROAD_AT_RISK_COLOR = "#f59e0b";

// height of the 3D towers (metres) for every risk level
const MAST_HEIGHTS = { Low: 2160, Medium: 3840, High: 6240, Critical: 7680 };
const FIRE_MAST_HEIGHTS = { None: 2160, Low: 3840, Moderate: 6240, Extreme: 7680 };

// height of the cell hexagons
const CELL_HEIGHTS = { Low: 50, Medium: 130, High: 230, Critical: 350 };
const FIRE_CELL_HEIGHTS = { None: 50, Low: 130, Moderate: 230, Extreme: 350 };

const CELL_RADIUS = 95;  // metres
const METERS_PER_DEGREE = 111195;
const MAP_PITCH = 45;

const LAYER_NAMES = ["predicted_flood_zones", "flood_extent", "telecom_impact_zones", "power_grid_scored",
  "cascade_links", "cell_points", "physical_masts"];
const EMPTY = { type: "FeatureCollection", features: [] };

// ---------------------------------------------------------------- map expressions

const TIER_COLOR_EXPRESSION = matchExpression(["get", "risk_tier"], TIER_COLORS, GREY);
const FORECAST_COLOR_EXPRESSION = matchExpression(["get", "zone_tier"], TIER_COLORS, GREY);
const FIRE_SEVERITY = ["coalesce", ["get", "fire_severity_class"], "Not scored"];

const FLOOD_POWER_COLOR = ["case", ["==", ["get", "flood_intersects_extent"], true], "#dc2626",
  ["interpolate", ["linear"], ["number", ["get", "power_flood_prob"], 0], 0, "#16a34a", 1, "#dc2626"]];
const FIRE_POWER_COLOR = ["case", ["!", ["has", "power_fire_prob"]], UNSCORED,
  ["interpolate", ["linear"], ["get", "power_fire_prob"], 0, "#16a34a", 0.25, "#fbbf24", 0.6, "#f97316", 0.85, "#b91c1c"]];

// how the cells and power lines look in flood mode and in wildfire mode
const HAZARD_PAINT = {
  flood: {
    cellColor: TIER_COLOR_EXPRESSION,
    cellHeight: matchExpression(["get", "risk_tier"], CELL_HEIGHTS, CELL_HEIGHTS.Low),
    power: FLOOD_POWER_COLOR
  },
  fire: {
    cellColor: matchExpression(FIRE_SEVERITY, FIRE_ASSET_COLORS, UNSCORED),
    cellHeight: matchExpression(FIRE_SEVERITY, FIRE_CELL_HEIGHTS, CELL_HEIGHTS.Low),
    power: FIRE_POWER_COLOR
  }
};

// "damaged" assets: flooded or cut off (flood), inside the fire perimeter (wildfire)
const DAMAGED_EXPRESSION = {
  flood: ["any", ["==", ["get", "flooded_observed"], true], ["==", ["get", "crew_isolated"], true]],
  fire: ["==", ["get", "fire_cut"], true]
};

// ---------------------------------------------------------------- map layers

const ROAD_LAYOUT = { "line-cap": "round", "line-join": "round" };
const ROAD_WIDTH = ["interpolate", ["linear"], ["zoom"], 8, 1.4, 12, 3, 15, 6];
const ROAD_CASING_WIDTH = ["interpolate", ["linear"], ["zoom"], 8, 2.6, 12, 5, 15, 9];
const ROAD_CASING_PAINT = { "line-color": "#1f1033", "line-width": ROAD_CASING_WIDTH, "line-opacity": 0.85 };

const OBSERVED_ROAD = ["==", ["get", "cause"], "Flooded (observed)"];
const PREDICTED_ROAD = ["!=", ["get", "cause"], "Flooded (observed)"];

const ROAD_LAYER_IDS = ["intel-roads-flood-observed", "intel-roads-flood-predicted", "intel-roads-fire"];

const LAYERS = [
  {
    id: "intel-predicted", source: "predicted_flood_zones", type: "fill",
    paint: {
      "fill-color": ["match", ["get", "zone_tier"], "Medium", "#f59e0b", "High", "#f97316", "Critical", "#dc2626", "#f59e0b"],
      "fill-opacity": 0.35
    }
  },
  // next-day forecast (the Low hexagons are not drawn, so the map stays readable)
  {
    id: "intel-forecast", source: "forecast_flood_zones", type: "fill",
    filter: ["!=", ["get", "zone_tier"], "Low"],
    paint: { "fill-color": FORECAST_COLOR_EXPRESSION, "fill-opacity": 0.5 }
  },
  {
    id: "intel-forecast-outline", source: "forecast_flood_zones", type: "line",
    filter: ["!=", ["get", "zone_tier"], "Low"],
    paint: { "line-color": FORECAST_COLOR_EXPRESSION, "line-width": 0.6, "line-opacity": 0.9 }
  },
  {
    id: "intel-observed-fill", source: "flood_extent", type: "fill",
    paint: { "fill-color": FLOOD_BLUE, "fill-opacity": 0.16 }
  },
  {
    id: "intel-observed-outline", source: "flood_extent", type: "line",
    paint: { "line-color": FLOOD_BLUE, "line-width": 2, "line-dasharray": [2, 2] }
  },
  {
    id: "intel-telecom", source: "telecom_impact_zones", type: "fill",
    paint: { "fill-color": TIER_COLOR_EXPRESSION, "fill-opacity": 0.18 }
  },
  {
    id: "intel-grid", source: "power_grid_scored", type: "line",
    filter: ["==", ["geometry-type"], "LineString"],
    paint: { "line-color": FLOOD_POWER_COLOR, "line-width": 2 }
  },
  {
    id: "intel-substations", source: "power_grid_scored", type: "symbol",
    filter: ["all", ["==", ["geometry-type"], "Point"], ["==", ["get", "power"], "substation"]],
    layout: { "icon-image": "intel-square", "icon-allow-overlap": true, "icon-ignore-placement": true },
    paint: { "icon-color": FLOOD_POWER_COLOR, "icon-halo-color": "#111827", "icon-halo-width": 1 }
  },
  {
    id: "intel-cascade", source: "cascade_links", type: "line",
    paint: { "line-color": TIER_COLOR_EXPRESSION, "line-width": 2, "line-dasharray": [3, 2] }
  },

  // blocked roads: a dark line underneath (casing) and the coloured line on top
  {
    id: "intel-roads-flood-observed-casing", source: "flood_cut_roads", type: "line",
    filter: OBSERVED_ROAD, layout: ROAD_LAYOUT, paint: ROAD_CASING_PAINT
  },
  {
    id: "intel-roads-flood-observed", source: "flood_cut_roads", type: "line",
    filter: OBSERVED_ROAD, layout: ROAD_LAYOUT,
    paint: { "line-color": ROAD_COLOR, "line-width": ROAD_WIDTH }
  },
  {
    id: "intel-roads-flood-predicted-casing", source: "flood_cut_roads", type: "line",
    filter: PREDICTED_ROAD, layout: ROAD_LAYOUT, paint: ROAD_CASING_PAINT
  },
  {
    id: "intel-roads-flood-predicted", source: "flood_cut_roads", type: "line",
    filter: PREDICTED_ROAD, layout: ROAD_LAYOUT,
    paint: { "line-color": ROAD_AT_RISK_COLOR, "line-width": ROAD_WIDTH, "line-dasharray": [2, 1.5] }
  },
  {
    id: "intel-roads-fire-casing", source: "fire_cut_roads", type: "line",
    layout: ROAD_LAYOUT, paint: ROAD_CASING_PAINT
  },
  {
    id: "intel-roads-fire", source: "fire_cut_roads", type: "line",
    layout: ROAD_LAYOUT,
    paint: { "line-color": ROAD_COLOR, "line-width": ROAD_WIDTH }
  },

  {
    id: "intel-cells", source: "cell_points", type: "fill-extrusion",
    paint: {
      "fill-extrusion-color": TIER_COLOR_EXPRESSION,
      "fill-extrusion-height": matchExpression(["get", "risk_tier"], CELL_HEIGHTS, CELL_HEIGHTS.Low)
    }
  }
];

// these layers only exist in flood mode
const FLOOD_ONLY_SOURCES = ["predicted_flood_zones", "forecast_flood_zones", "flood_extent",
  "telecom_impact_zones", "cascade_links"];

// ---------------------------------------------------------------- state

let map = null;
let hazard = "flood";            // "flood" or "fire"
let regionData = null;           // everything we loaded for the selected region
let masts = [];                  // all masts of the region
let visibleMasts = [];           // masts that pass the legend filter
let bounds = null;
let requestNumber = 0;           // to ignore old answers when the user switches region quickly
let forecastInfo = null;
const mastLayer = createTowerLayer("intel-masts");

// legend filter, one for every hazard
const hiddenTiers = { flood: [], fire: [] };
const damagedOnly = { flood: false, fire: false };

// ---------------------------------------------------------------- small helpers

function optional(promise) {
  return promise.catch(function (error) {
    if (error.status === 404) {
      return null;
    }
    throw error;
  });
}

// the "level" of an asset that the legend filters on
function tierOf(properties) {
  if (hazard === "flood") {
    return properties.risk_tier || "Low";
  }
  return properties.fire_severity_class || "Not scored";
}

function isDamaged(properties) {
  if (hazard === "flood") {
    return properties.flooded_observed === true || properties.crew_isolated === true;
  }
  return properties.fire_cut === true;
}

function mastHeight(mast) {
  const props = mast.properties;
  if (hazard === "fire") {
    return FIRE_MAST_HEIGHTS[props.fire_severity_class] || FIRE_MAST_HEIGHTS.None;
  }
  return MAST_HEIGHTS[props.risk_tier] || MAST_HEIGHTS.Low;
}

function mastColor(mast) {
  const props = mast.properties;
  if (hazard === "fire") {
    return FIRE_ASSET_COLORS[props.fire_severity_class] || UNSCORED;
  }
  return TIER_COLORS[props.risk_tier] || GREY;
}

// maplibre gives array properties back as text, so turn them into an array again
function toList(value) {
  if (typeof value === "string") {
    try {
      value = JSON.parse(value);
    } catch (error) {
      return [value];
    }
  }
  if (Array.isArray(value)) {
    return value;
  }
  return [];
}

function showPrompt() {
  rightPanel.replaceChildren(makeEl("p", "Select a cell or mast on the map to inspect its risk."));
}

// ---------------------------------------------------------------- geometry helpers

// a cell is a point, we draw it as a hexagon of about 95 m
function hexagonCells(collection) {
  const features = [];
  for (const feature of collection.features) {
    if (!feature.geometry || feature.geometry.type !== "Point") {
      continue;
    }
    const lon = feature.geometry.coordinates[0];
    const lat = feature.geometry.coordinates[1];
    const latRadius = CELL_RADIUS / METERS_PER_DEGREE;
    const lonRadius = latRadius / Math.cos(lat * Math.PI / 180);

    const ring = [];
    for (let i = 0; i < 6; i++) {
      const angle = i * Math.PI / 3;
      ring.push([lon + lonRadius * Math.cos(angle), lat + latRadius * Math.sin(angle)]);
    }
    ring.push(ring[0]);

    features.push({ ...feature, geometry: { type: "Polygon", coordinates: [ring] } });
  }
  return { ...collection, features: features };
}

// small square image for the substations
function addSquareIcon() {
  const size = 32;
  const data = new Uint8Array(size * size * 4);
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const dx = Math.abs(x - (size - 1) / 2);
      const dy = Math.abs(y - (size - 1) / 2);
      const distance = Math.max(dx, dy) - 6;
      data[(y * size + x) * 4 + 3] = Math.max(0, Math.min(255, 191 - distance * 32));
    }
  }
  map.addImage("intel-square", { width: size, height: size, data: data }, { sdf: true });
}

// adds all the coordinates of a geometry to the bounds (coordinates can be nested)
function extendBounds(box, coordinates) {
  if (!coordinates) {
    return;
  }
  if (typeof coordinates[0] === "number" && typeof coordinates[1] === "number") {
    box.extend([coordinates[0], coordinates[1]]);
    return;
  }
  for (const part of coordinates) {
    extendBounds(box, part);
  }
}

function extendWithGeometry(box, geometry) {
  if (!geometry) {
    return;
  }
  extendBounds(box, geometry.coordinates);
  if (geometry.geometries) {
    for (const g of geometry.geometries) {
      extendWithGeometry(box, g);
    }
  }
}

function regionBounds(collections) {
  const box = new maplibregl.LngLatBounds();
  for (const collection of collections) {
    for (const feature of collection.features) {
      extendWithGeometry(box, feature.geometry);
    }
  }
  return box;
}

// some substations are polygons, we replace them with a point in the middle
function powerMarkers(collection) {
  const features = [];
  for (const feature of collection.features) {
    const props = feature.properties || {};
    const geometry = feature.geometry || {};
    if (props.power === "substation" && geometry.type === "Polygon") {
      const box = new maplibregl.LngLatBounds();
      extendBounds(box, geometry.coordinates);
      if (!box.isEmpty()) {
        features.push({ ...feature, geometry: { type: "Point", coordinates: box.getCenter().toArray() } });
        continue;
      }
    }
    features.push(feature);
  }
  return { ...collection, features: features };
}

// ---------------------------------------------------------------- detail panels (right side)

function assetTitle(properties) {
  const section = makeEl("section", null, "glass-panel panel-block intel-detail");
  section.append(makeEl("h3", properties.site_id || "Asset"));
  return section;
}

function assetSubtitle(properties) {
  const category = properties.asset_category || "Asset";
  if (properties.location_precision) {
    return category + " (" + properties.location_precision + ")";
  }
  return category;
}

function showFloodDetail(properties) {
  const section = assetTitle(properties);

  const tier = properties.risk_tier || "Unknown";
  const badge = makeEl("span", tier + " · " + fmt(properties.risk_score) + "/100", "intel-chip");
  badge.style.borderColor = TIER_COLORS[properties.risk_tier] || GREY;
  section.append(badge, makeEl("p", assetSubtitle(properties)));

  let access = properties.road_access_status || "—";
  if (properties.crew_isolated === true) {
    access = access + " · Crew isolated";
  } else if (properties.crew_isolated === false) {
    access = access + " · Crew not isolated";
  }

  section.append(makeRows([
    ["Direct Flood", pct(properties.direct_flood_prob)],
    ["Power Cascade", pct(properties.power_cascade_risk)],
    ["Road Access", access],
    ["Est. Residents (1km)", fmt(properties.pop_1km_est)]
  ]));

  const action = makeEl("div", null, "intel-action");
  action.append(makeEl("h4", "Dispatch"), makeEl("strong", fmt(properties.dispatch_squad)),
    makeEl("p", fmt(properties.tactical_action)));
  section.append(action);

  const causes = toList(properties.failure_causes);
  if (causes.length > 0) {
    const chips = makeEl("ul", null, "intel-chips");
    for (const cause of causes) {
      chips.append(makeEl("li", cause, "intel-chip"));
    }
    section.append(makeEl("h4", "Failure causes"), chips);
  }

  const reasons = toList(properties.why);
  if (reasons.length > 0) {
    const list = makeEl("ul", null, "intel-reasons");
    for (const reason of reasons) {
      list.append(makeEl("li", reason));
    }
    section.append(makeEl("h4", "Why this score"), list);
  }

  rightPanel.replaceChildren(section);
}

function showFireDetail(properties) {
  const section = assetTitle(properties);

  const severity = properties.fire_severity_class || "Not scored";
  let badgeText = severity + " · " + pct(properties.direct_fire_prob) + " fire";
  if (properties.direct_fire_prob == null) {
    badgeText = "Outside the wildfire grid";
  }
  const badge = makeEl("span", badgeText, "intel-chip");
  badge.style.borderColor = FIRE_ASSET_COLORS[severity] || UNSCORED;
  section.append(badge, makeEl("p", assetSubtitle(properties)));

  let inside = "—";
  if (properties.fire_cut === true) {
    inside = "Yes (p ≥ 60%)";
  } else if (properties.fire_cut === false) {
    inside = "No";
  }

  const rows = fireDetailRows(properties);
  rows.push(["Inside fire perimeter", inside]);
  rows.push(["Direct Flood (for the combined score)", pct(properties.direct_flood_prob)]);
  rows.push(["Est. Residents (1km)", fmt(properties.pop_1km_est)]);
  section.append(makeRows(rows));

  section.append(makeEl("p", "Wildfire probability is the Sen2Fire U-Net's maximum within ~90 m of the asset, "
    + "combined with its flood probability by Noisy-OR.", "map-legend-note"));
  rightPanel.replaceChildren(section);
}

function showDetail(properties) {
  if (hazard === "fire") {
    showFireDetail(properties);
  } else {
    showFloodDetail(properties);
  }
}

function showRoadDetail(properties) {
  const section = makeEl("section", null, "glass-panel panel-block intel-detail");

  const badge = makeEl("span", properties.cause, "intel-chip");
  if (properties.cause === "At risk (predicted)") {
    badge.style.borderColor = ROAD_AT_RISK_COLOR;
  } else {
    badge.style.borderColor = ROAD_COLOR;
  }

  const roadType = String(properties.highway || "road").replaceAll("_", " ");
  section.append(makeEl("h3", properties.name || "Unnamed road"), badge,
    makeEl("p", "OpenStreetMap " + roadType + " · way " + properties.osm_id));

  let cause = "Inside a predicted High/Critical flood zone";
  if (properties.cause === "Fire-cut") {
    cause = "Inside the predicted fire perimeter";
  } else if (properties.cause === "Flooded (observed)") {
    cause = "Inside the observed Copernicus flood extent";
  }

  section.append(makeRows([
    ["Blocked stretch", fmt(properties.cut_km) + " km"],
    ["Whole road", fmt(properties.road_km) + " km"],
    ["Cause", cause]
  ]));
  rightPanel.replaceChildren(section);
}

function showForecastDetail(properties) {
  const forecast = regionData.forecast;
  const section = makeEl("section", null, "glass-panel panel-block intel-detail");

  const badge = makeEl("span", properties.zone_tier + " · " + pct(properties.forecast_prob), "intel-chip");
  badge.style.borderColor = TIER_COLORS[properties.zone_tier] || GREY;

  let date = "the next day";
  let source = "—";
  if (forecast) {
    date = forecast.target_date;
    if (forecast.weather_source && forecast.weather_source.length > 0) {
      source = forecast.weather_source.join(", ");
    }
  }

  section.append(makeEl("h3", "Forecast flood zone"), badge,
    makeEl("p", "Predicted for " + date + " by the v4 flood ensemble."));
  section.append(makeRows([
    ["Mean probability", pct(properties.forecast_prob)],
    ["Max probability", pct(properties.forecast_prob_max)],
    ["Sample points", fmt(properties.sample_points)],
    ["Flood area (AOI)", fmt(properties.aoi)],
    ["Weather source", source]
  ]));
  rightPanel.replaceChildren(section);
}

// ---------------------------------------------------------------- numbers on top

function showFloodKpis() {
  const region = regionData.region;
  let kpis = {};
  if (regionData.manifest && regionData.manifest.manifest) {
    kpis = regionData.manifest.manifest[region + "_kpis"] || {};
  }

  let fields;
  if (region === "galati") {
    const tierCounts = kpis.tier_counts || {};
    fields = [
      ["Total towers", kpis.total_towers],
      ["Critical towers", tierCounts.Critical],
      ["High or critical towers", kpis.high_or_critical_towers],
      ["Est. population under high or critical towers", kpis.est_pop_under_high_critical_towers],
      ["Road-isolated towers", kpis.road_isolated_towers]
    ];
  } else {
    fields = [
      ["Thessaly cells", kpis.thessaly_total_cells],
      ["Larissa cells", kpis.larissa_cells],
      ["Larissa cells in observed flood extent", kpis.larissa_observed_flooded_cells],
      ["Larissa physical masts", kpis.larissa_physical_masts_osm],
      ["Larissa flood-cut roads", kpis.larissa_flood_cut_roads]
    ];
  }

  const grid = makeEl("dl", null, "intel-kpi-grid");
  for (const field of fields) {
    if (field[1] == null) {
      continue;
    }
    const box = makeEl("div", null, "intel-kpi");
    box.append(makeEl("dt", field[0]), makeEl("dd", fmt(field[1])));
    grid.append(box);
  }

  if (grid.children.length > 0) {
    kpiPanel.replaceChildren(grid);
  } else {
    kpiPanel.replaceChildren(makeEl("p", "No regional indicators available."));
  }
}

function showPanels() {
  kpiPanel.replaceChildren();
  if (!regionData) {
    return;
  }
  if (hazard === "flood") {
    showFloodKpis();
  } else {
    showFireKpis();
  }
}

// ---------------------------------------------------------------- legend filter

// the properties of all cells and masts (used for the counts in the legend)
function allAssets() {
  const list = [];
  if (!regionData) {
    return list;
  }
  const cells = regionData.collections[LAYER_NAMES.indexOf("cell_points")];
  if (cells) {
    for (const feature of cells.features) {
      list.push(feature.properties || {});
    }
  }
  for (const mast of masts) {
    list.push(mast.properties || {});
  }
  return list;
}

function assetVisible(properties) {
  if (hiddenTiers[hazard].includes(tierOf(properties))) {
    return false;
  }
  if (damagedOnly[hazard] && !isDamaged(properties)) {
    return false;
  }
  return true;
}

// applies the legend filter to the cells (map filter) and to the masts (we only build the visible ones)
function applyAssetFilter() {
  if (!map) {
    return;
  }

  let tierExpression = ["coalesce", ["get", "risk_tier"], "Low"];
  if (hazard === "fire") {
    tierExpression = FIRE_SEVERITY;
  }

  const conditions = [];
  if (hiddenTiers[hazard].length > 0) {
    conditions.push(["!", ["in", tierExpression, ["literal", hiddenTiers[hazard].slice()]]]);
  }
  if (damagedOnly[hazard]) {
    conditions.push(DAMAGED_EXPRESSION[hazard]);
  }

  if (conditions.length > 0) {
    map.setFilter("intel-cells", ["all"].concat(conditions));
  } else {
    map.setFilter("intel-cells", null);
  }

  visibleMasts = [];
  for (const mast of masts) {
    if (assetVisible(mast.properties)) {
      visibleMasts.push(mast);
    }
  }
  mastLayer.setTowers(visibleMasts, mastHeight, mastColor);
}

// colors, heights and filter for the selected hazard
function applyHazardStyle() {
  if (!map) {
    return;
  }
  const paint = HAZARD_PAINT[hazard];
  map.setPaintProperty("intel-cells", "fill-extrusion-color", paint.cellColor);
  map.setPaintProperty("intel-cells", "fill-extrusion-height", paint.cellHeight);
  map.setPaintProperty("intel-grid", "line-color", paint.power);
  map.setPaintProperty("intel-substations", "icon-color", paint.power);
  applyAssetFilter();
}

// one legend line per level, it is a button that hides/shows that level
function legendLevels(levels) {
  const assets = allAssets();
  const list = makeEl("ul", null, "legend-filter");

  for (const level of levels) {
    const key = level[0];
    const label = level[1];
    const color = level[2];

    let count = 0;
    for (const properties of assets) {
      if (tierOf(properties) === key) {
        count = count + 1;
      }
    }

    const visible = !hiddenTiers[hazard].includes(key);
    const button = makeEl("button", null, "legend-toggle");
    button.type = "button";
    button.dataset.key = key;
    button.setAttribute("aria-pressed", String(visible));
    if (visible) {
      button.title = "Hide " + label;
    } else {
      button.title = "Show " + label;
    }

    const dot = makeEl("span", null, "status-dot");
    dot.style.background = color;
    button.append(dot, makeEl("span", label, "legend-label"), makeEl("span", String(count), "legend-count"));

    button.addEventListener("click", function () {
      const index = hiddenTiers[hazard].indexOf(key);
      if (index >= 0) {
        hiddenTiers[hazard].splice(index, 1);
      } else {
        hiddenTiers[hazard].push(key);
      }
      applyAssetFilter();
      renderLegend();
      const again = legend.querySelector('[data-key="' + CSS.escape(key) + '"]');
      if (again) {
        again.focus();
      }
    });

    const item = makeEl("li");
    item.append(button);
    list.append(item);
  }
  return list;
}

// the "only damaged" checkbox
function legendDamaged() {
  let count = 0;
  for (const properties of allAssets()) {
    if (isDamaged(properties)) {
      count = count + 1;
    }
  }

  const label = makeEl("label", null, "legend-check");
  const box = document.createElement("input");
  box.type = "checkbox";
  box.checked = damagedOnly[hazard];
  box.addEventListener("change", function () {
    damagedOnly[hazard] = box.checked;
    applyAssetFilter();
    renderLegend();
    const again = legend.querySelector(".legend-check input");
    if (again) {
      again.focus();
    }
  });

  let text = "Only inside the fire (" + count + ")";
  if (hazard === "flood") {
    text = "Only flooded or cut off (" + count + ")";
  }
  label.append(box, text);
  return label;
}

// a small line sample + text for the blocked roads part of the legend
function roadLegendLine(color, dashed, text) {
  const item = makeEl("li");
  let swatchClass = "legend-line";
  if (dashed) {
    swatchClass = "legend-line is-dashed";
  }
  const swatch = makeEl("span", null, swatchClass);
  swatch.style.color = color;
  item.append(swatch, text);
  return item;
}

function roadKm(features, cause) {
  let total = 0;
  for (const feature of features) {
    if (!cause || feature.properties.cause === cause) {
      total = total + (Number(feature.properties.cut_km) || 0);
    }
  }
  return Math.round(total * 10) / 10;
}

function legendRoads() {
  const parts = [];
  if (!roadsBox.checked || !regionData) {
    return parts;
  }

  let layerName = "fire_cut_roads";
  if (hazard === "flood") {
    layerName = "flood_cut_roads";
  }
  let features = [];
  if (regionData.roads[layerName]) {
    features = regionData.roads[layerName].features;
  }

  const list = makeEl("ul");
  if (features.length === 0) {
    list.append(makeEl("li", "No blocked roads in this layer.", "map-legend-note"));
  } else if (hazard === "flood") {
    list.append(roadLegendLine(ROAD_COLOR, false, "Flooded, observed · " + fmt(roadKm(features, "Flooded (observed)")) + " km"));
    list.append(roadLegendLine(ROAD_AT_RISK_COLOR, true, "At risk, predicted · " + fmt(roadKm(features, "At risk (predicted)")) + " km"));
  } else {
    list.append(roadLegendLine(ROAD_COLOR, false, "Inside fire perimeter · " + fmt(roadKm(features)) + " km"));
  }

  parts.push(makeEl("h4", "Blocked roads"));
  parts.push(list);
  return parts;
}

// "Show all" link, only when a filter is on
function legendReset() {
  const parts = [];
  if (hiddenTiers[hazard].length === 0 && !damagedOnly[hazard]) {
    return parts;
  }
  const reset = makeEl("button", "Show all", "legend-reset");
  reset.type = "button";
  reset.addEventListener("click", function () {
    hiddenTiers[hazard] = [];
    damagedOnly[hazard] = false;
    applyAssetFilter();
    renderLegend();
  });
  parts.push(reset);
  return parts;
}

function renderLegend() {
  let title;
  let levels;
  let note;

  if (hazard === "flood") {
    title = "Flood risk tiers";
    levels = [];
    for (const tier in TIER_COLORS) {
      levels.push([tier, tier, TIER_COLORS[tier]]);
    }
    note = "Click a tier to hide or show it. Hexagons mark cells; lattice towers mark physical masts; "
      + "height represents flood risk.";
  } else {
    title = "Wildfire severity";
    levels = [
      ["None", "Outside fire (< 25%)", FIRE_ASSET_COLORS.None],
      ["Low", "Low (25–50%)", FIRE_COLORS.Low],
      ["Moderate", "Moderate (50–75%)", FIRE_COLORS.Moderate],
      ["Extreme", "Extreme (≥ 75%)", FIRE_COLORS.Extreme],
      ["Not scored", "Not scored", UNSCORED]
    ];
    note = "Click a tier to hide or show it. Fills are predicted fire zones; the dark line is the "
      + "fire perimeter (p ≥ 60%).";
  }

  legend.replaceChildren(
    makeEl("h4", title),
    legendLevels(levels),
    legendDamaged(),
    ...legendReset(),
    ...legendRoads(),
    makeEl("p", note, "map-legend-note")
  );
}

// ---------------------------------------------------------------- flood / wildfire selector

function updateFloodCard() {
  runCard.hidden = !(forecastInfo && hazard === "flood");
}

// the layers that are shown for the selected hazard and the toggles
function updateVisibility() {
  if (!map) {
    return;
  }
  for (const layer of LAYERS) {
    let show = regionData !== null;

    if (hazard === "fire" && FLOOD_ONLY_SOURCES.includes(layer.source)) {
      show = false;
    }

    // roads: flood roads in flood mode, fire roads in wildfire mode, only if the checkbox is on
    if (layer.source === "flood_cut_roads" && (hazard !== "flood" || !roadsBox.checked)) {
      show = false;
    }
    if (layer.source === "fire_cut_roads" && (hazard !== "fire" || !roadsBox.checked)) {
      show = false;
    }

    if (layer.source === "flood_extent" && !observedBox.checked) {
      show = false;
    }
    if (layer.source === "forecast_flood_zones" && !(forecastBox.checked && regionData && regionData.forecast)) {
      show = false;
    }

    if (show) {
      map.setLayoutProperty(layer.id, "visibility", "visible");
    } else {
      map.setLayoutProperty(layer.id, "visibility", "none");
    }
  }
}

function setHazard(next) {
  hazard = next;

  for (const button of hazardButtons) {
    const selected = button.dataset.hazard === hazard;
    button.classList.toggle("is-active", selected);
    button.setAttribute("aria-checked", String(selected));
    button.tabIndex = selected ? 0 : -1;
  }

  floodControls.hidden = hazard !== "flood";
  setFireActive(hazard === "fire");
  updateFloodCard();
  applyHazardStyle();
  updateVisibility();
  showPanels();
  renderLegend();
  if (regionData) {
    showPrompt();
  }
}

// the Wildfire button is only enabled for regions that have a fire model
function updateHazardAvailability() {
  let fireButton = null;
  for (const button of hazardButtons) {
    if (button.dataset.hazard === "fire") {
      fireButton = button;
    }
  }

  const available = fireAvailable();
  fireButton.disabled = !available;
  if (available) {
    fireButton.title = "";
  } else {
    fireButton.title = "No wildfire model for this region";
  }
  if (!available && hazard === "fire") {
    setHazard("flood");
  }
}

for (const button of hazardButtons) {
  button.addEventListener("click", function () {
    if (!button.disabled) {
      setHazard(button.dataset.hazard);
    }
  });

  // left / right arrow keys move between the two buttons
  button.addEventListener("keydown", function (event) {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") {
      return;
    }
    const enabled = [];
    for (const b of hazardButtons) {
      if (!b.disabled) {
        enabled.push(b);
      }
    }
    let index = enabled.indexOf(button);
    if (event.key === "ArrowRight") {
      index = index + 1;
    } else {
      index = index - 1 + enabled.length;
    }
    const next = enabled[index % enabled.length];
    next.focus();
    setHazard(next.dataset.hazard);
  });
}

// ---------------------------------------------------------------- loading a region

// puts the fire numbers (from the last wildfire run) into the masts, cells and power lines
function mergeFireExposure(collections, exposure) {
  if (!exposure) {
    return collections;
  }
  const result = [];
  for (let i = 0; i < collections.length; i++) {
    const name = LAYER_NAMES[i];
    if (name === "physical_masts") {
      result.push(withFireExposure(collections[i], exposure.masts));
    } else if (name === "cell_points") {
      result.push(withFireExposure(collections[i], exposure.cells));
    } else if (name === "power_grid_scored") {
      result.push(withFireExposure(collections[i], exposure.power_lines, "id"));
    } else {
      result.push(collections[i]);
    }
  }
  return result;
}

export function fitRegion() {
  if (bounds && !bounds.isEmpty()) {
    map.fitBounds(bounds, { padding: 56, maxZoom: 14, pitch: MAP_PITCH, bearing: 0, duration: 750 });
  }
}

// sends the loaded data of the region to the map
function drawRegion() {
  if (!map || !regionData) {
    return;
  }

  if (regionData.forecastZones) {
    map.getSource("intel-forecast_flood_zones").setData(regionData.forecastZones);
  } else {
    map.getSource("intel-forecast_flood_zones").setData(EMPTY);
  }

  for (const name of ["flood_cut_roads", "fire_cut_roads"]) {
    if (regionData.roads[name]) {
      map.getSource("intel-" + name).setData(regionData.roads[name]);
    } else {
      map.getSource("intel-" + name).setData(EMPTY);
    }
  }

  for (let i = 0; i < LAYER_NAMES.length; i++) {
    const name = LAYER_NAMES[i];
    const collection = regionData.collections[i];

    if (name === "physical_masts") {
      // masts are not drawn by maplibre, the tower layer draws them
      masts = [];
      for (const feature of collection.features) {
        if (feature.geometry && feature.geometry.type === "Point") {
          masts.push({ id: masts.length, coordinates: feature.geometry.coordinates, properties: feature.properties });
        }
      }
    } else if (name === "power_grid_scored") {
      map.getSource("intel-" + name).setData(powerMarkers(collection));
    } else if (name === "cell_points") {
      map.getSource("intel-" + name).setData(hexagonCells(collection));
    } else {
      map.getSource("intel-" + name).setData(collection);
    }
  }

  bounds = regionBounds(regionData.collections);
  applyHazardStyle();
  showPanels();
  renderLegend();
  showForecastResult(regionData.forecast);
  map.resize();
  showPrompt();
  updateVisibility();
  fitRegion();
}

async function loadRegion(region) {
  requestNumber = requestNumber + 1;
  const thisRequest = requestNumber;

  if (map) {
    map.stop();
  }
  regionData = null;
  bounds = null;
  masts = [];
  visibleMasts = [];
  if (map) {
    map.getCanvas().style.setProperty("cursor", "");
    mastLayer.setTowers(masts, mastHeight, mastColor);
  }
  updateVisibility();
  kpiPanel.replaceChildren();
  rightPanel.replaceChildren();
  statusBox.textContent = "Loading regional layers…";

  try {
    // forecast, roads and fire are optional, the region also loads without them
    const results = await Promise.all([
      api.getRegionManifest(region),
      optional(api.getRegionForecast(region)),
      optional(api.getRegionLayer(region, "forecast_flood_zones")),
      optional(api.getRegionLayer(region, "flood_cut_roads")),
      optional(api.getRegionLayer(region, "fire_cut_roads")),
      loadFire(region).catch(function (error) {
        console.error(error);
        return null;
      }),
      Promise.all(LAYER_NAMES.map(function (name) {
        return api.getRegionLayer(region, name);
      }))
    ]);

    if (thisRequest !== requestNumber) {
      return;  // the user picked another region meanwhile
    }

    regionData = {
      region: region,
      manifest: results[0],
      forecast: results[1],
      forecastZones: results[2],
      roads: { flood_cut_roads: results[3], fire_cut_roads: results[4] },
      collections: mergeFireExposure(results[6], results[5])
    };

    updateHazardAvailability();
    drawRegion();
    if (map) {
      statusBox.textContent = "";
    } else {
      statusBox.textContent = "Loading map…";
    }
  } catch (error) {
    if (thisRequest !== requestNumber) {
      return;
    }
    statusBox.textContent = "Could not load this region. Select a region to retry.";
    regionSelect.value = "";
    console.error(error);
  }
}

// called after a wildfire run finished: update assets, numbers and roads without moving the map
function applyFireRun(exposure) {
  if (!regionData) {
    return;
  }
  regionData.collections = mergeFireExposure(regionData.collections, exposure);

  for (let i = 0; i < LAYER_NAMES.length; i++) {
    const name = LAYER_NAMES[i];
    const collection = regionData.collections[i];

    if (name === "physical_masts") {
      // keep the same masts, only take the new properties
      for (const mast of masts) {
        for (const feature of collection.features) {
          if (feature.properties.site_id === mast.properties.site_id) {
            mast.properties = feature.properties;
          }
        }
      }
    } else if (name === "cell_points" && map) {
      map.getSource("intel-" + name).setData(hexagonCells(collection));
    } else if (name === "power_grid_scored" && map) {
      map.getSource("intel-" + name).setData(powerMarkers(collection));
    }
  }

  applyHazardStyle();
  showPanels();
  renderLegend();
  updateHazardAvailability();

  // the fire-cut roads also changed
  const region = regionData.region;
  api.getRegionLayer(region, "fire_cut_roads").then(function (roads) {
    if (!regionData || regionData.region !== region) {
      return;
    }
    regionData.roads.fire_cut_roads = roads;
    if (map) {
      map.getSource("intel-fire_cut_roads").setData(roads);
    }
    renderLegend();
  }).catch(function () {});
}

// ---------------------------------------------------------------- flood model card

// sets the date field from the preset (tomorrow / flood day / dry day / custom)
function applyPreset() {
  if (!forecastInfo) {
    return;
  }
  const event = forecastInfo.events[regionSelect.value];
  const preset = runPreset.value;

  if (preset === "tomorrow") {
    runDate.value = forecastInfo.tomorrow;
  }
  if (preset === "flood" && event) {
    runDate.value = event.flood;
  }
  if (preset === "dry" && event) {
    runDate.value = event.dry;
  }
  runDate.hidden = preset !== "custom";
}

// explains the forecast in words, with a bar from "dry day" to "flood day"
function showForecastResult(forecast) {
  if (!forecast) {
    runResult.replaceChildren(makeEl("p", "No forecast yet. Pick a date and run the model."));
    return;
  }

  // how "flood-like" the weather is: -1 = dry day, +1 = flood day (highest of the areas)
  let scale = null;
  for (const aoi of forecast.aois || []) {
    const matched = aoi.weather_matched || {};
    let value = matched.regime;
    if (value === undefined || value === null) {
      value = matched.storm_intensity;
    }
    if (Number.isFinite(value) && (scale === null || value > scale)) {
      scale = value;
    }
  }

  const area = forecast.tier_area_km2 || {};
  const medium = area.Medium || 0;
  const high = area.High || 0;
  const critical = area.Critical || 0;
  const zones = medium + high + critical;

  let label = "unknown";
  if (scale !== null) {
    if (scale <= -0.5) {
      label = "dry, like a normal day";
    } else if (scale < 0.1) {
      label = "wetter than normal";
    } else if (scale < 0.6) {
      label = "close to flood conditions";
    } else {
      label = "flood conditions";
    }
  }

  const gauge = makeEl("div", null, "intel-gauge");
  const marker = document.createElement("i");
  let position = 0;
  if (scale !== null) {
    position = Math.max(0, Math.min(100, (scale + 1) * 50));
  }
  marker.style.left = position + "%";
  gauge.append(marker);

  const ends = makeEl("div", null, "intel-gauge-ends");
  ends.append(makeEl("span", "Dry day"), makeEl("span", "Flood day"));

  let verdict = "No flood zones: every area is low risk, so nothing is drawn on the map.";
  if (zones > 0) {
    verdict = fmt(zones) + " km² of medium-to-critical flood zones (" + fmt(high + critical) + " km² high or critical).";
  }

  let headline = forecast.target_date + ": weather is " + label;
  if (scale !== null) {
    let sign = "";
    if (scale > 0) {
      sign = "+";
    }
    headline = headline + " (" + sign + fmt(scale) + ")";
  }
  headline = headline + ".";

  runResult.replaceChildren(makeEl("p", headline, "intel-run-headline"), gauge, ends, makeEl("p", verdict));
}

async function runFloodModel() {
  const region = regionSelect.value;
  if (!region || !regionData) {
    return;
  }

  let date = runDate.value;
  if (!date && forecastInfo) {
    date = forecastInfo.tomorrow;
  }

  runButton.disabled = true;
  runButton.textContent = "Running…";

  // timer text while we wait
  const started = performance.now();
  const timer = setInterval(function () {
    const seconds = ((performance.now() - started) / 1000).toFixed(1);
    runResult.replaceChildren(makeEl("p", "Fetching weather for " + date + " and running the model… " + seconds + " s"));
  }, 100);

  try {
    const answer = await api.runRegionForecast(region, date);
    if (!regionData || regionData.region !== region) {
      return;
    }
    regionData.forecast = answer.summary;
    regionData.forecastZones = answer.zones;
    forecastBox.checked = true;
    if (map) {
      map.getSource("intel-forecast_flood_zones").setData(answer.zones);
    }
    showPanels();
    updateVisibility();
    clearInterval(timer);
    showForecastResult(answer.summary);
  } catch (error) {
    clearInterval(timer);
    runResult.replaceChildren(makeEl("p", "Model run failed: " + error.message, "intel-run-error"));
    console.error(error);
  } finally {
    clearInterval(timer);
    runButton.disabled = false;
    runButton.textContent = "Run model";
  }
}

// ---------------------------------------------------------------- map clicks

// masts are drawn by the tower layer, so maplibre cannot tell us if we clicked one.
// We check the distance from the click to the line between the foot and the top of every tower.
function mastNearPoint(point) {
  let closest = null;
  let closestDistance = 10;  // pixels

  for (const mast of visibleMasts) {
    const base = map.project(mast.coordinates);
    let top = mastLayer.projectBeacon(mast.id);
    if (!top) {
      top = base;
    }

    const dx = top.x - base.x;
    const dy = top.y - base.y;
    const lengthSquared = dx * dx + dy * dy;

    let fraction = 0;
    if (lengthSquared > 0) {
      fraction = ((point.x - base.x) * dx + (point.y - base.y) * dy) / lengthSquared;
      fraction = Math.max(0, Math.min(1, fraction));
    }

    const distance = Math.hypot(point.x - base.x - fraction * dx, point.y - base.y - fraction * dy);
    if (distance < closestDistance) {
      closest = mast;
      closestDistance = distance;
    }
  }
  return closest;
}

function existingRoadLayers() {
  const ids = [];
  for (const id of ROAD_LAYER_IDS) {
    if (map.getLayer(id)) {
      ids.push(id);
    }
  }
  return ids;
}

function onMapClick(event) {
  const mast = mastNearPoint(event.point);
  if (mast) {
    showDetail(mast.properties);
    return;
  }
  if (!regionData) {
    return;
  }

  // a click on a cell is handled by the cell click handler
  if (map.queryRenderedFeatures(event.point, { layers: ["intel-cells"] }).length > 0) {
    return;
  }

  const roads = map.queryRenderedFeatures(event.point, { layers: existingRoadLayers() });
  if (roads.length > 0) {
    showRoadDetail(roads[0].properties);
    return;
  }

  if (hazard === "fire") {
    showFireZone(event.point);
    return;
  }

  if (map.getLayer("intel-forecast")) {
    const zones = map.queryRenderedFeatures(event.point, { layers: ["intel-forecast"] });
    if (zones.length > 0) {
      showForecastDetail(zones[0].properties);
    }
  }
}

function onCellClick(event) {
  if (regionData && !mastNearPoint(event.point)) {
    showDetail(event.features[0].properties);
  }
}

function onMouseMove(event) {
  let pointer = false;
  if (regionData) {
    const layerIds = ["intel-cells"].concat(ROAD_LAYER_IDS);
    pointer = map.queryRenderedFeatures(event.point, { layers: layerIds }).length > 0;
  }
  if (mastNearPoint(event.point)) {
    pointer = true;
  }
  if (pointer) {
    map.getCanvas().style.cursor = "pointer";
  } else {
    map.getCanvas().style.cursor = "";
  }
}

// ---------------------------------------------------------------- buttons and boxes

regionSelect.addEventListener("change", function () {
  if (regionSelect.value) {
    loadRegion(regionSelect.value);
  }
  applyPreset();
});

runPreset.addEventListener("change", applyPreset);
runButton.addEventListener("click", runFloodModel);
observedBox.addEventListener("change", updateVisibility);
forecastBox.addEventListener("change", updateVisibility);
roadsBox.addEventListener("change", function () {
  updateVisibility();
  renderLegend();
});
cascadeSelect.addEventListener("change", function () {
  if (map) {
    setCascadeFilter();
  }
});

function setCascadeFilter() {
  if (cascadeSelect.value) {
    map.setFilter("intel-cascade", ["==", ["get", "risk_tier"], cascadeSelect.value]);
  } else {
    map.setFilter("intel-cascade", null);
  }
}

// the flood model card is only shown when the backend answers
// (the static Cloudflare site cannot run Python)
api.getForecastInfo().then(function (info) {
  forecastInfo = info;
  runDate.max = info.max_date;
  applyPreset();
  updateFloodCard();
}).catch(function () {
  forecastInfo = null;
  updateFloodCard();
});

// ---------------------------------------------------------------- start

// called from demo.js when the page opens
export async function enter() {
  await initFire(applyFireRun);
  renderLegend();
  statusBox.textContent = "Loading regions…";

  try {
    const answer = await api.listRegions();
    for (const region of answer.regions) {
      let name = region.name;
      if (region.id === "grecia") {
        name = "Greece · " + region.name;
      }
      regionSelect.add(new Option(name, region.id));
    }
    regionSelect.disabled = answer.regions.length === 0;

    if (answer.regions.length > 0) {
      regionSelect.value = answer.regions[0].id;
      await loadRegion(regionSelect.value);
      resumeFire(applyFireRun);
    } else {
      statusBox.textContent = "No regions available.";
    }
  } catch (error) {
    statusBox.textContent = "Could not load regions. Reload the page to retry.";
    console.error(error);
  }
}

// called from demo.js when the map is ready
export function attachMap(mapInstance) {
  map = mapInstance;
  addSquareIcon();

  // one geojson source for every layer source name
  const sourceNames = [];
  for (const layer of LAYERS) {
    if (!sourceNames.includes(layer.source)) {
      sourceNames.push(layer.source);
    }
  }
  for (const name of sourceNames) {
    map.addSource("intel-" + name, { type: "geojson", data: EMPTY });
  }

  for (const layer of LAYERS) {
    const copy = Object.assign({}, layer);
    copy.source = "intel-" + layer.source;
    copy.layout = Object.assign({}, layer.layout, { visibility: "none" });
    map.addLayer(copy);
  }

  // fire layers go under the roads
  addFireLayers(map, "intel-roads-flood-observed-casing");
  map.addLayer(mastLayer);
  setCascadeFilter();
  setHazard(hazard);

  if (regionData) {
    drawRegion();
    statusBox.textContent = "";
  }

  map.on("click", "intel-cells", onCellClick);
  map.on("click", onMapClick);
  map.on("mousemove", onMouseMove);
}
