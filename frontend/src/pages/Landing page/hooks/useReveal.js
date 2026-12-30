import { useEffect, useRef, useState, useSyncExternalStore } from "react";

export const REVEAL_EASE = "cubic-bezier(0.2, 0.7, 0.2, 1)";

export function prefersReducedMotion() {
  if (typeof window === "undefined") return false;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function subscribeToMotionPreference(onChange) {
  const query = window.matchMedia("(prefers-reduced-motion: reduce)");
  query.addEventListener("change", onChange);
  return () => query.removeEventListener("change", onChange);
}

export function useReducedMotion() {
  return useSyncExternalStore(subscribeToMotionPreference, prefersReducedMotion, () => false);
}

function shouldRevealImmediately() {
  if (typeof window === "undefined") return false;
  if (typeof IntersectionObserver === "undefined") return true;
  return prefersReducedMotion();
}

/**
 * Viewport reveal. Each element enters once by default. Respects prefers-reduced-motion.
 */
export function useReveal({
  threshold = 0.12,
  rootMargin = "0px 0px -8% 0px",
  once = true,
} = {}) {
  const ref = useRef(null);
  const [visible, setVisible] = useState(shouldRevealImmediately);

  useEffect(() => {
    if (shouldRevealImmediately()) return undefined;

    const el = ref.current;
    if (!el) return undefined;

    const io = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setVisible(true);
          if (once) io.disconnect();
          return;
        }
        // Reset only when mostly off-screen so mid-scroll doesn't flicker
        if (!once) {
          const { top, bottom } = entry.boundingClientRect;
          const vh = window.innerHeight || 0;
          if (bottom < 40 || top > vh - 40) setVisible(false);
        }
      },
      { threshold, rootMargin }
    );

    io.observe(el);
    return () => io.disconnect();
  }, [threshold, rootMargin, once]);

  return [ref, visible];
}

/**
 * Mount-triggered hero entrance. Returns true after first paint so CSS
 * stagger transitions can run. Instantly true when reduced motion is on.
 */
export function useHeroEntrance() {
  const [ready, setReady] = useState(shouldRevealImmediately);

  useEffect(() => {
    if (ready) return undefined;
    let raf2 = 0;
    const raf1 = requestAnimationFrame(() => {
      raf2 = requestAnimationFrame(() => setReady(true));
    });
    return () => {
      cancelAnimationFrame(raf1);
      cancelAnimationFrame(raf2);
    };
  }, [ready]);

  return ready;
}

const POINTER_SPRING = { stiffness: 260, damping: 32, maxStep: 1 / 120 };

export function usePointerMotion(ref, enabled = true) {
  useEffect(() => {
    const root = ref.current;
    if (!root || !enabled) return undefined;
    const preference = window.matchMedia("(hover: hover) and (pointer: fine) and (prefers-reduced-motion: no-preference)");
    const targets = new Map();
    let frame = 0;

    let lastFrame = 0;
    const draw = (now) => {
      frame = 0;
      const elapsed = lastFrame ? Math.min((now - lastFrame) / 1000, .032) : 1 / 60;
      lastFrame = now;
      const steps = Math.max(1, Math.ceil(elapsed / POINTER_SPRING.maxStep));
      const dt = elapsed / steps;
      let unsettled = false;
      for (const [element, state] of targets) {
        for (let step = 0; step < steps; step += 1) {
          state.vx += ((state.tx - state.x) * POINTER_SPRING.stiffness - state.vx * POINTER_SPRING.damping) * dt;
          state.vy += ((state.ty - state.y) * POINTER_SPRING.stiffness - state.vy * POINTER_SPRING.damping) * dt;
          state.x += state.vx * dt;
          state.y += state.vy * dt;
        }
        const moving = Math.hypot(state.tx - state.x, state.ty - state.y) > .002
          || Math.hypot(state.vx, state.vy) > .012;
        if (!moving) Object.assign(state, { x: state.tx, y: state.ty, vx: 0, vy: 0 });
        element.style.setProperty("--lp-mx", state.x.toFixed(3));
        element.style.setProperty("--lp-my", state.y.toFixed(3));
        unsettled ||= moving;
        if (!moving && !state.active) targets.delete(element);
      }
      if (unsettled) frame = requestAnimationFrame(draw);
      else lastFrame = 0;
    };

    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(draw);
    };
    const release = (element, state) => {
      delete element.dataset.motionActive;
      Object.assign(state, { tx: 0, ty: 0, active: false });
    };
    const reset = () => {
      for (const [element, state] of targets) release(element, state);
      schedule();
    };
    const move = (event) => {
      if (!preference.matches || event.pointerType !== "mouse") return;
      let element = event.target.closest("[data-pointer-motion]");
      const hovered = new Set();
      while (element && root.contains(element)) {
        const rect = element.getBoundingClientRect();
        const clamp = (n) => Math.max(-1, Math.min(1, n));
        const tx = clamp((event.clientX - rect.left) / rect.width * 2 - 1);
        const ty = clamp((event.clientY - rect.top) / rect.height * 2 - 1);
        const state = targets.get(element) || { x: 0, y: 0, vx: 0, vy: 0 };
        Object.assign(state, { tx, ty, active: true });
        targets.set(element, state);
        hovered.add(element);
        element.dataset.motionActive = "true";
        element = element.parentElement?.closest("[data-pointer-motion]");
      }
      for (const [target, state] of targets) if (!hovered.has(target) && state.active) release(target, state);
      schedule();
    };

    root.addEventListener("pointermove", move, { passive: true });
    root.addEventListener("pointerleave", reset);
    root.addEventListener("pointercancel", reset);
    preference.addEventListener("change", reset);
    return () => {
      root.removeEventListener("pointermove", move);
      root.removeEventListener("pointerleave", reset);
      root.removeEventListener("pointercancel", reset);
      preference.removeEventListener("change", reset);
      cancelAnimationFrame(frame);
      for (const element of targets.keys()) {
        delete element.dataset.motionActive;
        element.style.removeProperty("--lp-mx");
        element.style.removeProperty("--lp-my");
      }
    };
  }, [ref, enabled]);
}

