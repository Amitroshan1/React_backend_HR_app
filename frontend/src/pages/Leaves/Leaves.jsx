import React, { useState, useMemo, useCallback, useEffect, useRef } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { FiSun, FiStar, FiRefreshCw, FiPlus } from 'react-icons/fi';
import { ApplyLeaveModal } from './ApplyLeaveModal';
import { AttendanceChanges, ChangeRequestDialog } from '../Attendance/AttendanceChanges';
import './Leaves.css';
import { useUser } from '../../components/layout/UserContext';
import { useRefreshOnNavigate } from '../../hooks/useRefreshOnNavigate';
import { formatDate } from '../../utils/dateFormat';
import { getAccessToken } from "../../utils/authSession";
import { formatLeaveDays, isLikelyNetworkError, parseLeaveDays } from "../../utils/networkStatus";
import { useNetworkOnline } from "../../hooks/useNetworkOnline";

const API_BASE_URL = "/api/leave";

const MONTH_OPTIONS = [
    { value: 1, label: "January" },
    { value: 2, label: "February" },
    { value: 3, label: "March" },
    { value: 4, label: "April" },
    { value: 5, label: "May" },
    { value: 6, label: "June" },
    { value: 7, label: "July" },
    { value: 8, label: "August" },
    { value: 9, label: "September" },
    { value: 10, label: "October" },
    { value: 11, label: "November" },
    { value: 12, label: "December" },
];

