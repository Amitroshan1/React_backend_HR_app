import { useId } from "react";

export function InventoryRowInput({ label, required, error, className = "", ...props }) {
  const id = useId();
  return (
    <td>
      <label htmlFor={id} className="ana-row-field-label">
        {label}{required && <span className="req" aria-hidden="true"> *</span>}
      </label>
      <input {...props} id={id} className={`ana-cell-input ${className} ${error ? "err" : ""}`}
        aria-required={required || undefined} aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${id}-error` : undefined} />
      {error && <span id={`${id}-error`} className="ana-cell-err">{error}</span>}
    </td>
  );
}
