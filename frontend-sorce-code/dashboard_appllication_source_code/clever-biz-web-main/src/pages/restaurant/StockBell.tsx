import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Bell, BookOpen, CalendarDays, ClipboardCheck, Wallet, type LucideIcon } from "lucide-react";
import { alertPath, criticalAlerts, getInventory, inventoryKey, type Alert, type Scope } from "./inventory";
import "@/components/portal-shell.css";

const icons: Record<string, LucideIcon> = { needs_recipe: BookOpen, count_due: ClipboardCheck, high_variance: ClipboardCheck, unpaid_orders: Wallet, expired: CalendarDays, expiring: CalendarDays };
/** An alert that went away and came back is new again. */
const keyOf = (alert: Alert) => `${alert.id}@${alert.since ?? ""}`;

function readKeys(storageKey: string) {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(storageKey) ?? "[]");
    return Array.isArray(saved) ? saved.map(String) : [];
  } catch {
    return [];
  }
}

export default function StockBell({ scope, inventoryUrl }: { scope: Scope; inventoryUrl: string }) {
  const navigate = useNavigate();
  const anchor = useRef<HTMLDivElement>(null);
  const storageKey = `stock-alerts-read:${scope.restaurantId}:${scope.userId}`;
  const [open, setOpen] = useState(false);
  const [read, setRead] = useState(() => readKeys(storageKey));
  const query = useQuery({
    queryKey: [...inventoryKey(scope), "alerts"], queryFn: ({ signal }) => getInventory<Alert[]>(scope, "alerts", signal),
    staleTime: 15000, refetchInterval: 60000, retry: false,
  });
  const alerts = query.data ?? [];
  const unread = alerts.filter((alert) => !read.includes(keyOf(alert)));

  useEffect(() => {
    if (!open) return;
    const outside = (event: MouseEvent) => { if (!anchor.current?.contains(event.target as Node)) setOpen(false); };
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", outside);
    document.addEventListener("keydown", escape);
    return () => { document.removeEventListener("mousedown", outside); document.removeEventListener("keydown", escape); };
  }, [open]);

  function markRead(rows: Alert[]) {
    // Keep only alerts that still exist, so the saved list cannot grow for ever.
    const next = alerts.map(keyOf).filter((key) => read.includes(key) || rows.some((row) => keyOf(row) === key));
    setRead(next);
    localStorage.setItem(storageKey, JSON.stringify(next));
  }

  const today = new Date().toDateString();
  const isToday = (alert: Alert) => !alert.since || new Date(alert.since).toDateString() === today;
  const groups = [["Today", alerts.filter(isToday)], ["Earlier", alerts.filter((alert) => !isToday(alert))]] as const;
  const when = (alert: Alert) => alert.since && new Date(alert.since).toLocaleString("en-GB", isToday(alert) ? { hour: "2-digit", minute: "2-digit" } : { day: "numeric", month: "short" });

  return <div className="relative inline-flex items-center" ref={anchor}>
    <button type="button" className="stock-bell" aria-expanded={open} aria-label={unread.length ? `Notifications, ${unread.length} unread` : "Notifications"} onClick={() => setOpen(!open)}>
      <Bell size={20} strokeWidth={1.8} />{unread.length > 0 && <span className="stock-bell-count">{unread.length > 99 ? "99+" : unread.length}</span>}</button>
    {open && <section className="stock-bell-panel" aria-label="Notifications">
      <header><h2>Notifications</h2><button type="button" disabled={!unread.length} onClick={() => markRead(alerts)}>Mark all as read</button></header>
      <div className="stock-bell-list">
        {groups.map(([title, rows]) => rows.length > 0 && <div key={title}><h3>{title}</h3>{rows.map((alert) => {
          const Icon = icons[alert.type] ?? AlertTriangle;
          return <button type="button" key={alert.id} className="stock-bell-row" data-urgent={criticalAlerts.includes(alert.type)} data-read={read.includes(keyOf(alert))}
            onClick={() => { markRead([alert]); setOpen(false); navigate(alertPath(alert, inventoryUrl)); }}>
            <Icon size={18} strokeWidth={1.8} aria-hidden="true" /><span className="min-w-0"><strong>{alert.message}</strong><small>{alert.title} · {alert.suggestion}</small></span>
            <time dateTime={alert.since ?? undefined}>{when(alert)}</time><span className="stock-bell-dot" /></button>;
        })}</div>)}
        {!alerts.length && <p className="stock-bell-empty">{query.isPending ? "Loading notifications…" : query.isError ? "Notifications could not be loaded." : "No stock alerts right now."}</p>}
      </div>
    </section>}
  </div>;
}
