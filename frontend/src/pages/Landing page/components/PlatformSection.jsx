import { createElement, useCallback, useEffect, useRef, useId, useState } from "react";
import { ArrowRight, Check, RotateCcw, BriefcaseBusiness, CalendarDays, ClipboardCheck, Landmark, Laptop, ReceiptText, UsersRound, Wallet } from "lucide-react";
import { useInView, usePointerMotion, useReducedMotion, useReveal, useScrollScene } from "../hooks/useReveal";
import "../styles/PlatformSection.css";

const MODULES = [
  {
    id: "hiring", label: "Recruitment", icon: BriefcaseBusiness,
    title: "From candidate to colleague.",
    text: "HR screens candidates for an open role, sends offers for online acceptance and creates employee records after acceptance. Once onboarding is approved, IT can receive the asset assignment request for the new employee.",
    preview: "Candidate pipeline", subject: "Leena Rao", detail: "Product Designer · Design · Full-time",
    action: "Advance candidate",
    stages: [
      ["Screening", "HR", "Review the application before moving to interviews."],
      ["Interview", "HR", "Prepare an offer after the interview."],
      ["Offer sent", "Candidate", "Review and accept the offer online."],
      ["Offer accepted", "HR", "Approve onboarding and hand off the device request to IT."],
      ["Hired", "IT", "Device request is ready for IT allocation."],
    ],
    facts: [
      ["Offer letter", ["Not sent", "Not sent", "Sent", "Accepted online", "Accepted online"]],
      ["Onboarding", ["Not started", "Not started", "Awaiting acceptance", "Ready for HR", "Employee record created"]],
      ["IT handoff", ["Pending hire", "Pending hire", "Pending hire", "Pending onboarding", "Asset request ready"]],
    ],
  },
  {
    id: "attendance", label: "Attendance & leave", icon: CalendarDays,
    title: "Start with an accurate workday.",
    text: "Employees record their hours and request corrections when a punch is missing. Managers or authorised HR reviewers check the request, and an approved correction updates the attendance record used in payable-day review.",
    preview: "Attendance record", subject: "Mira Sen · SP-024", detail: "Operations · Monday, 14 September 2026",
    action: "Advance correction",
    stages: [
      ["Missed punch", "Employee", "Submit the missing clock-out time."],
      ["Correction submitted", "Employee", "The assigned reviewer checks the requested punch."],
      ["Under review", "Manager", "Confirm the corrected time before payroll locks."],
      ["Approved", "Manager", "The corrected punch is available for attendance and payroll review."],
    ],
    facts: [
      ["Clock-in", "09:03"],
      ["Clock-out", ["Missing", "18:02 requested", "18:02 under review", "18:02 verified"]],
      ["Scheduled hours", "09:00–18:00"],
    ],
  },
  {
    id: "payroll", label: "Payroll & finance", icon: Wallet,
    title: "Review the numbers before payday.",
    text: "Accounts checks payable days against attendance and approved leave before preparing a payroll batch. Expense claims follow a separate verification queue. Finance records payout confirmation after approval and can use that record in monthly reconciliation.",
    plan: "Payroll processing requires Enterprise.",
    preview: "Payroll review", subject: "September 2026 payroll", detail: "Mira Sen · SP-024 · Operations",
    action: "Advance payroll review",
    metric: ["24", "payable days"],
    stages: [
      ["Payable days ready", "Accounts", "Review the attendance breakdown and approved leave."],
      ["Inputs reviewed", "Accounts", "Prepare the payroll batch for approval."],
      ["Awaiting payout", "Finance", "Record confirmation after payment is made."],
      ["Payout confirmed", "Finance", "Use the confirmed batch during monthly reconciliation."],
    ],
    facts: [
      ["Scheduled workdays", "24 days"],
      ["Approved leave", "1 paid day included"],
      ["Attendance reconciliation", ["Ready for Accounts", "Reviewed", "Reviewed", "Reviewed"]],
      ["Separate expense claim CL-109", ["Pending Accounts check", "Verified by Accounts", "Verified by Accounts", "Verified by Accounts"]],
    ],
  },
  {
    id: "employees", label: "Employee management", icon: UsersRound,
    title: "See the complete employee record.",
    text: "HR uses Employee 360 to review profiles, reporting relationships, employment documents and attendance history. The same employee record supports everyday updates and stays available to authorised HR staff when the employee moves into the archive.",
    preview: "Employee 360", subject: "Mira Sen · SP-024", detail: "Operations Associate · Operations",
    action: "Review employment file",
    initials: "MS",
    stages: [
      ["Record opened", "HR", "Open the employment documents from the employee profile."],
      ["Documents viewed", "HR", "Check the appointment letter and joining record."],
      ["On file", "HR", "The documents remain available from Employee 360."],
    ],
    facts: [
      ["Employment", "Full-time · Active"],
      ["Reporting manager", "Arjun Mehta"],
      ["Joined", "6 April 2026"],
      ["Appointment letter", ["On file", "Opened", "On file"]],
      ["Joining document", ["On file", "Ready to review", "Reviewed in example"]],
    ],
  },
  {
    id: "assets", label: "IT & inventory", icon: Laptop,
    title: "Know where every device goes.",
    text: "During onboarding, IT can assign equipment against the employee record. Employees can request returns from My Assets. IT records the physical handover and selects the return destination, so custody and available stock reflect what happened to the device.",
    plan: "IT assets and inventory require Enterprise.",
    preview: "Device assignment", subject: "Laptop LT-0142", detail: "Mira Sen · SP-024 · Operations",
    action: "Review device return",
    metric: [["11", "11", "12"], "available laptops"],
    stages: [
      ["Device assigned", "Employee", "Submit a return request from My Assets."],
      ["Return submitted", "IT", "Confirm handover before returning the laptop to stock."],
      ["Return recorded", "Inventory", "This laptop is available for another assignment."],
    ],
    facts: [
      ["Assigned on", "6 April 2026"],
      ["Current custody", ["Mira Sen · Assigned", "Mira Sen · Awaiting handover", "IT · Available"]],
      ["Return destination", ["With employee", "Stock return requested", "Available inventory"]],
    ],
  },
  {
    id: "approvals", label: "Requests & approvals", icon: ClipboardCheck,
    title: "Give every request a clear next step.",
    text: "Managers review team requests against company approval rules. Employees can follow the decision on leave and work-from-home requests, and submit attendance corrections through the attendance workflow. This example uses one manager because no second reviewer is assigned.",
    preview: "Manager approvals", subject: "Work-from-home request", detail: "Mira Sen · SP-024 · Operations",
    action: "Advance request",
    stages: [
      ["Submitted", "Employee", "The assigned manager opens the submitted request."],
      ["Under review", "Manager", "Review the date and reason against company policy."],
      ["Approved", "Manager", "The employee can see the final decision in their request history."],
    ],
    facts: [
      ["Requested date", "18 September 2026 · 1 day"],
      ["Reason", "Home internet installation"],
      ["Assigned reviewer", "Arjun Mehta · Operations Manager"],
    ],
  },
];
const SCENE_RECORDS = [
  {
    record: "Candidate pipeline", status: "Offer accepted", title: "Recruitment workflow",
    description: "Track candidates from recruitment through offer acceptance and onboarding.",
    details: ["Candidate pipeline", "Offer status", "Onboarding handoff"],
  },
  {
    record: "Attendance correction", status: "Missed punch reviewed", title: "Attendance & leave",
    description: "Manage attendance corrections, leave requests and review workflows.",
    details: ["Attendance correction", "Manager review", "Updated attendance record"],
  },
  {
    record: "Payroll review", status: "Payable days ready", title: "Payroll & finance",
    description: "Review payroll inputs and check payable days before a payroll run.",
    details: ["Attendance inputs", "Payable-day review", "Payroll readiness"],
  },
  {
    record: "Employee 360", status: "Employment details on file", title: "Employee management",
    description: "Keep employee profiles, employment details and related records organized.",
    details: ["Employee profile", "Employment information", "Document records"],
  },
  {
    record: "Laptop LT-0142", status: "Custody recorded", title: "IT asset management",
    description: "Track assigned devices, asset custody and employee equipment records.",
    details: ["Laptop LT-0142", "Asset assignment", "Custody record"],
  },
  {
    record: "Manager approvals", status: "Decision recorded", title: "Requests & approvals",
    description: "Track employee requests, assigned reviewers and approval decisions.",
    details: ["Employee request", "Manager review", "Decision record"],
  },
];

