import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { formatDateTimeDDMMYYYY } from "../../../utils/dateFormat";
import { downloadActivityLogExcelAPI, fetchActivityLogAPI } from "../Data";
import { ACTION_LABELS, activityActionsForScope } from "./contracts";
import { INV_CATEGORIES } from "../inventoryCategories";
import { positiveInt, useInventoryNavigation, useInventoryQuery } from "../InventoryPage/inventoryNavigation";
import "./ActivityLogPage.css";

function monthRange(ym) {
  if (!ym || !/^\d{4}-\d{2}$/.test(ym)) return { from: "", to: "" };
  const [y, m] = ym.split("-").map(Number);
  const last = new Date(y, m, 0).getDate();
  return {
    from: `${ym}-01`,
    to: `${ym}-${String(last).padStart(2, "0")}`,
  };
}

function isMobileTabletType(hwType) {
  const t = String(hwType || "").trim().toLowerCase();
  return t === "mobile" || t === "tablet";
}

function isLaptopLikeType(hwType) {
  const t = String(hwType || "").trim().toLowerCase();
  return t === "laptop" || t === "desktop";
}

/** Compact device identity lines for the activity Asset cell. */
function deviceDetailLines(row) {
  const lines = [];
  const hw = String(row?.hwType || "").trim();
  if (hw) lines.push({ label: "Type", value: hw });

  const brand = String(row?.brand || "").trim();
  const make = String(row?.make || "").trim();
  const model = String(row?.model || "").trim();
  if (isMobileTabletType(hw)) {
    const phoneModel = make || model;
    if (brand && phoneModel) lines.push({ label: "Model", value: `${brand} · ${phoneModel}` });
    else if (brand || phoneModel) lines.push({ label: "Model", value: brand || phoneModel });
    const imei = String(row?.imei || row?.imei1 || row?.imei2 || "").trim();
    if (imei) lines.push({ label: "IMEI", value: imei });
    const project = String(row?.projectCode || "").trim();
    if (project) lines.push({ label: "Project", value: project });
  } else if (isLaptopLikeType(hw)) {
    if (brand && make) lines.push({ label: "Brand / Make", value: `${brand} · ${make}` });
    else if (brand || make) lines.push({ label: "Brand", value: brand || make });
    const code = String(row?.laptopCode || row?.unitCode || "").trim();
    if (code) lines.push({ label: hw === "Desktop" ? "Desktop Code" : "Laptop Code", value: code });
  } else {
    if (brand && (make || model)) {
      lines.push({ label: "Brand / Model", value: `${brand} · ${make || model}` });
    } else if (brand || make || model) {
      lines.push({ label: "Brand / Model", value: brand || make || model });
    }
    const code = String(row?.laptopCode || row?.unitCode || "").trim();
    if (code) lines.push({ label: "Code", value: code });
  }

  const serial = String(row?.serialNumber || "").trim();
  if (serial) lines.push({ label: "Serial", value: serial });
  const location = String(row?.deviceLocation || "").trim();
  if (location) lines.push({ label: "Location", value: location });
  return lines;
}

