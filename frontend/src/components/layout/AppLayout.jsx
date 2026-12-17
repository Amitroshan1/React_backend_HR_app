import { useEffect, useMemo, useRef } from "react";
import { Navigate, Outlet, matchPath, useNavigate, useLocation } from "react-router-dom";
import {
    hasFeature,
    isAdminUser,
    isPlatformSuperAdmin,
    isHrUser,
    canAccessAccountPanel,
    canAccessFinancePanel,
    canAccessItPanel,
    canAccessInventoryPanel,
    canAccessHrPanel,
    canViewOwnAssignedAssets,
} from "../../utils/planFeatures";
import {
    empTypeFromToken,
    endSession,
    ensureActivityStamp,
    recordUserActivity,
    refreshIfDue,
    sessionShouldEnd,
} from "../../utils/sessionTimeout";
import { AdminReturnBar } from "./AdminReturnBar";
import { crumbsForAdminPath } from "./AdminBreadcrumb";
import { isAdminDepartmentPath } from "../../pages/Admin/adminVisit";
import { Headers } from "../../pages/Headers"; // Adjust path as needed
import { useUser } from "./UserContext"; // Import the hook
import { AppFooter } from "./AppFooter";
import { useLiveNotifications } from "../../hooks/useLiveNotifications";
// import "../../pages/style/Dashboard.css"
import "../../pages/Dashboard/Dashboard.css"
import { getAccessToken, hasSignedInHint, isSessionRefreshInFlight } from "../../utils/authSession";
import WorkspaceTrialNotice from "./WorkspaceTrialNotice";
import { withFileCacheBust } from "../../utils/secureFileUrl";
import { normalizePhotoUrl } from "../../utils/userPhoto";
import { TransitionRemarkProvider } from "../../pages/IT/itam/TransitionRemarkModal";
import { syncItamFlagsFromApi } from "../../utils/itamFlags";

