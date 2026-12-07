import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";

export function useManagerPage(filterKey, fetchPage, enabled = true) {
  const { pathname, search } = useLocation();
  const latestFetch = useRef(fetchPage);
  latestFetch.current = fetchPage;
  const sequence = useRef(0);
  const busy = useRef(false);
  const [summary, setSummary] = useState(null);
  const [requests, setRequests] = useState([]);
  const [cursor, setCursor] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState("");

  async function load(before = null) {
    if (before !== null && busy.current) return;
    busy.current = true;
    const id = ++sequence.current;
    setError("");
    if (before === null) {
      setLoading(true);
      setLoadingMore(false);
      setRequests([]);
      setCursor(null);
    } else {
      setLoadingMore(true);
    }
    try {
      const page = await latestFetch.current({ limit: before === null ? 4 : 5, before });
      if (sequence.current !== id) return;
      setRequests(previous => before === null ? page.items : [...previous, ...page.items]);
      setCursor(page.next_cursor ?? null);
      if (before === null) setSummary(page.summary ?? null);
    } catch (err) {
      if (sequence.current === id) setError(err.message || "Unable to load requests.");
    } finally {
      if (sequence.current === id) {
        busy.current = false;
        setLoading(false);
        setLoadingMore(false);
      }
    }
  }

  useEffect(() => {
    if (enabled) load();
    return () => { sequence.current += 1; };
    // The latest fetch callback is read from its ref.
  }, [pathname, search, filterKey, enabled]);

  return { summary, requests, setRequests, loading, loadingMore, error, setError, cursor, reload: load, loadMore: () => load(cursor) };
}
