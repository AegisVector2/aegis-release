import { realGet, realPost } from "../api-client.js";

export function listRegions() {
  return realGet("/regions");
}

export function getRegionManifest(region) {
  return realGet(`/regions/${encodeURIComponent(region)}/manifest`);
}

export function getForecastInfo() {
  return realGet("/forecast/info");
}

// Runs the v4 flood model on the backend for one region and date.
export function runRegionForecast(region, date) {
  return realPost(`/regions/${encodeURIComponent(region)}/forecast/run`, { date });
}

export function getRegionForecast(region) {
  return realGet(`/regions/${encodeURIComponent(region)}/forecast`);
}

export function getRegionLayer(region, layer) {
  return realGet(`/regions/${encodeURIComponent(region)}/layers/${encodeURIComponent(layer)}`);
}

// ---- Wildfire (Sen2Fire U-Net on Sentinel-2) ------------------------------
export function getFireInfo() {
  return realGet("/fire/info");
}

export function getRegionFire(region) {
  return realGet(`/regions/${encodeURIComponent(region)}/fire`);
}

export function getRegionFireExposure(region) {
  return realGet(`/regions/${encodeURIComponent(region)}/fire/exposure`);
}

// Starts a background run; poll getRegionFireRun() for progress.
export function runRegionFire(region, aoi) {
  return realPost(`/regions/${encodeURIComponent(region)}/fire/run`, { aoi });
}

export function getRegionFireRun(region) {
  return realGet(`/regions/${encodeURIComponent(region)}/fire/run`);
}
