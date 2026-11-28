import { isMockMode, mockGet, realGet } from "../api-client.js";

// The real backend currently serves a single scenario at GET /api/scenario —
// no list, no id. We synthesize a one-item list so the existing
// scenario-select UI (built for the mock's multi-scenario list) keeps
// working unchanged; it already disables itself when there's only one entry.
const REAL_SCENARIO_ID = "live";

export async function listScenarios() {
  if (isMockMode()) {
    const data = await mockGet("/scenarios.json");
    return data.scenarios ?? data;
  }
  const data = await realGet("/scenario");
  return [{ id: REAL_SCENARIO_ID, name: data.name, source: data.source }];
}

export async function getScenario(id) {
  if (isMockMode()) {
    const scenarios = await listScenarios();
    const scenario = scenarios.find((s) => s.id === id);
    if (!scenario) throw new Error(`Unknown scenario: ${id}`);
    return scenario;
  }
  const data = await realGet("/scenario");
  return {
    id: REAL_SCENARIO_ID,
    name: data.name,
    summary: `${data.source === "simulated" ? "Simulated" : data.source} scenario served live from the Aegis Vector API — ${data.towers.length} towers, ${data.population_zones.length} population zones.`,
  };
}
