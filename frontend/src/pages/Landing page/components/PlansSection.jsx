import { useLayoutEffect, useRef } from "react";
import { useReveal } from "../hooks/useReveal";
import { SectionHeader } from "./SectionHeader";

// Public comparison only. Subscription entitlements are configured separately.
const PLAN_COMPARISON = {
  plans: [
    {
      id: "starter",
      name: "STARTER",
      blurb: "Core HR, leave, attendance, shift rosters, expenses, documents, contracts, and recruitment tracking.",
    },
    {
      id: "growth",
      name: "GROWTH",
      blurb: "Everything in Starter, plus Uganda payroll, benefits, compensation, performance, and development.",
      featured: true,
    },
    {
      id: "enterprise",
      name: "ENTERPRISE",
      blurb: "Everything in Growth, plus talent management, advanced analytics, compliance, integrations, and audit trails.",
    },
  ],
  capabilities: [
    ["People / Core HR", "starter"],
    ["Leave management", "starter"],
    ["Time & attendance", "starter"],
    ["Shift rosters", "starter"],
    ["Expenses", "starter"],
    ["Documents & contracts", "starter"],
    ["Applicant Tracking System", "starter"],
    ["Uganda PAYE, NSSF & LST payroll", "growth"],
    ["Benefits & compensation", "growth"],
    ["Performance & appraisals", "growth"],
    ["Employee development", "growth"],
    ["Talent management", "enterprise"],
    ["Advanced analytics", "enterprise"],
    ["Compliance capabilities", "enterprise"],
    ["Integrations (Bank, Tally)", "enterprise"],
    ["Audit trail", "enterprise"],
  ],
};

export const PlansSection = () => {
  const [ref, visible] = useReveal();
  const { plans, capabilities } = PLAN_COMPARISON;
  const headingRef = useRef(null);
  const endRef = useRef(null);

  useLayoutEffect(() => {
    const heading = headingRef.current;
    const comparison = heading.parentElement;
    const end = endRef.current;
    let frame = 0;
    const updateRelease = () => {
      frame = 0;
      // Once the final row and action fit, let the pinned surfaces travel with them.
      const release = Math.max(0, window.innerHeight - end.getBoundingClientRect().bottom - 8);
      comparison.style.setProperty("--lp-plans-release", `${release}px`);
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(updateRelease);
    };
    const measure = () => {
      comparison.style.setProperty("--lp-plans-heading-height", `${heading.getBoundingClientRect().height}px`);
      schedule();
    };
    const observer = new ResizeObserver(measure);
    measure();
    observer.observe(heading);
    observer.observe(comparison);
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
    };
  }, []);

  return (
    <section className="lp-section lp-plans ps-plans" id="plans" ref={ref}>
      <div className="lp-wrap">
        <div className="lp-plans-scroll">
          <div className="lp-plans-heading" ref={headingRef}>
            <SectionHeader
              title="Compare what each plan includes"
              lead="Explore the capabilities included in Starter, Growth, and Enterprise."
              visible={visible}
              align="left"
            />
          </div>
          <div className="ps-plan-layout">
            <div className={visible ? "lp-plan-comparison lp-in" : "lp-plan-comparison"}
              tabIndex={0} role="region" aria-label="Plan comparison">
              <table>
                <caption className="lp-visually-hidden">Plan feature comparison</caption>
                <thead>
                  <tr>
                    <th scope="col">Capability</th>
                    {plans.map(({ id, name, featured }) => (
                      <th scope="col" key={id} data-plan={id} data-featured={featured}>{name}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {capabilities.map(([label, firstPlan]) => {
                    const firstIncluded = plans.findIndex(({ id }) => id === firstPlan);
                    return (
                      <tr key={label}>
                        <th scope="row">{label}</th>
                        {plans.map(({ id, featured }, index) => {
                          const included = index >= firstIncluded;
                          return (
                            <td key={id} data-plan={id} data-featured={featured}>
                              <span className={included ? "lp-yes" : undefined} aria-hidden="true">{included ? "✓" : "—"}</span>
                              <span className="lp-visually-hidden">{included ? "Included" : "Not included"}</span>
                            </td>
                          );
                        })}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <ul className="lp-plan-notes">
              {plans.map(({ id, name, blurb }) => <li key={id} data-plan={id}><strong>{name}</strong><p>{blurb}</p></li>)}
            </ul>
          </div>
        </div>
        <div className="lp-plan-explore" ref={endRef}><a href="#product-studio" className="lp-btn lp-btn-primary">Explore product examples</a></div>
      </div>
    </section>
  );
};
