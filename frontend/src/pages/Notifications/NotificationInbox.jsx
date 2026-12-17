import { useCallback, useEffect, useRef, useState } from "react";
import { Bell, ArrowLeft, ArrowUpRight, RefreshCw, ChevronDown, Check, CalendarClock, MessageSquare, Mail, Package, FileText } from "lucide-react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { useUser } from "../../components/layout/UserContext";
import { getAccessToken } from "../../utils/authSession";
import { formatDateTimeDDMMYYYY } from "../../utils/dateFormat";
import { canAccessHrPanel, canAccessInventoryPanel, canAccessItPanel, isCompanyAdmin, isPlatformSuperAdmin } from "../../utils/planFeatures";
import "./NotificationInbox.css";

const PAGE_SIZE = 10;
const TYPE_ICONS = {
  query: MessageSquare,
  attendance_change: CalendarClock,
  leave_accrual: CalendarClock,
  official_email_request: Mail,
  daily_checkout: Package,
  asset_assignment_request: Package,
  noc_application: FileText,
  tenant_kyb: FileText,
};
const TYPE_LABELS = {
  daily_checkout: "Loan assets",
  official_email_request: "Official email",
  asset_assignment_request: "Asset assignments",
  attendance_change: "Attendance",
  noc_application: "Employee letters",
  leave_accrual: "Leave",
  query: "Queries",
  tenant_kyb: "Company verification",
};

function getDestination(notification, user) {
  const { type, entity_id: id, own_entity: own } = notification;
  if (!Number.isSafeInteger(id) || id <= 0) return null;
  const request = `?request=${id}`;

  switch (type) {
    case "query":
      return { path: `${own ? "/queries" : "/queries/inbox"}?chat=${id}`, label: "Open query" };
    case "daily_checkout":
      if (notification.entity_type === "loan_borrower") return {path:"/daily-assets"+request,label:"Open my loans"};
      if (notification.entity_type === "loan_finance") return {path:"/finance?loanReview="+id,label:"Review proposal"};
      if (canAccessItPanel(user)) return { path: `/it/daily-checkout${request}`, label: "Open loan request" };
      return canAccessInventoryPanel(user) ? { path: `/it/inventory/daily-checkout${request}`, label: "Open loan request" } : null;
    case "official_email_request":
      if (own) return canAccessHrPanel(user)
        ? { path: `/hr?view=generate_official_email&request=${id}`, label: "Open email request" } : null;
      return canAccessItPanel(user) ? { path: `/it/official-email-requests${request}`, label: "Open email request" } : null;
    case "asset_assignment_request":
      return canAccessItPanel(user) ? { path: `/it/asset-assignment-requests${request}`, label: "Open assignment request" } : null;
    case "attendance_change":
      if (own) return { path: "/attendance/change-requests", label: "Open attendance requests" };
      return user?.has_manager_access || isCompanyAdmin(user) || isPlatformSuperAdmin(user) || /^(manager|managers)$/i.test(user?.emp_type || "")
        ? { path: "/manager", state: { notificationTab: "attendance-changes" }, label: "Open attendance approvals" } : null;
    case "noc_application":
      if (own) return { path: "/noc-application", label: "Open my requests" };
      return canAccessHrPanel(user) ? { path: "/hr?view=noc_requests", label: "Open employee letters" } : null;
    case "leave_accrual":
      return { path: "/leaves", label: "Open leave balance" };
    case "tenant_kyb":
      return isPlatformSuperAdmin(user) ? { path: "/admin/kyb", label: "Open verification queue" } : null;
    default:
      return null;
  }
}

