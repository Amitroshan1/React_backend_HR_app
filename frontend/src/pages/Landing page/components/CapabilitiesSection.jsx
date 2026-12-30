import { useDirectionalSelection, useSelectionIndicator } from "../hooks/useSelectionMotion";
import { createElement, useEffect, useRef, useState } from "react";
import { BriefcaseBusiness, CalendarDays, ClipboardCheck, FileCheck2, FolderOpen, Headphones, Laptop, Receipt, UserRound, Wallet } from "lucide-react";
import { useInView, usePointerMotion, useReducedMotion, useScrollScene } from "../hooks/useReveal";

const CAPS = [
  { title: "Employee self-service", text: "Employees can check leave balances and the holiday calendar, request profile changes or submit expense claims, and see notifications from HR. If they need help, they can send a query to the responsible department and return to their dashboard to check its status." },
  { title: "Core HR & records", text: "HR can search the employee directory, open Employee 360 and check reporting relationships in the organisation chart. CSV imports help bring existing records into the workspace. HR can track pending work in its inbox and use the rehire workflow for former employees." },
  { title: "Recruitment & onboarding", text: "HR tracks candidates through screening, interviews and offers. Candidates can accept offers online, and HR can then create their employee records. Approving onboarding can hand off the equipment request to IT so the employee has an assigned device." },
  { title: "Time & attendance", text: "Employees clock in on the web or through configured ADMS biometric devices. Company schedules and geofencing rules govern the workday. Managers and HR use team calendars and attendance reports to review missing punches and corrections before Accounts checks payable days for the period." },
  { title: "Leave, WFH & comp-off", text: "Employees check their balances, make leave or work-from-home requests, and track decisions. Managers review requests in the configured approval order. HR can oversee company leave rules and use the compensatory-off ledger to track earned and used days." },
  { title: "Performance & probation", text: "Managers record performance reviews and probation recommendations during the relevant review cycle. HR can review those recommendations and track the confirmation process. The employee’s confirmation letter becomes available when it has been issued through the document workflow." },
  { title: "Payroll & compensation", text: "Accounts reviews payable days and compensation revisions, then prepares payroll for approval where enabled. Finance can confirm payouts and reconcile the monthly payroll records. Employees access their own payslips through self-service when their plan includes them." },
  { title: "Tax declarations", text: "Employees can submit declarations and supporting proofs for India payroll. Accounts checks the documents and manages the TDS workflow. Eligible employees can access issued Form 16 documents through their payroll workspace." },
  { title: "Expenses & settlement", text: "Employees attach receipts to claims and follow each decision. Managers approve requests, Accounts verifies the claim and Finance records payout. For departing employees, Accounts and Finance can also work through the full-and-final settlement queue." },
  { title: "Helpdesk", text: "Employees can open a query, attach a document and direct it to the team responsible for the issue. Departments can respond and close requests from their inbox. IT has a ticket view for the requests it handles." },
  { title: "IT assets & inventory", text: "IT can issue a device to an employee and record its custody. When IT completes a return to available stock, inventory reflects the device’s new status. Teams can also follow repairs, purchase requests and parcel shipments." },
  { title: "Offboarding & letters", text: "HR can track resignation, notice periods and no-dues clearance across departments. The responsible team records clearance or issues supported employment letters, and Accounts and Finance can continue into settlement. Authorised HR staff retain access to archived records." },
];

const CAPABILITY_ICONS = [UserRound, FolderOpen, BriefcaseBusiness, CalendarDays, CalendarDays, FileCheck2, Wallet, ClipboardCheck, Receipt, Headphones, Laptop, FileCheck2];

const SPOTLIGHTS = [
  { index: 3, tone: "attendance", icon: CalendarDays, label: "Company settings", record: "Department work schedule", rows: ["Workday hours", "Saturday rules", "Off-day pay"] },
  { index: 5, tone: "performance", icon: FileCheck2, label: "Review cycle", record: "Probation review", rows: ["Manager recommendation", "HR review", "Confirmation letter"] },
  { index: 10, tone: "inventory", icon: Laptop, label: "Asset custody", record: "Laptop LT-0142", rows: ["Employee assignment", "Return handover", "Stock record"] },
];

