
import { Dashboard } from "./pages/Dashboard/Dashboard";
import { HomePage } from "./pages/HomePage";
import { createBrowserRouter, RouterProvider, Outlet, Navigate } from "react-router-dom";
import { ScrollToTop } from "./components/layout/ScrollToTop";
import { Attendance } from "./pages/Attendance/Attendance";
import AttendanceChangeRequests from "./pages/Attendance/AttendanceChangeRequests";
import { Wfh } from "./pages/Wfh/Wfh";
import { Salary } from "./pages/Salary/Salary";
import { Payslip } from "./pages/Payslip/Payslip";
import { EmployeeForm16 } from "./pages/Payslip/EmployeeForm16";
import { EmployeeTaxProjection } from "./pages/Payslip/EmployeeTaxProjection";
import { TaxDeclaration } from "./pages/TaxDeclaration/TaxDeclaration";
import { TaxDeclarationFinalProof } from "./pages/TaxDeclaration/TaxDeclarationFinalProof";
import { TaxDeclarationHistory } from "./pages/TaxDeclaration/TaxDeclarationHistory";
import { TaxDeclarationHistoryDetail } from "./pages/TaxDeclaration/TaxDeclarationHistoryDetail";
import { Leaves } from "./pages/Leaves/Leaves";
import { CompOffLedger } from "./pages/Leaves/CompOffLedger";
import { Profile } from "./pages/Profile/components/Profile";
import { AppLayout } from "./components/layout/AppLayout";
import { SensitiveDataGate } from "./components/security/SensitiveDataGate";
import { RequirePanel, RequireItOrSelfAssets, RequireMyAssets } from "./components/security/RequirePanel";
import { UserProvider } from "./components/layout/UserContext";
import { OfflineBanner } from "./components/layout/OfflineBanner";
import { AttendanceEventsProvider } from "./hooks/useAttendanceEvents";
import { Queries } from "./pages/Query/Queries";
import { DepartmentQueryInbox } from "./pages/Query/DepartmentQueryInbox";
import { Claims } from "./pages/Claims/Claims";
import { Separation } from "./pages/Separation/Separation";
import NocApplication from "./pages/Separation/NocApplication";
import { Hr } from "./pages/HR/Hr";
import { Account } from "./pages/Account/Account";
import { Finance } from "./pages/Finance/Finance";
import Admin from "./pages/Admin/Admin";
import AdminAnalytics from "./pages/Admin/AdminAnalytics";
import AdminCrm from "./pages/Admin/AdminCrm";
import AdminLayout from "./pages/Admin/AdminLayout";
import { Manager } from "./pages/Manager/Manager";
import { ITPanel } from "./pages/IT/ITPanel";
import ITLayout from "./pages/IT/ITLayout";
import ArchiveEmployees from "./pages/HR/Archive/Archive";
import ArchiveEmployeeDetails from "./pages/HR/Archive/ArchiveEmployeeDetails";
import ExitEmployee from "./pages/HR/ExitEmployee";
import { EmployeePerformance } from "./pages/Performance/EmployeePerformance";
import { HolidayCalendarUser } from "./pages/Holiday/HolidayCalendarUser";
import { ManagerPerformanceReviews } from "./pages/Manager/ManagerPerformanceReviews";
import { ManagerClaimDetails } from "./pages/Manager/ManagerClaimDetails";
/* Ensure page CSS is in main bundle so it loads in production (fixes CSS missing on deploy) */
import "./pages/Performance/EmployeePerformance.css";
import "./pages/Holiday/HolidayCalendarUser.css";

