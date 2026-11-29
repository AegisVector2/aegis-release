(() => {
  const frame = document.getElementById("map-preview-frame");
  if (!frame) return;

  const MODES = {
    predict: {
      label: "Predict",
      legendTitle: "Infrastructure exposure",
      legend: [
        { color: "#ff5d6c", label: "High exposure" },
        { color: "#ffb648", label: "Medium exposure" },
        { color: "#3ddc8d", label: "Low exposure" },
      ],
      colorExpr: [
        "match",
        ["get", "riskLevel"],
        "high",
        "#ff5d6c",
        "medium",
        "#ffb648",
        "low",
        "#3ddc8d",
        "#7fd4ff",
      ],
      describe: (p) =>
        `Risk: <strong>${p.riskLevel}</strong> · Hazard: ${p.hazard.replace(
          "-",
          " "
        )}`,
    },
    protect: {
      label: "Protect",
      legendTitle: "Telemetry integrity",
      legend: [
        { color: "#3ddc8d", label: "Verified" },
        { color: "#ffb648", label: "Last trusted state" },
        { color: "#ff5d6c", label: "Unverified" },
      ],
      colorExpr: [
        "match",
        ["get", "protectStatus"],
        "verified",
        "#3ddc8d",
        "last-trusted",
        "#ffb648",
        "unverified",
        "#ff5d6c",
        "#7fd4ff",
      ],
      describe: (p) =>
        `Status: <strong>${p.protectStatus.replace(
          "-",
          " "
        )}</strong> · Last seen ${new Date(p.protectLastSeen).toLocaleString(
          "en-GB",
          { dateStyle: "medium", timeStyle: "short" }
        )}`,
    },
    reconnect: {
      label: "Reconnect",
      legendTitle: "Recovery status",
      legend: [
        { color: "#ff5d6c", label: "Offline" },
        { color: "#ffb648", label: "Degraded" },
        { color: "#3ddc8d", label: "Operational" },
      ],
      colorExpr: [
        "match",
        ["get", "reconnectStatus"],
        "offline",
        "#ff5d6c",
        "degraded",
        "#ffb648",
        "operational",
        "#3ddc8d",
        "#7fd4ff",
      ],
      describe: (p) =>
        `Status: <strong>${p.reconnectStatus}</strong> · Priority ${p.reconnectPriority} · ~${p.reconnectPopulationImpact.toLocaleString(
          "en-GB"
        )} people affected`,
    },
  };

  let currentMode = "predict";
  let map;
  let geojson;

  function flattenProps(fc) {
    fc.features.forEach((f) => {
      const { predict, protect, reconnect, ...rest } = f.properties;
      f.properties = {
        ...rest,
        riskLevel: predict.riskLevel,
        hazard: predict.hazard,
        protectStatus: protect.status,
        protectLastSeen: protect.lastSeen,
        reconnectStatus: reconnect.status,
        reconnectPriority: reconnect.priority,
        reconnectPopulationImpact: reconnect.populationImpact,
      };
    });
    return fc;
  }

  function renderLegend() {
    const legendEl = frame.querySelector(".map-legend");
    const mode = MODES[currentMode];
    legendEl.innerHTML = `
      <h4>${mode.legendTitle}</h4>
      <ul>
        ${mode.legend
          .map(
            (item) =>
              `<li><span class="status-dot" style="background:${item.color}"></span>${item.label}</li>`
          )
          .join("")}
      </ul>
    `;
  }

  function renderInfoPanel(props) {
    const infoEl = frame.querySelector(".map-info-panel");
    if (!props) {
      infoEl.innerHTML = `
        <h4>Select an asset</h4>
        <p>Click any marker to see its ${MODES[currentMode].label.toLowerCase()} details.</p>
      `;
      return;
    }
    const mode = MODES[currentMode];
    infoEl.innerHTML = `
      <h4>${props.name}</h4>
      <p>${mode.describe(props)}</p>
    `;
  }

  function setMode(nextMode) {
    currentMode = nextMode;
    frame.querySelectorAll(".map-mode-switch button").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.mode === nextMode);
    });
    if (map && map.getLayer("assets-circle")) {
      map.setPaintProperty(
        "assets-circle",
        "circle-color",
        MODES[nextMode].colorExpr
      );
    }
    renderLegend();
    renderInfoPanel(null);
  }

  async function loadData() {
    const res = await fetch("/data/mocks/map-preview.geojson");
    if (!res.ok) throw new Error("mock data request failed");
    const fc = await res.json();
    return flattenProps(fc);
  }

  function showState(html) {
    const stateEl = frame.querySelector(".map-state");
    if (stateEl) stateEl.innerHTML = html;
  }

  async function init() {
    showState(
      '<div class="state-message"><div class="spinner" aria-hidden="true"></div><span>Loading geospatial preview…</span></div>'
    );

    if (typeof maplibregl === "undefined") {
      showState(
        '<div class="state-message is-error">Map library failed to load. Check your connection and reload.</div>'
      );
      return;
    }

    try {
      geojson = await loadData();
    } catch (err) {
      showState(
        '<div class="state-message is-error">Could not load the preview dataset.</div>'
      );
      return;
    }

    showState("");

    map = new maplibregl.Map({
      container: frame.querySelector(".map-canvas"),
      style: "https://tiles.openfreemap.org/styles/liberty",
      center: [27.99, 45.44],
      zoom: 10.5,
      attributionControl: true,
    });

    map.scrollZoom.disable();
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");

    map.on("load", () => {
      map.addSource("assets", { type: "geojson", data: geojson });

      map.addLayer({
        id: "assets-circle",
        type: "circle",
        source: "assets",
        paint: {
          "circle-radius": 8,
          "circle-color": MODES[currentMode].colorExpr,
          "circle-stroke-width": 2,
          "circle-stroke-color": "rgba(5,7,12,0.85)",
        },
      });

      map.on("click", "assets-circle", (e) => {
        renderInfoPanel(e.features[0].properties);
      });

      map.on("mouseenter", "assets-circle", () => {
        map.getCanvas().style.cursor = "pointer";
      });
      map.on("mouseleave", "assets-circle", () => {
        map.getCanvas().style.cursor = "";
      });

      renderLegend();
      renderInfoPanel(null);
    });

    map.on("error", (e) => {
      console.error("MapLibre error", e?.error);
    });
  }

  frame.querySelectorAll(".map-mode-switch button").forEach((btn) => {
    btn.addEventListener("click", () => setMode(btn.dataset.mode));
  });

  // Lazy-init: the hero above this section runs its own MapLibre/WebGL
  // globe on page load, and loading a second map+WebGL context at the same
  // time is wasteful (and, on constrained GPUs, can starve/lose one of the
  // contexts). Only start this one once it's actually about to be seen.
  const observer = new IntersectionObserver(
    (entries) => {
      if (entries.some((e) => e.isIntersecting)) {
        observer.disconnect();
        init();
      }
    },
    { rootMargin: "200px" }
  );
  observer.observe(frame);
})();
