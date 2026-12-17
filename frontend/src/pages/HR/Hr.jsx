
import React, { useState, useRef, useEffect, useMemo, useCallback } from 'react';
import { createPortal } from 'react-dom';
import { useNavigate, useLocation } from 'react-router-dom';
import { 
  ContactRound, BriefcaseBusiness, CalendarDays, Users, UserPlus, UserCheck, Cake, RefreshCw,
  UserCog, Newspaper, FileText, MapPin, 
  FileCheck, Search, ArrowLeft, ArrowRightLeft, Download, ChevronDown, Clock, Share2, Trash2,
  TrendingDown, Inbox, Upload, AlertTriangle, BarChart3, ChevronRight, History, MailPlus
} from 'lucide-react';
import './Hr.css';
import './SignUp.css';
import './EmployeeAccount.css';
import { UpdateSignUp } from './UpdateSignUp';
import { AddNewsFeed } from './AddNewsFeed';
import { UpdateManager } from './UpdateManager';
import { AddLocation } from './AddLocation';
import { GeoAnalytics } from './GeoAnalytics';
import ExitEmployee from './ExitEmployee';
import OffboardingDashboard from './OffboardingDashboard';
import SeparationDetail from './SeparationDetail';
import HrAdminRequest from './HrAdminRequest';
import HrRequestHistory, { getRequestHistorySeenAt, markRequestHistorySeen } from './HrRequestHistory';
import { LeaveAccrualSummary } from './LeaveAccrualSummary';
import { HolidayCalendar } from './HolidayCalendar';
import { LeaveApplicationUpdation } from './LeaveApplicationUpdation';
import { HrAttendanceChanges } from './HrAttendanceChanges';
import { HRProxyLeaveReport } from './HRProxyLeaveReport';
import { ExEmployeeDocumentSharing } from './ExEmployeeDocumentSharing';
import { HRAssessmentInvite } from './HRAssessmentInvite';
import { CircleTransferHistory } from './CircleTransferHistory';
import { HRProbationReviews } from './HRProbationReviews';
import HROfficialEmailRequests from './HROfficialEmailRequests';
import { AddAssets } from './AddAssets';
import { HRInbox } from './HRInbox';
import HRNocApplicationRequests from './HRNocApplicationRequests';
import { HREmployee360 } from './HREmployee360';
import { BulkEmployeeImport } from './BulkEmployeeImport';
import { OrgChart } from './OrgChart';
import { HRPolicyCenter } from './HRPolicyCenter';
import { NoticePeriod } from './NoticePeriod';
import { useNoticePeriod } from './useNoticePeriod';
import { HRATS } from './HRATS';
import { HRCompensation } from './HRCompensation';
import { BiometricAttendance } from './BiometricAttendance';
import { HRWorkforcePlan } from './HRWorkforcePlan';
import HRLifecycleReport from './HRLifecycleReport';
import { HR_MODULE_TABS, HR_SHOW_PAY_MODULES, isPayModuleTitle, isPayView, buildGroupedModules, resolvePinnedModules, enrichModuleOption, groupIdForTitle } from './hrModuleGroups';
import { recordRecentModule, getRecentModuleTitles, resolveRecentModules, DASHBOARD_RECENT_LIMIT } from './hrModuleRecent';
import './HrUpdatesShared.css';
import '../IT/ReturnRequests.css';
import { hasFeature } from '../../utils/planFeatures';
import { usePersistedView } from '../../hooks/usePersistedView';
import { useRefreshOnNavigate } from '../../hooks/useRefreshOnNavigate';
import { SearchableDesignationSelect } from '../../components/SearchableDesignationSelect';
import EmployeeIdentityDocsPanel from '../../components/EmployeeIdentityDocsPanel';
import { formatDateDDMMYYYY } from '../../utils/dateFormat';
import { scrollAppToTop } from '../../utils/scrollToTop';
import { fetchAndOpenAuthenticatedFile } from '../../utils/openBlobFile';
import { toAuthContentUrl } from '../../utils/secureFileUrl';
import { getAccessToken } from "../../utils/authSession";

const HR_PANEL_VIEWS = [
  'main',
  'updates',
  'hr_inbox',
  'signup',
  'update_signup',
  'circle_transfer_history',
  'newsfeed',
  'leave_updation',
  'attendance_change_requests',
  'proxy_leave_report',
  'assessment_invite',
  'update_manager',
  'add_location',
  'geo_analytics',
  'add_assets',
  'noc_requests',
  'noc_application_requests',
  'exit_employee',
  'offboarding_dashboard',
  'separation_detail',
  'ex_employee_doc_share',
  'leave_accrual_monitor',
  'holiday_calendar',
  'probation_reviews',
  'new_hires_report',
  'generate_official_email',
  'exits_report',
  'bulk_employee_import',
  'org_chart',
  'policy_center',
  'ats',
  'compensation',
  'workforce_plan',
  'employee_360',
  'employee_profile',
  'employee_attendance',
  'punch_form',
  'employee_accounts',
  'add_circle_type',
  'biometric_attendance',
  'admin_request',
  'request_history',
];

const HR_API_BASE = '/api/HumanResource';
const ACCOUNTS_API_BASE = '/api/accounts';
const HR_SELECTED_EMPLOYEE_KEY = 'hr_selected_employee';
const HR_SIGNUP_EDIT_EMAIL_KEY = 'hr_signup_edit_email';
const HR_SIGNUP_EDIT_PARAM = 'edit_email';
const HR_EMPLOYEE_360_TAB_KEY = 'hr_employee_360_tab';
const HR_SEARCH_RESULTS_PARAM = 'hr_search';
const EMPLOYMENT_STATUS_OPTIONS = [
  { value: 'probation', label: 'Probation' },
  { value: 'on_role', label: 'On Role' },
  { value: 'contract', label: 'Contract' },
];

