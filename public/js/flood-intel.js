import { createTowerLayer } from "./tower-layer.js";
import { createFireIntel, withFireExposure, fireDetailRows, fireColors } from "./fire-intel.js";
import {
  listRegions, getRegionManifest, getRegionLayer, getRegionForecast, getForecastInfo, runRegionForecast,
} from "./services/regions.js";

const tiers = { Low: "#16a34a", Medium: "#eab308", High: "#f97316", Critical: "#dc2626" };
// 48x the real-world-scale lattice tower, since buildTowerMesh() derives every
// other dimension (leg thickness, base radius, etc.) proportionally from
// height — scaling height alone scales the whole model uniformly.
const mastHeights = { Low: 2160, Medium: 3840, High: 6240, Critical: 7680 };
const cellHeights = { Low: 50, Medium: 130, High: 230, Critical: 350 };
const cellRadius = 95; // metres
const metersPerDegree = 111_195;
const regionPitch = 45;
function tierColorFor(property) {
  return ["match", ["get", property], ...Object.entries(tiers).flat(), "#8a94a6"];
}
const tierColor = tierColorFor("risk_tier");
const floodColor = "#0284c7";
const powerColor = ["case", ["==", ["get", "flood_intersects_extent"], true], "#dc2626",
  ["interpolate", ["linear"], ["number", ["get", "power_flood_prob"], 0], 0, "#16a34a", 1, "#dc2626"]];
const layerNames = [
  "predicted_flood_zones", "flood_extent", "telecom_impact_zones", "power_grid_scored",
  "cascade_links", "cell_points", "physical_masts",
];
const cascadeId = "intel-cascade";
const forecastId = "intel-forecast";
const forecastSource = "forecast_flood_zones";
const emptyCollection = { type: "FeatureCollection", features: [] };
const cellId = "intel-cells";
const point = ["==", ["geometry-type"], "Point"];