// IT Module
import InventoryDashboard from "./pages/IT/InventoryPage/InventoryDashboard";
import OpenTicket from "./pages/IT/OpenTicketPage/OpenTicket";
import OpenTicketDetail from "./pages/IT/OpenTicketPage/OpenTicketDetail";
import AssetsDashboard from "./pages/IT/AssetsPage/AssetsDashboard";
import ActivityLogPage from "./pages/IT/itam/ActivityLogPage";
import AddEmployee from "./pages/IT/AssetsPage/AddEmployee";
import ITEmployeeDetails from "./pages/IT/EmployeeAssetsDetails";
import DailyAssetsPage from "./pages/IT/DailyAssetsPage";
import ITDailyCheckoutPage from "./pages/IT/ITDailyCheckoutPage";
import ITDailyCheckoutAssignPage from "./pages/IT/ITDailyCheckoutAssignPage";
import ReturnRequests from "./pages/IT/ReturnRequests";
import ITNocRequests from "./pages/IT/ITNocRequests";
import ITOfficialEmailRequests from "./pages/IT/ITOfficialEmailRequests";
import ITAssetAssignmentRequests from "./pages/IT/ITAssetAssignmentRequests";
import ITPurchase from "./pages/IT/ITPurchase";
import RepairBills from "./pages/IT/InventoryPage/RepairBills";

// Admin Employee Management
import Employee from "./pages/Admin/Employee";
import AdminEmployeeDetails from "./pages/Admin/EmployeeDetails";
import AdminEmployeePunches from "./pages/Admin/EmployeePunches";
import AdminLeaves from "./pages/Admin/AdminLeaves";
import AdminQueries from "./pages/Admin/AdminQueries";
import AdminClaims from "./pages/Admin/AdminClaims";
import AdminResignations from "./pages/Admin/AdminResignations";
import AdminCustomers from "./pages/Admin/AdminCustomers";
import AdminKybReview from "./pages/Admin/AdminKybReview";
import AdminKybInbox from "./pages/Admin/AdminKybInbox";
import AdminRegisterCompany from "./pages/Admin/AdminRegisterCompany";
import { AdminCompanySettings, AdminDepartmentMail, AdminNoticePeriod, AdminWorkSchedule } from "./pages/Admin/AdminCompanySettings";
import AdminDocumentBranding from "./pages/Admin/AdminDocumentBranding";
import AdminModuleAccess from "./pages/Admin/AdminModuleAccess";
import AdminApprovalSettings from "./pages/Admin/AdminApprovalSettings";
import AdminDepartments from "./pages/Admin/AdminDepartments";
import AdminRequests from "./pages/Admin/AdminRequests";
import EmployeeChangeRequests from "./pages/Admin/EmployeeChangeRequests";

import SetPassword from "./pages/SetPassword";
import { ExEmployeeDocumentsPublic } from "./pages/HR/ExEmployeeDocumentsPublic";
import AssessmentTestPublic from "./pages/Assessment/AssessmentTestPublic";
import OfferAcceptPublic from "./pages/HR/OfferAcceptPublic";
import CompanyKybPublic from "./pages/Admin/CompanyKybPublic";
import { ToastContainer } from "react-toastify";
import "react-toastify/dist/ReactToastify.css";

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
      <Outlet />
    </>
  );
}

export const App = () => {
  const router = createBrowserRouter([
    {
      path: "/",
      element: <AppRoot />,
      children: [
    {
      index: true,
      element: <HomePage />,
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
        { path: "leaves/comp-off",                 element: <CompOffLedger /> },
        { path: "profile",                         element: <Profile /> },
        { path: "change-password",                 element: <Navigate to="/dashboard" replace /> },
        { path: "queries",                         element: <Queries /> },
        { path: "queries/inbox",                   element: <DepartmentQueryInbox /> },
        { path: "claims",                          element: <Claims /> },
        { path: "separation",                      element: <Separation /> },
        { path: "noc-application",                 element: <NocApplication /> },
        { path: "wfh",                             element: <Wfh /> },
        { path: "performance",                     element: <EmployeePerformance /> },
        { path: "holiday-calendar",                element: <HolidayCalendarUser /> },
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
            { path: "customers/:customerId/kyb", element: <AdminKybReview /> },
            { path: "customers", element: <AdminCustomers /> },
            { path: "kyb", element: <AdminKybInbox /> },
            { path: "mailboxes", element: <AdminCompanySettings /> },
            { path: "mailboxes/department-mail", element: <AdminDepartmentMail /> },
            { path: "mailboxes/notice-period", element: <AdminNoticePeriod /> },
            { path: "mailboxes/work-schedule", element: <AdminWorkSchedule /> },
            { path: "document-branding", element: <AdminDocumentBranding /> },
            { path: "module-access", element: <AdminModuleAccess /> },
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
// import { HomePage } from "./pages/HomePage";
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


