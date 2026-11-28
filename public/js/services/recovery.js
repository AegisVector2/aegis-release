import { realGet } from "../api-client.js";

const RESTORATION_HOURS_PER_SITE = 2;

// These take an already-loaded assets array (from infrastructure.js) rather
// than re-fetching — they're pure, synchronous derivations so UI controls
// like the crew-count slider can recompute instantly on every change.

export function getRiskAssessment(assets) {
  // The real backend's risk_level has five buckets (low/medium/high/
  // critical/unknown) vs. the mock data's three — initialising all five
  // here keeps byLevel.critical/.unknown defined (0) for mock data too,
  // rather than only appearing once a real "critical"/"unknown" asset
  // shows up.
  const byLevel = { high: 0, medium: 0, low: 0, critical: 0, unknown: 0 };
  const highRisk = [];

  for (const asset of assets) {
    byLevel[asset.risk.level] = (byLevel[asset.risk.level] ?? 0) + 1;
    if (asset.risk.level === "high" || asset.risk.level === "critical") {
      highRisk.push({
        id: asset.id,
        name: asset.name,
        hazard: asset.risk.hazard,
        recommendation: asset.risk.hazard
          ? `Prioritise on-site inspection — elevated ${asset.risk.hazard.replace("-", " ")} exposure.`
          : "Prioritise on-site inspection — elevated risk, hazard type not yet classified.",
      });
    }
  }

  return { byLevel, highRisk };
}

// Real-mode Recover data comes straight from the backend (not the local
// simulation below) — it accounts for antenna coverage overlap and avoids
// double-counting population across zones shared by multiple towers, which
// the client-side model below does not attempt to replicate.
export async function getRecoverStatus() {
  return realGet("/recover/status");
}

export async function getRecoverCompare() {
  return realGet("/recover/compare");
}

export function getPopulationImpact(assets) {
  const affected = assets.filter((a) => a.recovery.status !== "operational");
  const total = affected.reduce((sum, a) => sum + a.recovery.populationImpact, 0);
  return {
    total,
    byAsset: affected
      .map((a) => ({ id: a.id, name: a.name, populationImpact: a.recovery.populationImpact }))
      .sort((a, b) => b.populationImpact - a.populationImpact),
  };
}

// Deterministic illustrative scheduling model — NOT a real optimisation
// engine. It exists to make the crew-count control and the baseline/
// optimised comparison tangible in the demo; the real engine lives in the
// ML/Data Science backend.
function scheduleAssets(assets, crewCount, order) {
  const sorted = [...assets].sort(order);
  const crewLoad = new Array(crewCount).fill(0);
  const timeline = sorted.map((asset, index) => {
    const crew = index % crewCount;
    crewLoad[crew] += 1;
    const completionHour = crewLoad[crew] * RESTORATION_HOURS_PER_SITE;
    return {
      assetId: asset.id,
      assetName: asset.name,
      crew: crew + 1,
      completionHour,
      populationImpact: asset.recovery.populationImpact,
    };
  });

  const totalRestorationHours = Math.max(0, ...timeline.map((t) => t.completionHour));
  const totalPersonHoursLost = timeline.reduce(
    (sum, t) => sum + t.populationImpact * t.completionHour,
    0
  );

  return { crewCount, timeline, totalRestorationHours, totalPersonHoursLost };
}

export function compareStrategies(assets, crewCount) {
  const affected = assets.filter((a) => a.recovery.status !== "operational");

  // Baseline: one crew, no prioritisation — restored in raw asset-id order.
  const baseline = {
    strategy: "baseline",
    ...scheduleAssets(affected, 1, (a, b) => a.id.localeCompare(b.id)),
  };

  // Optimised: configurable crews, highest population impact first.
  const optimized = {
    strategy: "optimized",
    ...scheduleAssets(affected, crewCount, (a, b) => b.recovery.populationImpact - a.recovery.populationImpact),
  };

  return {
    baseline,
    optimized,
    personHoursSaved: Math.max(0, baseline.totalPersonHoursLost - optimized.totalPersonHoursLost),
  };
}
