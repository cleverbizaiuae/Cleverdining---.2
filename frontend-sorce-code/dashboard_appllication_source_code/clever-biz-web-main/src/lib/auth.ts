export const getAccessToken = () => localStorage.getItem("accessToken");
export const getUserInfo = () => JSON.parse(localStorage.getItem("userInfo") || "{}");

export const STAFF_LOGIN_PATHS = {
  "table-service": "/ts/staff-ordering/login",
  qr: "/qr/adminlogin",
} as const;

export const MANAGER_DASHBOARD_PATHS = {
  ts: "/ts/manageradmindashboard",
  qr: "/qr/admindashboard",
} as const;

export const CASHIER_DASHBOARD_PATHS = {
  ts: "/ts/cashieradmindashboard",
  qr: "/qr/qr-cashier",
} as const;

export const MANAGER_DASHBOARD_BASES = [
  ...Object.values(MANAGER_DASHBOARD_PATHS),
  "/manageradmindashboard",
  "/admindashboard",
  "/restaurant",
];

export function getStaffLoginPath(fallback = "/login") {
  const loginPath = sessionStorage.getItem("staffLoginPath");
  const savedPath = loginPath?.split("?", 1)[0];
  const currentPath = window.location.pathname;
  const portalLoginPath = currentPath.startsWith("/ts/") ? STAFF_LOGIN_PATHS["table-service"]
    : currentPath.startsWith("/qr/") ? STAFF_LOGIN_PATHS.qr : undefined;
  if (portalLoginPath && savedPath !== portalLoginPath) return portalLoginPath;
  return loginPath && Object.values(STAFF_LOGIN_PATHS).some((path) => path === savedPath)
    ? loginPath
    : fallback;
}
