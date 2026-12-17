import { createElement, useEffect, useRef, useState } from 'react';
import {
  ArrowRight, CalendarDays, ChevronLeft, ChevronRight, Clock, Download,
  LogOut, Mail, Search, ShieldCheck, FileText,
} from 'lucide-react';
import { useUser } from '../../components/layout/UserContext';
import Celebrations from './Celebrations';
import team from '../../assets/hr-team.png';
import { HrMintNav } from './HrMintNav';
import './HrDashboard.css';

function Avatar({ name }) {
  const words = (name || '?').trim().split(/\s+/);
  return <span className="hm-avatar" aria-hidden="true">{words[0][0]}{words.length > 1 && words.at(-1)[0]}</span>;
}

function Bone({ className = '' }) {
  return <span className={`hm-bone ${className}`.trim()} aria-hidden="true" />;
}

function DirectoryRowsSkeleton() {
  return (
    <div className="hm-skel-rows" aria-hidden="true">
      {[0, 1, 2, 3].map((key) => (
        <div key={key} className="hm-person hm-person--skel">
          <div>
            <Bone className="hm-bone--avatar" />
            <div>
              <Bone className="hm-bone--name" />
              <Bone className="hm-bone--meta" />
            </div>
          </div>
          <Bone className="hm-bone--cell" />
          <Bone className="hm-bone--cell" />
          <Bone className="hm-bone--actions" />
        </div>
      ))}
    </div>
  );
}

function GatheringWorkforce() {
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setVisible(true), 800);
    return () => clearTimeout(timer);
  }, []);
  return visible ? <div className="hm-wait" role="status">
    <small>Gathering today’s workforce…</small>
    <div className="hm-wait-bar" aria-hidden="true"><span /></div>
  </div> : null;
}

function Greeting({ celebrations, waiting, refresh }) {
  const user = useUser()?.userData?.user;
  const first = (user?.name || user?.first_name || user?.user_name || '').trim().split(/\s+/)[0];
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const day = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Kolkata' });
    const check = () => {
      const next = new Date();
      if (day.format(next) !== day.format(now)) refresh();
      if (next.getTime() - now.getTime() >= 60000 || day.format(next) !== day.format(now)) setNow(next);
    };
    const timer = setInterval(check, 60000);
    window.addEventListener('focus', check);
    return () => { clearInterval(timer); window.removeEventListener('focus', check); };
  }, [now, refresh]);
  const timeZone = 'Asia/Kolkata';
  const hour = Number(now.toLocaleTimeString('en-GB', { timeZone, hour: '2-digit', hourCycle: 'h23' }));
  return <section className="hm-hero" aria-busy={Boolean(waiting)}>
    <div>
      <h2>Good {hour < 12 ? 'morning' : hour < 17 ? 'afternoon' : 'evening'}{first && ', ' + first}</h2>
      <span><CalendarDays size={17}/>{now.toLocaleDateString('en-GB', { timeZone, dateStyle: 'full' })}</span>
      {waiting && <GatheringWorkforce />}
    </div>
    <img src={team} alt="" />
    {!waiting && <Celebrations key={celebrations?.date} summary={celebrations} />}
  </section>;
}

