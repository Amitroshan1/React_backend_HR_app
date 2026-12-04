import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeft, FileText, Upload } from 'lucide-react';
import { getAccessToken } from '../../utils/authSession';
import './AdminMailboxes.css';
import './AdminDocumentBranding.css';

const API = '/api/admin/document-branding';
const HEADER_FIELDS = [
  { name: 'company_name', label: 'Company name on documents', max: 120 },
  { name: 'address', label: 'Address (up to three lines)', max: 244, multiline: true },
  { name: 'registration', label: 'Registration or tax ID line', max: 90 },
  { name: 'footer', label: 'Footer text', max: 120 },
];
const SIGNATORY_FIELDS = [
  { name: 'signatory_name', label: 'Signatory name', max: 80 },
  { name: 'signatory_title', label: 'Signatory designation', max: 80 },
];

async function brandingRequest(path, options = {}) {
  const token = getAccessToken();
  const response = await fetch(path, { ...options, headers: token ? { Authorization: `Bearer ${token}` } : {} });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.message || 'Unable to update document branding.');
  }
  return response;
}

export default function AdminDocumentBranding() {
  const [form, setForm] = useState(null);
  const [files, setFiles] = useState({});
  const [removed, setRemoved] = useState({});
  const [previewType, setPreviewType] = useState('payslip');
  const [previewUrl, setPreviewUrl] = useState('');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    brandingRequest(API, { signal: controller.signal })
      .then((response) => response.json())
      .then((data) => setForm(data.branding))
      .catch((err) => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    return () => { if (previewUrl) URL.revokeObjectURL(previewUrl); };
  }, [previewUrl]);

  const change = (name, value) => {
    setForm((current) => ({ ...current, [name]: value }));
    setPreviewUrl('');
    setMessage('');
  };

  const submit = async (action) => {
    if (!form || busy) return;
    setBusy(action);
    setError('');
    setMessage('');
    const body = new FormData();
    body.append('settings', JSON.stringify({ ...form, remove_logo: !!removed.logo, remove_signature: !!removed.signature }));
    for (const [kind, file] of Object.entries(files)) if (file) body.append(kind, file);
    try {
      if (action === 'preview') {
        body.append('kind', previewType);
        const response = await brandingRequest(`${API}/preview`, { method: 'POST', body });
        setPreviewUrl(URL.createObjectURL(await response.blob()));
      } else {
        const response = await brandingRequest(API, { method: 'PUT', body });
        const data = await response.json();
        setForm(data.branding);
        setFiles({});
        setRemoved({});
        setMessage('Branding published for future documents.');
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  };

  const field = ({ name, label, max, multiline }) => {
    const control = { value: form[name], maxLength: max, onChange: (event) => change(name, event.target.value) };
    return (
      <label className="branding-field" key={name}>
        <span>{label}</span>
        {multiline ? <textarea {...control} rows={3} /> : <input {...control} />}
      </label>
    );
  };

  const imageField = (kind, label) => (
    <div className="branding-image-field">
      <label className="branding-field">
        <span>{label}</span>
        <input
          key={`${kind}-${form.version}-${!!removed[kind]}`}
          type="file"
          accept="image/png,image/jpeg"
          onChange={(event) => {
            setFiles((current) => ({ ...current, [kind]: event.target.files?.[0] || null }));
            setPreviewUrl('');
            setMessage('');
          }}
        />
      </label>
      <small>{files[kind]?.name || (form[`has_${kind}`] && !removed[kind] ? 'Published image on file' : 'PNG or JPEG, up to 2 MB')}</small>
      {form[`has_${kind}`] && (
        <label className="branding-remove">
          <input type="checkbox" checked={!!removed[kind]} onChange={(event) => {
            setRemoved((current) => ({ ...current, [kind]: event.target.checked }));
            setFiles((current) => ({ ...current, [kind]: null }));
            setPreviewUrl('');
            setMessage('');
          }} /> Remove published image
        </label>
      )}
    </div>
  );

  return (
    <main className="mbox-page">
      <div className="mbox-shell">
        <Link className="branding-back" to="/admin/mailboxes"><ArrowLeft size={16} /> Company settings</Link>
        <header className="mbox-hero">
          <div>
            <h1>Document branding</h1>
            <p>Customize company-issued PDFs. Published changes apply to future documents.</p>
          </div>
        </header>
        {error && <p role="alert" className="mbox-alert mbox-alert--error">{error}</p>}
        {message && <p role="status" className="mbox-alert mbox-alert--ok">{message}</p>}
        {!form && !error && <p role="status" className="mbox-loading">Loading branding…</p>}
        {form && (
          <div className="branding-layout">
            <form className="mbox-panel branding-settings" onSubmit={(event) => { event.preventDefault(); submit('publish'); }}>
              <fieldset disabled={!!busy}>
                <legend>Letterhead</legend>
                {HEADER_FIELDS.map(field)}
                {imageField('logo', 'Company logo')}
              </fieldset>
              <fieldset disabled={!!busy}>
                <legend>Watermark</legend>
                <label className="branding-field">
                  <span>Watermark type</span>
                  <select value={form.watermark_mode} onChange={(event) => change('watermark_mode', event.target.value)}>
                    <option value="off">Off</option>
                    <option value="text">Text</option>
                    <option value="logo">Company logo</option>
                  </select>
                </label>
                {form.watermark_mode === 'text' && field({ name: 'watermark_text', label: 'Watermark text', max: 48 })}
              </fieldset>
              <fieldset disabled={!!busy}>
                <legend>Payslip signatory</legend>
                {SIGNATORY_FIELDS.map(field)}
                {imageField('signature', 'Authorised signature image')}
              </fieldset>
              <button className="mbox-btn mbox-btn--primary" type="submit" disabled={!!busy}>
                <Upload size={16} /> {busy === 'publish' ? 'Publishing…' : 'Publish branding'}
              </button>
            </form>

            <aside className="mbox-panel branding-preview" aria-label="Document preview">
              <div className="mbox-panel__head"><h2>Preview</h2></div>
              <label className="branding-field">
                <span>Sample document</span>
                <select value={previewType} disabled={!!busy} onChange={(event) => { setPreviewType(event.target.value); setPreviewUrl(''); }}>
                  <option value="payslip">Payslip</option>
                  <option value="acknowledgement">Asset acknowledgement</option>
                </select>
              </label>
              <button type="button" className="mbox-btn" disabled={!!busy} onClick={() => submit('preview')}>
                <FileText size={16} /> {busy === 'preview' ? 'Preparing preview…' : 'Preview PDF'}
              </button>
              {previewUrl && (
                <>
                  <iframe title="Sample PDF with document branding" src={previewUrl} />
                  <a href={previewUrl} download="branding-preview.pdf">Download sample PDF</a>
                </>
              )}
            </aside>
          </div>
        )}
      </div>
    </main>
  );
}
