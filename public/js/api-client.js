// Central API client. Every service goes through here instead of fetching
// fixture files directly, so swapping mock data for the real backend later
// only touches this one seam.
//
// Flip API_MODE to "real" once the team's /api/* contracts land — services
// already pass both a mockPath and a realPath to apiGet().

export const API_MODE = "mock";

const MOCK_BASE = "/data/mocks";
const REAL_BASE = "/api";

export function isMockMode() {
  return API_MODE === "mock";
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export async function apiGet({ mockPath, realPath }) {
  const base = API_MODE === "mock" ? MOCK_BASE : REAL_BASE;
  const path = API_MODE === "mock" ? mockPath : realPath;
  const url = `${base}${path}`;

  if (API_MODE === "mock") {
    await sleep(250); // keeps loading states honest in the demo
  }

  let res;
  try {
    res = await fetch(url);
  } catch (err) {
    throw new Error(`Network error requesting ${url}: ${err.message}`);
  }

  if (!res.ok) {
    throw new Error(`Request failed (${res.status}): ${url}`);
  }

  return res.json();
}