const roadColor = "#d946ef";
const roadAtRiskColor = "#f59e0b";
const roadWidth = ["interpolate", ["linear"], ["zoom"], 8, 1.4, 12, 3, 15, 6];
const roadCasingWidth = ["interpolate", ["linear"], ["zoom"], 8, 2.6, 12, 5, 15, 9];
const roadHazard = { flood_cut_roads: "flood", fire_cut_roads: "fire" };
const roadLayerIds = [];
function roadLayers(source, styles) {
  const out = [];
  for (const [id, filter, dash] of styles) {
    const f = filter ? { filter } : {};
    out.push({ id: `${id}-casing`, source, type: "line", ...f,
      layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": "#1f1033", "line-width": roadCasingWidth, "line-opacity": 0.85 } });
    out.push({ id, source, type: "line", ...f, layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": dash ? roadAtRiskColor : roadColor, "line-width": roadWidth,
        ...(dash ? { "line-dasharray": dash } : {}) } });
    roadLayerIds.push(id);
  }
  return out;
}

const layers = [
  { id: "intel-predicted", source: "predicted_flood_zones", type: "fill", paint: {
    "fill-color": ["match", ["get", "zone_tier"], "Medium", "#f59e0b", "High", "#f97316", "Critical", "#dc2626", "#f59e0b"],
    "fill-opacity": 0.35,
  } },
  // Next-day forecast from aegis-model/forecast.py. Low hexes are left out to keep the map readable.
  { id: forecastId, source: forecastSource, type: "fill",
    filter: ["!=", ["get", "zone_tier"], "Low"],
    paint: { "fill-color": tierColorFor("zone_tier"), "fill-opacity": 0.5 } },
  { id: "intel-forecast-outline", source: forecastSource, type: "line",
    filter: ["!=", ["get", "zone_tier"], "Low"],
    paint: { "line-color": tierColorFor("zone_tier"), "line-width": 0.6, "line-opacity": 0.9 } },
  { id: "intel-observed-fill", source: "flood_extent", type: "fill",
    paint: { "fill-color": floodColor, "fill-opacity": 0.16 } },
  { id: "intel-observed-outline", source: "flood_extent", type: "line",
    paint: { "line-color": floodColor, "line-width": 2, "line-dasharray": [2, 2] } },
  { id: "intel-telecom", source: "telecom_impact_zones", type: "fill",
    paint: { "fill-color": tierColor, "fill-opacity": 0.18 } },
  { id: "intel-grid", source: "power_grid_scored", type: "line",
    filter: ["==", ["geometry-type"], "LineString"],
    paint: { "line-color": powerColor, "line-width": 2 } },
  { id: "intel-substations", source: "power_grid_scored", type: "symbol",
    filter: ["all", point, ["==", ["get", "power"], "substation"]],
    layout: { "icon-image": "intel-square", "icon-allow-overlap": true, "icon-ignore-placement": true },
    paint: { "icon-color": powerColor, "icon-halo-color": "#111827", "icon-halo-width": 1 } },
  { id: cascadeId, source: "cascade_links", type: "line",
    paint: { "line-color": tierColor, "line-width": 2, "line-dasharray": [3, 2] } },
  // Blocked roads (services/roads.py): dark casing + magenta stretch, dashed when only predicted.
  ...roadLayers("flood_cut_roads", [
    ["intel-roads-flood-observed", ["==", ["get", "cause"], "Flooded (observed)"], null],
    ["intel-roads-flood-predicted", ["!=", ["get", "cause"], "Flooded (observed)"], [2, 1.5]],
  ]),
  ...roadLayers("fire_cut_roads", [["intel-roads-fire", null, null]]),
  { id: cellId, source: "cell_points", type: "fill-extrusion", paint: {
    "fill-extrusion-color": tierColor,
    "fill-extrusion-height": ["match", ["get", "risk_tier"], ...Object.entries(cellHeights).flat(), cellHeights.Low],
  } },
];

// ---- Hazard layers: the map shows either flood or wildfire, never both ----
// Flood-only layers are hidden in wildfire mode; the shared infrastructure
// (cells, masts, power grid) stays, recoloured by the selected hazard.
const floodOnlySources = new Set([
  "predicted_flood_zones", forecastSource, "flood_extent", "telecom_impact_zones", "cascade_links",
]);
const fireSeverity = ["coalesce", ["get", "fire_severity_class"], "Not scored"];
const fireAssetColors = { None: "#16a34a", ...fireColors };
const unscored = "#64748b";
const fireAssetColor = ["match", fireSeverity, ...Object.entries(fireAssetColors).flat(), unscored];
const fireCellHeights = { None: cellHeights.Low, Low: cellHeights.Medium, Moderate: cellHeights.High, Extreme: cellHeights.Critical };
const fireMastHeights = { None: mastHeights.Low, Low: mastHeights.Medium, Moderate: mastHeights.High, Extreme: mastHeights.Critical };
const firePowerColor = ["case", ["!", ["has", "power_fire_prob"]], unscored,
  ["interpolate", ["linear"], ["get", "power_fire_prob"], 0, "#16a34a", 0.25, "#fbbf24", 0.6, "#f97316", 0.85, "#b91c1c"]];
const hazardPaint = {
  flood: {
    cellColor: tierColor,
    cellHeight: ["match", ["get", "risk_tier"], ...Object.entries(cellHeights).flat(), cellHeights.Low],
    power: powerColor,
  },
  fire: {
    cellColor: fireAssetColor,
    cellHeight: ["match", fireSeverity, ...Object.entries(fireCellHeights).flat(), cellHeights.Low],
    power: firePowerColor,
  },
};

// "Damaged" assets for the legend filter: inside the observed flood or cut off
// from road access (flood), or inside the predicted fire perimeter (wildfire).
const damagedExpr = {
  flood: ["any", ["==", ["get", "flooded_observed"], true], ["==", ["get", "crew_isolated"], true]],
  fire: ["==", ["get", "fire_cut"], true],
};
const isDamaged = {
  flood: (p) => p.flooded_observed === true || p.crew_isolated === true,
  fire: (p) => p.fire_cut === true,
};
const tierKey = {
  flood: (p) => p.risk_tier ?? "Low",
  fire: (p) => p.fire_severity_class ?? "Not scored",
};

function hexagonCells(collection) {
  return {
    ...collection,
    features: collection.features.filter(({ geometry }) => geometry?.type === "Point").map((feature) => {
      const [longitude, latitude] = feature.geometry.coordinates;
      const latRadius = cellRadius / metersPerDegree;
      const lonRadius = latRadius / Math.cos(latitude * Math.PI / 180);
      const ring = Array.from({ length: 6 }, (_, index) => {
        const angle = index * Math.PI / 3;
        return [longitude + lonRadius * Math.cos(angle), latitude + latRadius * Math.sin(angle)];
      });
      ring.push(ring[0]);
      return { ...feature, geometry: { type: "Polygon", coordinates: [ring] } };
    }),
  };
}

function addSquareIcon(map) {
  const size = 32;
  const data = new Uint8Array(size * size * 4);
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const dx = Math.abs(x - (size - 1) / 2);
      const dy = Math.abs(y - (size - 1) / 2);
      const distance = Math.max(dx, dy) - 6;
      // Match MapLibre's signed-distance-field cutoff, leaving room for the outline.
      data[(y * size + x) * 4 + 3] = Math.max(0, Math.min(255, 191 - distance * 32));
    }
  }
  map.addImage("intel-square", { width: size, height: size, data }, { sdf: true });
}

function extendBounds(bounds, coordinates) {
  if (Number.isFinite(coordinates?.[0]) && Number.isFinite(coordinates?.[1])) {
    bounds.extend(coordinates.slice(0, 2));
    return;
  }
  coordinates?.forEach((part) => extendBounds(bounds, part));
}

function regionBounds(collections) {
  const bounds = new maplibregl.LngLatBounds();
  function extendGeometry(geometry) {
    extendBounds(bounds, geometry?.coordinates);
    geometry?.geometries?.forEach(extendGeometry);
  }
  collections.forEach(({ features }) => features.forEach(({ geometry }) => extendGeometry(geometry)));
  return bounds;
}

