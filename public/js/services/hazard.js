import { apiGet } from "../api-client.js";

export async function getHazards(scenarioId) {
  return apiGet({ mockPath: "/hazards.geojson", realPath: `/scenarios/${scenarioId}/hazards` });
}