const STAGE_DETAILS = {
  attendance: [
    ["Operations · Example schedule", "09:00–18:00", "These hours apply to employees assigned to Operations. Attendance is evaluated using the department’s configured schedule."],
    ["Operations · Saturday schedule", "Non-working day", "Operations has Saturdays off in this example. Other departments can set different Saturday rules."],
    ["Operations · Off-day pay", "Schedule policy", "Accounts can check how off-day pay contributes to payable days before reviewing payroll."],
  ],
  performance: [
    ["Manager review · SP-024", "Recommend confirmation", "The manager submits their probation recommendation for HR to review."],
    ["HR review · SP-024", "Pending review", "HR checks the recommendation and moves it through the configured confirmation process."],
    ["Confirmation letter · SP-024", "Example document", "After confirmation, HR can issue the letter associated with the employee’s record."],
  ],
  inventory: [
    ["Current custodian", "Mira Sen · SP-024", "Laptop LT-0142 is assigned to an Operations employee. IT can see that custody in the asset record."],
    ["Return handover · LT-0142", "Awaiting IT", "The return request remains open while the employee still holds the device. IT confirms the physical handover."],
    ["Stock record · LT-0142", "Available", "IT selected available inventory as the return destination. Inventory can now assign the unit again."],
  ],
};

const DIRECTORY_GROUPS = [
  { label: "People and hiring", items: [[0, "Employee dashboard"], [1, "Employee 360"], [2, "Candidate pipeline"]] },
  { label: "Requests and support", items: [[4, "Leave balances"], [9, "Department inbox"], [11, "Exit clearance"]] },
  { label: "Pay and expenses", items: [[6, "Payroll review"], [7, "Tax proof review"], [8, "Expense claim review"]] },
];

const DIRECTORY_RECORDS = {
  0: ["Mira Sen · SP-024", "Casual leave · 6 days available"],
  1: ["Mira Sen · Operations Associate", "Appointment letter · On file"],
  2: ["Leena Rao · Product Designer", "Offer accepted online · Ready for onboarding"],
  4: ["Mira Sen · Casual leave", "18 September · Approved"],
  6: ["September payroll · SP-024", "24 payable days · Ready for review"],
  7: ["India payroll · SP-024", "Tax proof received · Awaiting Accounts review"],
  8: ["Claim CL-109 · Travel receipt", "Accounts verified · Awaiting payout"],
  9: ["IT query · Laptop setup", "Assigned to IT · Open"],
  11: ["Exit record · SP-024", "Laptop returned · IT clearance recorded"],
};

const PREVIEW_INTERVAL = 5400;

