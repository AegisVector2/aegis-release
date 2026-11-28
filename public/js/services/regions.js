import { realGet } from "../api-client.js";

export function listRegions() {
  return realGet("/regions");
}

export function getRegionManifest(region) {
  return realGet(`/regions/${encodeURIComponent(region)}/manifest`);
}

export function getRegionLayer(region, layer) {
  return realGet(`/regions/${encodeURIComponent(region)}/layers/${encodeURIComponent(layer)}`);
}
