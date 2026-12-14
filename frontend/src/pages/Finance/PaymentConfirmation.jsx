import { useState } from "react";
import "./PaymentConfirmation.css";

export function PaymentConfirmation({ label, busy, onConfirm, reasonOnly = false, earliest, description }) {
  const [open, setOpen] = useState(false);
  const today = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Kolkata" }).format(new Date());
  if (!open) return <button type="button" className="payment-open" disabled={busy} onClick={() => setOpen(true)}>{label}</button>;
  return (
    <form className="payment-confirm" onSubmit={async event => {
      event.preventDefault();
      const fields = Object.fromEntries(new FormData(event.currentTarget));
      if (await onConfirm(fields)) setOpen(false);
    }}>
      <strong>{label}</strong>
      {description && <span>{description}</span>}
      {!reasonOnly && <>
        <small>Record a completed payment. This does not transfer funds.</small>
        <label>Transaction reference<input name="payment_reference" required minLength={4} maxLength={80} autoComplete="off" /></label>
        <label>Payment date<input name="payment_date" type="date" required min={earliest} max={today} defaultValue={today} /></label>
      </>}
      <label>{reasonOnly ? "Reason" : "Note (optional)"}<input name="reason" required={reasonOnly} maxLength={500} /></label>
      <div><button type="button" disabled={busy} onClick={() => setOpen(false)}>Cancel</button>
        <button type="submit" disabled={busy}>{busy ? "Saving…" : "Confirm"}</button></div>
    </form>
  );
}
