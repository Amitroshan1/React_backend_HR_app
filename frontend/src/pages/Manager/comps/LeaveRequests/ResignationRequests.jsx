import { useState } from "react";
import { useManagerPage } from "../../useManagerPage";
import { LoadMore } from "../../ManagerLoadMore";
import { RequestCard } from "../Requests/RequestCard";
import { actOnManagerRequest, fetchManagerRequests } from "../../api";

export const ResignationRequests = ({ statusFilter = "Pending", onRequestUpdated }) => {
  const [actingId, setActingId] = useState(null);

  const page = useManagerPage(statusFilter, async (options) => {
    const result = await fetchManagerRequests("resignation", statusFilter, options);
    const rows = result.items;
    const mapped = rows.map((r) => ({
      id: r.id,
      type: "Resignation",
      status: r.status,
      employeeName: r.employee_name || "N/A",
      reason: r.reason || "-",
    }));
    return { ...result, items: mapped };
  });
  const { requests, setRequests, loading, error, setError } = page;

  const handleAction = async (id, action) => {
    try {
      setActingId(id);
      await actOnManagerRequest("resignation", id, action);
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
      setError(e.message || "Unable to update resignation request");
    } finally {
      setActingId(null);
    }
  };

  if (loading) return <p>Loading resignation requests...</p>;
  if (error && !requests.length && page.cursor === null) return <p role="alert">{error}</p>;
  if (!requests.length && page.cursor === null) return <p>No resignation requests found.</p>;

  return (
    <>
      {requests.map((req) => (
        <RequestCard
          key={req.id}
          request={req}
          onAction={handleAction}
          isActing={actingId === req.id}
        />
      ))}
      <LoadMore page={page} />
    </>
  );
};