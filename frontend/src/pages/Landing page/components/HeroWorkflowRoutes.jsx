import { useLayoutEffect, useRef } from "react";

const SWEEP_MS = 600;
const COMPLETION_MS = 350;
const RESPONSE_MS = 360;
const FIRST_SWEEP_AT = 100;

const HANDOFFS = [
  { id: "request", start: FIRST_SWEEP_AT + SWEEP_MS, duration: 680 },
  { id: "assignment", start: FIRST_SWEEP_AT + SWEEP_MS * 2 + 680, duration: 820 },
];
const SWEEP_STARTS = [
  FIRST_SWEEP_AT,
  ...HANDOFFS.map(({ start, duration }) => start + duration),
];
const COMPLETE_AT = SWEEP_STARTS.at(-1) + SWEEP_MS;

function setCardActivation(layer, age, completionAge, fromRight = false) {
  const sweeping = age >= 0 && age < SWEEP_MS;
  if (sweeping) {
    const progress = age / SWEEP_MS;
    const position = progress * progress * (3 - 2 * progress);
    const offset = position * 100 - 50;
    layer.style.setProperty("--lp-sweep-x", `${fromRight ? -offset : offset}%`);
  }
  layer.style.setProperty("--lp-sweep-opacity", sweeping ? Math.min(1, age / 80) : 0);
  const receipt = age >= 0 && age <= SWEEP_MS ? Math.sin(Math.PI * age / SWEEP_MS) : 0;
  layer.style.setProperty("--lp-receipt-opacity", receipt * .75);

  const completing = completionAge >= 0 && completionAge < COMPLETION_MS;
  layer.style.setProperty("--lp-completion-opacity",
    completing ? Math.sin(completionAge / COMPLETION_MS * Math.PI) * .65 : 0);
}

function place(circle, point, opacity) {
  circle.setAttribute("cx", point.x);
  circle.setAttribute("cy", point.y);
  circle.style.opacity = opacity;
}

function flash(elapsed, arrival) {
  const age = elapsed - arrival;
  if (age < 0 || age >= RESPONSE_MS) return 0;
  return Math.min(age / 70, (RESPONSE_MS - age) / 190, 1);
}

function connectCards([offer, onboarding, laptop]) {
  const midY = (card) => (card.top + card.bottom) / 2;
  const first = { x: offer.right, y: midY(offer) };
  const reviewIn = { x: onboarding.left, y: midY(onboarding) };
  const reviewOut = { x: onboarding.right, y: midY(onboarding) };
  const last = { x: laptop.right, y: midY(laptop) };

  const upperBend = (reviewIn.x - first.x) * .42;
  // A single bow uses the open space to the right of both cards.
  const rightBend = Math.max(reviewOut.x, last.x) + 24;

  return [
    {
      start: first,
      end: reviewIn,
      curve: `M${first.x} ${first.y} C${first.x + upperBend} ${first.y} ${reviewIn.x - upperBend} ${reviewIn.y} ${reviewIn.x} ${reviewIn.y}`,
    },
    {
      start: reviewOut,
      end: last,
      curve: `M${reviewOut.x} ${reviewOut.y} C${rightBend} ${reviewOut.y} ${rightBend} ${last.y} ${last.x} ${last.y}`,
    },
  ];
}

