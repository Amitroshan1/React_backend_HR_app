import HrModuleHeader from './HrModuleHeader';
import React, { useState, useEffect } from 'react';
import { useRefreshOnNavigate } from '../../hooks/useRefreshOnNavigate';
import './AddNewsFeed.css';
import { formatDate } from '../../utils/dateFormat';
import { fetchAndOpenAuthenticatedFile } from '../../utils/openBlobFile';
import { toAuthContentUrl, isAlreadySignedFileUrl, toPathOnly } from '../../utils/secureFileUrl';
import { getAccessToken } from "../../utils/authSession";
import { fetchWithTimeout } from "../../utils/networkStatus";

const API_BASE = '/api/HumanResource';
const MASTER_OPTIONS_API = '/api/auth/master-options';

const FALLBACK_CIRCLES = ['NHQ', 'Delhi', 'Mumbai', 'Bangalore', 'Hyderabad'];
const FALLBACK_EMP_TYPES = ['Software Developer', 'Human Resource', 'Accounts', 'Admin'];

export const AddNewsFeed = ({ onBack, circleOptions: propCircleOptions, empTypeOptions: propEmpTypeOptions }) => {
  const [circleOptions, setCircleOptions] = useState(() => ['All', ...(propCircleOptions || FALLBACK_CIRCLES)]);
  const [empTypeOptions, setEmpTypeOptions] = useState(() => ['All', 'All Employees', ...(propEmpTypeOptions || FALLBACK_EMP_TYPES)]);
  const [form, setForm] = useState({
    circle: 'All',
    emp_type: 'All Employees',
    title: '',
    content: '',
  });
  const [file, setFile] = useState(null);
  const [fileName, setFileName] = useState('No file chosen');
  const [sendEmail, setSendEmail] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [successMessage, setSuccessMessage] = useState('');

  const [history, setHistory] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState('');

  const handleChange = (e) => {
    const { name, value } = e.target;
    setForm((prev) => ({ ...prev, [name]: value }));
    setError('');
  };

  const handleFileChange = (e) => {
    const f = e.target.files?.[0];
    setFile(f || null);
    setFileName(f ? f.name : 'No file chosen');
    setError('');
  };

  // Authenticated download — do not use bare /static/uploads links
  const openHistoryAttachment = async (item) => {
    if (!item?.file_path && !item?.file_url) return;
    try {
      const raw = item.file_url || item.file_path;
      const url = isAlreadySignedFileUrl(raw) ? toPathOnly(raw) : toAuthContentUrl(raw);
      await fetchAndOpenAuthenticatedFile(url, {
        fileName: String(item.file_path || 'attachment').split('/').pop(),
      });
    } catch (e) {
      alert(e.message || 'Unable to open attachment');
    }
  };

  useEffect(() => {
    if (propCircleOptions?.length) setCircleOptions(['All', ...propCircleOptions]);
    else if (!propCircleOptions) {
      const token = getAccessToken();
      if (token) {
        fetch(MASTER_OPTIONS_API, { headers: { Authorization: `Bearer ${token}` } })
          .then((res) => res.json().catch(() => ({})))
          .then((data) => { if (data.success && data.circles?.length) setCircleOptions(['All', ...data.circles]); });
      }
    }
  }, [propCircleOptions]);
  useEffect(() => {
    if (propEmpTypeOptions?.length) setEmpTypeOptions(['All', 'All Employees', ...propEmpTypeOptions]);
    else if (!propEmpTypeOptions) {
      const token = getAccessToken();
      if (token) {
        fetch(MASTER_OPTIONS_API, { headers: { Authorization: `Bearer ${token}` } })
          .then((res) => res.json().catch(() => ({})))
          .then((data) => { if (data.success && data.departments?.length) setEmpTypeOptions(['All', 'All Employees', ...data.departments]); });
      }
    }
  }, [propEmpTypeOptions]);

  const fetchHistory = async () => {
    let token = getAccessToken();
    if (!token) {
      await new Promise((resolve) => window.setTimeout(resolve, 400));
      token = getAccessToken();
    }
    if (!token) return;

    setHistoryLoading(true);
    setHistoryError('');
    try {
      const res = await fetchWithTimeout(`${API_BASE}/news-feed`, {
        headers: { Authorization: `Bearer ${token}` },
      }, 20000);
      const data = await res.json().catch(() => ({}));
      const items = Array.isArray(data.items)
        ? data.items
        : Array.isArray(data.news_feed)
          ? data.news_feed
          : [];
      if (!res.ok || data.success === false) {
        setHistory(items);
        const raw = String(data.message || '');
        setHistoryError(
          !raw || /internal server error/i.test(raw)
            ? 'Could not load news feed history. Refresh and try again.'
            : raw,
        );
        return;
      }
      setHistory(items);
    } catch {
      setHistory([]);
      setHistoryError('Network error while loading history.');
    } finally {
      setHistoryLoading(false);
    }
  };

  useRefreshOnNavigate(() => {
    fetchHistory();
  });

  const handleDeletePost = async (id) => {
    const token = getAccessToken();
    if (!token) {
      alert('Please log in.');
      return;
    }
    if (!window.confirm('Are you sure you want to delete this news feed post?')) {
      return;
    }
    try {
      const res = await fetch(`${API_BASE}/news-feed/${id}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) {
        alert(data.message || 'Failed to delete post.');
        return;
      }
      setHistory((prev) => prev.filter((p) => p.id !== id));
    } catch {
      alert('Network error while deleting post.');
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setSuccessMessage('');
    if (!form.title?.trim() || !form.content?.trim()) {
      setError('Title and content are required.');
      return;
    }
    const token = getAccessToken();
    if (!token) {
      setError('Please log in to post.');
      return;
    }
    setSubmitting(true);
    try {
      const body = new FormData();
      body.append('title', form.title.trim());
      body.append('content', form.content.trim());
      body.append('circle', form.circle);
      body.append('emp_type', form.emp_type === 'All Employees' ? 'All' : form.emp_type);
      body.append('send_email', sendEmail ? 'true' : 'false');
      if (file) body.append('file', file);

      const res = await fetchWithTimeout(`${API_BASE}/news-feed`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
        body,
      }, 25000);
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.success) {
        setSuccessMessage(data.message || 'News feed posted successfully.');
        setForm({ circle: form.circle, emp_type: form.emp_type, title: '', content: '' });
        setSendEmail(false);
        setFile(null);
        setFileName('No file chosen');
        const fileInput = document.getElementById('news-file');
        if (fileInput) fileInput.value = '';
        await fetchHistory();
      } else {
        const raw = String(data.message || '');
        setError(
          !raw || /internal server error/i.test(raw)
            ? 'Could not post this news feed. Check title and content, then try again.'
            : raw,
        );
      }
    } catch {
      setError('Network error. Please try again.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="newsfeed-page-container hr-work">
      <div className="newsfeed-content">
        <HrModuleHeader group="admin" title="News feed" onBack={onBack}
          description="Choose who receives your announcement and review previous posts." />
        <div className="announcement-card">
          <h2>New announcement</h2>
          <form className="newsfeed-form" onSubmit={handleSubmit}>
            {successMessage && (
              <div className="newsfeed-success" style={{ padding: '12px', marginBottom: '16px', background: '#dcfce7', color: '#166534', borderRadius: '8px' }}>
                {successMessage}
              </div>
            )}
            {error && (
              <div className="newsfeed-error" style={{ padding: '12px', marginBottom: '16px', background: '#fef2f2', color: '#b91c1c', borderRadius: '8px' }}>
                {error}
              </div>
            )}

            <div className="form-item hrm-audience">
              <label htmlFor="post-circle">Circle</label>
              <select id="post-circle" name="circle" value={form.circle} onChange={handleChange}>
                {circleOptions.map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
            </div>

            <div className="form-item hrm-audience">
              <label htmlFor="post-employee">Employee Type</label>
              <select id="post-employee" name="emp_type" value={form.emp_type} onChange={handleChange}>
                {empTypeOptions.map((t) => (
                  <option key={t} value={t}>{t}</option>
                ))}
              </select>
            </div>

            <div className="form-item">
              <label htmlFor="post-title">Title</label>
              <input id="post-title"
                type="text"
                name="title"
                placeholder="Enter title"
                value={form.title}
                onChange={handleChange}
              />
            </div>

            <div className="form-item">
              <label htmlFor="post-content">Content</label>
              <textarea id="post-content"
                name="content"
                placeholder="Enter content"
                rows={5}
                value={form.content}
                onChange={handleChange}
              />
            </div>

            <div className="form-item">
              <label htmlFor="news-file">File (optional)</label>
              <div className="file-input-wrapper">
                <label htmlFor="news-file" className="custom-file-upload">
                  <span className="choose-btn">Choose File</span>
                  <span className="file-name">{fileName}</span>
                </label>
                <input
                  type="file"
                  id="news-file"
                  onChange={handleFileChange}
                />
              </div>
            </div>

            <div className="form-item newsfeed-send-email-row">
              <label className="newsfeed-send-email-label">
                <input
                  type="checkbox"
                  checked={sendEmail}
                  onChange={(e) => setSendEmail(e.target.checked)}
                />
                Send email
              </label>
              <span className="newsfeed-send-email-hint">
                When enabled, employees matching Circle and Employee Type receive this announcement by email.
              </span>
            </div>

            <div className="form-submit">
              <button type="submit" className="btn-post" disabled={submitting}>
                {submitting ? 'Posting…' : 'Post announcement'}
              </button>
            </div>
          </form>

          <div className="newsfeed-history">
            <h3>Previous announcements</h3>

            {historyLoading && <p>Loading history…</p>}
            {historyError && !historyLoading && (
              <p className="newsfeed-error">{historyError}</p>
            )}

            {!historyLoading && !historyError && history.length === 0 && (
              <p>No previous announcements found.</p>
            )}

            {!historyLoading && !historyError && history.length > 0 && (
              <div className="newsfeed-history-table-wrapper">
                <table className="newsfeed-history-table">
                  <thead>
                    <tr>
                      <th>Title</th>
                      <th>Circle</th>
                      <th>Employee Type</th>
                      <th>Date</th>
                      <th>Attachment</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {history.map((item) => (
                      <tr key={item.id}>
                        <td>{item.title}</td>
                        <td>{item.circle || 'All'}</td>
                        <td>{item.emp_type || 'All'}</td>
                        <td>{formatDate(item.created_at, '-')}</td>
                        <td>
                          {(item.file_url || item.file_path) ? (
                            <button
                              type="button"
                              className="newsfeed-view-btn"
                              onClick={() => openHistoryAttachment(item)}
                            >
                              View
                            </button>
                          ) : (
                            '-'
                          )}
                        </td>
                        <td>
                          <button
                            type="button"
                            className="newsfeed-delete-btn"
                            onClick={() => handleDeletePost(item.id)}
                          >
                            Delete
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