/**
 * Continuous in-view flag (does not disconnect). Useful for scroll emphasis.
 */
export function useInView({
  threshold = 0.35,
  rootMargin = "-18% 0px -18% 0px",
} = {}) {
  const ref = useRef(null);
  const [inView, setInView] = useState(shouldRevealImmediately);

  useEffect(() => {
    if (typeof IntersectionObserver === "undefined") return undefined;
    const el = ref.current;
    if (!el) return undefined;

    const io = new IntersectionObserver(
      ([entry]) => setInView(entry.isIntersecting),
      { threshold, rootMargin }
    );
    io.observe(el);
    return () => io.disconnect();
  }, [threshold, rootMargin]);

  return [ref, inView];
}

/**
 * Update a scene's CSS progress on the next browser frame, without rerendering React.
 * Without JavaScript or with reduced motion, styles use their final, readable state.
 */
export function useScrollScene({ pinned = false, onStageChange, onProgress, finishAt } = {}) {
  const ref = useRef(null);

  useEffect(() => {
    const scene = ref.current;
    if (!scene) return undefined;

    const preference = window.matchMedia("(prefers-reduced-motion: reduce)");
    let frame = 0;
    let activeStage = -1;
    let lastProgress;

    const update = () => {
      frame = 0;
      if (preference.matches) {
        lastProgress = undefined;
        scene.style.removeProperty("--lp-progress");
        delete scene.dataset.scrollReady;
        return;
      }

      if (pinned && !scene.dataset.scrollReady) scene.dataset.scrollReady = "true";
      const rect = scene.getBoundingClientRect();
      const viewport = window.innerHeight;
      const stage = pinned ? scene.firstElementChild : null;
      const pinTop = stage ? parseFloat(getComputedStyle(stage).top) : NaN;
      const distance = Number.isFinite(pinTop) ? rect.height - stage.offsetHeight : 0;
      const entry = viewport * 0.92;
      const scrollRange = finishAt == null
        ? rect.height * 0.65 + viewport * 0.25
        : entry - viewport * finishAt;
      const progress = distance > 0
        ? (pinTop - rect.top) / distance
        : (entry - rect.top) / scrollRange;

      const clamped = Math.min(1, Math.max(0, progress));
      // Brief holds make each fully aligned workflow readable while scrolling.
      const step = Math.min(2, Math.floor(clamped * 3));
      const travel = Math.min(1, Math.max(0, (clamped * 3 - step - 0.15) / 0.7));
      const staged = (step + travel * travel * (3 - 2 * travel)) / 3;
      const nextProgress = Number((distance > 0 ? staged : clamped).toFixed(4));
      if (nextProgress !== lastProgress) {
        lastProgress = nextProgress;
        scene.style.setProperty("--lp-progress", nextProgress);
        onProgress?.(nextProgress);
      }
      if (distance > 0 && onStageChange) {
        const nextStage = Math.round(staged * 3);
        if (nextStage !== activeStage) {
          activeStage = nextStage;
          onStageChange(nextStage);
        }
      }
    };

    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(update);
    };

    schedule();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    preference.addEventListener("change", schedule);
    return () => {
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      preference.removeEventListener("change", schedule);
      cancelAnimationFrame(frame);
      delete scene.dataset.scrollReady;
      scene.style.removeProperty("--lp-progress");
    };
  }, [pinned, onStageChange, onProgress, finishAt]);

  return ref;
}
