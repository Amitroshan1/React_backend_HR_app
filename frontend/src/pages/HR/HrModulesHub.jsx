import { createElement, useEffect, useRef } from 'react';
import {
  CalendarDays, ChevronRight, Clock3, ContactRound, Inbox, LogOut, Pin,
  Search, Settings, UserPlus, Wallet, X,
} from 'lucide-react';
import { HR_MODULE_GROUPS, HR_SHOW_PAY_MODULES } from './hrModuleGroups';
import { HrMintNav } from './HrMintNav';
import './HrDashboard.css';
import './HrModulesHub.css';

const categoryIcons = {
  hire: UserPlus, people: ContactRound, leave: CalendarDays,
  exit: LogOut, admin: Settings, pay: Wallet,
};

const attention = {
  'Probation Reviews': ['inbox_probation', 'reviews awaiting HR'],
  'Request History': ['request_history_new', 'new decisions'],
  'Employee Letters': ['pending_employee_letter_count', 'pending letters'],
  'Offboarding Dashboard': ['separations_attention', 'requests awaiting HR'],
};

function ModuleCard({ group, counts, pinned, onOpen, onTogglePin }) {
  return (
    <section className={'hub-card hub-' + group.id} aria-labelledby={'hub-' + group.id}>
      <header>
        <span className="hub-symbol">{createElement(categoryIcons[group.id], { size: 20, 'aria-hidden': true })}</span>
        <h2 id={'hub-' + group.id}>{group.fullLabel}</h2>
        <span className="hub-count">{group.modules.length}</span>
      </header>
      <ul>
        {group.modules.map(option => {
          const { title, label, description } = option;
          const [key, reason] = attention[title] || [];
          const count = counts[key] || 0;
          const selected = pinned.has(title);
          const pinLabel = (selected ? 'Unpin ' : 'Pin ') + label;
          return (
            <li key={title}>
              <button className="hub-open" type="button" title={description} onClick={() => onOpen(title)}>
                <option.icon size={16} aria-hidden />
                <span>{label}</span>
                {count > 0 && <b className="hub-badge" title={count + ' ' + reason}
                  aria-label={count + ' ' + reason}>{count > 99 ? '99+' : count}</b>}
                <ChevronRight size={15} aria-hidden />
              </button>
              <button type="button" className="hub-pin" aria-label={pinLabel} title={pinLabel}
                aria-pressed={selected} onClick={() => onTogglePin(title)}>
                <Pin size={15} fill={selected ? 'currentColor' : 'none'} aria-hidden />
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export default function HrModulesHub({
  counts = {}, pinned, recent, groupedModules, groupedModuleCount, recentModules,
  search, onSearch, category, onCategory, onTogglePin, onOpenModule, onOpenView, onOverview,
}) {
  const searchRef = useRef(null);
  const pinnedTitles = new Set(pinned.map(option => option.title));
  function reset() {
    onSearch('');
    onCategory('all');
  }

  useEffect(() => {
    function focusSearch(event) {
      if (event.key !== '/' || event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.target.closest?.('input, textarea, select, [contenteditable], dialog')) return;
      event.preventDefault();
      searchRef.current?.focus();
      searchRef.current?.select();
    }
    window.addEventListener('keydown', focusSearch);
    return () => window.removeEventListener('keydown', focusSearch);
  }, []);

  return (
    <div className="hr-mint hr-mint--modules">
      <HrMintNav current="modules" counts={counts} pinned={pinned} recent={recent}
        onOverview={onOverview} onInbox={() => onOpenView('hr_inbox')}
        onAttendance={() => onOpenModule('Biometric Attendance')} onModules={reset} onOpenModule={onOpenModule} />

      <header className="hub-banner">
        <div className="hub-title">
          <h2>All HR modules</h2>
          <span aria-live="polite">{groupedModuleCount} {groupedModuleCount === 1 ? 'module' : 'modules'}</span>
        </div>
        <div className="hub-filters">
          <div className="hub-search">
            <Search size={18} aria-hidden />
            <input ref={searchRef} type="search" value={search} aria-label="Search HR modules"
              placeholder="Search modules" onChange={e => onSearch(e.target.value)}
              aria-keyshortcuts="/" onKeyDown={e => {
                if (e.key === 'Escape') onSearch('');
                if (e.key === 'Enter' && groupedModuleCount === 1) onOpenModule(groupedModules[0].modules[0].title);
              }} />
            {search ? <button type="button" aria-label="Clear search" onClick={() => {
              onSearch('');
              searchRef.current?.focus();
            }}><X size={16} /></button> : <kbd aria-hidden>/</kbd>}
          </div>
          <select value={category} aria-label="Module category" onChange={e => onCategory(e.target.value)}>
            <option value="all">All categories</option>
            {HR_MODULE_GROUPS.filter(group => HR_SHOW_PAY_MODULES || group.id !== 'pay').map(group =>
              <option key={group.id} value={group.id}>{group.fullLabel}</option>)}
          </select>
        </div>
      </header>

      {(recentModules.length > 0 || counts.inbox_total > 0) && (
        <section className="hub-recent" aria-label="Shortcuts">
          {recentModules.length > 0 && <>
            <h2><Clock3 size={17} aria-hidden />Recently used</h2>
            <div>
              {recentModules.slice(0, 3).map(option => (
                <button key={option.title} type="button" onClick={() => onOpenModule(option.title)}>
                  <option.icon size={15} aria-hidden />{option.label}
                </button>
              ))}
            </div>
          </>}
          {counts.inbox_total > 0 && <button type="button" className="hub-inbox" onClick={() => onOpenView('hr_inbox')}>
            <Inbox size={16} aria-hidden />HR Inbox <b className="hub-badge">{counts.inbox_total}</b>
          </button>}
        </section>
      )}

      {groupedModuleCount === 0 ? (
        <section className="hub-empty" role="status">
          <Search size={26} aria-hidden />
          <h2>No matching modules</h2>
          <small>Try a different name or search all categories.</small>
          <button type="button" className="hm-primary" onClick={reset}>Clear filters</button>
        </section>
      ) : (
        <div className={'hub-grid hub-grid-' + groupedModules.length}>
          {groupedModules.map(group => <ModuleCard key={group.id} group={group} counts={counts}
            pinned={pinnedTitles} onOpen={onOpenModule} onTogglePin={onTogglePin} />)}
        </div>
      )}
    </div>
  );
}
