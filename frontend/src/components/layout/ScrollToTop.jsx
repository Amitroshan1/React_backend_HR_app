import { useEffect, useRef } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { scrollAppToTop } from '../../utils/scrollToTop';

/**
 * Resets scroll position when the route changes (pathname, query, or hash).
 */
export function ScrollToTop() {
  const { pathname, search, hash } = useLocation();
  const navigate = useNavigate();
  const initialLandingReload = useRef(
    pathname === "/" && window.performance.getEntriesByType("navigation")[0]?.type === "reload"
  );

  useEffect(() => {
    if (initialLandingReload.current && pathname === "/" && hash) {
      scrollAppToTop();
      navigate({ pathname, search, hash: "" }, { replace: true });
      return undefined;
    }
    initialLandingReload.current = false;

    if (typeof window !== 'undefined' && 'scrollRestoration' in window.history) {
      window.history.scrollRestoration = 'manual';
    }
  }, []);

  useEffect(() => {
    if (pathname === "/it/inventory" || pathname.startsWith("/it/inventory/")) return undefined;

    // Landing hash links (e.g. /#contact from About us) should land on the section
    if (pathname === "/" && hash) {
      const id = hash.replace(/^#/, "");
      const timers = [50, 200, 400].map((ms) =>
        window.setTimeout(() => {
          document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
        }, ms)
      );
      return () => timers.forEach((t) => window.clearTimeout(t));
    }

    scrollAppToTop();

    const raf = requestAnimationFrame(() => scrollAppToTop());
    const t1 = window.setTimeout(() => scrollAppToTop(), 50);
    const t2 = window.setTimeout(() => scrollAppToTop(), 200);

    return () => {
      cancelAnimationFrame(raf);
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, [pathname, search, hash, navigate]);

  return null;
}
