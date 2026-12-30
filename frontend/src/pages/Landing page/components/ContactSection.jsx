import { createElement, useId, useState } from "react";
import { ArrowRight, Layers3, PanelsTopLeft, SlidersHorizontal } from "lucide-react";
import { useReveal } from "../hooks/useReveal";
import "../styles/ContactSection.css";

const VALUE_POINTS = [
  { icon: PanelsTopLeft, title: "One connected workspace", text: "Manage your people, attendance, recruitment and workforce processes in one place." },
  { icon: Layers3, title: "Flexible plans", text: "Start with essential HR tools and explore additional payroll, performance and enterprise capabilities as your needs grow." },
  { icon: SlidersHorizontal, title: "Built around your needs", text: "Share your requirements so the SaffoPeople team can understand what matters most to your organization." },
];

const COMPANY_SIZES = [
  "1–10 employees", "11–50 employees", "51–200 employees",
  "201–500 employees", "501–1,000 employees", "1,000+ employees",
];
const PLANS = ["Starter", "Growth", "Enterprise"];

function RequiredField({ name, label, type = "text", autoComplete, missing }) {
  const id = useId();
  const [error, setError] = useState("");
  const validate = ({ currentTarget: input }) => {
    setError(!input.value.trim() ? missing : input.validity.typeMismatch ? "Enter a valid work email." : "");
  };

  return (
    <div className="lp-contact-field">
      <label htmlFor={id}>{label} <span aria-hidden="true">*</span></label>
      <input id={id} name={name} type={type} autoComplete={autoComplete} required
        aria-invalid={Boolean(error)} aria-describedby={id + "-error"} onBlur={validate}
        onChange={error ? validate : undefined} />
      <span className="lp-contact-error" id={id + "-error"} aria-live="polite">{error}</span>
    </div>
  );
}

function InquiryForm({ visible }) {
  return (
    <form className={visible ? "lp-contact-form lp-contact-enter lp-in" : "lp-contact-form lp-contact-enter"}
      aria-labelledby="lp-inquiry-title" onSubmit={(event) => event.preventDefault()}>
      <div className="lp-contact-form-heading">
        <h3 id="lp-inquiry-title">Tell us about your organization</h3>
        <p>Share a few details about your team and what you're looking for.</p>
        <p id="lp-inquiry-unavailable">Online inquiries are currently unavailable.</p>
      </div>
      <div className="lp-contact-fields">
        <RequiredField name="fullName" label="Full name" autoComplete="name" missing="Enter your full name." />
        <RequiredField name="email" label="Work email" type="email" autoComplete="email" missing="Enter your work email." />
        <RequiredField name="company" label="Company name" autoComplete="organization" missing="Enter your company name." />
        <label className="lp-contact-field">
          Company size
          <select name="companySize" defaultValue="">
            <option value="">Select company size</option>
            {COMPANY_SIZES.map((size) => <option key={size}>{size}</option>)}
          </select>
        </label>
      </div>
      <label className="lp-contact-field">
        Preferred plan
        <select name="preferredPlan" defaultValue="">
          <option value="">Select preferred plan</option>
          {PLANS.map((plan) => <option key={plan}>{plan}</option>)}
          <option>Not sure yet</option>
        </select>
      </label>
      <label className="lp-contact-field">
        <span>Your requirements <small>(optional)</small></span>
        <textarea name="requirements" rows={1}
          placeholder="Tell us about your current HR challenges or the features you're looking for..." />
      </label>
      <div className="lp-contact-submit">
        <button type="submit" className="lp-btn" disabled aria-describedby="lp-inquiry-unavailable">
          Send Inquiry <ArrowRight size={16} aria-hidden="true" />
        </button>
      </div>
    </form>
  );
}

export function ContactSection() {
  const [ref, visible] = useReveal({ threshold: 0.08 });

  return (
    <section className="lp-section ps-closing lp-contact" id="contact" ref={ref} aria-labelledby="lp-closing-title">
      <div className="lp-wrap lp-contact-layout">
        <div className={visible ? "lp-contact-copy lp-contact-enter lp-in" : "lp-contact-copy lp-contact-enter"}>
          <p className="lp-contact-eyebrow">LET'S BUILD A BETTER WORKPLACE</p>
          <h2 id="lp-closing-title">Let's make HR work better for your team.</h2>
          <p className="ps-closing-description">
            Every organization works differently. Tell us about your team, your challenges, and the HR tools you need.
            We'll help you explore how SaffoPeople fits your business.
          </p>
          <ul className="lp-contact-values">
            {VALUE_POINTS.map(({ icon, title, text }) => (
              <li key={title}>
                {createElement(icon, { "aria-hidden": true, size: 19 })}
                <div><strong>{title}</strong><p>{text}</p></div>
              </li>
            ))}
          </ul>
          <a className="lp-btn ps-closing-secondary" href="#plans">Compare Plans <ArrowRight size={16} aria-hidden="true" /></a>
        </div>
        <InquiryForm visible={visible} />
      </div>
    </section>
  );
}
