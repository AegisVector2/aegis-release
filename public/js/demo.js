import { isMockMode } from "./api-client.js";
import { listScenarios, getScenario } from "./services/scenario.js";
import { getInfrastructure } from "./services/infrastructure.js";
import { getHazards } from "./services/hazard.js";
import { getSecurityEvents } from "./services/security.js";
import {
  getRiskAssessment,
  getPopulationImpact,
  compareStrategies,
  getRecoverStatus,
  getRecoverCompare,
} from "./services/recovery.js";
import { createFloodIntel } from "./flood-intel.js";
import { createTowerLayer } from "./tower-layer.js";

// critical/unknown only ever appear with the real backend (classify_risk in
// services/watch.py) — the mock scenario never produces them.
const RISK_COLORS = { high: "#ff5d6c", medium: "#ffb648", low: "#3ddc8d", critical: "#b0233a", unknown: "#8a94a6" };
const TRUST_COLORS = { verified: "#3ddc8d", "last-trusted": "#ffb648", unverified: "#ff5d6c" };
const RECOVERY_COLORS = { operational: "#3ddc8d", degraded: "#ffb648", offline: "#ff5d6c" };

const state = {
  scenarioId: null,
  scenario: null,
  assets: [],
  hazards: null,
  securityEvents: [],
  view: "watch",
  selectedAssetId: null,
  crewCount: 3,
};

let map;
let towerLayer;
let scenarioCamera;

function el(id) {
  return document.getElementById(id);
}

const floodIntel = createFloodIntel({
  kpiPanel: el("intel-kpis"),
  rightPanel: el("right-panel"),
  regionSelect: el("intel-region"),
  observed: el("intel-observed"),
  cascade: el("intel-cascade-tier"),
  status: el("intel-status"),
  legend: el("command-legend"),
});

function setMapState(html) {
  el("map-state").innerHTML = html;
}

function setMapError(message) {
  const container = el("map-state");
  container.innerHTML = "";
  const div = document.createElement("div");
  div.className = "state-message is-error";
  div.textContent = message; // textContent, not innerHTML — message may echo fetch/URL text
  container.appendChild(div);
}

function setViewSwitchEnabled(enabled) {
  document.querySelectorAll(".view-switch button").forEach((btn) => {
    btn.disabled = !enabled;
  });
}

// --- Data loading ---

async function loadScenario(scenarioId) {
  setViewSwitchEnabled(false);
  setMapState(
    '<div class="state-message"><div class="spinner" aria-hidden="true"></div><span>Loading scenario…</span></div>'
  );
  el("freshness-indicator").textContent = "Loading…";

  try {
    const [scenario, assets, hazards, securityEvents] = await Promise.all([
      getScenario(scenarioId),
      getInfrastructure(scenarioId),
      getHazards(scenarioId),
      getSecurityEvents(scenarioId),
    ]);

    state.scenarioId = scenarioId;
    state.scenario = scenario;
    state.assets = assets;
    state.hazards = hazards;
    state.securityEvents = securityEvents;
    state.selectedAssetId = null;

    setMapState("");
    el("freshness-indicator").textContent = isMockMode()
      ? `Mock data loaded — ${new Date().toLocaleTimeString("en-GB")}`
      : `Live data — ${new Date().toLocaleTimeString("en-GB")}`;

    await renderAll();
    setViewSwitchEnabled(true);
  } catch (err) {
    console.error(err);
    setMapError(`Could not load scenario data: ${err.message}`);
    el("freshness-indicator").textContent = "Backend unavailable";
  }
}

async function populateScenarioSelect() {
  const select = el("scenario-select");
  try {
    const scenarios = await listScenarios();
    select.innerHTML = scenarios.map((s) => `<option value="${s.id}">${s.name}</option>`).join("");
    select.disabled = scenarios.length <= 1;
    return scenarios[0]?.id ?? null;
  } catch (err) {
    select.innerHTML = '<option value="">Unavailable</option>';
    select.disabled = true;
    return null;
  }
}

// --- Map ---

// Stylised 3D radio-tower markers — height encodes severity. These are
// illustrative (not real tower heights); the map legend says so.
const ASSET_TOWER_HEIGHTS = { high: 130, medium: 80, low: 45, critical: 160, unknown: 60, offline: 130, degraded: 80, operational: 45, unverified: 130, "last-trusted": 80, verified: 45 };
const TOWER_HIT_RADIUS_PX = 26;