function powerMarkers(collection) {
  // OSM also represents some substations as footprints. Use the footprint's
  // bounding-box center for a single square marker.
  return {
    ...collection,
    features: collection.features.map((feature) => {
      if (feature.properties?.power !== "substation" || feature.geometry?.type !== "Polygon") return feature;
      const bounds = new maplibregl.LngLatBounds();
      extendBounds(bounds, feature.geometry.coordinates);
      if (bounds.isEmpty()) return feature;
      return { ...feature, geometry: { type: "Point", coordinates: bounds.getCenter().toArray() } };
    }),
  };
}

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text != null) element.textContent = text;
  if (className) element.className = className;
  return element;
}

const numberFormat = new Intl.NumberFormat("en", { maximumFractionDigits: 2 });
const display = (value) => typeof value === "number" ? numberFormat.format(value) : value ?? "—";
const percent = (value) => value == null ? "—" : `${display(value * 100)}%`;

function propertyList(value) {
  // MapLibre exposes array properties from rendered GeoJSON as JSON strings.
  if (typeof value === "string") {
    try {
      value = JSON.parse(value);
    } catch {
      return [value];
    }
  }
  return Array.isArray(value) ? value : [];
}

function renderFireDetail(panel, properties) {
  const section = node("section", null, "glass-panel panel-block intel-detail");
  const severity = properties.fire_severity_class ?? "Not scored";
  const badge = node("span", properties.direct_fire_prob == null ? "Outside the wildfire grid"
    : `${severity} · ${percent(properties.direct_fire_prob)} fire`, "intel-chip");
  badge.style.borderColor = fireAssetColors[severity] ?? unscored;
  const precision = properties.location_precision;
  const category = properties.asset_category ?? "Asset";
  section.append(node("h3", properties.site_id ?? "Asset"), badge,
    node("p", precision ? `${category} (${precision})` : category));
  const rows = [
    ...fireDetailRows(properties),
    ["Inside fire perimeter", properties.fire_cut == null ? "—" : properties.fire_cut ? "Yes (p ≥ 60%)" : "No"],
    ["Direct Flood (for the combined score)", percent(properties.direct_flood_prob)],
    ["Est. Residents (1km)", display(properties.pop_1km_est)],
  ];
  const list = node("dl");
  for (const [label, value] of rows) {
    const row = node("div", null, "kv-row");
    row.append(node("dt", label), node("dd", value));
    list.append(row);
  }
  section.append(list, node("p", "Wildfire probability is the Sen2Fire U-Net's maximum within ~90 m of the asset, "
    + "combined with its flood probability by Noisy-OR.", "map-legend-note"));
  panel.replaceChildren(section);
}

function renderDetail(panel, properties) {
  const section = node("section", null, "glass-panel panel-block intel-detail");
  const heading = node("h3", properties.site_id ?? "Asset");
  const badge = node("span", `${properties.risk_tier ?? "Unknown"} · ${display(properties.risk_score)}/100`, "intel-chip");
  badge.style.borderColor = tiers[properties.risk_tier] ?? "#8a94a6";
  const precision = properties.location_precision;
  const category = properties.asset_category ?? "Asset";
  section.append(heading, badge, node("p", precision ? `${category} (${precision})` : category));

  const access = properties.road_access_status ?? "—";
  const isolation = properties.crew_isolated;
  const rows = [
    ["Direct Flood", percent(properties.direct_flood_prob)],
    ["Power Cascade", percent(properties.power_cascade_risk)],
    ["Road Access", isolation == null ? access : `${access} · ${isolation === true ? "Crew isolated" : "Crew not isolated"}`],
    ["Est. Residents (1km)", display(properties.pop_1km_est)],
  ];
  const breakdown = node("dl");
  for (const [label, value] of rows) {
    const row = node("div", null, "kv-row");
    row.append(node("dt", label), node("dd", value));
    breakdown.append(row);
  }
  section.append(breakdown);

  const action = node("div", null, "intel-action");
  action.append(node("h4", "Dispatch"), node("strong", display(properties.dispatch_squad)),
    node("p", display(properties.tactical_action)));
  section.append(action);

  const causes = propertyList(properties.failure_causes);
  if (causes.length) {
    const chips = node("ul", null, "intel-chips");
    chips.append(...causes.map((cause) => node("li", cause, "intel-chip")));
    section.append(node("h4", "Failure causes"), chips);
  }
  const reasons = propertyList(properties.why);
  if (reasons.length) {
    const list = node("ul", null, "intel-reasons");
    list.append(...reasons.map((reason) => node("li", reason)));
    section.append(node("h4", "Why this score"), list);
  }
  panel.replaceChildren(section);
}

