export function InventoryFormActions({ onCancel, onSave, saving, disabled, invalid, notice }) {
  return (
    <div className="ana-inventory-form-actions">
      <div className="ana-footer-info" aria-live="polite">
        {invalid && <span className="ana-footer-warn">Fix validation errors above before submitting</span>}
        {notice && <span className="ana-footer-success">{notice}</span>}
      </div>
      <div className="ana-footer-actions">
        <button type="button" className="ana-btn-cancel" onClick={onCancel}>Cancel</button>
        <button type="button" className="ana-btn-submit" onClick={onSave} disabled={saving || disabled}>
          {saving ? "Saving…" : "Save to Inventory"}
        </button>
      </div>
    </div>
  );
}