function levelFor(view, asset) {
  return view === "watch" ? asset.risk.level : view === "trust" ? asset.trust.status : asset.recovery.status;
}

function towerHeightFor(asset) {
  return ASSET_TOWER_HEIGHTS[levelFor(state.view, asset)] ?? 40;
}

function towerColorFor(asset) {
  const colors = state.view === "watch" ? RISK_COLORS : state.view === "trust" ? TRUST_COLORS : RECOVERY_COLORS;
  return colors[levelFor(state.view, asset)] ?? "#7fd4ff";
}

// The towers themselves are thin lattice structures — easy to miss from
// directly above, especially at this zoom. A bigger flat status-coloured
// ring at ground level makes every asset spottable from a top-down view
// regardless of how small the 3D model reads.
function assetMarkersToGeoJSON(assets) {
  return {
    type: "FeatureCollection",
    features: assets.map((a) => ({
      type: "Feature",
      geometry: { type: "Point", coordinates: a.coordinates },
      properties: { id: a.id, color: towerColorFor(a) },
    })),
  };
}

// Custom WebGL layers (the tower models) don't participate in MapLibre's
// layer-scoped click/hover events — hit-test in screen space against each
// asset's projected position instead.
function assetNearPoint(point) {
  let closest = null;
  let closestDist = TOWER_HIT_RADIUS_PX;
  for (const asset of state.assets) {
    const projected = map.project(asset.coordinates);
    const dist = Math.hypot(projected.x - point.x, projected.y - point.y);
    if (dist < closestDist) {
      closestDist = dist;
      closest = asset;
    }
  }
  return closest;
}

const MAP_DEFAULT_VIEW = { center: [27.99, 45.44], zoom: 10.5, pitch: 45, bearing: 0 };

class ResetViewControl {
  onAdd(mapInstance) {
    this._map = mapInstance;
    this._container = document.createElement("div");
    this._container.className = "maplibregl-ctrl maplibregl-ctrl-group";
    const button = document.createElement("button");
    button.type = "button";
    button.title = "Reset map view";
    button.setAttribute("aria-label", "Reset map view");
    button.innerHTML =
      '<svg width="17" height="17" viewBox="0 0 20 20" fill="none" aria-hidden="true" style="display:block;margin:auto;"><circle cx="10" cy="10" r="6.5" stroke="currentColor" stroke-width="1.6"/><circle cx="10" cy="10" r="1.6" fill="currentColor"/><path d="M10 1.5v3M10 15.5v3M1.5 10h3M15.5 10h3" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';
    button.addEventListener("click", () => {
      if (state.view === "intel") floodIntel.fitRegion();
      else this._map.easeTo({ ...MAP_DEFAULT_VIEW, duration: 600 });
    });
    this._container.appendChild(button);
    return this._container;
  }
  onRemove() {
    this._container.remove();
    this._map = undefined;
  }
}

