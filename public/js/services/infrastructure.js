import { apiGet } from "../api-client.js";

function normalizeAsset(feature) {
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

export async function getInfrastructure(scenarioId) {
  const data = await apiGet({
    mockPath: "/map-preview.geojson",
    realPath: `/scenarios/${scenarioId}/infrastructure`,
  });
  return data.features.map(normalizeAsset);
}
