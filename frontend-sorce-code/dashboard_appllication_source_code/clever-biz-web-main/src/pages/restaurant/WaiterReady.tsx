import { useEffect, useRef, useState } from "react";
import { Bell, ChevronLeft, ChevronRight } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import axios from "@/lib/axios";
import { accessDenied, useClock, waiterNoticeKey, type Ticket } from "./tableService";

type Notice = { id: string; title: string; detail: string; createdAt: string; urgent: boolean; href: string };

function savedRead(key: string) {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(key) ?? "[]");
    return Array.isArray(value) ? value.filter((id): id is string => typeof id === "string") : [];
  } catch {
    return [];
  }
}

export function WaiterBell({ waiterId, restaurantId, online, onOpenTicket }: {
  waiterId: number; restaurantId: number; online: boolean; onOpenTicket: (href: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const readKey = `service-ready-read:${restaurantId}:${waiterId}`;
  const [read, setRead] = useState(() => new Set(savedRead(readKey)));
  const panel = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const feed = useQuery({
    queryKey: waiterNoticeKey(waiterId, restaurantId),
    queryFn: async ({ signal }) => (await axios.get<Notice[]>("/api/staff/notifications/", { signal, params: { restaurantId } })).data,
    refetchInterval: online ? 5000 : false,
    retry: false,
  });
  const notices = accessDenied(feed.error) ? [] : feed.data ?? [];
  const unread = notices.filter((notice) => !read.has(notice.id)).length;

  useEffect(() => {
    const sync = (event: StorageEvent) => { if (event.key === readKey) setRead(new Set(savedRead(readKey))); };
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, [readKey]);
  useEffect(() => {
    if (!open) return;
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !panel.current?.contains(event.target)) setOpen(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") { setOpen(false); trigger.current?.focus(); }
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  function markRead(ids: string[]) {
    const next = [...new Set([...ids, ...savedRead(readKey)])].slice(0, 500);
    localStorage.setItem(readKey, JSON.stringify(next));
    setRead(new Set(next));
  }

  return <div ref={panel} className="relative">
    <button ref={trigger} type="button" aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"}
      aria-expanded={open} aria-controls="waiter-notifications" onClick={() => setOpen(!open)}
      className="relative grid size-10 place-items-center rounded-lg border border-slate-200 bg-white text-slate-700 hover:bg-slate-50">
      <Bell size={20} />
      {!!unread && <span aria-hidden="true" className="absolute -right-1 -top-1 min-w-5 rounded-full bg-red-600 px-1 text-xs font-bold leading-5 text-white">{unread > 9 ? "9+" : unread}</span>}
    </button>
    {open && <section id="waiter-notifications" aria-label="Notifications" className="fixed inset-x-3 top-[116px] z-20 rounded-xl border border-slate-200 bg-white shadow-lg sm:absolute sm:inset-x-auto sm:right-0 sm:top-full sm:mt-2 sm:w-80">
      <header className="flex items-center justify-between gap-2 border-b border-slate-100 p-3">
        <h2 className="font-semibold">Notifications</h2>
        {!!unread && <button type="button" className="text-sm font-medium text-blue-700 hover:underline" onClick={() => markRead(notices.map(({ id }) => id))}>Mark all as read</button>}
      </header>
      <ul className="max-h-[50dvh] divide-y divide-slate-100 overflow-y-auto">
        {notices.map((notice) => <li key={notice.id}>
          <button className={`block w-full px-3 py-2 text-left hover:bg-blue-50 ${read.has(notice.id) ? "" : "bg-slate-50"}`}
            type="button" onClick={() => { markRead([notice.id]); setOpen(false); onOpenTicket(notice.href); }}>
            <strong className={`block text-sm ${notice.urgent ? "text-red-700" : "text-slate-900"}`}>{notice.title}</strong>
            <span className="block text-sm text-slate-600">{notice.detail}</span>
          </button>
        </li>)}
      </ul>
      {!notices.length && <p className="p-3 text-sm text-slate-500">{feed.isPending && online ? "Loading notifications…" : feed.isError || !online ? "Notifications are unavailable." : "No notifications."}</p>}
    </section>}
  </div>;
}

export function WaiterReadyRail({ tickets, disabled, onServe }: { tickets: Ticket[]; disabled: boolean; onServe: (ticket: Ticket) => void }) {
  const rail = useRef<HTMLDivElement>(null);
  const now = useClock(15000);
  const ready = tickets.filter((ticket) => ticket.status === "ready")
    .sort((a, b) => Date.parse(a.readyAt ?? a.createdAt) - Date.parse(b.readyAt ?? b.createdAt)
      || Date.parse(a.createdAt) - Date.parse(b.createdAt) || a.id.localeCompare(b.id));
  return <section aria-label="Ready for delivery" className="min-w-0 rounded-xl border border-green-200 bg-green-50 p-4">
    <header className="flex items-center justify-between gap-2">
      <h2 className="font-semibold">Ready for delivery <span className="ml-1 rounded-full bg-green-100 px-2 py-0.5 text-sm text-green-900">{ready.length}</span></h2>
      {ready.length > 1 && <div className="flex gap-2">
        <button type="button" onClick={() => rail.current?.scrollBy({ left: -320, behavior: "smooth" })} aria-label="Previous ready tickets" className="rounded-md border border-green-200 bg-white p-1.5"><ChevronLeft size={18} /></button>
        <button type="button" onClick={() => rail.current?.scrollBy({ left: 320, behavior: "smooth" })} aria-label="More ready tickets" className="rounded-md border border-green-200 bg-white p-1.5"><ChevronRight size={18} /></button>
      </div>}
    </header>
    {ready.length ? <div ref={rail} className="mt-3 flex snap-x snap-proximity gap-3 overflow-x-auto pb-2">
      {ready.map((ticket) => {
        const items = ticket.items.reduce((sum, line) => sum + line.quantity, 0);
        const minutes = Math.max(0, Math.floor((now - Date.parse(ticket.readyAt ?? ticket.createdAt)) / 60000));
        return <article key={ticket.id} aria-label={`${ticket.tableName} · ${ticket.stationLabel} ready`} className="w-[min(308px,100%)] shrink-0 snap-start rounded-lg border border-green-200 bg-white p-3">
          <h3 className="font-semibold">{ticket.tableName} · {ticket.stationLabel}</h3>
          {ticket.tableArea && <p className="text-sm text-slate-600">{ticket.tableArea}</p>}
          <p className="my-2 text-sm text-slate-600">{items} {items === 1 ? "item" : "items"} · {minutes} min waiting</p>
          <button type="button" onClick={() => onServe(ticket)} disabled={disabled}
            className="rounded-lg bg-green-700 px-3 py-2 text-sm font-semibold text-white hover:bg-green-800 disabled:opacity-50">Mark served</button>
        </article>;
      })}
    </div> : <p className="mt-2 text-sm text-slate-600">No tickets ready for delivery.</p>}
  </section>;
}
