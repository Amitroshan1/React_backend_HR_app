
import { useState, useCallback, useEffect, useMemo } from "react";
import { toast } from "react-toastify";
import { useRefreshOnNavigate } from "../../../hooks/useRefreshOnNavigate";
import { usePagedList } from "../../../hooks/usePagedList";
import { useInventoryListFilters } from "./inventoryNavigation";
import Pager from "../../../components/Pager";
import { isPagedScreenEnabled } from "../../../utils/pagedScreens";
import {
  buildDeletedLogApiPayload,
  createDeletedLogAPI,
  deleteAssetUnitAPI,
  fetchInventoryRemovedITPageAPI,
  getAssetUnitsFromStorage,
  toastITApiFailure,
  toLocalRemovedIT,
  getRemovedITAssets,
  getSoftwareInventory,
  removeFromRemovedIT,
  removeRemovedITAssetAPI,
  returnSoftwareLicenseAPI,
  setUnitStatusAPI,
  syncDeletedLogsFromAPI,
  syncITDataFromAPI,
  syncRemovedITFromAPI
} from "../Data";
import "./InventoryDashboard.css";
import "./RemovedITAssets.css";
import {
  InventoryPanel,
  InventoryFiltersInner,
  InventoryFilterSearch,
  InventoryCategoryTabs,
} from "./InventoryPanel";

// ─────────────────────────────────────────────────────────────────────────────
// Constants
// ─────────────────────────────────────────────────────────────────────────────

const CATEGORIES = ["All", "Hardware", "Accessories", "Consumables"];

const CATEGORY_COLORS = {
  Hardware:    { bg: "#eff6ff", text: "#2563eb", dot: "#3b82f6" },
  Software:    { bg: "#f5f3ff", text: "#7c3aed", dot: "#8b5cf6" },
  Accessories: { bg: "#f0fdf4", text: "#16a34a", dot: "#22c55e" },
  Consumables: { bg: "#fff7ed", text: "#ea580c", dot: "#f97316" },
};

const searchText = (value) => String(value ?? "").toLowerCase();

const PER_PAGE = 25;

const selectServerAssets = (body) =>
  Array.isArray(body?.removed_assets) ? body.removed_assets.map(toLocalRemovedIT) : [];
const selectCategoryCounts = (body) => body?.counts || {};
const assetMatchesSearch = (asset, needle) =>
  searchText(asset.name).includes(needle) ||
  searchText(asset.id).includes(needle) ||
  searchText(asset.owner).includes(needle);

const noPreparation = async () => {};

function resolveAssetForDeadAction(asset) {
  const cat = String(asset?.category || "").trim().toLowerCase();
  if (cat === "software") {
    const sw = getSoftwareInventory() || [];
    let lic = null;
    if (asset.assetUnitId != null && asset.assetUnitId !== "") {
      lic = sw.find((s) => String(s.id) === String(asset.assetUnitId));
    }
    if (!lic && asset.name) {
      const nameKey = asset.name.trim().toLowerCase();
      lic = sw.find((s) => String(s.name || "").trim().toLowerCase() === nameKey);
    }
    return lic ? { kind: "software", row: lic } : null;
  }

  const units = getAssetUnitsFromStorage() || [];
  let unit = null;
  if (asset.assetUnitId != null && asset.assetUnitId !== "") {
    unit = units.find((u) => String(u.id) === String(asset.assetUnitId));
  }
  if (!unit && asset.name) {
    const nameKey = asset.name.trim().toLowerCase();
    unit = units.find((u) => {
      const labels = [u.assetName, u.brand, u.make].filter(Boolean).map((v) =>
        String(v).trim().toLowerCase(),
      );
      return labels.includes(nameKey);
    });
  }
  return unit ? { kind: "unit", row: unit } : null;
}

async function dismissRemovedITRecord(asset) {
  const id = asset?.id;
  const isServerId = id != null && /^\d+$/.test(String(id));
  if (isServerId) {
    await removeRemovedITAssetAPI(Number(id));
  } else if (id != null) {
    removeFromRemovedIT(id);
  }
  await syncRemovedITFromAPI();
}

// ─────────────────────────────────────────────────────────────────────────────
// AssetTable
// ─────────────────────────────────────────────────────────────────────────────

