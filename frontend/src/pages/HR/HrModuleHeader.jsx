import { CalendarDays, ChevronLeft, ContactRound, LogOut, Settings, UserPlus } from 'lucide-react';
import { HR_MODULE_GROUPS } from './hrModuleGroups';
import './HrModulePage.css';

const icons = { hire: UserPlus, people: ContactRound, leave: CalendarDays, exit: LogOut, admin: Settings };

export default function HrModuleHeader({
  group, title, description, onBack, backLabel = 'Back', backDisabled = false, context,
  showCategory = true, children,
}) {
  const Icon = icons[group];
  const category = HR_MODULE_GROUPS.find(item => item.id === group);
  return (
    <header className={`hrm-banner hrm-${group}`}>
      <div className="hrm-intro">
        <button type="button" className="hrm-back" disabled={backDisabled} onClick={onBack}>
          <ChevronLeft size={18} aria-hidden /> {backLabel}
        </button>
        {showCategory && category ? (
          <span className="hrm-category"><Icon size={15} aria-hidden />{category.fullLabel}{context ? ` · ${context}` : ''}</span>
        ) : null}
        <h1>{title}</h1>
        {description ? <p>{description}</p> : null}
      </div>
      {children ? <div className="hrm-actions">{children}</div> : null}
    </header>
  );
}
