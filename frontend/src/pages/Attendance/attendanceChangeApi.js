import { getAccessToken } from "../../utils/authSession";

const API = "/api/attendance-changes";
export const SESSION_API_UPDATE_REQUIRED =
  "The attendance service is running an older version. An administrator needs to update it before you can submit this correction.";

export async function changeRequest(path, method = "GET", data) {
  const response = await fetch(API + path, {
    method,
    headers: { Authorization: "Bearer " + getAccessToken(), "Content-Type": "application/json" },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  const text = await response.text();
  let result = {};
  try {
    result = text ? JSON.parse(text) : {};
  } catch {
    throw new Error(response.ok
      ? "The server returned a page instead of the attendance list."
      : "The attendance list is not available. Restart the API server and try again.");
  }
  if (!response.ok || !result.success) {
    const legacySessionError = Array.isArray(data?.sessions)
      && response.status === 400
      && result.message === "Enter the actual punch-in and punch-out date and time.";
    throw new Error(legacySessionError ? SESSION_API_UPDATE_REQUIRED : result.message || "Attendance request failed.");
  }
  return result;
}

export function formatPunch(value) {
  if (!value) return "—";
  return value.replace("T", " ").slice(0, 16);
}