export const Leaves= () => {
    const navigate = useNavigate();
    const { userData, refreshUserData, shellStatus } = useUser();
    const online = useNetworkOnline();
    const [requests, setRequests] = useState([]);
    const [isModalOpen, setIsModalOpen] = useState(false);
    const [loadingRequests, setLoadingRequests] = useState(true);
    const [period, setPeriod] = useSearchParams();
    const filterYear = period.get("year") || "";
    const filterMonth = period.get("month") || "";
    const [yearBounds, setYearBounds] = useState(null);
    const [usage, setUsage] = useState(null);
    const [requestsError, setRequestsError] = useState(false);
    const [cancellingId, setCancellingId] = useState(null);
    const [changeSource, setChangeSource] = useState(null);
    const requestController = useRef(null);
    const currentYear = new Date().getFullYear();
    const [firstYear, lastYear] = yearBounds || [currentYear, currentYear];
    const yearOptions = Array.from({ length: lastYear - firstYear + 1 }, (_, index) => lastYear - index);

    const handleFilterYearChange = (year) => {
        setPeriod(year ? { year } : {}, { replace: true });
    };

    const clearHistoryFilters = () => {
        setPeriod({}, { replace: true });
    };

    const stats = useMemo(() => {
        const lb = userData.leave_balance || {};
        const remainingPl = parseLeaveDays(lb.pl);
        const remainingCl = parseLeaveDays(lb.cl);
        const remainingComp = parseLeaveDays(lb.comp);
        const totalPl = parseLeaveDays(lb.total_pl);
        const totalCl = parseLeaveDays(lb.total_cl);
        const usedCasual = parseLeaveDays(lb.used_cl);
        const usedPrivilege = parseLeaveDays(lb.used_pl);
        const usedComp = parseLeaveDays(lb.used_comp);
        const balancesMissing = remainingPl == null && remainingCl == null && remainingComp == null;
        const unavailable = shellStatus === "unavailable" || balancesMissing;
        const staleNote = shellStatus === "stale" ? " · last loaded (offline)" : "";

        const clSub = unavailable
            ? "Leave balance unavailable"
            : `Total ${formatLeaveDays(totalCl)}, Used ${formatLeaveDays(usedCasual)}${staleNote}`;
        const plSub = unavailable
            ? "Leave balance unavailable"
            : `Total ${formatLeaveDays(totalPl)}, Used ${formatLeaveDays(usedPrivilege)}${staleNote}`;
        const compSubtext = unavailable
            ? "Leave balance unavailable"
            : remainingComp > 0
                ? `Available now · each valid 30 days${staleNote}`
                : usedComp > 0
                    ? `Used ${formatLeaveDays(usedComp)} · no active comp-off${staleNote}`
                    : `Earned on Sundays · valid 30 days${staleNote}`;

        return [
            {
                type: "Casual Leave",
                value: formatLeaveDays(remainingCl),
                subtext: clSub,
                icon: <FiSun size={22} />,
                colorClass: "green-card",
            },
            {
                type: "Privilege Leave",
                value: formatLeaveDays(remainingPl),
                subtext: plSub,
                icon: <FiStar size={22} />,
                colorClass: "blue-card",
            },
            {
                type: "Compensatory Leave",
                value: formatLeaveDays(remainingComp),
                subtext: `${compSubtext}${unavailable ? "" : " · tap for details"}`,
                icon: <FiRefreshCw size={22} />,
                colorClass: "orange-card",
                clickable: !unavailable,
                onClick: () => navigate("/leaves/comp-off"),
            },
        ];
    }, [userData.leave_balance, navigate, shellStatus]);

    const fetchLeaveRequests = useCallback(async () => {
        requestController.current?.abort();
        const controller = new AbortController();
        requestController.current = controller;
        setLoadingRequests(true);
        setRequestsError(false);
        try {
            const token = getAccessToken();
            const response = await fetch(`${API_BASE_URL}/LeaveDetails?${period}`, {
                headers: token ? { Authorization: `Bearer ${token}` } : {},
                signal: controller.signal,
            });
            if (!response.ok) throw new Error("Leave history could not be loaded");
            const result = await response.json();
            if (controller.signal.aborted) return;
            setRequests(result.applications.map(app => ({
                id: app.id, type: app.leave_type, from: app.start_date, to: app.end_date,
                paidDays: app.deducted_days ?? 0, unpaidDays: app.extra_days ?? 0,
                status: app.status || "Pending", reason: app.reason || "",
            })));
            setYearBounds(result.history_year_bounds);
            setUsage(result.usage);
        } catch {
            if (!controller.signal.aborted) {
                setRequests([]);
                setRequestsError(true);
            }
        } finally {
            if (!controller.signal.aborted) setLoadingRequests(false);
        }
    }, [period]);

    useEffect(() => () => requestController.current?.abort(), []);

    useRefreshOnNavigate(() => {
        fetchLeaveRequests();
        refreshUserData({ force: false });
    });

    useEffect(() => {
        const onLeaveDataChanged = () => {
            fetchLeaveRequests();
            refreshUserData({ force: true });
        };
        window.addEventListener('leaveApplied', onLeaveDataChanged);
        window.addEventListener('leaveDataUpdated', onLeaveDataChanged);
        return () => {
            window.removeEventListener('leaveApplied', onLeaveDataChanged);
            window.removeEventListener('leaveDataUpdated', onLeaveDataChanged);
        };
    }, [fetchLeaveRequests, refreshUserData]);

    useEffect(() => {
        const onFocus = () => refreshUserData({ force: false });
        window.addEventListener('focus', onFocus);
        return () => window.removeEventListener('focus', onFocus);
    }, [refreshUserData]);

    const handleOpenApplyModal = useCallback(async () => {
        if (!online) {
            alert("You’re offline. Reconnect to apply leave.");
            return;
        }
        await Promise.all([fetchLeaveRequests(), refreshUserData({ force: true })]);
        setIsModalOpen(true);
    }, [refreshUserData, online]);

    const handleCancelLeave = async (request) => {
        if (!request?.id || request.status !== "Pending") return;
        if (!window.confirm("Cancel this pending leave request?")) return;

        const token = getAccessToken();
        if (!token) {
            alert("Please log in again");
            return;
        }

        setCancellingId(request.id);
        try {
            const response = await fetch(`${API_BASE_URL}/requests/${request.id}/cancel`, {
                method: "POST",
                headers: { Authorization: `Bearer ${token}` },
            });
            const result = await response.json().catch(() => ({}));
            if (!response.ok || !result.success) {
                alert(result.message || "Failed to cancel leave request");
                return;
            }
            await fetchLeaveRequests();
            await refreshUserData({ force: true });
            window.dispatchEvent(new CustomEvent("leaveDataUpdated"));
            alert("Leave request cancelled.");
        } catch (err) {
            console.error("Error cancelling leave:", err);
            alert(isLikelyNetworkError(err)
                ? "You’re offline. Reconnect and try again."
                : "Failed to cancel leave request. Please try again.");
        } finally {
            setCancellingId(null);
        }
    };

    const handleLeaveSubmit = async (requestData) => {
        const token = getAccessToken();
        if (!token) {
            alert("Please login again");
            return false; // Return false to prevent modal from closing
        }

        try {
            // Map frontend leave types to backend format
            let backendLeaveType = requestData.leaveType;
            if (requestData.leaveType === 'Casual Leave' && requestData.calculatedDays === 0.5) {
                backendLeaveType = 'Half Day Leave';
            }
            // Optional Leave is now supported - no special mapping needed

            const requestPayload = {
                leave_type: backendLeaveType,
                start_date: requestData.fromDate,
                end_date: requestData.toDate,
                reason: requestData.reason
            };
            
            console.log("Submitting leave application:", requestPayload); // Debug log
            
            const response = await fetch(`${API_BASE_URL}/apply`, {
                method: 'POST',
                headers: {
                    'Authorization': `Bearer ${token}`,
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify(requestPayload)
            });

            const result = await response.json();

            if (!response.ok && result.wfh_conflict?.status === "Approved") {
                const overlap = result.wfh_conflict;
                setChangeSource({
                    id: overlap.id,
                    kind: "wfh",
                    from: overlap.start_date,
                    to: overlap.end_date,
                    day: requestData.fromDate > overlap.start_date ? requestData.fromDate : overlap.start_date,
                    leave_type: backendLeaveType,
                    reason: requestData.reason,
                });
                return true;
            }
            if (!response.ok) {
                alert(result.message || "Failed to apply leave");
                return false; // Return false to prevent modal from closing
            }

            if (result.success) {
                console.log("Leave applied successfully:", result); // Debug log
                // Refresh leave requests list and user data (to update balances)
                // Add small delay to ensure DB commit is complete
                await new Promise(resolve => setTimeout(resolve, 500));
                await fetchLeaveRequests();
                await refreshUserData({ force: true });
                // Notify attendance page to refresh
                window.dispatchEvent(new CustomEvent('leaveApplied'));
                alert("Leave applied successfully!");
                return true; // Return true to allow modal to close
            } else {
                console.error("Leave application failed:", result); // Debug log
            }
            return false;
        } catch (err) {
            console.error("Error applying leave:", err);
            alert(isLikelyNetworkError(err)
                ? "You’re offline. Reconnect and try again."
                : "Failed to apply leave. Please try again.");
            return false; // Return false to prevent modal from closing
        }
    };

    return (
        <div className="leave-dashboard-container">
            {/* <h1 className="page-title-leave">Leave Management</h1> */}

            <div className="summary-cards-grid-leave">
                {stats.map((item, index) => (
                    <div
                        key={index}
                        className={`summary-card-leave ${item.colorClass}${item.clickable ? ' summary-card-leave--clickable' : ''}`}
                        role={item.clickable ? 'button' : undefined}
                        tabIndex={item.clickable ? 0 : undefined}
                        onClick={item.clickable ? item.onClick : undefined}
                        onKeyDown={item.clickable ? (e) => {
                            if (e.key === 'Enter' || e.key === ' ') {
                                e.preventDefault();
                                item.onClick?.();
                            }
                        } : undefined}
                        aria-label={item.clickable ? `${item.type} details` : undefined}
                    >
                        <div className="summary-content-leave">
                            <p className="summary-value-leave">{item.value}</p> 
                            <p className="summary-label-leave">{item.type}</p>
                            <p className="summary-subtext-leave">{item.subtext}</p> 
                        </div>
                        <div className="summary-icon-leave">{item.icon}</div>
                    </div>
                ))}
            </div>

            <div className="leave-requests-card">
                <div className="requests-header-row">
                    <h2 className="section-title-leave">Leave Requests</h2>
                    <div className="requests-header-actions">
                        <div className="leave-history-filters" aria-label="Filter leave history">
                            <select
                                className="leave-history-filter-select"
                                value={filterYear}
                                onChange={(e) => handleFilterYearChange(e.target.value)}
                                aria-label="Filter by year"
                            >
                                <option value="">Recent</option>
                                {yearOptions.map((year) => (
                                    <option key={year} value={year}>{year}</option>
                                ))}
                            </select>
                            <select
                                className="leave-history-filter-select"
                                value={filterMonth}
                                onChange={(e) => setPeriod(e.target.value ? { year: filterYear, month: e.target.value } : { year: filterYear }, { replace: true })}
                                disabled={!filterYear}
                                aria-label="Filter by month"
                            >
                                <option value="">All months</option>
                                {MONTH_OPTIONS.map((month) => (
                                    <option key={month.value} value={month.value}>{month.label}</option>
                                ))}
                            </select>
                            {filterYear && (
                                <button
                                    type="button"
                                    className="leave-history-filter-clear"
                                    onClick={clearHistoryFilters}
                                >
                                    Clear
                                </button>
                            )}
                        </div>
                        <button
                            className="apply-leave-button"
                            onClick={handleOpenApplyModal}
                            disabled={!online}
                            title={!online ? "Reconnect to apply leave" : undefined}
                        >
                            <FiPlus /> Apply Leave
                        </button>
                    </div>
                </div>
                {!loadingRequests && requests.length > 0 && (
                    <p className="leave-history-summary">Showing the {requests.length} most recent {requests.length === 1 ? "request" : "requests"}{filterYear ? " for the selected period" : ""}.</p>
                )}
                <div className="leave-table-container">
                    {loadingRequests ? (
                        <p role="status">Loading requests…</p>
                    ) : requestsError ? (
                        <p role="alert">Leave history could not be loaded. <button type="button" onClick={fetchLeaveRequests}>Retry</button></p>
                    ) : requests.length === 0 ? (
                        <p>No leave requests found{filterYear ? " for the selected period" : ""}.</p>
                    ) : (
                        <table className="leave-requests-table">
                            <thead>
                                <tr>
                                    <th>TYPE</th>
                                    <th>FROM</th>
                                    <th>TO</th>
                                    <th>PAID DAYS</th>
                                    <th>UNPAID LEAVE DAYS</th>
                                    <th>STATUS</th>
                                    <th>ACTIONS</th>
                                </tr>
                            </thead>
                            <tbody>
                                {requests.map((request) => (
                                    <tr key={request.id}>
                                        <td>{request.type}</td>
                                        <td>{formatDate(request.from)}</td>
                                        <td>{formatDate(request.to)}</td>
                                        <td className="days-col paid-days-col">{formatLeaveDays(request.paidDays)}</td>
                                        <td className="days-col unpaid-days-col">{formatLeaveDays(request.unpaidDays)}</td>
                                        <td>
                                            <span className={`status-badge status-${request.status.toLowerCase()}`}>
                                                {request.status}
                                            </span>
                                        </td>
                                        <td className="leave-actions-col">
                                            <Link className="request-details-link" to={`/leaves/${request.id}?${period}`}>View details</Link>
                                            {request.status === "Pending" ? (
                                                <button
                                                    type="button"
                                                    className="leave-cancel-btn"
                                                    onClick={() => handleCancelLeave(request)}
                                                    disabled={cancellingId === request.id}
                                                >
                                                    {cancellingId === request.id ? "Cancelling..." : "Cancel"}
                                                </button>
                                            ) : null}
                                            {["Pending", "L1 Approved", "Approved"].includes(request.status) && (
                                                <button type="button" className="leave-cancel-btn"
                                                    onClick={() => setChangeSource({ ...request, kind: "leave" })}>
                                                    Request change
                                                </button>
                                            )}
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    )}
                </div>
            </div>
            
            {changeSource && (
                <ChangeRequestDialog
                    source={changeSource}
                    onClose={() => setChangeSource(null)}
                    onSubmitted={() => { setChangeSource(null); fetchLeaveRequests(); }}
                />
            )}
            <AttendanceChanges kind="leave" onUpdated={fetchLeaveRequests} />
            <ApplyLeaveModal
                isOpen={isModalOpen}
                onClose={() => setIsModalOpen(false)}
                onSubmit={handleLeaveSubmit}
                usage={usage}
            />
        </div>
    );
};