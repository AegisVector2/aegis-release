// Wildfire layer for Flood Intel: severity zones + perimeter predicted by the
// Sen2Fire boundary U-Net on a real Sentinel-2 pass, the per-asset fire
// exposure, and a card that runs the model on the backend.
import {
  getFireInfo, getRegionFire, getRegionFireExposure, getRegionLayer, runRegionFire, getRegionFireRun,
} from "./services/regions.js";

export const fireColors = { Low: "#fbbf24", Moderate: "#f97316", Extreme: "#b91c1c" };
const zonesSource = "fire_zones";
const perimeterSource = "fire_perimeter";
export const fireZonesId = "intel-fire-zones";
const emptyCollection = { type: "FeatureCollection", features: [] };

const layers = [
  // Nested polygons (Low contains Moderate contains Extreme), drawn weakest first,
  // so overlapping fills build up toward the core of each fire.
  { id: fireZonesId, source: zonesSource, type: "fill", paint: {
    "fill-color": ["match", ["get", "severity"], ...Object.entries(fireColors).flat(), fireColors.Low],
    "fill-opacity": ["match", ["get", "severity"], "Low", 0.18, "Moderate", 0.28, 0.42],
  } },
  { id: "intel-fire-perimeter", source: perimeterSource, type: "line", paint: {
    "line-color": "#7f1d1d", "line-width": ["interpolate", ["linear"], ["zoom"], 8, 0.6, 13, 1.8],
  } },
];

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text != null) element.textContent = text;
  if (className) element.className = className;
  return element;
}

const numberFormat = new Intl.NumberFormat("en", { maximumFractionDigits: 1 });
const display = (value) => typeof value === "number" ? numberFormat.format(value) : value ?? "—";
const percent = (value) => value == null ? "—" : `${display(value * 100)}%`;
const imageryDate = (summary) => summary?.imagery_datetime?.slice(0, 10) ?? "—";
const optional = (promise) => promise.catch((error) => (error.status === 404 ? null : Promise.reject(error)));

// Adds wildfire fields to asset properties (masts/cells by site_id, power lines by id).
export function withFireExposure(collection, scores, key = "site_id") {
  if (!scores) return collection;
  return {
    ...collection,
    features: collection.features.map((feature) => {
      const score = scores[feature.properties?.[key]];
      return score ? { ...feature, properties: { ...feature.properties, ...score } } : feature;
    }),
  };
}

export function fireDetailRows(properties) {
  if (properties.direct_fire_prob == null) return [];
  return [
    ["Direct Wildfire", `${percent(properties.direct_fire_prob)} · ${properties.fire_severity_class ?? "—"}`],
    ["Flood + Fire (Noisy-OR)", percent(properties.p_direct_combined)],
  ];
}

