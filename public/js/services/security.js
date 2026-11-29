import { apiGet } from "../api-client.js";

export async function getSecurityEvents(scenarioId) {
  const data = await apiGet({
    mockPath: "/security-events.json",
    realPath: `/security/events?scenario=${scenarioId}`,
  });
  return data.events ?? data;
}
