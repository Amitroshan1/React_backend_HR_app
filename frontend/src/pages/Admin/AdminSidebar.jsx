import { useState } from 'react';
import { NavLink, useLocation } from 'react-router-dom';
import {
  Building2,
  CalendarDays,
  ChartColumn,
  ChevronDown,
  CircleDollarSign,
  Landmark,
  CircleUserRound,
  Handshake,
  ClipboardCheck,
  ClipboardList,
  FileText,
  Inbox,
  LayoutDashboard,
  Mail,
  Monitor,
  Package,
  ShieldCheck,
  UserCheck,
  UserMinus,
  UserPlus,
  Users,
  Wallet,
} from 'lucide-react';
import { markAdminDepartmentVisit } from './adminVisit';
import {
  ADMIN_VIEW_PATHS,
  canAccessAccountPanel,
  canAccessFinancePanel,
  canAccessItPanel,
  canAccessInventoryPanel,
  isAdminViewOnly,
  isPlatformSuperAdmin,
} from '../../utils/planFeatures';
import './AdminSidebar.css';

const groups = [
  {
    id: 'overview',
    label: 'Overview',
    items: [
      { id: 'dashboard', to: '/admin', label: 'Dashboard', icon: LayoutDashboard, end: true },
      { id: 'analytics', to: '/admin/analytics', label: 'Platform Analytics', icon: ChartColumn },
      { id: 'crm', to: '/admin/crm', label: 'Customer Relationship Management', icon: Handshake },
    ],
  },
  {
    id: 'companies',
    label: 'Companies',
    items: [
      { id: 'customers', to: '/admin/customers', label: 'Customers', icon: Building2 },
      { id: 'kyb', to: '/admin/kyb', label: 'KYB', icon: FileText },
      { id: 'register', to: '/admin/customers/register', label: 'Register company', icon: UserPlus },
      { id: 'mailboxes', to: '/admin/mailboxes', label: 'Company settings', icon: Mail },
      { id: 'approval-settings', to: '/admin/approval-settings', label: 'Approval settings', icon: ShieldCheck },
    ],
  },
  {
    id: 'workspaces',
    label: 'Workspaces',
    items: [
      { id: 'hr', to: '/hr', label: 'HR Management', icon: ClipboardList, external: true },
      { id: 'accounts', to: '/account', label: 'Accounts Management', icon: CircleDollarSign, external: true },
      { id: 'finance', to: '/finance', label: 'Finance', icon: Landmark, external: true },
      { id: 'it', to: '/it', label: 'IT Management', icon: Monitor, external: true },
      { id: 'inventory', to: '/it/inventory', label: 'Inventory Management', icon: Package, external: true },
      { id: 'manager', to: '/manager', label: 'Manager Panel', icon: UserCheck, external: true },
    ],
  },
  {
    id: 'operations',
    label: 'Operations',
    items: [
      { id: 'employees', to: '/employees', label: 'Employees', icon: Users },
      { id: 'requests', to: '/admin/requests', label: 'Request & Approval', icon: ClipboardCheck },
      { id: 'leaves', to: '/admin/leaves', label: 'All Leaves', icon: CalendarDays },
      { id: 'queries', to: '/admin/queries', label: 'All Queries', icon: Inbox },
      { id: 'claims', to: '/admin/claims', label: 'Claims', icon: Wallet },
      { id: 'resignations', to: '/admin/resignations', label: 'Resignations', icon: UserMinus },
    ],
  },
  {
    id: 'account',
    label: 'Account',
    items: [
      { id: 'profile', to: '/profile', label: 'My Profile', icon: CircleUserRound, external: true },
    ],
  },
];

