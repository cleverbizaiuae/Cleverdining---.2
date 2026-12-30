import { lazy, Suspense, type ReactNode } from "react";
import { Link, Navigate, Route, Routes } from "react-router";
import { CASHIER_DASHBOARD_PATHS, getStaffLoginPath, MANAGER_DASHBOARD_BASES, MANAGER_DASHBOARD_PATHS, STAFF_LOGIN_PATHS } from "./lib/auth";

// ─── Lightweight inline spinner (no external dependency) ────────────────
const PageLoader = () => (
  <div style={{ display: "flex", alignItems: "center", justifyContent: "center", height: "100vh", background: "#f8fafc" }}>
    <div style={{
      width: 36, height: 36, border: "3px solid #e2e8f0",
      borderTopColor: "#0055FE", borderRadius: "50%",
      animation: "spin .6s linear infinite"
    }} />
    <style>{`@keyframes spin{to{transform:rotate(360deg)}}`}</style>
  </div>
);

type ProtectedRouteProps = {
  children: ReactNode;
  allowedRoles?: string[];
  superAdmin?: boolean;
};

const tokenIsCurrent = (token: string | null) => {
  if (!token) return false;
  try {
    const payload = JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")));
    return !payload.exp || Number(payload.exp) * 1000 > Date.now();
  } catch {
    return false;
  }
};

const storedRole = () => {
  try {
    const user = JSON.parse(localStorage.getItem("userInfo") || "{}");
    return String(user?.role || user?.user?.role || localStorage.getItem("role") || "").toLowerCase();
  } catch {
    return String(localStorage.getItem("role") || "").toLowerCase();
  }
};

const ProtectedRoute = ({ children, allowedRoles, superAdmin = false }: ProtectedRouteProps) => {
  if (superAdmin) {
    const token = localStorage.getItem("superAdminToken");
    return localStorage.getItem("superAdminAuth") === "true" && tokenIsCurrent(token)
      ? children
      : <Navigate to="/superadmin/login" replace />;
  }

  const token = localStorage.getItem("accessToken");
  if (!tokenIsCurrent(token)) return <Navigate to={getStaffLoginPath()} replace />;
  if (allowedRoles?.length && !allowedRoles.includes(storedRole())) {
    const role = storedRole();
    if (role === "cashier") return <Navigate to={CASHIER_DASHBOARD_PATHS[getStaffLoginPath().startsWith("/ts/") ? "ts" : "qr"]} replace />;
    const fallback = role === "bartender" ? "/ts/stationadmindashboard/orders" : role === "chef" ? "/chefadmindashboard" : role === "staff" ? "/staffadmindashboard" : "/restaurant";
    return <Navigate to={fallback} replace />;
  }
  return children;
};

const ProtectedRestaurantRuntime = ({ roles }: { roles: string[] }) => (
  <ProtectedRoute allowedRoles={roles}>
    <Suspense fallback={<PageLoader />}>
      <RestaurantRuntime />
    </Suspense>
  </ProtectedRoute>
);

// ─── Lazy‑loaded page components (code‑split per route) ──────────────
// Auth pages
const ScreenLanding = lazy(() => import("./pages/authentication/screen_landing"));
const ScreenAdminLogin = lazy(() => import("./pages/authentication/screen_admin_login"));
const ScreenAdminRegister = lazy(() => import("./pages/authentication/screen_admin_register"));
const ScreenForgotPassword = lazy(() => import("./pages/authentication/screen_forgot_password"));
const ScreenResetPassword = lazy(() => import("./pages/authentication/screen_reset_password"));
const ScreenPrivacy = lazy(() => import("./pages/authentication/screen_privacy"));
const ScreenTermsCondition = lazy(() => import("./pages/authentication/screen_terms"));

