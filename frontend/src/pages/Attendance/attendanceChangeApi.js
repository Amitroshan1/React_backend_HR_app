import { getAccessToken } from "../../utils/authSession";

const API = "/api/attendance-changes";

export async function changeRequest(path, method = "GET", data) {
  const response = await fetch(API + path, {
    method,
    headers: { Authorization: "Bearer " + getAccessToken(), "Content-Type": "application/json" },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  const result = await response.json();
  if (!response.ok || !result.success) throw new Error(result.message || "Attendance request failed.");
  return result;
}

export function formatPunch(value) {
  if (!value) return "—";
  return value.replace("T", " ").slice(0, 16);
}

