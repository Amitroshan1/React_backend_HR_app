import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { toast } from "react-toastify";
import {
  ArrowLeft,
  Check,
  History,
  ImagePlus,
  Pencil,
  X,
} from "lucide-react";
import ClickableImage from "../../../components/ClickableImage";
import InventoryPhoto from "./InventoryPhoto";
import { useInventoryNavigation } from "./inventoryNavigation";
import { isItamFlagEnabled } from "../../../utils/itamFlags";
import {
  deleteAssetUnitAPI,
  deleteEmptyInventoryItemAPI,
  createDeviceTypeAPI,
  fetchDeviceTypesAPI,
  fetchInventoryItemAPI,
  fetchUnitsForInventoryAPI,
  getSoftwareInventory,
  notifyInventoryChange,
  setUnitStatusAPI,
  syncITDataFromAPI,
  toLocalInventory,
  toLocalUnit,
  toastITApiFailure,
  updateAssetUnitAPI,
  updateInventoryItemAPI,
  updateInventoryQuantityStatusAPI,
} from "../Data";
import {
  canonicalizeInventoryCategory,
  getHardwareFields,
  getMobileTabletHardwareFields,
  getUnitBrandModelDisplay,
  isMobileTabletHwType,
  isQtyManagedInventoryRow,
  isValidInventoryCategory,
  isVehicleInventoryCategory,
  qtyManagedAvailable,
  replacesModelWithProjectName,
} from "../inventoryCategories";
import { AssetReviewsModal } from "../itam/AssetReviewsPanel";
import AssetHistoryTimeline from "../itam/AssetHistoryTimeline";
import { unitCustodyLabel, unitStatusLabel } from "../itam/lifecycleUi";
import { actionCodeForStatusChange, remarkPayload } from "../itam/transitionUi";
import { useTransitionRemark } from "../itam/TransitionRemarkModal";
import { formatDate } from "../../../utils/dateFormat";
import { encodeInventoryFiles, isUploadAbort, useInventoryUpload } from "./InventoryUploadLock";
import "./AssetDetailPage.css";
import "./InventoryDashboard.css";

const BASE = "/it/inventory";

const STATUS_ACTIONS = [
  { key: "repair", label: "Repair", className: "adp-action--repair" },
  { key: "notWorking", label: "Not Working", className: "adp-action--nw" },
  { key: "removed", label: "Remove", className: "adp-action--remove" },
];

export function inventoryAssetPath(itemId, category, extras = {}) {
  const params = new URLSearchParams();
  if (category) params.set("cat", category);
  Object.entries(extras).forEach(([key, value]) => {
    if (value === undefined || value === null || value === false || value === "") return;
    params.set(key, String(value));
  });
  const q = params.toString();
  return `${BASE}/item/${itemId}${q ? `?${q}` : ""}`;
}

function blankForm() {
  return {
    name: "",
    vendor: "",
    location: "",
    notes: "",
    purchaseDate: "",
    brand: "",
    make: "",
    model: "",
    serialNumber: "",
    imei1: "",
    imei2: "",
    projectCode: "",
    projectRefCode: "",
    deviceLocation: "",
    deviceType: "",
  };
}

function formFrom(item, unit) {
  return {
    name: item?.name || "",
    vendor: item?.vendor || "",
    location: item?.location || "",
    notes: item?.notes || "",
    purchaseDate: item?.purchaseDate || "",
    brand: unit?.brand || "",
    make: unit?.make || "",
    model: unit?.model || "",
    serialNumber: unit?.serialNumber || "",
    imei1: unit?.imei1 || "",
    imei2: unit?.imei2 || "",
    projectCode: unit?.projectCode || "",
    projectRefCode: unit?.projectRefCode || "",
    deviceLocation: unit?.deviceLocation || "",
    deviceType: unit?.deviceType || "",
  };
}

