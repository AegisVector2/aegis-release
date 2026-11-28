import { isMockMode, mockGet, realGet } from "../api-client.js";

// Same thresholds the backend uses to classify flood probability
// (services/watch.py: classify_risk) — reused here so a hazard's severity
// (0-1) gets a comparable risk_level bucket for map colouring.
function classifySeverity(severity) {
  if (severity < 0.25) return "low";
  if (severity < 0.5) return "medium";
  if (severity < 0.75) return "high";
  return "critical";
}

export async function getHazards(scenarioId) {
  if (isMockMode()) {
    return mockGet("/hazards.geojson");
  }

  // The backend has no separate hazards endpoint — hazard geometries live
  // on the scenario itself (GET /api/scenario → hazards[]), per the
  // backend team's integration note.
  const scenario = await realGet("/scenario");
  return {
    type: "FeatureCollection",
    features: scenario.hazards.map((hazard) => ({
      type: "Feature",
      geometry: hazard.geometry,
      properties: {
        id: hazard.id,
        type: hazard.type,
        severity: hazard.severity,
        riskLevel: classifySeverity(hazard.severity),
        source: hazard.source,
      },
    })),
  };
}
