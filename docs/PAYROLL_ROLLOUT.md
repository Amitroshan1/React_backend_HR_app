# Payroll reconciliation and rollout

Use a staging copy with mail and bank integrations disabled. The application changes do not migrate, settle or reopen any historical payroll.

## Before enabling salary credit

1. Export monthly payroll, salary revisions, prior employer tax details, tax deducted and loan balances using the existing authorized Accounts and Finance tools. Retain the original exports with the payroll team.
2. Identify outstanding batches saved by an older build. The old draft save could already have posted a loan deduction. Reconcile each affected balance against the loan ledger before confirming salary credit. The new confirmation posts the final recovery once. Stop for any discrepancy.
3. Check for missing CTC effective dates, overlapping corrections and missing paid payroll months. Restore verified history before accepting a tax estimate. Only included credited batch members and paid or locked legacy rows count as settled. A paid month must have a single row.
4. Review Maharashtra LWF coverage, employee PF membership, EPS eligibility, ESI contribution periods, voluntary contributions and the applicable work state. The new Maharashtra rate applies to covered workers. The existing model cannot establish every eligibility exception from salary alone. Check legacy records without PF mode and historical LWF periods separately.
5. Review statutory wage exclusions and any add-back with the payroll specialist. The CTC warning is a screening check. It does not reclassify allowances or certify the statutory wage base.
6. Check PAN status, residency, special-rate income, employer NPS, prior employer amounts, tax relief on arrears, exempt exit encashment and any March salary paid in April. The ledger groups by payroll month and assumes expense reimbursements are substantiated. It treats in-service encashment, bonus and arrears as taxable. Reconcile cross-year payment dates and exceptions separately.
7. Compare a closed month against the approved workbook before issuing any salary. Verify each employee's gross, adjustments, all deductions, net pay and year-to-date amounts through the roster, salary statement, Finance batch, bank file and payroll PDFs. Inspect edited rows and overrides with the second reviewer.
8. Reconcile the annual summary against official records. The Form 130 / 138 references identify the new reporting period. The summary is an internal reconciliation and does not file a return or issue a TRACES certificate.

## Acceptance cases

- A mid-month increment changes only payable dates on or after the revision. Correct attendance by date when rates differ.
- For an already covered employee with capped wages above both limits and a complete September 2026, verify the 16-day and 14-day calculation against the ECR.
- With December already paid, the year contains nine settled months and three projected months. Compare this with a draft December containing taxable bonus, arrears, unpaid leave and a supported expense claim.
- Repeating a draft save must leave loan principal unchanged. Verify salary confirmation retries on an isolated test batch only.
- Verify negative cases for missing rules, missing PAN on taxable pay, unresolved deductions, unapproved revisions, encrypted compensation and cross-company access.
- Rebuild and restart frontend and backend together. Verify the API and screen agree after reload. Keep approvals paused if any row differs from the reconciled result.

## Recovery

Stop approval and credit confirmation on discrepancies. Preserve audit history and reconcile any already posted loan or salary movements before reverting application versions. Reverting binaries alone cannot reverse a posted payment. Correct finalized amounts through authorized adjustment records.

## Declaration and payroll release checks

1. Back up the database and test the upgrade on a copy. Verify that tax_approval_history has the nullable approved_snapshot JSON column before enabling writes. Apply the schema change through your migration process if startup DDL is disabled. Restrict access to snapshots and proof files.
2. Check for multiple declarations for one company, employee and financial year, including 2026-27 and 2026-2027. Reconcile conflicts against approval history before processing. Preserve both records for audit. Check open amendments created before snapshots existed against the last approved evidence.
3. Review legacy profile elections, overrides with missing timestamps and all previously processed payroll. Undated overrides are ignored. HR overrides apply only in the Indian financial year when recorded. Configure proof deadlines for each company and year if required. Review outstanding provisional claims before year-end.
4. Recalculate and compare draft TDS against approved declarations, effective salary revisions, actual deductions and previous-employer evidence. Review manual amounts separately. Reconcile paid and locked periods through controlled adjustments. Check annual certificate totals against tax records before issue.


## Finance review and payment controls

- Upgrade backend and frontend together. On a database copy, create the finance_events table from the SQLAlchemy model in website/models/finance_event.py. The payroll table startup hook also checks for this table where runtime schema creation is enabled. Verify both the company/reference unique constraint and the company/record history index. Old clients lack review fingerprints and payment fields.
- Confirm that each company has independent managers, Accounts reviewers and Finance payers. Claims marked approved before this release have no reliable historical approver ID. Check their original supporting records before verification. Existing paid records stay closed. The history view starts with events captured after this upgrade.
- Resolve duplicate settlements for a last working day and confirm exit clearances before finalization. Reconcile old approvals and manually entered deductions. Confirm only fully successful batch transfers. Keep partial bank failures open and reconcile externally. Use the bank's unique identifier for each recorded transaction. Reusing a reference across records in the same company is blocked.
- Approved batches that predate the review fingerprint cannot be issued directly. For genuinely unpaid batches use Return unpaid batch for correction, then resubmit to Finance. For money already transferred reconcile with Finance before any further action. Never initiate a second transfer.
- Test alternate roles, parallel requests and a rollback on the target database engine before rollout. A failed employee email after recording payment needs delivery follow-up. Never replay the payment for an email retry.

## Historical payroll and release checks

- Deploy the API and browser changes together. Verify the payroll bootstrap created `payroll_openings` with a unique employee and period constraint. Confirm compensation encryption and test recovery of an opening entry after key rotation in staging.
- Reconcile the current employer's register against credited payroll for each employee from April or joining, whichever is later. Accounts enters missing completed months under Opening balances, including documented zero-pay months. Enter taxable gross, employee PF, professional tax, TDS and the source register reference. Keep prior employer details in the employee declaration.
- Independent Finance reviewers can reject an incorrect entry with a reason. Accounts can resubmit it. Approved entries cannot be edited through the UI. Escalate discrepancies for documented reconciliation before issuing pay. Pending and approved months are excluded from new payroll. Review balances against the quarterly totals before issuing certificates.
- Verify the employee's recorded department and circle at month end or exit. Department uses the current employee record. Check historical transfers manually. Refresh attendance when a mid-month salary revision conflicts with manual days, then review any deduction overrides again. Finance must acknowledge the differences and record its review.
- Before finalizing settlements, reconcile historical credits and active loan recoveries. Recreate stale previews. Close a zero balance with a reason. Check the `closed_zero` audit event. No bank reference or payment email is generated for this action.
- These checks do not reverse historical transfers, correct existing duplicate credits or import missing payroll automatically. Review earlier payroll, opening balances and settlement registers together before rollout.
