import { createFloodIntel } from "./flood-intel.js";

const el = (id) => document.getElementById(id);

const floodIntel = createFloodIntel({
  kpiPanel: el("intel-kpis"),
  rightPanel: el("right-panel"),
  regionSelect: el("intel-region"),
  observed: el("intel-observed"),
  forecastToggle: el("intel-forecast"),
  runPreset: el("intel-run-preset"),
  runDate: el("intel-run-date"),
  runButton: el("intel-run"),
  runResult: el("intel-run-result"),
  runCard: el("intel-run-card"),
  cascade: el("intel-cascade-tier"),
  status: el("intel-status"),
  legend: el("command-legend"),
  hazardButtons: document.querySelectorAll("#intel-controls [data-hazard]"),
  floodControls: el("intel-flood-controls"),
  roadsToggle: el("intel-roads"),
  fire: {
    card: el("intel-fire-card"),
    aoiSelect: el("intel-fire-aoi"),
    button: el("intel-fire-run"),
    result: el("intel-fire-result"),
  },
});

class ResetViewControl {
  onAdd() {
    this._container = document.createElement("div");
    this._container.className = "maplibregl-ctrl maplibregl-ctrl-group";
    const button = document.createElement("button");
    button.type = "button";
    button.title = "Reset map view";
    button.setAttribute("aria-label", "Reset map view");
    button.innerHTML =
      '<svg width="17" height="17" viewBox="0 0 20 20" fill="none" aria-hidden="true" style="display:block;margin:auto;"><circle cx="10" cy="10" r="6.5" stroke="currentColor" stroke-width="1.6"/><circle cx="10" cy="10" r="1.6" fill="currentColor"/><path d="M10 1.5v3M10 15.5v3M1.5 10h3M15.5 10h3" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';
    button.addEventListener("click", floodIntel.fitRegion);
    this._container.appendChild(button);
    return this._container;
  }
  onRemove() {
    this._container.remove();
  }
}

function initMap() {
  if (typeof maplibregl === "undefined") {
    el("intel-status").textContent = "Map library failed to load.";
    return;
  }

  const map = new maplibregl.Map({
    container: "command-map",
    style: "https://tiles.openfreemap.org/styles/liberty",
    center: [27.99, 45.44],
    zoom: 10.5,
    pitch: 45,
  });

  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
  map.addControl(new ResetViewControl(), "bottom-right");
  el("reset-btn").addEventListener("click", floodIntel.fitRegion);
  map.once("load", () => floodIntel.attachMap(map));
  map.on("error", (event) => console.error("MapLibre error", event.error));
  floodIntel.enter();
}

initMap();
