import { useState } from "react";
import { useRefreshOnNavigate } from "../../../../hooks/useRefreshOnNavigate";
import { getAccessToken } from "../../../../utils/authSession";
import "../Requests/RequestCard.css";

const API = "/api/inventory-purchase";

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

export const PurchaseRequests = ({ statusFilter = "Pending", onRequestUpdated }) => {
  const [requests, setRequests] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [actingId, setActingId] = useState(null);
  const [remarks, setRemarks] = useState({});

  const load = async () => {
    const data = await readJson(await fetch(`${API}?inbox=manager`, { headers: authHeaders() }));
    let rows = data.requests || [];
    const filter = (statusFilter || "Pending").toLowerCase();
    if (filter === "pending") rows = rows.filter((row) => row.status === "pending_manager");
    setRequests(rows);
  };

  useRefreshOnNavigate(() => {
    setLoading(true);
    load()
      .catch((err) => {
        setError(err.message || "Unable to load purchase requests");
        setRequests([]);
      })
      .finally(() => setLoading(false));
  }, [statusFilter]);

  const act = async (id, action) => {
    try {
      setActingId(id);
      await readJson(await fetch(`${API}/${id}/manager-action`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeaders() },
        body: JSON.stringify({ action, remarks: remarks[id] || "" }),
      }));
      if (onRequestUpdated) await onRequestUpdated();
      await load();
    } catch (err) {
      setError(err.message || "Unable to update this request");
    } finally {
      setActingId(null);
    }
  };

  if (loading) return <p role="status">Loading purchase requests…</p>;
  if (error) return <p role="alert">{error}</p>;
  if (!requests.length) return <p>No purchase requests waiting on you.</p>;

  return (
    <>
      {requests.map((row) => (
        <article key={row.id} className="request-card purchase-request-card">
          <header className="purchase-request-heading">
            <div>
              <span className="purchase-request-number">{row.request_no}</span>
              <h3>{row.title || "Purchase request"}</h3>
            </div>
            {row.status_label && <span className="status-pill status-pending">{row.status_label}</span>}
          </header>
          <dl className="purchase-request-meta">
            <div><dt>Requested by</dt><dd>{row.requested_by_name || "—"}</dd></div>
            <div><dt>Source</dt><dd>{row.source_label || "Inventory"}</dd></div>
            <div><dt>Item</dt><dd>{row.item_name || row.category || "—"}</dd></div>
            <div><dt>Quantity</dt><dd>{[row.quantity, row.unit].filter((part) => part != null && part !== "").join(" ") || "—"}</dd></div>
          </dl>
          {row.justification && <p className="purchase-request-justification">{row.justification}</p>}
          {row.attachments?.length ? (
            <div className="purchase-request-attachments">
              {row.attachments.map((file) => (
                <a key={file.url || file.name} href={file.url} target="_blank" rel="noreferrer">{file.name}</a>
              ))}
            </div>
          ) : null}
          <textarea
            className="purchase-request-remark"
            aria-label="Purchase request remark"
            placeholder="Remark (required to reject)"
            value={remarks[row.id] || ""}
            onChange={(e) => setRemarks((current) => ({ ...current, [row.id]: e.target.value }))}
            rows={2}
          />
          <div className="request-actions">
            <button type="button" className="btn-approve-small" disabled={actingId === row.id} onClick={() => act(row.id, "approve")}>Confirm need</button>
            <button type="button" className="btn-reject-small" disabled={actingId === row.id} onClick={() => act(row.id, "reject")}>Reject</button>
          </div>
        </article>
      ))}
    </>
  );
};