function renderKpis(panel, region, { manifest }) {
  const kpis = manifest?.[`${region}_kpis`];
  const fields = region === "galati" ? [
    ["Total towers", kpis?.total_towers],
    ["Critical towers", kpis?.tier_counts?.Critical],
    ["High or critical towers", kpis?.high_or_critical_towers],
    ["Est. population under high or critical towers", kpis?.est_pop_under_high_critical_towers],
    ["Road-isolated towers", kpis?.road_isolated_towers],
  ] : [
    ["Thessaly cells", kpis?.thessaly_total_cells],
    ["Larissa cells", kpis?.larissa_cells],
    ["Larissa cells in observed flood extent", kpis?.larissa_observed_flooded_cells],
    ["Larissa physical masts", kpis?.larissa_physical_masts_osm],
    ["Larissa flood-cut roads", kpis?.larissa_flood_cut_roads],
  ];

  const cards = node("dl", null, "intel-kpi-grid");
  for (const [label, value] of fields) {
    if (value == null) continue;
    const card = node("div", null, "intel-kpi");
    card.append(node("dt", label), node("dd", display(value)));
    cards.append(card);
  }
  panel.replaceChildren(cards.children.length ? cards : node("p", "No regional indicators available."));
}

function renderRoadDetail(panel, properties) {
  const section = node("section", null, "glass-panel panel-block intel-detail");
  const badge = node("span", properties.cause, "intel-chip");
  badge.style.borderColor = properties.cause === "At risk (predicted)" ? roadAtRiskColor : roadColor;
  section.append(node("h3", properties.name || "Unnamed road"), badge,
    node("p", `OpenStreetMap ${String(properties.highway ?? "road").replaceAll("_", " ")} · way ${properties.osm_id}`));
  const rows = [
    ["Blocked stretch", `${display(properties.cut_km)} km`],
    ["Whole road", `${display(properties.road_km)} km`],
    ["Cause", properties.cause === "Fire-cut" ? "Inside the predicted fire perimeter"
      : properties.cause === "Flooded (observed)" ? "Inside the observed Copernicus flood extent"
        : "Inside a predicted High/Critical flood zone"],
  ];
  const list = node("dl");
  for (const [label, value] of rows) {
    const row = node("div", null, "kv-row");
    row.append(node("dt", label), node("dd", value));
    list.append(row);
  }
  section.append(list);
  panel.replaceChildren(section);
}

function renderForecastDetail(panel, properties, forecast) {
  const section = node("section", null, "glass-panel panel-block intel-detail");
  const badge = node("span", `${properties.zone_tier} · ${percent(properties.forecast_prob)}`, "intel-chip");
  badge.style.borderColor = tiers[properties.zone_tier] ?? "#8a94a6";
  section.append(node("h3", "Forecast flood zone"), badge,
    node("p", `Predicted for ${forecast?.target_date ?? "the next day"} by the v4 flood ensemble.`));
  const rows = [
    ["Mean probability", percent(properties.forecast_prob)],
    ["Max probability", percent(properties.forecast_prob_max)],
    ["Sample points", display(properties.sample_points)],
    ["Flood area (AOI)", display(properties.aoi)],
    ["Weather source", (forecast?.weather_source ?? []).join(", ") || "—"],
  ];
  const list = node("dl");
  for (const [label, value] of rows) {
    const row = node("div", null, "kv-row");
    row.append(node("dt", label), node("dd", value));
    list.append(row);
  }
  section.append(list);
  panel.replaceChildren(section);
}

