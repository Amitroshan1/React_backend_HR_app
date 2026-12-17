import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ArrowRight, Cake, ChevronLeft, ChevronRight, Mail, Search, Sparkles, X } from 'lucide-react';
import { getAccessToken } from '../../utils/authSession';
import CelebrationComposer, { CardPreview } from './CelebrationComposer';
import { tenure } from './celebrationDraft';
import './Celebrations.css';

const api = '/api/HumanResource/dashboard/celebrations';
const kinds = { all: 'All', birthday: 'Birthdays', anniversary: 'Anniversaries' };
const statuses = { queued: 'Queued', scheduled: 'Scheduled', sending: 'Sending', sent: 'Sent',
  cancelled: 'Cancelled', failed: 'Failed', unknown: 'Check delivery' };
const dateLabel = value => new Date(value).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'Asia/Kolkata' });
const timestamp = value => new Date(value).toLocaleString('en-GB', { timeZone: 'Asia/Kolkata', dateStyle: 'medium', timeStyle: 'short' }) + ' IST';

async function request(path, options) {
  let response;
  try {
    response = await fetch(api + path, {
      ...options,
      headers: { Authorization: 'Bearer ' + getAccessToken(), ...(options?.headers || {}) },
    });
  } catch {
    throw new Error('Cannot reach the server. Start the backend and try again.');
  }
  const json = await response.json().catch(() => null);
  if (!response.ok || !json?.success) {
    throw new Error(
      json?.message
      || (response.status === 404
        ? 'Celebrations wishes API is missing. Restart the backend so /dashboard/celebrations/wishes is loaded.'
        : 'Celebrations service unavailable. Check history before retrying.'),
    );
  }
  return json;
}

