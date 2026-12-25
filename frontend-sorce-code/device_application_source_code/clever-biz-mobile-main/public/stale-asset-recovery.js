const RECOVERY_PARAM = "_cb_pwa_recover";

async function recoverStaleDeployment() {
  if (typeof window.__forceFreshAppReload === "function") {
    await window.__forceFreshAppReload(true);
    return;
  }

  try {
    if ("serviceWorker" in navigator) {
      const registrations = await navigator.serviceWorker.getRegistrations();
      await Promise.all(registrations.map((registration) => registration.unregister()));
    }
  } catch {
    // Continue to clear caches and reload from the network.
  }

  try {
    if ("caches" in window) {
      const cacheNames = await caches.keys();
      await Promise.all(cacheNames.map((cacheName) => caches.delete(cacheName)));
    }
  } catch {
    // Cache cleanup is best-effort; the reload must still happen.
  }

  const recoveryUrl = new URL(window.location.href);
  recoveryUrl.searchParams.set(RECOVERY_PARAM, String(Date.now()));
  window.location.replace(recoveryUrl.toString());
}

void recoverStaleDeployment();

// Lazy routes expect a default React component. Returning null keeps React
// stable during the brief interval before the network recovery reload.
export default function StaleAssetRecovery() {
  return null;
}

export const NotFoundPage = StaleAssetRecovery;
