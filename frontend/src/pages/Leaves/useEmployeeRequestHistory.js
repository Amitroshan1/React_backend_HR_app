import { useCallback, useEffect, useRef, useState } from "react";
import { useRefreshOnNavigate } from "../../hooks/useRefreshOnNavigate";
import { getAccessToken } from "../../utils/authSession";

export function useEmployeeRequestHistory(endpoint) {
  const [state, setState] = useState(null);
  const inFlight = useRef(null);

  const load = useCallback(async (before = null) => {
    const append = before !== null;
    if (append && inFlight.current) return;
    inFlight.current?.abort();
    const controller = new AbortController();
    inFlight.current = controller;
    setState(previous => ({
      ...previous, endpoint, error: null, loading: !append, loadingMore: append,
      ...(append ? {} : { requests: [], cursor: null }),
    }));

    try {
      const url = new URL(endpoint, window.location.origin);
      if (append) url.searchParams.set("before", before);
      const token = getAccessToken();
      const response = await fetch(url, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        signal: controller.signal,
      });
      if (!response.ok) throw new Error();
      const result = await response.json();
      if (!result.success || !Array.isArray(result.applications)) throw new Error();
      if (controller.signal.aborted) return;
      setState(previous => ({
        endpoint, error: null, loading: false, loadingMore: false,
        requests: append ? [...previous.requests, ...result.applications] : result.applications,
        cursor: result.next_cursor ?? null,
        yearBounds: result.history_year_bounds,
        usage: result.usage,
      }));
    } catch {
      if (!controller.signal.aborted) {
        setState(previous => ({ ...previous, error: true, loading: false, loadingMore: false }));
      }
    } finally {
      if (inFlight.current === controller) inFlight.current = null;
    }
  }, [endpoint]);

  const latestLoad = useRef(load);
  useEffect(() => { latestLoad.current = load; }, [load]);
  const reload = useCallback(() => latestLoad.current(), []);
  useEffect(() => () => inFlight.current?.abort(), [endpoint]);
  useRefreshOnNavigate(reload);

  const current = state?.endpoint === endpoint ? state : null;
  const cursor = current?.cursor ?? null;
  return {
    requests: current?.requests ?? [],
    loading: current?.loading ?? true,
    loadingMore: current?.loadingMore ?? false,
    error: current?.error ?? false,
    yearBounds: state?.yearBounds,
    usage: state?.usage,
    hasMore: cursor !== null,
    loadMore: () => { if (cursor !== null) void load(cursor); },
    reload,
  };
}
