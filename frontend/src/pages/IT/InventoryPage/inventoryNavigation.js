import { useCallback, useLayoutEffect, useMemo, useRef } from "react";
import { useLocation, useNavigate, useNavigationType } from "react-router-dom";

const BASE = "/it/inventory";

export function inventoryReturnState(location) {
  const { pathname, search, hash, state } = location;
  if (typeof pathname !== "string" || (pathname !== "/it/purchase" && pathname !== BASE && !pathname.startsWith(`${BASE}/`))) {
    return undefined;
  }
  return { inventoryOrigin: { pathname, search, hash, state, index: window.history.state?.idx } };
}

export function useInventoryNavigation() {
  const location = useLocation();
  const navigate = useNavigate();
  const open = useCallback((to) => navigate(to, { state: inventoryReturnState(location) }), [navigate, location]);
  const back = useCallback((fallback) => {
    const origin = location.state?.inventoryOrigin;
    if (!origin || !inventoryReturnState(origin)) {
      navigate(fallback, { replace: true });
    } else if (Number.isInteger(origin.index) && window.history.state?.idx === origin.index + 1) {
      navigate(-1);
    } else {
      const { pathname, search, hash, state } = origin;
      navigate({ pathname, search, hash }, { replace: true, state });
    }
  }, [navigate, location.state]);
  return { open, back };
}

export function useInventoryQuery() {
  const location = useLocation();
  const navigate = useNavigate();
  const params = useMemo(() => new URLSearchParams(location.search), [location.search]);
  const pending = useRef(null);
  useLayoutEffect(() => {
    if (pending.current?.key !== location.key) pending.current = null;
  }, [location.key]);
  const update = useCallback((changes, { replace = true, reset = false } = {}) => {
    const previous = pending.current?.key === location.key ? pending.current.search : location.search;
    const next = new URLSearchParams(reset ? undefined : previous);
    for (const [key, value] of Object.entries(changes)) {
      if (value === null || value === undefined || value === "") next.delete(key);
      else next.set(key, String(value));
    }
    const search = next.size ? `?${next}` : "";
    if (search === previous) return;
    pending.current = { key: location.key, search };
    navigate({ pathname: location.pathname, search, hash: location.hash }, {
      replace, state: location.state, preventScrollReset: true,
    });
  }, [navigate, location]);
  return [params, update];
}

export function positiveInt(value, fallback = 1) {
  const number = Number(value);
  return Number.isSafeInteger(number) && number > 0 ? number : fallback;
}

export function useInventoryListFilters() {
  const [params, update] = useInventoryQuery();
  const onPageChange = useCallback((page) => update({ page: page > 1 ? page : null }), [update]);
  const category = params.get("type") || "All";
  const search = params.get("q") || "";
  return {
    category,
    search,
    setCategory: (type) => update({ type: type === "All" ? null : type, page: null }),
    setSearch: (q) => update({ q, page: null }),
    pagination: { controlledSearch: search, controlledPage: positiveInt(params.get("page")), onPageChange },
  };
}

const SCROLL_KEY = "hrms-inventory-scroll";
const scrollPositions = new Map();
let readSavedScroll = false;

function restoreSavedScroll() {
  if (readSavedScroll) return;
  readSavedScroll = true;
  try {
    for (const [key, top] of JSON.parse(sessionStorage.getItem(SCROLL_KEY) || "[]")) {
      if (typeof key === "string" && Number.isFinite(top) && top >= 0) scrollPositions.set(key, top);
    }
  } catch { /* Scroll restoration still works in memory. */ }
}

function saveScrollPositions() {
  try {
    sessionStorage.setItem(SCROLL_KEY, JSON.stringify([...scrollPositions]));
  } catch { /* Scroll restoration still works in memory. */ }
}

export function useInventoryScroll(contentRef) {
  const { key, pathname, search } = useLocation();
  const action = useNavigationType();
  const previousPath = useRef(pathname);

  useLayoutEffect(() => {
    const documentScroller = document.scrollingElement;
    const container = contentRef.current?.closest(".content-area") || documentScroller;
    if (!container) return undefined;
    const events = container === documentScroller ? window : container;
    const entry = `${key}:${pathname}${search}`;
    restoreSavedScroll();
    const changedPath = previousPath.current !== pathname;
    previousPath.current = pathname;
    const remember = () => {
      scrollPositions.set(entry, container.scrollTop);
      if (scrollPositions.size > 100) scrollPositions.delete(scrollPositions.keys().next().value);
    };
    const dispose = () => {
      events.removeEventListener("scroll", remember);
      window.removeEventListener("pagehide", saveScrollPositions);
      saveScrollPositions();
    };
    window.addEventListener("pagehide", saveScrollPositions);
    const top = action === "POP" ? scrollPositions.get(entry) : undefined;
    if (!top) {
      if (top === 0 || action === "PUSH" || (action === "REPLACE" && changedPath)) container.scrollTop = 0;
      remember();
      events.addEventListener("scroll", remember, { passive: true });
      return dispose;
    }

    const finish = () => {
      observer.disconnect();
      clearTimeout(timer);
      window.removeEventListener("wheel", finish);
      window.removeEventListener("touchstart", finish);
      events.addEventListener("scroll", remember, { passive: true });
    };
    const restore = () => {
      if (container.scrollHeight - container.clientHeight < top) return;
      container.scrollTop = top;
      finish();
    };
    const observer = new ResizeObserver(restore);
    const timer = setTimeout(finish, 3000);
    observer.observe(contentRef.current || document.body);
    window.addEventListener("wheel", finish, { once: true, passive: true });
    window.addEventListener("touchstart", finish, { once: true, passive: true });
    restore();
    return () => {
      finish();
      dispose();
    };
  }, [key, pathname, search, action, contentRef]);
}
