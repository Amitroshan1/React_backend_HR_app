import HrModuleHeader from './HrModuleHeader';
import React, { useEffect, useState } from 'react';
import {
  CalendarDays, ChevronLeft, ChevronRight, Download, Fingerprint, RefreshCw,
  ScanLine, Settings2, Search, Radio, Plus,
} from 'lucide-react';
import { formatDate } from '../../utils/dateFormat';
import { AttendanceBadge, BioDrawer, BiometricAttendanceDetail } from './BiometricAttendanceDetail';
import { deviceDisplayName, formatDeviceClock, pickPrimaryDevice } from './deviceStatusDisplay';
import { api, biometricRequest, defaults, headers, reportParams, scanTime, today } from './biometricReport';
import './BiometricAttendance.css';

function DeviceInfo({ device }) {
  const status = !device.is_active && device.is_active != null ? 'Inactive' : device.online ? 'Online' : 'Offline';
  const timestamp = value => value ? new Date(value).toLocaleDateString('en-GB', {
    day: 'numeric', month: 'short', year: 'numeric',
  }) + ' · ' + formatDeviceClock(value) : 'Never';
  return <div className="bio-device" data-testid="bio-device-status">
    <div className="bio-machine">
      <span className="bio-icon"><Radio size={21} /></span>
      <div><strong>{device.name || 'Biometric device'}</strong><small>{device.serial_number}</small></div>
      <span className={'bio-pill ' + status.toLowerCase()}>{status}</span>
    </div>
    <div><small>Last communication</small>{timestamp(device.last_seen_at)}</div>
    <div><small>Last attendance received</small>{timestamp(device.last_data_push_at)}</div>
  </div>;
}

function DeviceManager({ devices, canMove, onClose, onSaved }) {
  const [moving, setMoving] = useState(null);
  const [value, setValue] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  function select(device) {
    setMoving(device);
    setValue('');
    setError('');
  }
  async function save(e) {
    e.preventDefault();
    if (busy || !value.trim()) return;
    if (moving && !window.confirm('Move ' + deviceDisplayName(moving) + ' to company ' + value + '?')) return;
    setBusy(true);
    setError('');
    try {
      const result = await biometricRequest(moving ? '/devices/' + moving.id : '/devices/claim', {
        method: moving ? 'PATCH' : 'POST',
        body: JSON.stringify(moving ? { tenant_id: Number(value) } : { serial_number: value.trim() }),
      });
      onSaved(result.device.serial_number + (moving ? ' moved to company ' + value + '.' : ' linked to this company.'));
    } catch (err) {
      setBusy(false);
      setError(err.message);
    }
  }
  return <BioDrawer title="Manage devices" busy={busy} onClose={onClose}>
    <form className="bio-identity" onSubmit={save}>
      <h3>{moving ? 'Move device' : 'Link a device'}</h3>
      <p>{moving ? deviceDisplayName(moving) : 'Enter the serial number of an unassigned device to link it to this company.'}</p>
      <label>{moving ? 'Destination company ID' : 'Device serial number'}
        <input required disabled={busy} value={value} type={moving ? 'number' : 'text'} min={moving ? 1 : undefined}
          placeholder={moving ? 'Company ID' : 'Enter serial number'} onChange={e => setValue(e.target.value)} />
      </label>
      {error && <p role="alert">{error}</p>}
      <div className="bio-actions">
        {moving && <button type="button" disabled={busy} onClick={() => select(null)}>Cancel</button>}
        <button className="bio-primary" type="submit" disabled={busy || !value.trim() || (moving && Number(value) === moving.tenant_id)}>
          {busy ? 'Saving…' : moving ? 'Move device' : <><Plus size={16} />Link device</>}
        </button>
      </div>
    </form>
    <h3>Company devices ({devices.length})</h3>
    {!devices.length && <p>No devices linked yet.</p>}
    {devices.map(device => <div className="bio-device-card" key={device.id}>
      <DeviceInfo device={device} />
      {canMove && <button disabled={busy} onClick={e => {
        select(device);
        e.currentTarget.closest('dialog').scrollTop = 0;
      }}>Move to another company</button>}
    </div>)}
  </BioDrawer>;
}