function WishList({ filter, change, config, open, inspect }) {
  const [search, setSearch] = useState(filter.search);
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState([]);
  const { period, kind, page } = filter;
  const history = period === 'history';
  useEffect(() => {
    const controller = new AbortController();
    const path = history ? '/wishes?history=1&page=' + page : '?' + new URLSearchParams(filter);
    request(path, { signal: controller.signal }).then(result => {
      if (!controller.signal.aborted) setData(result);
    }).catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [filter, history, page]);
  const update = changes => change({ ...filter, page: 1, ...changes });
  return <div className="cw-list">
    <div className="cw-tabs">{Object.entries({ today: 'Today', upcoming: 'Next 7 days', history: 'History' }).map(([key, text]) =>
      <button key={key} aria-pressed={period === key} onClick={() => update({ period: key, kind: 'all', search: '' })}>{text}</button>)}
      <button onClick={() => update({ page })}>Refresh</button>
    </div>
    {!history && <div className="cw-tools">
      <form onSubmit={e => { e.preventDefault(); update({ search: search.trim() }); }}>
        <input type="search" aria-label="Search celebrations" placeholder="Name, ID, department or circle"
          value={search} maxLength={100} onChange={e => { setSearch(e.target.value); if (!e.target.value) update({ search: '' }); }} />
        <button aria-label="Search"><Search size={16} /></button>
      </form>
      <select aria-label="Occasion" value={kind} onChange={e => update({ kind: e.target.value })}>
        {Object.entries(kinds).map(([key, label]) => <option key={key} value={key}>{label} {data && '(' + data.counts[key] + ')'}</option>)}
      </select>
    </div>}
    {error ? <p role="alert">{error}</p> : !data ? <p role="status">Loading…</p>
      : !data.items.length ? <p>{history ? 'No wishes recorded yet.' : 'No celebrations match this selection.'}</p>
      : <ul>{data.items.map(p => {
        const wish = history ? p : p.wish;
        const eligible = !wish && p.email && config.can_send;
        return <li key={p.date + '-' + p.id}>
          {eligible && <input type="checkbox" aria-label={'Select ' + p.name} checked={selected.includes(p)}
            onChange={e => setSelected(e.target.checked ? [...selected, p] : selected.filter(person => person !== p))} />}
          <Face person={p} />
          <div className="cw-info"><b>{p.name}</b>
            <small>{dateLabel(p.date)} · {[p.birthday && 'Birthday', p.years > 0 && tenure(p.years)].filter(Boolean).join(' · ')}</small>
            <small>{history ? wish.sender + ' · ' + timestamp(wish.updated) : [p.designation || p.department, p.circle].filter(Boolean).join(' · ')}</small>
          </div>
          {wish ? <><span className={'cw-status ' + wish.status}>{statuses[wish.status]}</span>
            <button onClick={() => inspect(wish)}>{wish.status === 'scheduled' ? 'Manage' : 'View'}</button></>
            : eligible ? <button onClick={() => open([p])}><Mail size={15} />Write wishes</button>
              : <small>{p.email ? 'View only' : 'No email'}</small>}
        </li>;
      })}</ul>}
    <footer className="cw-footer">
      {!!selected.length && <button className="cw-primary" onClick={() => open(selected)}>Write wishes ({selected.length})</button>}
      {data?.total > data?.per_page && <>
        <small>{(page - 1)*10 + 1}–{Math.min(page*10, data.total)} of {data.total}</small>
        <button aria-label="Previous page" disabled={page === 1} onClick={() => update({ page: page-1 })}><ChevronLeft size={16}/></button>
        <button aria-label="Next page" disabled={page*10 >= data.total} onClick={() => update({ page: page+1 })}><ChevronRight size={16}/></button>
      </>}
    </footer>
  </div>;
}

function CelebrationDialog({ initial, close }) {
  const ref = useRef(null);
  const [filter, setFilter] = useState(initial.filter);
  const [people, setPeople] = useState(null);
  const [wish, setWish] = useState(null);
  const [config, setConfig] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const el = ref.current;
    el.showModal();
    return () => el.close();
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    request('/wishes' + (initial.person ? '?id=' + initial.person.id : ''), { signal: controller.signal })
      .then(result => {
        if (controller.signal.aborted) return;
        setConfig(result);
        if (result.wish) setWish(result.wish);
        else if (initial.person && result.can_send) setPeople([initial.person]);
      }).catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [initial]);
  function back() {
    setError(''); setNotice(''); setPeople(null); setWish(null);
  }
  function change(next) {
    back(); setFilter(next); setRevision(n => n + 1);
  }
  async function save(body) {
    if (busy) return;
    setBusy(true); setError('');
    try {
      const result = await request(wish ? '/wishes/' + wish.id + '/cancel' : '/wishes', { method: 'POST', body });
      change({ ...filter, period: 'history', page: 1, search: '' });
      const state = result.items?.[0]?.status;
      setNotice(wish ? 'Scheduled wish cancelled.' : result.items.length > 1
        ? result.items.length + ' individual wishes ' + (state === 'scheduled' ? 'scheduled.' : 'queued. Refresh to check progress.')
        : ({ sent: 'Wishes sent.', scheduled: 'Wishes scheduled.', failed: 'Email could not be sent. Check the recipient and mail settings.',
          unknown: 'Delivery uncertain. Check the mail provider before sending again.' })[state] || 'Check history for delivery status.');
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  return createPortal(<dialog className="cw-dialog" ref={ref} aria-labelledby="cw-heading"
    onCancel={e => { e.preventDefault(); if (!busy) close(); }}>
    <header>
      {(people || wish) && <button aria-label="Back to celebrations" disabled={busy} onClick={back}><ChevronLeft size={18} /></button>}
      <h2 id="cw-heading">{wish ? 'Wish details' : people ? 'Send wishes' : 'Celebrations'}</h2>
      <button aria-label="Close celebrations" disabled={busy} onClick={close}><X size={19} /></button>
    </header>
    {error && <div role="alert">{error}</div>}
    {notice && <div role="status" className="cw-note">{notice}</div>}
    {!config ? !error && <p>Loading celebrations…</p> : wish ? <div className="cw-split">
      <div className="cw-detail">
        <span className={'cw-status ' + wish.status}>{statuses[wish.status]}</span>
        <b>{wish.name}</b><small>{wish.email}</small>
        <p>From {wish.sender}<br/>{timestamp(wish.status === 'scheduled' ? wish.due : wish.updated)}</p>
        {wish.filenames.map((file,i) => <small key={i}>📎 {file}</small>)}
        {wish.status === 'scheduled' && config.can_send &&
          <button disabled={busy} onClick={() => save()}>Cancel scheduled wish</button>}
      </div>
      <CardPreview config={config} template={wish.template} person={wish} subject={wish.subject} message={wish.message} />
    </div> : people ? <CelebrationComposer people={people} config={config} upcoming={filter.period === 'upcoming'}
      back={back} submit={save} busy={busy} />
      : <WishList key={revision} config={config} filter={filter} change={change}
        open={rows => { back(); setPeople(rows); }} inspect={row => { back(); setWish(row); }} />}
  </dialog>, document.body);
}

function Face({ person }) {
  const [failed, setFailed] = useState(false);
  const words = (person.name || '?').trim().split(/\s+/);
  return <span className="hc-face" aria-hidden="true">
    {person.photo && !failed
      ? <img src={person.photo} alt="" onError={() => setFailed(true)} />
      : (words[0][0] || '?') + (words.length > 1 ? words.at(-1)[0] : '')}
  </span>;
}

export default function Celebrations({ summary }) {
  const [drawer, setDrawer] = useState(null);
  if (!summary) return null;
  const { person, counts } = summary;
  const open = (kind = 'all', period = 'today', person = null) =>
    setDrawer({ filter: { kind, period, page: 1, search: '' }, person });
  return <>
    {!counts.all ? <button className="hc-upcoming" onClick={() => open('all', 'upcoming')}>
      <Sparkles size={16} />Upcoming celebrations <ChevronRight size={15} /></button>
      : <article className="hc-card">
        {person ? <>
          <strong>{person.birthday ? <Cake size={17} /> : <Sparkles size={17} />}
            {person.birthday ? (person.years ? 'Birthday & work anniversary' : 'Birthday') : 'Work anniversary'}</strong>
          <div><Face person={person} /><div><b>{person.name}</b>
            <small>{[person.designation || person.department, person.circle].filter(Boolean).join(' · ')}</small>
            <small className="hc-milestone">{person.years ? 'Celebrating ' + tenure(person.years) + ' today' : 'Happy birthday!'}</small>
          </div></div>
          <footer>{person.email && <button onClick={() => open('all','today',person)}><Mail size={14} />Write wishes</button>}
            <button onClick={() => open('all','upcoming')}>Next 7 days <ChevronRight size={14} /></button></footer>
        </> : <>
          <strong><Sparkles size={17} />Today’s celebrations <em>{counts.all}</em></strong>
          {['birthday', 'anniversary'].filter(key => counts[key]).map(key =>
            <button className="hc-group" onClick={() => open(key)} key={key}>
              {key === 'birthday' ? <Cake size={16} /> : <Sparkles size={16} />}
              {kinds[key]} ({counts[key]})
              <span className="hc-stack">{summary[key].map(p => <Face key={p.id} person={p} />)}
                {counts[key] > 3 && <span className="hc-face">+{counts[key] - 3}</span>}</span>
            </button>)}
          <footer><button onClick={() => open()}>View all celebrations <ArrowRight size={15} /></button></footer>
        </>}
      </article>}
    {drawer && <CelebrationDialog initial={drawer} close={() => setDrawer(null)} />}
  </>;
}
