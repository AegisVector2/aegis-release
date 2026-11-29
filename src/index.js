// Mirrors the FastAPI backend's /api/regions endpoints (backend-regions-api
// branch) so the deployed site works without a Python server. The regional
// ML exports are static files bundled under public/data/regions/.
const REGIONS = {
  galati: "Galați Floods — EMSR758",
  grecia: "Storm Daniel — EMSR692",
};

const REGION_LAYERS = new Set([
  "predicted_flood_zones",
  "flood_extent",
  "telecom_impact_zones",
  "power_grid_scored",
  "cascade_links",
  "cell_points",
  "physical_masts",
  "forecast_flood_zones",
  "fire_zones",
  "fire_perimeter",
  "flood_cut_roads",
  "fire_cut_roads",
]);

// Stored model outputs: [region, ...path] -> bundled JSON file.
const REGION_JSON = {
  forecast: "forecast.json",
  fire: "fire.json",
  "fire/exposure": "fire_exposure.json",
};

const notFound = (detail) => Response.json({ detail }, { status: 404 });

function asset(env, request, path) {
  return env.ASSETS.fetch(new URL(`/data/regions/${path}`, request.url));
}

async function assetJSON(env, request, path) {
  const res = await asset(env, request, path);
  if (!res.ok) throw new Error(`Missing region asset: ${path}`);
  return res.json();
}

async function handleRegions(request, env, parts) {
  // parts: [] | [region, "manifest"] | [region, "layers", layer] | [region, "forecast" | "fire" | "fire", "exposure"]
  if (parts.length === 0) {
    return Response.json({
      regions: Object.entries(REGIONS).map(([id, name]) => ({ id, name })),
    });
  }

  const [region, kind, layer] = parts;
  if (!Object.hasOwn(REGIONS, region)) return notFound("Unknown region");

  if (kind === "manifest" && parts.length === 2) {
    const [manifest, weights, metrics] = await Promise.all([
      assetJSON(env, request, `${region}/manifest.json`),
      assetJSON(env, request, `${region}/weights_v4.json`),
      assetJSON(env, request, `${region}/metrics.json`),
    ]);
    return Response.json({ region, manifest, weights, metrics });
  }

  if (kind === "layers" && parts.length === 3) {
    if (!REGION_LAYERS.has(layer)) return notFound("Unknown layer");
    const res = await asset(env, request, `${region}/${layer}.geojson`);
    if (!res.ok) return notFound("Layer file missing");
    const headers = new Headers(res.headers);
    headers.set("Content-Type", "application/geo+json");
    return new Response(res.body, { status: 200, headers });
  }

  const file = REGION_JSON[parts.slice(1).join("/")];
  if (file) {
    const res = await asset(env, request, `${region}/${file}`);
    if (!res.ok) return notFound("No stored result for this region");
    const headers = new Headers(res.headers);
    headers.set("Content-Type", "application/json");
    return new Response(res.body, { status: 200, headers });
  }

  return notFound("Not Found");
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (url.pathname === "/api/health") {
      return Response.json({
        status: "ok",
        service: "aegis",
        time: new Date().toISOString(),
      });
    }

    if (url.pathname === "/api/regions" || url.pathname.startsWith("/api/regions/")) {
      if (request.method !== "GET" && request.method !== "HEAD") {
        return Response.json({ detail: "Method Not Allowed" }, { status: 405 });
      }
      const parts = url.pathname
        .slice("/api/regions".length)
        .split("/")
        .filter(Boolean)
        .map(decodeURIComponent);
      return handleRegions(request, env, parts);
    }

    if (url.pathname.startsWith("/api/")) {
      return Response.json({ error: "not implemented" }, { status: 501 });
    }

    return env.ASSETS.fetch(request);
  },
};
