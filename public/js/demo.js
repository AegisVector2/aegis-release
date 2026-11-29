import { isMockMode } from "./api-client.js";
import { listScenarios, getScenario } from "./services/scenario.js";
import { getInfrastructure } from "./services/infrastructure.js";
import { getHazards } from "./services/hazard.js";
import { getSecurityEvents } from "./services/security.js";
import { getRiskAssessment, getPopulationImpact, compareStrategies } from "./services/recovery.js";

const RISK_COLORS = { high: "#ff5d6c", medium: "#ffb648", low: "#3ddc8d" };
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
  timeline: { plan: null, index: -1, playing: false, timer: null },
};

let map;

function el(id) {
  return document.getElementById(id);
}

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
    stopTimeline();

    setMapState("");
    el("freshness-indicator").textContent = isMockMode()
      ? `Mock data loaded — ${new Date().toLocaleTimeString("en-GB")}`
      : `Live data — ${new Date().toLocaleTimeString("en-GB")}`;

    renderAll();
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

function colorExprFor(view) {
  const map_ = view === "watch" ? RISK_COLORS : view === "trust" ? TRUST_COLORS : RECOVERY_COLORS;
  const prop = view === "watch" ? "riskLevel" : view === "trust" ? "trustStatus" : "recoveryStatus";
  const expr = ["match", ["get", prop]];
  for (const [key, color] of Object.entries(map_)) {
    expr.push(key, color);
  }
  expr.push("#7fd4ff");
  return expr;
}

function assetsToGeoJSON(assets) {
  return {
    type: "FeatureCollection",
    features: assets.map((a) => ({
      type: "Feature",
      geometry: { type: "Point", coordinates: a.coordinates },
      properties: {
        id: a.id,
        name: a.name,
        riskLevel: a.risk.level,
        trustStatus: a.trust.status,
        recoveryStatus: a.recovery.status,
      },
    })),
  };
}

function initMap() {
  if (typeof maplibregl === "undefined") {
    setMapState('<div class="state-message is-error">Map library failed to load.</div>');
    return;
  }

  map = new maplibregl.Map({
    container: "command-map",
    style: "https://tiles.openfreemap.org/styles/liberty",
    center: [27.99, 45.44],
    zoom: 10.5,
  });

  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");

  map.on("load", () => {
    map.addSource("command-assets", { type: "geojson", data: assetsToGeoJSON(state.assets) });
    map.addLayer({
      id: "command-assets-circle",
      type: "circle",
      source: "command-assets",
      paint: {
        "circle-radius": 9,
        "circle-color": colorExprFor(state.view),
        "circle-stroke-width": 2,
        "circle-stroke-color": "rgba(5,7,12,0.85)",
      },
    });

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

    map.on("click", "command-assets-circle", (e) => {
      selectAsset(e.features[0].properties.id);
    });
    map.on("mouseenter", "command-assets-circle", () => (map.getCanvas().style.cursor = "pointer"));
    map.on("mouseleave", "command-assets-circle", () => (map.getCanvas().style.cursor = ""));

    applyViewToMap();
  });

  map.on("error", (e) => console.error("MapLibre error", e?.error));
}

