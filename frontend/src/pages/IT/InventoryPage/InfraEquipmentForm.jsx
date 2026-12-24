import { useState, useCallback } from "react";
import { useInventoryNavigation } from "./inventoryNavigation";
import { toast } from "react-toastify";
import {
  createHardwareUnitsAPI,
  createInventoryItemAPI,
  toastITApiFailure,
  syncITDataFromAPI,
} from "../Data";
import { encodeInventoryFiles, isUploadAbort, useInventoryUpload } from "./InventoryUploadLock";
import InventoryBulkUpload from "./InventoryBulkUpload";
import { InventoryRowInput } from "./InventoryRowInput";
import { InventoryFormActions } from "./InventoryFormActions";
import {
  getFieldMeta,
  InventoryFileCell,
} from "./inventoryFileUpload";
import "./AddnewAssets.css";

const BASE = "/it/inventory";
const INV_CAT = "Infrastructure Assets";

const blankRow = () => ({
  id: Date.now() + Math.random(),
  assetName: "",
  location: "",
  assetTag: "",
  make: "",
  model: "",
  projectCode: "",
  vendor: "",
  purchaseDate: "",
  photos: [],
  photoNames: [],
  photoUploading: false,
  _uploadingPhotoNames: [],
  _errors: {},
});

function validateRow(row) {
  const errors = {};
  if (!row.assetName.trim()) errors.assetName = "Required";
  if (!row.location.trim()) errors.location = "Required";
  if (!row.assetTag.trim()) errors.assetTag = "Required";
  if (!row.purchaseDate) errors.purchaseDate = "Required";
  return errors;
}

