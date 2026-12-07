import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useManagerPage } from "../../useManagerPage";
import { LoadMore } from "../../ManagerLoadMore";
import { RequestCard } from "../Requests/RequestCard";
import { actOnManagerRequest, fetchManagerRequests } from "../../api";

export const ClaimRequests = ({ statusFilter = "Pending", onRequestUpdated }) => {
  const navigate = useNavigate();
  const [actingId, setActingId] = useState(null);

  const page = useManagerPage(statusFilter, async (options) => {
    const result = await fetchManagerRequests("claim", statusFilter, options);
    const rows = result.items;
    const mapped = rows.map((r) => {
      const itemCount = r.line_items?.length || 0;
      const total = Number(r.total_amount || 0);
      const currency = r.currency || r.line_items?.[0]?.currency || "INR";
      return {
        id: r.id,
        type: "Claim",
        status: r.status,
        employeeName: r.employee_name || "N/A",
        reason: `${r.project_name || "Project"} - ${r.country_state || "N/A"} · ${itemCount} item(s) · ${currency} ${total.toLocaleString()}`,
        claim: r,
      };
    });
    return { ...result, items: mapped };
  });
  const { requests, setRequests, loading, error, setError } = page;

  const handleAction = async (id, action) => {
    try {
      setActingId(id);
      await actOnManagerRequest("claim", id, action);
      if (onRequestUpdated) {
        await onRequestUpdated();
      }
      const newStatus = action === "approve" ? "Approved" : "Rejected";
      if ((statusFilter || "").toLowerCase() === "pending") {
        setRequests((prev) => prev.filter((r) => r.id !== id));
      } else {
        setRequests((prev) => prev.map((r) => (r.id === id ? { ...r, status: newStatus } : r)));
      }
    } catch (e) {
      setError(e.message || "Unable to update claim request");
    } finally {
      setActingId(null);
    }
  };

  if (loading) return <p>Loading claim requests...</p>;
  if (error && !requests.length && page.cursor === null) return <p role="alert">{error}</p>;
  if (!requests.length && page.cursor === null) return <p>No claim requests found.</p>;

  return (
    <>
      {requests.map((req) => (
        <RequestCard
          key={req.id}
          request={req}
          onAction={handleAction}
          isActing={actingId === req.id}
          onViewDetails={() =>
            navigate(`/manager/claims/${req.id}`, { state: { claim: req.claim } })
          }
        />
      ))}
      <LoadMore page={page} />
    </>
  );
};
