import { createRoot } from "react-dom/client";
import App from "./routes.tsx";
import { BrowserRouter } from "react-router-dom";
import "./main.css";
import { Toaster } from "react-hot-toast";
import { registerSW } from "virtual:pwa-register";
import { initSentry } from "./monitoring/sentry.ts";
import { preloadCachedBrandAssets } from "./lib/useBrandConfig.ts";

const PWA_UPDATE_INTERVAL_MS = 15 * 60 * 1000;
let serviceWorkerRegistration: ServiceWorkerRegistration | undefined;

const checkForPwaUpdate = () => {
  if (
    !serviceWorkerRegistration ||
    !navigator.onLine ||
    document.visibilityState === "hidden"
  ) {
    return;
  }

  void serviceWorkerRegistration.update().catch(() => undefined);
};

registerSW({
  immediate: true,
  onRegisteredSW(_swUrl, registration) {
    serviceWorkerRegistration = registration;
    checkForPwaUpdate();
  },
});

if ("serviceWorker" in navigator) {
  window.addEventListener("online", checkForPwaUpdate);
  window.addEventListener("pageshow", checkForPwaUpdate);
  document.addEventListener("visibilitychange", checkForPwaUpdate);
  window.setInterval(checkForPwaUpdate, PWA_UPDATE_INTERVAL_MS);
}

// --- PWA App Badge (for installed PWA icon) ---
function updateAppBadge(count: number) {
  try {
    if ('setAppBadge' in navigator) {
      if (count > 0) {
        (navigator as any).setAppBadge(count);
      } else {
        (navigator as any).clearAppBadge();
      }
    }
  } catch (e) {
    // Gracefully fail if not supported
  }
}

// Export for use in other components
(window as any).__updateAppBadge = updateAppBadge;

// --- Render App ---
const root = createRoot(document.getElementById("root")!);
preloadCachedBrandAssets();

root.render(
  <BrowserRouter>
    <App />
    <Toaster />
  </BrowserRouter>
);

const runAfterStartup = () => initSentry();
if (typeof window.requestIdleCallback === "function") {
  window.requestIdleCallback(runAfterStartup, { timeout: 2000 });
} else {
  globalThis.setTimeout(runAfterStartup, 0);
}