export default function ActivityLogPage({ defaultScope = "inventory", embedded = false, initialMonth = "" }) {
  const navigate = useNavigate();
  const { back } = useInventoryNavigation();
  const [params, update] = useInventoryQuery();
  const isInventory = defaultScope === "inventory";
  const isParcel = defaultScope === "parcel";
  const lockScope = isParcel || embedded;
  const backTo = isInventory ? "/it/inventory" : "/it";

  const scopeParam = params.get("scope");
  const scope = !lockScope && ["inventory", "it", "all"].includes(scopeParam) ? scopeParam : defaultScope;
  const monthParam = params.get("month") ?? initialMonth;
  const month = /^\d{4}-\d{2}$/.test(monthParam || "") ? monthParam : "";
  const actionOptions = useMemo(() => activityActionsForScope(scope), [scope]);
  const action = actionOptions.includes(params.get("action")) ? params.get("action") : "";
  const category = INV_CATEGORIES.includes(params.get("category")) ? params.get("category") : "";
  const qApplied = params.get("q") || "";
  const [q, setQ] = useState(qApplied);
  const page = positiveInt(params.get("page"));
  const [rows, setRows] = useState([]);
  const [pagination, setPagination] = useState({ page: 1, limit: 50, total: 0, totalPages: 1 });
  const [loading, setLoading] = useState(true);
  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState("");
  const [exporting, setExporting] = useState(false);

  useEffect(() => setQ(qApplied), [qApplied]);

  const range = useMemo(() => monthRange(month), [month]);

  const filters = useMemo(
    () => ({
      scope,
      action,
      q: qApplied,
      from: range.from,
      to: range.to,
      inventoryCategory:
        scope === "inventory" || scope === "all" ? category : "",
      page,
      limit: defaultScope === "it" ? 10 : 50,
    }),
    [scope, action, qApplied, range.from, range.to, category, page, defaultScope],
  );

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    async function load() {
      setLoading(true);
      setError("");
      try {
        const data = await fetchActivityLogAPI({ ...filters, signal });
        if (signal.aborted) return;
        setRows(Array.isArray(data?.transitions) ? data.transitions : []);
        setPagination(data?.pagination || { page: 1, limit: 50, total: 0, totalPages: 1 });
      } catch (err) {
        if (signal.aborted) return;
        setError(err?.message || "Could not load activity log");
        setRows([]);
        setPagination({ page: 1, limit: 50, total: 0, totalPages: 1 });
      } finally {
        if (!signal.aborted) setLoading(false);
      }
    }
    void load();
    return () => controller.abort();
  }, [filters, refresh]);

  const onExport = async () => {
    setExporting(true);
    setError("");
    try {
      await downloadActivityLogExcelAPI(filters, `${defaultScope}-activity`);
    } catch (err) {
      setError(err?.message || "Excel export failed");
    } finally {
      setExporting(false);
    }
  };

  const kicker = isParcel
    ? "Import/Export"
    : isInventory
      ? "Inventory"
      : "IT · Asset Management";
  const title = isParcel ? "Import/Export activity log" : "Activity log";
  const subtitle = isParcel
    ? "Import and export movements only — stock and IT assignment events are excluded."
    : isInventory
      ? "Inventory stock movements for audit — add, assign, repair, remove. Import/export is in Import/Export Log."
      : "Every recorded movement for audit — add, assign, repair, remove.";
  const emptyHint = isParcel
    ? "No import/export events in this range."
    : isInventory
      ? (month
        ? "No inventory movements in this month. Clear the month to see every month."
        : "No inventory movements match this action. Import/export events are listed under Import/Export → Import/Export Log.")
      : (month
        ? "No movements in this month. Clear the month to see every month."
        : "No movements match this action. New inventory and IT actions are logged automatically.");

  return (
    <div className={`alog-page${embedded ? " alog-page--embedded" : ""}`}>
      <div className="alog-container">
        {!embedded ? (
          <header className="alog-topbar">
            <button type="button" className="alog-back" onClick={() => isInventory ? back(backTo) : navigate(backTo)}>
              ← Back
            </button>
            <div className="alog-title-block">
              <p className="alog-kicker">{kicker}</p>
              <h1 className="alog-title">{title}</h1>
            </div>
            <p className="alog-total">
              {loading ? "Loading…" : (
                <>
                  <strong>{pagination.total || 0}</strong> event{(pagination.total || 0) === 1 ? "" : "s"}
                </>
              )}
            </p>
          </header>
        ) : (
          <div className="alog-embedded-meta">
            <p className="alog-sub alog-sub--tight">{subtitle}</p>
            <p className="alog-total">
              {loading ? "Loading…" : (
                <>
                  <strong>{pagination.total || 0}</strong> event{(pagination.total || 0) === 1 ? "" : "s"}
                </>
              )}
            </p>
          </div>
        )}

        {!embedded ? <p className="alog-sub">{subtitle}</p> : null}

        <div className="alog-filters">
          {!lockScope ? (
            <label>
              Scope
              <select
                value={scope}
                onChange={(e) => {
                  const nextScope = e.target.value;
                  const nextActions = activityActionsForScope(nextScope);
                  update({ scope: nextScope, action: nextActions.includes(action) ? action : null, page: null });
                }}
              >
                <option value="inventory">Inventory movements</option>
                <option value="it">IT assignments / returns</option>
                <option value="all">All activity</option>
              </select>
            </label>
          ) : null}
          <label>
            Month
            <input
              type="month"
              value={month}
              aria-label={month ? "Month" : "All months"}
              onChange={(e) => update({ month: e.target.value, page: null })}
            />
          </label>
          <label>
            Action
            <select
              value={action}
              onChange={(e) => update({ action: e.target.value, page: null })}
            >
              <option value="">All actions</option>
              {actionOptions.map((code) => (
                <option key={code} value={code}>
                  {ACTION_LABELS[code] || code}
                </option>
              ))}
            </select>
          </label>
          {!isParcel && (scope === "inventory" || scope === "all") ? (
            <label>
              Category
              <select
                value={category}
                onChange={(e) => update({ category: e.target.value, page: null })}
              >
                <option value="">All categories</option>
                {INV_CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          <div className="alog-search">
            <input
              type="search"
              placeholder={
                isParcel
                  ? "Search import/export code, destination, remark…"
                  : "Search remark, action, serial…"
              }
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  update({ q: q.trim(), page: null });
                }
              }}
            />
            <button
              type="button"
              className="alog-btn"
              onClick={() => update({ q: q.trim(), page: null })}
            >
              Search
            </button>
          </div>
          <button type="button" className="alog-btn alog-btn--ghost" onClick={() => setRefresh((value) => value + 1)} disabled={loading}>
            Refresh
          </button>
          <button type="button" className="alog-btn" onClick={onExport} disabled={exporting}>
            {exporting ? "Exporting…" : "Export Excel"}
          </button>
        </div>

        {error ? <p className="alog-error">{error}</p> : null}

        <div className="alog-table-wrap it-m-scroll--cards">
          <table className="alog-table">
            <thead>
              <tr>
                <th>When (IST)</th>
                <th>Action</th>
                <th>Asset</th>
                <th>Device details</th>
                <th>Category</th>
                <th>From → To</th>
                <th>By</th>
                <th>Remark</th>
              </tr>
            </thead>
            <tbody>
              {loading || rows.length === 0 ? (
                <tr>
                  <td colSpan={8} className="alog-empty it-m-empty">
                    {loading ? "Loading events…" : emptyHint}
                  </td>
                </tr>
              ) : (
                rows.map((row) => {
                  const details = deviceDetailLines(row);
                  return (
                  <tr key={row.id || row.transitionCode}>
                    <td data-label="When (IST)">
                      <time dateTime={row.occurredAt || undefined}>
                        {formatDateTimeDDMMYYYY(row.occurredAt, "—", { includeSeconds: true })}
                      </time>
                    </td>
                    <td data-label="Action">
                      <span className="alog-action">{row.actionLabel || row.actionCode}</span>
                    </td>
                    <td data-label="Asset">
                      <div className="alog-asset">
                        <strong>{row.assetName || "—"}</strong>
                        {row.hwType ? <span className="alog-hw-type">{row.hwType}</span> : null}
                      </div>
                    </td>
                    <td data-label="Device details">
                      {details.length ? (
                        <div className="alog-device-details">
                          {details.map((d) => (
                            <div key={`${d.label}-${d.value}`} className="alog-device-line">
                              <span className="alog-device-label">{d.label}</span>
                              <span className="alog-device-value" title={d.value}>{d.value}</span>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <span className="alog-muted">—</span>
                      )}
                    </td>
                    <td data-label="Category">{row.inventoryCategory || "—"}</td>
                    <td className="alog-status" data-label="From → To">
                      {(row.fromStatus || "—") + " → " + (row.toStatus || "—")}
                    </td>
                    <td data-label="By">{row.actor?.name || "—"}</td>
                    <td className="alog-remark" data-label="Remark" title={row.remark || ""}>
                      {row.remark || "—"}
                    </td>
                  </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {pagination.totalPages > 1 ? (
          <div className="alog-pager">
            <button
              type="button"
              className="alog-btn alog-btn--ghost"
              disabled={page <= 1 || loading}
              onClick={() => update({ page: page - 1 })}
            >
              Previous
            </button>
            <span>
              Page {pagination.page} / {pagination.totalPages}
            </span>
            <button
              type="button"
              className="alog-btn alog-btn--ghost"
              disabled={page >= pagination.totalPages || loading}
              onClick={() => update({ page: page + 1 })}
            >
              Next
            </button>
          </div>
        ) : null}
      </div>
    </div>
  );
}