export function createFloodIntel({
  kpiPanel, rightPanel, regionSelect, observed, forecastToggle, runPreset, runDate, runButton, runResult, runCard,
  cascade, status, legend, hazardButtons, floodControls, roadsToggle, fire: fireElements,
}) {
  const fire = createFireIntel({ kpiPanel, rightPanel, ...fireElements });
  let hazard = "flood";
  // Legend filter state, per hazard: tiers switched off + "only damaged".
  const hiddenTiers = { flood: new Set(), fire: new Set() };
  const damagedOnly = { flood: false, fire: false };
  let visibleMasts = [];
  let forecastInfo;
  let map;
  const mastLayer = createTowerLayer("intel-masts");
  let masts = [];
  let request = 0;
  let regionData;
  let bounds;

  const mastHeight = ({ properties }) => hazard === "fire"
    ? fireMastHeights[properties.fire_severity_class] ?? mastHeights.Low
    : mastHeights[properties.risk_tier] ?? mastHeights.Low;
  const mastColor = ({ properties }) => hazard === "fire"
    ? fireAssetColors[properties.fire_severity_class] ?? unscored
    : tiers[properties.risk_tier] ?? "#8a94a6";
  const showDetail = (properties) => (hazard === "fire" ? renderFireDetail : renderDetail)(rightPanel, properties);

  // Custom layers have no rendered features to query. Test the projected tower
  // from its ground anchor to its beacon so the upper mesh stays clickable at high zoom.
  function mastNearPoint(point) {
    let closest;
    let closestDistance = 10;
    for (const mast of visibleMasts) {
      const base = map.project(mast.coordinates);
      const top = mastLayer.projectBeacon(mast.id) ?? base;
      const dx = top.x - base.x;
      const dy = top.y - base.y;
      const lengthSquared = dx * dx + dy * dy;
      const fraction = lengthSquared
        ? Math.max(0, Math.min(1, ((point.x - base.x) * dx + (point.y - base.y) * dy) / lengthSquared))
        : 0;
      const distance = Math.hypot(point.x - base.x - fraction * dx, point.y - base.y - fraction * dy);
      if (distance < closestDistance) {
        closest = mast;
        closestDistance = distance;
      }
    }
    return closest;
  }

  // Copies each asset's wildfire score (from the last fire run) into its properties.
  function mergeFireExposure(collections, exposure) {
    if (!exposure) return collections;
    return collections.map((collection, i) => {
      if (layerNames[i] === "physical_masts") return withFireExposure(collection, exposure.masts);
      if (layerNames[i] === "cell_points") return withFireExposure(collection, exposure.cells);
      if (layerNames[i] === "power_grid_scored") return withFireExposure(collection, exposure.power_lines, "id");
      return collection;
    });
  }

  // After a fire run: refresh asset scores and KPIs without refitting the map.
  function applyFireRun(exposure) {
    if (!regionData) return;
    regionData.collections = mergeFireExposure(regionData.collections, exposure);
    regionData.collections.forEach((collection, i) => {
      const name = layerNames[i];
      if (name === "physical_masts") {
        const byId = new Map(collection.features.map(({ properties }) => [properties?.site_id, properties]));
        masts = masts.map((mast) => ({ ...mast, properties: byId.get(mast.properties.site_id) ?? mast.properties }));
      } else if (name === "cell_points" && map) {
        map.getSource(`intel-${name}`).setData(hexagonCells(collection));
      } else if (name === "power_grid_scored" && map) {
        map.getSource(`intel-${name}`).setData(powerMarkers(collection));
      }
    });
    applyHazardStyle();
    renderPanels();
    renderLegend();
    updateHazardAvailability();
    const region = regionData.region;
    getRegionLayer(region, "fire_cut_roads").then((roads) => {
      if (regionData?.region !== region) return;
      regionData.roads.fire_cut_roads = roads;
      map?.getSource("intel-fire_cut_roads").setData(roads);
      renderLegend();
    }).catch(() => {});
  }

  // ---- Hazard selector ------------------------------------------------------
  function applyHazardStyle() {
    if (!map) return;
    const paint = hazardPaint[hazard];
    map.setPaintProperty(cellId, "fill-extrusion-color", paint.cellColor);
    map.setPaintProperty(cellId, "fill-extrusion-height", paint.cellHeight);
    map.setPaintProperty("intel-grid", "line-color", paint.power);
    map.setPaintProperty("intel-substations", "icon-color", paint.power);
    applyAssetFilter();
  }

  // Legend filter -> cells (layer filter) and masts (only matching towers are built).
  function assetVisible(properties) {
    return !hiddenTiers[hazard].has(tierKey[hazard](properties))
      && (!damagedOnly[hazard] || isDamaged[hazard](properties));
  }

  function applyAssetFilter() {
    if (!map) return;
    const key = hazard === "flood" ? ["coalesce", ["get", "risk_tier"], "Low"] : fireSeverity;
    const parts = [];
    if (hiddenTiers[hazard].size) parts.push(["!", ["in", key, ["literal", [...hiddenTiers[hazard]]]]]);
    if (damagedOnly[hazard]) parts.push(damagedExpr[hazard]);
    map.setFilter(cellId, parts.length ? ["all", ...parts] : null);
    visibleMasts = masts.filter(({ properties }) => assetVisible(properties));
    mastLayer.setTowers(visibleMasts, mastHeight, mastColor);
  }

  function renderPanels() {
    kpiPanel.replaceChildren();
    if (!regionData) return;
    if (hazard === "flood") {
      renderKpis(kpiPanel, regionData.region, regionData.manifest);
    } else {
      fire.renderKpis();
    }
  }

  function assetProperties() {
    if (!regionData) return [];
    const cells = regionData.collections[layerNames.indexOf("cell_points")]?.features ?? [];
    return [...cells.map((f) => f.properties ?? {}), ...masts.map((m) => m.properties ?? {})];
  }

  // Each tier is a toggle button with its asset count; clicking it hides/shows that tier.
  function legendFilter(entries) {
    const assets = assetProperties();
    const list = node("ul", null, "legend-filter");
    for (const [key, label, color] of entries) {
      const count = assets.filter((p) => tierKey[hazard](p) === key).length;
      const on = !hiddenTiers[hazard].has(key);
      const button = node("button", null, "legend-toggle");
      button.type = "button";
      button.setAttribute("aria-pressed", String(on));
      button.title = on ? `Hide ${label}` : `Show ${label}`;
      const dot = node("span", null, "status-dot");
      dot.style.background = color;
      button.append(dot, node("span", label, "legend-label"), node("span", String(count), "legend-count"));
      button.addEventListener("click", () => {
        if (hiddenTiers[hazard].has(key)) hiddenTiers[hazard].delete(key);
        else hiddenTiers[hazard].add(key);
        applyAssetFilter();
        renderLegend();
        legend.querySelector(`[data-key="${CSS.escape(key)}"]`)?.focus();
      });
      button.dataset.key = key;
      const item = node("li");
      item.append(button);
      list.append(item);
    }
    return list;
  }

  function legendDamaged() {
    const assets = assetProperties();
    const count = assets.filter(isDamaged[hazard]).length;
    const label = node("label", null, "legend-check");
    const box = node("input");
    box.type = "checkbox";
    box.checked = damagedOnly[hazard];
    box.addEventListener("change", () => {
      damagedOnly[hazard] = box.checked;
      applyAssetFilter();
      renderLegend();
      legend.querySelector(".legend-check input")?.focus();
    });
    label.append(box, hazard === "flood" ? `Only flooded or cut off (${count})` : `Only inside the fire (${count})`);
    return label;
  }

  function legendRoads() {
    if (!roadsToggle.checked || !regionData) return [];
    const source = hazard === "flood" ? "flood_cut_roads" : "fire_cut_roads";
    const features = regionData.roads?.[source]?.features ?? [];
    const km = (cause) => features.filter((f) => !cause || f.properties.cause === cause)
      .reduce((sum, f) => sum + (Number(f.properties.cut_km) || 0), 0).toFixed(1) * 1;
    const line = (color, dashed, text) => {
      const item = node("li");
      const swatch = node("span", null, `legend-line${dashed ? " is-dashed" : ""}`);
      swatch.style.color = color;
      item.append(swatch, text);
      return item;
    };
    const list = node("ul");
    if (!features.length) list.append(node("li", "No blocked roads in this layer.", "map-legend-note"));
    else if (hazard === "flood") {
      list.append(line(roadColor, false, `Flooded, observed · ${display(km("Flooded (observed)"))} km`),
        line(roadAtRiskColor, true, `At risk, predicted · ${display(km("At risk (predicted)"))} km`));
    } else {
      list.append(line(roadColor, false, `Inside fire perimeter · ${display(km())} km`));
    }
    return [node("h4", "Blocked roads"), list];
  }

  function filterNote() {
    const active = hiddenTiers[hazard].size || damagedOnly[hazard];
    if (!active) return [];
    const reset = node("button", "Show all", "legend-reset");
    reset.type = "button";
    reset.addEventListener("click", () => {
      hiddenTiers[hazard].clear();
      damagedOnly[hazard] = false;
      applyAssetFilter();
      renderLegend();
    });
    return [reset];
  }

  function renderLegend() {
    if (hazard === "flood") {
      legend.replaceChildren(node("h4", "Flood risk tiers"),
        legendFilter(Object.entries(tiers).map(([tier, color]) => [tier, tier, color])),
        legendDamaged(), ...filterNote(), ...legendRoads(),
        node("p", "Click a tier to hide or show it. Hexagons mark cells; lattice towers mark physical masts; "
          + "height represents flood risk.", "map-legend-note"));
    } else {
      legend.replaceChildren(node("h4", "Wildfire severity"),
        legendFilter([["None", "Outside fire (< 25%)", fireAssetColors.None], ["Low", "Low (25–50%)", fireColors.Low],
          ["Moderate", "Moderate (50–75%)", fireColors.Moderate], ["Extreme", "Extreme (≥ 75%)", fireColors.Extreme],
          ["Not scored", "Not scored", unscored]]),
        legendDamaged(), ...filterNote(), ...legendRoads(),
        node("p", "Click a tier to hide or show it. Fills are predicted fire zones; the dark line is the "
          + "fire perimeter (p ≥ 60%).", "map-legend-note"));
    }
  }

  function updateFloodCard() {
    runCard.hidden = !(forecastInfo && hazard === "flood");
  }

  function setHazard(next) {
    hazard = next;
    for (const button of hazardButtons) {
      const on = button.dataset.hazard === hazard;
      button.classList.toggle("is-active", on);
      button.setAttribute("aria-checked", String(on));
      button.tabIndex = on ? 0 : -1;
    }
    floodControls.hidden = hazard !== "flood";
    fire.setActive(hazard === "fire");
    updateFloodCard();
    applyHazardStyle();
    updateVisibility();
    renderPanels();
    renderLegend();
    if (regionData) showPrompt();
  }

  function updateHazardAvailability() {
    const fireButton = [...hazardButtons].find((b) => b.dataset.hazard === "fire");
    const available = fire.available();
    fireButton.disabled = !available;
    fireButton.title = available ? "" : "No wildfire model for this region";
    if (!available && hazard === "fire") setHazard("flood");
  }

  for (const button of hazardButtons) {
    button.addEventListener("click", () => { if (!button.disabled) setHazard(button.dataset.hazard); });
    button.addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
      const enabled = [...hazardButtons].filter((b) => !b.disabled);
      const next = enabled[(enabled.indexOf(button) + (event.key === "ArrowRight" ? 1 : enabled.length - 1)) % enabled.length];
      next.focus();
      setHazard(next.dataset.hazard);
    });
  }

  function updateVisibility() {
    if (!map) return;
    for (const layer of layers) {
      const road = roadHazard[layer.source];
      const visible = regionData && (hazard === "flood" || !floodOnlySources.has(layer.source))
        && (!road || (road === hazard && roadsToggle.checked))
        && (layer.source !== "flood_extent" || observed.checked)
        && (layer.source !== forecastSource || (forecastToggle.checked && regionData.forecast));
      map.setLayoutProperty(layer.id, "visibility", visible ? "visible" : "none");
    }
  }

  function fitRegion() {
    if (bounds && !bounds.isEmpty()) {
      map.fitBounds(bounds, { padding: 56, maxZoom: 14, pitch: regionPitch, bearing: 0, duration: 750 });
    }
  }

  const showPrompt = () => rightPanel.replaceChildren(node("p", "Select a cell or mast on the map to inspect its risk."));

  function drawRegion() {
    if (!map || !regionData) return;
    const { collections, forecast, forecastZones } = regionData;
    map.getSource(`intel-${forecastSource}`).setData(forecastZones ?? emptyCollection);
    for (const source of Object.keys(roadHazard)) {
      map.getSource(`intel-${source}`).setData(regionData.roads?.[source] ?? emptyCollection);
    }
    collections.forEach((collection, i) => {
      const name = layerNames[i];
      if (name === "physical_masts") {
        masts = collection.features.filter(({ geometry }) => geometry?.type === "Point").map((feature, index) => ({
          id: index,
          coordinates: feature.geometry.coordinates,
          properties: feature.properties,
        }));
        return;
      }
      let data = collection;
      if (name === "power_grid_scored") data = powerMarkers(collection);
      if (name === "cell_points") data = hexagonCells(collection);
      map.getSource(`intel-${name}`).setData(data);
    });
    bounds = regionBounds(collections);
    applyHazardStyle();
    renderPanels();
    renderLegend();
    showOutcome(forecast);
    map.resize();
    showPrompt();
    updateVisibility();
    fitRegion();
  }

  async function loadRegion(region) {
    const currentRequest = ++request;
    map?.stop();
    regionData = undefined;
    bounds = undefined;
    masts = [];
    visibleMasts = [];
    map?.getCanvas().style.setProperty("cursor", "");
    if (map) mastLayer.setTowers(masts, mastHeight);
    updateVisibility();
    kpiPanel.replaceChildren();
    rightPanel.replaceChildren();
    status.textContent = "Loading regional layers…";
    try {
      // The forecast is optional: a region still loads if forecast.py has not run yet.
      const optional = (promise) => promise.catch((error) => (error.status === 404 ? null : Promise.reject(error)));
      const [manifest, forecast, forecastZones, floodRoads, fireRoads, fireExposure, ...collections] = await Promise.all([
        getRegionManifest(region),
        optional(getRegionForecast(region)),
        optional(getRegionLayer(region, forecastSource)),
        optional(getRegionLayer(region, "flood_cut_roads")),
        optional(getRegionLayer(region, "fire_cut_roads")),
        fire.load(region).catch((error) => { console.error(error); return null; }),
        ...layerNames.map((layer) => getRegionLayer(region, layer)),
      ]);
      if (currentRequest !== request) return;
      regionData = {
        region, manifest, collections: mergeFireExposure(collections, fireExposure), forecast, forecastZones,
        roads: { flood_cut_roads: floodRoads, fire_cut_roads: fireRoads },
      };
      updateHazardAvailability();
      drawRegion();
      status.textContent = map ? "" : "Loading map…";
    } catch (error) {
      if (currentRequest !== request) return;
      status.textContent = "Could not load this region. Select a region to retry.";
      regionSelect.value = "";
      console.error(error);
    }
  }

  async function enter() {
    await fire.init(applyFireRun);
    renderLegend();
    status.textContent = "Loading regions…";
    try {
      const { regions } = await listRegions();
      for (const { id, name } of regions) {
        regionSelect.add(new Option(id === "grecia" ? `Greece · ${name}` : name, id));
      }
      regionSelect.disabled = !regions.length;
      regionSelect.value = regions[0]?.id ?? "";
      if (regionSelect.value) {
        await loadRegion(regionSelect.value);
        fire.resume(applyFireRun);
      } else status.textContent = "No regions available.";
    } catch (error) {
      status.textContent = "Could not load regions. Reload the page to retry.";
      console.error(error);
    }
  }

  regionSelect.addEventListener("change", () => {
    if (regionSelect.value) loadRegion(regionSelect.value);
    applyPreset();
  });

  // ---- Run the flood model from the site --------------------------------
  function applyPreset() {
    if (!forecastInfo) return;
    const event = forecastInfo.events[regionSelect.value];
    const preset = runPreset.value;
    if (preset === "tomorrow") runDate.value = forecastInfo.tomorrow;
    if (preset === "flood" && event) runDate.value = event.flood;
    if (preset === "dry" && event) runDate.value = event.dry;
    runDate.hidden = preset !== "custom";
  }

  // Explains a forecast in plain words. The flood pattern comes from terrain;
  // the day's weather only decides how strongly it is switched on.
  function showOutcome(forecast) {
    if (!forecast) {
      runResult.replaceChildren(node("p", "No forecast yet. Pick a date and run the model."));
      return;
    }
    const regimes = (forecast.aois ?? []).map((a) => a.weather_matched?.regime ?? a.weather_matched?.storm_intensity)
      .filter(Number.isFinite);
    const r = regimes.length ? Math.max(...regimes) : null;
    const area = forecast.tier_area_km2 ?? {};
    const zones = (area.Medium ?? 0) + (area.High ?? 0) + (area.Critical ?? 0);
    const label = r == null ? "unknown" : r <= -0.5 ? "dry, like a normal day" : r < 0.1 ? "wetter than normal"
      : r < 0.6 ? "close to flood conditions" : "flood conditions";

    const gauge = node("div", null, "intel-gauge");
    const marker = node("i");
    marker.style.left = `${r == null ? 0 : Math.max(0, Math.min(100, (r + 1) * 50))}%`;
    gauge.append(marker);
    const ends = node("div", null, "intel-gauge-ends");
    ends.append(node("span", "Dry day"), node("span", "Flood day"));

    const verdict = zones > 0
      ? `${display(zones)} km² of medium-to-critical flood zones (${display((area.High ?? 0) + (area.Critical ?? 0))} km² high or critical).`
      : "No flood zones: every area is low risk, so nothing is drawn on the map.";
    runResult.replaceChildren(
      node("p", `${forecast.target_date}: weather is ${label}${r == null ? "" : ` (${r > 0 ? "+" : ""}${display(r)})`}.`, "intel-run-headline"),
      gauge, ends, node("p", verdict),
    );
  }

  async function runModel() {
    const region = regionSelect.value;
    if (!region || !regionData) return;
    const date = runDate.value || forecastInfo?.tomorrow;
    runButton.disabled = true;
    runButton.textContent = "Running…";
    const started = performance.now();
    const tick = setInterval(() => {
      runResult.replaceChildren(node("p", `Fetching weather for ${date} and running the model… ${((performance.now() - started) / 1000).toFixed(1)} s`));
    }, 100);
    try {
      const { summary, zones } = await runRegionForecast(region, date);
      if (regionData?.region !== region) return;
      regionData.forecast = summary;
      regionData.forecastZones = zones;
      forecastToggle.checked = true;
      map?.getSource(`intel-${forecastSource}`).setData(zones);
      renderPanels();
      updateVisibility();
      clearInterval(tick);
      showOutcome(summary);
    } catch (error) {
      clearInterval(tick);
      runResult.replaceChildren(node("p", `Model run failed: ${error.message}`, "intel-run-error"));
      console.error(error);
    } finally {
      clearInterval(tick);
      runButton.disabled = false;
      runButton.textContent = "Run model";
    }
  }

  runPreset.addEventListener("change", applyPreset);
  runButton.addEventListener("click", runModel);
  // The card only appears when a backend that can run the model answers
  // (the static Cloudflare deployment cannot run Python).
  getForecastInfo().then((info) => {
    forecastInfo = info;
    runDate.max = info.max_date;
    applyPreset();
    updateFloodCard();
  }).catch(() => {
    forecastInfo = undefined;
    updateFloodCard();
  });
  observed.addEventListener("change", updateVisibility);
  roadsToggle.addEventListener("change", () => {
    updateVisibility();
    renderLegend();
  });
  forecastToggle.addEventListener("change", updateVisibility);
  cascade.addEventListener("change", () => {
    map?.setFilter(cascadeId, cascade.value ? ["==", ["get", "risk_tier"], cascade.value] : null);
  });

  return {
    enter,
    fitRegion,
    attachMap(instance) {
      map = instance;
      addSquareIcon(map);
      for (const name of new Set(layers.map(({ source }) => source))) {
        map.addSource(`intel-${name}`, { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      }
      for (const layer of layers) {
        map.addLayer({ ...layer, source: `intel-${layer.source}`, layout: { ...layer.layout, visibility: "none" } });
      }
      fire.attachMap(map, `${roadLayerIds[0]}-casing`);
      map.addLayer(mastLayer);
      if (cascade.value) map.setFilter(cascadeId, ["==", ["get", "risk_tier"], cascade.value]);
      setHazard(hazard);
      if (regionData) {
        drawRegion();
        status.textContent = "";
      }
      map.on("click", cellId, (event) => {
        if (regionData && !mastNearPoint(event.point)) {
          showDetail(event.features[0].properties);
        }
      });
      map.on("click", (event) => {
        const mast = mastNearPoint(event.point);
        if (mast) {
          showDetail(mast.properties);
          return;
        }
        if (!regionData || map.queryRenderedFeatures(event.point, { layers: [cellId] }).length) return;
        const [road] = map.queryRenderedFeatures(event.point, { layers: roadLayerIds.filter((id) => map.getLayer(id)) });
        if (road) {
          renderRoadDetail(rightPanel, road.properties);
          return;
        }
        if (hazard === "fire") {
          fire.zoneAt(event.point);
          return;
        }
        const [zone] = map.getLayer(forecastId) ? map.queryRenderedFeatures(event.point, { layers: [forecastId] }) : [];
        if (zone) renderForecastDetail(rightPanel, zone.properties, regionData.forecast);
      });
      map.on("mousemove", (event) => {
        const cell = regionData && map.queryRenderedFeatures(event.point, { layers: [cellId, ...roadLayerIds] }).length;
        map.getCanvas().style.cursor = mastNearPoint(event.point) || cell ? "pointer" : "";
      });
    },
  };
}
