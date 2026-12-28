import { lazy, Suspense, useCallback, useEffect, useMemo, useState, type ComponentType, type ReactNode } from "react";
import { Navigate, Route, Routes, useSearchParams, useNavigate, useLocation } from "react-router-dom";
import { isAxiosError } from "axios";

import { readQrTableLink } from "./lib/qrTableLink";
import { QrGuestGate } from "./components/QrGuestGate";
import { PrivateRouteGuard } from "./components/route-guard";
import axiosInstance from "./lib/axios";
import ScreenSplash from "./pages/screen_splash";
import { ActiveBrandProvider, getBrandSplashSessionKey, hexToHsl, readableTextHsl, shouldRenderBrandExperience, useBrandConfig } from "./lib/useBrandConfig";
import { getBrandFontFamily, resolveBrandVisualStyle } from "./lib/brandVisualStyle";
import { clearGuestSessionStorage } from "./lib/guestSessionStorage";
import { loadDashboardRuntime, loadHomeScreen } from "./lib/dashboardPreload";
import { markAppReady, recoverFromStaleChunk } from "./lib/pwaRecovery";

const GUEST_SESSION_HEARTBEAT_INTERVAL_MS = 60_000;

function lazyWithRecovery<T extends ComponentType>(loader: () => Promise<{ default: T }>) {
  return lazy(async () => {
    try {
      const module = await loader();
      markAppReady();
      return module;
    } catch (error) {
      if (await recoverFromStaleChunk(error)) {
        return new Promise<never>(() => undefined);
      }
      throw error;
    }
  });
}

const CancelPage = lazyWithRecovery(() => import("./pages/CancelPage"));
const CheckoutPage = lazyWithRecovery(() => import("./pages/CheckoutPage"));
const DashboardRuntime = lazyWithRecovery(loadDashboardRuntime);
const ScreenOrders = lazyWithRecovery(() => import("./pages/order/screen_orders"));
const ScreenCart = lazyWithRecovery(() => import("./pages/screen_cart"));
const ScreenHome = lazyWithRecovery(loadHomeScreen);
const ScreenMessage = lazyWithRecovery(() => import("./pages/screen_message"));
const SuccessPage = lazyWithRecovery(() => import("./pages/SuccessPage"));
const NotFoundPage = lazyWithRecovery(() => import("./pages/not-found").then((m) => ({ default: m.NotFoundPage })));
const TableEntry = lazyWithRecovery(() => import("./pages/TableEntry"));
const TableLanding = lazyWithRecovery(() => import("./pages/TableLanding"));
const ScreenScanTable = lazyWithRecovery(() => import("./pages/screen_scan_table"));

const RouteLoader = () => (
  <div className="h-[100dvh] w-full bg-[linear-gradient(160deg,#0055FEdd_0%,#0055FE_100%)]" aria-label="Loading menu" />
);

function DashboardExperience({ restaurantId }: { restaurantId: string | number | null }) {
  const location = useLocation();
  const navigate = useNavigate();
  const splashSessionKey = useMemo(() => getBrandSplashSessionKey(restaurantId), [restaurantId]);
  const [showSplash, setShowSplash] = useState(() => {
    try {
      return !sessionStorage.getItem(splashSessionKey);
    } catch {
      return true;
    }
  });

  const completeSplash = useCallback(() => {
    setShowSplash(false);
    if (location.pathname === "/splash") {
      navigate("/dashboard", { replace: true });
    }
  }, [location.pathname, navigate]);

  useEffect(() => {
    if (!showSplash && location.pathname === "/splash") {
      navigate("/dashboard", { replace: true });
    }
  }, [location.pathname, navigate, showSplash]);

  return (
    <>
      <Suspense fallback={<RouteLoader />}>
        <DashboardRuntime />
      </Suspense>
      {showSplash ? <ScreenSplash onComplete={completeSplash} sessionKey={splashSessionKey} /> : null}
    </>
  );
}

function resolveStoredRestaurantId() {
  try {
    const parsed = JSON.parse(localStorage.getItem("userInfo") || "{}");
    return (
      parsed?.user?.restaurants?.[0]?.id ||
      parsed?.restaurants?.[0]?.id ||
      parsed?.restaurant?.id ||
      parsed?.restaurant_id ||
      parsed?.restaurantId ||
      localStorage.getItem("restaurantId") ||
      localStorage.getItem("selectedRestaurantId") ||
      localStorage.getItem("restaurant_id") ||
      null
    );
  } catch {
    return localStorage.getItem("restaurant_id");
  }
}

