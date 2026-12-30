import { useDirectionalSelection } from "../hooks/useSelectionMotion";
import { useInView, usePointerMotion, useReveal } from "../hooks/useReveal";
import { SectionHeader } from "./SectionHeader";

const PREVIEW_LABELS = {
  employee: "Employee self-service",
  manager: "Manager approvals",
  hr: "HR Inbox",
  accounts: "Payable Days",
  finance: "Payments & settlements",
  it: "Assets & return requests",
  inventory: "Inventory workspace",
  admin: "Company settings",
};

const ROLES = [
  {
    id: "employee",
    label: "Employee",
    title: "Manage attendance, leave, and payslips",
    blurb: "Check recorded attendance, available leave and open requests. If a punch is missing, submit a correction and return to the request to see the decision.",
    points: [
      "Open attendance calendar and history",
      "Apply for leave, WFH or comp-off",
      "Download payslips and tax documents when your plan includes them",
    ],
    rows: [
      { a: "Casual leave", b: "Balance", c: <b>6 days</b> },
      { a: "WFH request · 21 Nov", b: "Manager", c: <span className="lp-pill lp-wait">Pending</span> },
      { a: "Missed punch · 14 Nov", b: "HR", c: <span className="lp-pill lp-ok">Approved</span> },
    ],
    cap: "Review your requests and balances in one view.",
  },
  {
    id: "manager",
    label: "Manager",
    title: "Review your team’s requests",
    blurb: "Review attendance exceptions, leave, work-from-home and expense requests for your team. Assigned reviewers see the requests they can act on under company approval rules.",
    points: [
      "Review team attendance and pending queues",
      "Approve or reject leave, WFH and corrections",
      "Decide on expense and probation reviews",
    ],
    rows: [
      { a: "Aarav R. · Missed punch", b: "14 Nov", c: <span className="lp-pill lp-wait">Review</span> },
      { a: "Neha S. · Casual leave", b: "2 days", c: <span className="lp-pill lp-ok">Approved</span> },
      { a: "Kabir M. · Taxi claim", b: "₹1,200", c: <span className="lp-pill lp-wait">Pending</span> },
    ],
    cap: "Review a missed punch before payroll closes.",
  },
  {
    id: "hr",
    label: "HR",
    title: "Keep employee records and HR work together",
    blurb: "Use Employee 360 to review profiles, attendance and employment documents. Follow up on pending items in the HR inbox, from onboarding and corrections to exit clearance.",
    points: [
      "Open Employee 360 and documents",
      "Issue offers and approve onboarding",
      "Run policies, letters and archive follow-ups",
    ],
    rows: [
      { a: "Offer accepted · Meera T.", b: "Design", c: <span className="lp-pill lp-wait">Onboard</span> },
      { a: "Profile change · Aarav R.", b: "Address", c: <span className="lp-pill lp-wait">Review</span> },
      { a: "Probation due · Kabir M.", b: "3 days", c: <span className="lp-pill lp-idle">Open</span> },
    ],
    cap: "Follow up on pending HR work from one inbox.",
  },
  {
    id: "accounts",
    label: "Accounts",
    title: "Prepare payroll from reviewed attendance",
    blurb: "Review attendance and paid leave in the payable-days breakdown before preparing payroll where enabled. Accounts also verifies claim receipts and tax proofs in their respective queues.",
    points: [
      "Review payable days before close",
      "Verify claim and tax proofs",
      "Apply compensation and CTC revisions",
    ],
    rows: [
      { a: "Aarav R.", b: "26 payable days", c: <span className="lp-pill lp-ok">Ready</span> },
      { a: "Neha S.", b: "24 payable days", c: <span className="lp-pill lp-wait">1 query</span> },
      { a: "Kabir M.", b: "30 payable days", c: <span className="lp-pill lp-ok">Ready</span> },
    ],
    cap: "Review the attendance inputs before payroll closes.",
  },
  {
    id: "finance",
    label: "Finance",
    title: "Confirm payouts and reconcile",
    blurb: "Record payment confirmation for approved payroll or claims, then use monthly reconciliation to see which payroll batches have been paid.",
    points: [
      "Confirm approved payouts",
      "Check payment history",
      "Run monthly reconciliation and settlements",
    ],
    rows: [
      { a: "Taxi claim · Kabir M.", b: "Verified", c: <span className="lp-pill lp-wait">Pay</span> },
      { a: "Salary · November", b: "48 employees", c: <span className="lp-pill lp-ok">Paid</span> },
      { a: "F&F · Rohan P.", b: "Settlement", c: <span className="lp-pill lp-idle">Open</span> },
    ],
    cap: "Track approved payments through to payout.",
  },
  {
    id: "it",
    label: "IT",
    title: "Know who holds every device",
    blurb: "Allocate equipment during onboarding and track who holds it. When it comes back, record the handover and complete IT clearance for departing employees.",
    points: [
      "Assign available devices",
      "Process returns, replacements and repair bills",
      "Fulfill email and device requests for new hires",
    ],
    rows: [
      { a: "Laptop LT-0142", b: "Aarav R.", c: <span className="lp-pill lp-ok">Assigned</span> },
      { a: "Laptop LT-0187", b: "Rohan P.", c: <span className="lp-pill lp-wait">Return due</span> },
      { a: "Monitor MN-0031", b: "In stock", c: <span className="lp-pill lp-idle">Available</span> },
    ],
    cap: "See who holds a device and what’s due back.",
  },
  {
    id: "inventory",
    label: "Inventory",
    title: "Track stock from purchase to desk",
    blurb: "Check stock by availability, review purchase requests and track parcels. Follow devices through assignment, return and the selected return destination.",
    points: [
      "Maintain category-wise stock records",
      "Import assets in bulk",
      "Track purchase approvals and parcel receipt",
    ],
    rows: [
      { a: "Laptops", b: "Device stock", c: <span className="lp-pill lp-ok">12 available</span> },
      { a: "Headsets", b: "Accessory stock", c: <span className="lp-pill lp-wait">3 available</span> },
      { a: "PO-218 · Monitors", b: "Parcel sent", c: <span className="lp-pill lp-idle">In transit</span> },
    ],
    cap: "Track stock and see how assets move.",
  },
  {
    id: "admin",
    label: "Company admin",
    title: "Set up how your company works",
    blurb: "Set department work schedules, approval routing, document branding and access to enabled modules. These settings determine who can act on requests and which work rules apply.",
    points: [
      "Maintain departments and reporting lines",
      "Set work schedules, notice periods and approval rules",
      "Control module permissions and document branding",
    ],
    rows: [
      { a: "Leave approval", b: "Manager → HR", c: <span className="lp-pill lp-ok">On</span> },
      { a: "Notice period", b: "60 days", c: <span className="lp-pill lp-ok">Set</span> },
      { a: "Finance module", b: "2 users", c: <span className="lp-pill lp-idle" data-status="restricted">Restricted</span> },
    ],
    cap: "Control who can access each module.",
  },
];

