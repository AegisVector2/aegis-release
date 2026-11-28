const params = new URLSearchParams(location.search);
export const REAL_BASE = params.get("apiBase") || "http://127.0.0.1:8000";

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

export async function realGet(path) {
  return getJSON(`${REAL_BASE}/api${path}`);
}