function addCalendarMonthsIso(iso, months) {
  if (!iso) return '';
  const [y, m, d] = String(iso).slice(0, 10).split('-').map(Number);
  if (!y || !m || !d) return '';
  const n = Number(months) || 0;
  const monthIndex = m - 1 + n;
  const year = y + Math.floor(monthIndex / 12);
  const month = ((monthIndex % 12) + 12) % 12;
  const last = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
  const day = Math.min(d, last);
  return `${year}-${String(month + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
}

function durationMonthsFromDates(startIso, endIso) {
  if (!startIso || !endIso) return '';
  const start = String(startIso).slice(0, 10);
  const end = String(endIso).slice(0, 10);
  for (let n = 1; n <= 60; n += 1) {
    if (addCalendarMonthsIso(start, n) === end) return String(n);
  }
  return '';
}

function emptySignupEmployment(doj = '') {
  const duration = '6';
  const start = doj || '';
  return {
    employment_status: 'probation',
    probation_start_date: start,
    probation_end_date: start ? addCalendarMonthsIso(start, duration) : '',
    probation_duration_months: duration,
  };
}

function readHrSearchFromUrl() {
  if (typeof window === 'undefined') {
    return { showResults: false, circle: '', empType: '' };
  }
  try {
    const params = new URLSearchParams(window.location.search);
    return {
      showResults: params.get(HR_SEARCH_RESULTS_PARAM) === '1',
      circle: params.get('circle') || '',
      empType: params.get('emp_type') || '',
    };
  } catch {
    return { showResults: false, circle: '', empType: '' };
  }
}

function applyHrSearchToUrl(showResults, circle, empType, mode = 'replace') {
  if (typeof window === 'undefined') return;
  try {
    const params = new URLSearchParams(window.location.search);
    if (showResults && circle && empType) {
      params.set(HR_SEARCH_RESULTS_PARAM, '1');
      params.set('circle', circle);
      params.set('emp_type', empType);
    } else {
      params.delete(HR_SEARCH_RESULTS_PARAM);
      params.delete('circle');
      params.delete('emp_type');
    }
    const search = params.toString();
    const nextUrl = `${window.location.pathname}${search ? `?${search}` : ''}${window.location.hash || ''}`;
    const current = `${window.location.pathname}${window.location.search}${window.location.hash || ''}`;
    if (nextUrl === current) return;
    if (mode === 'push') {
      window.history.pushState(window.history.state, '', nextUrl);
    } else {
      window.history.replaceState(window.history.state, '', nextUrl);
    }
  } catch {
    /* ignore */
  }
}

/** Strip all HR panel query params and land on the search form (/hr). */
function replaceHrUrlToSearchForm() {
  if (typeof window === 'undefined') return;
  try {
    const nextUrl = `${window.location.pathname}${window.location.hash || ''}`;
    window.history.replaceState({ view: 'main' }, '', nextUrl);
  } catch {
    /* ignore */
  }
}
const HR_EMPLOYEE_CONTEXT_VIEWS = new Set([
  'employee_360',
  'employee_profile',
  'employee_attendance',
  'punch_form',
  'employee_accounts',
]);

function readStoredSelectedEmployee() {
  try {
    const raw = sessionStorage.getItem(HR_SELECTED_EMPLOYEE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') return null;
    if (parsed.id == null && !parsed.email) return null;
    return parsed;
  } catch {
    return null;
  }
}

function readSignupEditEmail() {
  try {
    const fromUrl = new URLSearchParams(window.location.search).get(HR_SIGNUP_EDIT_PARAM);
    if (fromUrl && fromUrl.trim()) return fromUrl.trim();
  } catch {
    /* ignore */
  }
  try {
    return (sessionStorage.getItem(HR_SIGNUP_EDIT_EMAIL_KEY) || '').trim() || null;
  } catch {
    return null;
  }
}

function persistSignupEditEmail(email) {
  const value = (email || '').trim();
  try {
    if (!value) sessionStorage.removeItem(HR_SIGNUP_EDIT_EMAIL_KEY);
    else sessionStorage.setItem(HR_SIGNUP_EDIT_EMAIL_KEY, value);
  } catch {
    /* ignore */
  }
  if (typeof window === 'undefined') return;
  try {
    const params = new URLSearchParams(window.location.search);
    if (!value) params.delete(HR_SIGNUP_EDIT_PARAM);
    else params.set(HR_SIGNUP_EDIT_PARAM, value);
    const search = params.toString();
    const nextUrl = `${window.location.pathname}${search ? `?${search}` : ''}${window.location.hash || ''}`;
    const current = `${window.location.pathname}${window.location.search}${window.location.hash || ''}`;
    if (nextUrl !== current) {
      window.history.replaceState(window.history.state, '', nextUrl);
    }
  } catch {
    /* ignore */
  }
}

function persistSelectedEmployee(employee) {
  try {
    if (!employee) {
      sessionStorage.removeItem(HR_SELECTED_EMPLOYEE_KEY);
      return;
    }
    sessionStorage.setItem(HR_SELECTED_EMPLOYEE_KEY, JSON.stringify(employee));
  } catch {
    /* ignore */
  }
}

function persistEmployee360Tab(tab) {
  const next = tab || 'profile';
  try {
    localStorage.setItem(HR_EMPLOYEE_360_TAB_KEY, next);
  } catch {
    /* ignore */
  }
}

function formatDateShort(isoDate) {
  return formatDateDDMMYYYY(isoDate, '');
}

function getAuthHeaders() {
  const token = getAccessToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

// ----- HR Profile completeness (same logic as employee Profile) -----
function isProfileFieldFilled(val) {
  if (val == null) return false;
  const s = String(val).trim();
  if (!s) return false;
  // Sign-up / imports often store placeholder text; treat as empty
  const lower = s.toLowerCase();
  const placeholders = new Set([
    'n/a', 'na', 'n.a.', 'n.a', 'none', 'null', 'undefined',
    '-', '—', '--', 'not provided', 'not available', 'tbd', 'nil',
  ]);
  return !placeholders.has(lower);
}

function hrProfileCompleteness(admin, employee, documents, education, previousEmployment) {
  const missing = [];
  let completedSections = 0;
  const totalSections = 6;
  const v = isProfileFieldFilled;
  const emp = employee || {};
  const doc = documents || {};
  const prev = Array.isArray(previousEmployment) ? previousEmployment : [];
  const edu = Array.isArray(education) ? education : [];
  const docKeys = ['aadhaar_front', 'aadhaar_back', 'pan_front', 'pan_back', 'passbook_front', 'appointment_letter'];
  const docLabels = {
    aadhaar_front: 'Aadhaar (Front)',
    aadhaar_back: 'Aadhaar (Back)',
    pan_front: 'PAN (Front)',
    pan_back: 'PAN (Back)',
    passbook_front: 'Passbook (Front)',
    appointment_letter: 'Appointment Letter',
  };

  // 1. Personal Information
  const personalFields = [
    { label: 'Full name', val: emp.name || admin?.first_name },
    { label: "Father's name", val: emp.father_name },
    { label: "Mother's name", val: emp.mother_name },
    { label: 'Marital status', val: emp.marital_status },
    { label: 'Date of birth', val: emp.dob },
    { label: 'Gender', val: emp.gender },
    { label: 'Blood group', val: emp.blood_group },
    { label: 'Nationality', val: emp.nationality },
    { label: 'Personal email', val: emp.email || admin?.email },
    { label: 'Mobile', val: emp.mobile || admin?.mobile },
    { label: 'Emergency contact', val: emp.emergency_mobile },
  ];
  const personalMissing = personalFields.filter((f) => !v(f.val));
  if (personalMissing.length === 0) completedSections += 1;
  else personalMissing.forEach((f) => missing.push(`Personal: ${f.label}`));

  // 2. Address
  const addrFields = [
    { label: 'Current address (street)', val: emp.present_address_line1 },
    { label: 'Current pincode', val: emp.present_pincode },
    { label: 'Current district', val: emp.present_district },
    { label: 'Current state', val: emp.present_state },
    { label: 'Permanent address (street)', val: emp.permanent_address_line1 },
    { label: 'Permanent pincode', val: emp.permanent_pincode },
    { label: 'Permanent district', val: emp.permanent_district },
    { label: 'Permanent state', val: emp.permanent_state },
  ];
  const addrMissing = addrFields.filter((f) => !v(f.val));
  if (addrMissing.length === 0) completedSections += 1;
  else addrMissing.forEach((f) => missing.push(`Address: ${f.label}`));

  // 3. Current Employment
  const empFields = [
    { label: 'Designation', val: emp.designation },
    { label: 'Employee ID', val: emp.emp_id || admin?.emp_id },
    { label: 'Circle', val: admin?.circle },
    { label: 'Date of joining', val: admin?.doj },
    { label: 'Department', val: admin?.emp_type },
  ];
  const empMissing = empFields.filter((f) => !v(f.val));
  if (empMissing.length === 0) completedSections += 1;
  else empMissing.forEach((f) => missing.push(`Employment: ${f.label}`));

  // 4. Previous Employment — at least one company with name + designation
  const prevFilled = prev.some(
    (pe) =>
      v(pe.companyName || pe.com_name) &&
      v(pe.designation)
  );
  if (prevFilled) completedSections += 1;
  else missing.push('Previous employment: at least one company (name and designation)');

  // 5. Education — at least one complete entry
  const eduFilled = edu.some(
    (e) => v(e.qualification) && v(e.institution) && v(e.start) && v(e.end)
  );
  if (eduFilled) completedSections += 1;
  else missing.push('Education: at least one complete entry (qualification, institution, dates)');

  // 6. Documents (all 6)
  const docMissing = docKeys.filter((k) => !v(doc[k]));
  if (docMissing.length === 0) completedSections += 1;
  else docMissing.forEach((k) => missing.push(`Document: ${docLabels[k]}`));

  const score = Math.round((completedSections / totalSections) * 100);
  return { score, missing, completedSections, totalSections };
}

function hrProfileVal(val) {
  if (!isProfileFieldFilled(val)) return null;
  return String(val).trim();
}

// ----- HR Employee Profile view (from Search Employee → Profile) -----
function HrEmployeeProfileView({ employee, onBack, embedded = false }) {
  const [profile, setProfile] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await fetch(`${HR_API_BASE}/employee/profile/${employee.id}`, { headers: getAuthHeaders() });
        const data = await res.json();
        if (cancelled) return;
        if (res.ok && data.success) setProfile(data.profile);
        else setError(data.message || 'Failed to load profile');
      } catch (e) {
        if (!cancelled) setError('Network error');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [employee.id]);
  const p = profile || {};
  const admin = p.admin || {};
  const emp = p.employee || {};
  const docs = p.documents || {};
  const education = p.education || [];
  const previousEmployment = p.previous_employment || [];
  const docBase = (typeof window !== 'undefined' && window.__BACKEND_STATIC__) ? window.__BACKEND_STATIC__ : '';
  const openDoc = async (path) => {
    if (!path) return;
    try {
      await fetchAndOpenAuthenticatedFile(toAuthContentUrl(path), {
        fileName: String(path).split('/').pop() || 'document',
      });
    } catch (e) {
      alert(e.message || 'Unable to open file');
    }
  };
  // legacy helper kept for any remaining callers — prefer openDoc
  const docUrl = (path) => (path ? `${docBase}/api/files/content/${String(path).replace(/^\/+/, '')}` : null);

  const { score, missing, completedSections, totalSections } = hrProfileCompleteness(
    admin,
    emp,
    docs,
    education,
    previousEmployment
  );
  const notProvided = '— Not provided';
  const notUploaded = 'Not uploaded';

  const row = (label, value) => {
    const display = value != null && String(value).trim() !== '' ? String(value).trim() : notProvided;
    const isMissing = display === notProvided;
    return (
      <div key={label} className="hr-profile-row">
        <span className="hr-profile-label">{label}</span>
        <span className={isMissing ? 'hr-profile-value hr-profile-value--missing' : 'hr-profile-value'}>
          {display}
        </span>
      </div>
    );
  };

  return (
    <div className={`hr-sub-page${embedded ? ' hr-sub-page--embedded' : ''}`}>
      {!embedded ? (
        <button type="button" className="btn-back-updates" onClick={onBack}>
          <ArrowLeft size={16} /> Back to Search
        </button>
      ) : null}
      <div className={`hr-card${embedded ? ' hr-card--embedded' : ''}`}>
        {!embedded ? <h2>Profile – {employee.name}</h2> : null}
        {loading && <p className="hr-loading">Loading...</p>}
        {error && <p className="hr-error">{error}</p>}
        {profile && (
          <>
            {/* Profile completeness block */}
            <div className="hr-profile-completeness">
              <div className="hr-profile-completeness-header">
                <span className="hr-profile-completeness-title">Profile completion</span>
                <span className="hr-profile-completeness-pct">{score}%</span>
              </div>
              <div className="hr-profile-progress-wrap">
                <div className="hr-profile-progress-bar" style={{ width: `${score}%` }} />
              </div>
              <p className="hr-profile-completeness-meta">
                {completedSections} of {totalSections} sections complete
              </p>
              <div className="hr-profile-missing-box">
                <span className="hr-profile-missing-title">
                  {missing.length === 0 ? 'Status' : `Missing (${missing.length})`}
                </span>
                {missing.length === 0 ? (
                  <p className="hr-profile-missing-all-ok">All required fields and documents are provided.</p>
                ) : (
                  <ul className="hr-profile-missing-list">
                    {missing.map((m, i) => <li key={i}>{m}</li>)}
                  </ul>
                )}
              </div>
            </div>

            {/* 1. Personal Information */}
            <div className="profile-section">
              <h4>Personal Information</h4>
              <div className="hr-profile-grid">
                {row('Full name', hrProfileVal(emp.name || admin.first_name))}
                {row("Father's name", hrProfileVal(emp.father_name))}
                {row("Mother's name", hrProfileVal(emp.mother_name))}
                {row('Marital status', hrProfileVal(emp.marital_status))}
                {row('Date of birth', formatDateDDMMYYYY(emp.dob, null))}
                {row('Gender', hrProfileVal(emp.gender))}
                {row('Blood group', hrProfileVal(emp.blood_group))}
                {row('Nationality', hrProfileVal(emp.nationality))}
                {row('Personal email', hrProfileVal(emp.email || admin.email))}
                {row('Mobile', hrProfileVal(emp.mobile || admin.mobile))}
                {row('Emergency contact', hrProfileVal(emp.emergency_mobile))}
              </div>
            </div>

            {/* 2. Address */}
            <div className="profile-section">
              <h4>Address</h4>
              <div className="hr-profile-address-block">
                <div className="hr-profile-address-sub">
                  <h5>Current address</h5>
                  {row('Street', hrProfileVal(emp.present_address_line1))}
                  {row('Pincode', hrProfileVal(emp.present_pincode))}
                  {row('District', hrProfileVal(emp.present_district))}
                  {row('State', hrProfileVal(emp.present_state))}
                </div>
                <div className="hr-profile-address-sub">
                  <h5>Permanent address</h5>
                  {row('Street', hrProfileVal(emp.permanent_address_line1))}
                  {row('Pincode', hrProfileVal(emp.permanent_pincode))}
                  {row('District', hrProfileVal(emp.permanent_district))}
                  {row('State', hrProfileVal(emp.permanent_state))}
                </div>
              </div>
            </div>

            {/* 3. Current Employment */}
            <div className="profile-section">
              <h4>Current Employment</h4>
              <div className="hr-profile-grid">
                {row('Designation', hrProfileVal(emp.designation))}
                {row('Notice period', admin.notice_period_days ? admin.notice_period_days + ' days' : notProvided)}
                {row('Employee ID', hrProfileVal(emp.emp_id || admin.emp_id))}
                {row('Circle', hrProfileVal(admin.circle))}
                {row('Date of joining', formatDateDDMMYYYY(admin.doj, null))}
                {row('Department', hrProfileVal(admin.emp_type))}
              </div>
            </div>

            {/* 4. Previous Employment */}
            <div className="profile-section">
              <h4>Previous Employment</h4>
              {previousEmployment.length > 0 ? (
                previousEmployment.map((pe, i) => (
                  <div key={i} className="profile-sub-item">
                    <p><strong>{pe.companyName || notProvided}</strong> – {pe.designation || notProvided}</p>
                    <p>{formatDateDDMMYYYY(pe.doj, '')} to {formatDateDDMMYYYY(pe.dateOfLeaving, '')} {pe.experienceYears && `(${pe.experienceYears} yrs)`}</p>
                  </div>
                ))
              ) : (
                <p className="hr-profile-empty-section">No previous employment recorded.</p>
              )}
            </div>

            {/* 5. Education */}
            <div className="profile-section">
              <h4>Education</h4>
              {education.length > 0 ? (
                education.map((edu, i) => (
                  <div key={i} className="profile-sub-item">
                    <p><strong>{edu.qualification || notProvided}</strong> – {edu.institution || notProvided}</p>
                    <p>{edu.university || edu.board ? `Board/University: ${edu.university || edu.board}` : ''} {edu.start && edu.end ? `${edu.start} to ${edu.end}` : ''} {edu.marks ? ` • ${edu.marks}` : ''}</p>
                    {edu.doc_file ? (
                      <button type="button" onClick={() => openDoc(edu.doc_file)} className="doc-link">View certificate</button>
                    ) : (
                      <span className="hr-profile-value--missing">{notUploaded}</span>
                    )}
                  </div>
                ))
              ) : (
                <p className="hr-profile-empty-section">No education recorded.</p>
              )}
            </div>

            {/* 6. Documents */}
            <div className="profile-section">
              <h4>Documents (uploaded by employee)</h4>
              <div className="documents-grid">
                {[
                  { key: 'aadhaar_front', label: 'Aadhaar (Front)' },
                  { key: 'aadhaar_back', label: 'Aadhaar (Back)' },
                  { key: 'pan_front', label: 'PAN (Front)' },
                  { key: 'pan_back', label: 'PAN (Back)' },
                  { key: 'passbook_front', label: 'Passbook (Front)' },
                  { key: 'appointment_letter', label: 'Appointment Letter' },
                ].map(({ key, label }) => (
                  <div key={key} className="doc-item">
                    <span>{label}</span>
                    {docs[key] ? (
                      <button type="button" onClick={() => openDoc(docs[key])} className="doc-link">View</button>
                    ) : (
                      <span className="hr-profile-value--missing">{notUploaded}</span>
                    )}
                  </div>
                ))}
              </div>
            </div>

          </>
        )}
      </div>
    </div>
  );
}

// ----- HR Employee Attendance view (from Search Employee → Attendance) -----
function HrEmployeeAttendanceView({ employee, onBack }) {
  const [monthYear, setMonthYear] = useState(() => {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
  });
  const [attendance, setAttendance] = useState(null);
  const [loading, setLoading] = useState(true);
  const [downloading, setDownloading] = useState(false);
  useEffect(() => {
    let cancelled = false;
    const [year, month] = monthYear.split('-').map(Number);
    (async () => {
      setLoading(true);
      try {
        const res = await fetch(
          `${HR_API_BASE}/display-details?user_id=${employee.id}&detail_type=Attendance&month=${month}&year=${year}`,
          { headers: getAuthHeaders() }
        );
        const data = await res.json();
        if (cancelled) return;
        if (res.ok && data.success) setAttendance(data);
        else setAttendance(null);
      } catch {
        if (!cancelled) setAttendance(null);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [employee.id, monthYear]);
  const handleDownload = async () => {
    setDownloading(true);
    try {
      const res = await fetch(
        `${HR_API_BASE}/employee/attendance-download/${employee.id}?month=${monthYear}`,
        { headers: getAuthHeaders() }
      );
      if (!res.ok) throw new Error('Download failed');
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `Attendance_${(employee.name || 'Employee').replace(/\s+/g, '_')}_${monthYear}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (e) {
      alert(e.message || 'Download failed');
    } finally {
      setDownloading(false);
    }
  };

  return (
    <div className="hr-sub-page">
      <button type="button" className="btn-back-updates" onClick={onBack}><ArrowLeft size={16} /> Back to Search</button>
      <div className="hr-card">
        <h2>Attendance – {employee.name}</h2>
        <div className="attendance-controls">
          <input type="month" value={monthYear} onChange={(e) => setMonthYear(e.target.value)} />
          <button type="button" className="btn-download-attendance" onClick={handleDownload} disabled={downloading}>
            <Download size={16} /> {downloading ? 'Downloading...' : 'Download Attendance'}
          </button>
        </div>
        {loading && <p className="hr-loading">Loading...</p>}
        {attendance && attendance.attendance && (
          <div className="attendance-table-wrap">
            <table className="hr-attendance-table">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Status</th>
                  <th>Punch In</th>
                  <th>Punch Out</th>
                  <th>Location (Punch In)</th>
                  <th>Location (Punch Out)</th>
                  <th>Work from home</th>
                  <th>Working hour</th>
                </tr>
              </thead>
              <tbody>
                {attendance.attendance.map((row, i) => (
                  <tr key={i}>
                    <td>{formatDateDDMMYYYY(row.date)}</td>
                    <td>{row.status_label || row.status || '–'}</td>
                    <td>{row.punch_in || '–'}</td>
                    <td>{row.punch_out || '–'}</td>
                    <td>{row.location_status_in || '–'}</td>
                    <td>{row.location_status_out || '–'}</td>
                    <td>{row.is_wfh ? 'WFH' : '–'}</td>
                    <td>{row.today_work || '–'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

// ----- HR Employee Accounts profile (from Search Employee -> Employee Accounts) -----
const TAX_REGIME_OPTIONS = ['New Tax Regime', 'Old Tax Regime'];

/** Map spelling variants (e.g. "Old Tax regime") to the canonical dropdown labels. */
function normalizeTaxRegimeLabel(value) {
  const raw = String(value || '').trim();
  if (!raw) return '';
  const lower = raw.toLowerCase();
  if (lower.includes('new')) return 'New Tax Regime';
  if (lower.includes('old')) return 'Old Tax Regime';
  return raw;
}

function HrEmployeeAccountsView({ employee, onBack }) {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [documents, setDocuments] = useState({});
  const [form16Path, setForm16Path] = useState(null);
  const [form, setForm] = useState({
    function: '',
    designation: '',
    location: '',
    bank_details: '',
    date_of_joining: '',
    tax_regime: '',
    pan: '',
    uan: '',
    pf_account_number: '',
    esi_number: '',
    pran: '',
  });

  const buildFileUrl = (filePath) => {
    if (!filePath) return null;
    if (filePath.startsWith('http://') || filePath.startsWith('https://')) return filePath;
    const normalized = filePath.replace(/^\/+/, '');
    return `${ACCOUNTS_API_BASE}/file/${normalized}`;
  };

  const openProtectedFile = async (filePath) => {
    const url = buildFileUrl(filePath);
    if (!url) return;
    try {
      await fetchAndOpenAuthenticatedFile(url, {
        fileName: String(filePath || '').split('/').pop() || 'document',
      });
    } catch (e) {
      alert(e.message || 'Unable to open file');
    }
  };

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      setError('');
      setSuccess('');
      try {
        const [profileRes, docsRes] = await Promise.all([
          fetch(
            `${ACCOUNTS_API_BASE}/employee-accounts-profile?admin_id=${encodeURIComponent(employee.id)}`,
            { headers: getAuthHeaders() }
          ),
          fetch(
            `${ACCOUNTS_API_BASE}/employee-documents/${encodeURIComponent(employee.id)}`,
            { headers: getAuthHeaders() }
          ),
        ]);
        const data = await profileRes.json().catch(() => ({}));
        const docsData = await docsRes.json().catch(() => ({}));
        if (!profileRes.ok || !data.success) {
          throw new Error(data.message || 'Failed to load employee accounts profile');
        }
        if (!docsRes.ok || !docsData.success) {
          throw new Error(docsData.message || 'Failed to load uploaded documents');
        }
        const p = data.profile || {};
        if (!cancelled) {
          setForm({
            function: p.function || '',
            designation: p.designation || '',
            location: p.location || '',
            bank_details: p.bank_details || '',
            date_of_joining: p.date_of_joining || '',
            tax_regime: normalizeTaxRegimeLabel(p.tax_regime),
            pan: p.pan || '',
            uan: p.uan || '',
            pf_account_number: p.pf_account_number || '',
            esi_number: p.esi_number || '',
            pran: p.pran || '',
          });
          setDocuments(docsData.documents || {});
          setForm16Path(docsData.form16_path || null);
          if (!data.profile) {
            setSuccess('No profile found. Fill details and Save.');
          }
        }
      } catch (e) {
        if (!cancelled) setError(e.message || 'Network error');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [employee.id]);

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    setError('');
    setSuccess('');
    try {
      const payload = {
        admin_id: employee.id,
        employee_number: employee.emp_id || null,
        ...form,
        date_of_joining: form.date_of_joining || null,
      };
      const res = await fetch(`${ACCOUNTS_API_BASE}/employee-accounts-profile`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) {
        throw new Error(data.message || 'Failed to save profile');
      }
      setSuccess('Employee accounts profile saved successfully.');
    } catch (e2) {
      setError(e2.message || 'Network error');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="hr-sub-page">
      <button type="button" className="btn-back-updates" onClick={onBack}><ArrowLeft size={16} /> Back to Search</button>
      <div className="hr-card">
        <h2>Employee Accounts – {employee.name}</h2>
        <p style={{ color: '#64748b', marginTop: '-4px' }}>
          Emp ID: {employee.emp_id || 'N/A'} {employee.email ? `• ${employee.email}` : ''}
        </p>
        {loading && <p className="hr-loading">Loading...</p>}
        {error && <p className="hr-error">{error}</p>}
        {success && <p style={{ color: '#166534', fontWeight: 600 }}>{success}</p>}
        {!loading && (
          <form onSubmit={handleSave} className="hr-employee-accounts-form">
            <div className="form-row">
              <div className="form-group">
                <label>Function</label>
                <input value={form.function} onChange={(e) => setForm((p) => ({ ...p, function: e.target.value }))} />
              </div>
              <div className="form-group">
                <label>Designation</label>
                <input value={form.designation} onChange={(e) => setForm((p) => ({ ...p, designation: e.target.value }))} />
              </div>
            </div>
            <div className="form-row">
              <div className="form-group">
                <label>Location</label>
                <input value={form.location} onChange={(e) => setForm((p) => ({ ...p, location: e.target.value }))} />
              </div>
              <div className="form-group">
                <label>Date of Joining</label>
                <input type="date" value={form.date_of_joining} onChange={(e) => setForm((p) => ({ ...p, date_of_joining: e.target.value }))} />
              </div>
            </div>
            <div className="form-row">
              <div className="form-group">
                <label>Bank Details</label>
                <textarea rows={3} value={form.bank_details} onChange={(e) => setForm((p) => ({ ...p, bank_details: e.target.value }))} />
              </div>
              <div className="form-group">
                <label>Tax Regime</label>
                <select
                  value={form.tax_regime}
                  onChange={(e) => setForm((p) => ({ ...p, tax_regime: e.target.value }))}
                >
                  <option value="">— Select —</option>
                  {TAX_REGIME_OPTIONS.map((opt) => (
                    <option key={opt} value={opt}>
                      {opt}
                    </option>
                  ))}
                  {form.tax_regime && !TAX_REGIME_OPTIONS.includes(normalizeTaxRegimeLabel(form.tax_regime)) ? (
                    <option value={form.tax_regime}>{form.tax_regime}</option>
                  ) : null}
                </select>
              </div>
            </div>
            <div className="form-row">
              <div className="form-group">
                <label>PAN</label>
                <input value={form.pan} onChange={(e) => setForm((p) => ({ ...p, pan: e.target.value }))} />
              </div>
              <div className="form-group">
                <label>UAN</label>
                <input value={form.uan} onChange={(e) => setForm((p) => ({ ...p, uan: e.target.value }))} />
              </div>
            </div>
            <div className="form-row">
              <div className="form-group">
                <label>PF Account Number</label>
                <input value={form.pf_account_number} onChange={(e) => setForm((p) => ({ ...p, pf_account_number: e.target.value }))} />
              </div>
              <div className="form-group">
                <label>ESI Number</label>
                <input value={form.esi_number} onChange={(e) => setForm((p) => ({ ...p, esi_number: e.target.value }))} />
              </div>
            </div>
            <div className="form-row">
              <div className="form-group">
                <label>PRAN</label>
                <input value={form.pran} onChange={(e) => setForm((p) => ({ ...p, pran: e.target.value }))} />
              </div>
            </div>
            <div className="form-actions">
              <button type="submit" className="btn-create-account" disabled={saving}>
                {saving ? 'Saving...' : 'Save Employee Accounts'}
              </button>
            </div>

            <div className="profile-section hr-employee-docs-section">
              <h4>Identity &amp; Documents</h4>
              <EmployeeIdentityDocsPanel
                documents={documents}
                accountsProfile={form}
                showFullDetails
                onViewFile={openProtectedFile}
              />
              {form16Path && (
                <div className="hr-employee-doc-item" style={{ marginTop: 12 }}>
                  <div className="hr-employee-doc-meta">
                    <span>Form 16</span>
                    <span>Available</span>
                  </div>
                  <button
                    type="button"
                    className="hr-employee-doc-btn"
                    onClick={() => openProtectedFile(form16Path)}
                  >
                    View
                  </button>
                </div>
              )}
            </div>
          </form>
        )}
      </div>
    </div>
  );
}

// ----- HR Punch In/Out form (from Search Employee → Punch In/Out) -----
function HrPunchFormView({ employee, onBack }) {
  const today = new Date().toISOString().slice(0, 10);
  const [date, setDate] = useState(today);
  const [punchIn, setPunchIn] = useState('00:00');
  const [punchOut, setPunchOut] = useState('00:00');
  const [sessions, setSessions] = useState([]);
  const [loadingPunch, setLoadingPunch] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [message, setMessage] = useState({ type: '', text: '' });

  const toTime = (iso) => {
    if (!iso) return '';
    const s = String(iso).trim();
    const normalized = s.includes(' ') && !s.includes('T') ? s.replace(' ', 'T') : s;
    const d = new Date(normalized);
    if (Number.isNaN(d.getTime())) return '';
    const hh = String(d.getHours()).padStart(2, '0');
    const mm = String(d.getMinutes()).padStart(2, '0');
    return `${hh}:${mm}`;
  };

  const fetchPunchForDate = async (d) => {
    if (!employee?.id || !d) return;
    setLoadingPunch(true);
    setMessage({ type: '', text: '' });
    try {
      const res = await fetch(`${HR_API_BASE}/employee/punch/${employee.id}?date=${encodeURIComponent(d)}`, {
        method: 'GET',
        headers: { ...getAuthHeaders() },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.success) {
        setSessions([]);
        setPunchIn('00:00');
        setPunchOut('00:00');
        setMessage({ type: 'error', text: data.message || 'Failed to load punch data' });
        return;
      }
      const p = data.punch || {};
      const sess = Array.isArray(p.sessions) ? p.sessions : [];
      setSessions(
        sess.map((s) => ({
          id: s.id ?? null,
          clock_in: toTime(s.clock_in) || '',
          clock_out: s.clock_out ? (toTime(s.clock_out) || '') : '',
          repeat_reason: s.repeat_reason || '',
          extended_hours_reason: s.extended_hours_reason || '',
          is_open: !!s.is_open,
        }))
      );
      // Summary fields when there are no session rows: show API times or 00:00 (no 9–18 default)
      setPunchIn(toTime(p.punch_in) || '00:00');
      setPunchOut(toTime(p.punch_out) || '00:00');
    } catch {
      setSessions([]);
      setPunchIn('00:00');
      setPunchOut('00:00');
      setMessage({ type: 'error', text: 'Network error' });
    } finally {
      setLoadingPunch(false);
    }
  };

  const punchSummary = useMemo(() => {
    const list = Array.isArray(sessions) ? sessions : [];
    const ins = list.map((s) => (s.clock_in || '').trim()).filter(Boolean).sort();
    const outs = list
      .map((s) => (s.clock_out || '').trim())
      .filter(Boolean)
      .sort();
    const hasOpen = list.some((s) => (s.clock_in || '').trim() && !(s.clock_out || '').trim());
    return {
      punch_in: ins[0] || '',
      punch_out: hasOpen ? '' : (outs[outs.length - 1] || ''),
      hasOpen,
    };
  }, [sessions]);

  useEffect(() => {
    fetchPunchForDate(date);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [date, employee?.id]);

  const updateSession = (idx, patch) => {
    setSessions((prev) => prev.map((s, i) => (i === idx ? { ...s, ...patch } : s)));
  };

  const addSession = () => {
    setSessions((prev) => [
      ...prev,
      { id: null, clock_in: '00:00', clock_out: '00:00', repeat_reason: '', extended_hours_reason: '', is_open: false },
    ]);
  };

  const removeSession = (idx) => {
    setSessions((prev) => prev.filter((_, i) => i !== idx));
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSubmitting(true);
    setMessage({ type: '', text: '' });
    try {
      const hasSessions = Array.isArray(sessions) && sessions.length > 0;
      const endpoint = `${HR_API_BASE}/employee/punch/${employee.id}/sessions`;
      const payload = {
        date,
        sessions: hasSessions
          ? sessions.map((s) => ({
              clock_in: s.clock_in || null,
              clock_out: s.clock_out || null,
              repeat_reason: s.repeat_reason || null,
              extended_hours_reason: s.extended_hours_reason || null,
            }))
          : [],
      };

      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (res.ok && data.success) {
        setMessage({ type: 'success', text: data.message || 'Punch updated successfully.' });
        await fetchPunchForDate(date);
      } else {
        setMessage({ type: 'error', text: data.message || 'Failed to update punch' });
      }
    } catch {
      setMessage({ type: 'error', text: 'Network error' });
    } finally {
      setSubmitting(false);
    }
  };

  const handleDeleteAttendanceForDate = async () => {
    const ok = window.confirm(
      `Remove all punch data for ${date}?\n\nUse this if attendance was saved on the wrong date. This cannot be undone.`
    );
    if (!ok) return;
    setDeleting(true);
    setMessage({ type: '', text: '' });
    try {
      const res = await fetch(
        `${HR_API_BASE}/employee/punch/${employee.id}?date=${encodeURIComponent(date)}`,
        { method: 'DELETE', headers: { ...getAuthHeaders() } }
      );
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.success) {
        setMessage({ type: 'success', text: data.message || 'Attendance removed.' });
        await fetchPunchForDate(date);
      } else {
        setMessage({ type: 'error', text: data.message || 'Failed to delete attendance' });
      }
    } catch {
      setMessage({ type: 'error', text: 'Network error' });
    } finally {
      setDeleting(false);
    }
  };
  return (
    <div className="hr-punch-page">
      <div className="hr-punch-page__header">
        <button type="button" className="hr-punch-page__back" onClick={onBack}>
          <ArrowLeft size={18} /> Back to Search
        </button>
      </div>
      <div className="hr-punch-page__container">
        <div className="hr-punch-page__hero">
          <div className="hr-punch-page__hero-icon">
            <Clock size={32} strokeWidth={2} />
          </div>
          <h1 className="hr-punch-page__hero-title">Update Punch In/Out</h1>
          <p className="hr-punch-page__hero-subtitle">
            Correct or add punch times when an employee forgot to punch. Changes are saved to the database.
          </p>
          <div className="hr-punch-page__employee-badge">
            <UserCheck size={18} />
            <span>{employee.name || 'Employee'}</span>
          </div>
        </div>
        <div className="hr-punch-page__card">
          <form onSubmit={handleSubmit} className="hr-punch-form">
            <div className="hr-punch-form__grid">
              <div className="hr-punch-form__field">
                <label className="hr-punch-form__label" htmlFor="hr-punch-date">Date</label>
                <input
                  id="hr-punch-date"
                  type="date"
                  className="hr-punch-form__input"
                  value={date}
                  onChange={(e) => setDate(e.target.value)}
                  required
                />
              </div>
              <div className="hr-punch-form__field">
                <label className="hr-punch-form__label" htmlFor="hr-punch-in">Punch In</label>
                <input
                  id="hr-punch-in"
                  type="time"
                  className="hr-punch-form__input hr-punch-form__input--time"
                  value={punchSummary.punch_in || punchIn}
                  readOnly
                  disabled
                />
              </div>
              <div className="hr-punch-form__field">
                <label className="hr-punch-form__label" htmlFor="hr-punch-out">Punch Out</label>
                <input
                  id="hr-punch-out"
                  type="time"
                  className="hr-punch-form__input hr-punch-form__input--time"
                  value={punchSummary.punch_out || punchOut}
                  readOnly
                  disabled
                />
              </div>
            </div>

            <div style={{ marginTop: 14 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 12 }}>
                <div style={{ fontWeight: 700, color: '#1e293b' }}>Sessions</div>
                <button
                  type="button"
                  onClick={addSession}
                  disabled={submitting || loadingPunch}
                  className="hr-punch-form__submit"
                  style={{ width: 'auto', padding: '10px 14px', fontSize: 13 }}
                >
                  + Add session
                </button>
              </div>
              {loadingPunch ? (
                <p style={{ margin: '10px 0 0', color: '#64748b' }}>Loading sessions…</p>
              ) : sessions.length === 0 ? (
                <p style={{ margin: '10px 0 0', color: '#64748b' }}>
                  No sessions found for this date. Add a session to create one.
                </p>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 10, marginTop: 10 }}>
                  {sessions.map((s, idx) => (
                    <div
                      key={`${s.id ?? 'new'}-${idx}`}
                      style={{
                        border: '1px solid #e2e8f0',
                        borderRadius: 10,
                        padding: 12,
                        background: '#fff',
                      }}
                    >
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'flex-end' }}>
                        <div className="hr-punch-form__field" style={{ margin: 0 }}>
                          <label className="hr-punch-form__label">In</label>
                          <input
                            type="time"
                            className="hr-punch-form__input hr-punch-form__input--time"
                            value={s.clock_in}
                            onChange={(e) => updateSession(idx, { clock_in: e.target.value })}
                            required
                          />
                        </div>
                        <div className="hr-punch-form__field" style={{ margin: 0 }}>
                          <label className="hr-punch-form__label">Out</label>
                          <input
                            type="time"
                            className="hr-punch-form__input hr-punch-form__input--time"
                            value={s.clock_out}
                            onChange={(e) => updateSession(idx, { clock_out: e.target.value })}
                          />
                        </div>
                        <button
                          type="button"
                          onClick={() => removeSession(idx)}
                          disabled={submitting || loadingPunch}
                          className="hr-punch-form__submit"
                          style={{
                            width: 'auto',
                            padding: '10px 12px',
                            fontSize: 13,
                            background: '#ef4444',
                            boxShadow: 'none',
                          }}
                        >
                          Remove
                        </button>
                      </div>
                      <div style={{ display: 'grid', gridTemplateColumns: '1fr', gap: 10, marginTop: 10 }}>
                        <div className="hr-punch-form__field" style={{ margin: 0 }}>
                          <label className="hr-punch-form__label">Repeat punch reason (optional)</label>
                          <input
                            type="text"
                            className="hr-punch-form__input"
                            value={s.repeat_reason}
                            onChange={(e) => updateSession(idx, { repeat_reason: e.target.value })}
                            placeholder="Only for 2nd+ punch-in same day"
                          />
                        </div>
                        <div className="hr-punch-form__field" style={{ margin: 0 }}>
                          <label className="hr-punch-form__label">Extended hours reason (optional)</label>
                          <input
                            type="text"
                            className="hr-punch-form__input"
                            value={s.extended_hours_reason}
                            onChange={(e) => updateSession(idx, { extended_hours_reason: e.target.value })}
                            placeholder="For long sessions crossing midnight"
                          />
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {message.text && (
              <div className={`hr-punch-form__message hr-punch-form__message--${message.type}`} role="alert">
                {message.text}
              </div>
            )}
            <div className="hr-punch-form__actions-row">
              <button type="submit" className="hr-punch-form__submit" disabled={submitting || deleting}>
                {submitting ? 'Saving...' : 'Save Punch'}
              </button>
              <button
                type="button"
                className="hr-punch-form__submit hr-punch-form__submit--danger"
                disabled={submitting || deleting || loadingPunch}
                onClick={handleDeleteAttendanceForDate}
              >
                <Trash2 size={16} style={{ marginRight: 6, verticalAlign: 'middle' }} />
                {deleting ? 'Removing…' : 'Delete attendance for this date'}
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}

const EMPTY_SIGNUP_FORM = {
  user_name: '',
  first_name: '',
  email: '',
  emp_id: '',
  mobile: '',
  doj: '',
  emp_type: '',
  circle: '',
  designation: '',
  employment_status: 'probation',
  probation_start_date: '',
  probation_end_date: '',
  probation_duration_months: '6',
};

export const Hr = () => {
  const navigate = useNavigate();
  const location = useLocation();
  
  const [view, setView] = usePersistedView({
    storageKey: 'hr_panel_view',
    defaultView: 'main',
    validViews: HR_PANEL_VIEWS,
  });
  const [selectedSeparationId, setSelectedSeparationId] = useState(null);
  const [separationOrigin, setSeparationOrigin] = useState('offboarding_dashboard');
  const [nocRequestsOrigin, setNocRequestsOrigin] = useState('hr_inbox');
  const initialHrSearch = readHrSearchFromUrl();
  const [showSearchResults, setShowSearchResults] = useState(initialHrSearch.showResults);
  const [selectedCircle, setSelectedCircle] = useState(initialHrSearch.circle || '');
  const [selectedEmployeeType, setSelectedEmployeeType] = useState(initialHrSearch.empType || '');
  const [openDropdownKey, setOpenDropdownKey] = useState(null);
  const [dropdownPosition, setDropdownPosition] = useState(null);
  const dropdownRef = useRef(null);
  const dropdownEmployeeRef = useRef(null);
  /** Bumped when leaving results / Employee 360 so stale search fetches cannot re-open results. */
  const searchFetchGenerationRef = useRef(0);

  const resetHrSearchFormNavigation = useCallback(() => {
    searchFetchGenerationRef.current += 1;
    setOpenDropdownKey(null);
    setShowSearchResults(false);
    setSearchResults([]);
    replaceHrUrlToSearchForm();
  }, []);

  const [dashboardLoading, setDashboardLoading] = useState(true);
  const [dashboardError, setDashboardError] = useState(null);
  const [counts, setCounts] = useState({
    total_employees: 0,
    new_joinees_last_30_days: 0,
    today_punch_in_count: 0,
    exits_this_month: 0,
    probations_ending_30_days: 0,
    profile_completion_pct: 0,
    pending_noc_count: 0,
    pending_noc_application_count: 0,
    inbox_total: 0,
    inbox_probation: 0,
    request_history_new: 0,
    separations_attention: 0,
  });
  const [birthdays, setBirthdays] = useState([]);
  const [anniversaries, setAnniversaries] = useState([]);

  const [searchLoading, setSearchLoading] = useState(false);
  const [searchResults, setSearchResults] = useState([]);
  const [searchDownloadMonth, setSearchDownloadMonth] = useState(() => {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
  });
  const [searchDownloading, setSearchDownloading] = useState(false);
  const [searchClientDownloading, setSearchClientDownloading] = useState(false);
  const [masterOptions, setMasterOptions] = useState({ departments: [], circles: [] });
  const [masterLoading, setMasterLoading] = useState(false);

  const [signupForm, setSignupForm] = useState(() => ({ ...EMPTY_SIGNUP_FORM }));
  const [signupSubmitting, setSignupSubmitting] = useState(false);
  const [signupError, setSignupError] = useState('');
  const [signupSuccess, setSignupSuccess] = useState(false);
  const [signupSuccessMessage, setSignupSuccessMessage] = useState('');
  const [signupOfferCtc, setSignupOfferCtc] = useState(null);
  const [signupCandidateId, setSignupCandidateId] = useState(null);
  const [signupEditEmail, setSignupEditEmail] = useState(() => (view === 'signup' ? readSignupEditEmail() : null));
  /** Snapshot when opening edit — used to send only changed fields on update. */
  const [signupEditOriginal, setSignupEditOriginal] = useState(null);
  const signupNotice = useNoticePeriod({
    enabled: view === 'signup',
    circle: signupForm.circle,
    saved: signupForm.notice_period_days,
    choice: signupForm.noticeChoice,
  });
  const [signupRestoreLoading, setSignupRestoreLoading] = useState(
    () => view === 'signup' && Boolean(readSignupEditEmail())
  );
  /** Required when circle changes in edit mode (business effective date). */
  const [circleEffectiveFrom, setCircleEffectiveFrom] = useState('');
  const [circleTransferNotes, setCircleTransferNotes] = useState('');
  /** Last Update SignUp search (filters + rows) so returning from edit keeps results without re-searching. */
  const [updateSignupSearchSnapshot, setUpdateSignupSearchSnapshot] = useState(null);
  const [updateSignupListRefreshKey, setUpdateSignupListRefreshKey] = useState(0);

  const resetCreateSignupForm = useCallback(() => {
    setSignupForm({ ...EMPTY_SIGNUP_FORM });
    setSignupEditEmail(null);
    setSignupEditOriginal(null);
    persistSignupEditEmail(null);
    setSignupRestoreLoading(false);
    setSignupOfferCtc(null);
    setSignupCandidateId(null);
    setCircleEffectiveFrom('');
    setCircleTransferNotes('');
    setSignupSuccess(false);
    setSignupSuccessMessage('');
    setSignupError('');
  }, []);

  const applyEmployeeToSignupForm = useCallback((employeeData) => {
    const snapshot = {
      notice_period_days: employeeData.notice_period_days,
      user_name: employeeData.user_name || '',
      first_name: employeeData.first_name || '',
      email: employeeData.email || '',
      emp_id: employeeData.emp_id || '',
      mobile: employeeData.mobile || '',
      doj: (employeeData.doj || '').slice(0, 10),
      emp_type: employeeData.emp_type || '',
      circle: employeeData.circle || '',
      designation: employeeData.designation || '',
      employment_status: employeeData.employment_status || 'probation',
      probation_start_date: (employeeData.probation_start_date || '').slice(0, 10),
      probation_end_date: (employeeData.probation_end_date || '').slice(0, 10),
      probation_duration_months: employeeData.probation_duration_months != null
        ? String(employeeData.probation_duration_months)
        : '6',
    };
    setSignupEditOriginal(snapshot);
    setCircleEffectiveFrom(new Date().toISOString().slice(0, 10));
    setCircleTransferNotes('');
    setSignupForm({ ...snapshot });
    setSignupEditEmail(employeeData.email || null);
    persistSignupEditEmail(employeeData.email || null);
    setSignupSuccess(false);
    setSignupError('');
  }, []);

  const openSignupForEdit = useCallback((employeeData) => {
    applyEmployeeToSignupForm(employeeData);
    setSignupRestoreLoading(false);
    setView('signup');
  }, [applyEmployeeToSignupForm, setView]);

  useEffect(() => {
    if (view !== 'signup' || !signupEditEmail) {
      setSignupRestoreLoading(false);
      return undefined;
    }
    if (signupEditOriginal) {
      setSignupRestoreLoading(false);
      persistSignupEditEmail(signupEditEmail);
      return undefined;
    }

    let cancelled = false;
    setSignupRestoreLoading(true);
    (async () => {
      try {
        const res = await fetch(
          `${HR_API_BASE}/employee/by-email/${encodeURIComponent(signupEditEmail)}`,
          { headers: getAuthHeaders() }
        );
        const data = await res.json().catch(() => ({}));
        if (cancelled) return;
        const employee = data.employee;
        if (!res.ok || !employee || !employee.email) {
          setSignupError(data.message || 'Could not reload this employee. Go back to search and try again.');
          return;
        }
        applyEmployeeToSignupForm(employee);
      } catch {
        if (!cancelled) {
          setSignupError('Could not reload this employee. Go back to search and try again.');
        }
      } finally {
        if (!cancelled) setSignupRestoreLoading(false);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [view, signupEditEmail, signupEditOriginal, applyEmployeeToSignupForm]);

  const openSignupFromCandidate = (signupData, offerAnnualCtc = null, candidateId = null) => {
    const snapshot = {
      notice_period_days: signupData.notice_period_days,
      notice_locked: signupData.notice_locked,
      user_name: signupData.user_name || '',
      first_name: signupData.first_name || '',
      email: signupData.email || '',
      emp_id: signupData.emp_id || '',
      mobile: signupData.mobile || '',
      doj: (signupData.doj || '').slice(0, 10),
      emp_type: signupData.emp_type || '',
      circle: signupData.circle || '',
      designation: signupData.designation || '',
      employment_status: signupData.employment_status || 'probation',
      probation_start_date: (signupData.probation_start_date || signupData.doj || '').slice(0, 10),
      probation_end_date: (signupData.probation_end_date || '').slice(0, 10),
      probation_duration_months: signupData.probation_duration_months != null
        ? String(signupData.probation_duration_months)
        : '6',
    };
    if (snapshot.employment_status === 'probation' && snapshot.probation_start_date && !snapshot.probation_end_date) {
      snapshot.probation_end_date = addCalendarMonthsIso(
        snapshot.probation_start_date,
        snapshot.probation_duration_months || 6
      );
    }
    setSignupEditOriginal(null);
    setSignupEditEmail(null);
    persistSignupEditEmail(null);
    setSignupRestoreLoading(false);
    setSignupForm({ ...snapshot });
    setSignupOfferCtc(offerAnnualCtc != null ? String(offerAnnualCtc) : null);
    setSignupCandidateId(candidateId != null ? Number(candidateId) : null);
    setSignupSuccess(false);
    setSignupError('');
    setView('signup');
  };

  const buildEmployeeUpdatePayload = (form, original) => {
    const norm = (v) => (v ?? '').toString().trim();
    const normEmail = (v) => norm(v).replace(/\s+/g, '').toLowerCase();
    const normDoj = (v) => norm(v).slice(0, 10);
    const payload = {};
    const fields = [
      ['user_name', norm(form.user_name)],
      ['first_name', norm(form.first_name)],
      ['email', normEmail(form.email)],
      ['emp_id', norm(form.emp_id)],
      ['mobile', norm(form.mobile).replace(/\s/g, '')],
      ['doj', normDoj(form.doj)],
      ['emp_type', norm(form.emp_type)],
      ['circle', norm(form.circle)],
      ['designation', norm(form.designation)],
      ['employment_status', norm(form.employment_status)],
      ['probation_start_date', normDoj(form.probation_start_date)],
      ['probation_end_date', normDoj(form.probation_end_date)],
      ['probation_duration_months', norm(form.probation_duration_months)],
    ];
    for (const [key, value] of fields) {
      let prev;
      if (key === 'doj') prev = normDoj(original[key]);
      else if (key === 'email') prev = normEmail(original[key]);
      else if (key === 'mobile') prev = norm(original[key]).replace(/\s/g, '');
      else prev = norm(original[key]);
      if (value && value !== prev) {
        payload[key] = value;
      }
    }
    return payload;
  };

  const handleSignupChange = (e) => {
    const { name, value } = e.target;
    if (name === 'mobile') {
      const digitsOnly = value.replace(/\D/g, '').slice(0, 10);
      setSignupForm(prev => ({ ...prev, [name]: digitsOnly }));
    } else if (name === 'doj') {
      setSignupForm((prev) => {
        const next = { ...prev, doj: value };
        if (next.employment_status === 'probation') {
          next.probation_start_date = value;
          next.probation_duration_months = next.probation_duration_months || '6';
          next.probation_end_date = value
            ? addCalendarMonthsIso(value, next.probation_duration_months)
            : '';
        }
        return next;
      });
    } else if (name === 'employment_status') {
      setSignupForm((prev) => {
        const next = { ...prev, employment_status: value };
        if (value === 'probation') {
          const start = next.probation_start_date || next.doj;
          const duration = next.probation_duration_months || '6';
          next.probation_start_date = start;
          next.probation_duration_months = duration;
          next.probation_end_date = start ? addCalendarMonthsIso(start, duration) : '';
        }
        return next;
      });
    } else if (name === 'probation_duration_months') {
      setSignupForm((prev) => {
        const duration = value;
        const start = prev.probation_start_date || prev.doj;
        return {
          ...prev,
          probation_duration_months: duration,
          probation_end_date: start && duration ? addCalendarMonthsIso(start, duration) : prev.probation_end_date,
        };
      });
    } else if (name === 'probation_start_date') {
      setSignupForm((prev) => {
        const duration = prev.probation_duration_months || '6';
        return {
          ...prev,
          probation_start_date: value,
          probation_end_date: value ? addCalendarMonthsIso(value, duration) : '',
        };
      });
    } else if (name === 'probation_end_date') {
      setSignupForm((prev) => {
        const start = prev.probation_start_date || prev.doj;
        const derivedRaw = durationMonthsFromDates(start, value);
        const derived = derivedRaw
          ? (Math.abs(Number(derivedRaw) - 3) <= Math.abs(Number(derivedRaw) - 6) ? '3' : '6')
          : null;
        return {
          ...prev,
          probation_end_date: value,
          ...(derived ? { probation_duration_months: derived } : {}),
        };
      });
    } else {
      setSignupForm(prev => ({ ...prev, [name]: value }));
    }
    setSignupError('');
  };

  const handleSignupSubmit = async (e) => {
    e.preventDefault();
    setSignupError('');
    const { user_name, first_name, email, emp_id, mobile, doj, emp_type, circle } = signupForm;
    const isUpdate = !!signupEditEmail;
    if (!signupNotice.valid) {
      setSignupError('Check the notice period and select a whole number from 1 to 365 days.');
      return;
    }

    if (!isUpdate) {
      if (!user_name?.trim() || !first_name?.trim() || !email?.trim() || !emp_id?.trim() || !mobile?.trim() || !doj || !emp_type || !circle || !signupForm.designation || !signupForm.employment_status) {
        setSignupError('Please fill in all required fields (UserName, Full Name, Email, Employee ID, Mobile, DOJ, Department, Circle, Designation, Employment Status).');
        return;
      }
      if (mobile.length !== 10) {
        setSignupError('Mobile number must be exactly 10 digits.');
        return;
      }
    } else {
      const mobileTrim = (mobile || '').trim().replace(/\s/g, '');
      if (mobileTrim && mobileTrim.length !== 10) {
        setSignupError('Mobile number must be exactly 10 digits.');
        return;
      }
      const emailNorm = (email || '').replace(/\s+/g, '').trim().toLowerCase();
      if (emailNorm && !emailNorm.includes('@')) {
        setSignupError('Please enter a valid email address.');
        return;
      }
    }

    if (signupForm.employment_status === 'probation') {
      const start = signupForm.probation_start_date || doj;
      const duration = Number(signupForm.probation_duration_months) || 6;
      const expectedEnd = start ? addCalendarMonthsIso(start, duration) : '';
      if (signupForm.probation_end_date && expectedEnd && signupForm.probation_end_date !== expectedEnd) {
        setSignupError(
          `Probation end date must equal start date plus duration (${expectedEnd}).`
        );
        return;
      }
    }

    const token = getAccessToken();
    if (!token) {
      setSignupError('Please log in to create an employee account.');
      return;
    }
    setSignupSubmitting(true);
    setSignupSuccessMessage('');
    try {
      if (signupEditEmail) {
        const updateBody = signupEditOriginal
          ? buildEmployeeUpdatePayload(signupForm, signupEditOriginal)
          : {};
        if (signupForm.noticeChoice != null && signupNotice.days !== signupEditOriginal?.notice_period_days) {
          updateBody.notice_period_days = signupNotice.days;
        }
        if (updateBody.circle) {
          if (!circleEffectiveFrom) {
            setSignupError('Please enter the effective date when the employee started working in the new circle.');
            setSignupSubmitting(false);
            return;
          }
          updateBody.circle_effective_from = circleEffectiveFrom;
          if (circleTransferNotes.trim()) {
            updateBody.circle_transfer_notes = circleTransferNotes.trim();
          }
        }
        if (Object.keys(updateBody).length === 0) {
          setSignupError('No changes to save.');
          setSignupSubmitting(false);
          return;
        }
        // Update existing employee (partial — only changed fields)
        const res = await fetch(
          `${HR_API_BASE}/employee/by-email/${encodeURIComponent(signupEditEmail)}`,
          {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
            body: JSON.stringify(updateBody)
          }
        );
        const data = await res.json().catch(() => ({}));
        if (res.ok && data.success) {
          setSignupSuccess(true);
          setSignupSuccessMessage(data.message || '');
          const pendingFields = new Set(data.pending_fields || []);
          if (updateBody.notice_period_days != null) {
            const savedDays = pendingFields.has('notice_period_days')
              ? signupEditOriginal.notice_period_days : updateBody.notice_period_days;
            setSignupEditOriginal(prev => ({ ...prev, notice_period_days: savedDays }));
            setSignupForm(prev => ({ ...prev, notice_period_days: savedDays, noticeChoice: null }));
          }
          const updatedEmail = (updateBody.email || signupEditEmail || '').toLowerCase();
          if (updateBody.email) {
            setSignupEditEmail(updateBody.email);
            persistSignupEditEmail(updateBody.email);
            setSignupEditOriginal((prev) => (prev ? { ...prev, email: updateBody.email } : prev));
          }
          setUpdateSignupSearchSnapshot((prev) => {
            if (!prev?.employees?.length || !signupEditEmail) return prev;
            const norm = (v) => (v ?? '').toString().trim().toLowerCase();
            const newCircle = pendingFields.has('circle')
              ? norm(signupEditOriginal?.circle)
              : norm(signupForm.circle);
            const newEmpType = pendingFields.has('emp_type')
              ? norm(signupEditOriginal?.emp_type)
              : norm(signupForm.emp_type);
            const filterCircle = norm(prev.filters?.circle);
            const filterEmpType = norm(prev.filters?.emp_type);
            const stillInSearchFilters = newCircle === filterCircle && newEmpType === filterEmpType;
            const emailLower = signupEditEmail.toLowerCase();
            let nextEmployees = prev.employees.map((emp) =>
              (emp.email || '').toLowerCase() === emailLower
                ? {
                    ...emp,
                    email: updateBody.email || emp.email,
                    emp_id: emp_id.trim() || emp.emp_id,
                    first_name: first_name.trim() || emp.first_name,
                    mobile: updateBody.mobile || emp.mobile,
                  }
                : emp
            );
            if (!stillInSearchFilters) {
              nextEmployees = nextEmployees.filter(
                (emp) => (emp.email || '').toLowerCase() !== emailLower
                  && (emp.email || '').toLowerCase() !== updatedEmail
              );
            }
            return { ...prev, employees: nextEmployees };
          });
          setUpdateSignupListRefreshKey((k) => k + 1);
        } else {
          setSignupError(data.message || 'Failed to update employee.');
        }
      } else {
        // Create new employee
        const res = await fetch(`${HR_API_BASE}/signup`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
          body: JSON.stringify({
            user_name: user_name.trim(),
            first_name: first_name.trim(),
            email: email.replace(/\s+/g, "").trim().toLowerCase(),
            emp_id: emp_id.trim(),
            mobile: mobile.trim().replace(/\s/g, ''),
            doj,
            emp_type,
            circle,
            designation: (signupForm.designation || '').trim(),
            notice_period_days: signupNotice.days,
            notice_source: signupNotice.source,
            employment_status: signupForm.employment_status,
            ...(signupForm.employment_status === 'probation' ? {
              probation_start_date: signupForm.probation_start_date || doj,
              probation_end_date: signupForm.probation_end_date,
              probation_duration_months: Number(signupForm.probation_duration_months) || 6,
            } : {}),
            ...(signupOfferCtc ? { offer_annual_ctc: Number(signupOfferCtc) } : {}),
            ...(signupCandidateId ? { candidate_id: signupCandidateId } : {}),
          })
        });
        const data = await res.json().catch(() => ({}));
        if (res.ok && data.success) {
          setSignupSuccess(true);
          setSignupSuccessMessage(data.message || '');
          setSignupForm({ ...EMPTY_SIGNUP_FORM });
          setSignupOfferCtc(null);
          setSignupCandidateId(null);
        } else {
          setSignupError(data.message || 'Failed to create account.');
        }
      }
    } catch (err) {
      console.error(err);
      setSignupError('Network error. Please try again.');
    } finally {
      setSignupSubmitting(false);
    }
  };

  const [selectedEmployeeForAction, setSelectedEmployeeForAction] = useState(() => readStoredSelectedEmployee());
  const [employee360InitialTab, setEmployee360InitialTab] = useState(() => {
    try {
      return localStorage.getItem(HR_EMPLOYEE_360_TAB_KEY) || 'profile';
    } catch {
      return 'profile';
    }
  });
  const [leaveUpdationContext, setLeaveUpdationContext] = useState(null);

  const openEmployeeView = useCallback((nextView, employee, tab = 'profile') => {
    if (!employee) return;
    setSelectedEmployeeForAction(employee);
    persistSelectedEmployee(employee);
    if (nextView === 'employee_360') {
      setEmployee360InitialTab(tab);
      persistEmployee360Tab(tab);
    }
    setView(nextView);
  }, [setView]);

  const clearEmployeeContext = useCallback((fallbackView = 'main', { resetSearch = true } = {}) => {
    setSelectedEmployeeForAction(null);
    persistSelectedEmployee(null);
    setEmployee360InitialTab('profile');
    setOpenDropdownKey(null);
    try {
      localStorage.removeItem(HR_EMPLOYEE_360_TAB_KEY);
    } catch {
      /* ignore */
    }
    if (resetSearch) {
      resetHrSearchFormNavigation();
    }
    setView(fallbackView);
    if (resetSearch) {
      scrollAppToTop();
    }
  }, [setView, resetHrSearchFormNavigation]);

  const goBackToHrSearchForm = useCallback(() => {
    clearEmployeeContext('main', { resetSearch: true });
  }, [clearEmployeeContext]);

  const syncHrSearchFromUrl = useCallback(() => {
    const { showResults, circle, empType } = readHrSearchFromUrl();
    setShowSearchResults(showResults);
    if (circle) setSelectedCircle(circle);
    if (empType) setSelectedEmployeeType(empType);
    if (!showResults) {
      setOpenDropdownKey(null);
    }
  }, []);

  // Browser back/forward only — do not re-sync from URL on every render (fights in-app Back to Search).
  useEffect(() => {
    const onPopState = () => syncHrSearchFromUrl();
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, [syncHrSearchFromUrl]);

  // If UI is on the search form but URL still has ?hr_search=, strip it (e.g. after usePersistedView push).
  useEffect(() => {
    if (view !== 'main' || showSearchResults) return;
    const { showResults } = readHrSearchFromUrl();
    if (!showResults) return;
    replaceHrUrlToSearchForm();
  }, [view, showSearchResults]);

  // If an employee-context view is restored without employee data, fall back to dashboard
  useEffect(() => {
    if (HR_EMPLOYEE_CONTEXT_VIEWS.has(view) && !selectedEmployeeForAction) {
      const restored = readStoredSelectedEmployee();
      if (restored) {
        setSelectedEmployeeForAction(restored);
        return;
      }
      setView('main');
    }
  }, [view, selectedEmployeeForAction, setView]);

  // Keep selected employee in sync while browsing employee_* pages
  useEffect(() => {
    if (HR_EMPLOYEE_CONTEXT_VIEWS.has(view) && selectedEmployeeForAction) {
      persistSelectedEmployee(selectedEmployeeForAction);
      return;
    }
    if (!HR_EMPLOYEE_CONTEXT_VIEWS.has(view) && selectedEmployeeForAction) {
      setSelectedEmployeeForAction(null);
      persistSelectedEmployee(null);
    }
    if (view !== 'employee_360' && typeof window !== 'undefined') {
      try {
        const params = new URLSearchParams(window.location.search);
        if (!params.has('tab')) return;
        params.delete('tab');
        const search = params.toString();
        const nextUrl = `${window.location.pathname}${search ? `?${search}` : ''}${window.location.hash || ''}`;
        const current = `${window.location.pathname}${window.location.search}${window.location.hash || ''}`;
        if (nextUrl !== current) {
          window.history.replaceState(window.history.state, '', nextUrl);
        }
      } catch {
        /* ignore */
      }
    }
  }, [view, selectedEmployeeForAction]);

  const stats = [
    { title: 'Employees', value: String(counts.enabled_employees ?? counts.total_employees), subtitle: 'Enabled', icon: Users, color: 'blue' },
    { title: 'New Hires', value: String(counts.new_joinees_last_30_days), subtitle: 'Last 30 days', icon: UserPlus, color: 'green', destination: 'new_hires_report' },
    { title: 'Active', value: String(counts.today_punch_in_count), subtitle: 'Punched in', icon: UserCheck, color: 'teal' },
    { title: 'OffBoard', value: String(counts.exits_this_month ?? 0), subtitle: 'This month', icon: TrendingDown, color: 'red', destination: 'exits_report', notificationCount: counts.separations_attention ?? 0, notificationLabel: 'separation requests awaiting HR action' },
    { title: 'Probation', value: String(counts.probations_ending_30_days ?? 0), subtitle: '≤30 days', icon: AlertTriangle, color: 'amber', notificationCount: counts.inbox_probation ?? 0, notificationLabel: 'probation reviews awaiting HR action', destination: 'probation_reviews' },
    { title: 'Employee letters', value: String(counts.pending_employee_letter_count ?? 0), subtitle: 'Pending', icon: FileCheck, color: 'pink', notificationCount: (counts.pending_employee_letter_count ?? 0), notificationLabel: 'letter requests awaiting HR action', destination: 'noc_requests' },
  ];

  const updateOptions = [
    { title: 'Sign Up', icon: UserPlus, description: 'Register a new employee in HRMS' },
    { title: 'Generate Official Email', icon: MailPlus, description: 'Ask IT to generate an email ID, then Sign Up with it' },
    { title: 'Bulk Employee Import', icon: Upload, description: 'Import employees from CSV template' },
    { title: 'Update_SignUp', icon: UserCog, description: 'Modify signup details' },
    { title: 'Request to Admin', icon: Inbox, description: 'Write a request for Admin to review, such as a new department or circle' },
    { title: 'Request History', icon: History, description: 'Track Admin approvals and rejections for HR requests' },
    { title: 'Circle Transfer History', icon: ArrowRightLeft, description: 'View circle changes with effective dates' },
    { title: 'News Feed', icon: Newspaper, description: 'Company announcements' },
    { title: 'Leave Application Updation', icon: FileText, description: 'Update leave dates/status with auto balance sync' },
    { title: 'Attendance change requests', icon: Clock, description: 'See leave, work-from-home, and punch changes after the manager decides' },
    { title: 'Proxy Leave Report', icon: BarChart3, description: 'HR/manager leaves applied on behalf of employees' },
    { title: 'Assessment Invite', icon: FileCheck, description: 'Send secure 15-minute assessment links and evaluate submissions' },
    { title: 'Update Manager', icon: UserCog, description: 'Change manager assignments' },
    { title: 'Organization Chart', icon: Users, description: 'View L1/L2/L3 reporting hierarchy' },
    { title: 'Compensation', icon: BarChart3, description: 'Increment cycles and salary revision approvals' },
    { title: 'Workforce Planning', icon: Users, description: 'Headcount budget vs actual by circle and department' },
    { title: 'Add Locations', icon: MapPin, description: 'Add office locations' },
    { title: 'Geo Analytics', icon: BarChart3, description: 'Geo monitoring, audit, config tuning, and troubleshooting' },
    { title: 'Offboarding Dashboard', icon: TrendingDown, description: 'Separation requests, NOC clearances, and Admin exit submit' },
    { title: 'Employee Letters', icon: FileCheck, description: 'Prepare employee letters and track Admin approval' },
    { title: 'Ex-Employee Document Sharing', icon: Share2, description: 'Send time-limited document links to former staff' },
    { title: 'Leave Accrual Monitor', icon: FileCheck, description: 'Monitor PL/CL scheduler runs' },
    { title: 'Probation Reviews', icon: UserCheck, description: 'Review manager feedback and record probation decisions' },
    { title: 'Holiday Calendar', icon: FileText, description: 'View yearly holiday list' },
    { title: 'Biometric Attendance', icon: Clock, description: 'View raw biometric scans and daily first/last attendance' },
  ];

  const isUpdateOptionAllowed = (title) => {
    if (title === 'Assessment Invite') return hasFeature('hr_assessment_invite');
    if (title === 'Ex-Employee Document Sharing') return hasFeature('hr_ex_employee_docs');
    return true;
  };

  const visibleUpdateOptions = updateOptions
    .filter((o) => isUpdateOptionAllowed(o.title))
    .filter((o) => HR_SHOW_PAY_MODULES || !isPayModuleTitle(o.title))
    .map(enrichModuleOption);

  const [moduleSearch, setModuleSearch] = useState('');
  const [moduleCategory, setModuleCategory] = useState('all');
  const [recentModuleTitles, setRecentModuleTitles] = useState(() => getRecentModuleTitles());

  const refreshRecentModules = useCallback(() => {
    setRecentModuleTitles(getRecentModuleTitles());
  }, []);

  useEffect(() => {
    if (view === 'updates' || view === 'main') {
      refreshRecentModules();
    }
  }, [view, refreshRecentModules]);

  useEffect(() => {
    if (!HR_SHOW_PAY_MODULES && moduleCategory === 'pay') {
      setModuleCategory('all');
    }
  }, [moduleCategory]);

  useEffect(() => {
    if (!HR_SHOW_PAY_MODULES && isPayView(view)) {
      setView('updates');
    }
  }, [view, setView]);

  useEffect(() => {
    scrollAppToTop();
    const raf = requestAnimationFrame(() => scrollAppToTop());
    const t1 = window.setTimeout(() => scrollAppToTop(), 50);
    const t2 = window.setTimeout(() => scrollAppToTop(), 200);

    return () => {
      cancelAnimationFrame(raf);
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, [view, selectedEmployeeForAction?.id]);

  useEffect(() => {
    const contentArea = document.querySelector('.app-layout > .content-area');
    if (!contentArea) return undefined;

    if (view === 'updates') {
      contentArea.classList.add('content-area--hr-modules');
      contentArea.scrollTop = 0;
    } else {
      contentArea.classList.remove('content-area--hr-modules');
    }

    return () => {
      contentArea.classList.remove('content-area--hr-modules');
    };
  }, [view]);

  const groupedModules = useMemo(
    () => buildGroupedModules(visibleUpdateOptions, {
      search: moduleSearch,
      category: moduleCategory,
      isAllowed: isUpdateOptionAllowed,
    }),
    [visibleUpdateOptions, moduleSearch, moduleCategory],
  );

  const groupedModuleCount = useMemo(
    () => groupedModules.reduce((n, g) => n + g.modules.length, 0),
    [groupedModules],
  );

  const pinnedModules = useMemo(
    () => resolvePinnedModules(visibleUpdateOptions, { isAllowed: isUpdateOptionAllowed }),
    [visibleUpdateOptions],
  );

  const recentModulesHub = useMemo(() => {
    if (moduleSearch.trim() || moduleCategory !== 'all') return [];
    return resolveRecentModules(visibleUpdateOptions).map((option) => ({
      ...option,
      groupId: groupIdForTitle(option.title),
    }));
  }, [visibleUpdateOptions, recentModuleTitles, moduleSearch, moduleCategory]);

  const dashboardRecentModules = useMemo(() => {
    const pinnedSet = new Set(pinnedModules.map((o) => o.title));
    return resolveRecentModules(visibleUpdateOptions, { limit: DASHBOARD_RECENT_LIMIT + 3 })
      .filter((o) => !pinnedSet.has(o.title))
      .slice(0, DASHBOARD_RECENT_LIMIT)
      .map((option) => ({
        ...option,
        groupId: groupIdForTitle(option.title),
      }));
  }, [visibleUpdateOptions, pinnedModules, recentModuleTitles]);

  const employeeDetailsOptions = [
    'Employee 360',
    'Punch In/Out',
  ];

  const fetchSearchResults = useCallback(async (circle, empType, { pushHistory = false } = {}) => {
    if (!circle || !empType) {
      alert('Please select both Circle and Employee Type');
      return false;
    }
    const token = getAccessToken();
    if (!token) {
      alert('Please log in to search employees.');
      return false;
    }
    const generation = searchFetchGenerationRef.current;
    setSearchLoading(true);
    try {
      const res = await fetch(
        `${HR_API_BASE}/search?circle=${encodeURIComponent(circle)}&emp_type=${encodeURIComponent(empType)}`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      const data = await res.json();
      if (generation !== searchFetchGenerationRef.current) return false;
      if (res.ok && data.success && data.employees) {
        setSearchResults(data.employees.map((e) => ({
          name: e.name,
          email: e.email,
          emp_id: e.emp_id || '',
          circle,
          type: empType,
          id: e.id,
        })));
      } else {
        setSearchResults([]);
        if (!data.success && data.message) alert(data.message);
      }
      if (generation !== searchFetchGenerationRef.current) return false;
      setShowSearchResults(true);
      if (pushHistory) {
        applyHrSearchToUrl(true, circle, empType, 'push');
      } else {
        applyHrSearchToUrl(true, circle, empType, 'replace');
      }
      return true;
    } catch (err) {
      console.error(err);
      if (generation !== searchFetchGenerationRef.current) return false;
      setSearchResults([]);
      setShowSearchResults(true);
      if (pushHistory) {
        applyHrSearchToUrl(true, circle, empType, 'push');
      } else {
        applyHrSearchToUrl(true, circle, empType, 'replace');
      }
      return false;
    } finally {
      if (generation === searchFetchGenerationRef.current) {
        setSearchLoading(false);
      }
    }
  }, []);

  const handleSearch = () => {
    fetchSearchResults(selectedCircle, selectedEmployeeType, { pushHistory: true });
  };

  const handleBackToSearch = () => {
    resetHrSearchFormNavigation();
    setView('main');
    scrollAppToTop();
  };

  useEffect(() => {
    if (view !== 'main' || !showSearchResults) return;
    const { circle, empType } = readHrSearchFromUrl();
    if (!circle || !empType || searchResults.length > 0) return;
    fetchSearchResults(circle, empType, { pushHistory: false });
  }, [view, showSearchResults, searchResults.length, fetchSearchResults]);

  const handleDownloadAllFromSearch = async () => {
    if (!selectedCircle || !selectedEmployeeType) {
      alert('Please search by Circle and Employee Type first.');
      return;
    }
    setSearchDownloading(true);
    try {
      const res = await fetch(
        `${HR_API_BASE}/download-excel?circle=${encodeURIComponent(selectedCircle)}&emp_type=${encodeURIComponent(selectedEmployeeType)}&month=${searchDownloadMonth}`,
        { headers: getAuthHeaders() }
      );
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.message || 'Download failed');
      }
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `Attendance_${selectedCircle}_${selectedEmployeeType.replace(/\s+/g, '_')}_${searchDownloadMonth}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (e) {
      alert(e.message || 'Download failed');
    } finally {
      setSearchDownloading(false);
    }
  };

  const extractFilenameFromContentDisposition = (contentDisposition) => {
    if (!contentDisposition) return null;
    const match = contentDisposition.match(/filename\*?=(?:UTF-8''|")?([^";\n]+)/i);
    if (!match) return null;
    try {
      return decodeURIComponent(match[1].replace(/"/g, ''));
    } catch {
      return match[1].replace(/"/g, '');
    }
  };

  const handleDownloadClientAllFromSearch = async () => {
    if (!hasFeature('account_for_client')) {
      alert('For Client export is not included in your subscription plan.');
      return;
    }
    if (!selectedCircle || !selectedEmployeeType) {
      alert('Please search by Circle and Employee Type first.');
      return;
    }
    setSearchClientDownloading(true);
    try {
      const res = await fetch(
        `${ACCOUNTS_API_BASE}/download-excel-client?circle=${encodeURIComponent(selectedCircle)}&emp_type=${encodeURIComponent(selectedEmployeeType)}&month=${searchDownloadMonth}`,
        { headers: getAuthHeaders() }
      );
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.message || 'Client download failed');
      }

      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;

      const contentDisposition = res.headers.get('content-disposition') || '';
      const filenameFromServer = extractFilenameFromContentDisposition(contentDisposition);
      a.download =
        filenameFromServer ||
        `Client_Attendance_${selectedCircle}_${selectedEmployeeType.replace(/\s+/g, '_')}_${searchDownloadMonth}.xlsx`;

      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (e) {
      alert(e.message || 'Client download failed');
    } finally {
      setSearchClientDownloading(false);
    }
  };

  const fetchDashboard = useCallback(async () => {
    const token = getAccessToken();
    if (!token) {
      setDashboardLoading(false);
      return;
    }
    setDashboardLoading(true);
    try {
      const res = await fetch(`${HR_API_BASE}/dashboard`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        setDashboardError('Failed to load dashboard');
        return;
      }
      const data = await res.json();
      if (!data.success) return;
      setCounts({
        total_employees: 0,
        enabled_employees: 0,
        new_joinees_last_30_days: 0,
        today_punch_in_count: 0,
        exits_this_month: 0,
        probations_ending_30_days: 0,
        profile_completion_pct: 0,
        pending_noc_count: 0,
        pending_noc_application_count: 0,
        inbox_total: 0,
        inbox_probation: 0,
        request_history_new: 0,
        separations_attention: 0,
        ...(data.counts || {}),
      });
      setBirthdays(data.birthdays || []);
      setAnniversaries(data.anniversaries || []);
      setDashboardError(null);
      try {
        const inboxRes = await fetch(`${HR_API_BASE}/inbox`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        const inboxData = await inboxRes.json();
        if (inboxRes.ok && inboxData.success) {
          setCounts((prev) => ({
            ...prev,
            inbox_total: inboxData.summary?.total ?? 0,
            inbox_probation: inboxData.summary?.probation ?? 0,
          }));
        }
      } catch {
        /* optional */
      }
      try {
        const seen = getRequestHistorySeenAt();
        const summaryQs = seen ? `?since=${encodeURIComponent(seen)}` : '';
        const histRes = await fetch(`${HR_API_BASE}/employee-change-requests/summary${summaryQs}`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        const histData = await histRes.json().catch(() => ({}));
        if (histRes.ok && histData.success) {
          setCounts((prev) => ({
            ...prev,
            request_history_new: histData.summary?.new_decisions ?? 0,
          }));
        }
      } catch {
        /* optional */
      }
      try {
        const sepRes = await fetch(`${HR_API_BASE}/separations?status=needs_attention`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        const sepData = await sepRes.json().catch(() => ({}));
        if (sepRes.ok && sepData.success) {
          setCounts((prev) => ({
            ...prev,
            separations_attention: sepData.summary?.needs_attention ?? 0,
          }));
        }
      } catch {
        /* optional */
      }
    } catch (err) {
      setDashboardError('Failed to load dashboard');
    } finally {
      setDashboardLoading(false);
    }
  }, []);

  const fetchMasterOptions = useCallback(async () => {
    const token = getAccessToken();
    if (!token) return;
    setMasterLoading(true);
    try {
      const res = await fetch(`${HR_API_BASE}/master/options`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.success) {
        const departments = data.departments || [];
        const circles = data.circles || [];
        setMasterOptions({ departments, circles });
        setSelectedEmployeeType((prev) => {
          if (prev && departments.includes(prev)) return prev;
          return departments[0] || '';
        });
        setSelectedCircle((prev) => {
          if (prev && circles.includes(prev)) return prev;
          return circles[0] || '';
        });
        // Refresh dropdown source of truth; only fix empty/invalid form picks
        // so an in-progress Sign Up is not wiped on soft navigation.
        setSignupForm((prev) => {
          const empOk = !prev.emp_type || departments.includes(prev.emp_type);
          const circleOk = !prev.circle || circles.includes(prev.circle);
          if (empOk && circleOk) return prev;
          return {
            ...prev,
            emp_type: empOk ? prev.emp_type : '',
            circle: circleOk ? prev.circle : '',
          };
        });
      }
    } catch (err) {
      console.error(err);
    } finally {
      setMasterLoading(false);
    }
  }, []);

  // Soft-navigate between HR views (and route revisit) must load fresh data —
  // master lists used by Sign Up / ATS / filters, and hub counts on Updates.
  useRefreshOnNavigate(fetchMasterOptions, [view]);
  useRefreshOnNavigate(() => {
    if (view === 'updates' || view === 'main') {
      fetchDashboard();
    }
  }, [view]);
  
  
     //Added by me 
    // If navigated here with a `view` in location.state, switch to it (e.g. 'updates')
    useEffect(() => {
      if (location && location.state && location.state.view) {
        setView(location.state.view);
      }
    }, [location]);

  // const searchResults = [
  //   { name: 'Amit', email: 'akumar4@saffotech.com', circle: selectedCircle, type: selectedEmployeeType },
  //   { name: 'Neha', email: 'nphatak@saffotech.com', circle: selectedCircle, type: selectedEmployeeType },
  //   { name: 'Plasha', email: 'ppal@saffotech.com', circle: selectedCircle, type: selectedEmployeeType },
  // ];

  useEffect(() => {
    const handleClickOutside = (event) => {
      if (event.target.closest?.('.results-actions')) return;
      if (event.target.closest?.('.dropdown-menu-list--fixed')) return;
      if (dropdownRef.current && !dropdownRef.current.contains(event.target)) {
        setOpenDropdownKey(null);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  useEffect(() => {
    if (openDropdownKey === null) {
      setDropdownPosition(null);
      dropdownEmployeeRef.current = null;
      return;
    }
    const emp = searchResults.find((row) => (row.id ?? row.email) === openDropdownKey);
    if (emp) dropdownEmployeeRef.current = emp;
    const updatePosition = () => {
      const btn = dropdownRef.current?.querySelector('.btn-update-toggle');
      if (!btn) return;
      const rect = btn.getBoundingClientRect();
      const w = 200;
      setDropdownPosition({
        top: rect.bottom + 4,
        left: Math.min(rect.right - w, window.innerWidth - w - 8),
      });
    };
    updatePosition();
    window.addEventListener('scroll', updatePosition, true);
    window.addEventListener('resize', updatePosition);
    return () => {
      window.removeEventListener('scroll', updatePosition, true);
      window.removeEventListener('resize', updatePosition);
    };
  }, [openDropdownKey, searchResults]);

  const toggleDropdown = (employeeKey) => {
    setOpenDropdownKey(openDropdownKey === employeeKey ? null : employeeKey);
  };

  const handleOptionClick = (option, emp) => {
    const employee = emp ?? dropdownEmployeeRef.current;
    setOpenDropdownKey(null);
    dropdownEmployeeRef.current = null;
    if (!employee) return;
    if (option === 'Employee 360') {
      openEmployeeView('employee_360', employee, 'profile');
    } else if (option === 'Profile') {
      openEmployeeView('employee_profile', employee);
    } else if (option === 'Attendance') {
      openEmployeeView('employee_attendance', employee);
    } else if (option === 'Punch In/Out') {
      openEmployeeView('punch_form', employee);
    } else if (option === 'Employee Accounts') {
      if (!hasFeature('hr_employee_accounts')) {
        alert('Employee Accounts is not included in your subscription plan.');
        return;
      }
      openEmployeeView('employee_accounts', employee);
    }
  };

  const handleUpdateCardClick = (title) => {
    if (!isUpdateOptionAllowed(title)) {
      alert('This feature is not included in your subscription plan.');
      return;
    }
    recordRecentModule(title);
    refreshRecentModules();
    if (title === 'Sign Up') {
      resetCreateSignupForm();
      setView('signup');
    }
    else if (title === 'Generate Official Email') {
      setView('generate_official_email');
    }
    else if (title === 'Bulk Employee Import') {
      setView('bulk_employee_import');
    }
    else if (title === 'Update_SignUp') {
      setUpdateSignupSearchSnapshot(null);
      setView('update_signup');
    }
    else if (title === 'Request to Admin') {
      setView('admin_request');
    }
    else if (title === 'Request History') {
      markRequestHistorySeen();
      setCounts((prev) => ({ ...prev, request_history_new: 0 }));
      setView('request_history');
    }
    else if (title === 'Circle Transfer History') {
      setView('circle_transfer_history');
    }
    else if (title === 'News Feed') {
      setView('newsfeed');
    } else if (title === 'Leave Application Updation') {
      setView('leave_updation');
    } else if (title === 'Attendance change requests') {
      setView('attendance_change_requests');
    } else if (title === 'Proxy Leave Report') {
      setView('proxy_leave_report');
    } else if (title === 'Assessment Invite') {
      setView('assessment_invite');
    } else if (title === 'Update Manager') {setView('update_manager');
  }
  else if (title === 'Organization Chart') {
    setView('org_chart');
  }
  else if (title === 'Policy Center') {
    setView('policy_center');
  }
  else if (title === 'Recruitment (ATS)') {
    setView('ats');
  }
  else if (title === 'Compensation') {
    setView('compensation');
  }
  else if (title === 'Workforce Planning') {
    setView('workforce_plan');
  }
   else if (title === 'Add Locations') {
    setView('add_location');
  }
  else if (title === 'Geo Analytics') {
    setView('geo_analytics');
  }
  else if (title === 'Add Assets') {
    setView('add_assets');
  }
  else if (title === 'Employee Letters') {
    setNocRequestsOrigin('updates');
    setView('noc_requests');
  }
  else if (title === 'Offboarding Dashboard') {
    setView('offboarding_dashboard');
  }
  else if (title === 'Exit Employee') {
    // Hub card removed — keep reachable via Offboarding Dashboard.
    setView('offboarding_dashboard');
  }
  else if (title === 'Ex-Employee Document Sharing') {
    setView('ex_employee_doc_share');
  }
else if (title === 'Leave Accrual Monitor') {
  setView('leave_accrual_monitor');
}
else if (title === 'Probation Reviews') {
  setView('probation_reviews');
}
else if (title === 'Holiday Calendar') {
  setView('holiday_calendar');
}
else if (title === 'Biometric Attendance') {
  setView('biometric_attendance');
}
    else {
      console.log(`Navigating to ${title}`);
    }
  };
if (view === 'ex_employee_doc_share') {
    return <ExEmployeeDocumentSharing onBack={() => setView('updates')} />;
  }

  if (view === 'hr_inbox') {
    return (
      <HRInbox
        onBack={() => setView('main')}
        onNavigate={(targetView, ctx) => {
          if (targetView === 'employee_360' && ctx?.employee) {
            openEmployeeView('employee_360', ctx.employee, ctx.tab || 'profile');
            return;
          }
          if (targetView === 'leave_updation' && ctx?.leaveContext) {
            setLeaveUpdationContext(ctx.leaveContext);
            setView('leave_updation');
            return;
          }
          if (targetView === 'separation_detail' && ctx?.resignationId) {
            setSelectedSeparationId(ctx.resignationId);
            setSeparationOrigin('hr_inbox');
          }
          if (targetView === 'noc_requests' || targetView === 'noc_application_requests') {
            setNocRequestsOrigin('hr_inbox');
          }
          setView(targetView);
        }}
      />
    );
  }

  if (view === 'noc_application_requests') {
    return <HRNocApplicationRequests onBack={() => setView('hr_inbox')} />;
  }

  if (view === 'bulk_employee_import') {
    return <BulkEmployeeImport onBack={() => setView('updates')} />;
  }

  if (view === 'admin_request') {
    return <HrAdminRequest onBack={() => setView('updates')} />;
  }

  if (view === 'request_history') {
    return (
      <HrRequestHistory
        onBack={() => {
          markRequestHistorySeen();
          setCounts((prev) => ({ ...prev, request_history_new: 0 }));
          setView('updates');
        }}
      />
    );
  }

  if (view === 'org_chart') {
    return (
      <OrgChart
        onBack={() => setView('updates')}
        circleOptions={masterOptions.circles}
        empTypeOptions={masterOptions.departments}
      />
    );
  }

  if (view === 'policy_center') {
    return (
      <HRPolicyCenter
        onBack={() => setView('updates')}
        circleOptions={masterOptions.circles}
        empTypeOptions={masterOptions.departments}
      />
    );
  }

  if (view === 'ats') {
    return (
      <HRATS
        onBack={() => setView('updates')}
        onConvertToSignup={openSignupFromCandidate}
        circleOptions={masterOptions.circles}
        empTypeOptions={masterOptions.departments}
      />
    );
  }

  if (view === 'compensation') {
    return <HRCompensation onBack={() => setView('updates')} />;
  }

  if (view === 'workforce_plan') {
    return (
      <HRWorkforcePlan
        onBack={() => setView('updates')}
        circleOptions={masterOptions.circles}
        empTypeOptions={masterOptions.departments}
      />
    );
  }

  if (view === 'add_assets') {
    return <AddAssets onBack={() => setView('updates')} />;
  }

  if (view === 'circle_transfer_history') {
    return (
      <CircleTransferHistory
        onBack={() => setView('updates')}
        circleOptions={masterOptions.circles}
      />
    );
  }

  if (view === 'update_signup') {
    return (
      <UpdateSignUp
        onBack={() => setView('updates')}
        onOpenSignupForEmployee={openSignupForEdit}
        empTypeOptions={masterOptions.departments}
        circleOptions={masterOptions.circles}
        persistedSearch={updateSignupSearchSnapshot}
        onPersistSearch={setUpdateSignupSearchSnapshot}
        listRefreshKey={updateSignupListRefreshKey}
      />
    );
  }

  if (view === 'newsfeed') {
  return <AddNewsFeed onBack={() => setView('updates')} empTypeOptions={masterOptions.departments} circleOptions={masterOptions.circles} />;
}
if (view === 'attendance_change_requests') {
  return <HrAttendanceChanges onBack={() => setView('updates')} />;
}
if (view === 'leave_updation'){
  return (
    <LeaveApplicationUpdation
      onBack={() => { setView('updates'); setLeaveUpdationContext(null); }}
      empTypeOptions={masterOptions.departments}
      circleOptions={masterOptions.circles}
      initialContext={leaveUpdationContext}
    />
  );
}
if (view === 'proxy_leave_report') {
  return (
    <HRProxyLeaveReport
      onBack={() => setView('updates')}
      empTypeOptions={masterOptions.departments}
      circleOptions={masterOptions.circles}
    />
  );
}
if (view === 'assessment_invite'){
  return <HRAssessmentInvite onBack={() => setView('updates')} empTypeOptions={masterOptions.departments} />
}

if (view === 'update_manager') {
  return <UpdateManager onBack={() => setView('updates')} empTypeOptions={masterOptions.departments} circleOptions={masterOptions.circles} />;
}

if (view === 'add_location') {
  return <AddLocation onBack={() => setView('updates')} />;
}
if (view === 'geo_analytics') {
  return <GeoAnalytics onBack={() => setView('updates')} />;
}
if (view === 'exit_employee') {
  return <ExitEmployee onBack={() => setView('offboarding_dashboard')} />;
}

if (view === 'separation_detail' && selectedSeparationId) {
  return (
    <SeparationDetail
      resignationId={selectedSeparationId}
      onBack={() => {
        setSelectedSeparationId(null);
        setView(separationOrigin);
      }}
    />
  );
}

if (view === 'offboarding_dashboard' || view === 'separation_detail') {
  return (
    <OffboardingDashboard
      onBack={() => setView('updates')}
      onOpenExitEmployee={() => setView('exit_employee')}
      onOpenSeparationDetail={(id) => {
        setSeparationOrigin('offboarding_dashboard');
        setSelectedSeparationId(id);
        setView('separation_detail');
      }}
    />
  );
}

if (view === 'leave_accrual_monitor') {
  return <LeaveAccrualSummary onBack={() => setView('updates')} />;
}

if (view === 'generate_official_email') {
  return (
    <HROfficialEmailRequests
      onBack={() => setView('updates')}
      onSignupWithEmail={(row) => {
        setSignupSuccess(false);
        setSignupError('');
        setSignupEditEmail(null);
        persistSignupEditEmail(null);
        setSignupRestoreLoading(false);
        setSignupForm((prev) => ({
          ...prev,
          email: row.generated_email || prev.email,
          first_name: row.candidate_name || prev.first_name,
          ...(row.designation ? { designation: row.designation } : {}),
          ...(row.department ? { emp_type: row.department } : {}),
          ...(row.circle ? { circle: row.circle } : {}),
        }));
        setView('signup');
      }}
    />
  );
}

if (view === 'probation_reviews') {
  return <HRProbationReviews onBack={() => setView('updates')} />;
}

if (view === 'new_hires_report' || view === 'exits_report') {
  return (
    <HRLifecycleReport
      kind={view === 'exits_report' ? 'exits' : 'new_hires'}
      onBack={() => setView('main')}
      onOpenOffboarding={() => setView('offboarding_dashboard')}
    />
  );
}

if (view === 'holiday_calendar') {
  return <HolidayCalendar onBack={() => setView('updates')} />;
}

if (view === 'biometric_attendance') {
  return <BiometricAttendance onBack={() => setView('updates')} />;
}

// Simple placeholder view for Add Circle & Employee Type card
if (view === 'add_circle_type') {
  return (
    <div className="add-circle-placeholder">
      <button type="button" className="btn-back-updates" onClick={() => setView('updates')}>
        <ArrowLeft size={16} /> Back to Updates
      </button>
      <div style={{padding:20}}>
        <h2>Add Circle & Employee Type</h2>
        <p>This view is a placeholder. Implement the add forms here when ready.</p>
      </div>
    </div>
  );
}
if (view === 'noc_requests') {
  return <HRNocApplicationRequests onBack={() => setView(nocRequestsOrigin)} />;
}

  // ----- Search Employee actions: Employee 360, Profile, Attendance, Punch In/Out -----
  if (view === 'employee_360' && selectedEmployeeForAction) {
    return (
      <HREmployee360
        employee={selectedEmployeeForAction}
        initialTab={employee360InitialTab}
        onBack={goBackToHrSearchForm}
        onTabChange={(tab) => {
          setEmployee360InitialTab(tab);
          try {
            localStorage.setItem(HR_EMPLOYEE_360_TAB_KEY, tab);
          } catch {
            /* ignore */
          }
        }}
        ProfileView={HrEmployeeProfileView}
        AttendanceView={HrEmployeeAttendanceView}
        AccountsView={hasFeature('hr_employee_accounts') ? HrEmployeeAccountsView : null}
      />
    );
  }
  if (view === 'employee_profile' && selectedEmployeeForAction) {
    return (
      <HrEmployeeProfileView
        employee={selectedEmployeeForAction}
        onBack={goBackToHrSearchForm}
      />
    );
  }
  if (view === 'employee_attendance' && selectedEmployeeForAction) {
    return (
      <HrEmployeeAttendanceView
        employee={selectedEmployeeForAction}
        onBack={goBackToHrSearchForm}
      />
    );
  }
  if (view === 'punch_form' && selectedEmployeeForAction) {
    return (
      <HrPunchFormView
        employee={selectedEmployeeForAction}
        onBack={goBackToHrSearchForm}
      />
    );
  }
  if (view === 'employee_accounts' && selectedEmployeeForAction) {
    return (
      <HrEmployeeAccountsView
        employee={selectedEmployeeForAction}
        onBack={goBackToHrSearchForm}
      />
    );
  }

  // VIEW 1: SIGN UP PAGE (create new or update existing)
  if (view === 'signup') {
    const isEditMode = !!signupEditEmail;
    const normCircle = (v) => (v ?? '').toString().trim().toLowerCase();
    const circleChangedInEdit =
      isEditMode &&
      signupEditOriginal &&
      normCircle(signupForm.circle) !== normCircle(signupEditOriginal.circle);
    const requiredMark = isEditMode ? null : <b> *</b>;
    const leaveSignup = () => {
      const backToUpdateSignUpSearch = !!signupEditEmail;
      setSignupEditEmail(null);
      setSignupEditOriginal(null);
      persistSignupEditEmail(null);
      setSignupRestoreLoading(false);
      setCircleTransferNotes('');
      setSignupError("");
      if (backToUpdateSignUpSearch) {
        setUpdateSignupListRefreshKey((k) => k + 1);
      }
      setView(backToUpdateSignUpSearch ? "update_signup" : "updates");
    };
    return (
      <div className="ea-page">

        <div className="ea-shell">
          <button
            type="button"
            className="ea-back"
            onClick={leaveSignup}
          >
            <ArrowLeft size={16} /> {isEditMode ? "Back to Search" : "Back to Updates"}
          </button>

          <div className="ea-editor">
            <header className="ea-header">
              <div>
                <h1>{isEditMode ? 'Edit employee details' : 'Create employee account'}</h1>
                <p>{isEditMode
                  ? 'Job details and notice period changes follow your company’s approval policy.'
                  : 'If approval is required, the employee can sign in once an admin approves the account.'}</p>
              </div>
              {!isEditMode && <small><b>*</b> Required fields</small>}
            </header>
            {signupRestoreLoading && <p className="ea-info" role="status">Loading employee details…</p>}
            {signupSuccess && (
              <p className="ea-success" role="status">
                {signupSuccessMessage || (isEditMode ? 'Employee details updated.' : 'Employee account created.')}
              </p>
            )}
            {signupOfferCtc && !isEditMode ? (
              <div className="ea-info">
                Offer annual CTC from ATS: <strong>₹{Number(signupOfferCtc).toLocaleString('en-IN')}</strong> (validated against compensation band on submit)
                {signupCandidateId ? (
                  <span> · Candidate #{signupCandidateId} will be marked hired on success.</span>
                ) : null}
              </div>
            ) : null}
            <form onSubmit={handleSignupSubmit} aria-busy={signupRestoreLoading || signupSubmitting}>
              <fieldset disabled={signupRestoreLoading || signupSubmitting}>
              <section className="ea-section">
                <h2><span><ContactRound size={19} /></span>Account details</h2>
                <div className="ea-grid">
                  <div className="ea-field">
                    <label htmlFor="ea-first_name">Full name{requiredMark}</label>
                    <input id="ea-first_name" name="first_name" type="text" placeholder="Employee’s full name"
                      value={signupForm.first_name} onChange={handleSignupChange} />
                  </div>
                  <div className="ea-field">
                    <label htmlFor="ea-user_name">Username{requiredMark}</label>
                    <input id="ea-user_name" name="user_name" type="text" placeholder="Choose a unique username"
                      value={signupForm.user_name} onChange={handleSignupChange} />
                  </div>
                  <div className="ea-field">
                    <label htmlFor="ea-email">Email address{requiredMark}</label>
                    <input id="ea-email" name="email" type="email" placeholder="name@company.com"
                      value={signupForm.email} onChange={handleSignupChange} />
                  </div>
                  <div className="ea-field">
                    <label htmlFor="ea-mobile">Mobile number{requiredMark}</label>
                    <input id="ea-mobile" name="mobile" type="text" inputMode="numeric" pattern="[0-9]*" maxLength={10} placeholder="10-digit number"
                      value={signupForm.mobile} onChange={handleSignupChange} />
                  </div>
                  </div>
                </section>

                <section className="ea-section ea-job">
                  <h2><span><BriefcaseBusiness size={19} /></span>Job details</h2>
                  <div className="ea-grid ea-three">
                  <div className="ea-field">
                    <label htmlFor="ea-emp_id">Employee ID{requiredMark}</label>
                    <input id="ea-emp_id" name="emp_id" type="text" placeholder="e.g. EMP001"
                      value={signupForm.emp_id} onChange={handleSignupChange} />
                  </div>
                  <div className="ea-field">
                    <label htmlFor="ea-doj">Date of joining{requiredMark}</label>
                    <input id="ea-doj" name="doj" type="date"
                      value={signupForm.doj} onChange={handleSignupChange} />
                  </div>
                  <div className="ea-field">
                    <label htmlFor="ea-emp_type">Department{requiredMark}</label>
                    <select id="ea-emp_type" name="emp_type" value={signupForm.emp_type} onChange={handleSignupChange}>
                      <option value="">Select department</option>
                      {masterOptions.departments.map((item) => (
                        <option key={item} value={item}>{item}</option>
                      ))}
                    </select>
                  </div>
                  <div className="ea-field">
                    <label htmlFor="ea-circle">Circle{requiredMark}</label>
                    <select id="ea-circle" name="circle" value={signupForm.circle} onChange={handleSignupChange}>
                      <option value="">Select circle</option>
                      {masterOptions.circles.map((item) => (
                        <option key={item} value={item}>{item}</option>
                      ))}
                    </select>
                  </div>


                  <div className="ea-field">
                    <label htmlFor="signup-designation">Designation{requiredMark}</label>
                    <SearchableDesignationSelect
                      id="signup-designation"
                      value={signupForm.designation}
                      onChange={(designation) => {
                        setSignupForm((prev) => ({ ...prev, designation }));
                        setSignupError('');
                      }}
                      required={!isEditMode}
                    />
                  </div>
                  <div className="ea-field">
                    <label htmlFor="ea-employment_status">Employment status{requiredMark}</label>
                    <select id="ea-employment_status" name="employment_status" value={signupForm.employment_status} onChange={handleSignupChange}>
                      {EMPLOYMENT_STATUS_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>{opt.label}</option>
                      ))}
                    </select>
                  </div>
                </div>

              {circleChangedInEdit ? (
                <div className="ea-transfer ea-grid">
                  <div className="ea-field">
                    <label htmlFor="ea-effective">
                      Effective from <span style={{ color: '#b91c1c' }}>*</span>
                    </label>
                    <input
                      id="ea-effective" type="date"
                      value={circleEffectiveFrom}
                      onChange={(e) => {
                        setCircleEffectiveFrom(e.target.value);
                        setSignupError('');
                      }}
                      required
                    />
                    <p style={{ margin: '6px 0 0', fontSize: '0.85rem', color: '#475569' }}>
                      When the employee started in the new circle.
                    </p>
                  </div>
                  <div className="ea-field" style={{ flex: 1 }}>
                    <label htmlFor="ea-note">Transfer note (optional)</label>
                    <input
                      type="text"
                      id="ea-note" placeholder="Reason for transfer"
                      value={circleTransferNotes}
                      onChange={(e) => setCircleTransferNotes(e.target.value)}
                      maxLength={500}
                    />
                  </div>
                </div>
              ) : null}
              </section>

              <section className="ea-section ea-terms">
                <h2><span><CalendarDays size={19} /></span>Employment terms</h2>
                <NoticePeriod notice={signupNotice} locked={signupForm.notice_locked}
                savedLabel={isEditMode ? 'Current agreement' : signupForm.notice_locked ? 'Issued offer' : 'Offer terms'}
                onChange={noticeChoice => setSignupForm(prev => ({ ...prev, noticeChoice }))} />

              {signupForm.employment_status === 'probation' ? (
                <div className="ea-grid ea-three">
                  <div className="ea-field">
                    <label htmlFor="ea-probation_start_date">Probation start</label>
                    <input id="ea-probation_start_date" name="probation_start_date" type="date" value={signupForm.probation_start_date} onChange={handleSignupChange} />
                  </div>
                  <div className="ea-field">
                    <label htmlFor="ea-probation_end_date">Probation end</label>
                    <input id="ea-probation_end_date" name="probation_end_date" type="date" value={signupForm.probation_end_date} onChange={handleSignupChange} />
                  </div>
                  <div className="ea-field">
                    <label htmlFor="ea-probation_duration_months">Probation duration</label>
                    <select
                      id="ea-probation_duration_months" name="probation_duration_months"
                      value={['3', '6'].includes(String(signupForm.probation_duration_months)) ? String(signupForm.probation_duration_months) : '6'}
                      onChange={handleSignupChange}
                    >
                      <option value="3">3 months</option>
                      <option value="6">6 months</option>
                    </select>
                  </div>
                </div>
              ) : null}

              </section>
              {signupError && <p className="ea-error" role="alert">{signupError}</p>}
              <div className="ea-actions">
                <button type="button" className="ea-cancel" onClick={leaveSignup}>Cancel</button>
                <button type="submit" className="ea-submit" disabled={signupSubmitting || signupRestoreLoading || !signupNotice.valid}>
                  {isEditMode ? <UserCheck size={18} /> : <UserPlus size={18} />}
                  {signupSubmitting ? (signupEditEmail ? 'Updating...' : 'Creating...') : (signupEditEmail ? 'Update Details' : 'Create Account')}
                </button>
              </div>
              </fieldset>
            </form>
          </div>
        </div>
      </div>
    );
  }

  // VIEW 2: UPDATES GRID

  if (view === 'updates') {
    return (
      <div className="hr-main-container hr-modules-page">
        <header className="hr-modules-sticky-head">
          <div className="hr-modules-topbar">
            <button type="button" className="btn-back hr-modules-back" onClick={() => setView('main')}>
              <ArrowLeft size={18} /> Back to HR Management
            </button>
            <label className="hr-modules-search">
              <Search size={17} strokeWidth={2.25} aria-hidden />
              <input
                type="search"
                placeholder="Search modules (e.g. recruitment, leave, offboarding)…"
                value={moduleSearch}
                onChange={(e) => setModuleSearch(e.target.value)}
                aria-label="Search HR modules"
              />
            </label>
          </div>
          <div className="hr-modules-tabs" role="tablist" aria-label="Module categories">
            {HR_MODULE_TABS.map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={moduleCategory === tab.id}
                className={`hr-modules-tab${moduleCategory === tab.id ? ' is-active' : ''}`}
                onClick={() => setModuleCategory(tab.id)}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </header>

        {recentModulesHub.length > 0 ? (
          <section className="hr-modules-recent" aria-label="Recently used modules">
            <header className="hr-modules-recent__head">
              <Clock size={18} aria-hidden />
              <h2>Recently used</h2>
            </header>
            <div className="hr-modules-recent__list">
              {recentModulesHub.map((option) => (
                <button
                  key={option.title}
                  type="button"
                  className={`hr-modules-recent__chip hr-modules-recent__chip--${option.groupId}`}
                  onClick={() => handleUpdateCardClick(option.title)}
                >
                  <option.icon size={16} strokeWidth={2.25} aria-hidden />
                  <span>{option.label}</span>
                </button>
              ))}
            </div>
          </section>
        ) : null}

        {groupedModuleCount === 0 ? (
          <div className="hr-modules-empty">
            <Search size={32} strokeWidth={1.5} />
            <h3>No modules match</h3>
            <p>Try a different search term or category tab.</p>
            <button
              type="button"
              className="hr-modules-empty__reset"
              onClick={() => { setModuleSearch(''); setModuleCategory('all'); }}
            >
              Clear filters
            </button>
          </div>
        ) : (
          groupedModules.map((group) => (
            <section key={group.id} className={`hr-modules-section hr-modules-section--${group.id}`}>
              <header className="hr-modules-section__head">
                <div>
                  <h2 className="hr-modules-section__title">{group.fullLabel}</h2>
                  <p className="hr-modules-section__desc">{group.description}</p>
                </div>
                <span className="hr-modules-section__count">{group.modules.length}</span>
              </header>
              <div className="updates-grid">
                {group.modules.map((option) => {
                  const cardBadge =
                    option.title === 'Probation Reviews' && (counts.inbox_probation || 0) > 0
                      ? counts.inbox_probation
                      : option.title === 'Request History' && (counts.request_history_new || 0) > 0
                        ? counts.request_history_new
                        : option.title === 'Employee Letters' && (counts.pending_employee_letter_count ?? 0) > 0
                          ? (counts.pending_employee_letter_count ?? 0)
                        : option.title === 'Offboarding Dashboard' && (counts.separations_attention || 0) > 0
                          ? counts.separations_attention
                          : 0;
                  return (
                  <div
                    key={option.title}
                    className={`update-card update-card--${group.id}${cardBadge ? ' update-card--has-badge' : ''}`}
                    onClick={() => handleUpdateCardClick(option.title)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        handleUpdateCardClick(option.title);
                      }
                    }}
                    role="button"
                    tabIndex={0}
                  >
                    {cardBadge > 0 ? (
                      <span className="update-card__badge" aria-label={`${cardBadge} pending`}>
                        {cardBadge > 99 ? '99+' : cardBadge}
                      </span>
                    ) : null}
                    <div className="update-icon-box">
                      <option.icon size={22} />
                    </div>
                    <div className="update-text">
                      <h4>{option.label}</h4>
                      <p>{option.description}</p>
                    </div>
                  </div>
                  );
                })}
              </div>
            </section>
          ))
        )}
      </div>
    );
  }

  // VIEW 3: MAIN HR PANEL
  return (
    <div className="hr-main-container hr-dashboard">
      {dashboardLoading && <p className="hr-loading">Loading dashboard...</p>}
      {dashboardError && <p className="hr-error">{dashboardError}</p>}

      {!dashboardLoading && (birthdays.length > 0 || anniversaries.length > 0) && (
        <div className="birthday-anniversary-section">
          {birthdays.length > 0 && (
            <div className="birthday-anniversary-card">
              <div className="card-icon-wrapper">
                <div className="icon-circle">
                  <Cake size={24} className="icon-gold" />
                </div>
              </div>
              <div className="card-content-wrapper">
                <div className="card-header-row">
                  <span className="emoji-cake">🎂</span>
                  <h3 className="card-title-text">Birthday (DOB)</h3>
                </div>
                {birthdays.map((b, i) => (
                  <div key={i} className="employee-celebration-block">
                    <h2 className="employee-name-text">{b.name}</h2>
                    <div className="employee-details-row">
                      <span className="detail-item"><strong className="detail-label">Date:</strong> {formatDateShort(b.dob)}</span>
                      {b.designation && <span className="detail-item"><strong className="detail-label">Designation:</strong> {b.designation}</span>}
                      <span className="detail-item"><strong className="detail-label">Email:</strong> {b.email}</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
          {anniversaries.length > 0 && (
            <div className="birthday-anniversary-card anniversary-card">
              <div className="card-icon-wrapper">
                <div className="icon-circle">
                  <Cake size={24} className="icon-gold" />
                </div>
              </div>
              <div className="card-content-wrapper">
                <div className="card-header-row">
                  <span className="emoji-cake">🎉</span>
                  <h3 className="card-title-text">Work Anniversary (DOJ)</h3>
                </div>
                {anniversaries.map((a, i) => (
                  <div key={i} className="employee-celebration-block">
                    <h2 className="employee-name-text">{a.name}</h2>
                    <div className="employee-details-row">
                      <span className="detail-item"><strong className="detail-label">DOJ:</strong> {formatDateShort(a.doj)}</span>
                      {a.designation && <span className="detail-item"><strong className="detail-label">Designation:</strong> {a.designation}</span>}
                      <span className="detail-item"><strong className="detail-label">Email:</strong> {a.email}</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      <div className="hr-dash-layout">
        <section className="hr-dash-panel hr-dash-panel--overview" aria-label="Workforce overview">
          <div className="hr-dash-panel__head">
            <div>
              <h2 className="hr-dash-panel__title">Workforce overview</h2>
              <p className="hr-dash-panel__sub">Core people metrics updated from live HR data</p>
            </div>
          </div>
          <div className="hr-dash-panel__body">
            <div className="hr-stats-grid">
              {stats.map((stat) => (
                <article
                  key={stat.title}
                  className={`hr-metric-card hr-metric-card--${stat.color}${stat.destination ? ' hr-metric-card--actionable' : ''}`}
                  role={stat.destination ? 'button' : undefined}
                  tabIndex={stat.destination ? 0 : undefined}
                  aria-label={stat.destination ? `${stat.title}: ${stat.value}. ${stat.notificationCount} ${stat.notificationLabel}. Open ${stat.destination === 'probation_reviews' ? 'probation reviews' : stat.destination === 'noc_requests' ? 'employee letters' : 'offboarding'}.` : undefined}
                  onClick={stat.destination ? () => { if (stat.destination === 'noc_requests') setNocRequestsOrigin('updates'); setView(stat.destination); } : undefined}
                  onKeyDown={stat.destination ? (event) => {
                    if (event.key === 'Enter' || event.key === ' ') {
                      event.preventDefault();
                      if (stat.destination === 'noc_requests') setNocRequestsOrigin('updates');
                      setView(stat.destination);
                    }
                  } : undefined}
                >
                  <div className="hr-metric-card__top">
                    <p className="hr-metric-card__label">{stat.title}</p>
                    <div className="hr-metric-card__actions">
                      {stat.notificationCount > 0 && (
                        <span className="hr-metric-card__notification" aria-hidden="true">{stat.notificationCount}</span>
                      )}
                      <div className={`hr-metric-card__icon hr-metric-card__icon--${stat.color}`}>
                        <stat.icon size={15} strokeWidth={2.25} />
                      </div>
                    </div>
                  </div>
                  <p className="hr-metric-card__value">{stat.value}</p>
                  <p className="hr-metric-card__sub">{stat.subtitle}</p>
                </article>
              ))}
            </div>
          </div>
        </section>

        <div className="hr-dash-main">
          <section className="hr-dash-panel hr-dash-panel--search" aria-label="Employee search">
            {!showSearchResults ? (
              <div className="search-section-inner">
                <div className="hr-dash-panel__head">
                  <div>
                    <h3 className="hr-dash-panel__title">Search employees</h3>
                    <p className="hr-dash-panel__sub">Filter by circle and department to update records or export attendance</p>
                  </div>
                </div>
                <div className="hr-dash-panel__body">
                  <div className="hr-search-filters">
                    <div className="hr-search-field">
                      <label htmlFor="hr-dash-circle">Circle</label>
                      <select id="hr-dash-circle" value={selectedCircle} onChange={(e) => setSelectedCircle(e.target.value)}>
                        <option value="">Choose circle</option>
                        {masterOptions.circles.map((item) => (
                          <option key={item} value={item}>{item}</option>
                        ))}
                      </select>
                    </div>
                    <div className="hr-search-field">
                      <label htmlFor="hr-dash-dept">Employee type</label>
                      <select id="hr-dash-dept" value={selectedEmployeeType} onChange={(e) => setSelectedEmployeeType(e.target.value)}>
                        <option value="">Select type</option>
                        {masterOptions.departments.map((item) => (
                          <option key={item} value={item}>{item}</option>
                        ))}
                      </select>
                    </div>
                    <button type="button" className="hr-search-button" onClick={handleSearch} disabled={searchLoading || masterLoading}>
                      <Search size={16} /> {searchLoading || masterLoading ? 'Searching…' : 'Search'}
                    </button>
                  </div>
                </div>
              </div>
            ) : (
              <div className={`hr-search-card hr-search-card--results`}>
                <div className="results-container">
                  <div className="results-header">
                    <h3>Results for {selectedCircle} ({selectedEmployeeType})</h3>
                  </div>
                  <div className="table-outer-wrapper">
                    <div className="table-responsive">
                      <table className="results-table">
                        <thead>
                          <tr>
                            <th>Name</th>
                            <th>Email</th>
                            <th>Circle</th>
                            <th>Type</th>
                            <th>Action</th>
                          </tr>
                        </thead>
                        <tbody>
                          {searchResults.length === 0 ? (
                            <tr>
                              <td colSpan={5} className="hr-search-empty">
                                {searchLoading
                                  ? "Searching…"
                                  : `No employee exists for ${selectedEmployeeType || "this department"} in ${selectedCircle || "this circle"}. Select a different department or circle and search again.`}
                              </td>
                            </tr>
                          ) : searchResults.map((emp) => {
                            const employeeKey = emp.id ?? emp.email;
                            return (
                              <tr key={employeeKey}>
                                <td className="wrap-long">{emp.name}</td>
                                <td className="wrap-long">{emp.email}</td>
                                <td>{emp.circle}</td>
                                <td>{emp.type}</td>
                                <td>
                                  <div className="dropdown-container" ref={openDropdownKey === employeeKey ? dropdownRef : null}>
                                    <button className={`btn-update-toggle ${openDropdownKey === employeeKey ? 'active' : ''}`} onClick={() => toggleDropdown(employeeKey)}>
                                      Update <ChevronDown size={14} className={openDropdownKey === employeeKey ? 'rotate-180' : ''} />
                                    </button>
                                  </div>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>
                  <div className="results-actions">
                    <button type="button" className="btn-outline" onClick={(e) => { e.stopPropagation(); handleBackToSearch(); }}>Back to Search</button>
                    <input type="month" value={searchDownloadMonth} onChange={(e) => setSearchDownloadMonth(e.target.value)} style={{ marginRight: 8 }} />
                    <button type="button" className="btn-success" onClick={(e) => { e.stopPropagation(); handleDownloadAllFromSearch(); }} disabled={searchDownloading}>
                      <Download size={16}/> {searchDownloading ? 'Downloading...' : 'Download Attendance'}
                    </button>
                    {hasFeature('account_for_client') ? (
                      <button
                        type="button"
                        className="btn-success"
                        onClick={(e) => { e.stopPropagation(); handleDownloadClientAllFromSearch(); }}
                        disabled={searchClientDownloading}
                      >
                        <Download size={16}/> {searchClientDownloading ? 'Downloading...' : 'For Client'}
                      </button>
                    ) : null}
                  </div>
                </div>
              </div>
            )}
          </section>
        </div>

        <aside className="hr-dash-aside" aria-label="Quick actions">
          <section className="hr-dash-panel hr-dash-panel--shortcuts">
            <div className="hr-dash-panel__head">
              <div>
                <h2 className="hr-dash-panel__title">Shortcuts</h2>
                <p className="hr-dash-panel__sub">Inbox, recent tools, and all HR modules</p>
              </div>
            </div>
            <div className="hr-shortcuts">
              <button
                type="button"
                className="hr-shortcut hr-shortcut--all-modules"
                onClick={() => setView('updates')}
              >
                <div className="hr-shortcut__icon">
                  <RefreshCw size={20} strokeWidth={2.25} />
                </div>
                <div className="hr-shortcut__text">
                  <span className="hr-shortcut__title">All HR modules</span>
                  <span className="hr-shortcut__desc">Browse by category</span>
                </div>
                <span className="hr-shortcut__badge">{visibleUpdateOptions.length}</span>
                <ChevronRight size={18} className="hr-shortcut__arrow" aria-hidden />
              </button>

              <button
                type="button"
                className="hr-shortcut hr-shortcut--inbox"
                onClick={() => setView('hr_inbox')}
              >
                <div className="hr-shortcut__icon">
                  <Inbox size={20} strokeWidth={2.25} />
                </div>
                <div className="hr-shortcut__text">
                  <span className="hr-shortcut__title">HR Inbox</span>
                  <span className="hr-shortcut__desc">Approvals &amp; tasks</span>
                </div>
                <span className="hr-shortcut__badge">{counts.inbox_total ?? 0}</span>
                <ChevronRight size={18} className="hr-shortcut__arrow" aria-hidden />
              </button>

              {dashboardRecentModules.length > 0 ? (
                <p className="hr-shortcuts__label">Recent</p>
              ) : null}

              {dashboardRecentModules.map((option) => {
                const recentBadge =
                  option.title === 'Probation Reviews' && (counts.inbox_probation || 0) > 0
                    ? counts.inbox_probation
                    : option.title === 'Request History' && (counts.request_history_new || 0) > 0
                      ? counts.request_history_new
                      : option.title === 'Employee Letters' && (counts.pending_employee_letter_count ?? 0) > 0
                        ? (counts.pending_employee_letter_count ?? 0)
                      : option.title === 'Offboarding Dashboard' && (counts.separations_attention || 0) > 0
                        ? counts.separations_attention
                        : 0;
                return (
                <button
                  key={`recent-${option.title}`}
                  type="button"
                  className={`hr-shortcut hr-shortcut--${option.groupId} hr-shortcut--compact`}
                  onClick={() => handleUpdateCardClick(option.title)}
                >
                  <div className="hr-shortcut__icon">
                    <option.icon size={18} strokeWidth={2.25} />
                  </div>
                  <div className="hr-shortcut__text">
                    <span className="hr-shortcut__title">{option.label}</span>
                  </div>
                  {recentBadge > 0 ? (
                    <span className="hr-shortcut__badge hr-shortcut__badge--alert">
                      {recentBadge > 99 ? '99+' : recentBadge}
                    </span>
                  ) : (
                    <ChevronRight size={16} className="hr-shortcut__arrow" aria-hidden />
                  )}
                </button>
                );
              })}

              {pinnedModules.length > 0 ? (
                <p className="hr-shortcuts__label">Pinned</p>
              ) : null}

              {pinnedModules.map((option) => {
                const pinBadge =
                  option.title === 'Probation Reviews' && (counts.inbox_probation || 0) > 0
                    ? counts.inbox_probation
                    : option.title === 'Request History' && (counts.request_history_new || 0) > 0
                      ? counts.request_history_new
                      : option.title === 'Employee Letters' && (counts.pending_employee_letter_count ?? 0) > 0
                        ? (counts.pending_employee_letter_count ?? 0)
                      : option.title === 'Offboarding Dashboard' && (counts.separations_attention || 0) > 0
                        ? counts.separations_attention
                        : 0;
                return (
                <button
                  key={option.title}
                  type="button"
                  className={`hr-shortcut hr-shortcut--${option.groupId}`}
                  onClick={() => handleUpdateCardClick(option.title)}
                >
                  <div className="hr-shortcut__icon">
                    <option.icon size={20} strokeWidth={2.25} />
                  </div>
                  <div className="hr-shortcut__text">
                    <span className="hr-shortcut__title">{option.label}</span>
                    <span className="hr-shortcut__desc">{option.description}</span>
                  </div>
                  {pinBadge > 0 ? (
                    <span className="hr-shortcut__badge hr-shortcut__badge--alert">
                      {pinBadge > 99 ? '99+' : pinBadge}
                    </span>
                  ) : (
                    <ChevronRight size={18} className="hr-shortcut__arrow" aria-hidden />
                  )}
                </button>
                );
              })}

            </div>
          </section>
        </aside>
      </div>
      {showSearchResults && openDropdownKey !== null && dropdownPosition && createPortal(
        <div
          className="dropdown-menu-list dropdown-menu-list--fixed"
          style={{
            position: 'fixed',
            top: dropdownPosition.top,
            left: dropdownPosition.left,
            width: 200,
            minWidth: 160,
            zIndex: 99999,
          }}
        >
          {employeeDetailsOptions.map((option) => (
            <div
              key={option}
              className="dropdown-item"
              role="button"
              tabIndex={0}
              onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); handleOptionClick(option, dropdownEmployeeRef.current); } }}
              onClick={(e) => { e.preventDefault(); e.stopPropagation(); handleOptionClick(option, dropdownEmployeeRef.current); }}
            >
              {option}
            </div>
          ))}
        </div>,
        document.body
      )}
    </div>
  );
}

