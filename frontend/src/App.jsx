import { lazy, Suspense } from "react";
import { createBrowserRouter, RouterProvider, Outlet, Navigate } from "react-router-dom";
import { ScrollToTop } from "./components/layout/ScrollToTop";
import { AppLayout } from "./components/layout/AppLayout";
import { SensitiveDataGate } from "./components/security/SensitiveDataGate";
import { RequirePanel, RequireItOrSelfAssets, RequireMyAssets } from "./components/security/RequirePanel";
import { UserProvider } from "./components/layout/UserContext";
import { OfflineBanner } from "./components/layout/OfflineBanner";
import { AppUpdateBanner } from "./components/layout/AppUpdateBanner";
import { AppRouteError } from "./components/layout/AppRouteError";
import { AttendanceEventsProvider } from "./hooks/useAttendanceEvents";
import { ToastContainer } from "react-toastify";
import "react-toastify/dist/ReactToastify.css";

const page = (importer, name) => lazy(() =>
  importer().then((module) => ({ default: name ? module[name] : module.default }))
);

const HomePage = page(() => import("./pages/Landing page/HomePage"), "HomePage");
const AboutPage = page(() => import("./pages/Landing page/AboutPage"), "AboutPage");
const SetPassword = page(() => import("./pages/SetPassword"));
const ExEmployeeDocumentsPublic = page(() => import("./pages/HR/ExEmployeeDocumentsPublic"), "ExEmployeeDocumentsPublic");
const AssessmentTestPublic = page(() => import("./pages/Assessment/AssessmentTestPublic"));
const OfferAcceptPublic = page(() => import("./pages/HR/OfferAcceptPublic"));
const CompanyKybPublic = page(() => import("./pages/Admin/CompanyKybPublic"));
const Dashboard = page(() => import("./pages/Dashboard/Dashboard"), "Dashboard");
const Notifications = page(() => import("./pages/Notifications/NotificationInbox"));
const Attendance = page(() => import("./pages/Attendance/Attendance"), "Attendance");
const AttendanceChangeRequests = page(() => import("./pages/Attendance/AttendanceChangeRequests"));
const Salary = page(() => import("./pages/Salary/Salary"), "Salary");
const Payslip = page(() => import("./pages/Payslip/Payslip"), "Payslip");
const EmployeeForm16 = page(() => import("./pages/Payslip/EmployeeForm16"), "EmployeeForm16");
const EmployeeTaxProjection = page(() => import("./pages/Payslip/EmployeeTaxProjection"), "EmployeeTaxProjection");
const TaxDeclaration = page(() => import("./pages/TaxDeclaration/TaxDeclaration"), "TaxDeclaration");
const TaxDeclarationFinalProof = page(() => import("./pages/TaxDeclaration/TaxDeclarationFinalProof"), "TaxDeclarationFinalProof");
const TaxDeclarationHistory = page(() => import("./pages/TaxDeclaration/TaxDeclarationHistory"), "TaxDeclarationHistory");
const TaxDeclarationHistoryDetail = page(() => import("./pages/TaxDeclaration/TaxDeclarationHistoryDetail"), "TaxDeclarationHistoryDetail");
const Leaves = page(() => import("./pages/Leaves/Leaves"), "Leaves");
const EmployeeRequestDetails = page(() => import("./pages/Leaves/EmployeeRequestDetails"), "EmployeeRequestDetails");
const CompOffLedger = page(() => import("./pages/Leaves/CompOffLedger"), "CompOffLedger");
const Profile = page(() => import("./pages/Profile/components/Profile"), "Profile");
const Queries = page(() => import("./pages/Query/Queries"), "Queries");
const DepartmentQueryInbox = page(() => import("./pages/Query/DepartmentQueryInbox"), "DepartmentQueryInbox");
const Claims = page(() => import("./pages/Claims/Claims"), "Claims");
const Separation = page(() => import("./pages/Separation/Separation"), "Separation");
const NocApplication = page(() => import("./pages/Separation/NocApplication"));
const Wfh = page(() => import("./pages/Wfh/Wfh"), "Wfh");
const EmployeePerformance = page(() => import("./pages/Performance/EmployeePerformance"), "EmployeePerformance");
const HolidayCalendarUser = page(() => import("./pages/Holiday/HolidayCalendarUser"), "HolidayCalendarUser");
const PayrollSettings = page(() => import("./pages/Account/PayrollSettings"));
const Account = page(() => import("./pages/Account/Account"), "Account");
const Finance = page(() => import("./pages/Finance/Finance"), "Finance");
const Hr = page(() => import("./pages/HR/Hr"), "Hr");
const ArchiveEmployees = page(() => import("./pages/HR/Archive/Archive"));
const ArchiveEmployeeDetails = page(() => import("./pages/HR/Archive/ArchiveEmployeeDetails"));
const ExitEmployee = page(() => import("./pages/HR/ExitEmployee"));
const Admin = page(() => import("./pages/Admin/Admin"));
const AdminAnalytics = page(() => import("./pages/Admin/AdminAnalytics"));
const AdminCrm = page(() => import("./pages/Admin/AdminCrm"));
const AdminLayout = page(() => import("./pages/Admin/AdminLayout"));
const Manager = page(() => import("./pages/Manager/Manager"), "Manager");
const ManagerClaimDetails = page(() => import("./pages/Manager/ManagerClaimDetails"), "ManagerClaimDetails");
const ManagerPerformanceReviews = page(() => import("./pages/Manager/ManagerPerformanceReviews"), "ManagerPerformanceReviews");
const ITPanel = page(() => import("./pages/IT/ITPanel"), "ITPanel");
const ITLayout = page(() => import("./pages/IT/ITLayout"));
const InventoryDashboard = page(() => import("./pages/IT/InventoryPage/InventoryDashboard"));
const OpenTicket = page(() => import("./pages/IT/OpenTicketPage/OpenTicket"));
const OpenTicketDetail = page(() => import("./pages/IT/OpenTicketPage/OpenTicketDetail"));
const AssetsDashboard = page(() => import("./pages/IT/AssetsPage/AssetsDashboard"));
const ActivityLogPage = page(() => import("./pages/IT/itam/ActivityLogPage"));
const AddEmployee = page(() => import("./pages/IT/AssetsPage/AddEmployee"));
const ITEmployeeDetails = page(() => import("./pages/IT/EmployeeAssetsDetails"));
const DailyAssetsPage = page(() => import("./pages/IT/DailyAssetsPage"));
const LoanPoolPage = page(() => import("./pages/IT/LoanPoolPage"));
const ITDailyCheckoutPage = page(() => import("./pages/IT/ITDailyCheckoutPage"));
const ITDailyCheckoutAssignPage = page(() => import("./pages/IT/ITDailyCheckoutAssignPage"));
const ReturnRequests = page(() => import("./pages/IT/ReturnRequests"));
const ITNocRequests = page(() => import("./pages/IT/ITNocRequests"));
const ITOfficialEmailRequests = page(() => import("./pages/IT/ITOfficialEmailRequests"));
const ITAssetAssignmentRequests = page(() => import("./pages/IT/ITAssetAssignmentRequests"));
const ITPurchase = page(() => import("./pages/IT/ITPurchase"));
const RepairBills = page(() => import("./pages/IT/InventoryPage/RepairBills"));
const Employee = page(() => import("./pages/Admin/Employee"));
const AdminEmployeeDetails = page(() => import("./pages/Admin/EmployeeDetails"));
const AdminEmployeePunches = page(() => import("./pages/Admin/EmployeePunches"));
const AdminLeaves = page(() => import("./pages/Admin/AdminLeaves"));
const AdminQueries = page(() => import("./pages/Admin/AdminQueries"));
const AdminClaims = page(() => import("./pages/Admin/AdminClaims"));
const AdminResignations = page(() => import("./pages/Admin/AdminResignations"));
const AdminCustomers = page(() => import("./pages/Admin/AdminCustomers"));
const AdminKybReview = page(() => import("./pages/Admin/AdminKybReview"));
const AdminKybInbox = page(() => import("./pages/Admin/AdminKybInbox"));
const AdminRegisterCompany = page(() => import("./pages/Admin/AdminRegisterCompany"));
const AdminSubscriptionCatalog = page(() => import("./pages/Admin/AdminSubscriptionCatalog"));
const AdminLoanPolicy = page(() => import("./pages/Admin/AdminCompanySettings"), "AdminLoanPolicy");
const AdminCompanySettings = page(() => import("./pages/Admin/AdminCompanySettings"), "AdminCompanySettings");
const AdminDepartmentMail = page(() => import("./pages/Admin/AdminCompanySettings"), "AdminDepartmentMail");
const AdminNoticePeriod = page(() => import("./pages/Admin/AdminCompanySettings"), "AdminNoticePeriod");
const AdminWorkSchedule = page(() => import("./pages/Admin/AdminCompanySettings"), "AdminWorkSchedule");
const AdminDocumentBranding = page(() => import("./pages/Admin/AdminDocumentBranding"));
const AdminModuleAccess = page(() => import("./pages/Admin/AdminModuleAccess"));
const AdminApprovalSettings = page(() => import("./pages/Admin/AdminApprovalSettings"));
const AdminDepartments = page(() => import("./pages/Admin/AdminDepartments"));
const AdminRequests = page(() => import("./pages/Admin/AdminRequests"));
const EmployeeChangeRequests = page(() => import("./pages/Admin/EmployeeChangeRequests"));

