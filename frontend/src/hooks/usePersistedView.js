import { useCallback, useEffect, useMemo, useRef, useState } from "react";

/**
 * Persists a string "view" id in localStorage and optional URL ?view= param.
 * Survives browser refresh on panel pages that use internal view state.
 * Browser back/forward navigates between views, matching the in-page back buttons.
 */
export function usePersistedView({
  storageKey,
  defaultView,
  validViews,
  searchParamName = "view",
  syncUrl = true,
}) {
  // Keep the popstate listener attached during router-triggered renders.
  const validSet = useMemo(() => validViews ? new Set(validViews) : null, [validViews]);

  const normalize = useCallback(
    (raw) => {
      if (raw == null || raw === "") return null;
      const v = String(raw).trim();
      if (!v) return null;
      if (validSet && !validSet.has(v)) return null;
      return v;
    },
    [validSet],
  );

  const readStored = useCallback(() => {
    try {
      return normalize(localStorage.getItem(storageKey));
    } catch {
      return null;
    }
  }, [storageKey, normalize]);

  const readFromUrl = useCallback(() => {
    if (!syncUrl || typeof window === "undefined") return null;
    try {
      return normalize(new URLSearchParams(window.location.search).get(searchParamName));
    } catch {
      return null;
    }
  }, [syncUrl, searchParamName, normalize]);

  const [view, setViewState] = useState(() => readFromUrl() || readStored() || defaultView);

  // Track whether the current state change came from a popstate (browser back/fwd)
  // so we don't push a new history entry in that case.
  const fromPopStateRef = useRef(false);

  const setView = useCallback(
    (next) => {
      setViewState((prev) => {
        const value = typeof next === "function" ? next(prev) : next;
        if (!value) return prev;
        try {
          localStorage.setItem(storageKey, value);
        } catch {
          /* ignore */
        }
        return value;
      });
    },
    [storageKey],
  );

  // Push a new history entry when view changes (so browser back works),
  // unless the change was triggered by popstate itself.
  useEffect(() => {
    if (!syncUrl || typeof window === "undefined") return;

    const params = new URLSearchParams(window.location.search);
    if (view === defaultView) {
      params.delete(searchParamName);
    } else {
      params.set(searchParamName, view);
    }
    const search = params.toString();
    const nextUrl = `${window.location.pathname}${search ? `?${search}` : ""}${window.location.hash || ""}`;
    const current = `${window.location.pathname}${window.location.search}${window.location.hash || ""}`;

    if (nextUrl !== current) {
      if (fromPopStateRef.current || view === defaultView) {
        // Back/forward, or returning to the panel home — update in place (no extra stack entry).
        window.history.replaceState({ view }, "", nextUrl);
      } else {
        // User opened a sub-view — push so browser back returns to the previous screen.
        window.history.pushState({ view }, "", nextUrl);
      }
    }
    fromPopStateRef.current = false;
  }, [view, defaultView, searchParamName, syncUrl]);

  // Listen to browser back/forward and sync view state
  useEffect(() => {
    if (!syncUrl || typeof window === "undefined") return;

    const handlePopState = () => {
      // URL query param is authoritative — history.state can be stale if other
      // code called replaceState on an older entry (e.g. Employee 360 tab sync).
      const urlView = readFromUrl();
      const target = urlView ?? defaultView;
      fromPopStateRef.current = true;
      setView(target);
    };

    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, [syncUrl, defaultView, readFromUrl, setView]);

  return [view, setView, readStored];
}

export const HR_PANEL_VIEW_KEY = "hr_panel_view";

export function rememberHrPanelView(view) {
  try {
    if (view) localStorage.setItem(HR_PANEL_VIEW_KEY, view);
  } catch {
    /* ignore */
  }
}

export function clearHrPanelView() {
  try {
    localStorage.removeItem(HR_PANEL_VIEW_KEY);
  } catch {
    /* ignore */
  }
}

export function clearPersistedPanelViews() {
  const keys = [
    HR_PANEL_VIEW_KEY,
    "hr_employee_360_tab",
    "manager_active_tab",
    "update_manager_view",
    "account_current_view",
  ];
  keys.forEach((k) => {
    try {
      localStorage.removeItem(k);
    } catch {
      /* ignore */
    }
  });
  try {
    sessionStorage.removeItem("hr_selected_employee");
    sessionStorage.removeItem("hr_signup_edit_email");
  } catch {
    /* ignore */
  }
}
