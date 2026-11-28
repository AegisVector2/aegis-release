// Central API client. Every service goes through here instead of fetching
// fixture files directly, so swapping mock data for the real backend only
// touches this one seam (plus each service's own real-mode adapter, since
// the backend's response shapes don't match the mock fixtures 1:1).
//
// Mode is chosen per page load via ?api=real|mock (default: mock), and the
// backend origin via ?apiBase=<url> (default: http://127.0.0.1:8000, the
// FastAPI team's local dev port). Example: /demo/?api=real&apiBase=http://localhost:8000

const params = new URLSearchParams(location.search);

export const API_MODE = params.get("api") === "real" ? "real" : "mock";
export const REAL_BASE = params.get("apiBase") || "http://127.0.0.1:8000";

const MOCK_BASE = "/data/mocks";

export function isMockMode() {
  return API_MODE === "mock";
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function getJSON(url) {
  let res;
  try {
    res = await fetch(url);
  } catch (err) {
    throw new Error(`Network error requesting ${url}: ${err.message}`);
  }

  if (!res.ok) {
    const err = new Error(`Request failed (${res.status}): ${url}`);
    err.status = res.status;
    throw err;
  }

  return res.json();
}

// Mock fixtures (static JSON under /data/mocks).
export async function mockGet(path) {
  await sleep(250); // keeps loading states honest in the demo
  return getJSON(`${MOCK_BASE}${path}`);
}

// Real backend (FastAPI, /api/* — see backend/main.py on the `backend`
// branch). Callers pass the path *without* the /api prefix (e.g.
// "/watch/towers"), matching how the team documented the endpoint list.
export async function realGet(path) {
  return getJSON(`${REAL_BASE}/api${path}`);
}

// Convenience for the (shrinking) set of endpoints whose mock and real
// response shapes are identical — most services now branch on isMockMode()
// themselves instead, since the real backend's shapes generally need
// adapting, not just a different URL.
export async function apiGet({ mockPath, realPath }) {
  return isMockMode() ? mockGet(mockPath) : realGet(realPath);
}
