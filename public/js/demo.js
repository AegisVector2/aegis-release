// Aegis Command page: creates the map and starts the demo

import { enter, attachMap, fitRegion } from "./flood-intel.js";

// small button on the map that goes back to the whole region
class ResetViewControl {
  onAdd() {
    this.container = document.createElement("div");
    this.container.className = "maplibregl-ctrl maplibregl-ctrl-group";

    const button = document.createElement("button");
    button.type = "button";
    button.title = "Reset map view";
    button.setAttribute("aria-label", "Reset map view");
    button.innerHTML =
      '<svg width="17" height="17" viewBox="0 0 20 20" fill="none" aria-hidden="true" style="display:block;margin:auto;">'
      + '<circle cx="10" cy="10" r="6.5" stroke="currentColor" stroke-width="1.6"/>'
      + '<circle cx="10" cy="10" r="1.6" fill="currentColor"/>'
      + '<path d="M10 1.5v3M10 15.5v3M1.5 10h3M15.5 10h3" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>'
      + '</svg>';
    button.addEventListener("click", fitRegion);

    this.container.appendChild(button);
    return this.container;
  }

  onRemove() {
    this.container.remove();
  }
}

function startMap() {
  if (typeof maplibregl === "undefined") {
    document.getElementById("intel-status").textContent = "Map library failed to load.";
    return;
  }

  const map = new maplibregl.Map({
    container: "command-map",
    style: "https://tiles.openfreemap.org/styles/liberty",
    center: [27.99, 45.44],
    zoom: 10.5,
    pitch: 45
  });

  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
  map.addControl(new ResetViewControl(), "bottom-right");
  document.getElementById("reset-btn").addEventListener("click", fitRegion);

  map.once("load", function () {
    attachMap(map);
  });
  map.on("error", function (event) {
    console.error("MapLibre error", event.error);
  });

  enter();
}

startMap();