function Directory({ api, getAuthHeaders, options, masterLoading, circle, type, term, page,
  update, openEmployee, month, setMonth, download, downloadClient, downloading }) {
  const [result, setResult] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const [exporting, setExporting] = useState(false);
  const params = new URLSearchParams({ circle, emp_type: type, q: term, page }).toString();
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      setResult(null);
      try {
        const response = await fetch(api + '/employee-directory?' + params, {
          headers: getAuthHeaders(), signal: controller.signal,
        });
        if (response.status === 404) {
          if (!controller.signal.aborted) setResult({
            params, error: 'The employee directory endpoint is missing. Ask your administrator to update and restart the backend.',
          });
          return;
        }
        const data = await response.json();
        if (!response.ok || !data.success) throw new Error();
        if (!controller.signal.aborted) setResult({ ...data, params });
      } catch {
        if (!controller.signal.aborted) setResult({ error: 'Couldn’t load employees.', params });
      }
    }
    const timer = setTimeout(load, 200);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [api, params, attempt, getAuthHeaders]);

  const ready = result?.params === params;
  const total = result?.count || 0;
  const last = Math.max(1, Math.ceil(total / 4));
  const pages = [...new Set([1, page - 1, page, page + 1, last])].filter(n => n > 0 && n <= last);
  const canExport = Boolean(circle && type);
  const blocked = downloading || !month;
  function changeGroup(nextCircle, nextType) {
    setExporting(false);
    update(nextCircle, nextType, term, 1);
  }
  return <section className="hm-panel hm-directory" aria-label="Employee directory">
    <div className="hm-row"><h2>Employee directory</h2>
      {canExport && <button aria-expanded={exporting} onClick={() => setExporting(!exporting)}>
        <Download size={16}/>Export attendance
      </button>}
    </div>
    <form onSubmit={e => { e.preventDefault(); update(circle, type, term, 1); setAttempt(n => n + 1); }}>
      <label><Search size={16}/><input id="hr-directory-search" type="search" placeholder="Name or ID" aria-label="Employee name or ID"
        value={term} onChange={e => update(circle, type, e.target.value, 1)}/></label>
      <select aria-label="Circle" disabled={masterLoading} value={circle} onChange={e => changeGroup(e.target.value, type)}>
        <option value="">All circles</option>
        {options.circles.map(item => <option key={item}>{item}</option>)}
      </select>
      <select aria-label="Department" disabled={masterLoading} value={type} onChange={e => changeGroup(circle, e.target.value)}>
        <option value="">All departments</option>
        {options.departments.map(item => <option key={item}>{item}</option>)}
      </select>
      <button className="hm-primary">Search</button>
    </form>
    {canExport && exporting && <div className="hm-export">
      <small>Export all employees in <strong>{type}</strong> at <strong>{circle}</strong>, regardless of name search or page.</small>
      <input aria-label="Attendance month" type="month" value={month} onChange={e => setMonth(e.target.value)}/>
      <button disabled={blocked} onClick={download}>{downloading ? 'Downloading…' : 'Download attendance'}</button>
      {downloadClient && <button disabled={blocked} onClick={downloadClient}>For client</button>}
    </div>}
    <div className="hm-table" aria-live="polite" aria-busy={!ready}>
      <div className="hm-head"><b>Employee</b><b>Circle</b><b>Department</b></div>
      {!ready ? <DirectoryRowsSkeleton /> : result.error ?
        <p>{result.error} <button onClick={() => setAttempt(n => n + 1)}>Retry</button></p> :
        !result.employees.length ? <p>No employees found on this page.</p> :
        result.employees.map(emp => <div key={emp.id} className="hm-person">
          <div><Avatar name={emp.name}/><div><b>{emp.name || emp.email}</b><small>{emp.emp_id || emp.email}</small></div></div>
          <span>{emp.circle || '—'}</span><span>{emp.type || '—'}</span>
          <div>
            <button aria-label={'View ' + emp.name} onClick={() => openEmployee('Employee 360', emp)}>View <ArrowRight size={15}/></button>
            <button title="Punch In/Out" aria-label={'Punch In/Out for ' + emp.name} onClick={() => openEmployee('Punch In/Out', emp)}><Clock size={16}/></button>
          </div>
        </div>)}
    </div>
    {ready && !result.error && <div className="hm-row hm-pages">
      <span>{result.employees.length ? (page - 1) * 4 + 1 + '–' + Math.min(page * 4, total) : 0} of {total}</span>
      <div><button disabled={page === 1} aria-label="Previous page" onClick={() => update(circle,type,term,page-1)}><ChevronLeft size={16}/></button>
        {pages.map((n,i) => <span key={n}>{n - pages[i-1] > 1 && '… '}
          <button aria-current={n === page ? 'page' : undefined} onClick={() => update(circle,type,term,n)}>{n}</button></span>)}
        <button disabled={page >= last} aria-label="Next page" onClick={() => update(circle,type,term,page+1)}><ChevronRight size={16}/></button>
      </div>
    </div>}
  </section>;
}

export default function HrDashboard({ counts, stats, loading, error, retry, celebrations, pinned, recent,
  openModule, openView, directory }) {

  const top = useRef(null);
  const focusSearch = () => {
    const search = document.getElementById("hr-directory-search");
    search.focus({ preventScroll: true });
    search.scrollIntoView({ block: 'center' });
  };
  const inbox = () => openView('hr_inbox');
  const tasks = [
    ['Probation Reviews', 'Awaiting HR review', counts.inbox_probation, ShieldCheck, 'blue'],
    ['Employee Letters', 'Pending requests', counts.pending_employee_letter_count, FileText, 'purple'],
    ['Offboarding Dashboard', 'Needs HR action', counts.separations_attention, LogOut, 'red'],
  ];
  return <div className="hr-mint" ref={top}>
    <HrMintNav
      current="overview"
      counts={counts}
      error={error}
      pinned={pinned}
      recent={recent}
      onOverview={() => top.current?.scrollIntoView()}
      onInbox={inbox}
      onAttendance={() => openModule('Biometric Attendance')}
      onModules={() => openView('updates')}
      onOpenModule={openModule}
    />
    <Greeting refresh={retry} celebrations={error ? null : celebrations} waiting={loading && !error}/>
    {error && <div role="alert">{error} <button onClick={retry}>Retry</button></div>}
    <section className="hm-panel hm-stats" aria-label="Workforce overview">
      {stats.map(({ title, value, subtitle, icon: Icon, color, destination }) => {
        const action = destination ? () => openView(destination) : title === 'Employees' ? focusSearch : undefined;
        const Tag = action ? 'button' : 'div';
        return <Tag key={title} onClick={action}>
          <span className={'hm-icon hm-' + color}>{createElement(Icon)}</span>
          <div>{title}<strong>{error || loading ? '—' : value}</strong><small>{subtitle}</small></div>
        </Tag>;
      })}
    </section>
    <div className="hm-grid">
      <Directory {...directory}/>
      <section className="hm-panel hm-tasks">
        <h2>Needs attention</h2>
        {tasks.map(([title, subtitle, count, Icon, color]) => <button key={title} onClick={() => openModule(title)}>
          <span className={'hm-icon hm-' + color}>{createElement(Icon)}</span>
          <span>{title.replace(' Dashboard', '')}<small>{subtitle}</small></span>
          <b>{error || loading ? '—' : (count ?? 0)}</b><ArrowRight size={17}/>
        </button>)}
        <button className="hm-primary" onClick={inbox}><Mail size={19}/>Open HR inbox<ArrowRight size={17}/></button>
      </section>
    </div>
  </div>;
}
