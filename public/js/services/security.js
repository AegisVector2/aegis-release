import { isMockMode, mockGet, realGet } from "../api-client.js";

// Backend event shape is {tower_id, timestamp (unix seconds), accepted, reason}
// — reason is one of the values below (services/trust.py's _verify_telemetry).
const REASON_DETAIL = {
  verified: "Signed telemetry verified successfully.",
  unknown_tower: "Rejected — no trust key configured for this tower.",
  invalid_signature: "Rejected — HMAC signature did not match.",
  expired_timestamp: "Rejected — timestamp is too old.",
  future_timestamp: "Rejected — timestamp is too far in the future.",
  replay_detected: "Rejected — nonce already used (replay attack).",
  outdated_state: "Rejected — older than the tower's last verified state.",
};

export async function getSecurityEvents(scenarioId) {
  if (isMockMode()) {
    const data = await mockGet("/security-events.json");
    return data.events ?? data;
  }

  const [scenario, { events }] = await Promise.all([realGet("/scenario"), realGet("/trust/events")]);
  const nameForTower = new Map(scenario.towers.map((t) => [t.id, t.name]));

  // Backend returns events oldest-first (capped at the 1000 most recent) —
  // matches the .slice().reverse() the Verification log already does to
  // show newest-first, so no change needed there.
  return events.map((e) => ({
    assetName: nameForTower.get(e.tower_id) ?? e.tower_id,
    eventType: `telemetry-${e.reason.replace(/_/g, "-")}`,
    detail: REASON_DETAIL[e.reason] ?? "Telemetry verification result.",
    result: e.accepted ? "accepted" : "rejected",
    timestamp: e.timestamp * 1000,
  }));
}