export function createFireIntel({ kpiPanel, rightPanel, card, aoiSelect, button, result }) {
  let map;
  let active = false; // only drawn while the Wildfire hazard layer is selected
  let info;
  let region;
  let data; // { summary, exposure, zones, perimeter }
  let polling;

  function updateVisibility() {
    if (!map) return;
    const visible = Boolean(data?.summary) && active;
    for (const layer of layers) map.setLayoutProperty(layer.id, "visibility", visible ? "visible" : "none");
  }

  function setData() {
    if (!map) return;
    map.getSource(`intel-${zonesSource}`).setData(data?.zones ?? emptyCollection);
    map.getSource(`intel-${perimeterSource}`).setData(data?.perimeter ?? emptyCollection);
    updateVisibility();
  }

  function renderKpis() {
    kpiPanel.querySelector(".intel-fire-block")?.remove();
    if (!active) return;
    const s = data?.summary;
    if (!s) {
      kpiPanel.append(node("p", info?.regions?.[region]
        ? "No wildfire prediction for this region yet. Run the wildfire model."
        : "No wildfire model for this region.", "intel-forecast-check intel-fire-block"));
      return;
    }
    const sev = s.severity_area_km2 ?? {};
    const ex = s.exposure ?? {};
    const fields = [
      ["Predicted fire area (p ≥ 0.6)", `${display(s.fire_area_km2)} km²`],
      ["Extreme severity", `${display(sev.Extreme)} km²`],
      ["Masts / cells inside fire", `${display(ex.masts_fire_cut)} / ${display(ex.cells_fire_cut)}`],
      ["Power lines / substations in fire", `${display(ex.power_lines_fire_cut)} of ${display(ex.power_lines_scored)}`],
      ["Peak fire probability", percent(s.max_fire_prob)],
    ];
    const wrap = node("div", null, "intel-forecast-block intel-fire-block");
    wrap.append(node("h4", `Wildfire · Sentinel-2 pass ${imageryDate(s)} · ${s.aoi_name}`, "intel-forecast-title"));
    const cards = node("dl", null, "intel-kpi-grid");
    for (const [label, value] of fields) {
      const item = node("div", null, "intel-kpi intel-kpi-fire");
      item.append(node("dt", label), node("dd", value));
      cards.append(item);
    }
    wrap.append(cards, node("p", `${s.model}. Inputs: ${s.inputs}. Fire share of the scene: ${percent(s.fire_share)}.`,
      "intel-forecast-check"));
    kpiPanel.append(wrap);
  }

  function showOutcome(summary) {
    if (!summary) {
      result.replaceChildren(node("p", "No wildfire prediction yet. Pick an area and run the model."));
      return;
    }
    const sev = summary.severity_area_km2 ?? {};
    const t = summary.timing_s ?? {};
    result.replaceChildren(
      node("p", `${summary.aoi_name}: ${display(summary.fire_area_km2)} km² predicted burning or burnt `
        + `(${display(sev.Extreme)} km² extreme).`, "intel-run-headline"),
      node("p", `${summary.perimeter_polygons} perimeter polygons from ${summary.source_scenes?.length ?? "?"} `
        + `Sentinel-2 tiles (${imageryDate(summary)}). Run took ${display(t.total)} s `
        + `(download ${display(t.download)} s, inference ${display(t.inference)} s on ${summary.device}).`),
    );
  }

  function renderZoneDetail(properties) {
    const s = data?.summary;
    const section = node("section", null, "glass-panel panel-block intel-detail");
    const badge = node("span", `${properties.severity} · p ≥ ${properties.min_prob}`, "intel-chip");
    badge.style.borderColor = fireColors[properties.severity] ?? "#8a94a6";
    section.append(node("h3", "Predicted wildfire zone"), badge,
      node("p", `Segmented by the Sen2Fire boundary U-Net from the Sentinel-2 pass of ${imageryDate(s)}.`));
    const rows = [
      ["Zone area", `${display(properties.area_km2)} km²`],
      ["Severity band", `${properties.severity} (fire probability ≥ ${percent(properties.min_prob)})`],
      ["Fire-cut threshold", percent(s?.fire_cut_threshold)],
      ["Imagery", (s?.source_scenes ?? []).join(", ") || "—"],
    ];
    const list = node("dl");
    for (const [label, value] of rows) {
      const row = node("div", null, "kv-row");
      row.append(node("dt", label), node("dd", value));
      list.append(row);
    }
    section.append(list);
    rightPanel.replaceChildren(section);
  }

  async function load(nextRegion) {
    region = nextRegion;
    data = undefined;
    setData();
    const supported = Boolean(info?.regions?.[region]);
    try {
      const [summary, exposure, zones, perimeter] = await Promise.all([
        optional(getRegionFire(region)),
        optional(getRegionFireExposure(region)),
        optional(getRegionLayer(region, zonesSource)),
        optional(getRegionLayer(region, perimeterSource)),
      ]);
      if (region !== nextRegion) return null;
      data = summary ? { summary, exposure, zones, perimeter } : undefined;
    } catch (error) {
      console.error(error);
      data = undefined;
    }
    fillAois();
    setData();
    updateCard();
    showOutcome(data?.summary);
    return data?.exposure ?? null;
  }

  function updateCard() {
    card.hidden = !(active && info?.regions?.[region]);
  }

  function fillAois() {
    const cfg = info?.regions?.[region];
    aoiSelect.replaceChildren(...(cfg?.aois ?? []).map(({ id, name }) => new Option(name, id)));
    if (cfg) aoiSelect.value = data?.summary?.aoi ?? cfg.default_aoi;
  }

  function progressView(job) {
    const bar = node("div", null, "intel-progress");
    const fill = node("i");
    fill.style.width = `${Math.round((job.fraction ?? 0) * 100)}%`;
    if (job.fraction == null) bar.classList.add("is-indeterminate");
    bar.append(fill);
    const stage = { queued: "Queued", model: "Loading model", download: "Downloading Sentinel-2",
      inference: "Running the U-Net", export: "Writing map layers" }[job.stage] ?? job.stage;
    return [node("p", stage, "intel-run-headline"), bar, node("p", job.detail ?? "")];
  }

  async function poll(runRegion, onDone) {
    clearTimeout(polling);
    let job;
    try {
      job = await getRegionFireRun(runRegion);
    } catch (error) {
      result.replaceChildren(node("p", `Lost contact with the backend: ${error.message}`, "intel-run-error"));
      finish();
      return;
    }
    if (runRegion !== region) return finish();
    if (job.state === "running") {
      result.replaceChildren(...progressView(job));
      polling = setTimeout(() => poll(runRegion, onDone), 1000);
      return;
    }
    if (job.state === "error") {
      result.replaceChildren(node("p", `Model run failed: ${job.error}`, "intel-run-error"));
      return finish();
    }
    finish();
    const exposure = await load(runRegion);
    onDone?.(exposure);
  }

  function finish() {
    button.disabled = false;
    button.textContent = "Run wildfire model";
  }

  return {
    layers,
    load,
    renderKpis,
    // The region has stored results or a backend that can run the model.
    available: () => Boolean(data?.summary || info?.regions?.[region]),
    setActive(on) {
      active = on;
      updateVisibility();
      updateCard();
    },
    async init(onDone) {
      try {
        info = await getFireInfo();
      } catch {
        info = null; // static deployment: no Python backend, show stored results only
      }
      button.addEventListener("click", async () => {
        if (!region) return;
        button.disabled = true;
        button.textContent = "Running…";
        try {
          await runRegionFire(region, aoiSelect.value);
        } catch (error) {
          if (error.status !== 409) {
            result.replaceChildren(node("p", `Model run failed: ${error.message}`, "intel-run-error"));
            finish();
            return;
          }
        }
        poll(region, onDone);
      });
    },
    // Resume showing progress if a run is already going (e.g. after a reload).
    async resume(onDone) {
      if (!info?.regions?.[region]) return;
      const job = await getRegionFireRun(region).catch(() => null);
      if (job?.state === "running") {
        button.disabled = true;
        button.textContent = "Running…";
        poll(region, onDone);
      }
    },
    attachMap(instance, beforeId) {
      map = instance;
      for (const name of [zonesSource, perimeterSource]) {
        map.addSource(`intel-${name}`, { type: "geojson", data: emptyCollection });
      }
      for (const layer of layers) {
        map.addLayer({ ...layer, source: `intel-${layer.source}`, layout: { visibility: "none" } }, beforeId);
      }
      setData();
    },
    zoneAt(point) {
      if (!map || !data || !map.getLayer(fireZonesId)) return false;
      const zones = map.queryRenderedFeatures(point, { layers: [fireZonesId] });
      if (!zones.length) return false;
      // Report the strongest band under the cursor.
      const order = { Low: 1, Moderate: 2, Extreme: 3 };
      zones.sort((a, b) => (order[b.properties.severity] ?? 0) - (order[a.properties.severity] ?? 0));
      renderZoneDetail(zones[0].properties);
      return true;
    },
  };
}
