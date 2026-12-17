import HrModuleHeader from './HrModuleHeader';
import React, { useCallback, useState } from 'react';
import { Download, Upload, FileSpreadsheet } from 'lucide-react';
import './BulkEmployeeImport.css';
import { getAccessToken } from "../../utils/authSession";

const HR_API_BASE = '/api/HumanResource';
const CSV_ONLY_MSG =
  'This file is not a CSV. Upload the employee import template (.csv), not an image or Excel file.';

function isCsvFile(file) {
  const name = (file?.name || '').toLowerCase();
  return name.endsWith('.csv');
}

function friendlyImportError(message) {
  const text = String(message || '');
  if (/codec|decode byte|utf-8|invalid start byte|0x89/i.test(text)) {
    return CSV_ONLY_MSG;
  }
  return text || 'Could not read this file. Upload a CSV.';
}

export const BulkEmployeeImport = ({ onBack }) => {
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const getAuthHeaders = useCallback(() => {
    const token = getAccessToken();
    return token ? { Authorization: `Bearer ${token}` } : {};
  }, []);

  const handleDownloadTemplate = async () => {
    try {
      const res = await fetch(`${HR_API_BASE}/employees/import/template`, { headers: getAuthHeaders() });
      if (!res.ok) throw new Error('Download failed');
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'employee-import-template.csv';
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch {
      alert('Could not download template');
    }
  };

  const handlePreview = async () => {
    if (!file) {
      setError('Select a CSV file first');
      return;
    }
    if (!isCsvFile(file)) {
      setError(CSV_ONLY_MSG);
      return;
    }
    setLoading(true);
    setError('');
    setResult(null);
    const form = new FormData();
    form.append('file', file);
    try {
      const res = await fetch(`${HR_API_BASE}/employees/import/preview`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: form,
      });
      const data = await res.json();
      if (res.ok && data.success) {
        setPreview(data);
      } else {
        setError(friendlyImportError(data.message || 'Preview failed'));
        setPreview(null);
      }
    } catch {
      setError('Network error');
      setPreview(null);
    } finally {
      setLoading(false);
    }
  };

  const handleImport = async () => {
    if (!file) {
      setError('Select a CSV file first');
      return;
    }
    if (!isCsvFile(file)) {
      setError(CSV_ONLY_MSG);
      return;
    }
    if (!window.confirm('Import employees from this CSV? Existing accounts will be skipped.')) return;
    setLoading(true);
    setError('');
    const form = new FormData();
    form.append('file', file);
    try {
      const res = await fetch(`${HR_API_BASE}/employees/import/commit`, {
        method: 'POST',
        headers: getAuthHeaders(),
        body: form,
      });
      const data = await res.json();
      if (res.ok && data.success) {
        setResult(data);
        setPreview(null);
      } else {
        setError(friendlyImportError(data.message || 'Import failed'));
        if (data.preview) setPreview(data.preview);
      }
    } catch {
      setError('Network error');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="bulk-import-page hr-work">
      <HrModuleHeader group="hire" title="Bulk employee import" onBack={onBack}
        description="Use the CSV template to create multiple employee accounts in one upload." />
      <div className="bulk-import-card">
        <h2><FileSpreadsheet size={21} /> Employee CSV</h2>
        <p>Download the template, fill in employee details and preview the file to check for errors.</p>
        <button type="button" className="bulk-import-template-btn" onClick={handleDownloadTemplate}>
          <Download size={16} /> Download CSV template
        </button>

        <div className="bulk-import-upload">
          <label className="bulk-import-file-label">
            <Upload size={18} />
            <span>{file ? file.name : 'Choose CSV file'}</span>
            <small>{file ? "Choose another file" : "CSV files only"}</small>
            <input
              type="file"
              accept=".csv,text/csv"
              onChange={(e) => {
                const next = e.target.files?.[0] || null;
                setPreview(null);
                setResult(null);
                if (next && !isCsvFile(next)) {
                  setFile(null);
                  e.target.value = '';
                  setError(CSV_ONLY_MSG);
                  return;
                }
                setFile(next);
                setError('');
              }}
            />
          </label>
        </div>

        <div className="bulk-import-actions">
          <button type="button" onClick={handlePreview} disabled={loading || !file}>
            {loading ? 'Processing…' : 'Preview & validate'}
          </button>
          <button type="button" className="bulk-import-commit" onClick={handleImport} disabled={loading || !file}>
            Import employees
          </button>
        </div>

        {error ? <p className="bulk-import-error">{error}</p> : null}

        {preview ? (
          <div className="bulk-import-preview">
            <h3>Validation preview</h3>
            <p>
              <strong>{preview.valid_count}</strong> valid of {preview.total_rows} rows
              {preview.error_count > 0 ? ` • ${preview.error_count} with errors` : ''}
            </p>
            {preview.errors?.length > 0 ? (
              <ul className="bulk-import-errors">
                {preview.errors.map((err) => (
                  <li key={`${err.row}-${err.email}`}>
                    Row {err.row} ({err.email || '—'}): {(err.errors || []).join('; ')}
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}

        {result ? (
          <div className="bulk-import-result">
            <h3>Import complete</h3>
            <p><strong>Created:</strong> {result.created} • <strong>Failed:</strong> {result.failed}</p>
            {result.errors?.length > 0 ? (
              <ul className="bulk-import-errors">
                {result.errors.map((err) => (
                  <li key={`${err.row}-${err.email}`}>
                    Row {err.row}: {(err.errors || []).join('; ')}
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
};

export default BulkEmployeeImport;
