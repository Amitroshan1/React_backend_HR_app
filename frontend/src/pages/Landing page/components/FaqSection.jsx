import { useId, useState } from "react";
import { useReveal } from "../hooks/useReveal";
import { SectionHeader } from "./SectionHeader";

const FAQS = [
  {
    q: "Can we use our existing biometric devices?",
    a: (
      <>
        Yes, if your devices are compatible with ADMS. SaffoPeople can use biometric clock-ins
        and clock-outs in your attendance records. Share your device model when you{" "}
        <a href="#contact">request a demo</a> so we can confirm compatibility.
      </>
    ),
  },
  {
    q: "Can we import employees in bulk?",
    a: (
      <>
        Yes. HR can upload employee records from a CSV to set up the employee directory in bulk.{" "}
        <a href="#capabilities">Explore Core HR capabilities</a>.
      </>
    ),
  },
  {
    q: "Can we configure leave and approval rules?",
    a: (
      <>
        Yes. You can configure leave policies, work schedules, and approval rules to match
        how your company operates. See the <a href="#roles">Company Admin role tour</a>.
      </>
    ),
  },
  {
    q: "How does attendance affect payroll?",
    a: (
      <>
        SaffoPeople uses attendance, approved leave, and work schedules to calculate payable
        days. Accounts can review those days before running payroll.{" "}
        <a href="#workflows">See how attendance flows into payroll</a>.
      </>
    ),
  },
  {
    q: "Which plans include payroll or IT assets?",
    a: (
      <>
        Enterprise includes payroll processing and IT asset management. Essential includes
        employee payslips.
      </>
    ),
  },
  {
    q: "Can employees download payslips and tax documents?",
    a: (
      <>
        Yes. Employees can download payslips and available tax documents, such as Form 16,
        where those features are enabled. An extra email verification code protects access
        to salary and tax information. <a href="#security">See how access is protected</a>.
      </>
    ),
  },
  {
    q: "What if an employee forgets to clock in or out?",
    a: "Employees can submit an attendance change request for the affected day. Once approved, the corrected punch is reflected in their attendance record.",
  },
  {
    q: "Can candidates accept offer letters online?",
    a: "Yes. HR can track applicants and share an offer acceptance link with a candidate. After acceptance, HR can continue with employee onboarding in SaffoPeople.",
  },
  {
    q: "How do employees submit expense claims?",
    a: "Where claims are enabled, employees can submit an expense with receipts and track its status. A manager reviews the claim, Accounts verifies it, and Finance confirms the payout.",
  },
];

export const FaqSection = () => {
  const [open, setOpen] = useState(-1);
  const [ref, visible] = useReveal();
  const [listRef, listVisible] = useReveal({ threshold: 0.08 });
  const baseId = useId();

  return (
    <section className="lp-section ps-faq" id="faq" ref={ref}>
      <div className="lp-wrap lp-faq-layout">
        <SectionHeader title="Frequently asked questions" visible={visible} align="left" />
        <div
          className={`lp-faq lp-reveal lp-delay-1 ${listVisible ? "lp-in" : ""}`}
          ref={listRef}
        >
          {FAQS.map((item, i) => {
            const isOpen = open === i;
            const panelId = `${baseId}-panel-${i}`;
            const btnId = `${baseId}-btn-${i}`;
            return (
              <div className={`lp-faq-item ${isOpen ? "lp-open" : ""}`} key={item.q}>
                <button
                  type="button"
                  id={btnId}
                  className="lp-faq-q"
                  aria-expanded={isOpen}
                  aria-controls={panelId}
                  onClick={() => setOpen(isOpen ? -1 : i)}
                >
                  <span>{item.q}</span>
                  <span className="lp-faq-icon" aria-hidden="true" />
                </button>
                <div
                  id={panelId}
                  role="region"
                  aria-labelledby={btnId}
                  inert={!isOpen}
                  className="lp-faq-a"
                >
                  <div className="lp-faq-a-inner">
                    <p>{item.a}</p>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
};
