import { lazy, Suspense, useCallback, useEffect, useMemo, useState, type ComponentType, type ReactNode } from "react";
import { Navigate, Route, Routes, useSearchParams, useNavigate, useLocation } from "react-router-dom";

import { readQrTableLink } from "./lib/qrTableLink";
import { QrGuestGate } from "./components/QrGuestGate";
import { PrivateRouteGuard } from "./components/route-guard";
import ScreenSplash from "./pages/screen_splash";
import { ActiveBrandProvider, FONT_PRESETS, getBrandSplashSessionKey, hexToHsl, useBrandConfig } from "./lib/useBrandConfig";
import { loadDashboardRuntime, loadHomeScreen } from "./lib/dashboardPreload";
import { markAppReady, recoverFromStaleChunk } from "./lib/pwaRecovery";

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
  const brand = useBrandConfig(restaurantId);
  const hasBranding = brand.brandingEnabled;
  const primaryHsl = useMemo(() => hexToHsl(brand.primaryColor || "#0055FE"), [brand.primaryColor]);
  const fontFamily = useMemo(
    () => FONT_PRESETS.find((font) => font.value === brand.fontPreset)?.family || FONT_PRESETS[0].family,
    [brand.fontPreset],
  );

  useEffect(() => {
    const root = document.documentElement;
    root.style.setProperty("--primary", primaryHsl);
    root.style.setProperty("--brand-primary", brand.primaryColor || "#0055FE");
    const themedProperties = [
      "--color-background",
      "--color-card",
      "--color-foreground",
      "--color-secondary",
      "--color-secondary-foreground",
      "--color-muted",
      "--color-muted-foreground",
      "--color-border",
      "--color-accent",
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
        root.style.setProperty("--color-secondary-foreground", "#f8fafc");
        root.style.setProperty("--color-muted", "#334155");
        root.style.setProperty("--color-muted-foreground", "#cbd5e1");
        root.style.setProperty("--color-border", "#475569");
      } else if (brand.themePreset === "warm_casual") {
        root.style.setProperty("--color-background", "#fff7ed");
        root.style.setProperty("--color-card", "#fffaf2");
        root.style.setProperty("--color-foreground", "#431407");
        root.style.setProperty("--color-secondary", brand.secondaryColor || "#ffedd5");
        root.style.setProperty("--color-secondary-foreground", "#7c2d12");
        root.style.setProperty("--color-muted", "#fed7aa");
        root.style.setProperty("--color-muted-foreground", "#9a3412");
        root.style.setProperty("--color-border", "#fdba74");
      }
      if (brand.accentColor) {
        root.style.setProperty("--color-accent", brand.accentColor);
      }
    } else {
      root.style.removeProperty("--font-sans");
      root.style.removeProperty("--brand-font-family");
      root.style.removeProperty("font-family");
    }

    return () => {
      root.style.removeProperty("--primary");
      root.style.removeProperty("--brand-primary");
      root.style.removeProperty("--font-sans");
      root.style.removeProperty("--brand-font-family");
      root.style.removeProperty("font-family");
      themedProperties.forEach((property) => root.style.removeProperty(property));
    };
  }, [brand.accentColor, brand.primaryColor, brand.secondaryColor, brand.themePreset, fontFamily, hasBranding, primaryHsl]);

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