export const RoleTourSection = () => {
  const [active, setActive, direction] = useDirectionalSelection();
  const [ref, visible] = useReveal();
  const [previewsRef, previewsVisible] = useInView({ threshold: 0.15, rootMargin: "0px" });
  usePointerMotion(previewsRef, previewsVisible);
  const focusTab = (index) => {
    setActive(index);
    document.getElementById(`lp-tab-${ROLES[index].id}`)?.focus();
  };

  return (
    <section className="lp-section lp-tour ps-role-explorer" id="roles" ref={ref}>
      <div className="lp-wrap">
        <SectionHeader
          title="See SaffoPeople by role"
          lead="Choose a role to see the tasks each team handles in SaffoPeople."
          visible={visible}
          align="left"
        />

        <div className="ps-role-layout">
        <div
          className={`lp-tabs lp-reveal lp-delay-1 ${visible ? "lp-in" : ""}`}
          role="tablist"
          aria-label="Roles"
          aria-orientation="vertical"
          style={{ "--ps-role": active, "--ps-role-row": Math.floor(active / 2), "--ps-role-column": active % 2 }}
        >
          {ROLES.map((r, i) => (
            <button
              key={r.id}
              type="button"
              className="lp-tab"
              role="tab"
              id={`lp-tab-${r.id}`}
              aria-selected={i === active}
              aria-controls={`lp-panel-${r.id}`}
              tabIndex={i === active ? 0 : -1}
              onClick={() => setActive(i)}
              onKeyDown={(e) => {
                if (!["ArrowRight", "ArrowLeft", "ArrowUp", "ArrowDown", "Home", "End"].includes(e.key)) return;
                e.preventDefault();
                if (e.key === "Home" || e.key === "End") {
                  focusTab(e.key === "Home" ? 0 : ROLES.length - 1);
                  return;
                }
                const next =
                  ["ArrowRight", "ArrowDown"].includes(e.key)
                    ? (i + 1) % ROLES.length
                    : (i - 1 + ROLES.length) % ROLES.length;
                focusTab(next);
              }}
            >
              {r.label}
            </button>
          ))}
        </div>

        <div className="lp-role-scenes" ref={previewsRef} data-floating={previewsVisible}
          style={{ "--lp-direction": direction }}>
          {ROLES.map((role, index) => (
            <div className="lp-panel lp-on lp-role-scene" data-current={index === active}
              id={"lp-panel-" + role.id} role="tabpanel"
              aria-labelledby={"lp-tab-" + role.id} aria-hidden={index !== active}
              inert={index !== active} key={role.id}>
              <div>
                <h3>{role.title}</h3>
                <p>{role.blurb}</p>
                <ul>
                  {role.points.map((p) => (
                    <li key={p}>{p}</li>
                  ))}
                </ul>
              </div>
              <div className="lp-role-depth" data-pointer-motion>
                <div className="lp-shot">
                <div className="lp-shot-bar">
                  <strong>{PREVIEW_LABELS[role.id]}</strong>
                  <span className="lp-sample-tag">Example workspace · {role.label}</span>
                </div>
                <div className="lp-shot-body">
                  <table className="lp-role-table" aria-label={PREVIEW_LABELS[role.id]}>
                    <thead>
                      <tr>
                        <th scope="col">{role.id === "manager" ? "Employee request" : "Record"}</th>
                        <th scope="col">Details</th>
                        <th scope="col">{["employee", "inventory"].includes(role.id) ? "Status or balance" : "Status"}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {role.rows.map((row, index) => (
                        <tr key={row.a} data-role-focus={index === 0}>
                          <th scope="row"><span className="lp-role-cell-copy">{row.a}</span></th>
                          <td><span className="lp-role-cell-copy">{row.b}</span></td>
                          <td>{row.c}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                  <p className="lp-shot-cap">{role.cap}</p>
                </div>
              </div>
            </div>
          ))}
        </div>
        </div>
      </div>
    </section>
  );
};
