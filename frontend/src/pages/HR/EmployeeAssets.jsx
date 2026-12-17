import React, { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle, ArrowLeftRight, ArrowRight, CheckCircle2, ChevronLeft, ChevronRight,
  Download, Laptop, Package, Search, X, History, FileCheck2, RotateCw,
} from 'lucide-react';
import { getAccessToken } from '../../utils/authSession';
import { fetchAndOpenAuthenticatedFile } from '../../utils/openBlobFile';
import { fetchAuthenticatedObjectUrl, toAuthContentUrl } from '../../utils/secureFileUrl';
import './EmployeeAssets.css';

const labels = {
  all: 'All statuses', active: 'Assigned', returned: 'Returned', overdue: 'Overdue', clearance: 'Exit clearance',
};
const dateFmt = new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'Asia/Kolkata' });
const timeFmt = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata' });
const date = value => value && !isNaN(Date.parse(value)) ? dateFmt.format(new Date(value)) : '—';
const stamp = value => value?.includes('T') ? date(value) + ' · ' + timeFmt.format(new Date(value)) : date(value);
const human = text => text?.replaceAll('_', ' ').toLowerCase().replace(/^./, c => c.toUpperCase());

function useLedger(url) {
  const [params, setParams] = useState({ page: 1, status: 'all', search: '' });
  const [state, setState] = useState({ loading: true });
  const change = updates => setParams(prev => ({ ...prev, page: 1, ...updates }));
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    async function load() {
      setState(prev => ({ counts: prev.counts, loading: true }));
      try {
        const res = await fetch(url + '?' + new URLSearchParams(params), {
          signal, headers: { Authorization: 'Bearer ' + getAccessToken(), Accept: 'application/json' },
        });
        const body = await res.json().catch(() => null);
        if (!res.ok || !body?.success) throw new Error(body?.message || 'Could not load asset records. Please retry.');
        if (!signal.aborted) {
          if (!body.items.length && params.page > 1) setParams(prev => ({ ...prev, page: 1 }));
          else setState(body);
        }
      } catch (err) {
        if (!signal.aborted) setState({ error: err.message });
      }
    }
    load();
    return () => controller.abort();
  }, [url, params]);
  return { ...state, params, change, refresh: () => setParams(prev => ({ ...prev })) };
}

function Badge({ row }) {
  const tone = row.overdue ? 'late' : row.status === 'Returned' ? 'done'
    : ['On loan', 'Assigned'].includes(row.status) ? 'good' : 'wait';
  return <span className={'ea-badge ' + tone}>{row.overdue && row.status === 'On loan' ? 'Overdue' : row.status}
    {row.overdue && row.status === 'Return requested' ? ' · Overdue' : ''}</span>;
}

function Ledger({ ledger, loans, onView, sectionRef }) {
  const { items, params, total, per_page: size, change, loading, error, refresh } = ledger;
  const [search, setSearch] = useState('');
  const title = loans ? 'Loaned assets' : 'Assigned assets';
  const start = (params.page - 1) * size;
  const Icon = loans ? ArrowLeftRight : Package;
  const headers = loans ? ['Asset', 'Loan ID', 'Issued', 'Due (IST)', 'Returned', 'Status']
    : ['Asset', 'Tag / serial', 'Qty', 'Issued / updated', 'Returned', 'Status'];
  return <section ref={sectionRef} className="ea-section" aria-label={title}>
    <div className="ea-bar">
      <h3><Icon size={20} />{title}</h3>
      <div className="ea-tools">
        {!loans && <form onSubmit={e => { e.preventDefault(); change({ search: search.trim() }); }}>
          <input aria-label="Search by asset name, tag or serial number" type="search" placeholder="Name, tag or serial"
            value={search} onChange={e => { setSearch(e.target.value); if (!e.target.value) change({ search: '' }); }} />
          <button type="submit" aria-label="Search assigned assets"><Search size={17} /></button>
        </form>}
        <select aria-label={title + ' status'} value={params.status} onChange={e => change({ status: e.target.value })}>
          {(loans ? ['all','active','overdue','returned','clearance'] : ['all','active','returned']).map(s =>
            <option value={s} key={s}>{loans && s === 'active' ? 'On loan' : labels[s]}</option>)}
        </select>
      </div>
    </div>
    {loading ? <p className="ea-empty" role="status">Loading {title.toLowerCase()}…</p>
      : error ? <p className="ea-empty" role="alert">{error} <button onClick={refresh}>Retry</button></p>
      : !items.length ? <p className="ea-empty">{params.search || params.status !== 'all' ? 'No matching records.'
        : loans ? 'No loans issued to this employee.' : 'No assignments recorded for this employee.'}</p>
      : <>
        <table aria-label={title}><thead><tr>{headers.map(h => <th key={h}>{h}</th>)}<th>Details</th></tr></thead>
          <tbody>{items.map(row => {
            const values = loans ? [row.reference, date(row.issue_date), stamp(row.due), date(row.return_date)]
              : [<>{row.asset_tag || row.serial_number || '—'}{row.asset_tag && row.serial_number && row.asset_tag !== row.serial_number && <small>{row.serial_number}</small>}</>,
                row.quantity, date(row.issue_date), date(row.return_date)];
            return <tr key={row.id}>
              <td><strong>{row.name}{row.devices?.length > 1 && ' +' + (row.devices.length - 1)}</strong>
                <small>{loans ? row.devices.map(d => d.unit_code).filter(Boolean).join(', ')
                  : [row.category, row.source].filter(Boolean).join(' · ')}</small></td>
              {values.map((v, i) => <td data-label={headers[i + 1]} key={headers[i + 1]}>{v}</td>)}
              <td data-label="Status"><Badge row={row} /></td>
              <td><button className="ea-view" aria-label={'View ' + row.name + ' ' + (row.reference || '')}
                onClick={() => onView(row)}>View <ChevronRight size={15} /></button></td>
            </tr>;
          })}</tbody>
        </table>
        <div className="ea-pages">
          <span>{start + 1}–{start + items.length} of {total}</span>
          <button aria-label={'Previous ' + title} disabled={!start} onClick={() => change({ page: params.page - 1 })}><ChevronLeft size={16} /></button>
          <span>Page {params.page} of {Math.ceil(total / size)}</span>
          <button aria-label={'Next ' + title} disabled={start + size >= total} onClick={() => change({ page: params.page + 1 })}><ChevronRight size={16} /></button>
        </div>
      </>}
  </section>;
}

