import { ChevronLeft, ChevronRight } from "lucide-react";
import "./FinanceReview.css";

export function ReportHeader({ icon, title, children, action }) {
  return (
    <div className="prq-line report-header">
      <div className="prq-title">
        <span aria-hidden="true">{icon}</span>
        <div><h2>{title}</h2><p>{children}</p></div>
      </div>
      {action}
    </div>
  );
}

export function ReportEmpty({ icon, children }) {
  return <div className="prq-empty" role="status">
    {icon}
    <h3>{children}</h3>
  </div>;
}

export function ReportPages({ page, setPage, hasMore, busy }) {
  if (page === 1 && !hasMore) return null;
  return <nav className="prq-line" aria-label="Report pages">
    <button disabled={page === 1 || busy} onClick={() => setPage(page - 1)}>
      <ChevronLeft size={16} /> Previous
    </button>
    Page {page}
    <button disabled={!hasMore || busy} onClick={() => setPage(page + 1)}>
      Next <ChevronRight size={16} />
    </button>
  </nav>;
}
