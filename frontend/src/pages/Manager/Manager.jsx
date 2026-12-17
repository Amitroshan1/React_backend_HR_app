import { useState, useEffect, useRef, useCallback } from "react";
import { useLocation } from "react-router-dom";
import { CalendarCheck, CalendarDays, ClipboardCheck, FileBadge, GraduationCap, House, Inbox, LogOut, Package, Receipt, TimerReset } from "lucide-react";
import { LeaveRequests } from "./comps/LeaveRequests/LeaveRequests";
import { ClaimRequests } from "./comps/LeaveRequests/ClaimRequests";
import { WFHRequests } from "./comps/LeaveRequests/WFHRequests";
import { ResignationRequests } from "./comps/LeaveRequests/ResignationRequests";
import { NocRequests } from "./comps/LeaveRequests/NocRequests";
import { PurchaseRequests } from "./comps/LeaveRequests/PurchaseRequests";
import { ManagerPerformanceReviews } from "./ManagerPerformanceReviews";
import { ManagerProbationReviews } from "./ManagerProbationReviews";
import { AttendanceChanges } from "../Attendance/AttendanceChanges";
import { ManagerTeamAttendance } from "./ManagerTeamAttendance";
import { ManagerProfileCard } from "./comps/ManagerProfileCard/ManagerProfileCard";
import { fetchPendingCounts, fetchManagerProfile, fetchPendingPerformanceReviewsCount, fetchPendingProbationReviewsCount } from "./api";
import { managerCanViewNhqEngineeringTeamAttendance } from "./managerTeamAttendanceEligibility";
import "./Manager.css";
import { usePersistedView } from "../../hooks/usePersistedView";
import { useRefreshOnNavigate } from "../../hooks/useRefreshOnNavigate";

const DECISION_FILTERS = ["All", "Pending", "Approved", "Rejected"];
const TIME_OFF_FILTERS = [...DECISION_FILTERS, "Greyed Out"];
const APPROVAL_TABS = [
  { key: "leave", label: "Leave", title: "Leave requests", countKey: "leave", icon: CalendarDays, filters: TIME_OFF_FILTERS },
  { key: "wfh", label: "Work From Home", title: "Work from home requests", countKey: "wfh", icon: House, filters: TIME_OFF_FILTERS },
  { key: "claims", label: "Claims", title: "Expense claims", countKey: "claim", icon: Receipt, filters: [...DECISION_FILTERS, "Partially Approved"] },
  { key: "resignation", label: "Resignation", title: "Resignation requests", countKey: "resignation", icon: LogOut, filters: DECISION_FILTERS },
  { key: "noc", label: "NOC Requests", title: "NOC requests", countKey: "noc", icon: FileBadge, filters: DECISION_FILTERS },
  { key: "purchase", label: "Purchase", title: "Pending purchase requests", countKey: "purchase", icon: Package },
];
const TEAM_TABS = [
  { key: "performance", label: "Performance", countKey: "performance", icon: ClipboardCheck },
  { key: "probation", label: "Probation", countKey: "probation", icon: GraduationCap },
  { key: "attendance-changes", label: "Attendance Changes", title: "Attendance change approvals", countKey: "attendance_changes", icon: TimerReset, filters: DECISION_FILTERS },
  { key: "attendance", label: "Attendance", title: "Team attendance", icon: CalendarCheck },
];
const MANAGER_TABS = [...APPROVAL_TABS, ...TEAM_TABS].map((tab) => tab.key);