function BrandWrapper({
  children,
  restaurantId,
}: {
  children: ReactNode;
  restaurantId: string | number | null;
}) {
  const savedBrand = useBrandConfig(restaurantId);
  const brand = useMemo(() => resolveBrandVisualStyle(savedBrand), [savedBrand]);
  const hasBranding = shouldRenderBrandExperience(brand);
  const secondaryColor = brand.secondaryColor || "#F1F5F9";
  const accentColor = brand.accentColor || brand.primaryColor || "#0055FE";
  const primaryHsl = useMemo(() => hexToHsl(brand.primaryColor || "#0055FE"), [brand.primaryColor]);
  const primaryForegroundHsl = useMemo(() => readableTextHsl(brand.primaryColor || "#0055FE"), [brand.primaryColor]);
  const secondaryForegroundHsl = useMemo(() => readableTextHsl(secondaryColor), [secondaryColor]);
  const accentForegroundHsl = useMemo(() => readableTextHsl(accentColor), [accentColor]);
  const fontFamily = useMemo(() => getBrandFontFamily(brand.fontPreset), [brand.fontPreset]);

  useEffect(() => {
    const root = document.documentElement;
    root.style.setProperty("--primary", primaryHsl);
    root.style.setProperty("--primary-foreground", primaryForegroundHsl);
    root.style.setProperty("--brand-primary", brand.primaryColor || "#0055FE");
    root.style.setProperty("--brand-primary-foreground", `hsl(${primaryForegroundHsl})`);
    root.style.setProperty("--brand-secondary", secondaryColor);
    root.style.setProperty("--brand-secondary-foreground", `hsl(${secondaryForegroundHsl})`);
    // Accent remains a small-tag token. Existing semantic accent surfaces follow
    // Primary so Accent can never become a large background fill.
    root.style.setProperty("--accent", primaryHsl);
    root.style.setProperty("--accent-foreground", primaryForegroundHsl);
    root.style.setProperty("--brand-accent", accentColor);
    root.style.setProperty("--brand-accent-foreground", `hsl(${accentForegroundHsl})`);
    const themedProperties = [
      "--color-background",
      "--color-card",
      "--color-foreground",
      "--color-secondary",
      "--color-secondary-foreground",
      "--color-muted",
      "--color-muted-foreground",
      "--color-border",
    ];
    if (hasBranding) {
      root.style.setProperty("--font-sans", fontFamily);
      root.style.setProperty("--brand-font-family", fontFamily);
      root.style.setProperty("font-family", fontFamily);
      if (brand.themePreset === "luxury_dark") {
        root.style.setProperty("--color-background", "#0f172a");
        root.style.setProperty("--color-card", "#1e293b");
        root.style.setProperty("--color-foreground", "#f8fafc");
        root.style.setProperty("--color-secondary", brand.secondaryColor || "#334155");
        root.style.setProperty("--color-secondary-foreground", brand.secondaryColor ? `hsl(${secondaryForegroundHsl})` : "#f8fafc");
        root.style.setProperty("--color-muted", "#334155");
        root.style.setProperty("--color-muted-foreground", "#cbd5e1");
        root.style.setProperty("--color-border", "#475569");
      } else if (brand.themePreset === "warm_casual") {
        root.style.setProperty("--color-background", "#fff7ed");
        root.style.setProperty("--color-card", "#fffaf2");
        root.style.setProperty("--color-foreground", "#431407");
        root.style.setProperty("--color-secondary", brand.secondaryColor || "#ffedd5");
        root.style.setProperty("--color-secondary-foreground", brand.secondaryColor ? `hsl(${secondaryForegroundHsl})` : "#7c2d12");
        root.style.setProperty("--color-muted", "#fed7aa");
        root.style.setProperty("--color-muted-foreground", "#9a3412");
        root.style.setProperty("--color-border", "#fdba74");
      }
    } else {
      root.style.removeProperty("--font-sans");
      root.style.removeProperty("--brand-font-family");
      root.style.removeProperty("font-family");
    }

    return () => {
      root.style.removeProperty("--primary");
      root.style.removeProperty("--primary-foreground");
      root.style.removeProperty("--brand-primary");
      root.style.removeProperty("--brand-primary-foreground");
      root.style.removeProperty("--brand-secondary");
      root.style.removeProperty("--brand-secondary-foreground");
      root.style.removeProperty("--accent");
      root.style.removeProperty("--accent-foreground");
      root.style.removeProperty("--brand-accent");
      root.style.removeProperty("--brand-accent-foreground");
      root.style.removeProperty("--font-sans");
      root.style.removeProperty("--brand-font-family");
      root.style.removeProperty("font-family");
      themedProperties.forEach((property) => root.style.removeProperty(property));
    };
  }, [accentColor, accentForegroundHsl, brand.primaryColor, brand.secondaryColor, brand.themePreset, fontFamily, hasBranding, primaryForegroundHsl, primaryHsl, secondaryColor, secondaryForegroundHsl]);

  return <ActiveBrandProvider brand={brand}>{children}</ActiveBrandProvider>;
}

