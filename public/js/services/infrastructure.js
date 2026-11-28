import { isMockMode, mockGet, realGet } from "../api-client.js";

function normalizeMockAsset(feature) {
  const p = feature.properties;
  return {
    id: p.id,
    name: p.name,
    assetType: p.assetType,
    coordinates: feature.geometry.coordinates,
    risk: { level: p.predict.riskLevel, hazard: p.predict.hazard },
    trust: { status: p.protect.status, lastSeen: p.protect.lastSeen },
    recovery: {
      status: p.reconnect.status,
      priority: p.reconnect.priority,
      populationImpact: p.reconnect.populationImpact,
    },
  };
}

// GET /api/trust/state/{tower_id} 404s for any tower that has never had a
// signed telemetry message POSTed to /api/trust/telemetry — which, with no
// telemetry producer wired up yet, is every tower by default. That's not an
// error, it's "no verified state yet", so it maps to "unverified" rather
// than being surfaced as a loading failure.
async function fetchTrustState(towerId) {
  try {
    return await realGet(`/trust/state/${towerId}`);
  } catch (err) {
    if (err.status === 404) return null;
    throw err;
  }
}

function normalizeRealTower(tower, trustState) {
  const recoveryStatus = tower.status === "operational" ? "operational" : tower.status === "damaged" ? "degraded" : "offline";
  return {
    id: tower.tower_id,
    name: tower.name,
    coordinates: [tower.longitude, tower.latitude],
    risk: {
      level: tower.risk_level,
      hazard: tower.hazards[0]?.type ?? null,
    },
    trust: trustState
      ? { status: "verified", lastSeen: trustState.verified_at * 1000 }
      : { status: "unverified", lastSeen: null },
    recovery: {
      status: recoveryStatus,
      // Per-tower population impact isn't part of /api/watch/towers — it's
      // only meaningful in aggregate (see services/recovery.js real-mode
      // fetchers, backed by /api/recover/status and /api/recover/compare).
      priority: null,
      populationImpact: null,
    },
  };
}

export async function getInfrastructure(scenarioId) {
  if (isMockMode()) {
    const data = await mockGet("/map-preview.geojson");
    return data.features.map(normalizeMockAsset);
  }

  const data = await realGet("/watch/towers");
  const trustStates = await Promise.all(data.towers.map((t) => fetchTrustState(t.tower_id)));
  return data.towers.map((tower, i) => normalizeRealTower(tower, trustStates[i]));
}