function initMap() {
  if (typeof maplibregl === "undefined") {
    setMapState('<div class="state-message is-error">Map library failed to load.</div>');
    return;
  }

  map = new maplibregl.Map({
    container: "command-map",
    style: "https://tiles.openfreemap.org/styles/liberty",
    ...MAP_DEFAULT_VIEW,
  });

  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
  map.addControl(new ResetViewControl(), "bottom-right");
  if (typeof maplibregl.GlobeControl === "function") {
    map.addControl(new maplibregl.GlobeControl(), "bottom-right");
  }

  map.on("style.load", () => {
    // 3D globe projection (MapLibre >= 4.0) — fades to standard flat Mercator
    // automatically as the user zooms in past city level, so the working
    // Galați view stays exactly as readable as before.
    map.setProjection({ type: "globe" });
  });

  map.on("load", () => {
    map.addSource("command-assets-markers", { type: "geojson", data: assetMarkersToGeoJSON(state.assets) });
    map.addLayer({
      id: "command-assets-markers",
      type: "circle",
      source: "command-assets-markers",
      paint: {
        "circle-radius": 22,
        "circle-color": ["get", "color"],
        "circle-opacity": 0.22,
        "circle-stroke-width": 4,
        "circle-stroke-color": ["get", "color"],
        "circle-stroke-opacity": 0.95,
      },
    });

    towerLayer = createTowerLayer("command-assets-towers");
    map.addLayer(towerLayer);
    towerLayer.setTowers(state.assets, towerHeightFor, towerColorFor);

    map.addSource("command-hazards", { type: "geojson", data: state.hazards ?? { type: "FeatureCollection", features: [] } });
    map.addLayer({
      id: "command-hazards-fill",
      type: "fill",
      source: "command-hazards",
      paint: {
        "fill-color": ["match", ["get", "riskLevel"], "high", "#ff5d6c", "medium", "#ffb648", "#7fd4ff"],
        "fill-opacity": 0.18,
      },
    });
    map.addLayer({
      id: "command-hazards-outline",
      type: "line",
      source: "command-hazards",
      paint: { "line-color": ["match", ["get", "riskLevel"], "high", "#ff5d6c", "medium", "#ffb648", "#7fd4ff"], "line-width": 1.5 },
    });

    // The tower layer is a custom WebGL layer — MapLibre's layer-scoped
    // click/mouseenter/mouseleave events don't fire for it, so hit-test in
    // screen space against each asset's projected position instead.
    map.on("click", (e) => {
      if (state.view === "intel") return;
      const asset = assetNearPoint(e.point);
      if (asset) selectAsset(asset.id);
    });
    map.on("mousemove", (e) => {
      if (state.view === "intel") return;
      map.getCanvas().style.cursor = assetNearPoint(e.point) ? "pointer" : "";
    });

    applyViewToMap();
    floodIntel.attachMap(map);
  });

  map.on("error", (e) => console.error("MapLibre error", e?.error));
}

function applyViewToMap() {
  el("layer-toggle-wrap").style.display = state.view === "watch" ? "block" : "none";
  if (!map || !towerLayer) return;
  const showScenario = state.view !== "intel";
  const scenarioVisibility = showScenario ? "visible" : "none";
  map.setLayoutProperty("command-assets-towers", "visibility", scenarioVisibility);
  map.setLayoutProperty("command-assets-markers", "visibility", scenarioVisibility);
  if (showScenario) {
    towerLayer.setTowers(state.assets, towerHeightFor, towerColorFor);
    map.getSource("command-assets-markers").setData(assetMarkersToGeoJSON(state.assets));
  }

  const showHazards = state.view === "watch" && el("hazard-toggle")?.checked;
  const visibility = showHazards ? "visible" : "none";
  map.setLayoutProperty("command-hazards-fill", "visibility", visibility);
  map.setLayoutProperty("command-hazards-outline", "visibility", visibility);
}

// --- Rendering ---

function legendFor(view) {
  const map_ = view === "watch" ? RISK_COLORS : view === "trust" ? TRUST_COLORS : RECOVERY_COLORS;
  const title = view === "watch" ? "Infrastructure exposure" : view === "trust" ? "Telemetry integrity" : "Recovery status";
  return `
    <h4>${title}</h4>
    <ul>
      ${Object.entries(map_)
        .map(([key, color]) => `<li><span class="status-dot" style="background:${color}"></span>${key.replace("-", " ")}</li>`)
        .join("")}
    </ul>
    <p class="map-legend-note">Tower height is illustrative — it encodes severity, not real mast height.</p>
  `;
}

function renderLeftPanel() {
  const getStatus = (a) => (state.view === "watch" ? a.risk.level : state.view === "trust" ? a.trust.status : a.recovery.status);
  const colors = state.view === "watch" ? RISK_COLORS : state.view === "trust" ? TRUST_COLORS : RECOVERY_COLORS;

  el("left-panel").innerHTML = `
    <div class="panel-block glass-panel">
      <h3>${state.scenario?.name ?? "Scenario"}</h3>
      <p class="section-sub" style="font-size:var(--text-small);">${state.scenario?.summary ?? ""}</p>
      <span class="badge-simulated"><span class="status-dot"></span>Simulated scenario</span>
    </div>
    <div class="panel-block glass-panel" style="flex:1; min-height:0; overflow-y:auto;">
      <h4>Infrastructure assets</h4>
      <ul class="asset-list">
        ${state.assets
          .map(
            (a) => `
          <li>
            <button type="button" data-asset-id="${a.id}" class="${a.id === state.selectedAssetId ? "is-selected" : ""}">
              <span>${a.name}</span>
              <span class="status-dot" style="background:${colors[getStatus(a)] ?? "#7fd4ff"}"></span>
            </button>
          </li>`
          )
          .join("")}
      </ul>
    </div>
  `;

  el("left-panel")
    .querySelectorAll("[data-asset-id]")
    .forEach((btn) => btn.addEventListener("click", () => selectAsset(btn.dataset.assetId)));
}

