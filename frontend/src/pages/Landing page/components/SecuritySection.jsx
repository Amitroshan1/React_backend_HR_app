import { createElement, useState } from "react";
import { BriefcaseBusiness, Building2, FileLock2, FileText, Inbox, LockKeyhole, ShieldCheck, SlidersHorizontal, UserRound, UsersRound } from "lucide-react";
import { useReveal } from "../hooks/useReveal";

const IconDoc = () => (
  <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
    <rect x="4" y="3" width="16" height="18" rx="3" />
    <path d="M8 8h8M8 12h8M8 16h4" />
  </svg>
);

const IconRole = () => (
  <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
    <circle cx="9" cy="8" r="3.5" />
    <path d="M3 20c.5-4 3-6 6-6M15 14h6M18 11v6" />
  </svg>
);

const IconLock = () => (
  <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
    <rect x="5" y="11" width="14" height="9" rx="2" />
    <path d="M8 11V8a4 4 0 018 0v3" />
  </svg>
);

const IconFile = () => (
  <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
    <path d="M6 3h8l4 4v14H6z" />
    <path d="M14 3v4h4" />
  </svg>
);

const CHECKS = [
  {
    icon: <IconDoc />,
    title: "Company workspaces",
    text: "Employee records, attendance, and private files are scoped to the company workspace.",
  },
  {
    icon: <IconRole />,
    title: "Role and module permissions",
    text: "Company admins can manage access to enabled modules such as Accounts, Finance, and IT.",
  },
  {
    icon: <IconLock />,
    title: "Email verification for payroll documents",
    text: "Sign in with a one-time email code. Verify again to open your payslips, tax declarations, or Form 16.",
  },
  {
    icon: <IconFile />,
    title: "Private document access",
    text: "SaffoPeople checks permissions before serving private files such as expense receipts and helpdesk attachments.",
  },
];

const ACCESS_EXAMPLES = [
  {
    role: "Employee", icon: UserRound, request: "Open my payslip", record: "Employee SP-024",
    evaluation: "Additional email verification", resource: "Personal payslips and tax documents",
    rule: "Confirm access with an additional email verification code.",
    screen: "Payslip preview", view: "payroll", status: "Verification required",
    rows: [
      ["Document", "September payslip"],
      ["Payroll details", "Locked until verified"],
      ["Verification after sign-in", "One-time email code"],
    ],
  },
  {
    role: "Manager", icon: UsersRound, request: "Open a team request", record: "Leave request · LR-042",
    evaluation: "Assigned approval route", resource: "Team requests",
    rule: "Review requests routed to the manager in the approval workflow.",
    screen: "Team request inbox", view: "requests", status: "Routed for review",
    rows: [
      ["Leave request · LR-042", "Assigned to you"],
      ["Request type", "Team leave"],
      ["Access based on", "Employee’s manager assignment"],
    ],
  },
  {
    role: "HR", icon: BriefcaseBusiness, request: "Open an employee record", record: "Employee SP-024",
    evaluation: "Company workspace scope", resource: "Employee records",
    rule: "Work with records scoped to the company workspace.",
    screen: "Employee directory", view: "workspace", status: "Company workspace",
    rows: [
      ["Employee SP-024", "Operations"],
      ["Record", "Employment details"],
      ["Access scope", "HR’s own company workspace"],
    ],
  },
  {
    role: "Company admin", icon: Building2, request: "Manage module access", record: "Company settings",
    evaluation: "Enabled module permissions", resource: "Module access",
    rule: "Manage permissions for enabled modules such as Accounts, Finance, and IT.",
    screen: "Module access settings", view: "modules", status: "Enabled modules",
    rows: [
      ["Accounts", "Manage access"],
      ["Finance", "Manage access"],
      ["IT", "Manage access"],
      ["Access limited to", "Modules enabled for the company"],
    ],
  },
];

