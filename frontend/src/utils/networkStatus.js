export const NO_INTERNET_MESSAGE =
  "No internet connection. Please check your network and try again.";

/** fetch that cannot hang forever (slow proxy / hung homepage). */
export async function fetchWithTimeout(url, options = {}, timeoutMs = 12000) {
  const ctrl = new AbortController();
  const parent = options.signal;
  const onParentAbort = () => ctrl.abort();
  if (parent) {
    if (parent.aborted) ctrl.abort();
    else parent.addEventListener("abort", onParentAbort, { once: true });
  }
  const timer = window.setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    return await fetch(url, { ...options, signal: ctrl.signal });
  } catch (err) {
    if (err?.name === "AbortError") {
      const timed = new Error("Request timed out. Check your network and try again.");
      timed.code = "TIMEOUT";
      throw timed;
    }
    throw err;
  } finally {
    window.clearTimeout(timer);
    if (parent) parent.removeEventListener("abort", onParentAbort);
  }
}

/** True when the browser reports offline or fetch failed to reach the server. */
export function isLikelyNetworkError(err) {
  if (typeof navigator !== "undefined" && navigator.onLine === false) return true;
  const msg = String(err?.message || err || "").toLowerCase();
  return (
    msg.includes("failed to fetch")
    || msg.includes("networkerror")
    || msg.includes("network error")
    || msg.includes("load failed")
    ||     msg.includes("err_internet_disconnected")
    || msg.includes("timed out")
    || err?.code === "TIMEOUT"
    || err?.name === "AbortError"
  );
}

export function parseLeaveDays(value) {
  if (value == null || value === "" || value === "N/A" || value === "—") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

export function formatLeaveDays(value) {
  const n = parseLeaveDays(value);
  if (n == null) return "—";
  return Number.isInteger(n) ? String(n) : n.toFixed(1);
}
