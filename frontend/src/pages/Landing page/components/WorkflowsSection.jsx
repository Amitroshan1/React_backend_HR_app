import { createElement, useEffect, useRef, useState } from "react";
import { ArrowRight, BriefcaseBusiness, CalendarDays, Check, ClipboardCheck, FileText, Laptop, LogOut, Receipt, RotateCcw, UserRound, UsersRound, Wallet } from "lucide-react";
import { useReducedMotion } from "../hooks/useReveal";

const WORKFLOWS = [
  {
    title: "Attendance to payroll",
    blurb: "From an everyday clock-in to a payable day.",
    steps: [
      { who: "Employee", what: "clocks in on web or a configured biometric device" },
      { who: "Manager", what: "reviews a missed-punch correction" },
      { who: "HR", what: "finalises the attendance record" },
      { who: "Accounts", what: "reviews payable days before payroll" },
    ],
  },
  {
    title: "Hire to first day",
    blurb: "From accepted offer to a ready desk.",
    steps: [
      { who: "HR", what: "tracks the candidate and issues an offer" },
      { who: "Candidate", what: "accepts the offer online" },
      { who: "HR", what: "approves employee onboarding" },
      { who: "IT", what: "assigns a device and official email" },
    ],
  },
  {
    title: "Expense to payout",
    blurb: "One claim, four checkpoints.",
    steps: [
      { who: "Employee", what: "uploads the claim and receipt" },
      { who: "Manager", what: "approves the expense" },
      { who: "Accounts", what: "verifies the claim" },
      { who: "Finance", what: "confirms the payout" },
    ],
  },
  {
    title: "Resignation to settlement",
    blurb: "A clean exit for the person and the company.",
    steps: [
      { who: "Employee", what: "submits a resignation" },
      { who: "HR", what: "coordinates exit review and no-dues clearance" },
      { who: "IT", what: "collects returned assets" },
      { who: "Accounts & Finance", what: "complete full-and-final settlement" },
    ],
  },
];

const WORKFLOW_RECORDS = [
  ["Attendance · SP-024", ["Punch recorded", "Correction reviewed", "Attendance finalised", "Payable days reviewed"]],
  ["Candidate · SP-024", ["Offer issued", "Offer accepted", "Onboarding approved", "Device assigned"]],
  ["Expense claim · CL-109", ["Receipt attached", "Manager approved", "Accounts verified", "Payout confirmed"]],
  ["Separation · SP-024", ["Resignation submitted", "Clearance reviewed", "Device returned", "Settlement recorded"]],
];

const HANDOFF_MS = 840;
const DEPARTMENT_ICONS = { Employee: UserRound, Manager: ClipboardCheck, HR: UsersRound, Accounts: Receipt, Candidate: UserRound, IT: Laptop, Finance: Wallet, "Accounts & Finance": Wallet };

const WorkflowCard = ({ wf, index }) => {
  const [step, setStep] = useState(0);
  const [destination, setDestination] = useState(0);
  const reduce = useReducedMotion();
  const [record, statuses] = WORKFLOW_RECORDS[index];
  const complete = step === wf.steps.length - 1;
  const moving = step !== destination;

  useEffect(() => {
    if (step === destination) return undefined;
    const timer = window.setTimeout(() => setStep(destination), reduce ? 0 : HANDOFF_MS);
    return () => window.clearTimeout(timer);
  }, [step, destination, reduce]);

  const nextHandoff = () => {
    if (moving || complete) return;
    setDestination(step + 1);
    if (reduce) setStep(step + 1);
  };

  return (
    <article id={"workflow-example-" + index} className="ps-handoff-demo">
      <div className="ps-handoff-heading"><h3>{wf.title}</h3><p>{wf.blurb}</p></div>
      <div className="ps-handoff-map" data-moving={moving}
        style={{ "--ps-step": destination, "--ps-handoff-time": `${HANDOFF_MS}ms` }}>
        <div className="ps-handoff-rail" aria-hidden="true"><span /></div>
        <div className="ps-handoff-document" aria-hidden="true"><FileText size={19} /></div>
        <ol aria-label="Handoff participants">
          {wf.steps.map(({ who, what }, i) => (
            <li key={who + what} data-state={i === step ? "current" : i < step ? "complete" : i === destination ? "receiving" : "upcoming"}
              aria-current={i === step ? "step" : undefined}>
              <span>{i < step
                ? <Check size={16} aria-hidden="true" />
                : createElement(DEPARTMENT_ICONS[who], { size: 16, "aria-hidden": true })}</span>
              <strong>{who}</strong>
            </li>
          ))}
        </ol>
      </div>
      <div className="ps-handoff-workspace">
        <div className="ps-handoff-record">
          <div><FileText size={18} aria-hidden="true" /><strong>{record}</strong><small>Example record</small></div>
          <div className="ps-handoff-status" role="status">
            <div key={step}><span>{wf.steps[step].who}</span><strong>{statuses[step]}</strong></div>
          </div>
          <div className="ps-handoff-actions">
            <button type="button" className="lp-btn lp-btn-primary" disabled={complete || moving}
              onClick={nextHandoff}>
              {complete ? "Handoff complete" : "Next handoff"}
              {complete ? <Check size={16} aria-hidden="true" /> : <ArrowRight size={16} aria-hidden="true" />}
            </button>
            <button type="button" className="lp-btn lp-btn-ghost" disabled={destination === 0}
              onClick={() => { setStep(0); setDestination(0); }}>
              <RotateCcw size={15} aria-hidden="true" /> Reset
            </button>
          </div>
        </div>
        <ol className="ps-handoff-explanation">
          {wf.steps.map(({ who, what }, i) => (
            <li key={who + what} data-current={i === step}>
              <span>{String(i + 1).padStart(2, "0")}</span><p><strong>{who}</strong> {what}</p>
            </li>
          ))}
        </ol>
      </div>
    </article>
  );
};