export const Manager = () => {
  const location = useLocation();
  const [activeTab, setActiveTab] = usePersistedView({
    storageKey: "manager_active_tab",
    defaultView: "leave",
    validViews: MANAGER_TABS,
    syncUrl: false,
  });
  const [statusFilter, setStatusFilter] = useState("All");
  const [updateSignal, setUpdateSignal] = useState(null);
  const [counts, setCounts] = useState({});
  const [pendingPerformanceCount, setPendingPerformanceCount] = useState(null);
  const [probationCount, setProbationCount] = useState(null);
  const [managerProfile, setManagerProfile] = useState(null);
  const [profileLoading, setProfileLoading] = useState(true);
  const [countsLoaded, setCountsLoaded] = useState(false);
  const [performanceCountLoaded, setPerformanceCountLoaded] = useState(false);
  const [probationCountLoaded, setProbationCountLoaded] = useState(false);
  const defaultTabApplied = useRef(false);
  const countsRequest = useRef(0);

  const reloadCounts = useCallback(async () => {
    const requestId = ++countsRequest.current;
    try {
      const pending = await fetchPendingCounts();
      if (requestId === countsRequest.current) setCounts(pending);
    } catch (error) {
      console.error("Manager counts load error:", error);
    } finally {
      if (requestId === countsRequest.current) setCountsLoaded(true);
    }
  }, []);

  useEffect(() => {
    if (location.state?.notificationTab === "attendance-changes") {
      setActiveTab("attendance-changes");
      setStatusFilter("All");
    }
    if (location.state?.updatedId && location.state?.newStatus) {
      setUpdateSignal({
        id: location.state.updatedId,
        status: location.state.newStatus,
      });
    }
  }, [location.state, setActiveTab]);

  const reviewRequest = useRef(0);
  const reloadReviews = useCallback(() => {
    const requestId = ++reviewRequest.current;
    const refresh = async (fetchCount, setCount, setLoaded) => {
      try {
        const count = await fetchCount();
        if (requestId === reviewRequest.current) setCount(count);
      } catch (error) {
        console.error("Review count error", error);
      } finally {
        if (requestId === reviewRequest.current) setLoaded(true);
      }
    };
    void refresh(fetchPendingPerformanceReviewsCount, setPendingPerformanceCount, setPerformanceCountLoaded);
    void refresh(fetchPendingProbationReviewsCount, setProbationCount, setProbationCountLoaded);
  }, []);

  useRefreshOnNavigate(() => {
    reloadReviews();
    reloadCounts();
  }, []);

  useEffect(() => {
    const refreshVisibleCounts = () => {
      if (document.visibilityState === "visible") {
        void reloadCounts();
        reloadReviews();
      }
    };
    const timer = window.setInterval(refreshVisibleCounts, 30000);
    document.addEventListener("visibilitychange", refreshVisibleCounts);
    return () => {
      reviewRequest.current += 1;
      countsRequest.current += 1;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refreshVisibleCounts);
    };
  }, [reloadCounts, reloadReviews]);

  useRefreshOnNavigate(() => {
    (async () => {
      try {
        const profile = await fetchManagerProfile();
        setManagerProfile(profile);
      } catch (error) {
        console.error("Manager profile error:", error);
      } finally {
        setProfileLoading(false);
      }
    })();
  }, []);

  const showTeamAttendance =
    !profileLoading && managerCanViewNhqEngineeringTeamAttendance(managerProfile?.scope);

  useEffect(() => {
    if (!profileLoading && !showTeamAttendance && activeTab === "attendance") {
      setActiveTab("leave");
    }
  }, [profileLoading, showTeamAttendance, activeTab, setActiveTab]);

  useEffect(() => {
    if (!countsLoaded || !performanceCountLoaded || !probationCountLoaded || defaultTabApplied.current) return;
    defaultTabApplied.current = true;
    try {
      const saved = localStorage.getItem("manager_active_tab");
      if (saved && MANAGER_TABS.includes(saved)) return;
    } catch {
      /* ignore */
    }
    const pendingApproval = APPROVAL_TABS.find(({ countKey }) => counts[countKey] > 0);
    if (pendingApproval) setActiveTab(pendingApproval.key);
    else if (pendingPerformanceCount > 0) setActiveTab("performance");
    else if (probationCount > 0) setActiveTab("probation");
  }, [countsLoaded, performanceCountLoaded, probationCountLoaded, counts, pendingPerformanceCount, probationCount, setActiveTab]);

  const getCount = (countKey) => {
    if (countKey === "performance") return pendingPerformanceCount;
    if (countKey === "probation") return probationCount;
    return counts[countKey] ?? null;
  };

  const tabGroups = [
    { label: "Requests", tabs: APPROVAL_TABS },
    { label: "Reviews and attendance", tabs: TEAM_TABS.filter(({ key }) => key !== "attendance" || showTeamAttendance) },
  ];
  const currentTab = tabGroups.flatMap(({ tabs }) => tabs).find(({ key }) => key === activeTab) || APPROVAL_TABS[0];
  const pendingCount = getCount(currentTab.countKey);
  const approvalCounts = [...APPROVAL_TABS.map(({ countKey }) => getCount(countKey)), getCount("attendance_changes")];
  const pendingApprovals = approvalCounts.every(Number.isFinite)
    ? approvalCounts.reduce((total, count) => total + count, 0)
    : null;

  const selectTab = (key) => {
    setStatusFilter("All");
    setActiveTab(key);
  };

  const handleTabKeys = (event) => {
    const tabs = Array.from(event.currentTarget.querySelectorAll('[role="tab"]'));
    const index = tabs.indexOf(event.target);
    if (index < 0) return;
    let next;
    switch (event.key) {
      case "ArrowUp":
      case "ArrowLeft": next = (index - 1 + tabs.length) % tabs.length; break;
      case "ArrowDown":
      case "ArrowRight": next = (index + 1) % tabs.length; break;
      case "Home": next = 0; break;
      case "End": next = tabs.length - 1; break;
      default: return;
    }
    event.preventDefault();
    tabs[next].focus();
    tabs[next].click();
  };

  const renderTabContent = () => {
    const panelProps = {
      updateSignal,
      statusFilter: statusFilter,
      onRequestUpdated: reloadCounts,
    };
    switch (currentTab.key) {
      case "claims":
      case "claim":
        return <ClaimRequests {...panelProps} />;
      case "wfh":
        return <WFHRequests {...panelProps} />;
      case "resignation":
        return <ResignationRequests {...panelProps} />;
      case "noc":
        return <NocRequests {...panelProps} />;
      case "purchase":
        return <PurchaseRequests {...panelProps} />;
      case "performance":
        return <ManagerPerformanceReviews onReviewed={reloadReviews} />;
      case "probation":
        return <ManagerProbationReviews onReviewed={reloadReviews} />;
      case "attendance-changes":
        return <AttendanceChanges manager statusFilter={statusFilter} updateSignal={updateSignal} onUpdated={reloadCounts} />;
      case "attendance":
        return <ManagerTeamAttendance scope={managerProfile?.scope} />;
      case "leave":
      default:
        return <LeaveRequests {...panelProps} />;
    }
  };

  return (
    <div className="manager-dashboard-wrapper">
      <header className="manager-workspace-header">
        <h1>Manager workspace</h1>
      </header>
      <div className="manager-overview">
        <ManagerProfileCard profile={managerProfile} loading={profileLoading} />
        <dl className="manager-overview-counts" aria-label="Work awaiting review">
          {[
            { label: "Pending requests", value: pendingApprovals, icon: Inbox },
            { label: "Performance reviews pending", value: pendingPerformanceCount, icon: ClipboardCheck },
            { label: "Probation reviews due", value: probationCount, icon: GraduationCap },
          ].map(({ label, value, icon: Icon }) => (
            <div key={label} className="manager-overview-stat">
              <Icon size={18} aria-hidden="true" />
              <dt>{label}</dt>
              <dd title={value == null ? "Count unavailable" : undefined}>{value ?? "—"}</dd>
            </div>
          ))}
        </dl>
      </div>

      <div className="manager-workspace">
        <div className="manager-tabs-wrap" role="tablist" aria-label="Manager queues" aria-orientation="vertical" onKeyDown={handleTabKeys}>
          {tabGroups.map(({ label, tabs }) => (
            <div key={label} className="manager-tab-group" role="group" aria-label={label}>
              <p aria-hidden="true">{label}</p>
              {tabs.map(({ key, label: tabLabel, countKey, icon: Icon }) => {
                const selected = currentTab.key === key;
                const count = getCount(countKey);
                const open = counts.openCounts?.[countKey];
                const split = open > count;
                const summary = split ? open + " open, " + count + " for you" : count + " pending";
                return (
                  <button
                    key={key}
                    id={"manager-tab-" + key}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    aria-controls="manager-queue-panel"
                    aria-label={countKey && count != null ? tabLabel + ", " + summary : undefined}
                    tabIndex={selected ? 0 : -1}
                    className={selected ? "manager-tab active" : "manager-tab"}
                    onClick={() => selectTab(key)}
                  >
                    <Icon size={17} aria-hidden="true" />
                    <span className="manager-tab-label">{tabLabel}
                      {split && <small className="manager-team-count">{open} open</small>}
                    </span>
                    {countKey && (
                      <span className={count > 0 ? "manager-tab-badge has-pending" : "manager-tab-badge"} aria-hidden="true">
                        {split ? count + " for you" : count ?? "—"}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          ))}
        </div>

        <section id="manager-queue-panel" className="manager-queue-panel" role="tabpanel" tabIndex={0} aria-labelledby={"manager-tab-" + currentTab.key}>
          {currentTab.title && <header className="manager-queue-header">
            <h2>{currentTab.title}</h2>
            {currentTab.filters && (
              <div className="manager-status-filters" role="group" aria-label="Filter by status">
                {currentTab.filters.map((status) => (
                  <button
                    key={status}
                    type="button"
                    aria-pressed={statusFilter === status}
                    onClick={() => setStatusFilter(status)}
                  >
                    {status === "Pending" ? (
                      <>
                        {currentTab.filters === TIME_OFF_FILTERS ? "Pending for me" : "Pending"}
                        <span className="manager-filter-count">{pendingCount ?? "—"}</span>
                      </>
                    ) : status}
                  </button>
                ))}
              </div>
            )}
          </header>}
          <div className="manager-tab-content" key={`${currentTab.key}:${statusFilter}`}>
            {renderTabContent()}
          </div>
        </section>
      </div>
    </div>
  );
};
