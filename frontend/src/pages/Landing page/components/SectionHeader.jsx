export const SectionHeader = ({ title, lead, visible = true, align = "left", className = "" }) => (
  <div className={`lp-sec-head ${align === "center" ? "lp-sec-head-center" : ""} ${className}`.trim()}>
    <h2 className={`lp-reveal ${visible ? "lp-in" : ""}`}>{title}</h2>
    {lead ? (
      <p className={`lp-lead lp-reveal lp-delay-1 ${visible ? "lp-in" : ""}`}>{lead}</p>
    ) : null}
  </div>
);