function linkIsActive(item, pathname, isActive) {
  if (item.id === 'mailboxes') return isActive || ['/admin/module-access', '/admin/document-branding'].includes(pathname);
  if (item.id === 'customers') return pathname === '/admin/customers';
  if (item.id === 'kyb') {
    return pathname === '/admin/kyb' || /\/admin\/customers\/\d+\/kyb$/.test(pathname);
  }
  if (item.id === 'register') return pathname.startsWith('/admin/customers/register');
  if (item.id === 'manager') return pathname.startsWith('/manager');
  if (item.id === 'it') return pathname.startsWith('/it') && !pathname.startsWith('/it/inventory');
  if (item.id === 'inventory') return pathname.startsWith('/it/inventory');
  if (item.id === 'employees') return pathname.startsWith('/employees') || pathname.startsWith('/employee');
  if (item.id === 'requests') {
    return pathname.startsWith('/admin/requests')
      || pathname.startsWith('/admin/departments')
      || pathname.startsWith('/admin/employee-changes');
  }
  return isActive;
}

export default function AdminSidebar({ onNavigate, platform = false, user }) {
  const [collapsed, setCollapsed] = useState({});
  const { pathname } = useLocation();
  const owner = platform || isPlatformSuperAdmin(user);
  const viewOnly = isAdminViewOnly(user);
  const visibleGroups = groups
    .map((group) => {
      if (viewOnly) {
        return { ...group, items: group.items.filter((item) => ADMIN_VIEW_PATHS.includes(item.to)) };
      }
      if (group.id === 'overview') {
        return {
          ...group,
          items: group.items.filter((item) => owner || !['analytics', 'crm'].includes(item.id)),
        };
      }
      if (group.id === 'companies') {
        return {
          ...group,
          items: group.items.filter((item) => owner || !['customers', 'register', 'kyb'].includes(item.id)),
        };
      }
      if (group.id === 'workspaces') {
        return {
          ...group,
          items: group.items.filter((item) => {
            if (item.id === 'accounts') return canAccessAccountPanel(user);
            if (item.id === 'finance') return canAccessFinancePanel(user);
            if (item.id === 'it') return canAccessItPanel(user);
            if (item.id === 'inventory') return canAccessInventoryPanel(user);
            if (item.id === 'manager') return user?.has_manager_access === true;
            return true;
          }),
        };
      }
      if (group.id === 'account' && isPlatformSuperAdmin(user)) {
        return { ...group, items: [] };
      }
      return group;
    })
    .filter((group) => group.items.length > 0);

  return (
    <aside className="admin-side" aria-label="Admin navigation">
      <div className="admin-side__brand">
        <span className="admin-side__mark" aria-hidden>
          <svg viewBox="0 0 32 32" width="36" height="36">
            <rect width="32" height="32" rx="8" fill="#13877f" />
            <circle cx="16" cy="12" r="4" fill="#ffffff" />
            <path d="M8.5 23.5c1.2-3.2 3.8-4.8 7.5-4.8s6.3 1.6 7.5 4.8" fill="none" stroke="#ffffff" strokeWidth="2.2" strokeLinecap="round" />
          </svg>
        </span>
        <div>
          <strong>SaffoPeople</strong>
          <span>{viewOnly ? 'Admin' : 'Platform Admin'}</span>
        </div>
      </div>
      <div className="admin-side__scroll">
        {visibleGroups.map((group) => {
          const isOpen = collapsed[group.id] !== true;
          return (
            <section key={group.id} className="admin-side__group">
              <button
                type="button"
                className="admin-side__label"
                aria-expanded={isOpen}
                onClick={() => setCollapsed((current) => ({ ...current, [group.id]: isOpen }))}
              >
                {group.label}
                <ChevronDown size={14} style={{ transform: isOpen ? 'rotate(0deg)' : 'rotate(-90deg)' }} />
              </button>
              {isOpen && group.items.map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.id}
                    to={item.to}
                    end={item.end}
                    className={({ isActive }) => (
                      `admin-side__link${linkIsActive(item, pathname, isActive) ? ' admin-side__link--active' : ''}`
                    )}
                    onClick={() => {
                      if (item.external) markAdminDepartmentVisit();
                      onNavigate?.();
                    }}
                  >
                    <Icon size={16} aria-hidden />
                    {item.label}
                  </NavLink>
                );
              })}
            </section>
          );
        })}
      </div>
    </aside>
  );
}