export const AppLayout = () => {
    const navigate = useNavigate();
    const location = useLocation();
    const { userData, loadingUser, photoVersion, refreshUserData, profileStatus } = useUser();
    const prevPathRef = useRef(null);
    const hasToken = typeof window !== "undefined" && hasSignedInHint();
    useLiveNotifications(hasToken && !loadingUser, userData?.user?.id);

    useEffect(() => {
        if (!hasToken || loadingUser) return;
        const user = userData?.user;
        if (!canAccessItPanel(user) && !canAccessInventoryPanel(user)) return;
        const token = getAccessToken();
        syncItamFlagsFromApi(token ? { Authorization: `Bearer ${token}` } : {});
    }, [hasToken, loadingUser, userData?.user]);

    /* Refresh shared user shell only when stale (TTL inside UserContext), not on every click.
       Also refresh when the window regains focus after being away. */
    useEffect(() => {
        if (!hasToken) return undefined;
        const onFocus = () => {
            refreshUserData({ force: false });
        };
        window.addEventListener("focus", onFocus);
        return () => window.removeEventListener("focus", onFocus);
    }, [hasToken, refreshUserData]);

    useEffect(() => {
        if (!hasToken) return;
        const path = location.pathname || "";
        const search = location.search || "";
        const routeKey = `${path}${search}`;
        if (prevPathRef.current !== null && prevPathRef.current !== routeKey) {
            // TTL-gated: no-op if homepage was fetched recently
            refreshUserData({ force: false });
        }
        prevPathRef.current = routeKey;
    }, [location.pathname, location.search, refreshUserData, hasToken]);

    /* Wait for user profile before panel gates — otherwise refresh on /it/* (and other panels)
       briefly sees user={} and wrongly redirects to /dashboard. */
    useEffect(() => {
        if (loadingUser) return;

        const path = location.pathname || "";
        const user = userData?.user;
        const isAdminAreaPath = (
            path === "/admin"
            || path.startsWith("/admin/")
            || path === "/employees"
            || path.startsWith("/employees/")
            || path.startsWith("/employee/")
        );

        if (isAdminAreaPath && !isAdminUser(user)) {
            navigate("/dashboard", { replace: true });
            return;
        }

        const isHrAreaPath = (
            path.startsWith("/hr")
            || path === "/updates"
            || path.startsWith("/archive-employees")
            || path.startsWith("/exit-employees")
        );
        if (isHrAreaPath && !canAccessHrPanel(user)) {
            navigate("/dashboard", { replace: true });
            return;
        }

        if (path.startsWith("/account") && !canAccessAccountPanel(user)) {
            navigate("/dashboard", { replace: true });
            return;
        }
        if (path.startsWith("/finance") && !canAccessFinancePanel(user)) {
            navigate("/dashboard", { replace: true });
            return;
        }
        const isSelfAssetsPath = path.startsWith("/it/employee/");
        const selfAssetsEmpMatch = path.match(/^\/it\/employee\/([^/?#]+)/);
        const selfAssetsEmpId = selfAssetsEmpMatch
          ? decodeURIComponent(selfAssetsEmpMatch[1])
          : "";
        const canSelfAssetsView =
          isSelfAssetsPath && canViewOwnAssignedAssets(user, selfAssetsEmpId);
        const isInventoryArea = path.startsWith("/it/inventory");
        const canItArea = canAccessItPanel(user);
        const canInventoryArea = canAccessInventoryPanel(user);
        if (isInventoryArea && !canInventoryArea) {
            navigate("/dashboard", { replace: true });
            return;
        }
        if (path.startsWith("/it") && !isInventoryArea && !canItArea && !canSelfAssetsView) {
            navigate("/dashboard", { replace: true });
            return;
        }

        if (path.startsWith("/manager")) {
            const roleKey = String(user?.emp_type || user?.department || "")
                .trim()
                .toLowerCase()
                .replace(/-/g, " ");
            const hasManagerAccess =
                userData?.user?.has_manager_access === true
                || ["manager", "managers"].includes(roleKey);
            if (!hasManagerAccess) {
                navigate("/dashboard", { replace: true });
                return;
            }
        }

        if (
            (path === "/payslip"
                || path === "/tax-declaration"
                || path.startsWith("/tax-declaration/"))
            && !hasFeature("dashboard_payslip")
        ) {
            navigate("/dashboard", { replace: true });
        }
        if (path === "/claims" && !hasFeature("dashboard_claims")) {
            navigate("/dashboard", { replace: true });
        }
    }, [location.pathname, navigate, userData?.user, loadingUser]);

    /* No token: send back to login. Do not bounce while cookie rehydrate is in flight. */
    useEffect(() => {
        if (hasSignedInHint() || isSessionRefreshInFlight()) return undefined;
        const t = window.setTimeout(() => {
            if (hasSignedInHint() || isSessionRefreshInFlight()) return;
            navigate("/", { replace: true });
        }, 2500);
        return () => window.clearTimeout(t);
    }, [hasToken, navigate]);

    /* After login: if user presses Back and lands on login, performance, holiday, etc., send them to dashboard */
    useEffect(() => {
        const handlePopState = () => {
            if (!hasSignedInHint()) return;
            const path = window.location.pathname || "";
            const disallowedBackTargets = ["/", "", "/select_role", "/performance", "/holiday-calendar"];
            if (disallowedBackTargets.includes(path)) {
                navigate("/dashboard", { replace: true });
            }
        };
        window.addEventListener("popstate", handlePopState);
        return () => window.removeEventListener("popstate", handlePopState);
    }, [navigate]);

    useEffect(() => {
        const resolveEmpType = () => {
            const token = getAccessToken();
            return (
                userData?.user?.emp_type
                || userData?.user?.department
                || empTypeFromToken(token)
            );
        };

        const checkInactivity = () => {
            if (!hasSignedInHint()) return;
            ensureActivityStamp();
            if (sessionShouldEnd(resolveEmpType())) {
                endSession("1");
                return;
            }
            refreshIfDue();
        };

        ensureActivityStamp();

        const activityEvents = ["click", "keydown", "mousemove", "scroll", "touchstart"];
        activityEvents.forEach((eventName) => {
            window.addEventListener(eventName, recordUserActivity, { passive: true });
        });

        const intervalId = window.setInterval(checkInactivity, 15000);

        return () => {
            activityEvents.forEach((eventName) => {
                window.removeEventListener(eventName, recordUserActivity);
            });
            window.clearInterval(intervalId);
        };
    }, [navigate, userData?.user?.emp_type, userData?.user?.department]);

    // Safely get the username and emp_type from admins table data
    // Backend returns: user.name (display name: first_name / user_name / email prefix) and user.emp_type
    const profileUnavailable = profileStatus?.kind === "load_failed";
    const username = profileUnavailable
        ? ""
        : (userData.user?.name || userData.user?.first_name || userData.user?.user_name
            || (userData.user?.email ? userData.user.email.split("@")[0] : null) || "");
    const empType = profileUnavailable
        ? "Signed in"
        : (userData.user?.emp_type || userData.user?.department || "Employee");
    
    // Cache-bust profile picture when photo_url or photoVersion changes (do not break signed ?exp=&sig=)
    const profilePicWithCache = useMemo(() => {
        const url = normalizePhotoUrl(userData.user?.photo_url);
        return url ? withFileCacheBust(url, `${photoVersion || 0}-${Date.now()}`) : null;
    }, [userData.user?.photo_url, photoVersion]);

    /** Merge employee profile fields used by Headers for panel routing (emp_type alone may be "Super Admin"). */
    const headerUser = useMemo(
        () => ({
            ...userData.user,
            designation: userData.user?.designation ?? userData.employee?.designation ?? null,
        }),
        [userData.user, userData.employee]
    );

    /* Don't show any protected UI or loading when not authenticated */
    if (!hasToken) {
        return null;
    }

    if (loadingUser) {
        return (
           <div className="full-height-center">
            <h2 className="loader"></h2>
        </div>
        );
    }
    
    // Resolve the restored session before mounting the employee dashboard.
    if (matchPath("/dashboard", location.pathname) && isPlatformSuperAdmin(headerUser)) {
        return <Navigate to="/admin" replace />;
    }

    // Debug logging
    console.log("AppLayout Debug:", {
        userData: userData.user,
        username: username,
        empType: empType
    });
    const pathLower = (location.pathname || "").toLowerCase();
    const isInventoryPage = pathLower.startsWith("/it/inventory");
    const isItShell = pathLower.startsWith("/it") && !isInventoryPage && !pathLower.startsWith("/it/employee");
    const isEmployeesDirectory = pathLower === "/employees" || pathLower.startsWith("/employees/");
    const isAdminShell = pathLower.startsWith("/admin") || isEmployeesDirectory || isItShell || isInventoryPage;
    const adminDeptVisit =
        typeof sessionStorage !== "undefined"
        && sessionStorage.getItem("adminDeptVisit") === "1";
    const hasCrumb = Boolean(crumbsForAdminPath(location.pathname, location.search));
    // Department workspaces (when entered from Admin). IT / Inventory render
    // the crumb inside their main column so it sits above the page card.
    const showAdminReturnBar =
        isAdminUser(headerUser)
        && hasCrumb
        && !isAdminShell
        && adminDeptVisit
        && isAdminDepartmentPath(location.pathname);

    return (
        <div className="main-layout app-layout">
            {/* The Header now gets the username and full user object from the centralized context */}
            <Headers username={username} role={empType} user={headerUser} hasManagerAccess={userData.user?.has_manager_access} profilePic={profilePicWithCache} profileUnavailable={profileUnavailable} /> 
            
            <div className={`content-area${isInventoryPage ? " content-area--inventory" : ""}${isAdminShell ? " content-area--admin-shell" : ""}`}>
                <WorkspaceTrialNotice tenantId={headerUser.tenant_id} />
                <AdminReturnBar visible={showAdminReturnBar} />
                <TransitionRemarkProvider>
                    <Outlet />
                </TransitionRemarkProvider>
                {!isAdminShell && <AppFooter />}
            </div>
        </div>
    );
};