export default function AssetDetailPage() {
  const { itemId } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { key: navigationKey, state: navigationState } = useLocation();
  const { back } = useInventoryNavigation();
  const { requestRemark } = useTransitionRemark();
  const { runUpload, busy } = useInventoryUpload();

  const catHint = searchParams.get("cat");
  const unitHint = searchParams.get("unit");
  const startInEdit = searchParams.get("edit") === "1";

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [editing, setEditing] = useState(false);
  const [item, setItem] = useState(null);
  const [units, setUnits] = useState([]);
  const [unitIndex, setUnitIndex] = useState(0);
  const [form, setForm] = useState(blankForm());
  const [tab, setTab] = useState("details");
  const [reviewsOpen, setReviewsOpen] = useState(false);
  const [qtyAction, setQtyAction] = useState(null);
  const [qtyBusy, setQtyBusy] = useState(false);
  const [draftPhotos, setDraftPhotos] = useState([]);
  const [photoDirty, setPhotoDirty] = useState(false);
  const [uploadingPhotos, setUploadingPhotos] = useState(false);
  const [deviceTypes, setDeviceTypes] = useState(["EVT", "DVT", "PVT", "DV"]);
  const draftPhotosRef = useRef([]);
  const photoDirtyRef = useRef(false);
  const activeEntry = useRef(navigationKey);

  useLayoutEffect(() => {
    activeEntry.current = navigationKey;
    return () => { activeEntry.current = null; };
  }, [navigationKey]);

  useEffect(() => {
    fetchDeviceTypesAPI()
      .then((res) => {
        const extra = res?.deviceTypes || [];
        const seen = new Set();
        const merged = [];
        for (const name of ["EVT", "DVT", "PVT", "DV", ...extra]) {
          const label = String(name || "").trim();
          if (!label || seen.has(label.toLowerCase())) continue;
          seen.add(label.toLowerCase());
          merged.push(label);
        }
        setDeviceTypes(merged);
      })
      .catch(() => {});
  }, []);

  const replacePhotos = (next, dirty = false) => {
    const value = typeof next === "function" ? next(draftPhotosRef.current) : next;
    draftPhotosRef.current = value;
    photoDirtyRef.current = dirty;
    setDraftPhotos(value);
    setPhotoDirty(dirty);
  };

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [itemRes, unitsRes] = await Promise.all([
        fetchInventoryItemAPI(itemId),
        fetchUnitsForInventoryAPI(itemId).catch(() => ({ units: [] })),
      ]);
      const localItem = toLocalInventory(itemRes.item || itemRes);
      const fromItem = Array.isArray(itemRes.units) ? itemRes.units : [];
      const fromList = Array.isArray(unitsRes.units) ? unitsRes.units : [];
      const localUnits = (fromItem.length ? fromItem : fromList).map(toLocalUnit);
      setItem(localItem);
      setUnits(localUnits);
      const hintIdx = localUnits.findIndex(
        (u) => String(u.id) === String(unitHint) || String(u.assetId) === String(unitHint),
      );
      const idx = hintIdx >= 0 ? hintIdx : 0;
      setUnitIndex(idx);
      setForm(formFrom(localItem, localUnits[idx] || null));
      replacePhotos([], false);
      setTab("details");
      setEditing(startInEdit);
    } catch (err) {
      toastITApiFailure(err, "Could not load this asset.");
      setItem(null);
    } finally {
      setLoading(false);
    }
  }, [itemId, unitHint, startInEdit]);

  useEffect(() => {
    load();
  }, [load]);

  const unit = units[unitIndex] || null;
  const inventoryCategory = canonicalizeInventoryCategory(
    item?.inventoryCategory || catHint || "",
  );
  const stockMode = String(item?.category || "").toLowerCase() === "stock";
  const qtyManaged = isQtyManagedInventoryRow(item);
  const software = String(item?.category || "").toLowerCase() === "software";
  const mobile = isMobileTabletHwType(item?.hwType);
  const replaceModel = mobile || replacesModelWithProjectName(item?.hwType);
  const hwFields = mobile
    ? getMobileTabletHardwareFields(getHardwareFields(inventoryCategory, item?.category, item?.hwType))
    : getHardwareFields(inventoryCategory, item?.category, item?.hwType);
  const brandModel = unit
    ? getUnitBrandModelDisplay(unit, inventoryCategory)
    : { primary: "—", secondary: "" };
  const photoOwner = unit || item;
  const ownerPhotos = photoOwner?.photos || [];
  const storedPhotos = ownerPhotos.length ? ownerPhotos : (photoOwner?.displayPhotos || []);
  const photos = draftPhotos.length || photoDirty ? draftPhotos : storedPhotos;
  const receipts = item?.receipts || [];
  const timelineOn = isItamFlagEnabled("itam_timeline_v1");
  const licenses = useMemo(
    () => getSoftwareInventory().filter((l) => String(l.inventoryId) === String(itemId)),
    [itemId, item],
  );

  const backTo = isValidInventoryCategory(catHint || inventoryCategory)
    ? `${BASE}?cat=${encodeURIComponent(catHint || inventoryCategory)}`
    : BASE;

  const setField = (key, value) => setForm((prev) => ({ ...prev, [key]: value }));

  const startEdit = () => {
    setForm(formFrom(item, unit));
    replacePhotos([], false);
    setEditing(true);
    setTab("details");
  };

  const cancelEdit = () => {
    setForm(formFrom(item, unit));
    replacePhotos([], false);
    setEditing(false);
  };

  const addPhotos = async (fileList) => {
    const files = Array.from(fileList || []).filter((f) => f.type.startsWith("image/") || !f.type);
    if (!files.length) {
      toast.error("Choose an image file.");
      return;
    }
    setUploadingPhotos(true);
    try {
      const encoded = await runUpload("Preparing photos…", ({ signal, setProgress }) =>
        encodeInventoryFiles(files, { imagesOnly: true, signal, onProgress: setProgress }),
      );
      replacePhotos((prev) => [...encoded.map((e) => e.data), ...(photoDirtyRef.current ? prev : ownerPhotos)], true);
      if (!editing) setEditing(true);
    } catch (err) {
      if (!isUploadAbort(err)) toastITApiFailure(err, "Could not read that photo. Use a JPG or PNG.");
    } finally {
      setUploadingPhotos(false);
    }
  };

  const save = async () => {
    if (!item) return;
    const name = form.name.trim();
    if (!name) {
      toast.error("Asset name is required.");
      return;
    }
    if ([form.imei1, form.imei2].some(value => Array.from(value.trim()).length > 25)) {
      toast.error("Each IMEI field can contain up to 25 characters.");
      return;
    }
    if (busy || uploadingPhotos) {
      toast.warn("Please wait for the upload to finish.");
      return;
    }
    setSaving(true);
    try {
      const photosToSave = draftPhotosRef.current;
      const shouldSavePhotos = photoDirtyRef.current;
      const persist = async () => {
        const itemRes = await updateInventoryItemAPI(item.id, {
          name,
          vendor: form.vendor.trim() || null,
          location: form.location.trim() || null,
          notes: form.notes.trim() || null,
          purchase_date: form.purchaseDate || null,
          ...(shouldSavePhotos && !unit ? { photos: photosToSave } : {}),
        });
        let unitRes = null;
        if (unit?.id) {
          const modelValue = mobile ? (form.projectCode || form.model) : form.model;
          unitRes = await updateAssetUnitAPI(unit.id, {
            asset_name: name,
            brand: form.brand.trim() || null,
            make: form.make.trim() || null,
            model: String(modelValue || "").trim() || null,
            serial_number: form.serialNumber.trim() || null,
            imei1: form.imei1.trim() || null,
            imei2: form.imei2.trim() || null,
            project_code: form.projectCode.trim() || null,
            ...(mobile ? { project_ref_code: String(form.projectRefCode || "").trim() || null } : {}),
            device_location: form.deviceLocation.trim() || null,
            device_type: form.deviceType.trim() || null,
            ...(shouldSavePhotos ? { photos: photosToSave } : {}),
          });
        }
        return { itemRes, unitRes };
      };
      const { itemRes, unitRes } = shouldSavePhotos
        ? await runUpload("Saving photos…", persist)
        : await persist();
      const savedItem = itemRes?.item ? toLocalInventory(itemRes.item) : { ...item, name, notes: form.notes.trim() };
      const savedUnit = unitRes?.unit ? toLocalUnit(unitRes.unit) : unit;
      if (savedItem) setItem(savedItem);
      if (savedUnit?.id) {
        setUnits((prev) => {
          const next = prev.map((u) => (String(u.id) === String(savedUnit.id) ? { ...u, ...savedUnit } : u));
          return next.some((u) => String(u.id) === String(savedUnit.id)) ? next : [savedUnit, ...prev];
        });
      }
      setForm(formFrom(savedItem, savedUnit || null));
      await syncITDataFromAPI().catch(() => {});
      notifyInventoryChange();
      toast.success("Asset saved.");
      if (activeEntry.current !== navigationKey) return;
      setEditing(false);
      navigate(
        inventoryAssetPath(item.id, inventoryCategory, savedUnit?.id ? { unit: savedUnit.id } : {}),
        { replace: true, state: navigationState },
      );
      await load();
    } catch (err) {
      if (!isUploadAbort(err)) toastITApiFailure(err, "Could not save this asset.");
    } finally {
      setSaving(false);
    }
  };

  const returnAfterRemoval = () => {
    if (activeEntry.current === navigationKey) back(backTo);
    // The delete has committed. Refresh shared caches without delaying navigation.
    void syncITDataFromAPI().catch(() => toast.warning("Inventory refresh failed. Please refresh the list."));
  };

  const handleStatus = async (actionKey) => {
    if (software) return;
    const availableQty = qtyManaged
      ? qtyManagedAvailable(item)
      : Number(item.availableQuantity ?? item.available ?? 0);
    if (qtyManaged) {
      if (availableQty < 1) {
        toast.error("No available quantity left for this action.");
        return;
      }
      setQtyAction({ actionKey, availableQty });
      return;
    }
    if (!unit) {
      if (actionKey !== "removed" || units.length || qtyBusy) return;
      if (!window.confirm(`Remove “${item.name}” from inventory? Empty records are deleted. Any history will be preserved.`)) return;
      setQtyBusy(true);
      try {
        const result = await deleteEmptyInventoryItemAPI(item.id);
        toast.success(result.message || "Removed from inventory.");
        returnAfterRemoval();
      } catch (err) {
        if (err.status === 404 && err.data?.message === "Inventory item not found") {
          toast.info("This item is no longer in inventory.");
          returnAfterRemoval();
        } else {
          toastITApiFailure(err, "Could not delete this inventory item.");
        }
      } finally {
        setQtyBusy(false);
      }
      return;
    }
    if (actionKey === "removed") {
      const remarkResult = await requestRemark("RETIRE", {
        force: true,
        assetLabel: unit.assetName || unit.serialNumber || item.name,
        subtitle: "Remove / retire from inventory",
        defaultReasonCode: "PERMANENT_DELETE",
        defaultConditionGrade: "Fail",
      });
      if (remarkResult === null) return;
      try {
        await deleteAssetUnitAPI(unit.id, remarkPayload(remarkResult));
        toast.success("Moved to Dead Assets.");
        returnAfterRemoval();
      } catch (err) {
        toastITApiFailure(err, "Could not remove this asset.");
      }
      return;
    }
    const targetStatus = actionKey === "repair" ? "repair" : "notWorking";
    const remarkResult = await requestRemark(actionCodeForStatusChange(actionKey, unit.status), {
      force: true,
      assetLabel: unit.assetName || unit.serialNumber || item.name,
      subtitle: actionKey === "repair" ? "Mark as In Repair" : "Mark as Not Working",
    });
    if (remarkResult === null) return;
    try {
      await setUnitStatusAPI({
        unitId: unit.id,
        status: targetStatus,
        ...remarkPayload(remarkResult),
      });
      await syncITDataFromAPI();
      notifyInventoryChange();
      toast.success(actionKey === "repair" ? "Sent to Repair." : "Marked Not Working.");
      await load();
    } catch (err) {
      toastITApiFailure(err, "Could not update this unit.");
    }
  };

  const confirmQtyAction = async (qty, meta) => {
    if (!item?.id || !qtyAction || qtyBusy) return;
    const actionKey = qtyAction.actionKey;
    const apiAction = actionKey === "repair" ? "repair" : actionKey === "removed" ? "removed" : "notWorking";
    setQtyBusy(true);
    try {
      const remark = String(meta?.remark || meta?.reason || "").trim();
      const removedNote = meta?.removedBy ? `Removed by ${meta.removedBy}. ` : "";
      const res = await updateInventoryQuantityStatusAPI(item.id, {
        action: apiAction,
        quantity: qty,
        remark: `${removedNote}${remark}`.trim(),
        notes: remark,
        reason: remark,
      });
      if (actionKey === "removed") {
        toast.success(res?.message || `${qty} moved to Dead Assets.`);
        setQtyAction(null);
        returnAfterRemoval();
        return;
      }
      await syncITDataFromAPI();
      notifyInventoryChange();
      const saved = res?.item ? toLocalInventory(res.item) : null;
      if (saved) setItem(saved);
      toast.success(
        actionKey === "repair" ? `${qty} sent to Repair.` : `${qty} marked Not Working.`,
      );
      setQtyAction(null);
      await load();
    } catch (err) {
      toastITApiFailure(
        err,
        actionKey === "removed" ? "Could not remove this asset." : "Could not update this asset.",
      );
    } finally {
      setQtyBusy(false);
    }
  };

  if (loading) {
    return (
      <div className="adp-page">
        <p className="adp-muted">Loading asset…</p>
      </div>
    );
  }

  if (!item) {
    return (
      <div className="adp-page">
        <button type="button" className="adp-back" onClick={() => back(backTo)}>
          <ArrowLeft size={16} /> Back to inventory
        </button>
        <p className="adp-muted">This asset was not found.</p>
      </div>
    );
  }

  const reviewTarget = {
    asset: item,
    units: units.filter((u) => u?.id != null),
    unitId: unit?.id ?? null,
    inventoryItemId: unit?.id == null ? item.id : null,
  };

  const totalQuantity = item.totalQuantity ?? item.total ?? 0;
  const unitCount = qtyManaged ? totalQuantity : units.length;

  const showItemMeta =
    !stockMode &&
    (isVehicleInventoryCategory(inventoryCategory) ||
      String(item.category || "").toLowerCase() === "equipment");

  return (
    <div className="adp-page">
      <header className="adp-top">
        <button type="button" className="adp-back" onClick={() => back(backTo)}>
          <ArrowLeft size={16} /> Back
        </button>
        <div className="adp-top-main">
          <p className="adp-kicker">{editing ? "Edit asset" : "Asset details"}</p>
          <h1>{editing ? form.name || item.name : item.name}</h1>
          <div className="adp-badges">
            <span>{inventoryCategory || item.category}</span>
            {software ? (
              <span>{licenses.length} license{licenses.length !== 1 ? "s" : ""}</span>
            ) : !stockMode ? (
              <span>{unitCount} unit{unitCount !== 1 ? "s" : ""}</span>
            ) : (
              <span>Qty {totalQuantity}</span>
            )}
            {unit ? <span>{unitStatusLabel(unit)}</span> : null}
          </div>
        </div>
        <div className="adp-top-actions">
          {editing ? (
            <>
              <button type="button" className="adp-btn adp-btn--ghost" onClick={cancelEdit} disabled={saving || busy}>
                <X size={15} /> Cancel
              </button>
              <button type="button" className="adp-btn adp-btn--primary" onClick={save} disabled={saving || busy}>
                <Check size={15} /> {saving ? "Saving…" : "Save"}
              </button>
            </>
          ) : (
            <button type="button" className="adp-btn adp-btn--primary" onClick={startEdit}>
              <Pencil size={15} /> Edit
            </button>
          )}
        </div>
      </header>

      {units.length > 1 && (
        <div className="adp-units">
          {units.map((u, i) => (
            <button
              key={u.id || i}
              type="button"
              className={`adp-unit${i === unitIndex ? " adp-unit--on" : ""}`}
              disabled={saving || uploadingPhotos || busy}
              onClick={() => {
                setUnitIndex(i);
                setForm(formFrom(item, u));
                replacePhotos([], false);
                setEditing(false);
              }}
            >
              #{u.assetTag || u.assetId || i + 1}
            </button>
          ))}
        </div>
      )}

      {timelineOn && unit?.id ? (
        <div className="adp-tabs">
          <button type="button" className={tab === "details" ? "on" : ""} onClick={() => setTab("details")}>
            Details
          </button>
          <button type="button" className={tab === "history" ? "on" : ""} onClick={() => setTab("history")}>
            <History size={14} /> History
          </button>
        </div>
      ) : null}

      {tab === "history" && unit?.id ? (
        <div className="adp-card">
          <AssetHistoryTimeline unitId={Number(unit.id)} assetLabel={unit.assetName || item.name} embedded />
        </div>
      ) : (
        <div className="adp-grid">
          <section className="adp-card">
            {showItemMeta && !editing && (
              <p className="adp-meta">
                {item.vendor ? <span>Vendor: {item.vendor}</span> : null}
                {item.purchaseDate ? <span>Purchase: {formatDate(item.purchaseDate)}</span> : null}
                {item.location ? <span>Location: {item.location}</span> : null}
              </p>
            )}

            {software ? (
              <FieldGrid
                editing={editing}
                form={form}
                setField={setField}
                rows={[
                  { key: "name", label: "Name", value: item.name || form.name },
                  { key: "notes", label: "Notes", value: item.notes || form.notes || "—", textarea: true },
                ]}
              />
            ) : qtyManaged && !unit ? (
              <FieldGrid
                editing={editing}
                form={form}
                setField={setField}
                rows={[
                  { key: "name", label: "Name", value: item.name || form.name },
                  { key: "vendor", label: "Supplier", value: item.vendor || form.vendor || "—" },
                  { key: "purchaseDate", label: "Purchase date", value: item.purchaseDate || form.purchaseDate || "—", type: "date" },
                  { key: "location", label: "Location", value: item.location || form.location || "—" },
                  { key: "notes", label: "Remarks", value: item.notes || form.notes || "—", textarea: true },
                ]}
              />
            ) : mobile ? (
              <FieldGrid
                editing={editing}
                form={form}
                setField={setField}
                rows={[
                  { key: "name", label: "Asset name", value: item.name || form.name },
                  { key: "projectCode", label: hwFields.projectCode.label, value: unit?.projectCode || form.projectCode || "—" },
                  { key: "projectRefCode", label: "Project code", value: unit?.projectRefCode || form.projectRefCode || "—" },
                  { key: "brand", label: hwFields.brand.label, value: unit?.brand || form.brand || brandModel.primary },
                  { key: "imei1", label: "IMEI 1", value: unit?.imei1 || form.imei1 || "—", mono: true },
                  { key: "imei2", label: "IMEI 2", value: unit?.imei2 || form.imei2 || "—", mono: true },
                  { key: "serialNumber", label: hwFields.serialNumber.label, value: unit?.serialNumber || form.serialNumber || "—", mono: true },
                  { key: "deviceType", label: "Device Type", value: unit?.deviceType || form.deviceType || "—", selectOptions: deviceTypes },
                  { key: "deviceLocation", label: hwFields.deviceLocation.label, value: unit?.deviceLocation || form.deviceLocation || "—" },
                  { key: "notes", label: "Comment", value: item.notes || form.notes || "—", textarea: true },
                ]}
              />
            ) : (
              <FieldGrid
                editing={editing}
                form={form}
                setField={setField}
                rows={[
                  { key: "name", label: "Asset name", value: item.name || form.name },
                  { key: "brand", label: hwFields.brand?.label || "Brand", value: unit?.brand || form.brand || brandModel.primary },
                  ...(replaceModel
                    ? [{ key: "projectCode", label: hwFields.projectCode?.label || "Project name", value: unit?.projectCode || form.projectCode || "—" }]
                    : [
                        { key: "make", label: hwFields.make?.label || "Make", value: unit?.make || form.make || "—" },
                        { key: "projectCode", label: hwFields.projectCode?.label || "Project name", value: unit?.projectCode || form.projectCode || "—" },
                      ]),
                  { key: "model", label: hwFields.model?.label || "Model", value: unit?.model || form.model || brandModel.secondary || "—" },
                  { key: "serialNumber", label: hwFields.serialNumber?.label || "Serial Number", value: unit?.serialNumber || form.serialNumber || "—", mono: true },
                  { key: "deviceType", label: "Device Type", value: unit?.deviceType || form.deviceType || "—", selectOptions: deviceTypes },
                  { key: "notes", label: "Remarks", value: item.notes || form.notes || "—", textarea: true },
                ]}
              />
            )}

            {unit && isItamFlagEnabled("itam_lifecycle_v1") ? (
              <p className="adp-status-line">
                Status: {unitStatusLabel(unit)}
                {unit.custodyType ? ` · Custody: ${unitCustodyLabel(unit)}` : ""}
              </p>
            ) : null}
          </section>

          <aside className="adp-card">
            <p className="adp-aside-title">Photos {photos.length ? `(${photos.length})` : ""}</p>
            {photos.length === 0 ? (
              <label className="adp-upload">
                <ImagePlus size={20} />
                <span>{uploadingPhotos ? "Adding…" : "Upload photo"}</span>
                <input
                  type="file"
                  accept="image/*"
                  multiple
                  disabled={uploadingPhotos || saving || busy}
                  onChange={(e) => {
                    addPhotos(e.target.files);
                    e.target.value = "";
                  }}
                />
                <small>Then click Save changes</small>
              </label>
            ) : (
              <>
                <div className="adp-photo-main">
                  <InventoryPhoto src={photos[0]} alt="Asset photo" />
                </div>
                {photos.length > 1 && (
                  <div className="adp-photo-strip">
                    {photos.slice(1).map((src, i) => (
                      <InventoryPhoto key={i} src={src} alt={`Asset photo ${i + 2}`} className="adp-thumb" />
                    ))}
                  </div>
                )}
                {editing ? (
                  <label className="adp-upload adp-upload--inline">
                    <ImagePlus size={16} />
                    <span>{uploadingPhotos ? "Adding…" : "Add photos"}</span>
                    <input
                      type="file"
                      accept="image/*"
                      multiple
                      disabled={uploadingPhotos || saving || busy}
                      onChange={(e) => {
                        addPhotos(e.target.files);
                        e.target.value = "";
                      }}
                    />
                  </label>
                ) : null}
              </>
            )}
            {receipts.length > 0 && (
              <>
                <p className="adp-aside-title">Receipts ({receipts.length})</p>
                <div className="adp-photo-strip">
                  {receipts.map((src, i) => (
                    <ClickableImage key={i} src={src} alt="" className="adp-thumb" />
                  ))}
                </div>
              </>
            )}
            {(qtyManaged || software) && (
              <dl className="adp-stats">
                <div><dt>Total</dt><dd>{totalQuantity}</dd></div>
                <div><dt>Available</dt><dd>{qtyManaged ? qtyManagedAvailable(item) : (item.availableQuantity ?? item.available ?? 0)}</dd></div>
                <div><dt>Assigned</dt><dd>{item.assignedQuantity ?? item.assigned ?? 0}</dd></div>
                <div><dt>In Repair</dt><dd>{item.repairQuantity ?? 0}</dd></div>
                <div><dt>Not Working</dt><dd>{item.notWorkingQuantity ?? 0}</dd></div>
              </dl>
            )}
          </aside>
        </div>
      )}

      {editing ? (
        <div className="adp-savebar">
          <button type="button" className="adp-btn adp-btn--ghost" onClick={cancelEdit} disabled={saving || busy}>
            <X size={15} /> Cancel
          </button>
          <button type="button" className="adp-btn adp-btn--primary" onClick={save} disabled={saving || busy}>
            <Check size={15} /> {saving ? "Saving…" : "Save changes"}
          </button>
        </div>
      ) : !software ? (
        <footer className="adp-footer">
          {STATUS_ACTIONS.map((opt) => {
            const noQty = qtyManaged && qtyManagedAvailable(item) < 1;
            const needsUnit = !qtyManaged && !unit && (opt.key !== "removed" || units.length > 0);
            return (
              <button
                key={opt.key}
                type="button"
                className={`adp-action ${opt.className}`}
                disabled={noQty || needsUnit || qtyBusy}
                title={needsUnit ? "Select an asset unit first" : undefined}
                onClick={() => handleStatus(opt.key)}
              >
                {opt.label}
              </button>
            );
          })}
          <button type="button" className="adp-action adp-action--review" onClick={() => setReviewsOpen(true)}>
            Reviews
          </button>
        </footer>
      ) : null}

      {reviewsOpen ? (
        <AssetReviewsModal target={reviewTarget} onClose={() => setReviewsOpen(false)} />
      ) : null}

      {qtyAction ? (
        <DetailQuantityModal
          itemName={item.name}
          actionKey={qtyAction.actionKey}
          maxQty={qtyAction.availableQty}
          busy={qtyBusy}
          onConfirm={confirmQtyAction}
          onCancel={() => { if (!qtyBusy) setQtyAction(null); }}
        />
      ) : null}
    </div>
  );
}

