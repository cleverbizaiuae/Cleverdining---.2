import { useEffect, useState, type ReactNode } from "react";
import { isAxiosError } from "axios";
import { Link, useLocation } from "react-router-dom";
import axios from "@/lib/axios";
import { markAppReady } from "@/lib/pwaRecovery";

type Access = "loading" | "allowed" | "staff" | "expired" | "unavailable";

export function QrGuestGate({ children }: { children: ReactNode }) {
  const [access, setAccess] = useState<Access>("loading");
  const { pathname } = useLocation();
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function check() {
      try {
        await axios.get("/api/customer/qr/context/", { signal: controller.signal });
        if (!controller.signal.aborted) setAccess("allowed");
      } catch (error) {
        if (controller.signal.aborted) return;
        const status = isAxiosError(error) ? error.response?.status : undefined;
        if (status === 403) setAccess("staff");
        else if (status === 404 || status === 401) setAccess("expired");
        else setAccess((current) => current === "allowed" ? current : "unavailable");
      }
      if (!controller.signal.aborted) timer = setTimeout(check, 10000);
    }
    void check();
    return () => { controller.abort(); clearTimeout(timer); };
  }, []);

  // The startup cover lifts when a page loads. These messages replace the page, so they lift it themselves.
  useEffect(() => { if (access !== "loading") markAppReady(); }, [access]);

  if (access === "allowed" || (access === "expired" && pathname === "/dashboard/orders")) return <>{children}</>;
  return <main className="grid min-h-[100dvh] place-content-center gap-3 p-6 text-center">
    {access === "loading" && <p role="status">Loading restaurant…</p>}
    {access === "staff" && <><h1 className="text-2xl font-semibold">Table Service</h1><p>Please ask your server to place your order.</p></>}
    {access === "expired" && <><p>Scan your table QR code to continue.</p><Link className="underline" to="/scan-table">Scan table</Link></>}
    {access === "unavailable" && <p role="status">The restaurant is unavailable. Reconnecting…</p>}
  </main>;
}