async function notificationApi(path, { body, signal } = {}) {
  const token = getAccessToken();
  const headers = token ? { Authorization: `Bearer ${token}` } : {};
  if (body) headers["Content-Type"] = "application/json";
  const response = await fetch(`/api/notifications${path}`, {
    method: body ? "POST" : "GET",
    headers,
    body: body ? JSON.stringify(body) : undefined,
    credentials: "include",
    cache: "no-store",
    signal,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || !data.success) throw new Error(data.message || "Unable to update notifications. Try again.");
  return data;
}

function Inbox({ user }) {
  const [params, setParams] = useSearchParams();
  const unreadOnly = params.get("view") === "unread";
  const [rows, setRows] = useState([]);
  const [cursor, setCursor] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState(null);
  const [listError, setListError] = useState("");
  const [actionError, setActionError] = useState("");
  const request = useRef(null);
  const actionRequest = useRef(null);
  const navigate = useNavigate();
  const location = useLocation();
  const filterOptions = { replace: true, state: location.state };

  function goBack() {
    if (location.state?.fromNotificationBell && window.history.state?.idx > 0) {
      navigate(-1);
      return;
    }
    const admin = isPlatformSuperAdmin(user) || isCompanyAdmin(user);
    navigate(admin ? "/admin" : "/dashboard", { replace: true });
  }

  const load = useCallback(async (before = null) => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setListError("");
    if (before === null) {
      setRows([]);
      setCursor(null);
    }
    const query = new URLSearchParams({ limit: String(PAGE_SIZE) });
    if (unreadOnly) query.set("unread", "1");
    if (before !== null) query.set("before", String(before));
    try {
      const data = await notificationApi(`/?${query}`, { signal: controller.signal });
      if (controller.signal.aborted) return;
      setRows((previous) => before === null ? data.notifications : [...previous, ...data.notifications]);
      setCursor(data.next_cursor ?? null);
    } catch (error) {
      if (!controller.signal.aborted) setListError(error.message);
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, [unreadOnly]);

  useEffect(() => {
    void load();
    return () => request.current?.abort();
  }, [load, location.key]);

  useEffect(() => () => actionRequest.current?.abort(), []);

  async function dismissUnread(row, destination) {
    if (actionRequest.current) return;
    setActionError("");
    if (row.is_read && destination) {
      navigate(destination.path, { state: destination.state });
      return;
    }
    const controller = new AbortController();
    actionRequest.current = controller;
    setBusyId(row.id);
    try {
      await notificationApi("/mark-read", { signal: controller.signal, body: { ids: [row.id] } });
      if (controller.signal.aborted) return;
      setRows((current) => unreadOnly
        ? current.filter((entry) => entry.id !== row.id)
        : current.map((entry) => entry.id === row.id ? { ...entry, is_read: true } : entry));
      window.dispatchEvent(new Event("notificationsUpdated"));
      if (destination) navigate(destination.path, { state: destination.state });
    } catch (error) {
      if (!controller.signal.aborted) setActionError(error.message);
    } finally {
      actionRequest.current = null;
      if (!controller.signal.aborted) setBusyId(null);
    }
  }

  return (
    <section className="notification-inbox" aria-label="Notification inbox" aria-busy={loading}>
      <button className="notification-inbox__back" type="button" onClick={goBack}>
        <ArrowLeft size={17} aria-hidden="true" /> Back
      </button>
      <header className="notification-inbox__header">
        <span className="notification-inbox__bell"><Bell aria-hidden="true" size={24} /></span>
        <h1>Notifications</h1>
        <button className="notification-inbox__refresh" type="button" disabled={loading || busyId !== null} onClick={() => load()} aria-label="Refresh">
          <RefreshCw aria-hidden="true" size={16} /><span>Refresh</span>
        </button>
      </header>
      <div className="notification-inbox__toolbar">
        <div className="notification-inbox__filters" role="group" aria-label="Filter notifications">
          <button type="button" aria-pressed={!unreadOnly} disabled={busyId !== null} onClick={() => setParams({}, filterOptions)}>All</button>
          <button type="button" aria-pressed={unreadOnly} disabled={busyId !== null} onClick={() => setParams({ view: "unread" }, filterOptions)}>Unread</button>
        </div>
        <span className="notification-inbox__count" role="status">
          {(!loading || rows.length > 0) && !listError &&
            `${rows.length} notification${rows.length === 1 ? "" : "s"} loaded`}
        </span>
      </div>

      {listError && <p className="notification-inbox__error" role="alert">{listError}</p>}
      {actionError && <p className="notification-inbox__error" role="alert">{actionError}</p>}
      {rows.length > 0 && (
        <ul className="notification-inbox__list">
          {rows.map((row) => {
            const destination = getDestination(row, user);
            const Icon = TYPE_ICONS[row.type] || Bell;
            const unread = !row.is_read && !row.resolved_at;
            return (
              <li key={row.id} className={`notification-inbox__row${unread ? " notification-inbox__row--unread" : ""}`}>
                <span className="notification-inbox__icon"><Icon size={19} aria-hidden="true" /></span>
                <div className="notification-inbox__content">
                  <div className="notification-inbox__meta">
                    <span>{TYPE_LABELS[row.type] || "Notification"}</span>
                    <time dateTime={row.created_at}>{formatDateTimeDDMMYYYY(row.created_at)}</time>
                    {row.resolved_at && <span>Resolved</span>}
                    {unread && <span className="notification-inbox__unread">Unread</span>}
                  </div>
                  <h2>{row.title}</h2>
                  {row.body && <p>{row.body}</p>}
                </div>
                {(destination || unread) && (
                  <div className="notification-inbox__actions">
                    {destination && <button type="button" className="notification-inbox__open" disabled={busyId !== null || loading} onClick={() => dismissUnread(row, destination)}>
                      {destination.label}<ArrowUpRight aria-hidden="true" size={16} />
                    </button>}
                    {unread && <button type="button" className="notification-inbox__secondary" disabled={busyId !== null || loading} onClick={() => dismissUnread(row)}>
                      <Check size={16} aria-hidden="true" />{busyId === row.id ? "Saving…" : "Mark as read"}
                    </button>}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {!loading && !listError && rows.length === 0 && cursor === null && (
        <div className="notification-inbox__empty" role="status">
          <Bell size={30} aria-hidden="true" />
          <p>{unreadOnly ? "You have no unread notifications." : "You have no notifications yet."}</p>
        </div>
      )}
      {loading && <p className="notification-inbox__status" role="status">Loading notifications…</p>}
      {cursor !== null && (
        <button className="notification-inbox__secondary notification-inbox__more" type="button" disabled={loading || busyId !== null} onClick={() => load(cursor)}>
          Load more <ChevronDown size={16} aria-hidden="true" />
        </button>
      )}
    </section>
  );
}

export default function NotificationInbox() {
  const { userData } = useUser();
  const user = userData.user;
  return <Inbox key={`${user?.tenant_id ?? ""}:${user?.id ?? ""}`} user={user} />;
}
