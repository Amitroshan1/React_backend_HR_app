import { CircleDollarSign, ClipboardList, Landmark, Monitor, Package, UserCheck } from 'lucide-react';
import {
  canAccessAccountPanel,
  canAccessFinancePanel,
  canAccessHrPanel,
  canAccessInventoryPanel,
  canAccessItPanel,
  isAdminViewOnly,
} from '../../utils/planFeatures';

const workspaces = [
  { id: 'hr', to: '/hr', label: 'HR Management', icon: ClipboardList, description: 'Employees, attendance, and leave', canAccess: canAccessHrPanel },
  { id: 'accounts', to: '/account', label: 'Accounts Management', icon: CircleDollarSign, description: 'Payroll, payslips, and claims', canAccess: canAccessAccountPanel },
  { id: 'finance', to: '/finance', label: 'Finance', icon: Landmark, description: 'Payouts and financial approvals', canAccess: canAccessFinancePanel },
  { id: 'it', to: '/it', label: 'IT Management', icon: Monitor, description: 'IT assets and support tickets', canAccess: canAccessItPanel },
  { id: 'inventory', to: '/it/inventory', label: 'Inventory Management', icon: Package, description: 'Stock and purchase requests', canAccess: canAccessInventoryPanel },
  { id: 'manager', to: '/manager', label: 'Manager Panel', icon: UserCheck, description: 'Team requests and approvals', canAccess: (user) => user?.has_manager_access === true },
];

export function getAdminWorkspaces(user) {
  if (isAdminViewOnly(user)) return [];
  return workspaces.filter((workspace) => workspace.canAccess(user));
}
