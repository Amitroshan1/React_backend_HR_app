import { useState, useCallback } from "react";
import { PaymentConfirmation } from "./PaymentConfirmation";
import { useRefreshOnNavigate } from "../../hooks/useRefreshOnNavigate";
import { getAccessToken } from "../../utils/authSession";
import "./Finance.css";

function authHeaders() {
  const token = getAccessToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function readJson(response) {
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.success === false) {
    throw new Error(data.message || "Request failed");
  }
  return data;
}

function inr(value) {
  const amount = Number(value || 0);
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(amount);
}

export function SettlementQueue({accounts=false}) {
  const [page,setPage] = useState(1);
  const [more,setMore] = useState(false);
  const base = accounts ? "/api/accounts/payroll/fnf-settlements" : "/api/finance/fnf";
  const [rows, setRows] = useState([]);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState(null);

  const load = useCallback(async () => {
    try {
      const data = await readJson(await fetch(base + "?page=" + page + (accounts ? "&queue=drafts" : ""), { headers: authHeaders() }));
      setMore(data.has_more);
      setRows(data.settlements || []);
      setError("");
    } catch (err) {
      setError(err.message || "Could not load settlements");
    }
  }, [page,base]);

  useRefreshOnNavigate(load, [page]);

  const markPaid = async (id, fields) => {
    try {
      setBusyId(id);
      const result = await readJson(await fetch(base+"/"+id+(accounts ? "" : "/paid"), {
        method: accounts ? "PATCH" : "POST", headers: {...authHeaders(), "Content-Type":"application/json"}, body: JSON.stringify(fields)
      }));
      await load();
      if (result.warning) setError(result.warning);
      return true;
    } catch (err) {
      setError(err.message || "Could not mark this settlement paid");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="finx-panel">
      <h2>{accounts ? "Settlement drafts" : "Full and final"}</h2>
      {(page>1 || more) && <div className="fin-decision">
        <button className="finx-btn" disabled={page===1} onClick={() => setPage(page-1)}>Previous</button>
        Page {page}<button className="finx-btn" disabled={!more} onClick={() => setPage(page+1)}>Next</button>
      </div>}
      {error ? <p className="finx-error">{error}</p> : null}
      {rows.length === 0 ? <p>No settlements on file.</p> : null}
      <ul className="finx-list">
        {rows.map((row) => (
          <li key={row.id}>
            <div>
              <strong>{row.employee_name || "Employee"}</strong>
              <span>{row.emp_id} · last day {row.last_working_day}</span>
              <span>Status: {row.status}</span>
              <details><summary>Settlement breakdown</summary>
                <p>Salary {inr(row.snapshot?.earnings?.pending_salary)} · Leave {inr(row.snapshot?.earnings?.leave_encashment?.total_encashment)} · Gratuity {inr(row.snapshot?.earnings?.gratuity?.gratuity_amount)}</p>
                <p>Loan {inr(row.snapshot?.deductions?.loan_recovery)} · Notice {inr(row.snapshot?.deductions?.notice_recovery)}</p>
                <p>{row.note}</p>
              </details>
              <span>Earnings {inr(row.snapshot?.earnings?.total)} · Deductions {inr(row.snapshot?.deductions?.total)}</span>
            </div>
            <div className="finx-list-side">
              <strong>{inr(row.net_payable)}</strong>
              {!accounts && row.status === "finalized" && <PaymentConfirmation label={Number(row.net_payable) === 0 ? "Close zero balance" : "Record settlement payment"} reasonOnly={Number(row.net_payable) === 0} earliest={row.last_working_day} busy={busyId !== null}
                description={row.employee_name + " · " + inr(row.net_payable)} onConfirm={fields => markPaid(row.id, fields)} />}
              {row.status === "draft" && (accounts ?
                <button type="button" className="finx-btn" disabled={busyId !== null} onClick={() => {
                  if (window.confirm("Finalize " + row.employee_name + " for " + inr(row.net_payable) + " and send to Finance?")) markPaid(row.id,{status:"finalized"});
                }}>Finalize for Finance</button> : <span>Waiting for Accounts to finalize</span>)}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