export function HeroWorkflowRoutes({ running, storyId }) {
  const ref = useRef(null);

  useLayoutEffect(() => {
    const svg = ref.current;
    const stage = svg.parentElement;
    const cards = [...stage.querySelectorAll(".lp-preview-orbit")];
    const nodes = [...stage.querySelectorAll(".lp-path-dot")];
    const layers = cards.map((card) => card.querySelector(".lp-orbit-activation"));
    const connectors = [...svg.querySelectorAll("[data-handoff]")].map((group) => ({
      group,
      path: group.querySelector("path"),
      signal: group.querySelector(".lp-circuit-packet"),
      trail: group.querySelector(".lp-circuit-trail"),
      departure: group.querySelector(".lp-circuit-departure"),
      arrival: group.querySelector(".lp-circuit-arrival"),
    }));
    SWEEP_STARTS.forEach((time, i) => {
      cards[i].style.setProperty("--lp-receipt-delay", `${time}ms`);
      nodes[i].style.setProperty("--lp-receipt-delay", `${time}ms`);
    });

    let frame = 0;
    let started;

    const draw = (now) => {
      frame = 0;
      started ??= now;
      const elapsed = now - started;
      const matrix = svg.getScreenCTM()?.inverse();
      if (!matrix) return;
      const project = (x, y) => new DOMPoint(x, y).matrixTransform(matrix);
      const mobile = cards[0].offsetWidth === 0;
      let routes;

      if (mobile) {
        // On mobile the cards are hidden. Deliver the same two handoffs along the existing rail.
        const points = nodes.map((node) => {
          const bounds = node.getBoundingClientRect();
          return project((bounds.left + bounds.right) / 2, (bounds.top + bounds.bottom) / 2);
        });
        routes = points.slice(0, -1).map((start, i) => {
          const end = points[i + 1];
          return { start, end, curve: `M${start.x} ${start.y} L${end.x} ${end.y}` };
        });
      } else {
        routes = connectCards(cards.map((card) => {
          const bounds = card.getBoundingClientRect();
          const left = project(bounds.left, bounds.top);
          const right = project(bounds.right, bounds.bottom);
          return { left: left.x, top: left.y, right: right.x, bottom: right.y };
        }));
      }

      if (!mobile) {
        layers.forEach((layer, i) => {
          const age = running ? elapsed - SWEEP_STARTS[i] : -1;
          const receivesFromRight = i === layers.length - 1;
          const completionAge = running && receivesFromRight ? elapsed - COMPLETE_AT : -1;
          setCardActivation(layer, age, completionAge, receivesFromRight);
        });
      }

      connectors.forEach(({ group, path, signal, trail, departure, arrival }, i) => {
        const { start, end, curve } = routes[i];
        const timing = HANDOFFS[i];
        group.toggleAttribute("data-rail", mobile);
        if (path.getAttribute("d") !== curve) {
          path.setAttribute("d", curve);
          trail.setAttribute("d", curve);
        }
        const phase = (elapsed - timing.start) / timing.duration;
        if (running && phase >= 0 && phase <= 1) {
          const opacity = Math.min((1 - phase) * 14, 1);
          const length = path.getTotalLength();
          const distance = length * phase;
          const tail = Math.min(distance, 18);
          trail.style.strokeDasharray = `0 ${distance - tail} ${tail} ${length + 1}`;
          trail.style.opacity = opacity * .65;
          place(signal, path.getPointAtLength(distance), opacity);
        } else {
          signal.style.opacity = 0;
          trail.style.opacity = 0;
        }
        place(departure, start, running ? flash(elapsed, timing.start) : 0);
        place(arrival, end, running ? flash(elapsed, timing.start + timing.duration) : 0);
      });

      if (running && (!mobile || elapsed < COMPLETE_AT + COMPLETION_MS)) {
        frame = requestAnimationFrame(draw);
      }
    };

    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(draw);
    };
    const observer = new ResizeObserver(schedule);
    for (const element of [stage, ...cards, ...nodes]) observer.observe(element);
    schedule();
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
      layers.forEach((layer) => setCardActivation(layer, -1, -1));
    };
  }, [running, storyId]);

  return (
    <svg ref={ref} className="lp-hero-circuit" aria-hidden="true">
      {HANDOFFS.map(({ id }) => (
        <g key={id} data-handoff={id}>
          <path className="lp-circuit-base" />
          <path className="lp-circuit-trail" />
          <circle className="lp-circuit-departure" r="4" />
          <circle className="lp-circuit-arrival" r="4" />
          <circle className="lp-circuit-packet" r="2.6" />
        </g>
      ))}
    </svg>
  );
}