function applyViewToMap() {
  if (!map || !map.getLayer("command-assets-circle")) return;
  map.getSource("command-assets").setData(assetsToGeoJSON(state.assets));
  map.setPaintProperty("command-assets-circle", "circle-color", colorExprFor(state.view));

  const showHazards = state.view === "watch" && el("hazard-toggle")?.checked;
  const visibility = showHazards ? "visible" : "none";
  map.setLayoutProperty("command-hazards-fill", "visibility", visibility);
  map.setLayoutProperty("command-hazards-outline", "visibility", visibility);

  el("layer-toggle-wrap").style.display = state.view === "watch" ? "block" : "none";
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
        <div class="kv-row"><span>Hazard type</span><span>${selected.risk.hazard.replace("-", " ")}</span></div>
        <div class="kv-row"><span>Last data update</span><span>${new Date(selected.trust.lastSeen).toLocaleString("en-GB")}</span></div>
      `
          : "<p style=\"font-size:var(--text-small); color:var(--text-tertiary);\">Select an asset on the map or in the list.</p>"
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
      <span class="badge-simulated"><span class="status-dot"></span>Simulated events</span>
    </div>
    <div class="panel-block glass-panel">
      <h4>Selected asset</h4>
      ${
        selected
          ? `
        <div class="kv-row"><span>${selected.name}</span><span>${selected.trust.status.replace("-", " ")}</span></div>
        <div class="kv-row"><span>Last verified update</span><span>${new Date(selected.trust.lastSeen).toLocaleString("en-GB")}</span></div>
      `
          : "<p style=\"font-size:var(--text-small); color:var(--text-tertiary);\">Select an asset to see its trust status.</p>"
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
    <div class="panel-block glass-panel">
      <h4>Crew allocation</h4>
      <div class="crew-control">
        <input type="range" id="crew-count" min="1" max="5" step="1" value="${state.crewCount}" />
        <strong id="crew-count-label">${state.crewCount}</strong>
      </div>
    </div>
    <div class="panel-block glass-panel">
      <h4>Baseline vs. optimised</h4>
      <div class="strategy-compare">
        <div class="strategy-card">
          <h5>Baseline (1 crew)</h5>
          <div class="big-number">${cmp.baseline.totalRestorationHours}h</div>
          <p style="font-size:var(--text-caption); color:var(--text-tertiary);">${Math.round(cmp.baseline.totalPersonHoursLost).toLocaleString("en-GB")} person-hours lost</p>
        </div>
        <div class="strategy-card">
          <h5>Optimised (${cmp.optimized.crewCount} crew${cmp.optimized.crewCount > 1 ? "s" : ""})</h5>
          <div class="big-number">${cmp.optimized.totalRestorationHours}h</div>
          <p style="font-size:var(--text-caption); color:var(--text-tertiary);">${Math.round(cmp.optimized.totalPersonHoursLost).toLocaleString("en-GB")} person-hours lost</p>
        </div>
      </div>
      <p style="margin-top:var(--space-3); font-size:var(--text-small); color:var(--accent-ice);">
        ${Math.round(cmp.personHoursSaved).toLocaleString("en-GB")} person-hours saved with the optimised plan.
      </p>
    </div>
    <div class="panel-block glass-panel" style="flex:1; min-height:0;">
      <div class="timeline-controls">
        <h4 style="margin:0;">Restoration timeline</h4>
        <button type="button" class="btn btn-secondary" id="timeline-play">${state.timeline.playing ? "Pause" : "Play"}</button>
      </div>
      <ul class="asset-list" id="timeline-list" style="margin-top:var(--space-3);">
        ${cmp.optimized.timeline
          .map(
            (t, i) => `
          <li>
            <button type="button" class="${i === state.timeline.index ? "is-active-step" : ""}" data-timeline-index="${i}">
              <span>${t.assetName} (crew ${t.crew})</span>
              <span>${t.completionHour}h</span>
            </button>
          </li>`
          )
          .join("")}
      </ul>
    </div>
  `;

  el("crew-count").addEventListener("input", (e) => {
    state.crewCount = Number(e.target.value);
    el("crew-count-label").textContent = state.crewCount;
    recomputeRecovery();
    renderRecoverRight();
  });

  el("timeline-play").addEventListener("click", toggleTimeline);

  el("timeline-list")
    .querySelectorAll("[data-timeline-index]")
    .forEach((btn) => {
      btn.addEventListener("click", () => {
        if (state.timeline.playing) {
          clearInterval(state.timeline.timer);
          state.timeline.timer = null;
          state.timeline.playing = false;
        }
        state.timeline.index = Number(btn.dataset.timelineIndex);
        renderRecoverRight();
      });
    });
}

function renderRightPanel() {
  if (state.view === "watch") renderWatchRight();
  else if (state.view === "trust") renderTrustRight();
  else renderRecoverRight();
}

function recomputeRecovery() {
  state._compare = compareStrategies(state.assets, state.crewCount);
}

function renderAll() {
  state._riskAssessment = getRiskAssessment(state.assets);
  state._populationImpact = getPopulationImpact(state.assets);
  state._compare = compareStrategies(state.assets, state.crewCount);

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
  state.view = view;
  document.querySelectorAll(".view-switch button").forEach((btn) => {
    btn.classList.toggle("is-active", btn.dataset.view === view);
  });
  renderLeftPanel();
  applyViewToMap();
  el("command-legend").innerHTML = legendFor(view);
  renderRightPanel();
}

// --- Timeline playback ---

function stopTimeline() {
  state.timeline.playing = false;
  state.timeline.index = -1;
  if (state.timeline.timer) clearInterval(state.timeline.timer);
  state.timeline.timer = null;
}

function toggleTimeline() {
  if (state.timeline.playing) {
    state.timeline.playing = false;
    clearInterval(state.timeline.timer);
    state.timeline.timer = null;
    renderRecoverRight();
    return;
  }

  state.timeline.playing = true;
  const steps = state._compare.optimized.timeline.length;
  state.timeline.timer = setInterval(() => {
    state.timeline.index += 1;
    if (state.timeline.index >= steps) {
      stopTimeline();
    }
    renderRecoverRight();
  }, 900);
  renderRecoverRight();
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
    loadScenario(state.scenarioId);
  });
}

async function main() {
  wireControls();
  const firstScenarioId = await populateScenarioSelect();
  initMap();
  if (firstScenarioId) {
    await loadScenario(firstScenarioId);
  } else {
    setMapError("No scenarios available.");
  }
}

main();