// Initialize localStorage on app start - clear old test data
const isFirstLoad = !localStorage.getItem('_appInitialized');
if (isFirstLoad) {
  localStorage.setItem('archivedEmployees', JSON.stringify([]));
  localStorage.setItem('_appInitialized', 'true');
}

function AppRoot() {
  return (
    <>
      <ScrollToTop />
      <Suspense fallback={<p className="route-loading">Loading…</p>}>
        <Outlet />
      </Suspense>
    </>
  );
}

export const App = () => {
  const router = createBrowserRouter([
    {
      path: "/",
      element: <AppRoot />,
      errorElement: <AppRouteError />,
      children: [
    {
      index: true,
      element: <HomePage />,
    },
    {
      path: "about",
      element: <AboutPage />,
    },
    {
      path: "set-password",
      element: <SetPassword />,
    },
    {
      path: "ex-employee-documents",
      element: <ExEmployeeDocumentsPublic />,
    },
    {
      path: "assessment/:token",
      element: <AssessmentTestPublic />,
    },
    {
      path: "assessment",
      element: <AssessmentTestPublic />,
    },
    {
      path: "offer-accept",
      element: <OfferAcceptPublic />,
    },
    {
      path: "company-kyb",
      element: <CompanyKybPublic />,
    },
    {
      element: <AppLayout />,
      children: [
        { path: "dashboard",                       element: <Dashboard /> },
        { path: "notifications",                   element: <Notifications /> },
        { path: "attendance",                      element: <Attendance /> },
        { path: "attendance/change-requests",      element: <AttendanceChangeRequests /> },
        { path: "salary",                          element: <Salary /> },
        { path: "payslip",                         element: <SensitiveDataGate><Payslip /></SensitiveDataGate> },
        { path: "tax-declaration",                 element: <SensitiveDataGate><TaxDeclaration /></SensitiveDataGate> },
        { path: "tax-declaration/final-proof",     element: <SensitiveDataGate><TaxDeclarationFinalProof /></SensitiveDataGate> },
        { path: "tax-declaration/history",         element: <SensitiveDataGate><TaxDeclarationHistory /></SensitiveDataGate> },
        { path: "tax-declaration/history/:declId", element: <SensitiveDataGate><TaxDeclarationHistoryDetail /></SensitiveDataGate> },
        { path: "tax-declaration/form16",          element: <SensitiveDataGate><EmployeeForm16 /></SensitiveDataGate> },
        { path: "tax-declaration/tax-projection",  element: <SensitiveDataGate><EmployeeTaxProjection /></SensitiveDataGate> },
        { path: "leaves",                          element: <Leaves /> },
        { path: "leaves/:requestId", element: <EmployeeRequestDetails kind="leave" /> },
        { path: "leaves/comp-off",                 element: <CompOffLedger /> },
        { path: "profile",                         element: <Profile /> },
        { path: "change-password",                 element: <Navigate to="/dashboard" replace /> },
        { path: "queries",                         element: <Queries /> },
        { path: "queries/inbox",                   element: <DepartmentQueryInbox /> },
        { path: "claims",                          element: <Claims /> },
        { path: "separation",                      element: <Separation /> },
        { path: "noc-application",                 element: <NocApplication /> },
        { path: "wfh/:requestId", element: <EmployeeRequestDetails kind="wfh" /> },
        { path: "wfh",                             element: <Wfh /> },
        { path: "performance",                     element: <EmployeePerformance /> },
        { path: "holiday-calendar",                element: <HolidayCalendarUser /> },
        { path: "account/payroll-settings", element: <RequirePanel panel="account"><PayrollSettings /></RequirePanel> },
        { path: "account",                         element: <RequirePanel panel="account"><Account /></RequirePanel> },
        { path: "finance",                         element: <RequirePanel panel="finance"><Finance /></RequirePanel> },
        { path: "hr",                              element: <RequirePanel panel="hr"><Hr /></RequirePanel> },
        { path: "updates",                         element: <RequirePanel panel="hr"><Hr /></RequirePanel> },
        { path: "archive-employees",               element: <RequirePanel panel="hr"><ArchiveEmployees /></RequirePanel> },
        { path: "archive-employees/:adminId",      element: <RequirePanel panel="hr"><ArchiveEmployeeDetails /></RequirePanel> },
        { path: "exit-employees",                  element: <RequirePanel panel="hr"><ExitEmployee /></RequirePanel> },
        {
          path: "admin",
          element: <RequirePanel panel="admin"><AdminLayout /></RequirePanel>,
          children: [
            { index: true, element: <Admin /> },
            { path: "analytics", element: <AdminAnalytics /> },
            { path: "crm", element: <AdminCrm /> },
            { path: "customers/register", element: <AdminRegisterCompany /> },
            { path: "customers/plans", element: <AdminSubscriptionCatalog /> },
            { path: "customers/:customerId/kyb", element: <AdminKybReview /> },
            { path: "customers", element: <AdminCustomers /> },
            { path: "kyb", element: <AdminKybInbox /> },
            { path: "mailboxes", element: <AdminCompanySettings /> },
            { path: "mailboxes/department-mail", element: <AdminDepartmentMail /> },
            { path: "mailboxes/notice-period", element: <AdminNoticePeriod /> },
            { path: "mailboxes/work-schedule", element: <AdminWorkSchedule /> },
            { path: "document-branding", element: <AdminDocumentBranding /> },
            { path: "module-access", element: <AdminModuleAccess /> },
            { path: "loan-policy", element: <AdminLoanPolicy /> },
            { path: "approval-settings", element: <AdminApprovalSettings /> },
            { path: "leaves", element: <AdminLeaves /> },
            { path: "queries", element: <AdminQueries /> },
            { path: "claims", element: <AdminClaims /> },
            { path: "resignations", element: <AdminResignations /> },
            { path: "requests", element: <AdminRequests /> },
            { path: "employee-changes", element: <EmployeeChangeRequests mode="admin" /> },
            { path: "departments", element: <AdminDepartments /> },
          ],
        },
        { path: "manager",                         element: <RequirePanel panel="manager"><Manager /></RequirePanel> },
        { path: "manager/claims/:claimId",         element: <RequirePanel panel="manager"><ManagerClaimDetails /></RequirePanel> },
        { path: "manager/performance-reviews",     element: <RequirePanel panel="manager"><ManagerPerformanceReviews /></RequirePanel> },
        {
          path: "it",
          element: <RequirePanel panel="it"><ITLayout /></RequirePanel>,
          children: [
            { index: true, element: <ITPanel /> },
            { path: "OpenTicket", element: <OpenTicket /> },
            { path: "OpenTicket/:ticketId", element: <OpenTicketDetail /> },
            { path: "ActiveDevices", element: <AssetsDashboard key="assigned-laptops" initialView="Assigned" /> },
            { path: "Assets/activity-log", element: <ActivityLogPage defaultScope="it" /> },
            { path: "Assets", element: <AssetsDashboard key="available-laptops" /> },
            { path: "AssetsPage/AddSoftWare", element: <Navigate to="/it/inventory/add-assets" replace /> },
            { path: "AssetsPage/AddEmployee", element: <AddEmployee /> },
            { path: "daily-checkout/pool", element: <LoanPoolPage /> },
            { path: "daily-checkout", element: <ITDailyCheckoutPage /> },
            { path: "daily-checkout/assign/:requestId", element: <ITDailyCheckoutAssignPage /> },
            { path: "return-requests", element: <ReturnRequests /> },
            { path: "repair-bills", element: <RepairBills /> },
            { path: "noc-requests", element: <ITNocRequests /> },
            { path: "official-email-requests", element: <ITOfficialEmailRequests /> },
            { path: "asset-assignment-requests", element: <ITAssetAssignmentRequests /> },
            { path: "purchase", element: <ITPurchase /> },
          ],
        },
        { path: "it/inventory/*",                  element: <RequirePanel panel="inventory"><InventoryDashboard /></RequirePanel> },
        { path: "it/parcels/*",                    element: <Navigate to="/it/inventory/parcels" replace /> },
        { path: "it/employee/:empId",              element: <RequireItOrSelfAssets><ITEmployeeDetails /></RequireItOrSelfAssets> },
        { path: "daily-assets",                    element: <RequireMyAssets><DailyAssetsPage /></RequireMyAssets> },

        // Admin Employee Management
        {
          path: "employees",
          element: <RequirePanel panel="admin"><AdminLayout /></RequirePanel>,
          children: [
            { index: true, element: <Employee /> },
          ],
        },
        { path: "employee/:id",                    element: <RequirePanel panel="admin"><AdminEmployeeDetails /></RequirePanel> },
        { path: "employee/:id/punches",            element: <RequirePanel panel="admin"><AdminEmployeePunches /></RequirePanel> },
      ],
    },
      ],
    },
  ]);

  return (
    <UserProvider>
      <OfflineBanner />
      <AppUpdateBanner />
      <AttendanceEventsProvider>
        <ToastContainer
          position="bottom-right"
          autoClose={4000}
          hideProgressBar={false}
          theme="light"
          newestOnTop
          closeOnClick
          pauseOnHover
          draggable
        />
        <RouterProvider router={router} />
      </AttendanceEventsProvider>
    </UserProvider>
  );
};