const LIFECYCLE = [
  {
    icon: BriefcaseBusiness,
    title: "Recruitment and hiring",
    description: "HR manages candidates and issues offers. Candidates can review and accept their offers online.",
    record: "Candidate pipeline",
    detail: ["Offer status", "Accepted online"],
    statuses: ["Candidate shortlisted", "Offer sent", "Offer accepted"],
  },
  {
    icon: UserRound,
    title: "Employee onboarding",
    description: "HR sets up the employee profile and supporting documents after acceptance. IT can take over official email and device allocation.",
    record: "Onboarding checklist",
    detail: ["Employee profile", "SP-024"],
    statuses: ["Employee profile created", "Documents recorded", "Onboarding approved"],
  },
  {
    icon: CalendarDays,
    title: "Attendance and work schedules",
    description: "Employees record attendance against their work schedule. Managers review missed punches before HR finalises corrections.",
    record: "Attendance record",
    detail: ["Monday clock-in", "09:02 · Reviewed"],
    statuses: ["Schedule applied", "Clock-in recorded", "Correction approved"],
  },
  {
    icon: ClipboardCheck,
    title: "Leave and team approvals",
    description: "Employees submit leave requests and the configured approvers review them. Employees can check the updated balance in self-service.",
    record: "Leave request",
    detail: ["Casual leave balance", "7 days → 6 days"],
    statuses: ["Request submitted", "Approval recorded", "Leave balance updated"],
  },
  {
    icon: BriefcaseBusiness,
    title: "Probation and performance",
    description: "Managers submit probation reviews and HR tracks the review and confirmation decision.",
    record: "Probation review",
    detail: ["Confirmation review", "Decision recorded"],
    statuses: ["Review scheduled", "Manager review submitted", "HR decision recorded"],
  },
  {
    icon: Laptop,
    title: "IT assets and inventory",
    description: "IT allocates a device from inventory and records which employee holds it.",
    record: "Device allocation",
    detail: ["Laptop LT-0142", "Assigned to SP-024"],
    statuses: ["Laptop selected", "Linked to SP-024", "Allocation recorded"],
  },
  {
    icon: Receipt,
    title: "Expenses and finance",
    description: "Employees submit receipts. The manager approves the claim, Accounts verifies it and Finance records the payout.",
    record: "Expense claim",
    detail: ["Claim CL-109", "Finance payout recorded"],
    statuses: ["Receipt attached", "Accounts verified", "Payout recorded"],
  },
  {
    icon: Wallet,
    title: "Payroll preparation",
    description: "Accounts reviews attendance, approved leave and payable days before preparing payroll.",
    record: "Payable days review",
    detail: ["September payable days", "24 · Reviewed"],
    statuses: ["Attendance finalised", "Approved leave included", "Payable days reviewed"],
  },
  {
    icon: LogOut,
    title: "Employee exit and settlement",
    description: "HR coordinates resignation, notice and clearance. IT records asset returns, and Accounts and Finance handle settlement.",
    record: "Exit checklist",
    detail: ["IT clearance", "Laptop returned"],
    statuses: ["Resignation recorded", "Assets returned", "Settlement recorded"],
  },
];

