import { useEffect, useLayoutEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useUser } from "../../components/layout/UserContext";
import { postLoginHomePath, userFromAccessToken } from "../../utils/planFeatures";
import { getAccessToken, hasSignedInHint } from "../../utils/authSession";
import { useInView, useReducedMotion } from "./hooks/useReveal";
import { Navbar } from "./components/Navbar";
import { HeroSection } from "./components/HeroSection";
import { PlatformSection } from "./components/PlatformSection";
import { RoleTourSection } from "./components/RoleTourSection";
import { WorkflowsSection } from "./components/WorkflowsSection";
import { CapabilitiesSection } from "./components/CapabilitiesSection";
import { SecuritySection } from "./components/SecuritySection";
import { PlansSection } from "./components/PlansSection";
import { FaqSection } from "./components/FaqSection";
import { ContactSection } from "./components/ContactSection";
import { LandingFooter } from "./components/LandingFooter";
import { SignInModal, readLandingSessionMessage } from "./components/SignInModal";
import "./styles/landing.css";
import "./styles/HomePalette.css";
import "./styles/ProductStories.css";
import "./styles/Showcase.css";

const CONNECTIONS = [
  ["Employee record", "Profile updated", "M130 65 H176 Q222 65 247 124 T306 158"],
  ["Team approvals", "Leave approved", "M132 160 H306"],
  ["Payroll review", "Payable days ready", "M154 261 H176 Q222 261 247 198 T306 162"],
];
const startPacket = (motion) => motion?.beginElement();
const SIGNAL_TRAVEL_MS = 1050;
const AUTOMATIC_TRAVEL_MS = 1150;
const CONNECTION_CYCLE_MS = 3000;

function useConvergenceHover(ref, visible) {
  const [signal, setSignal] = useState(null);

  useEffect(() => {
    const section = ref.current;
    if (!section || !visible) return undefined;
    const media = matchMedia("(hover: hover) and (pointer: fine) and (prefers-reduced-motion: no-preference)");
    const heading = section.querySelector("h2");
    const lines = [...heading.querySelectorAll(".lp-connection-line")];
    const diagram = section.querySelector(".ps-convergence-diagram");
    const core = diagram.querySelector("[data-platform]");
    const employee = diagram.querySelector('[data-connection="0"]');
    const neutral = { tiltX: 0, tiltY: 0, magneticX: 0, magneticY: 0, magneticZ: 0 };
    const current = { x: 0, y: 0, ...neutral };
    const target = { ...current };
    let lineOffsets = [];
    let frame = 0;
    let timer = 0;
    let sequence = 0;
    let hovered = null;

    const paint = () => {
      frame = 0;
      let moving = false;
      for (const axis of Object.keys(current)) {
        const delta = target[axis] - current[axis];
        current[axis] += Math.abs(delta) < 0.06 ? delta : delta * 0.19;
        moving ||= Math.abs(delta) >= 0.06;
      }
      section.style.setProperty("--ps-pointer-x", `${current.x}px`);
      section.style.setProperty("--ps-pointer-y", `${current.y}px`);
      core.style.setProperty("--ps-tilt-x", `${current.tiltX}deg`);
      core.style.setProperty("--ps-tilt-y", `${current.tiltY}deg`);
      core.style.setProperty("--ps-shadow-x", `${-current.tiltY * 0.7}px`);
      core.style.setProperty("--ps-shadow-y", `${18 + current.tiltX * 0.5}px`);
      employee.style.setProperty("--ps-magnetic-x", `${current.magneticX}px`);
      employee.style.setProperty("--ps-magnetic-y", `${current.magneticY}px`);
      employee.style.setProperty("--ps-magnetic-z", `${current.magneticZ}px`);
      lines.forEach((line, i) => {
        if (!lineOffsets[i]) return;
        line.style.setProperty("--ps-text-x", `${current.x - lineOffsets[i].x}px`);
        line.style.setProperty("--ps-text-y", `${current.y - lineOffsets[i].y}px`);
      });
      if (moving) frame = requestAnimationFrame(paint);
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(paint);
    };
    const reset = () => {
      delete section.dataset.pointer;
      delete heading.dataset.lit;
      if (hovered) delete hovered.dataset.engaged;
      hovered = null;
      Object.assign(target, neutral);
      schedule();
    };
    const stop = () => {
      reset();
      clearTimeout(timer);
      setSignal(null);
    };
    const move = (event) => {
      if (!media.matches || event.pointerType !== "mouse") return;
      const bounds = section.getBoundingClientRect();
      target.x = event.clientX - bounds.left;
      target.y = event.clientY - bounds.top;
      if (!section.dataset.pointer) Object.assign(current, { x: target.x, y: target.y });
      section.dataset.pointer = "true";
      const overHeading = heading.contains(event.target);
      if (overHeading) {
        heading.dataset.lit = "true";
        lineOffsets = lines.map((line) => {
          const rect = line.getBoundingClientRect();
          return { x: rect.left - bounds.left, y: rect.top - bounds.top };
        });
      } else {
        delete heading.dataset.lit;
      }
      const next = event.target.closest("[data-connection], [data-platform]");
      if (next !== hovered) {
        if (hovered) delete hovered.dataset.engaged;
        hovered = next;
        if (next) {
          next.dataset.engaged = "true";
          const isCore = next === core;
          const routes = isCore ? CONNECTIONS : [CONNECTIONS[Number(next.dataset.connection)]];
          const paths = routes.map(([, , path]) => path);
          const payroll = next.dataset.connection === "2";
          const delay = isCore || payroll ? 200 : 0;
          clearTimeout(timer);
          setSignal({ id: ++sequence, paths, payroll, arrival: SIGNAL_TRAVEL_MS + delay });
          timer = window.setTimeout(() => setSignal(null), SIGNAL_TRAVEL_MS + delay + 650);
        }
      }
      Object.assign(target, neutral);
      if (next === core || next === employee) {
        const rect = next.getBoundingClientRect();
        const dx = Math.max(-1, Math.min(1, (event.clientX - rect.left) / rect.width * 2 - 1));
        const dy = Math.max(-1, Math.min(1, (event.clientY - rect.top) / rect.height * 2 - 1));
        if (next === core) Object.assign(target, { tiltX: -dy * 13, tiltY: dx * 15 });
        else Object.assign(target, { magneticX: dx * 7, magneticY: dy * 5, magneticZ: 18 });
      }
      schedule();
    };

    section.addEventListener("pointermove", move, { passive: true });
    section.addEventListener("pointerleave", reset);
    section.addEventListener("pointercancel", stop);
    media.addEventListener("change", stop);
    return () => {
      section.removeEventListener("pointermove", move);
      section.removeEventListener("pointerleave", reset);
      section.removeEventListener("pointercancel", stop);
      media.removeEventListener("change", stop);
      clearTimeout(timer);
      reset();
      cancelAnimationFrame(frame);
      setSignal(null);
    };
  }, [ref, visible]);

  return visible ? signal : null;
}

