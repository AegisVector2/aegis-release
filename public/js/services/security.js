import { isMockMode, mockGet } from "../api-client.js";

export async function getSecurityEvents(scenarioId) {
  if (isMockMode()) {
    const data = await mockGet("/security-events.json");
    return data.events ?? data;
  }

  // GET /api/trust/events (the security/verification log) isn't live on
  // the backend yet — the team flagged it as a near-term addition. Until
  // then the Verification log panel just renders empty in API mode rather
  // than erroring.
  return [];
}