function renderWatchRight() {
  const risk = state._riskAssessment;
  const selected = state.assets.find((a) => a.id === state.selectedAssetId);

  el("right-panel").innerHTML = `
    <div class="panel-block glass-panel">
      <h3>Risk assessment</h3>
      <div class="kv-row"><span>High exposure</span><span>${risk.byLevel.high ?? 0}</span></div>
      <div class="kv-row"><span>Medium exposure</span><span>${risk.byLevel.medium ?? 0}</span></div>
      <div class="kv-row"><span>Low exposure</span><span>${risk.byLevel.low ?? 0}</span></div>
      ${risk.byLevel.critical ? `<div class="kv-row"><span>Critical exposure</span><span>${risk.byLevel.critical}</span></div>` : ""}
      ${risk.byLevel.unknown ? `<div class="kv-row"><span>Unknown exposure</span><span>${risk.byLevel.unknown}</span></div>` : ""}
    </div>
    <div class="panel-block glass-panel">
      <h4>Preventive inspection recommendations</h4>
      ${risk.highRisk.map((r) => `<div class="kv-row"><span>${r.name}</span></div><p style="font-size:var(--text-caption); color:var(--text-tertiary); margin:0 0 var(--space-2);">${r.recommendation}</p>`).join("") || "<p>No high-risk assets.</p>"}
    </div>
    <div class="panel-block glass-panel">
      <h4>Selected asset</h4>
      ${
        selected
          ? `
        <div class="kv-row"><span>${selected.name}</span><span>${selected.risk.level}</span></div>
        <div class="kv-row"><span>Hazard type</span><span>${selected.risk.hazard ? selected.risk.hazard.replace("-", " ") : "none detected"}</span></div>
        <div class="kv-row"><span>Last data update</span><span>${selected.trust.lastSeen ? new Date(selected.trust.lastSeen).toLocaleString("en-GB") : "No verified telemetry yet"}</span></div>
      `
          : "<p style=\"font-size:var(--text-small); color:var(--text-secondary);\">Select an asset on the map or in the list.</p>"
      }
    </div>
  `;
}

function renderTrustRight() {
  const accepted = state.securityEvents.filter((e) => e.result === "accepted").length;
  const rejected = state.securityEvents.filter((e) => e.result === "rejected").length;
  const selected = state.assets.find((a) => a.id === state.selectedAssetId);

  el("right-panel").innerHTML = `
    <div class="panel-block glass-panel">
      <h3>Telemetry integrity</h3>
      <div class="kv-row"><span>Accepted updates</span><span>${accepted}</span></div>
      <div class="kv-row"><span>Rejected updates</span><span>${rejected}</span></div>
      <span class="badge-simulated"><span class="status-dot"></span>${isMockMode() ? "Simulated events" : state.securityEvents.length ? "Live verification log" : "Live verification log (no events yet)"}</span>
    </div>
    <div class="panel-block glass-panel">
      <h4>Selected asset</h4>
      ${
        selected
          ? `
        <div class="kv-row"><span>${selected.name}</span><span>${selected.trust.status.replace("-", " ")}</span></div>
        <div class="kv-row"><span>Last verified update</span><span>${selected.trust.lastSeen ? new Date(selected.trust.lastSeen).toLocaleString("en-GB") : "No verified telemetry yet"}</span></div>
      `
          : "<p style=\"font-size:var(--text-small); color:var(--text-secondary);\">Select an asset to see its trust status.</p>"
      }
    </div>
    <div class="panel-block glass-panel" style="flex:1; min-height:0;">
      <h4>Verification log</h4>
      <ul class="event-log">
        ${state.securityEvents
          .slice()
          .reverse()
          .map(
            (e) => `
          <li>
            <div class="event-head">
              <span>${e.assetName}</span>
              <span class="status-dot status-${e.result === "accepted" ? "green" : "red"}"></span>
            </div>
            <span>${e.eventType.replace(/-/g, " ")} — ${e.detail}</span>
            <span style="color:var(--text-tertiary);">${new Date(e.timestamp).toLocaleString("en-GB")}</span>
          </li>`
          )
          .join("")}
      </ul>
    </div>
  `;
}

