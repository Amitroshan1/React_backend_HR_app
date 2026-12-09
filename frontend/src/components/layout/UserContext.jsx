import { createContext, useState, useEffect, useContext, useCallback, useMemo, useRef } from 'react'
import { setPlanContext, clearPlanContext } from '../../utils/planFeatures';
import {
    endSession,
    noteSessionEnded,
    shouldEndSessionFor401,
    TENANT_SUSPENDED_CODE,
} from '../../utils/sessionTimeout';
import { empTypeFromToken } from '../../utils/sessionTimeout';
import { getAccessToken, hasSignedInHint, refreshAccessSession } from '../../utils/authSession';
import { fetchWithTimeout, isLikelyNetworkError } from '../../utils/networkStatus';
import { classifyHomepageFailure, deriveProfileGaps } from '../dashboard/ProfileStatusPanel';

const API_BASE_URL = "/api/auth";
/** Skip refetching homepage shell data if fetched within this window. */
export const USER_DATA_TTL_MS = 5 * 60 * 1000;

const UserContext = createContext();
export const useUser = () => useContext(UserContext);

const emptyUserData = {
    user: {},
    employee: {},
    leave_balance: {},
    managers: { l1: null, l2: null, l3: null },
};

export const UserProvider = ({ children }) => {
    const [userData, setUserData] = useState(emptyUserData);
    const [loadingUser, setLoadingUser] = useState(true);
    const [profileStatus, setProfileStatus] = useState(null);
    const [photoVersion, setPhotoVersion] = useState(0);
    const [shellStatus, setShellStatus] = useState("unavailable");
    const lastFetchedAtRef = useRef(0);
    const inFlightRef = useRef(null);

    const setSignedInUser = useCallback((user) => {
        lastFetchedAtRef.current = 0;
        setUserData({ ...emptyUserData, user });
        setProfileStatus(null);
        setShellStatus("unavailable");
    }, []);

    const fetchCoreUserData = useCallback(async (options = {}) => {
        const force = options === true || options?.force === true;
        let token = getAccessToken();
        if (!token && hasSignedInHint()) {
            await refreshAccessSession();
            token = getAccessToken();
        }
        if (!token && !hasSignedInHint()) {
            clearPlanContext();
            lastFetchedAtRef.current = 0;
            setProfileStatus(null);
            setLoadingUser(false);
            return;
        }

        const now = Date.now();
        if (
            !force
            && lastFetchedAtRef.current > 0
            && now - lastFetchedAtRef.current < USER_DATA_TTL_MS
        ) {
            setLoadingUser(false);
            return;
        }

        if (inFlightRef.current) {
            return inFlightRef.current;
        }

        const run = (async () => {
            try {
                const fetchHomepage = (accessToken) => fetchWithTimeout(`${API_BASE_URL}/employee/homepage`, {
                    method: 'GET',
                    credentials: 'include',
                    headers: accessToken
                      ? { Authorization: `Bearer ${accessToken}` }
                      : {},
                }, 12000);
                let response = await fetchHomepage(token);
                let body = await response.json().catch(() => ({}));
                if (response.status === 401 && !shouldEndSessionFor401(body)) {
                    // The homepage is authenticated. Confirm missing credentials with the
                    // session endpoint before treating its 401 as a signed-out session.
                    const refreshed = await refreshAccessSession();
                    if (refreshed.endSession || ["auth_required", "invalid_session"].includes(refreshed.data?.code)) {
                        endSession(refreshed.code === TENANT_SUSPENDED_CODE ? TENANT_SUSPENDED_CODE : "1");
                        return;
                    }
                    if (refreshed.ok) {
                        response = await fetchHomepage(getAccessToken());
                        body = await response.json().catch(() => ({}));
                    }
                }
                if (response.status === 401 && shouldEndSessionFor401(body)) {
                    const reason = await noteSessionEnded(response);
                    endSession(reason);
                    return;
                }
                if (!response.ok || !body.success) {
                    setShellStatus(lastFetchedAtRef.current > 0 ? "stale" : "unavailable");
                    setProfileStatus(classifyHomepageFailure(response.status, body));
                    return;
                }
                setPlanContext(body.plan, body.features);
                setUserData({
                    user: body.user || {},
                    employee: body.employee || {},
                    leave_balance: body.leave_balance || {},
                    managers: {
                        l1: body.managers?.l1 || null,
                        l2: body.managers?.l2 || null,
                        l3: body.managers?.l3 || null,
                    },
                    plan: body.plan || 'essential',
                    plan_label: body.plan_label || '',
                    features: body.features || [],
                    profile_gaps: body.profile_gaps || [],
                });
                setShellStatus("ok");
                const gaps = deriveProfileGaps(body);
                setProfileStatus(
                    gaps.length
                        ? {
                            kind: "incomplete",
                            code: "PROFILE_INCOMPLETE",
                            contact: "hr",
                            title: "Your profile is incomplete",
                            reason: "Your login works, but some employee details are not set up yet.",
                            nextStep: "Contact HR to complete these fields. This is not a system outage.",
                            gaps,
                        }
                        : { kind: "ok" }
                );
                lastFetchedAtRef.current = Date.now();
            } catch (err) {
                console.error("User Context Fetch error:", err);
                setShellStatus(lastFetchedAtRef.current > 0 ? "stale" : "unavailable");
                const jwtType = empTypeFromToken(getAccessToken());
                if (jwtType) {
                    setUserData((prev) => ({
                        ...prev,
                        user: {
                            ...(prev.user || {}),
                            emp_type: prev.user?.emp_type || jwtType,
                        },
                    }));
                }
                if (isLikelyNetworkError(err)) {
                    setProfileStatus(classifyHomepageFailure(0, { error_code: "NETWORK_ERROR" }));
                } else {
                    setProfileStatus((prev) => (
                        prev?.kind === "load_failed" ? prev : classifyHomepageFailure(0, {})
                    ));
                }
            } finally {
                setLoadingUser(false);
                inFlightRef.current = null;
            }
        })();

        inFlightRef.current = run;
        return run;
    }, []);

    const bumpPhotoVersion = useCallback(() => {
        setPhotoVersion((v) => v + 1);
    }, []);

    useEffect(() => {
        fetchCoreUserData({ force: true });
    }, [fetchCoreUserData]);

    const employeeId = userData.user?.id;
    useEffect(() => {
        if (!employeeId) return undefined;
        let controller;
        const refreshAccess = async () => {
            const token = getAccessToken();
            if (document.visibilityState === 'hidden' || controller) return;
            controller = new AbortController();
            try {
                const response = await fetch(`${API_BASE_URL}/employee/module-access`, {
                    credentials: 'include',
                    headers: token ? { Authorization: `Bearer ${token}` } : {},
                    signal: controller.signal,
                });
                if (!response.ok) return;
                const { module_access, admin_view_only, company_admin_manage, is_platform_super_admin, emp_type } = await response.json();
                if (!module_access || getAccessToken() !== token) return;
                setUserData((current) => {
                    if (current.user?.id !== employeeId || (
                        current.user.admin_view_only === admin_view_only &&
                        current.user.company_admin_manage === company_admin_manage &&
                        current.user.is_platform_super_admin === is_platform_super_admin &&
                        (emp_type === undefined || current.user.emp_type === emp_type) &&
                        Object.entries(module_access).every(([key, value]) => current.user.module_access?.[key] === value)
                    )) return current;
                    return { ...current, user: { ...current.user, module_access, admin_view_only, company_admin_manage, is_platform_super_admin, emp_type: emp_type === undefined ? current.user.emp_type : emp_type } };
                });
            } catch {
                // Module APIs check current permissions independently of this menu refresh.
            } finally {
                controller = undefined;
            }
        };
        void refreshAccess();
        const timer = window.setInterval(refreshAccess, 30_000);
        window.addEventListener('focus', refreshAccess);
        document.addEventListener('visibilitychange', refreshAccess);
        return () => {
            window.clearInterval(timer);
            window.removeEventListener('focus', refreshAccess);
            document.removeEventListener('visibilitychange', refreshAccess);
            controller?.abort();
        };
    }, [employeeId]);

    const value = useMemo(() => ({
        userData,
        loadingUser,
        profileStatus,
        shellStatus,
        refreshUserData: fetchCoreUserData,
        setSignedInUser,
        photoVersion,
        bumpPhotoVersion,
    }), [userData, loadingUser, profileStatus, shellStatus, fetchCoreUserData, setSignedInUser, photoVersion, bumpPhotoVersion]);

    return (
        <UserContext.Provider value={value}>
            {children}
        </UserContext.Provider>
    );
};
