import { isMockMode } from "./api-client.js";
import { listRegions, getRegionManifest, getRegionLayer } from "./services/regions.js";

const tiers = { Low: "#16a34a", Medium: "#eab308", High: "#f97316", Critical: "#dc2626" };
const tierColor = ["match", ["get", "risk_tier"], ...Object.entries(tiers).flat(), "#8a94a6"];
const floodColor = "#0284c7";
const powerColor = ["case", ["==", ["get", "flood_intersects_extent"], true], "#dc2626",
  ["interpolate", ["linear"], ["number", ["get", "power_flood_prob"], 0], 0, "#16a34a", 1, "#dc2626"]];
const layerNames = [
  "predicted_flood_zones", "flood_extent", "telecom_impact_zones", "power_grid_scored",
  "cascade_links", "cell_points", "physical_masts",
];
const cascadeId = "intel-cascade";
const cellId = "intel-cells";
const mastId = "intel-masts";
const point = ["==", ["geometry-type"], "Point"];

const layers = [
  { id: "intel-predicted", source: "predicted_flood_zones", type: "fill", paint: {
    "fill-color": ["match", ["get", "zone_tier"], "Medium", "#f59e0b", "High", "#f97316", "Critical", "#dc2626", "#f59e0b"],
    "fill-opacity": 0.35,
  } },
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
  { id: cellId, source: "cell_points", type: "circle", paint: {
    "circle-color": tierColor,
    "circle-radius": ["interpolate", ["linear"], ["number", ["get", "risk_score"], 0], 0, 4, 100, 11],
    "circle-stroke-width": 1.5,
    "circle-stroke-color": "#111827",
  } },
  { id: mastId, source: "physical_masts", type: "symbol",
    layout: { "icon-image": "intel-diamond", "icon-allow-overlap": true, "icon-ignore-placement": true },
    paint: { "icon-color": tierColor, "icon-halo-color": "#fff", "icon-halo-width": 1.5 } },
];

function addIcon(map, name, diamond) {
  const size = 32;
  const data = new Uint8Array(size * size * 4);
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const dx = Math.abs(x - (size - 1) / 2);
      const dy = Math.abs(y - (size - 1) / 2);
      const distance = diamond ? (dx + dy) / Math.SQRT2 - 6 : Math.max(dx, dy) - 6;
      // Match MapLibre's signed-distance-field cutoff, leaving room for the outline.
      data[(y * size + x) * 4 + 3] = Math.max(0, Math.min(255, 191 - distance * 32));
    }
  }
  map.addImage(name, { width: size, height: size, data }, { sdf: true });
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

export function createFloodIntel({ kpiPanel, rightPanel, regionSelect, observed, cascade, status, legend }) {
  let map;
  let active = false;
  let installed = false;
  let request = 0;
  let regionData;
  let bounds;

  function updateVisibility() {
    if (!installed) return;
    for (const layer of layers) {
      const visible = active && regionData && (layer.source !== "flood_extent" || observed.checked);
      map.setLayoutProperty(layer.id, "visibility", visible ? "visible" : "none");
    }
  }

  function fitRegion() {
    if (bounds && !bounds.isEmpty()) {
      map.fitBounds(bounds, { padding: 56, maxZoom: 14, pitch: 0, bearing: 0, duration: 750 });
    }
  }

  const showPrompt = () => rightPanel.replaceChildren(node("p", "Select a cell or mast on the map to inspect its risk."));

  function drawRegion() {
    if (!map || !regionData) return;
    const { region, manifest, collections } = regionData;
    collections.forEach((collection, i) => {
      const name = layerNames[i];
      const data = name === "power_grid_scored" ? powerMarkers(collection) : collection;
      map.getSource(`intel-${name}`).setData(data);
    });
    bounds = regionBounds(collections);
    renderKpis(kpiPanel, region, manifest);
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
    updateVisibility();
    kpiPanel.replaceChildren();
    rightPanel.replaceChildren();
    status.textContent = "Loading regional layers…";
    try {
      const [manifest, ...collections] = await Promise.all([
        getRegionManifest(region),
        ...layerNames.map((layer) => getRegionLayer(region, layer)),
      ]);
      if (currentRequest !== request) return;
      regionData = { region, manifest, collections };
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
    if (active) return;
    active = true;
    legend.hidden = true;
    kpiPanel.replaceChildren();
    rightPanel.replaceChildren();
    if (isMockMode()) {
      status.textContent = "Switch to API mode to load Flood Intel data.";
      return;
    }

    const legendList = node("ul");
    for (const [tier, color] of Object.entries(tiers)) {
      const item = node("li");
      const dot = node("span", null, "status-dot");
      dot.style.background = color;
      item.append(dot, tier);
      legendList.append(item);
    }
    legend.replaceChildren(node("h4", "Flood Intel risk tiers"), legendList,
      node("p", "Circles are cell centroids. Diamonds are physical masts.", "map-legend-note"));
    legend.hidden = false;

    if (regionSelect.options.length > 1) {
      if (regionSelect.value) await loadRegion(regionSelect.value);
      else status.textContent = "Select a region to load Flood Intel data.";
      return;
    }
    const currentRequest = ++request;
    status.textContent = "Loading regions…";
    try {
      const { regions } = await listRegions();
      if (currentRequest !== request) return;
      for (const { id, name } of regions) {
        regionSelect.add(new Option(id === "grecia" ? `Greece · ${name}` : name, id));
      }
      regionSelect.disabled = !regions.length;
      regionSelect.value = regions[0]?.id ?? "";
      if (regionSelect.value) await loadRegion(regionSelect.value);
      else status.textContent = "No regions available.";
    } catch (error) {
      if (currentRequest !== request) return;
      status.textContent = "Could not load regions. Reopen Flood Intel to retry.";
      console.error(error);
    }
  }

  regionSelect.addEventListener("change", () => {
    if (active && regionSelect.value) loadRegion(regionSelect.value);
  });
  observed.addEventListener("change", updateVisibility);
  cascade.addEventListener("change", () => {
    map?.setFilter(cascadeId, cascade.value ? ["==", ["get", "risk_tier"], cascade.value] : null);
  });

  return {
    enter,
    leave() {
      active = false;
      ++request;
      regionData = undefined;
      bounds = undefined;
      status.textContent = "";
      legend.hidden = false;
      updateVisibility();
    },
    fitRegion,
    attachMap(instance) {
      map = instance;
      addIcon(map, "intel-square", false);
      addIcon(map, "intel-diamond", true);
      for (const name of layerNames) {
        map.addSource(`intel-${name}`, { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      }
      for (const layer of layers) {
        map.addLayer({ ...layer, source: `intel-${layer.source}`, layout: { ...layer.layout, visibility: "none" } });
      }
      installed = true;
      if (cascade.value) map.setFilter(cascadeId, ["==", ["get", "risk_tier"], cascade.value]);
      if (active && regionData) {
        drawRegion();
        status.textContent = "";
      }
      for (const id of [cellId, mastId]) {
        map.on("click", id, (event) => {
          if (!active || !regionData) return;
          if (id === cellId && map.queryRenderedFeatures(event.point, { layers: [mastId] }).length) return;
          renderDetail(rightPanel, event.features?.[0]?.properties ?? {});
        });
        map.on("mouseenter", id, () => {
          if (active) map.getCanvas().style.cursor = "pointer";
        });
        map.on("mouseleave", id, () => {
          if (active) map.getCanvas().style.cursor = "";
        });
      }
    },
  };
}