function renderRecoverRight() {
  const cmp = state._compare;

  el("right-panel").innerHTML = `
    <div class="panel-block glass-panel">
      <h3>Population impact</h3>
      <div class="kv-row"><span>Total affected</span><span>${state._populationImpact.total.toLocaleString("en-GB")}</span></div>
    </div>
    ${
      isMockMode()
        ? `
    <div class="panel-block glass-panel">
      <h4>Crew allocation</h4>
      <div class="crew-control">
        <input type="range" id="crew-count" min="1" max="5" step="1" value="${state.crewCount}" style="--fill:${((state.crewCount - 1) / 4) * 100}%" />
        <strong id="crew-count-label">${state.crewCount}</strong>
      </div>
    </div>`
        : `
    <div class="panel-block glass-panel">
      <h4>Crew allocation</h4>
      <p style="font-size:var(--text-small); color:var(--text-secondary);">Single-crew simulation (API mode) — the backend's recovery engine doesn't take a crew count yet.</p>
    </div>`
    }
    <div class="panel-block glass-panel">
      <h4>Baseline vs. optimised</h4>
      <div class="strategy-compare">
        <div class="strategy-card">
          <h5>Baseline (1 crew)</h5>
          <div class="big-number">${cmp.baseline.totalRestorationHours}h</div>
          <p style="font-size:var(--text-caption); color:var(--text-tertiary);">${Math.round(cmp.baseline.totalPersonHoursLost).toLocaleString("en-GB")} person-hours lost</p>
        </div>
        <div class="strategy-card">
          <h5 id="optimized-label">Optimised (${cmp.optimized.crewCount} crew${cmp.optimized.crewCount > 1 ? "s" : ""})</h5>
          <div class="big-number" id="optimized-hours">${cmp.optimized.totalRestorationHours}h</div>
          <p style="font-size:var(--text-caption); color:var(--text-tertiary);" id="optimized-hours-lost">${Math.round(cmp.optimized.totalPersonHoursLost).toLocaleString("en-GB")} person-hours lost</p>
        </div>
      </div>
      <p style="margin-top:var(--space-3); font-size:var(--text-small); color:var(--accent-ice);" id="hours-saved">
        ${Math.round(cmp.personHoursSaved).toLocaleString("en-GB")} person-hours saved with the optimised plan.
      </p>
    </div>
  `;

  // Update numbers in place on "input" rather than re-rendering the whole
  // panel — replacing the <input> node mid-drag breaks native slider
  // dragging (the browser loses its pointer-capture on the old node).
  // Mock mode only — API mode has no crew slider (see above).
  el("crew-count")?.addEventListener("input", (e) => {
    state.crewCount = Number(e.target.value);
    el("crew-count-label").textContent = state.crewCount;
    e.target.style.setProperty("--fill", `${((state.crewCount - 1) / 4) * 100}%`);
    recomputeRecovery();
    updateRecoverNumbers();
  });
}

function updateRecoverNumbers() {
  const cmp = state._compare;
  el("optimized-label").textContent = `Optimised (${cmp.optimized.crewCount} crew${cmp.optimized.crewCount > 1 ? "s" : ""})`;
  el("optimized-hours").textContent = `${cmp.optimized.totalRestorationHours}h`;
  el("optimized-hours-lost").textContent = `${Math.round(cmp.optimized.totalPersonHoursLost).toLocaleString("en-GB")} person-hours lost`;
  el("hours-saved").textContent = `${Math.round(cmp.personHoursSaved).toLocaleString("en-GB")} person-hours saved with the optimised plan.`;
}

function renderRightPanel() {
  if (state.view === "watch") renderWatchRight();
  else if (state.view === "trust") renderTrustRight();
  else renderRecoverRight();
}

