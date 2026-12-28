
import { useState, useCallback, useMemo, useEffect } from "react";
import { useInventoryNavigation, useInventoryQuery } from "./inventoryNavigation";
import { toast } from "react-toastify";
import ClickableImage from "../../../components/ClickableImage";
import {
  createDeviceTypeAPI,
  createHardwareUnitsAPI,
  createInventoryItemAPI,
  createSoftwareLicensesAPI,
  fetchDeviceTypesAPI,
  toastITApiFailure,
  syncITDataFromAPI,
} from "../Data";
import { inventoryAssetPath } from "./AssetDetailPage";
import { encodeInventoryFiles, isUploadAbort, useInventoryUpload } from "./InventoryUploadLock";
import {
  ASSET_TYPE_TABS,
  INVENTORY_CATEGORY_CONFIG,
  ADD_NEW_HW_TYPE_VALUE,
  addCustomAccessoryType,
  addCustomConsumableType,
  addCustomHwType,
  getAccessoryTypesForCategory,
  getConsumableTypesForCategory,
  getHardwareFields,
  getHwTypesForCategory,
  getMobileTabletHardwareFields,
  hwTypeOptionLabel,
  inventoryCategoryToKey,
  isOfficeInventoryCategory,
  isValidInventoryCategory,
  isStockInventoryCategory,
  isVehicleInventoryCategory,
  keyToInventoryCategory,
  replacesModelWithProjectName,
  subscribeHwTypesChange,
} from "../inventoryCategories";
import OfficeStockForm from "./OfficeStockForm";
import TransportVehicleForm from "./TransportVehicleForm";
import InfrastructureAddForm from "./InfrastructureAddForm";
import InventoryBulkUpload from "./InventoryBulkUpload";
import { InventoryFormActions } from "./InventoryFormActions";
import "./AddnewAssets.css";

// ─── Constants ────────────────────────────────────────────────────────────────

const BASE = "/it/inventory";
const DEFAULT_DEVICE_TYPES = ["EVT", "DVT", "PVT", "DV"];
const ADD_DEVICE_TYPE_VALUE = "__add_device_type__";

function mergeDeviceTypes(extra = []) {
  const seen = new Set();
  const out = [];
  for (const raw of [...DEFAULT_DEVICE_TYPES, ...extra]) {
    const name = String(raw || "").trim();
    if (!name) continue;
    const key = name.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(name);
  }
  return out;
}

// ─── Row factories ────────────────────────────────────────────────────────────

const blankHwRow = () => ({
  id: Date.now() + Math.random(),
  brand: "", make: "", model: "", serialNumber: "",
  projectCode: "",
  deviceType: "",
  remarks: "",
  photos: [], _errors: {},
});

const blankMobileRow = () => ({
  ...blankHwRow(),
  imei1: "",
  imei2: "",
  projectCode: "",
  projectRefCode: "",
  deviceLocation: "",
});

const blankQtyRow = () => ({
  id: Date.now() + Math.random(),
  name: "", quantity: "",
  remarks: "",
  photos: [], _errors: {},
});

const blankSoftwareRow = () => ({
  id: Date.now() + Math.random(),
  name: "", subscriptionStart: "", subscriptionEnd: "", quantity: "1",
  remarks: "",
  _errors: {},
});

const blankRowForType = (rowType) => {
  if (rowType === "mobile")   return blankMobileRow();
  if (rowType === "hw")       return blankHwRow();
  if (rowType === "software") return blankSoftwareRow();
  return blankQtyRow();
};

// ─── Validation ───────────────────────────────────────────────────────────────

const validateRow = (row, rowType, { vehicleMode = false, replaceModel = false } = {}) => {
  const errors = {};

    if (rowType === "hw" || rowType === "mobile") {
    if (!row.brand.trim())        errors.brand        = "Required";
    if (rowType === "mobile" || replaceModel) {
      if (!String(row.projectCode || "").trim()) errors.projectCode = "Required";
    } else if (!row.make.trim()) {
      errors.make = "Required";
    }
    if (rowType !== "mobile" && !row.model.trim()) {
      errors.model = "Required";
    }
    if (!row.serialNumber.trim()) {
      errors.serialNumber = vehicleMode ? "Registration required" : "Required";
    } else if (vehicleMode) {
      const reg = row.serialNumber.trim();
      if (reg.length < 4) errors.serialNumber = "Min 4 characters";
      else if (!/^[A-Za-z0-9][A-Za-z0-9\s-]*$/.test(reg)) {
        errors.serialNumber = "Use letters, numbers, spaces, or hyphens";
      }
    }

    if (rowType === "mobile") {
      for (const key of ["imei1", "imei2"]) {
        if (Array.from(row[key].trim()).length > 25) errors[key] = "Maximum 25 characters";
      }
    }
  } else if (rowType === "software") {
    if (!row.name.trim())            errors.name              = "Required";
    if (!row.subscriptionStart)      errors.subscriptionStart = "Required";
    if (!row.subscriptionEnd)        errors.subscriptionEnd   = "Required";
    if (
      row.subscriptionStart &&
      row.subscriptionEnd &&
      row.subscriptionEnd <= row.subscriptionStart
    ) errors.subscriptionEnd = "Must be after start date";
    if (!row.quantity || parseInt(row.quantity) < 1) errors.quantity = "Min 1";
  } else {
    if (!row.name.trim())                               errors.name     = "Required";
    if (!row.quantity || parseInt(row.quantity) < 1)   errors.quantity = "Min 1";
  }

  const remarkText = String(row.remarks || "").trim();
  if (remarkText && remarkText.length < 10) errors.remarks = "Min 10 chars";
  else if (remarkText.length > 500) errors.remarks = "Max 500";

  return errors;
};

// ─── CellInput ────────────────────────────────────────────────────────────────