function Report({ data, open, changePage }) {
  return <>
    <div className="bio-table-wrap">
      <table aria-label="Daily biometric attendance">
        <thead><tr>{['Employee / ID', 'Date', 'First scan', 'Last scan', 'Punch out', 'Scans', 'Attendance', 'Details']
          .map(label => <th key={label}>{label}</th>)}</tr></thead>
        <tbody>{data.rows.map(row => (
          <tr key={[row.admin_id, row.device_user_id, row.date].join('-')} onClick={() => open(row)}>
            <td><strong>{row.employee_name || 'Unmapped'}</strong>
              <small>{row.emp_id || 'PIN ' + row.device_user_id}</small></td>
            <td data-label="Date">{formatDate(row.date)}</td>
            <td data-label="First scan">{scanTime(row.first_scan)}</td>
            <td data-label="Last scan">{scanTime(row.last_scan)}</td>
            <td data-label="Punch out">{scanTime(row.punch_out)}</td>
            <td data-label="Scans">{row.scan_count}</td>
            <td data-label="Attendance"><AttendanceBadge row={row} /></td>
            <td><button className="bio-link" aria-label={'View scans for ' + (row.employee_name || row.device_user_id) + ' on ' + row.date}>
              View <ChevronRight size={15} /></button></td>
          </tr>
        ))}</tbody>
      </table>
    </div>
    {data.total_pages > 1 && <div className="bio-pages">
      <span>{(data.page - 1) * data.per_page + 1}–{Math.min(data.total, data.page * data.per_page)} of {data.total}</span>
      <button aria-label="Previous page" disabled={data.page <= 1} onClick={() => changePage(data.page - 1)}><ChevronLeft size={16} /></button>
      Page {data.page} of {data.total_pages}
      <button aria-label="Next page" disabled={data.page >= data.total_pages} onClick={() => changePage(data.page + 1)}><ChevronRight size={16} /></button>
    </div>}
  </>;
}

