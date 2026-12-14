import React, { useState, useRef, useEffect, useCallback, useMemo } from 'react';
import { Receipt, Calendar, Plus, FileText, Trash2, CheckCircle } from 'lucide-react';
import './Claims.css';
import { useRefreshOnNavigate } from '../../hooks/useRefreshOnNavigate';
import { formatDate } from '../../utils/dateFormat';
import { useUser } from '../../components/layout/UserContext';
import { errorFromApiResponse, getApiErrorMessage } from '../../utils/apiError';
import { notifyApiFailure } from '../../utils/notify';
import { getAccessToken } from "../../utils/authSession";

const API_BASE_URL = "/api/leave";
const REQUIRED_CLAIM_HEADER_FIELDS = [
  'employeeName', 'designation', 'employeeId', 'email', 'projectName', 'country', 'travelFrom', 'travelTo',
];
const INVALID_COUNTRY_VALUES = new Set(['', 'N/A', 'NA', '-']);

const isTravelRangeValid = (from, to) => Boolean(from && to && from <= to);

const isDateInTravelRange = (date, from, to) =>
  Boolean(date && from && to && date >= from && date <= to);

const travelRangeError = (from, to) => {
  if (!from || !to) return 'Please set Travel From and Travel To dates first.';
  if (from > to) return 'Travel From cannot be after Travel To.';
  return null;
};

const buildEmployeeDefaults = (userData) => {
  const user = userData?.user || {};
  const employee = userData?.employee || {};
  const name =
    (user.name || '').trim() ||
    (user.first_name || '').trim() ||
    (user.user_name || '').trim();
  return {
    employeeName: name,
    designation: (user.designation || employee.designation || '').trim(),
    employeeId: (user.emp_id || '').trim(),
    email: (user.email || '').trim(),
  };
};