const StageRecord = ({ stage }) => (
  <>
    <small>Example workflow</small>
    <strong>{stage.record}</strong>
    <dl className="ps-journey-detail"><dt>{stage.detail[0]}</dt><dd>{stage.detail[1]}</dd></dl>
    <ul>{stage.statuses.map((status) => <li key={status}><Check size={14} aria-hidden="true" />{status}</li>)}</ul>
  </>
);

const EmployeeLifecycle = () => {
  const stepsRef = useRef(null);
  const headingRef = useRef(null);
  const [active, setActive] = useState(0);

  useEffect(() => {
    const steps = stepsRef.current;
    const heading = headingRef.current;
    const chapters = Array.from(steps.children);
    let frame = 0;
    const update = () => {
      frame = 0;
      const bounds = steps.getBoundingClientRect();
      if (bounds.top >= innerHeight || bounds.bottom <= 0) return;
      const activationY = Math.max(innerHeight * 0.48, heading.getBoundingClientRect().bottom + 32);
      const index = chapters.findLastIndex((chapter) => chapter.getBoundingClientRect().top <= activationY);
      setActive(Math.max(0, index));
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(update);
    };
    const measure = () => {
      heading.parentElement.style.setProperty("--ps-heading-height", `${heading.offsetHeight}px`);
      schedule();
    };
    const observer = new ResizeObserver(measure);
    observer.observe(heading);
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    measure();
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
    };
  }, []);

  return (
    <section className="lp-section ps-journey" aria-labelledby="ps-lifecycle-title">
      <div className="lp-wrap">
        <header className="ps-heading" ref={headingRef}><h2 id="ps-lifecycle-title">From the first day to every working day</h2></header>
        <div className="ps-journey-layout">
          <div className="ps-journey-station" style={{ "--ps-chapter": (active + 1) / LIFECYCLE.length }}>
            <div className="ps-journey-identity"><span>SP</span><strong>Employee SP-024</strong><small>Example employee record</small></div>
            <div className="ps-journey-route">
              <span>Stage {String(active + 1).padStart(2, "0")} of {String(LIFECYCLE.length).padStart(2, "0")}</span>
              <div className="ps-journey-thread"><span /></div>
            </div>
            <div className="ps-journey-display">
              {LIFECYCLE.map((stage, i) => (
                <div key={stage.record} data-current={i === active} aria-hidden={i !== active}>
                  {createElement(stage.icon, { size: 22, "aria-hidden": true, className: "ps-journey-record-icon" })}
                  <StageRecord stage={stage} />
                </div>
              ))}
            </div>
          </div>
          <ol className="ps-journey-chapters" ref={stepsRef}>
            {LIFECYCLE.map((stage, i) => (
              <li key={stage.title} data-stage={i} data-current={i === active} aria-current={i === active ? "step" : undefined}>
                <span aria-hidden="true">{createElement(stage.icon, { size: 20 })}</span>
                <div>
                  <small>Stage {String(i + 1).padStart(2, "0")}</small>
                  <h3>{stage.title}</h3><p>{stage.description}</p><small>{stage.record} · {stage.statuses.at(-1)}</small>
                  <div className="ps-journey-inline"><StageRecord stage={stage} /></div>
                </div>
              </li>
            ))}
          </ol>
        </div>
      </div>
    </section>
  );
};

export const WorkflowsSection = () => {
  const [selectedWorkflow, setSelectedWorkflow] = useState(0);

  return (
    <>
      <EmployeeLifecycle />
      <section className="lp-section ps-handoff" id="workflows" aria-labelledby="ps-handoff-title">
        <div className="lp-wrap">
          <header className="ps-heading">
            <h2 id="ps-handoff-title">See how a request moves from person to person</h2>
            <p>Each workflow shows who acts next, so nothing waits in someone’s inbox.</p>
          </header>
          <div className="ps-handoff-theater">
            <div className="ps-handoff-menu" role="group" aria-label="Choose a workflow example">
              {WORKFLOWS.map(({ title }, i) => <button type="button" key={title} aria-pressed={i === selectedWorkflow}
                aria-controls={i === selectedWorkflow ? "workflow-example-" + i : undefined}
                onClick={() => setSelectedWorkflow(i)}>{title}</button>)}
            </div>
            <WorkflowCard key={selectedWorkflow} wf={WORKFLOWS[selectedWorkflow]} index={selectedWorkflow} />
          </div>
        </div>
      </section>
    </>
  );
};
