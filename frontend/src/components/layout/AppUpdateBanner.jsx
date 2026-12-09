/* global __APP_VERSION__ */

import { useEffect, useState } from "react";
import "./AppUpdateBanner.css";

const INTERVAL_MS = 4 * 60 * 1000;
const DISMISSED_VERSION_KEY = "hrms.dismissed-app-version:" + import.meta.env.BASE_URL;

function readDismissedVersion() {
  try {
    return sessionStorage.getItem(DISMISSED_VERSION_KEY);
  } catch {
    return null;
  }
}

export function AppUpdateBanner() {
  const [availableVersion, setAvailableVersion] = useState(null);
  const [dismissedVersion, setDismissedVersion] = useState(readDismissedVersion);

  useEffect(() => {
    if (!import.meta.env.PROD) return undefined;

    let pending = null;
    let stopped = false;

    async function checkVersion() {
      if (stopped || pending || !navigator.onLine) return;
      const controller = new AbortController();
      pending = controller;
      const timeout = window.setTimeout(() => controller.abort(), 10000);
      try {
        const response = await fetch(`${import.meta.env.BASE_URL}version.json?t=${Date.now()}`, {
          cache: "no-store",
          signal: controller.signal,
        });
        if (!response.ok) return;
        const { version } = await response.json();
        if (typeof version === "string" && version.trim() && !stopped) {
          setAvailableVersion(version === __APP_VERSION__ ? null : version);
        }
      } catch {
        // Offline or a deploy in progress. A later check can try again.
      } finally {
        window.clearTimeout(timeout);
        pending = null;
      }
    }

    function checkWhenVisible() {
      if (document.visibilityState === "visible") void checkVersion();
    }

    const initial = window.setTimeout(checkVersion, 1500);
    const interval = window.setInterval(checkVersion, INTERVAL_MS);
    document.addEventListener("visibilitychange", checkWhenVisible);
    window.addEventListener("focus", checkVersion);
    window.addEventListener("pageshow", checkWhenVisible);
    window.addEventListener("online", checkVersion);
    return () => {
      stopped = true;
      pending?.abort();
      window.clearTimeout(initial);
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", checkWhenVisible);
      window.removeEventListener("focus", checkVersion);
      window.removeEventListener("pageshow", checkWhenVisible);
      window.removeEventListener("online", checkVersion);
    };
  }, []);

  if (!availableVersion || availableVersion === dismissedVersion) return null;

  function dismiss() {
    setDismissedVersion(availableVersion);
    try {
      sessionStorage.setItem(DISMISSED_VERSION_KEY, availableVersion);
    } catch {
      // The in-memory dismissal still applies to this page.
    }
  }

  return (
    <aside className="app-update-banner" aria-label="App update">
      <p role="status">New version available</p>
      <div className="app-update-actions">
        <button className="app-update-reload" type="button" onClick={() => window.location.reload()}>Reload</button>
        <button className="app-update-later" type="button" onClick={dismiss}>Later</button>
      </div>
    </aside>
  );
}