export const Claims = () => {
  const { userData, loadingUser, refreshUserData } = useUser();
  const [claims, setClaims] = useState([]); // Local list of expense items to be submitted
  const [submittedClaims, setSubmittedClaims] = useState([]); // Claims from backend
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);
  const [successMessage, setSuccessMessage] = useState(null);
  const fileInputRefs = useRef({});
  const claimHeaderRef = useRef(null);
  const [showHeaderValidation, setShowHeaderValidation] = useState(false);
  
  const [claimForm, setClaimForm] = useState({
    employeeName: '',
    designation: '',
    employeeId: '',
    email: '',
    projectName: '',
    country: '',
    travelFrom: '',
    travelTo: '',
    expenseDate: '',
    purpose: '',
    amount: '',
    currency: 'INR',
    attachFile: null,
  });

  const handleInputChange = (e) => {
    const { id, value } = e.target;
    setClaimForm((prev) => {
      const next = { ...prev, [id]: value };
      if (id === 'travelFrom' || id === 'travelTo') {
        const { travelFrom, travelTo, expenseDate } = next;
        if (
          expenseDate &&
          travelFrom &&
          travelTo &&
          !isDateInTravelRange(expenseDate, travelFrom, travelTo)
        ) {
          next.expenseDate = '';
        }
      }
      return next;
    });
  };

  const missingHeaderFields = REQUIRED_CLAIM_HEADER_FIELDS.filter((field) => {
    const value = claimForm[field].trim();
    return field === 'country' ? INVALID_COUNTRY_VALUES.has(value.toUpperCase()) : !value;
  });
  const headerIsInvalid = showHeaderValidation && missingHeaderFields.length > 0;
  const headerFieldInvalid = (field) => headerIsInvalid && missingHeaderFields.includes(field);

  const travelDatesReady = Boolean(claimForm.travelFrom && claimForm.travelTo);
  const travelRangeIsValid = isTravelRangeValid(claimForm.travelFrom, claimForm.travelTo);

  const outOfRangeClaimIds = useMemo(() => {
    if (!travelRangeIsValid) return new Set();
    return new Set(
      claims
        .filter(
          (c) =>
            !isDateInTravelRange(
              c.date,
              claimForm.travelFrom,
              claimForm.travelTo
            )
        )
        .map((c) => c.id)
    );
  }, [claims, claimForm.travelFrom, claimForm.travelTo, travelRangeIsValid]);

  const applyEmployeeDefaults = useCallback(() => {
    const defaults = buildEmployeeDefaults(userData);
    setClaimForm((prev) => ({
      ...prev,
      ...defaults,
    }));
  }, [userData]);

  useEffect(() => {
    if (!loadingUser) {
      applyEmployeeDefaults();
    }
  }, [loadingUser, applyEmployeeDefaults]);

  const clearNewClaimReceipt = () => {
    setClaimForm((prev) => ({ ...prev, attachFile: null }));
    if (fileInputRefs.current.newClaim) {
      fileInputRefs.current.newClaim.value = '';
    }
  };

  const handleClearLineReceipt = (id) => {
    setClaims((prev) =>
      prev.map((c) => (c.id === id ? { ...c, attachFile: null } : c))
    );
  };

  const handleFileChange = (e, index) => {
    const file = e.target.files[0];
    if (index !== undefined) {
      // For existing claims in the list
      const updatedClaims = [...claims];
      updatedClaims[index].attachFile = file;
      setClaims(updatedClaims);
    } else {
      // For new claim form
      setClaimForm((prev) => ({ ...prev, attachFile: file }));
    }
  };

  const fetchClaims = async () => {
    setLoading(true);
    setError(null);
    const token = getAccessToken();
    if (!token) {
      setLoading(false);
      return;
    }

    try {
      const res = await fetch(`${API_BASE_URL}/claim-expense`, {
        headers: { 'Authorization': `Bearer ${token}` }
      });
      
      const text = await res.text();
      let json = {};
      try {
        json = text ? JSON.parse(text) : {};
      } catch (e) {
        throw errorFromApiResponse(res, {});
      }

      if (!res.ok) {
        throw errorFromApiResponse(res, json);
      }

      if (json.success && json.claims) {
        // Flatten claims to show all items
        const allItems = [];
        json.claims.forEach(claim => {
          claim.items.forEach((item, idx) => {
            allItems.push({
              id: `${claim.id}-${idx}`,
              claimId: claim.id,
              sr_no: item.sr_no,
              country: claim.country_state,
              date: item.date,
              purpose: item.purpose,
              amount: item.amount,
              currency: item.currency,
              status: item.status,
              payout: claim.payout_status === 'paid' ? 'Paid' : claim.payout_status === 'hold' ? 'On hold'
                : claim.accounts_verified ? 'Awaiting Finance' : claim.items.every(line => line.status === 'Approved') ? 'Awaiting Accounts' : null,
              file: item.file,
              travelFrom: claim.travel_from_date,
              travelTo: claim.travel_to_date,
            });
          });
        });
        setSubmittedClaims(allItems);
      }
    } catch (err) {
      const msg = getApiErrorMessage(err, "Failed to fetch claims");
      setError(msg);
      notifyApiFailure(err, "Failed to fetch claims");
      console.error('Error fetching claims:', err);
    } finally {
      setLoading(false);
    }
  };

  useRefreshOnNavigate(() => {
    refreshUserData({ force: false });
    fetchClaims();
  });

  const handleAddToClaim = () => {
    const rangeErr = travelRangeError(claimForm.travelFrom, claimForm.travelTo);
    if (rangeErr) {
      alert(rangeErr);
      return;
    }

    if (!claimForm.expenseDate || !claimForm.purpose || !claimForm.amount) {
      alert('Please fill in Date, Purpose, and Amount');
      return;
    }

    const amountValue = parseFloat(claimForm.amount);
    if (!Number.isFinite(amountValue) || amountValue <= 0) {
      alert('Amount must be greater than 0. Negative or zero amounts are not allowed.');
      return;
    }

    if (
      !isDateInTravelRange(
        claimForm.expenseDate,
        claimForm.travelFrom,
        claimForm.travelTo
      )
    ) {
      alert(
        `Expense date must be between ${formatDate(claimForm.travelFrom)} and ${formatDate(claimForm.travelTo)}.`
      );
      return;
    }

    const newClaim = {
      id: Date.now(),
      sr_no: claims.length + 1,
      country: claimForm.country || 'N/A',
      date: claimForm.expenseDate,
      purpose: claimForm.purpose,
      amount: amountValue,
      currency: claimForm.currency,
      attachFile: claimForm.attachFile,
      status: 'pending'
    };

    setClaims([...claims, newClaim]);

    // Reset only expense-specific fields
    setClaimForm(prev => ({
      ...prev,
      expenseDate: '',
      purpose: '',
      amount: '',
      attachFile: null,
    }));
    
    // Reset file input
    if (fileInputRefs.current.newClaim) {
      fileInputRefs.current.newClaim.value = '';
    }
  };

  const handleRemoveClaim = (id) => {
    setClaims(claims.filter(c => c.id !== id).map((c, idx) => ({ ...c, sr_no: idx + 1 })));
  };

  const handleSubmitFinalClaim = async () => {
    // Validation
    if (claims.length === 0) {
      alert("Please add at least one expense item");
      return;
    }

    if (claims.some((c) => !Number.isFinite(Number(c.amount)) || Number(c.amount) <= 0)) {
      alert("Every expense amount must be greater than 0. Remove any zero or negative lines.");
      return;
    }

    if (missingHeaderFields.length > 0) {
      setShowHeaderValidation(true);
      claimHeaderRef.current?.scrollIntoView({ block: 'center' });
      return;
    }
    setShowHeaderValidation(false);

    const rangeErr = travelRangeError(claimForm.travelFrom, claimForm.travelTo);
    if (rangeErr) {
      alert(rangeErr);
      return;
    }

    if (outOfRangeClaimIds.size > 0) {
      alert(
        `${outOfRangeClaimIds.size} expense item(s) fall outside the travel period. Remove or update them before submitting.`
      );
      return;
    }

    setSubmitting(true);
    setError(null);
    setSuccessMessage(null);

    const token = getAccessToken();
    if (!token) {
      alert("Please login again");
      setSubmitting(false);
      return;
    }

    try {
      // Prepare FormData
      const formData = new FormData();
      
      // Header fields
      formData.append('employee_name', claimForm.employeeName);
      formData.append('designation', claimForm.designation);
      formData.append('emp_id', claimForm.employeeId);
      formData.append('email', claimForm.email);
      formData.append('project_name', claimForm.projectName.trim());
      formData.append('country_state', claimForm.country.trim());
      formData.append('travel_from_date', claimForm.travelFrom);
      formData.append('travel_to_date', claimForm.travelTo);

      // Expenses array
      const expenses = claims.map(c => ({
        sr_no: c.sr_no,
        date: c.date,
        purpose: c.purpose,
        amount: c.amount,
        currency: c.currency
      }));
      formData.append('expenses', JSON.stringify(expenses));

      // Files — keyed by row index so sparse rows (e.g. 1, 3, 6) map correctly
      claims.forEach((c, index) => {
        if (c.attachFile) {
          formData.append(`attachments_${index}`, c.attachFile);
        }
      });

      const res = await fetch(`${API_BASE_URL}/claim-expense`, {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${token}`
        },
        body: formData
      });

      const text = await res.text();
      let json = {};
      try {
        json = text ? JSON.parse(text) : {};
      } catch (e) {
        throw errorFromApiResponse(res, {});
      }

      if (!res.ok) {
        throw errorFromApiResponse(res, json);
      }

      if (json.success) {
        setSuccessMessage('Expense claim submitted successfully!');
        resetForm();
        setClaims([]);
        await fetchClaims();
        // Clear file inputs
        Object.values(fileInputRefs.current).forEach(ref => {
          if (ref) ref.value = '';
        });
      }
    } catch (err) {
      const msg = getApiErrorMessage(err, "Failed to submit expense claim");
      setError(msg);
      notifyApiFailure(err, "Failed to submit expense claim");
      console.error('Error submitting claim:', err);
    } finally {
      setSubmitting(false);
    }
  };

  const resetForm = () => {
    const defaults = buildEmployeeDefaults(userData);
    setClaimForm({
      ...defaults,
      projectName: '',
      country: '',
      travelFrom: '',
      travelTo: '',
      expenseDate: '',
      purpose: '',
      amount: '',
      currency: 'INR',
      attachFile: null,
    });
  };


  const totalAmount = claims.reduce((sum, item) => sum + parseFloat(item.amount || 0), 0);


  return (
    <div className="claims-dashboard-container">
      {error && <div className="claims-error">{error}</div>}
      {successMessage && <div className="claims-success">{successMessage}</div>}

      {/* Main Form Card */}
      <div className="claims-card claims-form-card">
        <div className="claims-card-header">
          <h2 className="claims-section-title">Expense Claim Form</h2>
        </div>

        <div className="claims-card-body">
          <div ref={claimHeaderRef}>
            {headerIsInvalid && (
              <div className="claims-error" role="alert">
                Please fill in all employee and travel details.
              </div>
            )}
          </div>
          <div className="claims-form-grid">
            <div className="claims-form-group">
              <label className="claims-label" htmlFor="employeeName">Employee Name</label>
              <input className="claims-input claims-input-disabled" type="text" id="employeeName" aria-invalid={headerFieldInvalid('employeeName')} value={claimForm.employeeName} readOnly disabled placeholder={loadingUser ? 'Loading...' : '—'} />
            </div>
            <div className="claims-form-group">
              <label className="claims-label" htmlFor="designation">Designation</label>
              <input className="claims-input claims-input-disabled" type="text" id="designation" aria-invalid={headerFieldInvalid('designation')} value={claimForm.designation} readOnly disabled placeholder={loadingUser ? 'Loading...' : '—'} />
            </div>
            <div className="claims-form-group">
              <label className="claims-label" htmlFor="employeeId">Employee ID</label>
              <input className="claims-input claims-input-disabled" type="text" id="employeeId" aria-invalid={headerFieldInvalid('employeeId')} value={claimForm.employeeId} readOnly disabled placeholder={loadingUser ? 'Loading...' : '—'} />
            </div>
            <div className="claims-form-group">
              <label className="claims-label" htmlFor="email">Email</label>
              <input className="claims-input claims-input-disabled" type="email" id="email" aria-invalid={headerFieldInvalid('email')} value={claimForm.email} readOnly disabled placeholder={loadingUser ? 'Loading...' : '—'} />
            </div>
          </div>

          <div className="claims-form-grid">
            <div className="claims-form-group">
              <label className="claims-label" htmlFor="projectName">Project Name <span className="claims-required">*</span></label>
              <input className="claims-input" type="text" id="projectName" aria-invalid={headerFieldInvalid('projectName')} value={claimForm.projectName} onChange={handleInputChange} placeholder="Enter project" required />
            </div>
            <div className="claims-form-group">
              <label className="claims-label" htmlFor="country">Country/State <span className="claims-required">*</span></label>
              <input className="claims-input" type="text" id="country" aria-invalid={headerFieldInvalid('country')} value={claimForm.country} onChange={handleInputChange} placeholder="Enter location" required />
            </div>
            <div className="claims-form-group">
              <label className="claims-label" htmlFor="travelFrom">Travel From <span className="claims-required">*</span></label>
              <input
                className="claims-input"
                type="date"
                id="travelFrom"
                required
                aria-invalid={headerFieldInvalid('travelFrom')}
                value={claimForm.travelFrom}
                max={claimForm.travelTo || undefined}
                onChange={handleInputChange}
              />
            </div>
            <div className="claims-form-group">
              <label className="claims-label" htmlFor="travelTo">Travel To <span className="claims-required">*</span></label>
              <input
                className="claims-input"
                type="date"
                id="travelTo"
                required
                aria-invalid={headerFieldInvalid('travelTo')}
                value={claimForm.travelTo}
                min={claimForm.travelFrom || undefined}
                onChange={handleInputChange}
              />
            </div>
          </div>

          <hr className="claims-divider" />

          <h4 className="claims-subtitle">Expense Details</h4>
          <div className="claims-expense-grid">
            <div className="claims-form-group claims-col-sr">
              <label className="claims-label">Sr. No.</label>
              <input className="claims-input claims-input-disabled" type="text" value={claims.length + 1} disabled readOnly />
            </div>
            <div className="claims-form-group claims-col-date">
              <label className="claims-label">Date</label>
              <input
                className="claims-input"
                type="date"
                id="expenseDate"
                value={claimForm.expenseDate}
                min={travelRangeIsValid ? claimForm.travelFrom : undefined}
                max={travelRangeIsValid ? claimForm.travelTo : undefined}
                disabled={!travelRangeIsValid}
                onChange={handleInputChange}
              />
              {!travelDatesReady && (
                <span className="claims-field-hint">Set travel dates first</span>
              )}
              {travelDatesReady && !travelRangeIsValid && (
                <span className="claims-field-hint claims-field-hint--error">
                  Travel From must be on or before Travel To
                </span>
              )}
              {travelRangeIsValid && (
                <span className="claims-field-hint">
                  Between {formatDate(claimForm.travelFrom)} and {formatDate(claimForm.travelTo)}
                </span>
              )}
            </div>
            <div className="claims-form-group claims-col-purpose">
              <label className="claims-label">Purpose/Description</label>
              <input className="claims-input" type="text" id="purpose" value={claimForm.purpose} onChange={handleInputChange} placeholder="Enter purpose" />
            </div>
            <div className="claims-form-group claims-col-amount">
              <label className="claims-label">Amount</label>
              <input className="claims-input" type="number" id="amount" min="0.01" step="0.01" value={claimForm.amount} onChange={handleInputChange} placeholder="0.00" />
            </div>
            <div className="claims-form-group claims-col-currency">
              <label className="claims-label">Currency</label>
              <select className="claims-input" id="currency" value={claimForm.currency} onChange={handleInputChange}>
                <option value="INR">INR</option>
                <option value="USD">USD</option>
                <option value="EUR">EUR</option>
                <option value="GBP">GBP</option>
              </select>
            </div>
          </div>

          <div className="claims-action-footer">
            <div className="claims-form-group">
              <label className="claims-label" htmlFor="attachFile">Attach Supporting Receipt</label>
              <div className="claims-file-row">
                <div className="claims-file-wrap">
                  <input
                    type="file"
                    id="attachFile"
                    onChange={handleFileChange}
                    ref={el => fileInputRefs.current.newClaim = el}
                    className="claims-file-input"
                  />
                  <span className="claims-file-label">
                    {claimForm.attachFile ? claimForm.attachFile.name : 'Choose file...'}
                  </span>
                </div>
                {claimForm.attachFile ? (
                  <button
                    type="button"
                    className="claims-btn-clear-file"
                    onClick={clearNewClaimReceipt}
                  >
                    Remove file
                  </button>
                ) : null}
              </div>
            </div>
            <button type="button" className="claims-btn-add" onClick={handleAddToClaim}>
              <Plus size={18} /> Add to List
            </button>
          </div>
        </div>
      </div>

      {claims.length > 0 && (
        <div className="claims-card claims-list-card">
          <div className="claims-card-header">
            <h2 className="claims-section-title">Current Claim Items ({claims.length})</h2>
          </div>
          <div className="claims-table-wrap">
            <table className="claims-table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Date</th>
                  <th>Purpose</th>
                  <th>Amount</th>
                  <th>Currency</th>
                  <th>File</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {claims.map((claim, index) => (
                  <tr
                    key={claim.id}
                    className={outOfRangeClaimIds.has(claim.id) ? 'claims-row-invalid' : undefined}
                  >
                    <td data-label="#">{claim.sr_no}</td>
                    <td data-label="Date">{formatDate(claim.date)}</td>
                    <td data-label="Purpose">{claim.purpose}</td>
                    <td data-label="Amount"><strong>{claim.amount}</strong></td>
                    <td data-label="Currency">{claim.currency}</td>
                    <td data-label="File">
                      {claim.attachFile ? (
                        <span className="claims-file-cell">
                          {claim.attachFile.name}
                          <button
                            type="button"
                            className="claims-btn-clear-file"
                            onClick={() => handleClearLineReceipt(claim.id)}
                          >
                            Remove
                          </button>
                        </span>
                      ) : (
                        '-'
                      )}
                    </td>
                    <td className="claims-action-cell" data-label="Action">
                      <button type="button" className="claims-btn-remove" onClick={() => handleRemoveClaim(claim.id)}>
                        <Trash2 size={14} />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <div className="claims-card claims-history-card">
        <div className="claims-card-header">
          <h2 className="claims-section-title">Submitted Claims History</h2>
        </div>
        {loading ? (
          <div className="claims-loading">Loading claims...</div>
        ) : (
          <div className="claims-table-wrap">
            <table className="claims-table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Country</th>
                  <th>Date</th>
                  <th>Purpose</th>
                  <th>Amount</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {submittedClaims.length === 0 ? (
                  <tr>
                    <td colSpan="6" className="claims-empty">No claims submitted yet.</td>
                  </tr>
                ) : (
                  submittedClaims.map((claim) => (
                    <tr key={claim.id}>
                      <td data-label="#">{claim.sr_no}</td>
                      <td data-label="Country">{claim.country}</td>
                      <td data-label="Date">{formatDate(claim.date)}</td>
                      <td data-label="Purpose">{claim.purpose}</td>
                      <td data-label="Amount"><strong>{claim.amount} {claim.currency}</strong></td>
                      <td data-label="Status">
                        <span className={`claims-status-badge claims-status-${(claim.status || 'pending').toLowerCase()}`}>
                          {(claim.status || 'Pending').toUpperCase()}
                        </span>
                        {claim.payout && <div>{claim.payout}</div>}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {claims.length > 0 && (
        <div className="claims-summary-section">
          <div className="claims-total-box">
            <span className="claims-total-label">Total Claim Amount</span>
            <span className="claims-total-value">
              {totalAmount.toLocaleString('en-IN', { minimumFractionDigits: 2 })} {claimForm.currency}
            </span>
          </div>
          <button
            type="button"
            className="claims-btn-final"
            onClick={handleSubmitFinalClaim}
            disabled={submitting}
          >
            {submitting ? 'Submitting...' : 'Submit Final Claim Report'}
          </button>
        </div>
      )}
    </div>
  );
}