function assetImageUrl(path) {
  if (!path) return null;
  const raw = String(path).trim();
  if (!raw) return null;
  if (/^https?:\/\//i.test(raw) || raw.startsWith('data:')) return raw;
  if (raw.startsWith('/api/files/')) return raw;
  const clean = raw.replace(/^\/+/, '').replace(/^static\/uploads\//, '');
  return clean;
}

function SecureAssetThumb({ path, alt }) {
  const [localSrc, setSrc] = useState('');
  const key = assetImageUrl(path);
  const direct = /^https?:\/\//i.test(key) || key?.startsWith('data:');
  const src = direct ? key : localSrc;
  useEffect(() => {
    let revoke = () => {};
    let cancelled = false;
    if (!key || direct) return undefined;
    (async () => {
      const result = await fetchAuthenticatedObjectUrl(key);
      if (cancelled) {
        result.revoke();
        return;
      }
      revoke = result.revoke;
      setSrc(result.objectUrl || '');
    })();
    return () => {
      cancelled = true;
      revoke();
    };
  }, [key, direct]);
  if (!src) return null;
  return (
    <button
      type="button"
      className="e360-asset-card__thumb"
      onClick={async () => {
        try {
          if (direct) {
            window.open(key, '_blank', 'noopener,noreferrer');
            return;
          }
          await fetchAndOpenAuthenticatedFile(toAuthContentUrl(key), {
            fileName: String(path).split('/').pop() || 'asset',
          });
        } catch (e) {
          alert(e.message || 'Unable to open image');
        }
      }}
    >
      <img src={src} alt={alt || 'Asset'} />
    </button>
  );
}

function Details({ row, onClose }) {
  const dialog = useRef(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const el = dialog.current;
    el.showModal();
    return () => el.close();
  }, []);
  const facts = [
    ['Reference', row.reference], ['Source', row.source], ['Category', row.category], ['Asset tag', row.asset_tag],
    ['Serial number', row.serial_number], ['Specifications', row.description], ['Quantity', row.quantity],
    ['Return quantity', row.return_quantity], ['Request', human(row.request_type)],
    ['Issued condition', row.condition_out], ['Return condition', row.condition], ['Replacement', row.replacement],
    ['Due (IST)', row.due && stamp(row.due)], ['Remarks', row.remark],
  ].filter(([,v]) => v);
  const events = row.events?.length ? row.events : [
    { label: row.id.toString().startsWith('stock-') ? 'Allocation updated' : 'Issued', at: row.issue_date },
    { label: 'Return requested', at: row.requested }, { label: 'Approved', at: row.approved },
    { label: 'Returned', at: row.return_date },
  ].filter(e => e.at);
  async function download(kind) {
    setError('');
    try {
      await fetchAndOpenAuthenticatedFile('/api/it/daily-checkout/requests/' + row.id + '/documents/' + kind,
        { fileName: row.reference + '-' + kind + '.pdf', preferDownload: true });
    } catch (err) { setError(err.message); }
  }
  return <dialog ref={dialog} className="ea-drawer" aria-labelledby="ea-name" onCancel={onClose}
    onClick={e => { if (e.target === dialog.current && e.clientX < e.target.getBoundingClientRect().left) onClose(); }}>
    <div className="ea-bar"><h3 id="ea-name">{row.name}</h3><button aria-label="Close details" onClick={onClose}><X size={18} /></button></div>
    <Badge row={row} />
    <dl>{facts.map(([k,v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
    {row.images?.length > 0 && <div className="ea-tools">{row.images.map((path,i) =>
      <SecureAssetThumb key={i} path={path} alt={row.name + ' photo ' + (i + 1)} />)}</div>}
    {row.devices && <><h4>Issued items</h4>
      {row.devices.map((d,i) => <p key={i}>{[d.asset_name,d.brand,d.model,d.unit_code,d.serial,d.remarks].filter(Boolean).join(' · ')}</p>)}
      {row.accessories.map((a,i) => <p key={i}>{a.description} × {a.quantity || 1} {a.comment}</p>)}</>}
    {row.cases?.length > 0 && <><h4>Extensions and incidents</h4>{row.cases.map((c,i) =>
      <p key={i}><b>{human(c.kind)} · {human(c.status)}</b>{c.due && ' · ' + stamp(c.due)}<br />{c.reason}</p>)}</>}
    {row.documents?.length > 0 && <><h4><FileCheck2 size={17} />Acknowledgements</h4>
      <div className="ea-tools">{row.documents.map(kind => {
        const text = kind === 'acceptance' ? 'Handover' : 'Return';
        return row.can_download ? <button key={kind} onClick={() => download(kind)}><Download size={15} />{text}</button>
          : <span key={kind}>{text} recorded</span>;
      })}</div>{error && <p role="alert">{error}</p>}</>}
    {events.length > 0 && <><h4><History size={17} />History (IST)</h4>
      <ol>{events.map((event,i) => <li key={i}>{human(event.label)}<small>{stamp(event.at)}</small></li>)}</ol></>}
  </dialog>;
}

export default function EmployeeAssets({ employee, onExit }) {
  const root = '/api/HumanResource/employee/' + employee.id + '/assets/';
  const assigned = useLedger(root + 'assignments');
  const loans = useLedger(root + 'loans');
  const loanPanel = useRef(null);
  const [detail, setDetail] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const a = assigned.counts, l = loans.counts;
  const stats = [
    [Package, 'Assigned', a?.active, 'mint'], [Laptop, 'On loan', l?.active, 'blue'],
    [AlertTriangle, 'Overdue loans', l?.overdue, 'amber'],
    [CheckCircle2, 'Returned', a && l ? a.returned + l.returned : null, 'violet'],
  ];
  async function exportReport() {
    setBusy(true); setError('');
    try {
      await fetchAndOpenAuthenticatedFile(root + 'export', { preferDownload: true, fileName: 'assets.xlsx' });
    } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }
  return <div className="ea">
    <div className="ea-bar"><h2>Asset overview</h2>
      <div className="ea-tools">
        <button aria-label="Refresh assets" title="Refresh assets" onClick={() => { assigned.refresh(); loans.refresh(); }}><RotateCw size={16} /></button>
        <button className="ea-export" disabled={busy} onClick={exportReport}><Download size={16} />{busy ? 'Exporting…' : 'Export Excel'}</button>
      </div>
    </div>
    {error && <p role="alert">{error}</p>}
    <div className="ea-stats">{stats.map(([Icon,title,n,tone]) => <div key={title}>
      <span className={tone}>{React.createElement(Icon, { size: 21 })}</span><div>{title}<strong>{n ?? '—'}</strong></div>
    </div>)}</div>
    <div className="ea-summary">
      <span>{l?.overdue > 0 && <button className="ea-warning" onClick={() => {
        loans.change({ status: 'overdue' });
        loanPanel.current?.scrollIntoView({ block: 'start' });
      }}>
        <AlertTriangle size={16} />Show overdue ({l.overdue})</button>}
        {a && l && (a.active || l.clearance
          ? [a.active > 0 && (a.active + ' active assignment' + (a.active === 1 ? '' : 's')),
            l.clearance > 0 && (l.clearance + ' loan' + (l.clearance === 1 ? '' : 's') + ' to review for exit')].filter(Boolean).join(' · ')
          : 'No outstanding assignments or loans')}
      </span>
      {onExit && <button onClick={onExit}>Offboarding <ArrowRight size={15} /></button>}
    </div>
    <Ledger ledger={assigned} onView={setDetail} />
    <Ledger ledger={loans} loans sectionRef={loanPanel} onView={setDetail} />
    {detail && <Details row={detail} onClose={() => setDetail(null)} />}
  </div>;
}