const CheckItem = ({ item, index }) => {
  const [ref, visible] = useReveal({ threshold: 0.12 });

  return (
    <li
      ref={ref}
      className={`lp-reveal-card lp-stagger-${index} ${visible ? "lp-in" : ""}`}
    >
      <div className="lp-security-icon" aria-hidden="true">{item.icon}</div>
      <div>
        <h3>{item.title}</h3>
        <span>{item.text}</span>
      </div>
    </li>
  );
};

const ACCESS_RESULT_ICONS = {
  payroll: FileLock2,
  requests: Inbox,
  workspace: UsersRound,
  modules: SlidersHorizontal,
};

const AccessOutcome = ({ example, active }) => {
  const ResultIcon = ACCESS_RESULT_ICONS[example.view];
  return (
    <div className="lp-access-outcome" data-current={active} data-view={example.view} aria-hidden={!active}>
      <div className="lp-access-workspace">
        <div className="lp-access-workspace-bar"><ResultIcon size={17} aria-hidden="true" /><strong>{example.screen}</strong></div>
        <div className="lp-access-workspace-body">
          <span className="lp-access-status">
            {example.view === "payroll" && <LockKeyhole size={13} aria-hidden="true" />}{example.status}
          </span>
          <dl>{example.rows.map(([label, value]) => (
            <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
          ))}</dl>
        </div>
      </div>
      <h3>{example.resource}</h3>
      <p>{example.rule}</p>
    </div>
  );
};

export const SecuritySection = () => {
  const [selected, setSelected] = useState(0);
  const scenario = ACCESS_EXAMPLES[selected];
  const RoleIcon = scenario.icon;

  return (
    <section className="lp-section ps-security" id="security" aria-labelledby="ps-security-title">
      <div className="lp-wrap">
        <header className="ps-heading">
          <h2 id="ps-security-title">Security and access controls</h2>
          <p>See how SaffoPeople manages access to company workspaces, team modules, and employee documents.</p>
        </header>
        <div className="ps-security-console">
          <div className="ps-security-rail">
            <p>Select a role to follow a simulated access request.</p>
            <div className="ps-security-select" role="group" aria-label="Access examples by role">
              {ACCESS_EXAMPLES.map(({ role, icon }, i) => (
                <button type="button" key={role} aria-pressed={i === selected} aria-controls="lp-access-example" onClick={() => setSelected(i)}>
                  {createElement(icon, { size: 17, "aria-hidden": true })}<span>{role}</span><small aria-hidden="true">0{i + 1}</small>
                </button>
              ))}
            </div>
          </div>
          <div id="lp-access-example" className="ps-security-field" aria-live="polite">
            <div className="ps-security-sequence" data-view={scenario.view}>
              <div className="ps-request-ticket" key={scenario.role}>
                <RoleIcon size={20} aria-hidden="true" />
                <div><strong>{scenario.request}</strong><span>{scenario.role} · {scenario.record}</span></div>
                <small>01 · Request</small>
              </div>
              <div className="ps-security-middle">
                <div className="ps-gateway-space" key={scenario.role} aria-hidden="true">
                  <div className="ps-gateway-floor" />
                  <div className="ps-gateway-frame"><span /><span /><span />
                    <div className="ps-gateway-core"><ShieldCheck size={40} strokeWidth={1.4} /></div>
                  </div>
                  <div className="ps-gateway-packet"><FileText size={17} /></div>
                </div>
                <div className="ps-gateway-caption"><small>02 · Permission evaluation</small><h3>{scenario.evaluation}</h3></div>
              </div>
              <div className="ps-security-output">
                <div className="ps-output-label">03 · What the role sees</div>
                <div className="ps-output-grid">
                  {ACCESS_EXAMPLES.map((example, i) => <AccessOutcome key={example.role} example={example} active={i === selected} />)}
                </div>
              </div>
            </div>
          </div>
        </div>
        <ul className="lp-checks lp-checks-grid ps-security-notes">
          {CHECKS.map((item, i) => <CheckItem key={item.title} item={item} index={i} />)}
        </ul>
      </div>
    </section>
  );
};