// Layouts
const AuthLayout = lazy(() => import("./pages/authentication/layout"));
const RestaurantRuntime = lazy(() => import("./pages/restaurant/RestaurantRuntime"));
const TableServiceKds = lazy(() => import("./pages/restaurant/TableServiceKds"));
const InventoryWorkspace = lazy(() => import("./pages/restaurant/InventoryWorkspace"));
const RecipesWorkspace = lazy(() => import("./pages/restaurant/RecipesWorkspace"));
const TableServiceWorkspace = lazy(() => import("./pages/restaurant/TableServiceWorkspace"));
const CashierWorkspace = lazy(() => import("./pages/restaurant/CashierWorkspace"));

// Restaurant pages
const ScreenRestaurantDashboard = lazy(() => import("./pages/restaurant/screen_restaurant_dashboard"));
const ScreenRestaurantOrderList = lazy(() => import("./pages/restaurant/screen_restaurant_order_list"));
const ScreenRestaurantReservations = lazy(() => import("./pages/restaurant/screen_restaurant_reservations"));
const ScreenRestaurantChat = lazy(() => import("./pages/restaurant/screen_restaurant_chat"));
const ScreenRestaurantManagement = lazy(() => import("./pages/restaurant/screen_restaurant_management"));
const ScreenRestaurantDevices = lazy(() => import("./pages/restaurant/screen_restaurant_devices").then(m => ({ default: m.ScreenRestaurantDevices })));
const Payments = lazy(() => import("./pages/restaurant/Payments").then(m => ({ default: m.Payments })));
const ScreenRestaurantReviews = lazy(() => import("./pages/restaurant/screen_restaurant_reviews"));
const ScreenRestaurantUpsell = lazy(() => import("./pages/restaurant/screen_restaurant_upsell"));
const ScreenRestaurantLeads = lazy(() => import("./pages/restaurant/screen_restaurant_leads"));
const ScreenRestaurantCrm = lazy(() => import("./pages/restaurant/screen_restaurant_crm"));

// Chef pages
const ScreenChefDashboard = lazy(() => import("./pages/chef/screen_chef_dashboard"));
const ScreenChefOrderList = lazy(() => import("./pages/chef/screen_chef_order_list"));

// Staff pages (mostly reuse restaurant components)
// const ScreenStaffDashboard = lazy(() => import("./pages/staff/screen_staff_dashboard"));
// const ScreenStaffOrderList = lazy(() => import("./pages/staff/screen_staff_order_list"));
// const ScreenStaffReservations = lazy(() => import("./pages/staff/screen_staff_reservations"));
// const ScreenStaffChat = lazy(() => import("./pages/staff/screen_staff_chat"));

// Super Admin pages
const ScreenSuperAdminLogin = lazy(() => import("./pages/super-admin/screen_super_admin_login"));
const SuperAdminLayout = lazy(() => import("./pages/super-admin/SuperAdminLayout"));
const ScreenSuperAdminDashboard = lazy(() => import("./pages/super-admin/ScreenSuperAdminDashboard"));
const ScreenSuperAdminManagement = lazy(() => import("./pages/super-admin/ScreenSuperAdminManagement"));
const ScreenSuperAdminCrm = lazy(() => import("./pages/super-admin/ScreenSuperAdminCrm"));
const Administration = lazy(() => import("./pages/operations/Administration"));
const Locations = lazy(() => import("./pages/operations/Locations"));
const Refunds = lazy(() => import("./pages/operations/Refunds"));
const ScreenSuperAdminIntegrations = lazy(() => import("./pages/super-admin/ScreenSuperAdminIntegrations"));

// Admin pages
const AdminRuntime = lazy(() => import("./pages/super-admin/AdminRuntime"));
const ScreenAdminDashboard = lazy(() => import("./pages/super-admin/screen_admin_dashboard"));
const ScreenAdminManagement = lazy(() => import("./pages/super-admin/screen_admin_management"));
const ScreenAdminTermsAndCondition = lazy(() => import("./pages/super-admin/screen_admin_terms"));
const ScreenAdminPrivacy = lazy(() => import("./pages/super-admin/screen_admin_privacy"));
const ScreenAdminFaq = lazy(() => import("./pages/super-admin/screen_admin_faq"));

