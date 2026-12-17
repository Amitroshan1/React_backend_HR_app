import { useId, useRef, useState } from "react";
import { ChevronDown, CircleCheck, CloudUpload, Download } from "lucide-react";
import { toast } from "react-toastify";
import { getITApiErrorMessage, inventoryImportAPI, inventoryImportTemplateAPI, syncITDataFromAPI } from "../Data";

export default function InventoryBulkUpload({ inventoryCategory, category, assetType = "" }) {
  const fileId = useId();
  const input = useRef(null);
  const working = useRef(false);
  const [busy, setBusy] = useState("");
  const [template, setTemplate] = useState(null);
  const [file, setFile] = useState(null);
  const [review, setReview] = useState(null);
  const [error, setError] = useState(null);
  const [message, setMessage] = useState("");
  const selection = { inventory_category: inventoryCategory, category, hw_type: assetType };
  const label = assetType || category;
  const sizeLimit = template && (template.max_bytes >= 1024 * 1024
    ? `${template.max_bytes / (1024 * 1024)} MB`
    : `${template.max_bytes / 1024} KB`);

  async function loadTemplate(event) {
    if ((!event.currentTarget.open && event.type === "toggle") || template || working.current) return;
    working.current = true;
    setBusy("template");
    setError(null);
    try {
      setTemplate(await inventoryImportTemplateAPI(selection));
    } catch (failure) {
      setError({ message: getITApiErrorMessage(failure, "Could not load the CSV template.") });
    } finally {
      working.current = false;
      setBusy("");
    }
  }

  function selectFile(event) {
    const next = event.target.files?.[0];
    setFile(null);
    setReview(null);
    setError(null);
    setMessage("");
    if (!next) return;
    if (!next.name.toLowerCase().endsWith(".csv") || next.size > template.max_bytes) {
      setError({ message: `Choose a CSV file no larger than ${sizeLimit}.` });
      event.target.value = "";
      return;
    }
    setFile(next);
  }

  async function upload(confirm) {
    if (working.current || !file || (confirm && !review?.review_token)) return;
    working.current = true;
    setBusy(confirm ? "import" : "review");
    setError(null);
    setMessage("");
    if (!confirm) setReview(null);
    try {
      const result = await inventoryImportAPI(selection, file, confirm ? review.review_token : null);
      if (!confirm) {
        setReview(result);
        return;
      }
      const status = result.already_imported
        ? `These rows were already imported into ${inventoryCategory}.`
        : `${result.imported_rows} ${result.imported_rows === 1 ? "row" : "rows"} imported into ${inventoryCategory}.`;
      setMessage(status);
      toast.success(status);
      setFile(null);
      setReview(null);
      if (input.current) input.current.value = "";
      void syncITDataFromAPI().catch(() => {});
    } catch (failure) {
      const issues = failure.data?.errors;
      setError({ message: getITApiErrorMessage(failure, "Could not process the CSV. Try again."), rows: issues });
      if (issues?.length || failure.status === 400) setReview(null);
    } finally {
      working.current = false;
      setBusy("");
    }
  }

  return (
    <details className="ana-bulk-upload" onToggle={loadTemplate}>
      <summary className="ana-bulk-trigger">
        <span className="ana-bulk-icon"><CloudUpload size={21} aria-hidden="true" /></span>
        <span className="ana-bulk-trigger-text">
          <strong>Bulk upload CSV</strong>
          <span>Use a template to add multiple assets at once.</span>
        </span>
        <ChevronDown size={19} className="ana-bulk-chevron" aria-hidden="true" />
      </summary>
      <div className="ana-bulk-content">
        <p className="ana-bulk-scope">Import into <strong>{inventoryCategory} · {label}</strong></p>
        {busy === "template" && <p role="status">Loading template…</p>}
        {error && <div className="ana-bulk-error" role="alert">
          <p>{error.message}</p>
          {error.rows?.length > 0 && <ul>{error.rows.map(({ row, messages }) => (
            <li key={row}><strong>Row {row}</strong> {messages.join(" ")}</li>
          ))}</ul>}
          {!template && <button type="button" className="ana-btn-add-row" disabled={!!busy} onClick={loadTemplate}>Retry</button>}
        </div>}
        {message && <p className="ana-bulk-success" role="status">
          <CircleCheck size={18} aria-hidden="true" />{message}
        </p>}
        {template && <>
          <div className="ana-bulk-fields">
            <div className="ana-bulk-field">
              <a className="ana-bulk-button" download={`inventory-${label.toLowerCase().replace(/[^a-z0-9]+/g, "-")}.csv`}
                href={`data:text/csv;charset=utf-8,${encodeURIComponent(template.columns.join(",") + "\r\n")}`}>
                <Download size={16} aria-hidden="true" /> Download CSV template
              </a>
              <p className="ana-bulk-hint">Keep the template headers. Enter identifiers as text and dates as YYYY-MM-DD.</p>
            </div>
            <div className="ana-bulk-field">
              <label htmlFor={fileId}>Select CSV file</label>
              <div className="ana-bulk-file-row">
                <input ref={input} id={fileId} type="file" accept=".csv,text/csv" disabled={!!busy}
                  aria-describedby={`${fileId}-limits`} onChange={selectFile} />
                <button type="button" className="ana-bulk-button ana-bulk-button--primary"
                  onClick={() => upload(false)} disabled={!file || !!busy || !!review}>
                  {busy === "review" ? "Reviewing…" : "Review CSV"}
                </button>
              </div>
              <p id={`${fileId}-limits`} className="ana-bulk-hint">Up to {template.max_rows} rows · {sizeLimit}</p>
            </div>
          </div>
          <p className="ana-bulk-hint"><strong>Required on every row</strong> · {template.required.join(", ")}</p>
        </>}
        {review && <div className="ana-bulk-preview">
          <p role="status">{review.rows.length} {review.rows.length === 1 ? "row ready" : "rows ready"} to import.</p>
          <div className="ana-table-wrap" tabIndex={0} role="region" aria-label="CSV preview">
            <table className="ana-table">
              <thead><tr><th scope="col">Row</th>{template.columns.map(column => <th scope="col" key={column}>{column}</th>)}</tr></thead>
              <tbody>{review.rows.map(({ row, values }) => (
                <tr key={row}><th scope="row">{row}</th>{template.columns.map(column => <td key={column}>{values[column]}</td>)}</tr>
              ))}</tbody>
            </table>
          </div>
          <button type="button" className="ana-bulk-button ana-bulk-button--primary" onClick={() => upload(true)} disabled={!!busy}>
            {busy === "import" ? "Importing…" : "Import assets"}
          </button>
        </div>}
      </div>
    </details>
  );
}
