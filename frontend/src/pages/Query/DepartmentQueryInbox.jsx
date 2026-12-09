import React, { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { ArrowUpRight, CheckCircle, Inbox, Send, X } from "lucide-react";
import "./DepartmentQueryInbox.css";
import { QueryChatModal } from "./QueryChatModal";
import { QueryChatAttachmentsBar } from "./QueryChatAttachmentsBar";
import Pager from "../../components/Pager";
import { useDebounced } from "../../hooks/usePagedList";
import { useRefreshOnNavigate } from "../../hooks/useRefreshOnNavigate";
import { formatDateTimeDDMMYYYY } from "../../utils/dateFormat";
import {
  QUERY_CHAT_PARAM,
  QUERY_CHAT_POLL_MS,
  QUERY_INBOX_POLL_MS,
  mapChatMessages,
  messagesChanged,
  parseChatIdFromSearch,
  openQueryAttachmentFile,
  readApiResponse,
} from "./queryChatHelpers";
import { getAccessToken } from "../../utils/authSession";

const API_BASE_URL = "/api/query";

function currentMonthValue() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

const inboxStatusLabels = { new: "New", open: "In Progress", closed: "Closed" };

const getInboxStatus = (status) => {
  const normalized = String(status || "").trim().toLowerCase();
  return normalized === "open" || normalized === "closed" ? normalized : "new";
};

function QueryStatus({ status }) {
  const key = getInboxStatus(status);
  return <span className={`dept-query-status dept-query-status--${key}`}>{inboxStatusLabels[key]}</span>;
}

export const DepartmentQueryInbox = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const [, setSearchParams] = useSearchParams();
  const [queries, setQueries] = useState([]);
  const [pagination, setPagination] = useState(null);
  const [pageSelection, setPageSelection] = useState(null);
  const [activeChat, setActiveChat] = useState(null);
  const [chatMessage, setChatMessage] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [isSending, setIsSending] = useState(false);
  const [closingId, setClosingId] = useState(null);
  const [error, setError] = useState("");
  const [filterMonth, setFilterMonth] = useState(currentMonthValue);
  const [filterCircle, setFilterCircle] = useState("");
  const [filterStatus, setFilterStatus] = useState("all");
  const [searchDraft, setSearchDraft] = useState("");
  const employeeSearch = useDebounced(searchDraft.trim(), 300);
  const inboxRequest = useRef(null);
  const confirmedClosers = useRef(new Map());
  const params = new URLSearchParams();
  if (employeeSearch) params.set("search", employeeSearch);
  else if (filterMonth) params.set("month", filterMonth);
  if (filterCircle) params.set("circle", filterCircle);
  if (filterStatus !== "all") {
    params.set("status", filterStatus === "open" ? "in_progress" : filterStatus);
  }
  const filterKey = params.toString();
  const page = pageSelection?.filterKey === filterKey ? pageSelection.page : 1;
  params.set("page", String(page));
  const inboxParams = params.toString();
  const activeInboxParams = useRef(inboxParams);

  useEffect(() => {
    activeInboxParams.current = inboxParams;
  }, [inboxParams]);

  useEffect(() => {
    setPageSelection((previous) => previous?.filterKey === filterKey ? previous : null);
  }, [filterKey]);

  useEffect(() => () => inboxRequest.current?.abort(), []);
  const [circleOptions, setCircleOptions] = useState([]);
  const chatMessagesRef = useRef(null);
  const openChatRef = useRef(null);
  const restoreAttemptedRef = useRef(null);

  const setChatInUrl = useCallback((chatId) => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      if (chatId) {
        next.set(QUERY_CHAT_PARAM, String(chatId));
      } else {
        next.delete(QUERY_CHAT_PARAM);
      }
      return next;
    }, { replace: true });
  }, [setSearchParams]);

  const closeChatPanel = useCallback(() => {
    setActiveChat(null);
    setChatInUrl(null);
  }, [setChatInUrl]);

  const getAuthHeaders = () => {
    const token = getAccessToken();
    return token ? { Authorization: `Bearer ${token}` } : {};
  };

  const formatDateTime = (value) => formatDateTimeDDMMYYYY(value, "");

  const notifyQueryBadgeRefresh = () => {
    try {
      window.dispatchEvent(new CustomEvent("queryNotificationsUpdated"));
    } catch {
      /* no-op */
    }
  };

  const markQueryRead = async (queryId) => {
    if (!queryId) return;
    try {
      await fetch(`${API_BASE_URL}/queries/${queryId}/mark-read`, {
        method: "POST",
        headers: { ...getAuthHeaders() },
      });
      setQueries((prev) =>
        prev.map((q) =>
          q.id === queryId
            ? { ...q, hasUnreadReply: false, unreadReplyCount: 0 }
            : q
        )
      );
      notifyQueryBadgeRefresh();
    } catch {
      /* non-blocking */
    }
  };

  const mapInboxRow = (q) => ({
    id: q.id,
    title: q.title,
    department: q.department || "—",
    employeeName: q.employee_name || "Employee",
    employeeId: q.emp_id,
    status: q.status,
    closedBy: q.closed_by_name?.trim() || confirmedClosers.current.get(q.id),
    hasUnreadReply: Boolean(q.has_unread_reply),
    unreadReplyCount: Number(q.unread_reply_count || 0),
  });

  const fetchInbox = async ({ silent = false } = {}) => {
    if (silent && inboxRequest.current) return;
    inboxRequest.current?.abort();
    const controller = new AbortController();
    inboxRequest.current = controller;
    const qs = activeInboxParams.current;

    if (!silent) {
      setIsLoading(true);
      setError("");
    }
    try {
      const response = await fetch(`${API_BASE_URL}/queries?${qs}`, {
        headers: getAuthHeaders(),
        cache: "no-store",
        signal: controller.signal,
      });
      const { ok, data: result, error: parseError } = await readApiResponse(response);
      if (controller.signal.aborted || qs !== activeInboxParams.current) return;
      if (response.status === 403) {
        navigate("/queries", { replace: true });
        return;
      }
      if (!ok || !result.success) {
        throw new Error(parseError || result.message || "Failed to load department queries");
      }

      setQueries((result.queries || []).map(mapInboxRow));
      setPagination({ requestKey: qs, ...result.pagination });
    } catch (e) {
      if (!controller.signal.aborted && qs === activeInboxParams.current && !silent) {
        setQueries([]);
        setPagination(null);
        setError(e.message || "Unable to load department queries");
      }
    } finally {
      if (inboxRequest.current === controller) {
        inboxRequest.current = null;
        if (!silent && !controller.signal.aborted) setIsLoading(false);
      }
    }
  };

  const openQueryAttachment = async (queryId, storedName) => {
    try {
      await openQueryAttachmentFile(API_BASE_URL, queryId, storedName);
    } catch (e) {
      console.error("Open query attachment error:", e);
      setError(e.message || "Unable to open attachment");
    }
  };

  const openChat = useCallback(async (queryItem, options = {}) => {
    const { silent = false, skipUrl = false } = options;
    if (!queryItem?.id) return;
    if (!silent) setError("");
    try {
      const response = await fetch(`${API_BASE_URL}/queries/${queryItem.id}`, {
        method: "GET",
        headers: { ...getAuthHeaders() },
        cache: "no-store",
      });
      const { ok, data: result, error: parseError } = await readApiResponse(response);
      if (!ok || !result.success) {
        throw new Error(parseError || result.message || "Failed to load query details");
      }

      const messages = mapChatMessages(result.chat_messages, queryItem.id, formatDateTime);
      const attachments = Array.isArray(result.query?.attachments)
        ? result.query.attachments
        : (queryItem.attachments || []);
      const details = result.query || {};
      const nextChat = {
        id: queryItem.id,
        title: details.title || queryItem.title,
        status: details.status || queryItem.status,
        closedBy: details.closed_by_name?.trim() || confirmedClosers.current.get(queryItem.id),
        metadata: {
          employee: details.employee_name,
          email: details.employee_email,
          employeeId: details.emp_id,
          department: details.department,
          created: formatDateTime(details.created_at),
        },
        attachments,
        messages,
      };

      setActiveChat((prev) => {
        if (
          silent &&
          prev?.id === nextChat.id &&
          !messagesChanged(prev.messages, messages) &&
          prev.status === nextChat.status &&
          prev.closedBy === nextChat.closedBy &&
          prev.title === nextChat.title &&
          JSON.stringify(prev.metadata) === JSON.stringify(nextChat.metadata) &&
          JSON.stringify(prev.attachments || []) === JSON.stringify(attachments)
        ) {
          return prev;
        }
        return nextChat;
      });

      if (!skipUrl) {
        setChatInUrl(nextChat.id);
      }

      if (!silent) {
        await markQueryRead(queryItem.id);
      }
    } catch (e) {
      if (!silent) {
        setError(e.message || "Unable to load query details");
      }
    }
  }, [setChatInUrl]);

  openChatRef.current = openChat;

  const sendReply = async () => {
    if (!chatMessage.trim() || !activeChat || isSending) return;
    setIsSending(true);
    setError("");
    try {
      const response = await fetch(`${API_BASE_URL}/queries/${activeChat.id}/reply`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...getAuthHeaders(),
        },
        body: JSON.stringify({ reply_text: chatMessage.trim() }),
      });
      const { ok, data: result, error: parseError } = await readApiResponse(response);
      if (!ok || !result.success) {
        throw new Error(parseError || result.message || "Failed to send reply");
      }
      setChatMessage("");
      await openChat(activeChat);
      await fetchInbox();
    } catch (e) {
      setError(e.message || "Unable to send reply");
    } finally {
      setIsSending(false);
    }
  };

  const closeQuery = async (id) => {
    if (!window.confirm("Mark this query as resolved (closed)? Notifications and closure emails will be sent.")) return;
    setClosingId(id);
    setError("");
    try {
      const response = await fetch(`${API_BASE_URL}/queries/${id}/close`, {
        method: "POST",
        headers: { ...getAuthHeaders() },
      });
      const { ok, data: result, error: parseError } = await readApiResponse(response);
      if (!ok || !result.success) {
        throw new Error(parseError || result.message || "Failed to close query");
      }
      const closedBy = result.closed_by_name?.trim();
      if (closedBy) {
        confirmedClosers.current.set(id, closedBy);
      }
      await fetchInbox();
      if (activeChat?.id === id) {
        await openChat({ id: activeChat.id, title: activeChat.title });
      }
    } catch (e) {
      setError(e.message || "Unable to close query");
    } finally {
      setClosingId(null);
    }
  };

  useRefreshOnNavigate(() => {
    fetchInbox();
  }, [inboxParams]);

  useEffect(() => {
    if (!parseChatIdFromSearch(location.search)) {
      restoreAttemptedRef.current = null;
    }
  }, [location.search]);

  useEffect(() => {
    const chatId = parseChatIdFromSearch(location.search);
    if (!chatId || isLoading) return;
    if (activeChat?.id === chatId) return;
    if (restoreAttemptedRef.current === chatId) return;

    const fromList = queries.find((q) => q.id === chatId);
    const stub = fromList || { id: chatId, title: "Query", status: "Open" };
    restoreAttemptedRef.current = chatId;
    openChatRef.current?.(stub, { skipUrl: true, silent: true });
  }, [location.search, queries, isLoading, activeChat?.id]);

  useEffect(() => {
    const chatId = activeChat?.id;
    if (!chatId) return undefined;
    const poll = () => {
      if (typeof document !== "undefined" && document.visibilityState !== "visible") return;
      openChatRef.current?.({ id: chatId }, { silent: true, skipUrl: true });
    };
    const intervalId = window.setInterval(poll, QUERY_CHAT_POLL_MS);
    return () => window.clearInterval(intervalId);
  }, [activeChat?.id]);

  useEffect(() => {
    const intervalId = window.setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState !== "visible") return;
      fetchInbox({ silent: true });
    }, QUERY_INBOX_POLL_MS);
    return () => window.clearInterval(intervalId);
  }, [inboxParams]);

  useEffect(() => {
    if (!parseChatIdFromSearch(location.search)) {
      setActiveChat(null);
    }
  }, [location.search]);

  useEffect(() => {
    let cancelled = false;
    const token = getAccessToken();
    if (!token) return undefined;
    (async () => {
      try {
        const res = await fetch("/api/auth/master-options", {
          headers: { Authorization: `Bearer ${token}` },
        });
        const data = await res.json().catch(() => ({}));
        if (!cancelled && res.ok && data.success && Array.isArray(data.circles)) {
          setCircleOptions(data.circles);
        }
      } catch (_) {
        /* circles optional for filtering */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const resetFilters = () => {
    const month = currentMonthValue();
    if (page === 1 && filterMonth === month && !filterCircle && filterStatus === "all" && !employeeSearch) {
      void fetchInbox();
    }
    setFilterMonth(month);
    setFilterCircle("");
    setFilterStatus("all");
    setSearchDraft("");
    setPageSelection(null);
  };

  const hasCustomFilters =
    filterMonth !== currentMonthValue() || Boolean(filterCircle || employeeSearch) || filterStatus !== "all";

  useEffect(() => {
    const list = chatMessagesRef.current;
    if (list) list.scrollTop = list.scrollHeight;
  }, [activeChat?.messages]);

  const currentPage = pagination?.requestKey === inboxParams ? pagination : null;
  const visibleQueries = currentPage
    ? queries.filter((q) => filterStatus === "all" || getInboxStatus(q.status) === filterStatus)
    : [];
  const unreadQueryCount = visibleQueries.filter((q) => q.hasUnreadReply).length;
  const chatIsClosed = getInboxStatus(activeChat?.status) === "closed";

  return (
    <div className="dept-query-page">
      <div className="dept-query-card">
        <div className="dept-query-header">
          <div className="dept-query-heading"><Inbox size={24} aria-hidden /><h2>Department Query Inbox</h2></div>
          <p>
            Only queries assigned to your department are shown.
            {unreadQueryCount > 0 && (
              <span className="dept-inbox-unread-summary">
                {" "}
                {unreadQueryCount} on this page with unread {unreadQueryCount === 1 ? "message" : "messages"}.
              </span>
            )}
          </p>
        </div>

        <div className="dept-query-filters">
          <div className="dept-query-filter-field">
            <label htmlFor="dept-query-month">Month</label>
            <input
              id="dept-query-month"
              type="month"
              value={filterMonth}
              disabled={Boolean(employeeSearch)}
              onChange={(e) => setFilterMonth(e.target.value)}
            />
          </div>
          <div className="dept-query-filter-field">
            <label htmlFor="dept-query-circle">Circle</label>
            <select
              id="dept-query-circle"
              value={filterCircle}
              onChange={(e) => setFilterCircle(e.target.value)}
            >
              <option value="">All circles</option>
              {circleOptions.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>
          <div className="dept-query-filter-field">
            <label htmlFor="dept-query-status">Status</label>
            <select id="dept-query-status" value={filterStatus} onChange={(e) => setFilterStatus(e.target.value)}>
              <option value="all">All statuses</option>
              {Object.entries(inboxStatusLabels).map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </select>
          </div>
          <div className="dept-query-filter-field dept-query-employee-search">
            <label htmlFor="dept-query-employee-search">Search employee</label>
            <input
              id="dept-query-employee-search"
              type="search"
              value={searchDraft}
              maxLength={150}
              placeholder="Name, email, or employee ID"
              onChange={(event) => setSearchDraft(event.target.value)}
            />
          </div>
          <div className="dept-query-filter-actions">
            <button type="button" className="dept-filter-reset" onClick={resetFilters}>
              Reset
            </button>
          </div>
        </div>

        {employeeSearch && (
          <p className="dept-query-search-scope" role="status">
            Searching the current month and previous two for <strong>{employeeSearch}</strong>.{" "}
            <button type="button" className="dept-filter-reset" onClick={() => setSearchDraft("")}>Clear search</button>
          </p>
        )}

        {error && !activeChat && <div className="dept-query-error" role="alert">{error}</div>}

        <div className="dept-query-table-wrap">
          <table className="dept-query-table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Department</th>
                <th>Status</th>
                <th>Closed by</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {isLoading || (!currentPage && !error) ? (
                <tr>
                  <td colSpan="5" className="dept-empty">Loading...</td>
                </tr>
              ) : visibleQueries.length === 0 ? (
                <tr>
                  <td colSpan="5" className="dept-empty">
                    {hasCustomFilters
                      ? "No queries match your filters."
                      : "No queries for your department this month."}
                  </td>
                </tr>
              ) : (
                visibleQueries.map((q) => (
                  <tr
                    key={q.id}
                    className={q.hasUnreadReply ? "dept-query-row-unread" : undefined}
                  >
                    <td data-label="Name">
                      <div>
                        <strong>{q.employeeName}</strong>
                        {q.employeeId && <span className="dept-query-employee-id">{q.employeeId}</span>}
                      </div>
                    </td>
                    <td data-label="Department">
                      <span className="dept-dept-badge" title={q.department || ""}>
                        {q.department || "—"}
                      </span>
                    </td>
                    <td data-label="Status"><QueryStatus status={q.status} /></td>
                    <td data-label="Closed by">
                      {getInboxStatus(q.status) === "closed" ? q.closedBy || "Unknown" : "—"}
                    </td>
                    <td data-label="Actions">
                      <div className="dept-query-row-actions">
                        <button type="button" className="dept-chat-btn" onClick={() => openChat(q)}>
                          View details <ArrowUpRight size={15} aria-hidden />
                          {q.unreadReplyCount > 0 && (
                            <span className="dept-chat-unread-badge" aria-label={`${q.unreadReplyCount} unread replies`}>
                              {q.unreadReplyCount > 9 ? "9+" : q.unreadReplyCount}
                            </span>
                          )}
                        </button>
                        {getInboxStatus(q.status) !== "closed" && (
                          <button
                            type="button"
                            className="dept-close-query-btn"
                            disabled={closingId === q.id}
                            onClick={() => closeQuery(q.id)}
                          >
                            <CheckCircle size={14} aria-hidden /> {closingId === q.id ? "Closing…" : "Close"}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
        {currentPage && (
          <Pager
            page={currentPage.page}
            pages={currentPage.pages}
            total={currentPage.total}
            perPage={currentPage.per_page}
            onPage={(nextPage) => setPageSelection({ filterKey, page: nextPage })}
            loading={isLoading}
            noun="queries"
          />
        )}
      </div>

      <QueryChatModal
        open={Boolean(activeChat)}
        onClose={closeChatPanel}
        ariaLabelledBy="query-dept-chat-title"
      >
        {activeChat && (
          <div className="dept-chat-panel dept-chat-panel--modal">
            <div className="dept-chat-header">
              <div>
                <span className="dept-query-detail-label">Query details</span>
                <h3 id="query-dept-chat-title">{activeChat.title}</h3>
              </div>
              <div className="dept-chat-header-actions">
                {!chatIsClosed && (
                  <button
                    type="button"
                    className="dept-close-query-btn"
                    disabled={closingId === activeChat.id}
                    onClick={() => closeQuery(activeChat.id)}
                  >
                    <CheckCircle size={14} /> {closingId === activeChat.id ? "Closing…" : "Close query"}
                  </button>
                )}
                <button type="button" className="dept-close-btn" onClick={closeChatPanel} aria-label="Dismiss query details" autoFocus>
                  <X size={18} />
                </button>
              </div>
            </div>

            {error && <div className="dept-query-error dept-query-detail-error" role="alert">{error}</div>}

            <div className="dept-query-detail-body">
              <aside className="dept-query-metadata" aria-labelledby="dept-query-overview">
                <h4 id="dept-query-overview">Overview</h4>
                <dl>
                  <div><dt>Employee</dt><dd>{activeChat.metadata.employee || "—"}</dd></div>
                  <div><dt>Employee ID</dt><dd>{activeChat.metadata.employeeId || "—"}</dd></div>
                  <div><dt>Email</dt><dd>{activeChat.metadata.email || "—"}</dd></div>
                  <div><dt>Department</dt><dd>{activeChat.metadata.department || "—"}</dd></div>
                  <div><dt>Created</dt><dd>{activeChat.metadata.created || "—"}</dd></div>
                  <div><dt>Status</dt><dd><QueryStatus status={activeChat.status} /></dd></div>
                  {chatIsClosed && <div><dt>Closed by</dt><dd>{activeChat.closedBy || "Unknown"}</dd></div>}
                </dl>
                <QueryChatAttachmentsBar
                  attachments={activeChat.attachments}
                  label="Attachments"
                  onOpenFile={(file) => openQueryAttachment(activeChat.id, file)}
                />
              </aside>
              <section className="dept-query-conversation" aria-labelledby="dept-query-conversation">
                <h4 id="dept-query-conversation">Conversation</h4>
                <div className="dept-chat-messages" ref={chatMessagesRef}>
                  {activeChat.messages.map((m) => (
                    <div key={m.id} className={`dept-msg ${m.sender}`}>
                      <div className="dept-bubble">
                        <div className="dept-sender">{m.senderName}</div>
                        {m.text}
                        <span className="dept-time">{m.timestamp}</span>
                      </div>
                    </div>
                  ))}
                </div>
                {chatIsClosed ? (
                  <p className="dept-query-conversation-closed"><CheckCircle size={16} aria-hidden /> This query is closed.</p>
                ) : (
                  <form className="dept-chat-input" onSubmit={(event) => {
                    event.preventDefault();
                    void sendReply();
                  }}>
                    <input
                      value={chatMessage}
                      onChange={(e) => setChatMessage(e.target.value)}
                      placeholder="Reply as department"
                      aria-label="Reply as department"
                    />
                    <button type="submit" disabled={isSending || !chatMessage.trim()}>
                      <Send size={16} aria-hidden /> Send
                    </button>
                  </form>
                )}
              </section>
            </div>
          </div>
        )}
      </QueryChatModal>
    </div>
  );
};