function App() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();
  const restaurantId = useMemo(
    () => searchParams.get("restaurant_id") || searchParams.get("restaurantId") || resolveStoredRestaurantId(),
    [searchParams, location.pathname],
  );

  useEffect(() => {
    let stopped = false;
    let heartbeatInFlight = false;

    const sendHeartbeat = async () => {
      if (
        stopped ||
        heartbeatInFlight ||
        document.visibilityState !== "visible" ||
        !localStorage.getItem("guest_session_token")
      ) {
        return;
      }

      heartbeatInFlight = true;
      try {
        await axiosInstance.post("/api/customer/session/heartbeat/");
      } catch (error) {
        // 410 means the table session has ended, so return to the start.
        // Other failures stay silent so they never interrupt ordering.
        if (!stopped && isAxiosError(error) && error.response?.status === 410) {
          clearGuestSessionStorage();
          window.location.assign("/");
        }
      } finally {
        heartbeatInFlight = false;
      }
    };

    const handleVisibilityChange = () => {
      if (document.visibilityState === "visible") void sendHeartbeat();
    };

    void sendHeartbeat();
    const intervalId = window.setInterval(
      () => void sendHeartbeat(),
      GUEST_SESSION_HEARTBEAT_INTERVAL_MS,
    );
    document.addEventListener("visibilitychange", handleVisibilityChange);
    window.addEventListener("focus", sendHeartbeat);

    return () => {
      stopped = true;
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", handleVisibilityChange);
      window.removeEventListener("focus", sendHeartbeat);
    };
  }, []);

  useEffect(() => {
    // Only run auto-login/redirect logic if we are at the root path
    if (location.pathname !== "/") {
      return;
    }

    if (readQrTableLink(searchParams)) return;
    if (localStorage.getItem("guest_session_token") || localStorage.getItem("userInfo")) {
      navigate("/dashboard", { replace: true });
    } else {
      navigate("/scan-table", { replace: true });
    }
  }, [searchParams, navigate, location.pathname]);

  return (
    <Suspense fallback={<RouteLoader />}>
      <BrandWrapper restaurantId={restaurantId}>
        <Routes>
      <Route path="/" element={readQrTableLink(searchParams) ? <TableLanding /> : <RouteLoader />} />
      <Route path="/cart" element={<Navigate to="/dashboard/cart" replace />} />
      <Route path="/orders" element={<Navigate to="/dashboard/orders" replace />} />
      <Route path="/chat" element={<Navigate to="/dashboard/message" replace />} />
      <Route path="/call" element={<Navigate to="/dashboard?call=1" replace />} />
      <Route path="/scan-table" element={<ScreenScanTable />} />
      <Route path="/login" element={<TableLanding />} /> {/* Added for QR Code compatibility */}
      <Route path="/t/:restaurantId/:tableToken" element={<TableLanding />} />
      <Route element={
        <PrivateRouteGuard>
          <QrGuestGate key={String(restaurantId || "default")}>
            <DashboardExperience restaurantId={restaurantId} />
          </QrGuestGate>
        </PrivateRouteGuard>
      }>
        <Route path="/splash" element={<ScreenHome />} />
        <Route path="/dashboard">
        <Route index={true} element={<ScreenHome />} />
        <Route path="message" element={<ScreenMessage />} />
        <Route path="cart" element={<ScreenCart />} />
        <Route path="orders" element={<ScreenOrders />} />
        <Route path="checkout" element={<CheckoutPage />} />
        </Route>
      </Route>

      <Route path="/table/:uuid" element={<TableEntry />} />
      <Route path="/dashboard/success" element={<SuccessPage />} />
      <Route path="/dashboard/cancel" element={<CancelPage />} />
      <Route path="/thankyou" element={<SuccessPage />} />
      <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </BrandWrapper>
    </Suspense>
  );
}

export default App;
