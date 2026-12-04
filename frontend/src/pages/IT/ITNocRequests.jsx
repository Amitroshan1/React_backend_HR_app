import { useNavigate } from "react-router-dom";
import { DepartmentNocPanel } from "../Manager/comps/DepartmentNocPanel";
import { isAdminVisitActive } from "../../hooks/useAdminVisitNav";
import "./ReturnRequests.css";
import "./ITNocRequests.css";

/** IT department NOC clearance queue only. Inventory has its own page. */
export default function ITNocRequests() {
  const navigate = useNavigate();
  const fromAdmin = isAdminVisitActive();

  return (
    <div className={`it-noc-page${fromAdmin ? " it-noc-page--admin" : ""}`}>
      <div className="it-noc-shell">
        {!fromAdmin && (
          <button type="button" className="it-noc-back" onClick={() => navigate("/it")}>
            ← Back to IT Management
          </button>
        )}

        <header className="it-noc-hero">
          <div className="it-noc-hero__main">
            <h1>NOC Requests</h1>
            <p>Separation NOC requests routed to IT. IT staff can upload clearance documents for pending requests.</p>
          </div>
          <span className="it-noc-hero__badge">IT Clearance</span>
        </header>

        <div className="it-noc-body">
          <div className="it-noc-panel">
            <DepartmentNocPanel apiBase="/api/it" statusFilter="All" variant="table" ownOnly refreshIntervalMs={30_000} />
          </div>
        </div>
      </div>
    </div>
  );
}
