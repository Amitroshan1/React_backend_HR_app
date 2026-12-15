# Asset returns and replacements

Implementation plan for Dashboard → My Assets and IT → Return Requests

## Employee and IT workflow

1. In `EmployeeAssetsDetails.jsx`, replace the inventory destination selector with **Return asset** and **Request replacement**. Show the selected asset and ID, a required short reason, optional files, and quantity where applicable. Use one request per assigned asset. Employees never select a replacement device, stock destination or employee.
2. Offer replacement for individually tracked hardware, including laptops. Keep existing quantity and software returns. A future stock or licence exchange needs its own compatibility and quantity rules. Keep daily loans in their existing receipt workflow.
3. In `ReturnRequests.jsx`, show request type, reference, employee, asset, issue, attachments, status and next action. Allow IT to approve or reject with a reason. Approval changes no assignment. Where a replacement is unavailable, IT can mark **Awaiting stock** and resume the approved request when a device is available.
4. At physical receipt, IT records condition and chooses Available, In Repair, Not Working or Removed From IT for eligible hardware. Require an explicit selection. Keep existing supported destinations for other returns. Removal from IT must preserve history and follow the existing removal policy. A fault report alone does not authorize disposal.
5. For replacement, search compatible available units by model, asset ID or serial number. Show old and new identifiers side by side with the employee's name. Require IT to confirm receipt of the original and handover of the replacement. For a return, confirm receipt only.
6. After refresh, My Assets shows the replacement or removes the returned assignment. Both screens retain the request, outcome, dates and asset references. Rejection leaves the original assigned and permits a new request.

## Implementation order

1. **Data and migration.** Extend `ITAssetReturnRequest` in `models/it_models.py` through the repository's tenant migration path. Add request type (existing rows default to return), nullable replacement unit ID, original and replacement identity snapshots, IT handler, condition, and final disposition. Specify both unit relationship foreign keys explicitly. Preserve historical destinations. Treat legacy pending destinations as suggestions that IT must confirm. Test an upgrade twice on a populated database.
2. **API and access.** Extend `it.py` and `IT/Data.js`. Keep the current list, employee history, submit, approve, reject and complete endpoints. Add stock-wait and scoped candidate lookup. Require exactly one asset reference, a valid quantity, ownership, company membership and a nonblank reason. Prevent concurrent duplicate requests across both types, including awaiting stock. Ignore legacy employee destination values for new requests. Restrict decisions and replacement search to authorized IT staff. Preserve existing feature flags and laptop workspace restrictions.
3. **Handover.** Extract the existing assignment and check-in operations into shared service functions without internal commits or immediate mail. Lock the request, inventory records and units in consistent ID order. Recheck request state, employee, actual owner, stock, active holds and hardware type under lock. Reject stale assignments, the same device, unavailable stock or another company's device with no partial changes. Close old custody, apply disposition, open new custody for the requester, update counts for each affected item, record linked history and complete the request in one transaction. On any failure roll back everything. Repeated completion must never assign twice.
4. **Emails.** Replace the two differing recipient lists in `email.py` with a shared event builder. Write the notification work in the same transaction as the state change. Deliver only after commit. Use a durable event key per company, request, transition occurrence and normalized recipient. Retry transient failures with a limit and surface unresolved deliveries to administrators. Avoid a duplicate generic assignment email on replacement. Keep normal standalone assignment emails unchanged.
5. **Client and rollout.** Deploy compatible schema and APIs before exposing the new UI. Refresh employee history, assignments, IT queue and inventory after success. Keep form values on conflict and refresh the candidate list. Update the module map and IT handbook. Pilot in a test company using a mail capture service. If disabled, stop new replacement requests while allowing IT to finish open ones.

## Notification rules

| Event | To | Copy | What changes in the message |
| --- | --- | --- | --- |
| Return or replacement submitted | Company IT inbox and assigned IT officer if known | Employee, reporting manager, HR | Identify the issue and request IT review |
| Approved | Employee | Manager, HR, IT handler | Confirm approval and explain physical handover |
| Awaiting stock | Employee | Manager, HR, IT handler | Confirm the current assignment continues and IT will coordinate |
| Return completed | Employee | Manager, HR, IT handler | Confirm receipt and removal from My Assets |
| Replacement completed | Employee | Manager, HR, IT handler | Confirm old and new asset IDs and handover time |
| Rejected | Employee | Manager, HR, IT handler | Give employee-facing reason and next step |

Resolve the reporting manager through the existing manager contact helper and use `company_mailbox` for HR and IT in the request's company. Use the IT inbox when no handler is known. Deduplicate addresses across To and CC. Do not substitute another company's mailbox or the sender address. Deliver to reachable recipients and flag missing contacts separately. A missing address or provider outage must not undo a completed exchange.