// import { Dashboard } from "./pages/Dashboard/Dashboard";
// import { HomePage } from "./pages/Landing page/HomePage";
// import { createBrowserRouter, RouterProvider } from "react-router-dom";
// import { Attendance } from "./pages/Attendance/Attendance";
// import { Wfh } from "./pages/Wfh/Wfh";
// import { Payslip } from "./pages/Payslip/Payslip";
// import { Leaves } from "./pages/Leaves/Leaves";
// import { Profile } from "./pages/Profile/components/Profile";
// import ChangePassword from "./pages/Profile/ChangePassword";
// import { AppLayout } from "./components/layout/AppLayout";
// import { UserProvider } from "./components/layout/UserContext";
// import { Queries } from "./pages/Query/Queries";
// import { DepartmentQueryInbox } from "./pages/Query/DepartmentQueryInbox";
// import { Claims } from "./pages/Claims/Claims";
// import { Separation } from "./pages/Separation/Separation";
// import { Hr } from "./pages/HR/Hr";
// import { Account } from "./pages/Account/Account";
// import Admin from "./pages/Admin/Admin";
// import { Manager } from "./pages/Manager/Manager";
// import { ITPanel } from "./pages/IT/ITPanel";
// import ArchiveEmployees from "./pages/HR/Archive/Archive";
// import ArchiveEmployeeDetails from "./pages/HR/Archive/ArchiveEmployeeDetails";
// import ExitEmployee from "./pages/HR/ExitEmployee";
// import { EmployeePerformance } from "./pages/Performance/EmployeePerformance";
// import { HolidayCalendarUser } from "./pages/Holiday/HolidayCalendarUser";
// import { ManagerPerformanceReviews } from "./pages/Manager/ManagerPerformanceReviews";
// /* Ensure page CSS is in main bundle so it loads in production (fixes CSS missing on deploy) */
// import "./pages/Performance/EmployeePerformance.css";
// import "./pages/Holiday/HolidayCalendarUser.css";