const PLATFORM_OVERVIEW = {
  title: "One connected workforce platform",
  description: "Connect hiring, employee records and everyday HR operations in one workspace.",
  icon: UsersRound,
  groups: ["People & Hiring", "Workforce Operations", "Payroll & Finance"],
};

function CentralPlatformCard({ active, onReset }) {
  const panels = [PLATFORM_OVERVIEW, ...SCENE_RECORDS.map((record, index) => ({ ...record, icon: MODULES[index].icon }))];
  const current = active === null ? 0 : active + 1;

  return (
    <div className="lp-connected-core" data-pointer-motion>
      <div className="lp-connected-core-body lp-connected-hover-face" id="lp-connected-details">
        <div className="lp-connected-core-title">
          <span aria-hidden="true" /> SaffoPeople
          <button type="button" className="lp-connected-overview" onClick={onReset}>Overview</button>
        </div>
        <div className="lp-connected-panels">
          {panels.map(({ title, description, icon, groups, details, status }, index) => (
            <div className="lp-connected-panel" key={title} data-current={index === current} aria-hidden={index !== current}>
              <div className="lp-connected-core-record">
                {createElement(icon, { size: 18, "aria-hidden": true })}
                <strong>{title}</strong>
              </div>
              <p>{description}</p>
              {groups ? (
                <ul className="lp-connected-groups">
                  {groups.map((label) => <li key={label}>{label}</li>)}
                </ul>
              ) : (
                <ol className="lp-connected-statuses">
                  {details.map((label, detailIndex) => (
                    <li key={label} style={{ "--lp-status-index": detailIndex }}>
                      <span aria-hidden="true">0{detailIndex + 1}</span>{label}
                    </li>
                  ))}
                </ol>
              )}
              {status && <small className="lp-connected-panel-status">{status}</small>}
            </div>
          ))}
        </div>
        <span className="lp-visually-hidden" role="status">{panels[current].title}</span>
      </div>
    </div>
  );
}