function CellInput({ value, onChange, placeholder, error, className = "", label = "", ...props }) {
  return (
    <td data-label={label}>
      <input
        className={`ana-cell-input ${className} ${error ? "err" : ""}`}
        value={value}
        placeholder={placeholder}
        onChange={onChange}
        {...props}
      />
      {error && <span className="ana-cell-err">{error}</span>}
    </td>
  );
}

function CellDeviceType({
  value,
  onChange,
  types,
  onAddType,
  label = "Device Type",
}) {
  const [adding, setAdding] = useState(false);
  const [custom, setCustom] = useState("");
  const selected = adding ? ADD_DEVICE_TYPE_VALUE : (value || "");

  const confirm = async () => {
    const saved = await onAddType(custom);
    if (!saved) return;
    setCustom("");
    setAdding(false);
    onChange(saved);
  };

  return (
    <td data-label={label} className="ana-td-device-type">
      <select
        className="ana-cell-select"
        value={selected}
        onChange={(e) => {
          const next = e.target.value;
          if (next === ADD_DEVICE_TYPE_VALUE) {
            setAdding(true);
            return;
          }
          setAdding(false);
          onChange(next);
        }}
      >
        <option value="">Select (optional)</option>
        {types.map((type) => (
          <option key={type} value={type}>{type}</option>
        ))}
        <option value={ADD_DEVICE_TYPE_VALUE}>+ Add more…</option>
      </select>
      {adding && (
        <div className="ana-device-type-add">
          <input
            className="ana-cell-input"
            placeholder="New device type"
            value={custom}
            maxLength={40}
            onChange={(e) => setCustom(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                confirm();
              }
            }}
          />
          <button type="button" className="ana-hwtype-add-btn" onClick={confirm}>
            Add
          </button>
        </div>
      )}
    </td>
  );
}

function CellRemarks({ value, onChange, error, label = "Remarks", placeholder = "Optional note (min 10 chars if filled)" }) {
  return (
    <td data-label={label} className="ana-td-remarks">
      <textarea
        className={`ana-cell-remarks ${error ? "err" : ""}`}
        value={value || ""}
        placeholder={placeholder}
        rows={2}
        maxLength={500}
        onChange={onChange}
      />
      {error && <span className="ana-cell-err">{error}</span>}
    </td>
  );
}

// ─── WorkInProgress ───────────────────────────────────────────────────────────

function WorkInProgress({ label }) {
  return (
    <div className="ana-wip-wrap">
      <div className="ana-wip-card">
        <div className="ana-wip-icon">🚧</div>
        <h2 className="ana-wip-title">Work In Progress</h2>
        <p className="ana-wip-sub">
          <strong>{label}</strong> section is under development.
          <br />
          This feature will be available soon.
        </p>
      </div>
    </div>
  );
}

// ─── PhotoModal ───────────────────────────────────────────────────────────────

