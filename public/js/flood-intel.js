import { createTowerLayer } from "./tower-layer.js";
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
  { id: cellId, source: "cell_points", type: "fill-extrusion", paint: {
    "fill-extrusion-color": tierColor,
    "fill-extrusion-height": ["match", ["get", "risk_tier"], ...Object.entries(cellHeights).flat(), cellHeights.Low],
  } },
];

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

function renderForecast(panel, forecast) {
  if (!forecast) return;
  const aois = forecast.aois ?? [];
  const area = forecast.tier_area_km2 ?? {};
  const maxOf = (pick) => aois.length ? Math.max(...aois.map(pick)) : undefined;
  const regime = maxOf((a) => a.weather_matched?.regime ?? a.weather_matched?.storm_intensity ?? -Infinity);
  const fields = [
    ["High + critical zones", `${display((area.High ?? 0) + (area.Critical ?? 0))} km²`],
    ["Mean flood probability", percent(forecast.mean_prob)],
    ["Max 7-day rainfall", `${display(maxOf((a) => a.weather.era5_precip_7d_mm))} mm`],
    ["Max river vs. baseline", `×${display(maxOf((a) => a.weather.glofas_anomaly_ratio))}`],
    ["Weather: dry −1 … flood +1", Number.isFinite(regime) ? `${regime > 0 ? "+" : ""}${display(regime)}` : "—"],
  ];
  const wrap = node("div", null, "intel-forecast-block");
  wrap.append(node("h4", `Next-day forecast · ${forecast.target_date}`, "intel-forecast-title"));
  const cards = node("dl", null, "intel-kpi-grid");
  for (const [label, value] of fields) {
    const card = node("div", null, "intel-kpi intel-kpi-forecast");
    card.append(node("dt", label), node("dd", value));
    cards.append(card);
  }
  wrap.append(cards);
  const v = forecast.validation;
  if (v) {
    wrap.append(node("p", `Compared with the real Copernicus flood map (${display(v.points)} points; `
      + "this day was part of the model's training data, so it is a sanity check, not a test of accuracy): "
      + `AUC ${display(v.auc)} · flooded points ${percent(v.flooded_mean_prob)} vs dry ${percent(v.dry_mean_prob)} · `
      + `at 50% caught ${percent(v.recall_at_50)} of flooded points, ${percent(v.false_alarm_at_50)} false alarms.`,
      "intel-forecast-check"));
  }
  panel.append(wrap);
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
  cascade, status, legend,
}) {
  let forecastInfo;
  let map;
  const mastLayer = createTowerLayer("intel-masts");
  let masts = [];
  let request = 0;
  let regionData;
  let bounds;

  const mastHeight = ({ properties }) => mastHeights[properties.risk_tier] ?? mastHeights.Low;

  // Custom layers have no rendered features to query. Test the projected tower
  // from its ground anchor to its beacon so the upper mesh stays clickable at high zoom.
  function mastNearPoint(point) {
    let closest;
    let closestDistance = 10;
    for (const mast of masts) {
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

  function updateVisibility() {
    if (!map) return;
    for (const layer of layers) {
      const visible = regionData && (layer.source !== "flood_extent" || observed.checked)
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
    const { region, manifest, collections, forecast, forecastZones } = regionData;
    map.getSource(`intel-${forecastSource}`).setData(forecastZones ?? emptyCollection);
    collections.forEach((collection, i) => {
      const name = layerNames[i];
      if (name === "physical_masts") {
        masts = collection.features.filter(({ geometry }) => geometry?.type === "Point").map((feature, index) => ({
          id: index,
          coordinates: feature.geometry.coordinates,
          properties: feature.properties,
        }));
        mastLayer.setTowers(masts, mastHeight, ({ properties }) => tiers[properties.risk_tier] ?? "#8a94a6");
        return;
      }
      let data = collection;
      if (name === "power_grid_scored") data = powerMarkers(collection);
      if (name === "cell_points") data = hexagonCells(collection);
      map.getSource(`intel-${name}`).setData(data);
    });
    bounds = regionBounds(collections);
    renderKpis(kpiPanel, region, manifest);
    renderForecast(kpiPanel, forecast);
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
    map?.getCanvas().style.setProperty("cursor", "");
    if (map) mastLayer.setTowers(masts, mastHeight);
    updateVisibility();
    kpiPanel.replaceChildren();
    rightPanel.replaceChildren();
    status.textContent = "Loading regional layers…";
    try {
      // The forecast is optional: a region still loads if forecast.py has not run yet.
      const optional = (promise) => promise.catch((error) => (error.status === 404 ? null : Promise.reject(error)));
      const [manifest, forecast, forecastZones, ...collections] = await Promise.all([
        getRegionManifest(region),
        optional(getRegionForecast(region)),
        optional(getRegionLayer(region, forecastSource)),
        ...layerNames.map((layer) => getRegionLayer(region, layer)),
      ]);
      if (currentRequest !== request) return;
      regionData = { region, manifest, collections, forecast, forecastZones };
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
    const legendList = node("ul");
    for (const [tier, color] of Object.entries(tiers)) {
      const item = node("li");
      const dot = node("span", null, "status-dot");
      dot.style.background = color;
      item.append(dot, tier);
      legendList.append(item);
    }
    legend.replaceChildren(node("h4", "Flood Intel risk tiers"), legendList,
      node("p", "Hexagons mark cells. Lattice towers mark physical masts. Height represents risk. "
        + "Flat coloured hexes are the next-day flood forecast.", "map-legend-note"));
    status.textContent = "Loading regions…";
    try {
      const { regions } = await listRegions();
      for (const { id, name } of regions) {
        regionSelect.add(new Option(id === "grecia" ? `Greece · ${name}` : name, id));
      }
      regionSelect.disabled = !regions.length;
      regionSelect.value = regions[0]?.id ?? "";
      if (regionSelect.value) await loadRegion(regionSelect.value);
      else status.textContent = "No regions available.";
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
      renderKpis(kpiPanel, region, regionData.manifest);
      renderForecast(kpiPanel, summary);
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
    runCard.hidden = false;
  }).catch(() => {
    runCard.hidden = true;
  });
  observed.addEventListener("change", updateVisibility);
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
      map.addLayer(mastLayer);
      if (cascade.value) map.setFilter(cascadeId, ["==", ["get", "risk_tier"], cascade.value]);
      if (regionData) {
        drawRegion();
        status.textContent = "";
      }
      map.on("click", cellId, (event) => {
        if (regionData && !mastNearPoint(event.point)) {
          renderDetail(rightPanel, event.features[0].properties);
        }
      });
      map.on("click", (event) => {
        const mast = mastNearPoint(event.point);
        if (mast) {
          renderDetail(rightPanel, mast.properties);
          return;
        }
        if (!regionData || map.queryRenderedFeatures(event.point, { layers: [cellId] }).length) return;
        const [zone] = map.getLayer(forecastId) ? map.queryRenderedFeatures(event.point, { layers: [forecastId] }) : [];
        if (zone) renderForecastDetail(rightPanel, zone.properties, regionData.forecast);
      });
      map.on("mousemove", (event) => {
        const cell = regionData && map.queryRenderedFeatures(event.point, { layers: [cellId] }).length;
        map.getCanvas().style.cursor = mastNearPoint(event.point) || cell ? "pointer" : "";
      });
    },
  };
}