const Ecosystem = () => {
  const [hovered, setHovered] = useState(null);
  const [focused, setFocused] = useState(null);
  const [selected, setSelected] = useState(null);
  const active = hovered ?? focused ?? selected;
  const hoverReset = useRef(0);
  const svgRef = useRef(null);
  const hoverSignalRef = useRef(null);
  const hoverFrame = useRef(0);
  const elapsed = useRef(0);
  const [visibleRef, visible] = useInView({ threshold: 0.2, rootMargin: "0px" });
  const reduce = useReducedMotion();
  const sceneRef = useScrollScene({ finishAt: 0.36 });
  usePointerMotion(sceneRef, visible);
  const attachScene = useCallback((element) => {
    visibleRef.current = element;
    sceneRef.current = element;
  }, [visibleRef, sceneRef]);
  useEffect(() => {
    const svg = svgRef.current;
    const scene = sceneRef.current;
    if (!svg || !scene || !visible || reduce || elapsed.current >= 3650) return undefined;

    const paths = [...svg.querySelectorAll("path")].map((path) => ({ path, length: path.getTotalLength() }));
    const signal = svg.querySelector("circle");
    let frame;
    let previous;
    const update = (now) => {
      if (previous !== undefined) elapsed.current += Math.min(now - previous, 40);
      previous = now;
      const phase = Math.max(0, Math.min(3, (elapsed.current - 250) / 1100));
      const route = Math.min(2, Math.floor(phase));
      const fraction = phase - route;
      const { path, length } = paths[route];
      const point = path.getPointAtLength(length * fraction);
      signal.setAttribute("cx", point.x);
      signal.setAttribute("cy", point.y);
      svg.style.setProperty("--lp-signal-opacity", Math.min(1, fraction * 14, (1 - fraction) * 14));
      scene.style.setProperty("--lp-network-phase", phase);
      if (elapsed.current < 3650) frame = requestAnimationFrame(update);
    };
    frame = requestAnimationFrame(update);
    return () => cancelAnimationFrame(frame);
  }, [visible, reduce, sceneRef]);

  const stopHoverSignal = useCallback(() => {
    cancelAnimationFrame(hoverFrame.current);
    hoverSignalRef.current?.removeAttribute("data-travelling");
    sceneRef.current?.removeAttribute("data-hover-received");
  }, [sceneRef]);

  useEffect(() => () => clearTimeout(hoverReset.current), []);

  useEffect(() => {
    if (active === null || !visible || reduce
      || !matchMedia("(min-width: 900px) and (hover: hover) and (pointer: fine)").matches) return undefined;

    const path = svgRef.current.querySelectorAll("path")[active % 3];
    const signal = hoverSignalRef.current;
    const scene = sceneRef.current;
    const length = path.getTotalLength();
    const fromRight = active >= 3;
    let started;

    function draw(now) {
      started ??= now;
      const progress = Math.min((now - started) / 920, 1);
      const distance = length * progress * .5;
      const point = path.getPointAtLength(fromRight ? length - distance : distance);
      signal.setAttribute("cx", point.x);
      signal.setAttribute("cy", point.y);
      signal.setAttribute("data-travelling", "");
      if (progress >= .72) scene.setAttribute("data-hover-received", "");
      if (progress < 1) hoverFrame.current = requestAnimationFrame(draw);
      else signal.removeAttribute("data-travelling");
    }

    hoverFrame.current = requestAnimationFrame(draw);
    return stopHoverSignal;
  }, [active, visible, reduce, sceneRef, stopHoverSignal]);

  function resetOverview() {
    clearTimeout(hoverReset.current);
    setHovered(null);
    setFocused(null);
    setSelected(null);
  }

  return (
    <figure className="lp-connected-scene" ref={attachScene} data-network-active={visible && !reduce} aria-label="SaffoPeople connected modules and example attendance handoff">
      <div className="lp-connected-plane" data-active-route={active === null ? undefined : active % 3}>
        <svg ref={svgRef} className="lp-connected-lines" viewBox="0 0 1000 460" preserveAspectRatio="none" aria-hidden="true">
          <path pathLength="1" style={{ "--lp-route": 0 }} d="M235 74 C345 74 338 166 500 166 S655 74 765 74" />
          <path pathLength="1" style={{ "--lp-route": 1 }} d="M235 230 H765" />
          <path pathLength="1" style={{ "--lp-route": 2 }} d="M235 386 C345 386 338 296 500 296 S655 386 765 386" />
          <circle className="lp-connected-signal" cx="235" cy="230" r="6" />
          <circle ref={hoverSignalRef} className="lp-connected-hover-signal" r="4" />
        </svg>
        <CentralPlatformCard active={active} onReset={resetOverview} />
        {MODULES.map(({ id, label, icon }, index) => (
          <button key={id} type="button" className="lp-connected-module" data-current={active === index} data-pointer-motion
            aria-controls="lp-connected-details" aria-pressed={selected === index}
            onPointerEnter={(event) => {
              if (event.pointerType !== "mouse") return;
              clearTimeout(hoverReset.current);
              setHovered(index);
            }}
            onPointerLeave={(event) => {
              if (event.pointerType !== "mouse") return;
              hoverReset.current = window.setTimeout(() => setHovered(null), 125);
            }}
            onFocus={(event) => { if (event.currentTarget.matches(":focus-visible")) setFocused(index); }}
            onBlur={() => setFocused(null)}
            onClick={() => setSelected((previous) => previous === index ? null : index)} style={{
            "--lp-node-row": index % 3 + 1,
            "--lp-node-col": index < 3 ? 1 : 3,
            "--lp-node-index": index,
            "--lp-node-direction": index < 3 ? -1 : 1,
            "--lp-route": index % 3,
          }}>
            <span className="lp-connected-module-face lp-connected-hover-face">
              <span className="lp-connected-module-label">{createElement(icon, { size: 16, "aria-hidden": true })}{label}</span>
              <strong>{SCENE_RECORDS[index].record}</strong>
              <span className="lp-connected-module-status">{SCENE_RECORDS[index].status}</span>
            </span>
          </button>
        ))}
      </div>
      <figcaption>One example handoff, from a missed punch to reviewed attendance for payroll preparation.</figcaption>
    </figure>
  );
};