export const CapabilitiesSection = () => {
  const [active, setActive, direction] = useDirectionalSelection();
  const directoryRef = useSelectionIndicator(active);
  const [stage, setStage] = useState(0);
  const [group, setGroup] = useState(0);
  const [capability, setCapability] = useState(0);
  const sceneRef = useScrollScene();
  const { index, tone, icon: Icon, label, record, rows } = SPOTLIGHTS[active];
  const [objectRef, inView] = useInView({ threshold: 0.4, rootMargin: "0px" });
  const stagePlate = useSelectionIndicator(tone + stage);
  const recordRef = useRef(null);
  const animations = useRef([]);
  const [hovered, setHovered] = useState(false);
  const [keyboardActive, setKeyboardActive] = useState(false);
  const [announcePreview, setAnnouncePreview] = useState(false);
  const reduce = useReducedMotion();
  usePointerMotion(objectRef, inView && !reduce);

  useEffect(() => {
    if (!inView || reduce || hovered || keyboardActive) return undefined;
    let timer;
    const scheduleNext = () => {
      window.clearTimeout(timer);
      if (!document.hidden) {
        timer = window.setTimeout(() => {
          setAnnouncePreview(false);
          setStage((current) => (current + 1) % rows.length);
        }, PREVIEW_INTERVAL);
      }
    };
    scheduleNext();
    document.addEventListener("visibilitychange", scheduleNext);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", scheduleNext);
    };
  }, [tone, rows.length, inView, reduce, hovered, keyboardActive, stage]);

  useEffect(() => () => {
    animations.current.forEach((animation) => animation.cancel());
  }, [tone, reduce]);

  const selectStage = (event, position) => {
    setStage(position);
    setAnnouncePreview(true);
    if (reduce) return;

    const button = event.currentTarget;
    const ripple = button.querySelector(".ps-preview-ripple");
    const light = objectRef.current.querySelector(".ps-preview-click-light");
    const bounds = button.getBoundingClientRect();
    const x = event.detail ? event.clientX - bounds.left : bounds.width / 2;
    const y = event.detail ? event.clientY - bounds.top : bounds.height / 2;
    ripple.style.setProperty("--preview-ripple-x", `${100 * x / bounds.width}%`);
    ripple.style.setProperty("--preview-ripple-y", `${100 * y / bounds.height}%`);
    animations.current.forEach((animation) => animation.cancel());
    animations.current = [
      button.animate([{ scale: "1" }, { scale: ".96", offset: .28 }, { scale: "1" }],
        { duration: 260, easing: "cubic-bezier(.2,.82,.24,1)" }),
      ripple.animate([{ opacity: .8, scale: ".25" }, { opacity: 0, scale: "1.35" }],
        { duration: 450, easing: "cubic-bezier(.16,1,.3,1)" }),
      light.animate([{ opacity: 0, scale: ".94" }, { opacity: .7, offset: .35 }, { opacity: 0, scale: "1.08" }],
        { duration: 570, easing: "cubic-bezier(.16,1,.3,1)" }),
      recordRef.current.animate([
        { rotate: "0deg" }, { rotate: position < stage ? "-.75deg" : ".75deg", offset: .24 }, { rotate: "0deg" },
      ], { duration: 460, easing: "cubic-bezier(.16,1,.3,1)" }),
    ];
  };

  const details = STAGE_DETAILS[tone];
  const [capIndex, preview] = DIRECTORY_GROUPS[group].items[capability];

  return (
    <section className="lp-section ps-exhibition" id="capabilities" aria-labelledby="ps-exhibition-title">
      <div className="lp-wrap">
        <header className="ps-heading">
          <h2 id="ps-exhibition-title">What your HR team can manage</h2>
          <p>A closer look at schedules, probation, and asset custody, with the other HR capabilities grouped below.</p>
        </header>
        <div className="ps-exhibit" data-tone={tone} ref={sceneRef}>
          <div className="ps-exhibit-directory lp-selection-plate" ref={directoryRef} role="group" aria-label="Product examples">
            {SPOTLIGHTS.map((item, i) => (
              <button type="button" key={item.tone} aria-pressed={i === active} onClick={() => { setActive(i); setStage(0); }}>
                <span aria-hidden="true">0{i + 1}</span><strong>{CAPS[item.index].title}</strong>
              </button>
            ))}
          </div>
          <div className="ps-exhibit-room" style={{ "--lp-direction": direction }}>
            <div className="ps-exhibit-copy"><h3>{CAPS[index].title}</h3><p>{CAPS[index].text}</p></div>
            <div
              className="ps-exhibit-object"
              ref={objectRef}
              data-preview-live={inView}
              data-pointer-motion
              onPointerEnter={(event) => {
                if (event.pointerType === "mouse") setHovered(true);
              }}
              onPointerLeave={() => setHovered(false)}
              onFocusCapture={(event) => {
                if (event.target.matches(":focus-visible")) setKeyboardActive(true);
              }}
              onBlurCapture={(event) => {
                if (!event.currentTarget.contains(event.relatedTarget)) setKeyboardActive(false);
              }}
            >
              <span className="ps-preview-click-light" aria-hidden="true" />
              <div className="ps-exhibit-silhouette" aria-hidden="true">
                {tone === "attendance" ? <><i /><i /><i /><i /><i /></> : tone === "performance" ? <><i /><i /><i /></> : <><i /><i /></>}
              </div>
              <div className="ps-exhibit-record" ref={recordRef}>
                <div className="ps-exhibit-record-title" key={tone}><Icon size={17} aria-hidden="true" /><span>{label}</span><strong>{record}</strong></div>
                <div className="ps-exhibit-steps" ref={stagePlate} role="group" aria-label={record + " example stages"}>
                  {rows.map((row, i) => (
                    <button type="button" key={row} aria-pressed={stage === i} onClick={(event) => selectStage(event, i)}>
                      {row}
                      <span className="ps-preview-ripple" aria-hidden="true" />
                    </button>
                  ))}
                </div>
                <div className="ps-exhibit-result" aria-live={announcePreview ? "polite" : "off"}>
                  {details.map(([field, value, description], i) => (
                    <div key={field} data-preview-current={i === stage}>
                      <span>{field}</span><strong>{value}</strong><p>{description}</p>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
        <div className="ps-atlas">
          <div className="ps-atlas-rail">
            <h3>More capabilities</h3>
            <div role="group" aria-label="Capability groups">
              {DIRECTORY_GROUPS.map(({ label }, i) => (
                <button type="button" key={label} aria-pressed={group === i} onClick={() => { setGroup(i); setCapability(0); }}>{label}</button>
              ))}
            </div>
          </div>
          <div className="ps-atlas-content">
            <div className="ps-atlas-index" role="group" aria-label={DIRECTORY_GROUPS[group].label}>
              {DIRECTORY_GROUPS[group].items.map(([item], i) => (
                <button type="button" key={item} aria-pressed={capability === i} onClick={() => setCapability(i)}>{CAPS[item].title}</button>
              ))}
            </div>
            <div className="ps-atlas-preview" aria-live="polite">
              <div key={capIndex}>
                {createElement(CAPABILITY_ICONS[capIndex], { size: 30, "aria-hidden": true })}
                <h4>{preview}</h4>
                <p>{CAPS[capIndex].text}</p>
                <dl className="ps-atlas-record">
                  <dt>Example · {DIRECTORY_RECORDS[capIndex][0]}</dt>
                  <dd>{DIRECTORY_RECORDS[capIndex][1]}</dd>
                </dl>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
};
