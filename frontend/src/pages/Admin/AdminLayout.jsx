import { useEffect, useState } from 'react';
import { Link, Navigate, Outlet, useLocation } from 'react-router-dom';
import { Menu } from 'lucide-react';
import AdminSidebar from './AdminSidebar';
import { clearAdminDepartmentVisit } from './adminVisit';
import { canManageCustomerRegistry } from './customerRegistryAccess';
import { useUser } from '../../components/layout/UserContext';
import { ADMIN_VIEW_PATHS, isAdminViewOnly, isPlatformSuperAdmin } from '../../utils/planFeatures';
import './AdminLayout.css';
import './AdminDashboard.css';
import { getAccessToken, hasSignedInHint } from "../../utils/authSession";

const PLATFORM_ONLY = ['/admin/crm', '/admin/customers', '/admin/customers/register', '/admin/analytics', '/admin/kyb'];

/** Platform-admin shell. Navigation is the sidebar; the top bar is only the mobile menu. */
export default function AdminLayout() {
  const location = useLocation();
  const { userData } = useUser();
  const user = userData?.user;
  const viewOnly = isAdminViewOnly(user);
  const [navOpen, setNavOpen] = useState(false);
  const [platform, setPlatform] = useState(isPlatformSuperAdmin(user));
  const path = (location.pathname || '').replace(/\/$/, '') || '/';
  const isCommandCenter = path === '/admin';

  useEffect(() => {
    const token = getAccessToken();
    if (viewOnly || (!token && !hasSignedInHint())) return;
    const headers = token ? { Authorization: `Bearer ${token}` } : {};
    canManageCustomerRegistry(headers).then(setPlatform);
  }, [viewOnly]);

  useEffect(() => {
    if (isCommandCenter) {
      clearAdminDepartmentVisit();
    }
  }, [isCommandCenter]);

  useEffect(() => {
    setNavOpen(false);
  }, [location.pathname]);

  return (
    <div className={`admin-platform${navOpen ? ' admin-platform--nav-open' : ''}`}>
      <button
        type="button"
        className="admin-platform__backdrop"
        aria-label="Close admin menu"
        onClick={() => setNavOpen(false)}
      />
      <AdminSidebar onNavigate={() => setNavOpen(false)} platform={platform} user={user} />
      <div className="admin-platform__main">
        <header className="admin-platform__bar">
          <button
            type="button"
            className="admin-platform__menu"
            aria-label="Open admin menu"
            aria-expanded={navOpen}
            onClick={() => setNavOpen((open) => !open)}
          >
            <Menu size={18} />
          </button>
        </header>
        <div className="admin-platform__content">
          {viewOnly && !ADMIN_VIEW_PATHS.includes(path) ? (
            <Navigate to="/admin" replace />
          ) : viewOnly && isCommandCenter ? (
            <section className="admin-dash">
              <h1>Admin overview</h1>
              <p>Review leave applications and resignations for your company.</p>
              <div className="admin-dash__grid">
                <Link to="/admin/leaves" className="admin-dash__panel">View leave applications</Link>
                <Link to="/admin/resignations" className="admin-dash__panel">View resignations</Link>
              </div>
            </section>
          ) : (PLATFORM_ONLY.includes(path) || path.startsWith('/admin/customers/')) &&
          !platform &&
          !isPlatformSuperAdmin(user) ? (
            <Navigate to="/admin" replace />
          ) : (
            <Outlet />
          )}
        </div>
      </div>
    </div>
  );
}