// // Employee Management System Components
// import Employee from "./pages/Admin/Employee";
// import EmployeeDetails from "./pages/Admin/EmployeeDetails";
// import AdminLeaves from "./pages/Admin/AdminLeaves";
// import AdminQueries from "./pages/Admin/AdminQueries";
// import AdminClaims from "./pages/Admin/AdminClaims";
// import AdminResignations from "./pages/Admin/AdminResignations";
// import SetPassword from "./pages/SetPassword";
// import { ToastContainer } from "react-toastify";
// import "react-toastify/dist/ReactToastify.css";

// // Initialize localStorage on app start - clear old test data
// const isFirstLoad = !localStorage.getItem('_appInitialized');
// if (isFirstLoad) {
//   localStorage.setItem('archivedEmployees', JSON.stringify([]));
//   localStorage.setItem('_appInitialized', 'true');
// }

// export const App = () => {
//   const router = createBrowserRouter([
//     {
//       path: "/",
//       element: <HomePage />,
//     },
//     {
//       path: "/set-password",
//       element: <SetPassword />,
//     },
//     {
//       path: "/",
//       element: <AppLayout />,
//       children: [
//         { path: "dashboard", element: <Dashboard /> },
//         { path: "attendance", element: <Attendance /> },
//         { path: "payslip", element: <Payslip /> },
//         { path: "leaves", element: <Leaves /> },
//         { path: "profile", element: <Profile /> },
//         { path: "change-password", element: <ChangePassword /> },
//         { path: "queries", element: <Queries /> },
//         { path: "queries/inbox", element: <DepartmentQueryInbox /> },
//         { path: "claims", element: <Claims /> },
//         { path: "separation", element: <Separation /> },
//         { path: "wfh", element: <Wfh /> },
//         { path: "performance", element: <EmployeePerformance /> },
//         { path: "holiday-calendar", element: <HolidayCalendarUser /> },
//         { path: "account", element: <Account /> },
//         { path: "hr", element: <Hr /> },
//         { path: "updates", element: <Hr /> },
//         { path: "archive-employees", element: <ArchiveEmployees /> },
//         { path: "archive-employees/:adminId", element: <ArchiveEmployeeDetails /> },
//         { path: "exit-employees", element: <ExitEmployee /> },
//         { path: "admin", element: <Admin /> },
//         { path: "admin/leaves", element: <AdminLeaves /> },
//         { path: "admin/queries", element: <AdminQueries /> },
//         { path: "admin/claims", element: <AdminClaims /> },
//         { path: "admin/resignations", element: <AdminResignations /> },
//         { path: "manager", element: <Manager /> },
//         { path: "manager/performance-reviews", element: <ManagerPerformanceReviews /> },
//         { path: "it", element: <ITPanel /> },
//         { path: "employees", element: <Employee /> },
//         { path: "employee/:id", element: <EmployeeDetails /> },
//       ]
//     }
//   ]);

//   return (
//     <UserProvider>
//       <ToastContainer position="bottom-right" autoClose={3000} hideProgressBar={false} theme="light" />
//       <RouterProvider router={router} />
//     </UserProvider>
//   );
// };