export default function InfraEquipmentForm({ equipmentType }) {
  const { back } = useInventoryNavigation();
  const { runUpload } = useInventoryUpload();
  const effectiveType = equipmentType || "Equipment";
  const [rows, setRows] = useState([blankRow()]);
  const [submitted, setSubmitted] = useState(false);
  const [successMsg, setSuccessMsg] = useState("");
  const [saving, setSaving] = useState(false);

  const updateRow = useCallback((id, field, value) => {
    setRows((prev) =>
      prev.map((r) => {
        if (r.id !== id) return r;
        const updated = { ...r, [field]: value };
        if (submitted) updated._errors = validateRow(updated);
        return updated;
      }),
    );
  }, [submitted]);

  const uploadFiles = useCallback(async (rowId, field, files, { imagesOnly = true } = {}) => {
    if (!files?.length) return;
    const meta = getFieldMeta(field);
    const fileList = Array.from(files);
    const pendingNames = fileList.map((f) => f.name);

    setRows((prev) =>
      prev.map((r) =>
        r.id === rowId
          ? { ...r, [meta.uploadingKey]: true, [meta.pendingKey]: pendingNames }
          : r,
      ),
    );

    try {
      const encoded = await runUpload("Preparing files…", ({ signal, setProgress }) =>
        encodeInventoryFiles(fileList, { imagesOnly, signal, onProgress: setProgress }),
      );
      const dataUrls = encoded.map((e) => e.data);
      const names = encoded.map((e) => e.name);

      setRows((prev) =>
        prev.map((r) =>
          r.id === rowId
            ? {
                ...r,
                [field]: [...(r[field] || []), ...dataUrls],
                [meta.namesKey]: [...(r[meta.namesKey] || []), ...names],
                [meta.uploadingKey]: false,
                [meta.pendingKey]: [],
              }
            : r,
        ),
      );
      if (names.length === 1) {
        toast.success(`Photo "${names[0]}" added.`);
      } else {
        toast.success(`${names.length} photos added.`);
      }
    } catch (err) {
      setRows((prev) =>
        prev.map((r) =>
          r.id === rowId
            ? { ...r, [meta.uploadingKey]: false, [meta.pendingKey]: [] }
            : r,
        ),
      );
      if (!isUploadAbort(err)) toast.error(err?.message || "Could not process image.");
    }
  }, [runUpload]);

  const handleSubmit = useCallback(async () => {
    setSubmitted(true);
    const validated = rows.map((r) => ({ ...r, _errors: validateRow(r) }));
    setRows(validated);
    if (!validated.every((r) => Object.keys(r._errors).length === 0)) return;
    if (validated.some((r) => r.photoUploading)) {
      toast.warn("Please wait for uploads to finish.");
      return;
    }

    setSaving(true);
    try {
      let added = 0;
      for (const row of validated) {
        const name = row.assetName.trim();
        const invRes = await createInventoryItemAPI({
          name,
          category: "Equipment",
          inventoryCategory: INV_CAT,
          hwType: effectiveType,
          vendor: row.vendor.trim() || null,
          purchaseDate: row.purchaseDate,
          location: row.location.trim(),
          photos: row.photos || [],
        });
        const inventoryItemId = invRes?.item?.id;
        if (!inventoryItemId) continue;

        await createHardwareUnitsAPI({
          inventoryItemId,
          assetName: name,
          category: "Equipment",
          hwType: effectiveType,
          rows: [
            {
              brand: row.make.trim() || name,
              make: row.make.trim() || "",
              model: row.model.trim() || "—",
              projectCode: row.projectCode.trim(),
              serialNumber: row.assetTag.trim(),
              photos: row.photos || [],
            },
          ],
        });
        added += 1;
      }

      await syncITDataFromAPI();
      const msg = `${added} equipment item${added !== 1 ? "s" : ""} saved.`;
      setSuccessMsg(`✅ ${msg}`);
      toast.success(msg);
      setRows([blankRow()]);
      setSubmitted(false);
    } catch (err) {
      toastITApiFailure(err, "Failed to save equipment.");
    } finally {
      setSaving(false);
    }
  }, [rows, effectiveType]);

  return (
    <>
      <InventoryBulkUpload key={effectiveType} inventoryCategory={INV_CAT} category="Equipment" assetType={effectiveType} />
      <section className="ana-section">
        <div className="ana-section-head">
          <span className="ana-section-num">02</span>
          <h2>Installed equipment — {effectiveType}</h2>
          <span className="ana-row-count">{rows.length} row{rows.length !== 1 ? "s" : ""}</span>
        </div>
        <div className="ana-table-wrap ana-table-wrap--responsive">
          <table className="ana-table" aria-label="Equipment rows">
            <tbody>
              {rows.map((row, idx) => (
                <tr key={row.id} className={Object.keys(row._errors).length ? "row-invalid" : ""}>
                  <td className="ana-td-idx" data-row-kind="Equipment" data-label={idx + 1}>{idx + 1}</td>
                  <InventoryRowInput label="Asset name" required value={row.assetName} error={row._errors.assetName} placeholder="e.g. Core switch" onChange={(e) => updateRow(row.id, "assetName", e.target.value)} />
                  <InventoryRowInput label="Site / location" required value={row.location} error={row._errors.location} placeholder="Server room A" onChange={(e) => updateRow(row.id, "location", e.target.value)} />
                  <InventoryRowInput label="Asset tag / ID" required value={row.assetTag} error={row._errors.assetTag} placeholder="INF-001" className="mono" onChange={(e) => updateRow(row.id, "assetTag", e.target.value)} />
                  <InventoryRowInput label="Make" value={row.make} placeholder="Cisco" onChange={(e) => updateRow(row.id, "make", e.target.value)} />
                  <InventoryRowInput label="Model" value={row.model} placeholder="2960" onChange={(e) => updateRow(row.id, "model", e.target.value)} />
                  <InventoryRowInput label="Project name" value={row.projectCode} placeholder="Enter Project name" onChange={(e) => updateRow(row.id, "projectCode", e.target.value)} />
                  <InventoryRowInput label="Vendor" value={row.vendor} placeholder="Supplier" onChange={(e) => updateRow(row.id, "vendor", e.target.value)} />
                  <InventoryRowInput label="Purchase date" required value={row.purchaseDate} error={row._errors.purchaseDate} type="date" onChange={(e) => updateRow(row.id, "purchaseDate", e.target.value)} />
                  <InventoryFileCell
                    row={row}
                    field="photos"
                    buttonLabel="Upload"
                    accept="image/*"
                    imagesOnly
                    onUpload={uploadFiles}
                  />
                  <td className="ana-td-action">
                    <button type="button" className="ana-btn-rm-row" onClick={() => setRows((p) => (p.length > 1 ? p.filter((r) => r.id !== row.id) : p))} disabled={rows.length === 1} aria-label={`Remove equipment ${idx + 1}`}>✕</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <button type="button" className="ana-btn-add-row" onClick={() => setRows((p) => [...p, blankRow()])}>+ Add Row</button>
        <InventoryFormActions
          onCancel={() => back(`${BASE}?cat=${encodeURIComponent(INV_CAT)}`)}
          onSave={handleSubmit}
          saving={saving}
          notice={successMsg}
        />
      </section>
    </>
  );
}
