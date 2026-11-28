import { apiGet } from "../api-client.js";

export async function listScenarios() {
  const data = await apiGet({ mockPath: "/scenarios.json", realPath: "/scenarios" });
  return data.scenarios ?? data;
}

// Mock mode has no per-id endpoint, so this filters the list client-side.
// In real mode this should call GET /api/scenarios/{id} directly instead.
export async function getScenario(id) {
  const scenarios = await listScenarios();
  const scenario = scenarios.find((s) => s.id === id);
  if (!scenario) throw new Error(`Unknown scenario: ${id}`);
  return scenario;
}