export function BiometricAttendance({ onBack }) {
  const [filters, setFilters] = useState(defaults);
  const [page, setPage] = useState(1);
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState(null);
  const [devices, setDevices] = useState(null);
  const [detail, setDetail] = useState(null);
  const [managing, setManaging] = useState(false);
  const [message, setMessage] = useState('');
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState('');
  const params = reportParams(filters).toString();
  const path = '/summary?' + params + '&page=' + page + '&per_page=25';
  const valid = !!filters[filters.mode];
  const data = result?.path === path && result.attempt === attempt ? result : null;
  const primary = pickPrimaryDevice(devices?.devices);
  const loading = valid && !data;
  const reset = () => update(defaults());

  useEffect(() => {
    if (!valid) return;
    const controller = new AbortController();
    const { signal } = controller;
    const timer = setTimeout(async () => {
      try {
        const response = await biometricRequest(path, { signal });
        if (signal.aborted) return;
        if (page > Math.max(1, response.total_pages)) setPage(Math.max(1, response.total_pages));
        else setResult({ ...response, path, attempt });
      } catch (err) {
        if (!signal.aborted) setResult({ error: err.message, path, attempt });
      }
    }, filters.emp_id ? 300 : 0);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [path, attempt, filters.emp_id, valid, page]);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    biometricRequest('/devices', { signal })
      .then(response => { if (!signal.aborted) setDevices(response); })
      .catch(err => { if (!signal.aborted) setDevices({ error: err.message }); });
    return () => controller.abort();
  }, [attempt]);

  function update(values) {
    setFilters(prev => ({ ...prev, ...values }));
    setPage(1);
    setExportError('');
  }

  function refresh() {
    setAttempt(n => n + 1);
    setMessage('');
    setExportError('');
  }

  async function download() {
    setExporting(true);
    setExportError('');
    try {
      const res = await fetch(api + '/export?' + params, { headers: headers() });
      if (!res.ok || /html|json/i.test(res.headers.get('content-type') || '')) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.message || 'Could not export attendance. Please retry.');
      }
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement('a');
      a.href = url;
      a.download = 'Biometric_Attendance_' + filters[filters.mode] + '.xlsx';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      setExportError(err.message);
    } finally {
      setExporting(false);
    }
  }

  return <div className="bio-att-page hr-work">
    <HrModuleHeader group="leave" title="Biometric attendance" onBack={onBack}>
      <div className="bio-actions">
        <button disabled={loading} onClick={refresh}><RefreshCw size={16} />Refresh</button>
        <button className="bio-primary" onClick={download} disabled={exporting || !data?.total}
          title="Download all matching records"><Download size={16} />{exporting ? 'Exporting…' : 'Export Excel'}</button>
      </div>
    </HrModuleHeader>
    <section className="bio-panel bio-device-panel" aria-label="Biometric devices">
      {devices?.error ? <p role="alert">Device status unavailable. <button onClick={refresh}>Retry</button></p>
        : primary ? <DeviceInfo device={primary} />
        : <div className="bio-actions"><Radio size={20} />{devices ? 'No devices linked' : 'Checking devices…'}</div>}
      {devices?.devices && <button onClick={() => setManaging(true)}><Settings2 size={16} />
        {primary ? 'Manage devices' + (devices.devices.length > 1 ? ' (' + devices.devices.length + ')' : '') : 'Link device'}</button>}
    </section>
    {message && <div className="bio-message" role="status">{message}</div>}
    {exportError && <div className="bio-message" role="alert">{exportError}</div>}
    <section className="bio-panel bio-records" aria-label="Attendance records">
      <div className="bio-line">
        <h3><Fingerprint size={21} />Daily records {data?.total != null && <span>{data.total}</span>}</h3>
        <div className="bio-actions">
          <button className="bio-link" onClick={() => update({ mode: 'date', date: today(), month: today().slice(0,7) })}>
            <CalendarDays size={16} />Today</button>
          <button className="bio-link" onClick={reset}>Reset filters</button>
        </div>
      </div>
      <div className="bio-filters">
        <div className="bio-switch" role="group" aria-label="Report period">
          {['month', 'date'].map(key => <button key={key} aria-pressed={filters.mode === key}
            onClick={() => update({ mode: key })}>{key === 'month' ? 'Month' : 'Day'}</button>)}
        </div>
        {filters.mode === 'month' ? <label>Month
          <input type="month" value={filters.month} onChange={e => {
            const month = e.target.value;
            update({ month, date: month ? (month === today().slice(0,7) ? today() : month + '-01') : '' });
          }} /></label>
          : <label>Date<input type="date" value={filters.date} onChange={e => {
            const date = e.target.value;
            update({ date, month: date.slice(0,7) || today().slice(0,7) });
          }} /></label>}
        <label>Employee ID or device PIN
          <span className="bio-search"><Search size={17} />
            <input type="search" value={filters.emp_id} placeholder="Enter ID or PIN" onChange={e => update({ emp_id: e.target.value })} />
          </span>
        </label>
      </div>
      {!valid ? <p role="status">Select a {filters.mode} to load attendance.</p>
        : loading ? <div className="bio-empty" role="status"><ScanLine size={26} />Loading attendance…</div>
        : data.error ? <div className="bio-message" role="alert">{data.error}<button onClick={refresh}>Retry</button></div>
        : !data.rows.length ? <div className="bio-empty" role="status">
          <span className="bio-icon"><ScanLine size={24} /></span>
          <strong>No scans found</strong>
          <p>{filters.emp_id.trim() ? 'Check the employee ID or device PIN, or select another period.'
            : 'No biometric scans were recorded for this ' + filters.mode + '.'}</p>
        </div>
        : <Report data={data} open={setDetail} changePage={n => {
          setPage(n);
          document.querySelector('.bio-records')?.scrollIntoView({ block: 'start' });
        }} />}
    </section>
    {detail && <BiometricAttendanceDetail row={detail} onClose={() => setDetail(null)} />}
    {managing && <DeviceManager devices={devices.devices} canMove={devices.can_reassign}
      onClose={() => setManaging(false)} onSaved={text => { setManaging(false); refresh(); setMessage(text); }} />}
  </div>;
}