export const HomePage = () => {
  const navigate = useNavigate();
  const [taglineRef, taglineVisible] = useInView({ threshold: 0.2, rootMargin: "0px" });
  const reduce = useReducedMotion();
  const hoverSignal = useConvergenceHover(taglineRef, taglineVisible);
  const [connection, setConnection] = useState(0);
  const [receivedStatus, setReceivedStatus] = useState(null);
  const { userData, loadingUser } = useUser();
  const [sessionBoot] = useState(() => {
    const message = typeof window !== "undefined" ? readLandingSessionMessage() : "";
    return { open: Boolean(message), error: message };
  });
  const [signInOpen, setSignInOpen] = useState(sessionBoot.open);
  const [sessionError, setSessionError] = useState(sessionBoot.error);

  useLayoutEffect(() => {
    document.documentElement.classList.add("lp-motion-ready");
    return () => document.documentElement.classList.remove("lp-motion-ready");
  }, []);

  useEffect(() => {
    if (!taglineVisible || reduce) return undefined;
    const timer = window.setInterval(() => {
      if (!document.hidden) setConnection((index) => (index + 1) % CONNECTIONS.length);
    }, CONNECTION_CYCLE_MS);
    return () => window.clearInterval(timer);
  }, [taglineVisible, reduce]);

  useEffect(() => {
    if (!taglineVisible || reduce) return undefined;
    const arrival = window.setTimeout(() => setReceivedStatus(CONNECTIONS[connection][1]), AUTOMATIC_TRAVEL_MS);
    const settle = window.setTimeout(() => setReceivedStatus(null), 2640);
    return () => {
      window.clearTimeout(arrival);
      window.clearTimeout(settle);
      setReceivedStatus(null);
    };
  }, [connection, taglineVisible, reduce]);

  useEffect(() => {
    if (!hasSignedInHint() || loadingUser) return;
    const fromTok = userFromAccessToken(getAccessToken());
    const landingUser = {
      ...(userData.user || {}),
      emp_type: userData.user?.emp_type || fromTok.emp_type,
      tenant_id: userData.user?.tenant_id || fromTok.tenant_id,
    };
    navigate(postLoginHomePath(landingUser), { replace: true });
  }, [loadingUser, navigate, userData.user]);

  const openSignIn = () => {
    setSignInOpen(true);
  };

  if (typeof window !== "undefined" && hasSignedInHint()) {
    return (
      <p className="landing-workspace-status" role="status">
        Opening your workspace…
      </p>
    );
  }

  return (
    <div className="landing-page lp-home-palette">
      <Navbar onSignIn={openSignIn} />
      <main>
        <div id="home">
          <HeroSection onSignIn={openSignIn} />
        </div>
        <PlatformSection />
        <div className="lp-product-stories">
        <CapabilitiesSection />
        <section ref={taglineRef} className="lp-section lp-connection-tagline ps-convergence" aria-labelledby="lp-connection-title"
          data-visible={taglineVisible && !reduce && !reduce} data-transmitting={Boolean(hoverSignal)} style={{ "--ps-auto-travel": `${AUTOMATIC_TRAVEL_MS}ms`, "--ps-cycle": `${CONNECTION_CYCLE_MS}ms`, "--ps-travel": `${SIGNAL_TRAVEL_MS}ms` }}>
          <div className="ps-convergence-diagram">
            <svg viewBox="0 0 600 320" preserveAspectRatio="none" aria-hidden="true">
              {CONNECTIONS.map(([label, , path]) => <path key={label} d={path} />)}
              {taglineVisible && !reduce && (
                <g key={connection} className="ps-convergence-flow">
                  <path d={CONNECTIONS[connection][2]} pathLength="1" />
                  <circle r="6">
                    <animateMotion ref={startPacket} begin="indefinite" dur={`${AUTOMATIC_TRAVEL_MS}ms`} path={CONNECTIONS[connection][2]} fill="freeze" />
                  </circle>
                </g>
              )}
              {hoverSignal && (
                <g key={hoverSignal.id} className="ps-convergence-hover-flow">
                  {hoverSignal.paths.map((path, index) => (
                    <g key={path} style={{ "--ps-route-delay": `${index * 100}ms` }}>
                      <path d={path} pathLength="1" />
                      {Array.from({ length: hoverSignal.payroll ? 3 : 1 }, (_, packet) => {
                        const delay = (index + packet) * 100;
                        return <circle key={packet} r={hoverSignal.payroll ? 3.6 : 5} style={{ "--ps-packet-delay": `${delay}ms` }}>
                          <animateMotion
                            ref={(motion) => {
                              if (!motion || motion.dataset.started) return;
                              motion.dataset.started = "true";
                              motion.beginElementAt?.(delay / 1000);
                            }}
                            begin="indefinite" dur={`${SIGNAL_TRAVEL_MS}ms`} path={path} fill="freeze"
                          />
                        </circle>;
                      })}
                    </g>
                  ))}
                </g>
              )}
            </svg>
            {CONNECTIONS.map(([label, outcome], index) => (
              <span key={label} className={`ps-convergence-source ps-source-${index}`} data-connection={index}>
                <span className="ps-convergence-source-face"><small>{label}</small><strong>{outcome}</strong></span>
              </span>
            ))}
            <div className="ps-convergence-target" data-platform data-received={Boolean(receivedStatus)}>
              <div className="ps-convergence-tilt">
                <div className="ps-convergence-core"><span /><span />
                  <strong>SaffoPeople<small>{receivedStatus || "Connected workspace"}</small></strong>
                  {taglineVisible && !reduce && <i key={connection} aria-hidden="true" />}
                  {hoverSignal && <i key={`hover-${hoverSignal.id}`} className="ps-convergence-receipt"
                    style={{ "--ps-arrival": `${hoverSignal.arrival}ms` }} aria-hidden="true" />}
                </div>
              </div>
            </div>
          </div>
          <h2 className="lp-wrap" id="lp-connection-title" aria-label="Your people. Your processes. Connected in one place.">
            {["Your people.", "Your processes.", "Connected in one place."].map((line, row) => (
              <span className="lp-connection-line" key={line} data-text={line} style={{ "--ps-line-index": row }} aria-hidden="true">{line}{" "}</span>
            ))}
          </h2>
        </section>
        <SecuritySection />
        <RoleTourSection />
        <WorkflowsSection />
        <PlansSection />
        <FaqSection />
        <ContactSection />
        </div>
      </main>
      <LandingFooter />
      <SignInModal
        open={signInOpen}
        onClose={() => {
          setSignInOpen(false);
          setSessionError("");
        }}
        initialError={sessionError}
      />
    </div>
  );
};