Use the company name, employee name and employee ID, reference, request type, status, model and asset ID, date and time with timezone, and processing officer when applicable. Include the employee's issue in the IT review message. Keep internal notes, private attachments and raw file URLs out of mail. Escape user input. Link to the appropriate authenticated page for each recipient, using separate messages when content differs. Manager and HR copies are informational and grant no approval rights.

### Sample messages

Illustrative data only. Use the actual company and recorded event times.

**[RTR-1042] Laptop replacement requested — Priya Shah (E104)**

Dear IT Team,

Priya Shah (E104) has requested a replacement for the Dell Latitude 5420, asset LAP-1024. The reported issue is “Screen flickers during use.” The request was submitted on 15 December 2026 at 10:30 AM IST.

Please review RTR-1042 in IT → Return Requests and coordinate the handover with Priya. The current laptop remains assigned until the exchange is complete.

Regards,  
IT Services

**[RTR-1042] Laptop replacement approved — handover required**

Dear Priya,

IT approved your replacement request for LAP-1024 on 15 December 2026 at 11:00 AM IST. Please coordinate with the IT team to return your current laptop and collect its replacement. Your current assignment remains active until handover.

You can track request RTR-1042 in Dashboard → My Assets.

Regards,  
IT Services

**[RTR-1042] Laptop replacement completed — LAP-2088 assigned**

Dear Priya,

Your laptop exchange was completed on 15 December 2026 at 3:15 PM IST for employee E104. Alex from IT confirmed receipt of the Dell Latitude 5420 (LAP-1024) and assigned the Dell Latitude 5440 (LAP-2088) to you.

Please verify the new laptop in Dashboard → My Assets. If any details are incorrect, contact IT and quote RTR-1042.

Regards,  
IT Services

**[RTR-1043] Asset return completed — LAP-1024 received**

Dear Priya,

Alex from IT confirmed receipt of your Dell Latitude 5420 (LAP-1024) on 15 December 2026 at 3:15 PM IST. The laptop is no longer assigned to you. No further action is required. Please retain request reference RTR-1043 for your records.

Regards,  
IT Services

For a return submission or approval, use the same recorded details and ask for receipt only. For stock delays, state that IT will contact the employee when stock is available. For rejection, state the recorded decision reason, explain that the assignment is unchanged and provide an IT contact. Never promise a delivery date without a recorded appointment.

## Release test matrix

Run these scenarios with captured mail and fresh API reads. Test both employee and IT views after reload. Use a database with production-equivalent locking for concurrency tests.

| Scenario | Expected evidence |
| --- | --- |
| Normal return, each allowed disposition | Exactly one check-in, correct stock bucket, no new assignment, preserved history |
| Laptop replacement, same and different inventory items | Old assignment closed, one new assignment, correct counts and linked histories |
| No stock, later replenishment | Waiting state survives reload, original remains assigned, exchange completes once |
| Rejection of either type | Reason visible, no inventory change, resubmission possible |
| Quantity, partial return, excess quantity, licence, loan | Supported returns succeed, excess and unsupported exchanges fail safely, loans remain separate |
| Short reason, whitespace, missing fields, valid and invalid attachments | Short reason retained, blank rejected, protected file access and type limits enforced |
| Duplicate clicks, simultaneous return and replacement, repeated approval or completion | One active request, one set of transitions and one notification per event per address |
| Two officers select the same laptop | Only one succeeds, the other sees a conflict and a refreshed list |
| Stale owner, unavailable, wrong type, same unit, held, retired or cross-company replacement | No changes or success mail, clear error |
| Forged employee ID, destination, unauthorized IT action, cross-company history and file access | Denied or ignored as appropriate, no data leakage |
| Failure after check-in, assignment, history write or notification enqueue | Entire transaction rolls back, original still assigned, no success mail |
| Every email event for each applicable request type | Verify exact recipients, subject, reference, IDs, timezone, routing, escaped content and absence of private data |
| Missing or shared contacts, provider timeout, retry and restart | Reachable contacts notified, duplicates suppressed, failed delivery visible and retryable |
| Existing pending, approved, rejected and completed rows, older clients | History readable, no retroactive mail, valid old returns finish safely |
| Mobile and desktop, direct navigation, refresh and back | Correct actions, counts, badges and assignment after every transition |

Before release, run the existing IT tenant, pagination, inventory, assignment, lifecycle, loan and mail tests alongside new API, UI and delivery tests. Confirm no real recipients are contacted in automation. Record results separately from this plan.