function AssetTable({ assets, onView, loading = false }) {
  if (assets.length === 0) {
    return (
      <div className="empty-state">
        <svg width="48" height="48" viewBox="0 0 24 24" fill="none" aria-hidden>
          <rect x="3" y="3" width="18" height="18" rx="3" stroke="#cbd5e1" strokeWidth="1.5" />
          <path d="M9 12h6M12 9v6" stroke="#cbd5e1" strokeWidth="1.5" strokeLinecap="round" />
        </svg>
        <p>{loading ? "Loading…" : "No removed IT assets found"}</p>
      </div>
    );
  }

  return (
    <div className="inv-table-scroll inv-table-scroll--responsive it-m-scroll--cards">
      <table className="inv-table">
        <thead>
          <tr>
            {["Asset Name", "Asset ID", "Category", "Owner / Assignee", "Detail"].map((h) => (
              <th key={h}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {assets.map((asset) => {
            const c = CATEGORY_COLORS[asset.category] || {};
            return (
              <tr key={asset.id}>
                <td data-label="Asset Name">
                  <div className="asset-name-cell">
                    <div className="asset-icon">{(asset.name || "?").charAt(0)}</div>
                    <span className="asset-name-text">{asset.name}</span>
                  </div>
                </td>
                <td data-label="Asset ID">
                  <code className="asset-id-code">{asset.id}</code>
                </td>
                <td data-label="Category">
                  <span className="cat-badge" style={{ background: c.bg, color: c.text }}>
                    <span className="cat-badge__dot" style={{ background: c.dot }} />
                    {asset.category}
                  </span>
                </td>
                <td data-label="Owner / Assignee">
                  <div className="owner-cell">
                    <div className="owner-avatar">
                      {(asset.owner || "?").split(" ").map((w) => w[0]).join("").slice(0, 2)}
                    </div>
                    <span className="owner-name">{asset.owner || "—"}</span>
                  </div>
                </td>
                <td data-label="Detail">
                  <button type="button" className="view-btn" onClick={() => onView(asset)}>
                    View
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// ActionModal
// ─────────────────────────────────────────────────────────────────────────────

/** `prepare` runs before an action; it must leave the units / licenses the action looks up in localStorage. */
function ActionModal({ asset, onClose, onActionDone, prepare = noPreparation }) {
  const [showDeadConfirm, setShowDeadConfirm] = useState(false);
  const [deadReason, setDeadReason] = useState("");
  const [submitted, setSubmitted] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  if (!asset) return null;

  const c = CATEGORY_COLORS[asset.category] || {};

  // Send to Repair — moves asset unit to "repair" status in assetUnits
  const handleRepair = () => {
    void (async () => {
      try {
        await prepare();
        const resolved = resolveAssetForDeadAction(asset);
        if (resolved?.kind === "unit" && resolved.row?.id) {
          await setUnitStatusAPI({ unitId: resolved.row.id, status: "repair" });
        }
        await dismissRemovedITRecord(asset);
        await syncITDataFromAPI();
        setSubmitted("repair");
        toast.success(`"${asset.name}" sent to repair.`);
        onActionDone?.();
      } catch (err) {
        console.error("[RemovedITAssets] Repair action failed:", err);
        toastITApiFailure(err, "Could not send this asset to repair on the server.");
      }
    })();
  };

  const handleDeadAssetClick = () => {
    if (!showDeadConfirm) {
      setShowDeadConfirm(true);
      return;
    }
    if (!deadReason.trim()) {
      setError("Please enter a reason.");
      return;
    }

    void (async () => {
      setBusy(true);
      setError("");
      try {
        await prepare();
        const deletedId = `del-${Date.now()}-${Math.random().toString(36).slice(2)}`;
        const resolved = resolveAssetForDeadAction(asset);
        const reasonText = [asset.itReason, deadReason.trim()]
          .filter(Boolean)
          .join(" — ");

        if (resolved?.kind === "software") {
          const lic = resolved.row;
          try {
            await returnSoftwareLicenseAPI(lic.id);
          } catch {
            /* license may already be unassigned */
          }
          await createDeletedLogAPI({
            delete_code: deletedId,
            asset_unit_id: null,
            inventory_item_id: lic.inventoryId ? Number(lic.inventoryId) || null : null,
            deleted_by_name: "IT Management",
            asset_name: lic.name || asset.name,
            category: "Software",
            serial_number: "",
            reason: reasonText,
          });
        } else if (resolved?.kind === "unit") {
          const unit = resolved.row;
          await createDeletedLogAPI(
            buildDeletedLogApiPayload(unit, "IT Management", reasonText, deletedId),
          );
          await deleteAssetUnitAPI(unit.id);
        } else {
          await createDeletedLogAPI({
            delete_code: deletedId,
            asset_unit_id: asset.assetUnitId ? Number(asset.assetUnitId) || null : null,
            inventory_item_id: asset.inventoryId ? Number(asset.inventoryId) || null : null,
            deleted_by_name: "IT Management",
            asset_name: asset.name,
            category: asset.category,
            serial_number: asset.serialNumber || "",
            reason: reasonText,
          });
        }

        await syncDeletedLogsFromAPI();
        await syncITDataFromAPI();
        await dismissRemovedITRecord(asset);
        setSubmitted("dead");
        toast.success(`"${asset.name}" moved to Dead Assets.`);
        onActionDone?.();
      } catch (err) {
        console.error("[RemovedITAssets] Dead asset failed:", err);
        toastITApiFailure(err, "Could not move this asset to Dead Assets.");
      } finally {
        setBusy(false);
      }
    })();
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-box" onClick={(e) => e.stopPropagation()}>
        <button
          type="button"
          className="ria-modal-close-btn"
          onClick={onClose}
          aria-label="Close"
        >
          ×
        </button>

        {/* Header */}
        <div className="modal-header">
          <div>
            <p className="modal-sub">Asset Action Panel</p>
            <h2 className="modal-title">{asset.name}</h2>
          </div>
        </div>

        {/* Meta chips */}
        <div className="modal-meta-row">
          <div className="modal-meta-chip">
            <span className="modal-meta-label">ID</span>
            <span className="modal-meta-val modal-meta-val--mono">{asset.id}</span>
          </div>
          <div className="modal-meta-chip">
            <span className="modal-meta-label">Category</span>
            <span className="cat-badge" style={{ background: c.bg, color: c.text }}>
              <span className="cat-badge__dot" style={{ background: c.dot }} />
              {asset.category}
            </span>
          </div>
          <div className="modal-meta-chip">
            <span className="modal-meta-label">Assigned To</span>
            <span className="modal-meta-val">{asset.owner || "—"}</span>
          </div>
        </div>

        <div className="modal-divider" />

        {/* ── Success screen ── */}
        {submitted ? (
          <div className="success-box">
            <div className="success-icon">{submitted === "repair" ? "🔧" : "☠️"}</div>
            <p className="success-title">
              {submitted === "repair" ? "Sent to Repair" : "Moved to Dead Assets"}
            </p>
            <p className="success-sub">
              {submitted === "repair"
                ? "This asset has been queued for repair successfully."
                : "This asset is listed under IT Inventory → Dead Assets."}
            </p>
            <button className="btn-done" onClick={onClose}>Done</button>
          </div>
        ) : (
          <>
            {/* IT Management reason */}
            <div className="it-reason-block">
              <div className="it-reason-block__header">
                <span className="it-reason-block__badge">IT Management</span>
                <span className="it-reason-block__label">Reason sent from IT</span>
              </div>
              <p className="it-reason-block__text">{asset.itReason || "No reason provided."}</p>
            </div>

            {showDeadConfirm && (
              <div className="field-group perm-reason-block">
                <label className="field-label">
                  Reason for Dead Asset<span className="required"> *</span>
                </label>
                <textarea
                  className={`field-textarea ${error ? "err" : ""}`}
                  rows={3}
                  placeholder="Why is this asset being written off as dead?"
                  value={deadReason}
                  onChange={(e) => {
                    setDeadReason(e.target.value);
                    setError("");
                  }}
                />
                {error && <span className="ria-field-err">{error}</span>}
              </div>
            )}

            {/* Action buttons */}
            <div className="modal-action-row">
              <button className="btn-repair" onClick={handleRepair}>
                <svg width="15" height="15" viewBox="0 0 20 20" fill="none">
                  <path
                    d="M14.5 2.5a3 3 0 00-4.24 4.24L3 14l3 3 7.26-7.26A3 3 0 0014.5 2.5z"
                    stroke="white" strokeWidth="1.5" strokeLinejoin="round"
                  />
                </svg>
                Send to Repair
              </button>

              <button
                type="button"
                className={`btn-remove ${showDeadConfirm ? "btn-remove--active" : ""}`}
                onClick={handleDeadAssetClick}
                disabled={busy}
              >
                <svg width="15" height="15" viewBox="0 0 20 20" fill="none">
                  <path d="M6 6l8 8M14 6l-8 8" stroke="#ef4444" strokeWidth="1.5" strokeLinecap="round" />
                </svg>
                {busy ? "Saving…" : showDeadConfirm ? "Confirm Dead Asset" : "Dead Asset"}
              </button>
            </div>
          </>
        )}

      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// RemovedITAssets  (default export) — fully localStorage-driven
// ─────────────────────────────────────────────────────────────────────────────

export default function RemovedITAssets() {
  const { category: activeFilter, setCategory: setActiveFilter, search, setSearch, pagination } = useInventoryListFilters();
  const [assets,        setAssets       ] = useState([]);
  const [selectedAsset, setSelectedAsset] = useState(null);

  const paged = useMemo(() => isPagedScreenEnabled("itRemovedFromIT"), []);
  const listFilters = useMemo(
    () => (activeFilter !== "All" ? { category: activeFilter } : {}),
    [activeFilter],
  );
  const list = usePagedList({
    fetchList: fetchInventoryRemovedITPageAPI,
    select: selectServerAssets,
    selectMeta: selectCategoryCounts,
    filters: listFilters,
    perPage: PER_PAGE,
    skip: !paged,
    matchesSearch: assetMatchesSearch,
    ...pagination,
  });
  const { reload: reloadList, error: listError } = list;

  useEffect(() => {
    if (listError) toastITApiFailure(listError, "Could not load removed IT assets from the server.");
  }, [listError]);

  const reloadLocal = useCallback(() => {
    setAssets((getRemovedITAssets() || []).filter(
      (a) => String(a?.category || "").toLowerCase() !== "software",
    ));
  }, []);
  const reload = paged ? reloadList : reloadLocal;

  useRefreshOnNavigate(() => {
    if (paged) return;
    const load = async () => {
      try {
        await syncRemovedITFromAPI();
        await syncITDataFromAPI();
      } catch (err) {
        console.error("[RemovedITAssets] API sync failed, using cached data:", err);
        toastITApiFailure(
            err,
            "Could not sync removed IT assets from the server. Showing cached data.",
          );
      }
      reload();
    };
    load();
  }, [reload], { includeSearch: false });

  const filteredAssets = assets.filter((asset) => {
    const matchCat    = activeFilter === "All" || asset.category === activeFilter;
    const q           = search.toLowerCase();
    const matchSearch =
      !q ||
      searchText(asset.name).includes(q) ||
      searchText(asset.id).includes(q) ||
      searchText(asset.owner).includes(q);
    return matchCat && matchSearch;
  });

  const categoryCounts = list.meta;
  const allCount = paged
    ? Object.values(categoryCounts || {}).reduce((sum, n) => sum + n, 0)
    : assets.length;
  const getCategoryCount = useCallback(
    (cat) => {
      if (cat === "All") return allCount;
      return paged
        ? categoryCounts?.[cat] || 0
        : assets.filter((a) => a.category === cat).length;
    },
    [paged, allCount, categoryCounts, assets],
  );
  const shownAssets = paged ? list.rows : filteredAssets;
  const shownCount = paged ? list.total : filteredAssets.length;

  const handleActionDone = () => {
    reload();
    setSelectedAsset(null);
  };

  return (
    <>
      <InventoryPanel
        eyebrow="IT Management"
        title="Removed Assets"
        subtitle="Assets removed from active inventory"
        recordCount={shownCount}
        filterBadge={
          activeFilter !== "All" ? (
            <span className="inv-table-filter-badge">{activeFilter}</span>
          ) : null
        }
        filters={
          <InventoryFiltersInner>
            <InventoryFilterSearch
              value={search}
              onChange={setSearch}
              placeholder="Search assets or owners…"
            />
            <InventoryCategoryTabs
              tabs={CATEGORIES}
              active={activeFilter}
              onChange={setActiveFilter}
              getCount={getCategoryCount}
            />
          </InventoryFiltersInner>
        }
        footer={
          <>
            Showing <strong>{shownCount}</strong> of{" "}
            <strong>{allCount}</strong> assets
          </>
        }
      >
        <AssetTable
          assets={shownAssets}
          onView={setSelectedAsset}
          loading={paged && list.loading}
        />
        {paged ? (
          <Pager
            page={list.page}
            pages={list.pages}
            total={list.total}
            perPage={list.perPage}
            onPage={list.setPage}
            loading={list.loading}
            noun="assets"
          />
        ) : null}
      </InventoryPanel>

      {/* Modal */}
      <ActionModal
        asset={selectedAsset}
        onClose={() => setSelectedAsset(null)}
        onActionDone={handleActionDone}
        prepare={paged ? syncITDataFromAPI : noPreparation}
      />
    </>
  );
}
