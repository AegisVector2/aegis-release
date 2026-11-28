import { realGet } from "../api-client.js";

// Flood Intel has no mock fixtures. Its view handles mock mode before calling these endpoints.
export function listRegions() {
  return realGet("/regions");
}

export function getRegionManifest(region) {
  return realGet(`/regions/${encodeURIComponent(region)}/manifest`);
}

export function getRegionLayer(region, layer) {
  return realGet(`/regions/${encodeURIComponent(region)}/layers/${encodeURIComponent(layer)}`);
}