function PhotoModal({ photos, onClose, onRemovePhoto }) {
  return (
    <div className="ana-photo-modal-backdrop" onClick={onClose}>
      <div className="ana-photo-modal" onClick={(e) => e.stopPropagation()}>
        <div className="ana-photo-modal-head">
          <span>{photos.length} Photo{photos.length !== 1 ? "s" : ""}</span>
          <button className="ana-photo-modal-close" onClick={onClose}>×</button>
        </div>
        <div className="ana-photo-modal-body">
          {photos.length === 0 ? (
            <p style={{ textAlign: "center", color: "#aaa", padding: 24 }}>No photos</p>
          ) : (
            <div className="ana-photo-grid">
              {photos.map((src, i) => (
                <div key={i} className="ana-photo-item">
                  <ClickableImage src={src} alt={`photo-${i + 1}`} />
                  <button
                    type="button"
                    className="ana-photo-remove"
                    onClick={() => onRemovePhoto(i)}
                  >
                    ×
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// ─── InventoryAssetsForm ──────────────────────────────────────────────────────

function InventoryAssetsForm({ inventoryCategory }) {
  const { open, back } = useInventoryNavigation();
  const { runUpload, busy } = useInventoryUpload();
  const config = INVENTORY_CATEGORY_CONFIG[inventoryCategory] || INVENTORY_CATEGORY_CONFIG["IT Assets"];
  const itemCategories = config.itemCategories;
  const mobileTabletHwTypes = config.mobileTabletHwTypes || (config.mobileHwType ? [config.mobileHwType] : []);
  const vehicleMode = isVehicleInventoryCategory(inventoryCategory);
  const otherHwPlaceholder = config.otherHwPlaceholder || "e.g. Docking Station, Router, UPS";
  const otherAccPlaceholder = "e.g. Webcam, USB Hub, Laptop Bag";
  const otherConsPlaceholder = "e.g. Marker, Tissue, Cable Tie";

  const [hwTypes, setHwTypes] = useState(() =>
    getHwTypesForCategory(inventoryCategory, { includeAddNew: true }),
  );
  const [accTypes, setAccTypes] = useState(() =>
    getAccessoryTypesForCategory(inventoryCategory, { includeAddNew: true }),
  );
  const [consTypes, setConsTypes] = useState(() =>
    getConsumableTypesForCategory(inventoryCategory, { includeAddNew: true }),
  );
  const [category,     setCategory]     = useState("Hardware");
  const [hwType,       setHwType]       = useState(
    () => getHwTypesForCategory(inventoryCategory)[0] || "Laptop",
  );
  const [accType, setAccType] = useState(
    () => getAccessoryTypesForCategory(inventoryCategory)[0] || "Mouse",
  );
  const [consType, setConsType] = useState(
    () => getConsumableTypesForCategory(inventoryCategory)[0] || "Pen Drive",
  );
  const [customHwType, setCustomHwType] = useState("");
  const [customAccType, setCustomAccType] = useState("");
  const [customConsType, setCustomConsType] = useState("");
  const [rows,         setRows]         = useState([blankHwRow()]);
  const [submitted,    setSubmitted]    = useState(false);
  const [successMsg,   setSuccessMsg]   = useState("");
  const [photoPreview, setPhotoPreview] = useState(null);
  const [deviceTypes, setDeviceTypes] = useState(DEFAULT_DEVICE_TYPES);

  useEffect(() => {
    let cancelled = false;
    fetchDeviceTypesAPI()
      .then((res) => {
        if (cancelled) return;
        setDeviceTypes(mergeDeviceTypes(res?.deviceTypes || []));
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, []);

  const addDeviceTypeOption = useCallback(async (rawName) => {
    const name = String(rawName || "").trim();
    if (!name) {
      toast.error("Enter a device type name.");
      return "";
    }
    if (name.length > 40) {
      toast.error("Device type must be 40 characters or less.");
      return "";
    }
    try {
      const res = await createDeviceTypeAPI(name);
      const saved = res?.name || name;
      setDeviceTypes((prev) => mergeDeviceTypes([...(res?.deviceTypes || prev), saved]));
      toast.success(`Device type “${saved}” added`);
      return saved;
    } catch (err) {
      toastITApiFailure(err, "Could not save device type.");
      return "";
    }
  }, []);

  useEffect(() => {
    const refresh = () => {
      setHwTypes(getHwTypesForCategory(inventoryCategory, { includeAddNew: true }));
      setAccTypes(getAccessoryTypesForCategory(inventoryCategory, { includeAddNew: true }));
      setConsTypes(getConsumableTypesForCategory(inventoryCategory, { includeAddNew: true }));
    };
    refresh();
    return subscribeHwTypesChange(refresh);
  }, [inventoryCategory]);

  const isAddingNewHwType = hwType === ADD_NEW_HW_TYPE_VALUE;
  const isAddingNewAccType = accType === ADD_NEW_HW_TYPE_VALUE;
  const isAddingNewConsType = consType === ADD_NEW_HW_TYPE_VALUE;
  const selectedImportType = { Hardware: hwType, Accessories: accType, Consumables: consType }[category];

  const effectiveHwType = useMemo(() => {
    if (isAddingNewHwType) return customHwType.trim();
    return hwType;
  }, [hwType, customHwType, isAddingNewHwType]);

  const effectiveAccType = useMemo(() => {
    if (isAddingNewAccType) return customAccType.trim();
    return accType;
  }, [accType, customAccType, isAddingNewAccType]);

  const effectiveConsType = useMemo(() => {
    if (isAddingNewConsType) return customConsType.trim();
    return consType;
  }, [consType, customConsType, isAddingNewConsType]);
  const baseHwFields = useMemo(
    () => getHardwareFields(inventoryCategory, category, effectiveHwType || hwType),
    [inventoryCategory, category, effectiveHwType, hwType],
  );

  const rowType = useMemo(() => {
    if (category === "Software")  return "software";
    if (category !== "Hardware")  return "qty";
    if (mobileTabletHwTypes.includes(hwType)) return "mobile";
    return "hw";
  }, [category, hwType, mobileTabletHwTypes]);
  const hwFields = useMemo(
    () => (rowType === "mobile" ? getMobileTabletHardwareFields(baseHwFields) : baseHwFields),
    [rowType, baseHwFields],
  );
  const replaceModel = rowType === "mobile" || replacesModelWithProjectName(effectiveHwType || hwType);
  const validateOpts = useMemo(() => ({ vehicleMode, replaceModel }), [vehicleMode, replaceModel]);

  // ── Row management ─────────────────────────────────────────────────────────

  const resetForm = useCallback((nextRowType) => {
    setRows([blankRowForType(nextRowType)]);
    setSuccessMsg("");
    setSubmitted(false);
  }, []);

  const handleCategoryChange = useCallback((cat) => {
    setCategory(cat);
    const nextRowType =
      cat === "Software" ? "software" : cat !== "Hardware" ? "qty" : "hw";
    if (cat === "Hardware") {
      const types = getHwTypesForCategory(inventoryCategory);
      setHwType(types[0] || "Laptop");
      setCustomHwType("");
    }
    if (cat === "Accessories") {
      const types = getAccessoryTypesForCategory(inventoryCategory);
      setAccType(types[0] || "Mouse");
      setCustomAccType("");
    }
    if (cat === "Consumables") {
      const types = getConsumableTypesForCategory(inventoryCategory);
      setConsType(types[0] || "Pen Drive");
      setCustomConsType("");
    }
    resetForm(nextRowType);
  }, [resetForm, inventoryCategory]);

  const handleTypeChange = useCallback((e) => {
    const type = e.target.value;
    setHwType(type);
    setCustomHwType("");
    if (type === ADD_NEW_HW_TYPE_VALUE) {
      resetForm("hw");
      return;
    }
    resetForm(mobileTabletHwTypes.includes(type) ? "mobile" : "hw");
  }, [resetForm, mobileTabletHwTypes]);

  const handleAccTypeChange = useCallback((e) => {
    const type = e.target.value;
    setAccType(type);
    setCustomAccType("");
  }, []);

  const handleConsTypeChange = useCallback((e) => {
    const type = e.target.value;
    setConsType(type);
    setCustomConsType("");
  }, []);

  const confirmNewHwType = useCallback(() => {
    const saved = addCustomHwType(inventoryCategory, customHwType);
    if (!saved) {
      toast.error("Enter a valid hardware type name (max 40 characters).");
      return;
    }
    setHwTypes(getHwTypesForCategory(inventoryCategory, { includeAddNew: true }));
    setHwType(saved);
    setCustomHwType("");
    resetForm(mobileTabletHwTypes.includes(saved) ? "mobile" : "hw");
    toast.success(`Hardware type “${saved}” added`);
  }, [customHwType, inventoryCategory, mobileTabletHwTypes, resetForm]);

  const confirmNewAccType = useCallback(() => {
    const saved = addCustomAccessoryType(inventoryCategory, customAccType);
    if (!saved) {
      toast.error("Enter a valid accessory type name (max 40 characters).");
      return;
    }
    setAccTypes(getAccessoryTypesForCategory(inventoryCategory, { includeAddNew: true }));
    setAccType(saved);
    setCustomAccType("");
    toast.success(`Accessory type “${saved}” added`);
  }, [customAccType, inventoryCategory]);

  const confirmNewConsType = useCallback(() => {
    const saved = addCustomConsumableType(inventoryCategory, customConsType);
    if (!saved) {
      toast.error("Enter a valid consumable type name (max 40 characters).");
      return;
    }
    setConsTypes(getConsumableTypesForCategory(inventoryCategory, { includeAddNew: true }));
    setConsType(saved);
    setCustomConsType("");
    toast.success(`Consumable type “${saved}” added`);
  }, [customConsType, inventoryCategory]);

  const addRow    = useCallback(() => setRows((prev) => [...prev, blankRowForType(rowType)]), [rowType]);
  const removeRow = useCallback((id) => setRows((prev) => prev.length > 1 ? prev.filter((r) => r.id !== id) : prev), []);

  const updateRow = useCallback((id, field, value) => {
    setRows((prev) =>
      prev.map((r) => {
        if (r.id !== id) return r;
        const updated = { ...r, [field]: value };
        if (submitted) updated._errors = validateRow(updated, rowType, validateOpts);
        return updated;
      }),
    );
  }, [submitted, rowType, validateOpts]);

  // ── Photos ─────────────────────────────────────────────────────────────────

  const handlePhotoUpload = useCallback(async (rowId, files) => {
    if (!files?.length) return;
    try {
      const encoded = await runUpload("Preparing photos…", ({ signal, setProgress }) =>
        encodeInventoryFiles(files, { imagesOnly: true, signal, onProgress: setProgress }),
      );
      const compressed = encoded.map((e) => e.data);
      setRows((prev) =>
        prev.map((r) =>
          r.id === rowId ? { ...r, photos: [...r.photos, ...compressed] } : r,
        ),
      );
    } catch (err) {
      if (!isUploadAbort(err)) toast.error(err?.message || "Photo upload failed.");
    }
  }, [runUpload]);

  const removePhoto = useCallback((rowId, photoIndex) => {
    setRows((prev) =>
      prev.map((r) =>
        r.id === rowId
          ? { ...r, photos: r.photos.filter((_, i) => i !== photoIndex) }
          : r,
      ),
    );
  }, []);

  // ── Submit ─────────────────────────────────────────────────────────────────

  const handleSubmit = useCallback(async () => {
    setSubmitted(true);
    if (busy) {
      toast.warn("Please wait for uploads to finish.");
      return;
    }
    if (category === "Hardware" && isAddingNewHwType) {
      toast.error("Confirm the new hardware type before saving, or pick an existing type.");
      return;
    }
    if (category === "Accessories" && isAddingNewAccType) {
      toast.error("Confirm the new accessory type before saving, or pick an existing type.");
      return;
    }
    if (category === "Consumables" && isAddingNewConsType) {
      toast.error("Confirm the new consumable type before saving, or pick an existing type.");
      return;
    }
    const validated = rows.map((r) => ({ ...r, _errors: validateRow(r, rowType, validateOpts) }));
    setRows(validated);
    if (!validated.every((r) => Object.keys(r._errors).length === 0)) return;

    const rowNotes = (row) => {
      const t = String(row.remarks || "").trim();
      return t || null;
    };

    try {
      if (category === "Hardware") {
        const groups = new Map();
        validated.forEach((row) => {
          const key = row.brand.trim().toLowerCase();
          if (!groups.has(key)) groups.set(key, []);
          groups.get(key).push(row);
        });

        let addedCount = 0;
        const createdIds = [];
        for (const [brandKey, groupRows] of groups.entries()) {
          if (!brandKey) continue;
          const brandName = groupRows[0].brand.trim();
          const invNotes = groupRows.map(rowNotes).find(Boolean) || null;
          const invRes = await createInventoryItemAPI({
            name: brandName,
            category: "Hardware",
            inventoryCategory,
            hwType: effectiveHwType,
            notes: invNotes,
          });
          const inventoryItemId = invRes?.item?.id;
          if (!inventoryItemId) continue;
          createdIds.push(inventoryItemId);

          await createHardwareUnitsAPI({
            inventoryItemId,
            assetName: brandName,
            category: "Hardware",
            hwType: effectiveHwType,
            rows: groupRows,
          });
          addedCount += groupRows.length;
        }

        await syncITDataFromAPI();
        const unitLabel = vehicleMode ? "vehicle" : effectiveHwType;
        if (createdIds.length === 1) {
          toast.success(`${addedCount} ${unitLabel}${addedCount !== 1 ? "s" : ""} added. You can edit details here.`);
          open(inventoryAssetPath(createdIds[0], inventoryCategory, { edit: 1 }));
          return;
        }
        setSuccessMsg(
          `✅ ${addedCount} ${unitLabel}${addedCount !== 1 ? "s" : ""} added to ${inventoryCategory}.`,
        );
      } else if (category === "Software") {
        let totalLicenses = 0;
        const createdIds = [];
        for (const row of validated) {
          const qty = parseInt(row.quantity, 10) || 1;
          const invRes = await createInventoryItemAPI({
            name: row.name.trim(),
            category: "Software",
            inventoryCategory,
            notes: rowNotes(row),
          });
          const inventoryItemId = invRes?.item?.id;
          if (!inventoryItemId) continue;
          createdIds.push(inventoryItemId);
          await createSoftwareLicensesAPI({
            inventoryItemId,
            name: row.name.trim(),
            subscriptionStart: row.subscriptionStart,
            subscriptionEnd: row.subscriptionEnd,
            quantity: qty,
            notes: rowNotes(row),
          });
          totalLicenses += qty;
        }
        await syncITDataFromAPI();
        if (createdIds.length === 1) {
          toast.success(`${totalLicenses} Software license${totalLicenses !== 1 ? "s" : ""} added. You can edit details here.`);
          open(inventoryAssetPath(createdIds[0], inventoryCategory, { edit: 1 }));
          return;
        }
        setSuccessMsg(`✅ ${totalLicenses} Software license${totalLicenses !== 1 ? "s" : ""} added.`);
      } else if (category === "Accessories") {
        const createdIds = [];
        for (const row of validated) {
          const invRes = await createInventoryItemAPI({
            name: row.name.trim(),
            category,
            inventoryCategory,
            hwType: effectiveAccType || null,
            quantity: parseInt(row.quantity, 10),
            photos: row.photos || [],
            notes: rowNotes(row),
          });
          if (invRes?.item?.id) createdIds.push(invRes.item.id);
        }
        await syncITDataFromAPI();
        const totalQty = validated.reduce((sum, r) => sum + (parseInt(r.quantity, 10) || 0), 0);
        if (createdIds.length === 1) {
          toast.success(`${effectiveAccType || "Accessories"} added. You can edit details here.`);
          open(inventoryAssetPath(createdIds[0], inventoryCategory, { edit: 1 }));
          return;
        }
        setSuccessMsg(
          `✅ ${validated.length} ${effectiveAccType || "Accessories"} asset${validated.length !== 1 ? "s" : ""} (qty ${totalQty}) added.`,
        );
      } else if (category === "Consumables") {
        const createdIds = [];
        for (const row of validated) {
          const invRes = await createInventoryItemAPI({
            name: row.name.trim(),
            category,
            inventoryCategory,
            hwType: effectiveConsType || null,
            quantity: parseInt(row.quantity, 10),
            photos: row.photos || [],
            notes: rowNotes(row),
          });
          if (invRes?.item?.id) createdIds.push(invRes.item.id);
        }
        await syncITDataFromAPI();
        const totalQty = validated.reduce((sum, r) => sum + (parseInt(r.quantity, 10) || 0), 0);
        if (createdIds.length === 1) {
          toast.success(`${effectiveConsType || "Consumables"} added. You can edit details here.`);
          open(inventoryAssetPath(createdIds[0], inventoryCategory, { edit: 1 }));
          return;
        }
        setSuccessMsg(
          `✅ ${validated.length} ${effectiveConsType || "Consumables"} asset${validated.length !== 1 ? "s" : ""} (qty ${totalQty}) added.`,
        );
      } else {
        const createdIds = [];
        for (const row of validated) {
          const invRes = await createInventoryItemAPI({
            name: row.name.trim(),
            category,
            inventoryCategory,
            quantity: parseInt(row.quantity, 10),
            photos: row.photos || [],
            notes: rowNotes(row),
          });
          if (invRes?.item?.id) createdIds.push(invRes.item.id);
        }
        await syncITDataFromAPI();
        const totalQty = validated.reduce((sum, r) => sum + (parseInt(r.quantity, 10) || 0), 0);
        if (createdIds.length === 1) {
          toast.success("Asset added. You can edit details here.");
          open(inventoryAssetPath(createdIds[0], inventoryCategory, { edit: 1 }));
          return;
        }
        setSuccessMsg(
          `✅ ${validated.length} asset${validated.length !== 1 ? "s" : ""} (qty ${totalQty}) added to ${category}.`,
        );
      }

      setRows([blankRowForType(rowType)]);
      setSubmitted(false);
    } catch (err) {
      console.error("[AddNewAssets] Failed to save via API:", err);
      toastITApiFailure(err, "Failed to save assets.");
      setSuccessMsg("");
    }
  }, [
    rows,
    rowType,
    category,
    hwType,
    accType,
    consType,
    effectiveHwType,
    effectiveAccType,
    effectiveConsType,
    inventoryCategory,
    vehicleMode,
    validateOpts,
    isAddingNewHwType,
    isAddingNewAccType,
    isAddingNewConsType,
    open,
    busy,
  ]);

  // ── Derived ────────────────────────────────────────────────────────────────

  const allValid = useMemo(
    () => rows.every((r) => Object.keys(validateRow(r, rowType, validateOpts)).length === 0),
    [rows, rowType, validateOpts],
  );

  const previewPhotos = photoPreview
    ? (rows.find((r) => r.id === photoPreview)?.photos ?? [])
    : [];

  // ── Render ─────────────────────────────────────────────────────────────────

  return (
    <>
      <div className="ana-page">
        <main className="ana-main">
          {/* ── Step 1: Category + Hardware Type (inline) ── */}
          <section className="ana-section">
            <div className="ana-section-head">
              <span className="ana-section-num">01</span>
              <h2>Select Category</h2>
            </div>

            {/* Category chips + hardware-type dropdown on same row */}
            <div className="ana-category-row">
              <div className="ana-chip-group">
                {itemCategories.map((cat) => (
                  <button
                    key={cat}
                    type="button"
                    className={`ana-chip ${category === cat ? "selected" : ""}`}
                    onClick={() => handleCategoryChange(cat)}
                  >
                    {cat}
                  </button>
                ))}
              </div>

              {/* Dropdown — Hardware or Accessories type */}
              {category === "Hardware" && (
                <div className="ana-hwtype-dropdown-wrap">
                  <div className="ana-hwtype-select-block">
                    <label className="ana-hwtype-label" htmlFor="hw-type-select">
                      {vehicleMode ? "Vehicle Type" : "Hardware Type"}
                    </label>
                    <div className="ana-hwtype-select-wrap">
                      <select
                        id="hw-type-select"
                        className="ana-hwtype-select"
                        value={hwType}
                        onChange={handleTypeChange}
                      >
                        {hwTypes.map((type) => (
                          <option key={type} value={type}>
                            {hwTypeOptionLabel(type)}
                          </option>
                        ))}
                      </select>
                      <span className="ana-hwtype-chevron">▾</span>
                    </div>
                  </div>
                  {isAddingNewHwType && (
                    <div className="ana-hwtype-custom-block">
                      <label className="ana-hwtype-label" htmlFor="hw-type-custom">
                        New hardware type <span className="req">*</span>
                      </label>
                      <div className="ana-hwtype-custom-row">
                        <input
                          id="hw-type-custom"
                          className="ana-hwtype-custom-input"
                          placeholder={otherHwPlaceholder}
                          value={customHwType}
                          onChange={(e) => setCustomHwType(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              e.preventDefault();
                              confirmNewHwType();
                            }
                          }}
                        />
                        <button
                          type="button"
                          className="ana-hwtype-add-btn"
                          onClick={confirmNewHwType}
                        >
                          Add
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {category === "Accessories" && (
                <div className="ana-hwtype-dropdown-wrap">
                  <div className="ana-hwtype-select-block">
                    <label className="ana-hwtype-label" htmlFor="acc-type-select">
                      Accessory Type
                    </label>
                    <div className="ana-hwtype-select-wrap">
                      <select
                        id="acc-type-select"
                        className="ana-hwtype-select"
                        value={accType}
                        onChange={handleAccTypeChange}
                      >
                        {accTypes.map((type) => (
                          <option key={type} value={type}>
                            {hwTypeOptionLabel(type)}
                          </option>
                        ))}
                      </select>
                      <span className="ana-hwtype-chevron">▾</span>
                    </div>
                  </div>
                  {isAddingNewAccType && (
                    <div className="ana-hwtype-custom-block">
                      <label className="ana-hwtype-label" htmlFor="acc-type-custom">
                        New accessory type <span className="req">*</span>
                      </label>
                      <div className="ana-hwtype-custom-row">
                        <input
                          id="acc-type-custom"
                          className="ana-hwtype-custom-input"
                          placeholder={otherAccPlaceholder}
                          value={customAccType}
                          onChange={(e) => setCustomAccType(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              e.preventDefault();
                              confirmNewAccType();
                            }
                          }}
                        />
                        <button
                          type="button"
                          className="ana-hwtype-add-btn"
                          onClick={confirmNewAccType}
                        >
                          Add
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {category === "Consumables" && (
                <div className="ana-hwtype-dropdown-wrap">
                  <div className="ana-hwtype-select-block">
                    <label className="ana-hwtype-label" htmlFor="cons-type-select">
                      Consumable Type
                    </label>
                    <div className="ana-hwtype-select-wrap">
                      <select
                        id="cons-type-select"
                        className="ana-hwtype-select"
                        value={consType}
                        onChange={handleConsTypeChange}
                      >
                        {consTypes.map((type) => (
                          <option key={type} value={type}>
                            {hwTypeOptionLabel(type)}
                          </option>
                        ))}
                      </select>
                      <span className="ana-hwtype-chevron">▾</span>
                    </div>
                  </div>
                  {isAddingNewConsType && (
                    <div className="ana-hwtype-custom-block">
                      <label className="ana-hwtype-label" htmlFor="cons-type-custom">
                        New consumable type <span className="req">*</span>
                      </label>
                      <div className="ana-hwtype-custom-row">
                        <input
                          id="cons-type-custom"
                          className="ana-hwtype-custom-input"
                          placeholder={otherConsPlaceholder}
                          value={customConsType}
                          onChange={(e) => setCustomConsType(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              e.preventDefault();
                              confirmNewConsType();
                            }
                          }}
                        />
                        <button
                          type="button"
                          className="ana-hwtype-add-btn"
                          onClick={confirmNewConsType}
                        >
                          Add
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          </section>

          {/* Category + type pill */}
          <div className="ana-category-pill-row">
            <span className={`ana-cat-dot ${category.toLowerCase()}`} />
            <span className="ana-category-pill-label">
              {category}
              {category === "Hardware" && ` — ${effectiveHwType || hwType}`}
              {category === "Accessories" && ` — ${effectiveAccType || accType}`}
              {category === "Consumables" && ` — ${effectiveConsType || consType}`}
            </span>
          </div>

          {selectedImportType && selectedImportType !== ADD_NEW_HW_TYPE_VALUE && (
            <InventoryBulkUpload key={`${inventoryCategory}:${category}:${selectedImportType}`}
              inventoryCategory={inventoryCategory} category={category} assetType={selectedImportType} />
          )}

          {/* ── Step 2: Asset Table ── */}
          <section className="ana-section">
            <div className="ana-section-head">
              <span className="ana-section-num">02</span>
              <h2>
                {category === "Hardware"
                  ? `Add ${effectiveHwType || hwType || "Hardware"} Units`
                  : category === "Software"
                  ? "Add Software Licenses"
                  : category === "Accessories"
                  ? `Add ${effectiveAccType || accType || "Accessories"}`
                  : category === "Consumables"
                  ? `Add ${effectiveConsType || consType || "Consumables"}`
                  : `Add ${category}`}
              </h2>
              <span className="ana-row-count">
                {rows.length} row{rows.length !== 1 ? "s" : ""}
              </span>
            </div>
            <p className="ana-required-legend">
              Fields marked <span className="req">*</span> are required. Device Type is optional.
            </p>

            <div className="ana-table-wrap ana-table-wrap--responsive">
              <table className="ana-table">
                <thead>
                  <tr>
                    <th className="ana-th-idx">#</th>
                    {(rowType === "hw" || rowType === "mobile") && (
                      rowType === "mobile" ? (
                        <>
                          <th>{hwFields.projectCode.label} <span className="req">*</span></th>
                          <th>{hwFields.projectRefCode.label}</th>
                          <th>{hwFields.brand.label} <span className="req">*</span></th>
                          <th>IMEI 1</th>
                          <th>IMEI 2</th>
                          <th>{hwFields.serialNumber.label} <span className="req">*</span></th>
                          <th>Device Type</th>
                          <th>Photos</th>
                          <th>{hwFields.deviceLocation.label}</th>
                          <th>{hwFields.remarks?.label || "Comment"}</th>
                        </>
                      ) : (
                        <>
                          <th>{hwFields.brand.label} <span className="req">*</span></th>
                          {replaceModel ? (
                            <th>{hwFields.projectCode.label} <span className="req">*</span></th>
                          ) : (
                            <>
                              <th>{hwFields.make.label} <span className="req">*</span></th>
                              <th>{hwFields.projectCode.label}</th>
                            </>
                          )}
                          <th>{hwFields.model.label} <span className="req">*</span></th>
                          <th>{hwFields.serialNumber.label} <span className="req">*</span></th>
                          <th>Device Type</th>
                          <th>Photos</th>
                          <th>Remarks</th>
                        </>
                      )
                    )}
                    {rowType === "qty" && (
                      <>
                        <th>Asset Name <span className="req">*</span></th>
                        <th>Quantity <span className="req">*</span></th>
                        <th>Photos</th>
                        <th>Remarks</th>
                      </>
                    )}
                    {rowType === "software" && (
                      <>
                        <th>Software Name <span className="req">*</span></th>
                        <th>Start Date <span className="req">*</span></th>
                        <th>Valid Till <span className="req">*</span></th>
                        <th>Licenses <span className="req">*</span></th>
                        <th>Remarks</th>
                      </>
                    )}
                    <th className="ana-th-action" />
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row, idx) => (
                    <tr
                      key={row.id}
                      className={Object.keys(row._errors).length ? "row-invalid" : ""}
                    >
                      <td className="ana-td-idx" data-label={String(idx + 1)}>{idx + 1}</td>

                      {(rowType === "hw" || rowType === "mobile") && (
                        rowType === "mobile" ? (
                          <>
                            <CellInput
                              label={hwFields.projectCode.label}
                              value={row.projectCode}
                              error={row._errors.projectCode}
                              placeholder={hwFields.projectCode.placeholder}
                              onChange={(e) => updateRow(row.id, "projectCode", e.target.value)}
                            />
                            <CellInput
                              label={hwFields.projectRefCode.label}
                              value={row.projectRefCode || ""}
                              error={row._errors.projectRefCode}
                              placeholder={hwFields.projectRefCode.placeholder}
                              maxLength={120}
                              onChange={(e) => updateRow(row.id, "projectRefCode", e.target.value)}
                            />
                            <CellInput label={hwFields.brand.label} value={row.brand} error={row._errors.brand} placeholder={hwFields.brand.placeholder} onChange={(e) => updateRow(row.id, "brand", e.target.value)} />
                            <CellInput
                              label="IMEI 1"
                              value={row.imei1}
                              error={row._errors.imei1}
                              placeholder="Optional"
                              className="mono"
                              onChange={(e) => updateRow(row.id, "imei1", e.target.value)}
                            />
                            <CellInput
                              label="IMEI 2"
                              value={row.imei2}
                              error={row._errors.imei2}
                              placeholder="Optional"
                              className="mono"
                              onChange={(e) => updateRow(row.id, "imei2", e.target.value)}
                            />
                            <CellInput
                              label={hwFields.serialNumber.label}
                              value={row.serialNumber}
                              error={row._errors.serialNumber}
                              placeholder={hwFields.serialNumber.placeholder}
                              className="mono"
                              onChange={(e) => updateRow(row.id, "serialNumber", e.target.value)}
                            />
                            <CellDeviceType
                              value={row.deviceType || ""}
                              types={deviceTypes}
                              onAddType={addDeviceTypeOption}
                              onChange={(next) => updateRow(row.id, "deviceType", next)}
                            />
                          </>
                        ) : (
                          <>
                          <CellInput label={hwFields.brand.label} value={row.brand}  error={row._errors.brand}  placeholder={hwFields.brand.placeholder}  onChange={(e) => updateRow(row.id, "brand",  e.target.value)} />
                          {replaceModel ? (
                            <CellInput label={hwFields.projectCode.label} value={row.projectCode} error={row._errors.projectCode} placeholder={hwFields.projectCode.placeholder} onChange={(e) => updateRow(row.id, "projectCode", e.target.value)} />
                          ) : (
                            <>
                              <CellInput label={hwFields.make.label} value={row.make} error={row._errors.make} placeholder={hwFields.make.placeholder} onChange={(e) => updateRow(row.id, "make", e.target.value)} />
                              <CellInput label={hwFields.projectCode.label} value={row.projectCode} error={row._errors.projectCode} placeholder={hwFields.projectCode.placeholder} onChange={(e) => updateRow(row.id, "projectCode", e.target.value)} />
                            </>
                          )}
                          <CellInput label={hwFields.model.label} value={row.model}  error={row._errors.model}  placeholder={hwFields.model.placeholder}  onChange={(e) => updateRow(row.id, "model",  e.target.value)} />
                          <CellInput
                            label={hwFields.serialNumber.label}
                            value={row.serialNumber}
                            error={row._errors.serialNumber}
                            placeholder={hwFields.serialNumber.placeholder}
                            className="mono"
                            onChange={(e) => updateRow(row.id, "serialNumber", e.target.value)}
                          />
                          <CellDeviceType
                            value={row.deviceType || ""}
                            types={deviceTypes}
                            onAddType={addDeviceTypeOption}
                            onChange={(next) => updateRow(row.id, "deviceType", next)}
                          />
                          </>
                        )
                      )}

                      {rowType === "qty" && (
                        <>
                          <CellInput label="Asset Name" value={row.name}     error={row._errors.name}     placeholder="Asset name" onChange={(e) => updateRow(row.id, "name",     e.target.value)} />
                          <CellInput label="Quantity" value={row.quantity} error={row._errors.quantity} type="number" min="1" placeholder="Qty" className="ana-qty-input" onChange={(e) => updateRow(row.id, "quantity", e.target.value)} />
                        </>
                      )}

                      {rowType === "software" && (
                        <>
                          <CellInput label="Software Name" value={row.name}              error={row._errors.name}              placeholder="e.g. Microsoft 365" onChange={(e) => updateRow(row.id, "name",              e.target.value)} />
                          <CellInput label="Start Date" value={row.subscriptionStart} error={row._errors.subscriptionStart} type="date"                      onChange={(e) => updateRow(row.id, "subscriptionStart", e.target.value)} />
                          <CellInput label="Valid Till" value={row.subscriptionEnd}   error={row._errors.subscriptionEnd}   type="date"                      onChange={(e) => updateRow(row.id, "subscriptionEnd",   e.target.value)} />
                          <CellInput label="Licenses" value={row.quantity}          error={row._errors.quantity}          type="number" min="1" placeholder="1" className="ana-qty-input" onChange={(e) => updateRow(row.id, "quantity", e.target.value)} />
                        </>
                      )}

                      {rowType !== "software" && (
                        <td className="ana-td-photos" data-label="Photos">
                          <div className="ana-photo-cell">
                            <label className="ana-photo-btn">
                              <input
                                type="file"
                                accept="image/*"
                                multiple
                                style={{ display: "none" }}
                                disabled={busy}
                                onClick={(e) => { e.target.value = null; }}
                                onChange={(e) => handlePhotoUpload(row.id, e.target.files)}
                              />
                              {busy ? "Uploading…" : "Upload"}
                            </label>
                            {row.photos.length > 0 && (
                              <button
                                type="button"
                                className="ana-photo-count-btn"
                                onClick={() => setPhotoPreview(row.id)}
                              >
                                {row.photos.length} photo{row.photos.length > 1 ? "s" : ""}
                              </button>
                            )}
                          </div>
                        </td>
                      )}

                      {rowType === "mobile" && (
                        <CellInput
                          label={hwFields.deviceLocation.label}
                          value={row.deviceLocation}
                          error={row._errors.deviceLocation}
                          placeholder={hwFields.deviceLocation.placeholder}
                          onChange={(e) => updateRow(row.id, "deviceLocation", e.target.value)}
                        />
                      )}

                      <CellRemarks
                        label={rowType === "mobile" ? (hwFields.remarks?.label || "Comment") : "Remarks"}
                        placeholder={
                          rowType === "mobile"
                            ? (hwFields.remarks?.placeholder || "Optional comment (min 10 chars if filled)")
                            : "Optional note (min 10 chars if filled)"
                        }
                        value={row.remarks}
                        error={row._errors.remarks}
                        onChange={(e) => updateRow(row.id, "remarks", e.target.value)}
                      />

                      <td className="ana-td-action" data-label="">
                        <button
                          type="button"
                          className="ana-btn-rm-row"
                          onClick={() => removeRow(row.id)}
                          disabled={rows.length === 1}
                          title="Remove row"
                          aria-label={`Remove unit ${idx + 1}`}
                        >
                          ✕
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <button type="button" className="ana-btn-add-row" onClick={addRow}>
              + Add Row
            </button>
            <InventoryFormActions
              onCancel={() => back(`${BASE}?cat=${encodeURIComponent(inventoryCategory)}`)}
              onSave={handleSubmit}
              disabled={busy}
              invalid={!allValid && submitted}
              notice={successMsg}
            />
          </section>
        </main>
      </div>

      {photoPreview && (
        <PhotoModal
          photos={previewPhotos}
          onClose={() => setPhotoPreview(null)}
          onRemovePhoto={(photoIndex) => {
            removePhoto(photoPreview, photoIndex);
            if (previewPhotos.length === 1) setPhotoPreview(null);
          }}
        />
      )}
    </>
  );
}

// ─── AddNewAssets (default export) ───────────────────────────────────────────

const FORM_ENABLED_KEYS = new Set(ASSET_TYPE_TABS.map((t) => t.key));

export default function AddNewAssets() {
  const { back } = useInventoryNavigation();
  const [searchParams, update] = useInventoryQuery();
  const invFromUrl = searchParams.get("inv");
  const activeType = inventoryCategoryToKey(
    isValidInventoryCategory(invFromUrl) ? invFromUrl : "IT Assets",
  );
  const activeInventoryCategory = keyToInventoryCategory(activeType);
  const formEnabled = FORM_ENABLED_KEYS.has(activeType);

  const selectType = (key) => {
    update({ inv: keyToInventoryCategory(key) });
  };

  return (
    <div className="ana-outer">
      <div className="ana-top-bar">
        <button className="ana-back" onClick={() => back(`${BASE}?cat=${encodeURIComponent(activeInventoryCategory)}`)}>
          ← Back
        </button>
        <h1 className="ana-top-title">Add New Assets</h1>
      </div>

      <nav className="ana-type-tabs">
        {ASSET_TYPE_TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            className={`ana-type-tab ${activeType === t.key ? "active" : ""}`}
            onClick={() => selectType(t.key)}
          >
            {t.label}
          </button>
        ))}
      </nav>

      <div className="ana-type-content">
        {formEnabled ? (
          isOfficeInventoryCategory(activeInventoryCategory) ? (
            <OfficeStockForm />
          ) : activeInventoryCategory === "Transport Assets" ? (
            <TransportVehicleForm />
          ) : activeInventoryCategory === "Infrastructure Assets" ? (
            <InfrastructureAddForm />
          ) : (
            <InventoryAssetsForm inventoryCategory={activeInventoryCategory} />
          )
        ) : (
          <WorkInProgress label={ASSET_TYPE_TABS.find((t) => t.key === activeType)?.label} />
        )}
      </div>
    </div>
  );
}





