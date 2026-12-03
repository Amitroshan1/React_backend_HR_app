import React, { useState, useMemo, useCallback, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { FiSun, FiStar, FiRefreshCw, FiPlus } from 'react-icons/fi';
import { ApplyLeaveModal } from './ApplyLeaveModal';
import { AttendanceChanges } from '../Attendance/AttendanceChanges';
import './Leaves.css';
import { useUser } from '../../components/layout/UserContext';
import { useRefreshOnNavigate } from '../../hooks/useRefreshOnNavigate';
import { formatDate } from '../../utils/dateFormat';
import { getAccessToken } from "../../utils/authSession";
import { formatLeaveDays, isLikelyNetworkError, parseLeaveDays } from "../../utils/networkStatus";
import { useNetworkOnline } from "../../hooks/useNetworkOnline";

const API_BASE_URL = "/api/leave";
const RECENT_HISTORY_LIMIT = 10;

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

const padMonth = (month) => String(month).padStart(2, "0");

const monthBounds = (year, month) => {
    const lastDay = new Date(year, month, 0).getDate();
    return {
        start: `${year}-${padMonth(month)}-01`,
        end: `${year}-${padMonth(month)}-${String(lastDay).padStart(2, "0")}`,
    };
};

const leaveOverlapsRange = (request, rangeStart, rangeEnd) => {
    if (!request?.from || !request?.to) return false;
    return request.from <= rangeEnd && request.to >= rangeStart;
};

const leaveMatchesFilter = (request, filterYear, filterMonth) => {
    if (!filterYear) return true;
    if (filterMonth) {
        const { start, end } = monthBounds(filterYear, filterMonth);
        return leaveOverlapsRange(request, start, end);
    }
    return leaveOverlapsRange(request, `${filterYear}-01-01`, `${filterYear}-12-31`);
};

export const Leaves= () => {
    const navigate = useNavigate();
    const { userData, refreshUserData, shellStatus } = useUser();
    const online = useNetworkOnline();
    const [requests, setRequests] = useState([]);
    const [isModalOpen, setIsModalOpen] = useState(false);
    const [loadingRequests, setLoadingRequests] = useState(true);
    const [filterYear, setFilterYear] = useState("");
    const [filterMonth, setFilterMonth] = useState("");
    const [cancellingId, setCancellingId] = useState(null);
    const [changeSource, setChangeSource] = useState(null);

    const isFilterActive = Boolean(filterYear);

    const yearOptions = useMemo(() => {
        const currentYear = new Date().getFullYear();
        const yearsFromData = requests.flatMap((req) => {
            const fromYear = req.from ? Number(req.from.slice(0, 4)) : NaN;
            const toYear = req.to ? Number(req.to.slice(0, 4)) : NaN;
            return [fromYear, toYear].filter((y) => Number.isFinite(y));
        });
        const minYear = yearsFromData.length
            ? Math.min(...yearsFromData, currentYear)
            : currentYear;
        const options = [];
        for (let y = currentYear; y >= minYear; y -= 1) {
            options.push(y);
        }
        return options;
    }, [requests]);

    const filteredRequests = useMemo(() => {
        if (!isFilterActive) return requests;
        return requests.filter((req) => leaveMatchesFilter(req, Number(filterYear), filterMonth ? Number(filterMonth) : null));
    }, [requests, isFilterActive, filterYear, filterMonth]);

    const visibleRequests = useMemo(() => {
        if (!isFilterActive) return requests.slice(0, RECENT_HISTORY_LIMIT);
        return filteredRequests;
    }, [requests, isFilterActive, filteredRequests]);

    const historySummary = useMemo(() => {
        const total = requests.length;
        if (!total) return "";

        if (!isFilterActive) {
            const shown = Math.min(total, RECENT_HISTORY_LIMIT);
            if (total <= RECENT_HISTORY_LIMIT) {
                return `Showing all ${total} request${total === 1 ? "" : "s"}.`;
            }
            return `Showing ${shown} most recent of ${total} total. Use month/year filters to view older requests.`;
        }

        const monthLabel = filterMonth
            ? MONTH_OPTIONS.find((m) => m.value === Number(filterMonth))?.label
            : null;
        const periodLabel = monthLabel
            ? `${monthLabel} ${filterYear}`
            : String(filterYear);

        if (!filteredRequests.length) {
            return `No leave requests in ${periodLabel}.`;
        }
        return `Showing ${filteredRequests.length} request${filteredRequests.length === 1 ? "" : "s"} for ${periodLabel} (${total} total).`;
    }, [requests.length, isFilterActive, filterYear, filterMonth, filteredRequests.length]);

    const handleFilterYearChange = (value) => {
        setFilterYear(value);
        if (!value) setFilterMonth("");
    };

    const clearHistoryFilters = () => {
        setFilterYear("");
        setFilterMonth("");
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

    // Fetch leave requests from backend
    const fetchLeaveRequests = async () => {
        const token = getAccessToken();
        if (!token) {
            setLoadingRequests(false);
            return;
        }

        try {
            const response = await fetch(`${API_BASE_URL}/LeaveDetails`, {
                method: 'GET',
                headers: { 'Authorization': `Bearer ${token}` }
            });

            if (!response.ok) {
                const errorText = await response.text();
                console.error("API Error Response:", errorText);
                throw new Error(`Failed to fetch leave requests: ${response.status}`);
            }

            const result = await response.json();
            console.log("Leave Details API Response:", result); // Debug log

            if (result.success) {
                if (result.applications && Array.isArray(result.applications)) {
                    // Transform backend format to frontend format
                    const formattedRequests = result.applications.map(app => ({
                        id: app.id,
                        type: app.leave_type || 'Unknown',
                        from: app.start_date || '',
                        to: app.end_date || '',
                        paidDays: app.deducted_days ?? 0,
                        unpaidDays: app.extra_days ?? 0,
                        reason: app.reason || '',
                        status: app.status || 'Pending'
                    }));
                    console.log("Formatted Requests:", formattedRequests); // Debug log
                    setRequests(formattedRequests);
                } else {
                    console.warn("No applications array in response:", result);
                    setRequests([]);
                }
            } else {
                console.error("API returned success=false:", result.message);
                setRequests([]);
            }
        } catch (err) {
            console.error("Error fetching leave requests:", err);
            setRequests([]);
        } finally {
            setLoadingRequests(false);
        }
    };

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
    }, [refreshUserData]);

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
                                onChange={(e) => setFilterMonth(e.target.value)}
                                disabled={!filterYear}
                                aria-label="Filter by month"
                            >
                                <option value="">All months</option>
                                {MONTH_OPTIONS.map((month) => (
                                    <option key={month.value} value={month.value}>{month.label}</option>
                                ))}
                            </select>
                            {isFilterActive && (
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
                {!loadingRequests && historySummary && (
                    <p className="leave-history-summary">{historySummary}</p>
                )}
                <div className="leave-table-container">
                    {loadingRequests ? (
                        <p style={{ textAlign: 'center', padding: '20px' }}>Loading leave requests...</p>
                    ) : requests.length === 0 ? (
                        <p style={{ textAlign: 'center', padding: '20px', color: '#666' }}>
                            No leave requests found. Click "Apply Leave" to submit a new request.
                        </p>
                    ) : visibleRequests.length === 0 ? (
                        <p style={{ textAlign: 'center', padding: '20px', color: '#666' }}>
                            No leave requests match the selected period.
                        </p>
                    ) : (
                        <table className="leave-requests-table">
                            <thead>
                                <tr>
                                    <th>TYPE</th>
                                    <th>FROM</th>
                                    <th>TO</th>
                                    <th>PAID DAYS</th>
                                    <th>UNPAID LEAVE DAYS</th>
                                    <th>REASON</th>
                                    <th>STATUS</th>
                                    <th>ACTIONS</th>
                                </tr>
                            </thead>
                            <tbody>
                                {visibleRequests.map((request) => (
                                    <tr key={request.id}>
                                        <td>{request.type}</td>
                                        <td>{formatDate(request.from)}</td>
                                        <td>{formatDate(request.to)}</td>
                                        <td className="days-col paid-days-col">{formatLeaveDays(request.paidDays)}</td>
                                        <td className="days-col unpaid-days-col">{formatLeaveDays(request.unpaidDays)}</td>
                                        <td className="reason-col" title={request.reason}>
                                            {request.reason}
                                        </td>
                                        <td>
                                            <span className={`status-badge status-${request.status.toLowerCase()}`}>
                                                {request.status}
                                            </span>
                                        </td>
                                        <td className="leave-actions-col">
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
            
            <AttendanceChanges kind="leave" source={changeSource} onClose={() => setChangeSource(null)}
                onUpdated={fetchLeaveRequests} />
            <ApplyLeaveModal
                isOpen={isModalOpen}
                onClose={() => setIsModalOpen(false)}
                onSubmit={handleLeaveSubmit}
                initialRequests={requests}
            />
        </div>
    );
};