export const PlatformSection = () => {
  const [active, setActive] = useState(0);
  const [step, setStep] = useState(0);
  const [introRef, introVisible] = useReveal();
  const [showcaseRef, showcaseVisible] = useReveal({ threshold: 0.08 });
  const baseId = useId();
  const selected = MODULES[active];
  const SelectedIcon = selected.icon;
  const [currentStatus, actor, next] = selected.stages[step];
  const complete = step === selected.stages.length - 1;

  function selectModule(index) {
    if (index === active) return;
    setActive(index);
    setStep(0);
  }

  function handleTabKey(event, index) {
    const destinations = {
      ArrowRight: (index + 1) % MODULES.length,
      ArrowLeft: (index + MODULES.length - 1) % MODULES.length,
      Home: 0,
      End: MODULES.length - 1,
    };
    if (!Object.hasOwn(destinations, event.key)) return;
    event.preventDefault();
    const next = destinations[event.key];
    selectModule(next);
    document.getElementById(`${baseId}-tab-${next}`)?.focus();
  }

  return (
    <section className="lp-section lp-feature-studio" id="platform" aria-labelledby="lp-platform-title">
      <div className="lp-wrap lp-wide">
        <header ref={introRef} className={`lp-studio-intro lp-reveal ${introVisible ? "lp-in" : ""}`}>
          <p className="lp-studio-kicker">The connected platform</p>
          <h2 id="lp-platform-title">One workforce. <em>One connected platform.</em></h2>
          <div>
            <p className="lp-studio-summary">Manage hiring, attendance, and payroll in one workspace.</p>
            <ul className="lp-studio-integrations" aria-label="Payroll and finance integrations">
              <li><Landmark size={17} aria-hidden="true" /> Bank integration</li>
              <li><ReceiptText size={17} aria-hidden="true" /> Tally integration</li>
            </ul>
          </div>
        </header>

        <Ecosystem />

        <header className="lp-studio-heading" id="product-studio">
          <h3>Try a product workflow</h3>
          <p>Choose a module and advance an example record. The examples use synthetic data.</p>
        </header>

        <div ref={showcaseRef} className={`lp-studio-frame lp-reveal lp-delay-1 ${showcaseVisible ? "lp-in" : ""}`}>
          <div className="lp-studio-tabs" role="tablist" aria-label="Feature modules" style={{ "--studio-tab-index": active }}>
            {MODULES.map(({ id, label, icon }, index) => (
              <button key={id} type="button" role="tab" id={`${baseId}-tab-${index}`}
                aria-selected={active === index} aria-controls={`${baseId}-panel-${index}`}
                tabIndex={active === index ? 0 : -1} onClick={() => selectModule(index)}
                onKeyDown={(event) => handleTabKey(event, index)}>
                {createElement(icon, { size: 17, "aria-hidden": true })}{label}
              </button>
            ))}
          </div>

          {MODULES.map((module, index) => (
            <div key={module.id} id={`${baseId}-panel-${index}`} role="tabpanel"
              aria-labelledby={`${baseId}-tab-${index}`} hidden={active !== index}>
              {active === index && (
                <div className={`lp-studio-scene lp-studio-${selected.id}`}>
                  <div className="lp-studio-story">
                    <h3>{selected.title}</h3>
                    <p>{selected.text}</p>
                    {selected.plan && <p className="lp-studio-plan">{selected.plan}</p>}
                  </div>
                  <figure className="lp-studio-preview" data-complete={complete}>
                    <figcaption><strong>{selected.preview}</strong><span>Example data</span></figcaption>
                    <div className="lp-studio-record">
                      <span className="lp-studio-record-icon" aria-hidden="true">
                        {selected.initials || <SelectedIcon size={24} />}
                      </span>
                      <div><strong>{selected.subject}</strong><span>{selected.detail}</span></div>
                      {selected.metric && (
                        <p className="lp-studio-metric">
                          <strong key={Array.isArray(selected.metric[0]) ? selected.metric[0][step] : selected.metric[0]}>
                            {Array.isArray(selected.metric[0]) ? selected.metric[0][step] : selected.metric[0]}
                          </strong>
                          <span>{selected.metric[1]}</span>
                        </p>
                      )}
                    </div>
                    <ol className="lp-studio-track" aria-label="Workflow stages">
                      {selected.stages.map(([status], index) => (
                        <li key={status} aria-current={step === index ? "step" : undefined} data-done={index < step}>
                          {status}
                        </li>
                      ))}
                    </ol>
                    <dl className="lp-studio-rows">
                      {selected.facts.map(([label, values]) => {
                        const value = Array.isArray(values) ? values[step] : values;
                        return <div key={label}><dt>{label}</dt><dd><span key={value}>{value}</span></dd></div>;
                      })}
                    </dl>
                    <div className="lp-studio-outcome" role="status">
                      <div key={step}>
                        <strong className="lp-studio-state" data-complete={complete}>
                          {complete && <Check size={14} aria-hidden="true" />}{currentStatus} · {actor}
                        </strong>
                        <p>{next}</p>
                      </div>
                    </div>
                    <div className="lp-studio-controls">
                      <button type="button" className="lp-btn lp-btn-primary" disabled={complete}
                        onClick={() => setStep((previous) => Math.min(previous + 1, selected.stages.length - 1))}>
                        {complete ? "Example complete" : selected.action}
                        {complete ? <Check size={16} aria-hidden="true" /> : <ArrowRight size={16} aria-hidden="true" />}
                      </button>
                      <button type="button" className="lp-btn lp-btn-ghost" disabled={step === 0} onClick={() => setStep(0)}>
                        <RotateCcw size={15} aria-hidden="true" /> Reset
                      </button>
                      <span>{step + 1} of {selected.stages.length}</span>
                    </div>
                  </figure>
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
    </section>
  );
};
