import { useLayoutEffect, useState } from "react";
import { Navbar } from "./components/Navbar";
import { LandingFooter } from "./components/LandingFooter";
import { SignInModal, readLandingSessionMessage } from "./components/SignInModal";
import "./styles/landing.css";
import "./styles/AboutPage.css";

const PILLARS = [
  {
    title: "Core HR",
    blurb: "Employee records, documents and policies stay in one directory your teams share.",
  },
  {
    title: "Attendance & leave",
    blurb: "Time records, leave and corrections reach the next approver without spreadsheet chase.",
  },
  {
    title: "Payroll & finance",
    blurb: "Reviewed attendance feeds payable days, then payslips, claims and payouts.",
  },
  {
    title: "IT & assets",
    blurb: "Know who holds each device and clear returns when someone leaves.",
  },
];

const TRUST = [
  {
    title: "Company workspaces",
    text: "Each company’s data stays scoped to its own workspace.",
  },
  {
    title: "Role and module permissions",
    text: "Choose who can open payroll, Finance, IT and other modules.",
  },
  {
    title: "Email OTP and sensitive unlock",
    text: "Sign in with a one-time email code. Payslip and tax screens ask for another.",
  },
  {
    title: "Permission-checked files",
    text: "Documents open only for people who are allowed to see them.",
  },
];

const WHO = [
  "Employees check attendance, leave balances and open requests in one dashboard.",
  "Managers approve leave, WFH and corrections with context in front of them.",
  "HR keeps employee records, onboarding and letters together.",
  "Accounts and Finance prepare payroll and confirm payouts from reviewed data.",
  "IT and Inventory track devices, stock and returns through offboarding.",
];

export const AboutPage = () => {
  const [sessionBoot] = useState(() => {
    const message = typeof window !== "undefined" ? readLandingSessionMessage() : "";
    return { open: Boolean(message), error: message };
  });
  const [signInOpen, setSignInOpen] = useState(sessionBoot.open);
  const [sessionError, setSessionError] = useState(sessionBoot.error);

  useLayoutEffect(() => {
    document.documentElement.classList.add("lp-motion-ready");
    window.scrollTo(0, 0);
    return () => document.documentElement.classList.remove("lp-motion-ready");
  }, []);

  return (
    <div className="landing-page lp-about-page">
      <Navbar onSignIn={() => setSignInOpen(true)} />
      <main>
        <section className="lp-about-hero">
          <div className="lp-wrap">
            <p className="lp-about-kicker">A SaffoTech product</p>
            <h1>About SaffoPeople</h1>
            <p className="lp-lead">
              SaffoPeople connects hiring, attendance, payroll, and IT asset management,
              giving each team a workspace for its part of the employee lifecycle.
            </p>
          </div>
        </section>

        <section className="lp-section">
          <div className="lp-wrap lp-about-story">
            <div>
              <h2>How teams work together</h2>
              <p className="lp-lead">
                Employees submit requests, managers review them, and HR or Accounts can
                take the next step as the workflow requires.
              </p>
              <p>
                For example, a missed-punch correction can be reviewed before Accounts
                checks payable days for payroll.
              </p>
            </div>
            <div className="lp-about-note">
              <h3>Workflows in SaffoPeople</h3>
              <ul>
                <li>Online offer acceptance and employee onboarding</li>
                <li>Attendance corrections and payable-day review</li>
                <li>Expense verification and payout confirmation</li>
                <li>Device assignment, returns, and exit clearance</li>
              </ul>
            </div>
          </div>
        </section>

        <section className="lp-section lp-about-tint">
          <div className="lp-wrap">
            <div className="lp-sec-head lp-sec-head-center">
              <h2>What SaffoPeople covers</h2>
              <p className="lp-lead">
                Explore the core modules.
              </p>
            </div>
            <div className="lp-platform-grid">
              {PILLARS.map((card) => (
                <article className="lp-pcard" key={card.title}>
                  <h3>{card.title}</h3>
                  <p>{card.blurb}</p>
                </article>
              ))}
            </div>
          </div>
        </section>

        <section className="lp-section">
          <div className="lp-wrap">
            <div className="lp-sec-head lp-sec-head-center">
              <h2>Who uses SaffoPeople</h2>
            </div>
            <ul className="lp-about-who">
              {WHO.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </div>
        </section>

        <section className="lp-section lp-about-tint">
          <div className="lp-wrap">
            <div className="lp-sec-head lp-sec-head-center">
              <h2>Security and access controls</h2>
              <p className="lp-lead">
                Every company gets its own workspace, with permissions set by role and module.
              </p>
            </div>
            <ul className="lp-checks lp-checks-grid">
              {TRUST.map((item) => (
                <li key={item.title}>
                  <div>
                    <b>{item.title}</b>
                    <span>{item.text}</span>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section className="lp-cta" id="contact">
          <div className="lp-wrap">
            <div className="lp-cta-box lp-about-cta">
              <div>
                <h2>See SaffoPeople with your own workflows</h2>
                <p className="lp-lead">
                  Tell us which modules you want to see and we’ll walk through them with demo data.
                </p>
              </div>
              <a href="/#contact" className="lp-btn lp-btn-ghost">
                Request a demo
              </a>
            </div>
          </div>
        </section>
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