// Multi-location owner pages
const MultiLocationLayout = lazy(() => import("./pages/multilocation/layout"));
const ScreenMultiLocationReports = lazy(() => import("./pages/multilocation/screen_multilocation_reports"));
const ScreenMultiLocationBranding = lazy(() => import("./pages/multilocation/screen_multilocation_branding"));

const NotFound = () => (
  <main className="grid min-h-screen place-content-center gap-3 p-6 text-center">
    <h1 className="text-2xl font-semibold">Page not found</h1>
    <p className="text-slate-500">This address does not exist. Check the link, or start again.</p>
    <Link className="text-[#0055FE] underline" to="/">Go to the start page</Link>
  </main>
);

function App() {
  return (
    <Routes>
      <Route path="/" element={
        <Suspense fallback={<PageLoader />}>
          <ScreenLanding />
        </Suspense>
      } />
      <Route path="adminlanding" element={
        <Suspense fallback={<PageLoader />}>
          <ScreenLanding />
        </Suspense>
      } />
      <Route path="admin" element={
        <Suspense fallback={<PageLoader />}>
          <ScreenLanding />
        </Suspense>
      } />

      {/* Super Admin Login */}
      <Route path="superadmin/login" element={
        <Suspense fallback={<PageLoader />}>
          <ScreenSuperAdminLogin />
        </Suspense>
      } />

      {/* Super Admin Dashboard */}
      <Route path="/superadmin" element={
        <ProtectedRoute superAdmin>
          <Suspense fallback={<PageLoader />}>
            <SuperAdminLayout />
          </Suspense>
        </ProtectedRoute>
      }>
        <Route index element={<ScreenSuperAdminDashboard />} />
        <Route path="management" element={<ScreenSuperAdminManagement />} />
        <Route path="crm" element={<ScreenSuperAdminCrm />} />
        <Route path="multi-location" element={<Administration section="groups" />} />
        {(["packages","licences","inventory-health","settings"] as const).map(section=><Route key={section} path={section} element={<Administration key={section} section={section}/>}/>)}
        <Route path="integrations" element={<ScreenSuperAdminIntegrations />} />
        <Route path="register-restaurant" element={<ScreenAdminRegister />} />
      </Route>

      {["/login", "/adminlogin", "/admin-login", STAFF_LOGIN_PATHS.qr].map((path) => (
        <Route key={path} path={path} element={
          <Suspense fallback={<PageLoader />}>
            <ScreenAdminLogin />
          </Suspense>
        } />
      ))}
      <Route path={STAFF_LOGIN_PATHS["table-service"]} element={
        <Suspense fallback={<PageLoader />}>
          <ScreenAdminLogin portal="table-service" />
        </Suspense>
      } />
      <Route path="/qr-cashier/login" element={<Suspense fallback={<PageLoader />}><ScreenAdminLogin cashier /></Suspense>} />
      <Route path="/qr-cashier" element={<Navigate to={CASHIER_DASHBOARD_PATHS.qr} replace />} />
      {(["ts", "qr"] as const).map((portal) => (
        <Route key={portal} path={CASHIER_DASHBOARD_PATHS[portal]} element={
          <ProtectedRoute allowedRoles={["cashier"]}><Suspense fallback={<PageLoader />}><CashierWorkspace key={portal} portal={portal} /></Suspense></ProtectedRoute>
        } />
      ))}
      <Route path="/ts/staffadmindashboard/floor" element={<ProtectedRoute allowedRoles={["staff"]}><Suspense fallback={<PageLoader />}><TableServiceWorkspace /></Suspense></ProtectedRoute>} />
      <Route path="/ts/staffadmindashboard" element={<Navigate to="/ts/staffadmindashboard/floor" replace />} />
      <Route path="/ts/staffadmindashboard/orders" element={<ProtectedRoute allowedRoles={["staff"]}><Suspense fallback={<PageLoader />}><TableServiceWorkspace ordersOnly /></Suspense></ProtectedRoute>} />
      <Route path={`${MANAGER_DASHBOARD_PATHS.ts}/floor`} element={<ProtectedRoute allowedRoles={["manager", "owner"]}><Suspense fallback={<PageLoader />}><TableServiceWorkspace /></Suspense></ProtectedRoute>} />
      <Route path={`${MANAGER_DASHBOARD_PATHS.ts}/orders`} element={<ProtectedRoute allowedRoles={["manager", "owner"]}><Suspense fallback={<PageLoader />}><TableServiceWorkspace ordersOnly /></Suspense></ProtectedRoute>} />
      {(["ts", "qr"] as const).flatMap((portal) => ([["chef", "chef"], ["station", "bartender"]] as const).flatMap(([area, role]) => {
        const base = `/${portal}/${area}admindashboard`;
        return [
          <Route key={`${base}/inventory`} path={`${base}/inventory`} element={<ProtectedRoute allowedRoles={[role]}><Suspense fallback={<PageLoader />}><InventoryWorkspace portal={portal} /></Suspense></ProtectedRoute>} />,
          <Route key={`${base}/recipes`} path={`${base}/recipes`} element={<ProtectedRoute allowedRoles={[role]}><Suspense fallback={<PageLoader />}><RecipesWorkspace portal={portal} /></Suspense></ProtectedRoute>} />,
        ];
      }))}
      <Route path="/qr/chefadmindashboard/orders" element={<ProtectedRoute allowedRoles={["chef"]}><Suspense fallback={<PageLoader />}><TableServiceKds qr /></Suspense></ProtectedRoute>} />
      <Route path="/qr/stationadmindashboard/orders" element={<ProtectedRoute allowedRoles={["bartender"]}><Suspense fallback={<PageLoader />}><TableServiceKds qr /></Suspense></ProtectedRoute>} />
      <Route path="/ts/chefadmindashboard" element={<ProtectedRoute allowedRoles={["chef"]}><Suspense fallback={<PageLoader />}><TableServiceKds /></Suspense></ProtectedRoute>} />
      <Route path="/ts/chefadmindashboard/orders" element={<ProtectedRoute allowedRoles={["chef"]}><Suspense fallback={<PageLoader />}><TableServiceKds /></Suspense></ProtectedRoute>} />
      <Route path="/ts/stationadmindashboard/orders" element={<ProtectedRoute allowedRoles={["bartender"]}><Suspense fallback={<PageLoader />}><TableServiceKds /></Suspense></ProtectedRoute>} />
      <Route path="forgot-password" element={
        <Suspense fallback={<PageLoader />}>
          <ScreenForgotPassword />
        </Suspense>
      } />
      {["verify-email", "verify-otp", "create-password"].map((path) => (
        <Route key={path} path={path} element={<Navigate to="/forgot-password" replace />} />
      ))}
      <Route path="reset-password" element={
        <Suspense fallback={<PageLoader />}>
          <ScreenResetPassword />
        </Suspense>
      } />

      {/* Entry screens */}
      <Route element={
        <Suspense fallback={<PageLoader />}>
          <AuthLayout />
        </Suspense>
      }>
        <Route path="privacy-policy" element={<ScreenPrivacy />} />
        <Route path="terms-condition" element={<ScreenTermsCondition />} />
      </Route>

      {/* Staff screens */}
      <Route path="/staff" element={
        <ProtectedRestaurantRuntime roles={["staff"]} />
      }>
        <Route index={true} element={<ScreenRestaurantDashboard />} />
        <Route path="orders" element={<ScreenRestaurantOrderList />} />
        <Route path="reservations" element={<ScreenRestaurantReservations />} />
        <Route path="messages" element={<ScreenRestaurantChat />} />
      </Route>

      {/* Chef screens */}
      <Route path="/chef" element={
        <ProtectedRestaurantRuntime roles={["chef"]} />
      }>
        <Route index={true} element={<ScreenChefDashboard />} />
        <Route path="orders" element={<ScreenChefOrderList />} />
        <Route path="messages" element={<ScreenRestaurantChat />} />
      </Route>

      {MANAGER_DASHBOARD_BASES.map((basePath) => (
        <Route key={basePath} path={basePath} element={<ProtectedRestaurantRuntime roles={["owner", "manager"]} />}>
          <Route index element={<ScreenRestaurantDashboard />} />
          {basePath !== MANAGER_DASHBOARD_PATHS.ts && <Route path="orders" element={<ScreenRestaurantOrderList />} />}
          <Route path="reservations" element={<ScreenRestaurantReservations />} />
          <Route path="management" element={<ScreenRestaurantManagement />} />
          <Route path="devices" element={<ScreenRestaurantDevices />} />
          <Route path="refunds" element={<Refunds />} />
          <Route path="payments" element={<Payments />} />
          <Route path="reviews" element={<ScreenRestaurantReviews />} />
          <Route path="messages" element={<ScreenRestaurantChat />} />
          <Route path="ai-upsell" element={<ScreenRestaurantUpsell />} />
          <Route path="upsell" element={<ScreenRestaurantUpsell />} />
          <Route path="branding" element={<ScreenMultiLocationBranding />} />
          <Route path="crm" element={<ScreenRestaurantCrm />} />
          <Route path="leads" element={<ScreenRestaurantLeads />} />
          {(["ts", "qr"] as const).filter((portal) => basePath === MANAGER_DASHBOARD_PATHS[portal]).flatMap((portal) => [
            <Route key="inventory" path="inventory" element={<InventoryWorkspace portal={portal} />} />,
            <Route key="recipes" path="recipes" element={<RecipesWorkspace portal={portal} />} />,
          ])}
        </Route>
      ))}

      {/* Staff Dashboard */}
      <Route path="/staffadmindashboard" element={
        <ProtectedRestaurantRuntime roles={["staff"]} />
      }>
        <Route index={true} element={<ScreenRestaurantOrderList />} />
        <Route path="orders" element={<ScreenRestaurantOrderList />} />
        <Route path="reservations" element={<ScreenRestaurantReservations />} />
        <Route path="messages" element={<ScreenRestaurantChat />} />
      </Route>

      {/* Chef Dashboard */}
      <Route path="/chefadmindashboard" element={
        <ProtectedRestaurantRuntime roles={["chef"]} />
      }>
        <Route index={true} element={<ScreenRestaurantOrderList />} />
        <Route path="orders" element={<ScreenRestaurantOrderList />} />
        <Route path="messages" element={<ScreenRestaurantChat />} />
      </Route>

      {/* Admin screens */}
      <Route path="/admin" element={
        <ProtectedRoute allowedRoles={["admin"]}>
          <Suspense fallback={<PageLoader />}>
            <AdminRuntime />
          </Suspense>
        </ProtectedRoute>
      }>
        <Route index={true} element={<ScreenAdminDashboard />} />
        <Route path="management" element={<ScreenAdminManagement />} />
        <Route path="terms-condition" element={<ScreenAdminTermsAndCondition />} />
        <Route path="privacy-policy" element={<ScreenAdminPrivacy />} />
        <Route path="faq" element={<ScreenAdminFaq />} />
      </Route>

      {/* Multi-location owner workspace */}
      {["/multilocation", "/staff-multilocation"].map(prefix=><Route key={prefix} path={prefix} element={
        <ProtectedRoute allowedRoles={["owner", "manager"]}>
          <Suspense fallback={<PageLoader />}><MultiLocationLayout /></Suspense>
        </ProtectedRoute>
      }>
        <Route index element={<Locations />} />
        <Route path="reports" element={<ScreenMultiLocationReports />} />
        {["locations","locations/:locationId","staff","activity","branding"].map(path=>
          <Route key={path} path={path} element={<Locations key={path} />}/>)}
      </Route>)}

      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}

export default App;
