import { Navigate, useLocation, useParams } from "react-router-dom";
import { useUser } from "../layout/UserContext";
import { empTypeFromToken } from "../../utils/sessionTimeout";
import { getAccessToken, hasSignedInHint } from "../../utils/authSession";
import {
  canAccessAccountPanel,
  canAccessFinancePanel,
  canAccessHrPanel,
  canAccessItPanel,
  canAccessInventoryPanel,
  canViewOwnAssignedAssets,
  hasFeature,
  isAccountUser,
  isAdminUser,
  isAdminViewOnly,
  isCompanyAdmin,
  isFinanceUser,
  isHrUser,
  isItUser,
  isPlatformSuperAdmin,
} from "../../utils/planFeatures";

function canAccessManagerPanel(user) {
  if (isCompanyAdmin(user) || isPlatformSuperAdmin(user)) return true;
  if (user?.has_manager_access === true) return true;
  const et = String(user?.emp_type || user?.department || "")
    .trim()
    .toLowerCase();
  return et === "manager" || et === "managers";
}

const PANEL_CHECKS = {
  hr: (user) => canAccessHrPanel(user),
  account: (user) => canAccessAccountPanel(user),
  finance: (user) => canAccessFinancePanel(user),
  it: (user) => canAccessItPanel(user),
  inventory: (user) => canAccessInventoryPanel(user),
  admin: (user) => isAdminUser(user),
  manager: (user) => canAccessManagerPanel(user),
};

/**
 * Blocks department panel routes when the logged-in user is not allowed.
 * Unauthorized deep links / URL edits redirect to /dashboard.
 */
export function RequirePanel({ panel, children, fallback = "/dashboard" }) {
  const { pathname } = useLocation();
  const { userData, loadingUser, shellStatus } = useUser();
  const token = getAccessToken();
  const user = {
    ...(userData?.user || {}),
    emp_type: userData?.user?.emp_type || empTypeFromToken(token),
  };

  if (loadingUser) {
    return (
      <div className="full-height-center">
        <h2 className="loader" />
      </div>
    );
  }

  const check = PANEL_CHECKS[panel];
  if (!check) {
    return <Navigate to={fallback} replace />;
  }

  if (check(user)) {
    if (panel === "admin" && isAdminViewOnly(user) && !/^\/admin(?:\/|$)/.test(pathname)) {
      return <Navigate to="/admin" replace />;
    }
    return children;
  }
  if (user.module_access?.[panel] === false) {
    return <Navigate to={fallback} replace />;
  }

  // Homepage timed out after F5: keep the panel if JWT role still matches.
  const roleOk = {
    hr: isHrUser,
    account: isAccountUser,
    finance: isFinanceUser,
    it: isItUser,
    inventory: canAccessInventoryPanel,
    admin: isAdminUser,
    manager: canAccessManagerPanel,
  }[panel];
  if (hasSignedInHint() && shellStatus !== "ok" && roleOk?.(user)) {
    return children;
  }

  return <Navigate to={fallback} replace />;
}

/**
 * IT staff can open any employee assets page; other users only their own
 * when the plan includes dashboard_my_assets (My Assets tile).
 */
export function RequireItOrSelfAssets({ children, fallback = "/dashboard" }) {
  const { userData, loadingUser } = useUser();
  const user = userData?.user;
  const { empId } = useParams();

  if (loadingUser) {
    return (
      <div className="full-height-center">
        <h2 className="loader" />
      </div>
    );
  }

  if (user && canAccessItPanel(user)) {
    return children;
  }

  if (user && canViewOwnAssignedAssets(user, empId)) {
    return children;
  }

  return <Navigate to={fallback} replace />;
}

/** Loan assets: same plan flag as My Assets (any logged-in employee). */
export function RequireMyAssets({ children, fallback = "/dashboard" }) {
  const { userData, loadingUser } = useUser();
  const user = userData?.user;

  if (loadingUser) {
    return (
      <div className="full-height-center">
        <h2 className="loader" />
      </div>
    );
  }

  if (user && (canAccessItPanel(user) || hasFeature("dashboard_my_assets"))) {
    return children;
  }

  return <Navigate to={fallback} replace />;
}