// Mock mode only — recomputes the local illustrative simulation when the
// crew slider moves. API mode has no slider (see renderRecoverRight), so
// this is never called there.
function recomputeRecovery() {
  state._compare = compareStrategies(state.assets, state.crewCount);
}

// Populates state._compare / state._populationImpact in the shape
// renderRecoverRight()/updateRecoverNumbers() already expect, whichever
// mode supplied the numbers.
async function loadRecoverData() {
  if (isMockMode()) {
    state._populationImpact = getPopulationImpact(state.assets);
    state._compare = compareStrategies(state.assets, state.crewCount);
    return;
  }

  // Per the backend team: Recover must use their calculated results, not
  // the local JS simulation — it accounts for antenna coverage overlap and
  // avoids double-counting population across zones shared by multiple
  // towers, which the mock-mode model above doesn't attempt.
  const [status, compare] = await Promise.all([getRecoverStatus(), getRecoverCompare()]);
  state._populationImpact = { total: status.disconnected_population };
  state._compare = {
    baseline: {
      totalRestorationHours: compare.conventional.total_repair_time,
      totalPersonHoursLost: compare.conventional.person_hours_lost,
    },
    optimized: {
      crewCount: 1,
      totalRestorationHours: compare.optimized.total_repair_time,
      totalPersonHoursLost: compare.optimized.person_hours_lost,
    },
    personHoursSaved: compare.person_hours_saved,
  };
}

async function renderAll() {
  state._riskAssessment = getRiskAssessment(state.assets);
  await loadRecoverData();

  renderLeftPanel();
  applyViewToMap();
  el("command-legend").innerHTML = legendFor(state.view);
  renderRightPanel();
}

function selectAsset(id) {
  state.selectedAssetId = id;
  renderLeftPanel();
  renderRightPanel();
}

function setView(view) {
  const wasIntel = state.view === "intel";
  const isIntel = view === "intel";
  if (wasIntel && isIntel) return;
  state.view = view;
  document.querySelectorAll(".view-switch button").forEach((btn) => {
    btn.classList.toggle("is-active", btn.dataset.view === view);
  });
  el("scenario-select").hidden = isIntel;
  el("intel-region").hidden = !isIntel || isMockMode();
  el("intel-controls").hidden = !isIntel || isMockMode();
  el("intel-status").hidden = !isIntel;
  el("intel-kpis").hidden = !isIntel;
  el("left-panel").hidden = isIntel;
  el("command-main").classList.toggle("is-intel", isIntel);
  if (wasIntel || isIntel) map?.resize();
  el("map-state").hidden = isIntel;
  if (isIntel) {
    if (map) {
      scenarioCamera = {
        center: map.getCenter(), zoom: map.getZoom(), bearing: map.getBearing(), pitch: map.getPitch(),
      };
      map.getCanvas().style.cursor = "";
    }
    applyViewToMap();
    floodIntel.enter();
    return;
  }
  if (wasIntel) {
    floodIntel.leave();
    if (scenarioCamera) map.jumpTo(scenarioCamera);
  }
  renderLeftPanel();
  applyViewToMap();
  el("command-legend").innerHTML = legendFor(view);
  renderRightPanel();
}

// --- Wiring ---

function wireControls() {
  document.querySelectorAll(".view-switch button").forEach((btn) => {
    btn.addEventListener("click", () => setView(btn.dataset.view));
  });

  el("hazard-toggle").addEventListener("change", applyViewToMap);

  el("scenario-select").addEventListener("change", (e) => loadScenario(e.target.value));

  el("reset-btn").addEventListener("click", () => {
    state.crewCount = 3;
    el("hazard-toggle").checked = true;
    setView("watch");
    if (state.scenarioId) loadScenario(state.scenarioId);
  });
}

async function main() {
  if (!isMockMode()) {
    el("mode-badge").innerHTML = '<span class="status-dot"></span>API mode (live backend)';
  }
  wireControls();
  const firstScenarioId = await populateScenarioSelect();
  initMap();
  if (firstScenarioId) {
    await loadScenario(firstScenarioId);
  } else {
    setMapError("No scenarios available.");
  }
  document.querySelector('[data-view="intel"]').disabled = false;
}

main();