function DetailQuantityModal({ itemName, actionKey, maxQty, busy, onConfirm, onCancel }) {
  const actionLabel = actionKey === "notWorking"
    ? "Not Working"
    : actionKey === "removed"
      ? "Remove"
      : "Repair";
  const isRemove = actionKey === "removed";
  const remarkMin = actionKey === "notWorking" ? 15 : isRemove ? 1 : 10;
  const [quantity, setQuantity] = useState(maxQty > 0 ? "1" : "0");
  const [removedBy, setRemovedBy] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [fieldErrors, setFieldErrors] = useState({});

  const submit = () => {
    if (busy) return;
    const qty = Number.parseInt(quantity, 10);
    const nextErrors = {};
    if (!Number.isFinite(qty) || qty < 1) {
      setError("Enter a valid quantity (minimum 1).");
      return;
    }
    if (qty > maxQty) {
      setError(`Quantity cannot exceed available count (${maxQty}).`);
      return;
    }
    if (!reason.trim()) nextErrors.reason = "Remarks required";
    else if (reason.trim().length < remarkMin) {
      nextErrors.reason = `Min ${remarkMin} characters`;
    }
    if (isRemove && !removedBy.trim()) nextErrors.removedBy = "Required";
    if (Object.keys(nextErrors).length) {
      setFieldErrors(nextErrors);
      setError("");
      return;
    }
    onConfirm(qty, { removedBy: removedBy.trim(), remark: reason.trim(), reason: reason.trim() });
  };

  return (
    <div className="inv-modal-backdrop" onClick={onCancel}>
      <div className="inv-modal-box" onClick={(e) => e.stopPropagation()}>
        <div className="inv-modal-hero">
          <p className="inv-modal-hero-label">Quantity</p>
          <h2 className="inv-modal-hero-title">{actionLabel}</h2>
          <p className="inv-modal-hero-sub">{itemName || "Asset"}</p>
        </div>
        <div className="inv-modal-body">
          <p className="inv-modal-hint">
            How many items should be marked <strong>{actionLabel}</strong>? They will move with this quantity.
          </p>
          <div className="inv-modal-field">
            <label className="inv-modal-label">
              Quantity <span className="req">*</span>
            </label>
            <input
              className={`inv-modal-input${error ? " err" : ""}`}
              type="number"
              min={1}
              max={maxQty}
              value={quantity}
              disabled={busy}
              onChange={(e) => {
                setQuantity(e.target.value);
                setError("");
              }}
              placeholder={`1 to ${maxQty}`}
            />
            <span className="inv-modal-hint-sub">Available: {maxQty}</span>
            {error ? <span className="inv-modal-err">{error}</span> : null}
          </div>
          {isRemove ? (
            <div className="inv-modal-field">
              <label className="inv-modal-label">
                Removed by <span className="req">*</span>
              </label>
              <input
                className={`inv-modal-input${fieldErrors.removedBy ? " err" : ""}`}
                value={removedBy}
                disabled={busy}
                onChange={(e) => setRemovedBy(e.target.value)}
                placeholder="Your name"
              />
              {fieldErrors.removedBy ? <span className="inv-modal-err">{fieldErrors.removedBy}</span> : null}
            </div>
          ) : null}
          <div className="inv-modal-field">
            <label className="inv-modal-label">
              Remarks <span className="req">*</span>
            </label>
            <textarea
              className={`inv-modal-textarea${fieldErrors.reason ? " err" : ""}`}
              value={reason}
              disabled={busy}
              onChange={(e) => setReason(e.target.value)}
              placeholder={isRemove ? "Why are these items being removed?" : `Why mark as ${actionLabel}?`}
              rows={3}
            />
            {!isRemove && (
              <span className="inv-modal-hint-sub">{reason.trim().length}/{remarkMin} min</span>
            )}
            {fieldErrors.reason ? <span className="inv-modal-err">{fieldErrors.reason}</span> : null}
          </div>
          <div className="inv-modal-actions">
            <button type="button" className="inv-modal-btn-confirm" onClick={submit} disabled={busy}>
              {busy ? "Saving…" : "Confirm"}
            </button>
            <button type="button" className="inv-modal-btn-cancel" onClick={onCancel} disabled={busy}>
              Cancel
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

function FieldGrid({ editing, form, setField, rows }) {
  return (
    <div className="adp-fields">
      {rows.map((row) => (
        <div key={row.key} className={`adp-field${row.textarea ? " adp-field--wide" : ""}`}>
          <span>{row.label}{row.required ? <em className="adp-req"> *</em> : null}</span>
          {editing ? (
            row.textarea ? (
              <textarea
                value={form[row.key] || ""}
                onChange={(e) => setField(row.key, e.target.value)}
                rows={3}
              />
            ) : row.selectOptions ? (
              <DeviceTypeSelect
                value={form[row.key] || ""}
                options={row.selectOptions}
                onChange={(next) => setField(row.key, next)}
              />
            ) : (
              <input
                type={row.type || "text"}
                value={form[row.key] || ""}
                onChange={(e) => setField(row.key, e.target.value)}
              />
            )
          ) : (
            <strong className={row.mono ? "adp-mono" : ""}>{row.value || "—"}</strong>
          )}
        </div>
      ))}
    </div>
  );
}

function DeviceTypeSelect({ value, options, onChange }) {
  const ADD = "__add_device_type__";
  const [adding, setAdding] = useState(false);
  const [custom, setCustom] = useState("");
  const selected = adding ? ADD : (value || "");

  const confirm = async () => {
    const name = custom.trim();
    if (!name) {
      toast.error("Enter a device type name.");
      return;
    }
    try {
      const res = await createDeviceTypeAPI(name);
      const saved = res?.name || name;
      onChange(saved);
      setAdding(false);
      setCustom("");
    } catch (err) {
      toastITApiFailure(err, "Could not save device type.");
    }
  };

  return (
    <>
      <select
        value={selected}
        onChange={(e) => {
          const next = e.target.value;
          if (next === ADD) {
            setAdding(true);
            return;
          }
          setAdding(false);
          onChange(next);
        }}
      >
        <option value="">Select (optional)</option>
        {options.map((opt) => (
          <option key={opt} value={opt}>{opt}</option>
        ))}
        {value && !options.includes(value) ? (
          <option value={value}>{value}</option>
        ) : null}
        <option value={ADD}>+ Add more…</option>
      </select>
      {adding ? (
        <div className="adp-device-type-add">
          <input
            type="text"
            maxLength={40}
            placeholder="New device type"
            value={custom}
            onChange={(e) => setCustom(e.target.value)}
          />
          <button type="button" onClick={confirm}>Add</button>
        </div>
      ) : null}
    </>
  );
}
