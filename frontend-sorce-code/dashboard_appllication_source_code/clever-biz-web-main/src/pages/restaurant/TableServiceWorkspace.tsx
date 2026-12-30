import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, NavLink, useNavigate, useSearchParams } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import axios from "@/lib/axios";
import { getStaffLoginPath, MANAGER_DASHBOARD_PATHS } from "@/lib/auth";
import { useRole } from "@/hooks/useRole";

import { accessDenied, errorText, portalLabels, statusLabels, ticketPath, useOnline, waiterNoticeKey, type Station, type Ticket } from "./tableService";
import { WaiterBell, WaiterReadyRail } from "./WaiterReady";
type MenuItem = { id: number; name: string; category: string; price: string; stationId: Station; requiresMeasure: boolean; doubleUpgrade: string; available: boolean };
type Table = { id: number; name: string; capacity: number; sessionId: string | null; tableVersion?: string | null; assignedToOtherWaiter: boolean };
type Snapshot = {
  restaurant: { id: number; name: string; currency?: string; serviceStations?: { id: Station; label: string }[] };
  tables?: Table[]; menu?: MenuItem[]; tickets: Ticket[];
  pendingChanges?: { id: number; ticketId: string; kind: string; reason: string; requestedBy: string }[];
};
type DraftLine = { key: string; item: MenuItem; quantity: number; measure?: "single" | "double" };
type Submission = { orderId: string; sessionId: string; tableVersion: string; replayed: boolean; awaitingPayment: boolean };

const button = "rounded-lg border border-slate-200 px-3 py-2 text-sm font-medium hover:bg-slate-50 disabled:opacity-50";
const primary = "rounded-lg bg-[#0055FE] px-3 py-2 text-sm font-semibold text-white hover:bg-[#0047D1] disabled:opacity-50";
const field = "block w-full rounded-lg border border-slate-200 px-3 py-2 text-sm";

function Composer({ initialTable, snapshot, refresh, onClose }: { initialTable: Table; snapshot: Snapshot; refresh: () => void; onClose: () => void }) {
  const [sessionId, setSessionId] = useState(initialTable.sessionId);
  const [tableVersion, setTableVersion] = useState(initialTable.tableVersion ?? initialTable.sessionId);
  const [section, setSection] = useState<Station>("kitchen");
  const [lines, setLines] = useState<DraftLine[]>([]);
  const [guestCount, setGuestCount] = useState(initialTable.capacity > 1 ? 2 : 1);
  const [notes, setNotes] = useState("");
  const [allergies, setAllergies] = useState("");
  const [drinksTiming, setDrinksTiming] = useState<"now" | "with_food">("now");
  const [mixedTiming, setMixedTiming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const groupId = useRef(crypto.randomUUID());
  const requestKeys = useRef({ kitchen: crypto.randomUUID(), bar: crypto.randomUUID() });
  const sendLock = useRef(false);
  const hasBar = Boolean(snapshot.restaurant.serviceStations?.length);
  const byId = new Map((snapshot.menu ?? []).map((item) => [item.id, item]));
  const effectiveStation = (line: DraftLine) => hasBar ? (byId.get(line.item.id)?.stationId ?? line.item.stationId) : "kitchen";
  const groups = { kitchen: lines.filter((line) => effectiveStation(line) === "kitchen"), bar: lines.filter((line) => effectiveStation(line) === "bar") };
  const mixed = groups.kitchen.length > 0 && groups.bar.length > 0;
  const shownSection = hasBar ? section : "kitchen";
  const matchingMenu = (snapshot.menu ?? []).filter((item) => item.stationId === shownSection);

  function addItem(item: MenuItem) {
    setLines((current) => {
      const existing = !item.requiresMeasure && current.find((line) => line.item.id === item.id);
      return existing ? current.map((line) => line.key === existing.key ? { ...line, quantity: Math.min(line.quantity + 1, 100) } : line)
        : [...current, { key: crypto.randomUUID(), item, quantity: 1 }];
    });
  }

  async function send(station: Station) {
    if (sendLock.current || !groups[station].length) return;
    if (!navigator.onLine) { setError("You’re offline. Reconnect before sending a ticket."); return; }
    if (groups[station].some((line) => line.item.requiresMeasure && !line.measure)) { setError("Choose Single or Double for each drink."); return; }
    if (!Number.isInteger(guestCount) || guestCount < 1 || guestCount > 100) { setError("Enter a guest count from 1 to 100."); return; }
    sendLock.current = true;
    setBusy(true);
    setError("");
    if (mixed) setMixedTiming(true);
    const sending = groups[station];
    try {
      const { data } = await axios.post<Submission>("/api/staff/orders", {
        requestId: requestKeys.current[station], ticketGroupId: groupId.current, restaurantId: snapshot.restaurant.id,
        tableId: initialTable.id, sessionId, tableVersion, guestCount, notes, allergies, stationId: station,
        drinksTiming: mixed || mixedTiming || station === "bar" ? drinksTiming : null,
        items: sending.map((line) => ({ foodItemId: line.item.id, quantity: line.quantity,
          ...(line.measure ? { selectedOptions: { serve: line.measure } } : {}) })),
      }, { params: { restaurantId: snapshot.restaurant.id } });
      requestKeys.current[station] = crypto.randomUUID();
      setSessionId(data.sessionId);
      setTableVersion(data.tableVersion);
      const sent = new Set(sending.map((line) => line.key));
      const remaining = lines.filter((line) => !sent.has(line.key));
      setLines(remaining);
      refresh();
      if (!remaining.length) onClose();
    } catch (failure) {
      setError(errorText(failure));
      refresh();
    } finally {
      sendLock.current = false;
      setBusy(false);
    }
  }

  return <section className="space-y-4 rounded-xl border border-slate-200 bg-white p-4" aria-label={`Compose order for ${initialTable.name}`}>
    <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="text-lg font-semibold">Add order · {initialTable.name}</h2><button type="button" className={button} onClick={onClose} disabled={busy}>Close composer</button></div>
    <fieldset disabled={busy} className="grid gap-4 lg:grid-cols-[1fr_1fr]">
      <div className="space-y-3">
        <div aria-label="Menu section" role="group" className="flex gap-2"><button type="button" aria-pressed={shownSection === "kitchen"} className={shownSection === "kitchen" ? primary : button} onClick={() => setSection("kitchen")}>Food</button>
          {hasBar && <button type="button" aria-pressed={shownSection === "bar"} className={shownSection === "bar" ? primary : button} onClick={() => setSection("bar")}>Bar</button>}</div>
        <div className="grid max-h-80 gap-2 overflow-y-auto sm:grid-cols-2">
          {matchingMenu.map((item) => <button type="button" className={`${button} text-left`} key={item.id} onClick={() => addItem(item)} disabled={!item.available}>
            <span className="block">{item.name}</span><span className="text-xs text-slate-500">{item.available ? `${item.category} · ${snapshot.restaurant.currency} ${item.price}` : "Sold out"}</span>
          </button>)}
          {!matchingMenu.length && <p className="text-sm text-slate-500">No menu items in this section.</p>}
        </div>
      </div>
      <div className="space-y-3">
        <label className="block text-sm">Guests<input className={field} type="number" min={1} max={100} value={guestCount || ""} onChange={(e) => setGuestCount(Number(e.target.value))} /></label>
        {lines.length ? <ul className="space-y-2">{lines.map((line) => <li key={line.key} className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm">
          <span className="grow">{line.item.name}</span>
          <input aria-label={`Quantity for ${line.item.name}`} className="w-16 rounded border border-slate-200 px-2 py-1" type="number" min={1} max={100} value={line.quantity} onChange={(e) => setLines((current) => current.map((entry) => entry.key === line.key ? { ...entry, quantity: Math.min(100, Math.max(1, Number(e.target.value))) } : entry))} />
          {line.item.requiresMeasure && <select aria-label={`Serve ${line.item.name}`} value={line.measure ?? ""} onChange={(e) => { const value = e.target.value; setLines((current) => current.map((entry) => entry.key === line.key ? { ...entry, measure: value === "single" || value === "double" ? value : undefined } : entry)); }} className="rounded border border-slate-200 px-2 py-1"><option value="">Choose size</option><option value="single">Single</option><option value="double">Double +{line.item.doubleUpgrade}</option></select>}
          <button type="button" aria-label={`Remove ${line.item.name}`} onClick={() => setLines((current) => current.filter((entry) => entry.key !== line.key))} className="text-blue-700">Remove</button>
        </li>)}</ul> : <p className="text-sm text-slate-500">Select items to start a ticket.</p>}
        <label className="block text-sm">Allergies<textarea className={field} maxLength={2000} value={allergies} onChange={(e) => setAllergies(e.target.value)} /></label>
        <label className="block text-sm">Order notes<textarea className={field} maxLength={2000} value={notes} onChange={(e) => setNotes(e.target.value)} /></label>
        {(mixed || mixedTiming) && <label className="block text-sm">Drinks timing<select className={field} value={drinksTiming} disabled={mixedTiming} onChange={(e) => setDrinksTiming(e.target.value === "with_food" ? "with_food" : "now")}><option value="now">Now</option><option value="with_food">With food</option></select></label>}
        <div className="flex flex-wrap gap-2">
          {(["kitchen", "bar"] as const).filter((station) => groups[station].length).map((station) => <button type="button" key={station} className={primary} onClick={() => void send(station)}>Send {station === "kitchen" ? "to Kitchen" : `to ${snapshot.restaurant.serviceStations?.[0]?.label ?? "Bar"}`}</button>)}
        </div>
        {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      </div>
    </fieldset>
  </section>;
}

function TicketContents({ ticket }: { ticket: Ticket }) {
  return <>
    <div className="flex flex-wrap justify-between gap-2"><h3 className="font-semibold">{ticket.tableName} · {ticket.stationLabel}</h3><span className="text-sm text-slate-600">{ticket.awaitingPayment ? "Awaiting payment" : statusLabels[ticket.status]}</span></div>
    <p className="text-xs text-slate-500">{ticket.guestCount} guests{ticket.drinksTiming ? ` · Drinks ${ticket.drinksTiming === "with_food" ? "with food" : "now"}` : ""}</p>
    {ticket.allergies && <p className="mt-2 text-sm font-semibold text-red-800">Allergies · {ticket.allergies}</p>}
    {ticket.notes && <p className="mt-2 text-sm">Notes · {ticket.notes}</p>}
    <ul className="my-2 space-y-1.5 text-sm">{ticket.items.map((line) => <li key={line.id}>
      {line.quantity} × {line.name}{line.selectedOptions.serve && ` · ${line.selectedOptions.serve === "double" ? "Double" : "Single"}`}
      {line.notes && <span className="block text-slate-600">{line.notes}</span>}
      {line.allergy && <span className="block font-medium text-red-700">{line.allergies || "Allergy noted"}</span>}
    </li>)}</ul>
    {ticket.groupStatus && <p className="text-xs text-slate-500">Round · {statusLabels[ticket.groupStatus]}</p>}
  </>;
}

function TicketCorrections({ ticket, perform }: { ticket: Ticket; perform: (action: () => Promise<unknown>) => Promise<boolean> }) {
  const [notes, setNotes] = useState(ticket.notes);
  const [allergies, setAllergies] = useState(ticket.allergies);
  const [reason, setReason] = useState("");
  const [lineId, setLineId] = useState("");
  const [quantity, setQuantity] = useState(0);
  const [notice, setNotice] = useState("");
  const currentLine = ticket.items.find((line) => String(line.id) === lineId);
  async function change(cancel: boolean) {
    setNotice("");
    await perform(async () => {
      const response = cancel ? await axios.post(`${ticketPath(ticket.id)}/cancel/`, { reason })
        : await axios.patch(`${ticketPath(ticket.id)}/items/${lineId}/`, { reason, quantity });
      setNotice(response.status === 202 ? "Sent for manager approval." : "Ticket updated.");
    });
  }
  async function updateNotes(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (await perform(() => axios.patch(`${ticketPath(ticket.id)}/notes/`, { notes, allergies }))) setNotice("Preparation notes updated.");
  }
  return <details className="mt-3 text-sm"><summary className="cursor-pointer text-blue-700">Edit ticket or request cancellation</summary>
    <form className="mt-3 space-y-2" onSubmit={updateNotes}>
      <label className="block">Allergies<textarea className={field} maxLength={2000} value={allergies} onChange={(e) => setAllergies(e.target.value)} /></label>
      <label className="block">Order notes<textarea className={field} maxLength={2000} value={notes} onChange={(e) => setNotes(e.target.value)} /></label>
      <button className={button} type="submit">Save notes</button>
    </form>
    <label className="mt-3 block">Reason<input className={field} value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} /></label>
    <div className="mt-2 flex flex-wrap gap-2">
      <select aria-label="Item to reduce" value={lineId} onChange={(e) => { setLineId(e.target.value); setQuantity(0); }} className="rounded border border-slate-200 px-2"><option value="">Choose item</option>{ticket.items.map((line) => <option key={line.id} value={line.id}>{line.name}</option>)}</select>
      <input aria-label="New quantity" className="w-16 rounded border border-slate-200 px-2" type="number" value={quantity} min={0} max={currentLine ? currentLine.quantity - 1 : 0} onChange={(e) => setQuantity(Number(e.target.value))} />
      <button className={button} type="button" disabled={!currentLine || quantity < 0 || quantity >= currentLine.quantity || reason.trim().length < 3 || Boolean(Number(ticket.paidAmount))} onClick={() => void change(false)}>Reduce quantity</button>
      <button className={button} type="button" disabled={reason.trim().length < 3 || Boolean(Number(ticket.paidAmount))} onClick={() => void change(true)}>Cancel ticket</button>
    </div>
    {notice && <p role="status" className="mt-2 text-sm text-slate-600">{notice}</p>}
  </details>;
}

function balance(ticket: Ticket) {
  return (Number(ticket.total) - Number(ticket.paidAmount ?? 0)).toFixed(2);
}

export default function TableServiceWorkspace({ ordersOnly = false }: { ordersOnly?: boolean }) {
  const navigate = useNavigate();
  const [search] = useSearchParams();
  const client = useQueryClient();
  const { userRole, userInfo, clearUserData } = useRole();
  const online = useOnline();
  const [selected, setSelected] = useState<Table | null>(null);
  const [filter, setFilter] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState("");
  const actionLock = useRef(false);
  const highlighted = useRef<HTMLElement>(null);
  const updates = useRef<BroadcastChannel | null>(null);
  const snapshot = useQuery({
    queryKey: ["table-service-snapshot", userInfo?.id, userRole, userInfo?.restaurants?.[0]?.id],
    enabled: Boolean(userInfo?.id),
    queryFn: async ({ signal }) => (await axios.get<Snapshot>("/api/staff/snapshot/", { signal })).data,
    refetchInterval: online ? (ordersOnly ? 5000 : 4000) : false,
    retry: false,
  });
  const denied = accessDenied(snapshot.error);
  const data = denied ? undefined : snapshot.data;
  const restaurantId = data?.restaurant.id;
  const waiterId = userRole === "staff" ? userInfo?.id : undefined;
  const manager = userRole === "manager" || userRole === "owner";
  const workspace = manager ? MANAGER_DASHBOARD_PATHS.ts : "/ts/staffadmindashboard";
  const target = ordersOnly ? search.get("orderId") : null;
  const targetExists = data?.tickets.some(({ id }) => id === target);
  const refresh = () => { void snapshot.refetch(); };

  useEffect(() => {
    if (target && targetExists) {
      highlighted.current?.focus({ preventScroll: true });
      highlighted.current?.scrollIntoView({ block: "center" });
    }
  }, [target, targetExists]);

  useEffect(() => {
    if (!restaurantId || !waiterId || !("BroadcastChannel" in window)) return;
    const channel = new BroadcastChannel(`staff-order-state:${restaurantId}`);
    updates.current = channel;
    channel.onmessage = () => {
      void client.invalidateQueries({ queryKey: ["table-service-snapshot", waiterId] });
      void client.invalidateQueries({ queryKey: waiterNoticeKey(waiterId, restaurantId) });
    };
    return () => { channel.close(); updates.current = null; };
  }, [client, restaurantId, waiterId]);

  function closeTable(table: Table) {
    // Waiters get the server's "take payment" message; managers may let an unpaid bill go.
    const unpaid = Boolean(data?.tickets.some((ticket) => ticket.tableId === table.id && ticket.status === "delivered" && Number(balance(ticket)) > 0));
    const leaveUnpaid = manager && unpaid;
    if (leaveUnpaid && !window.confirm(`${table.name} still has an unpaid bill. Close it without taking payment?`)) return;
    void perform(() => axios.post(`/api/staff/tables/${table.id}/close/`, { leaveUnpaid }));
  }
  async function perform(action: () => Promise<unknown>) {
    if (actionLock.current || !navigator.onLine) return false;
    actionLock.current = true;
    setBusy(true);
    setError("");
    try { await action(); refresh(); return true; }
    catch (failure) { setError(errorText(failure)); refresh(); return false; }
    finally { setBusy(false); actionLock.current = false; }
  }

  async function serve(ticket: Ticket) {
    setFeedback("");
    const done = await perform(() => axios.patch(`${ticketPath(ticket.id)}/status/`, { status: "delivered", expectedStatus: ticket.status }));
    if (!done) return;
    if (waiterId && restaurantId) void client.invalidateQueries({ queryKey: waiterNoticeKey(waiterId, restaurantId) });
    updates.current?.postMessage({ ticketId: ticket.id });
    setFeedback(`${ticket.tableName} · ${ticket.stationLabel} marked served.`);
  }

  function logout() {
    client.removeQueries({ queryKey: ["table-service-snapshot"] });
    client.removeQueries({ queryKey: ["waiter-ticket-notifications"] });
    clearUserData();
    sessionStorage.removeItem("profile_synced");
    navigate(getStaffLoginPath("/ts/staff-ordering/login"), { replace: true });
  }

  return <main className="min-h-full space-y-5 bg-slate-50 p-4 text-slate-900 sm:p-6">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <div><p className="text-sm text-slate-500">{data?.restaurant.name}</p><h1 className="text-2xl font-bold">{ordersOnly ? "Orders" : "Floor"}</h1><p className="text-xs text-slate-500">{portalLabels.ts}</p></div>
      <div className="flex flex-wrap items-center gap-2">
        {(waiterId || manager) && <nav aria-label="Table Service" className="flex gap-1">
          <NavLink to={`${workspace}/floor`} className={({ isActive }) => `${button} ${isActive ? "bg-blue-50 text-blue-700" : ""}`}>Floor</NavLink>
          <NavLink to={`${workspace}/orders`} className={({ isActive }) => `${button} ${isActive ? "bg-blue-50 text-blue-700" : ""}`}>Orders</NavLink>
        </nav>}
        {manager && <Link to={MANAGER_DASHBOARD_PATHS.ts} className={button}>Manager dashboard</Link>}
        {waiterId && restaurantId && <WaiterBell key={`${waiterId}:${restaurantId}`} waiterId={waiterId} restaurantId={restaurantId}
          online={online} onOpenTicket={(href) => navigate(href)} />}
        <button type="button" className={button} onClick={logout}>Log out</button>
      </div>
    </header>
    {snapshot.isPending && online && <p role="status">Loading Table Service…</p>}
    {!online && <p role="status" className="rounded-lg bg-amber-50 p-3 text-amber-900">Connection lost, reconnecting.</p>}
    {snapshot.isError && online && <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800">{errorText(snapshot.error)} <button type="button" className="underline" onClick={refresh}>Retry</button></p>}
    {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800">{error}</p>}
    {feedback && <p role="status" className="rounded-lg bg-green-50 p-3 text-green-900">{feedback}</p>}
    {data && (ordersOnly || data.tickets.some(({ status }) => status === "ready")) &&
      <WaiterReadyRail tickets={data.tickets} disabled={busy || !online || snapshot.isError} onServe={(ticket) => void serve(ticket)} />}
    {data && !ordersOnly && <>
      <section aria-label="Restaurant tables" className="space-y-3"><label className="block max-w-xs text-sm">Find a table<input className={field} value={filter} onChange={(e) => setFilter(e.target.value)} /></label>
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">{data.tables?.filter((table) => table.name.toLowerCase().includes(filter.toLowerCase())).map((table) => <div key={table.id} className="rounded-xl border border-slate-200 bg-white p-3">
          <p className="font-semibold">{table.name}</p><p className="mb-2 text-sm text-slate-600">{table.capacity} seats · {table.assignedToOtherWaiter ? "Another waiter" : table.sessionId ? "Open" : "Free"}</p>
          <div className="flex flex-wrap gap-2"><button type="button" disabled={table.assignedToOtherWaiter} className={primary} onClick={() => setSelected(table)}>Add order</button>
            {!table.sessionId ? <button type="button" className={button} disabled={busy || !online} onClick={() => void perform(() => axios.post(`/api/staff/tables/${table.id}/open/`))}>Open table</button>
              : <button type="button" className={button} disabled={busy || !online || table.assignedToOtherWaiter || data.tickets.some((ticket) => ticket.tableId === table.id && ticket.status !== "delivered" && ticket.status !== "cancelled")} onClick={() => closeTable(table)}>Close table</button>}</div>
        </div>)}</div>
      </section>
      {selected && <Composer key={selected.id} snapshot={data} initialTable={selected} refresh={refresh} onClose={() => setSelected(null)} />}
      {manager && Boolean(data.pendingChanges?.length) && <section className="rounded-xl border border-slate-200 bg-white p-4"><h2 className="font-semibold">Change requests</h2>{data.pendingChanges?.map((change) => <div key={change.id} className="mt-3 flex flex-wrap items-center gap-2 text-sm">
        <p className="grow">{change.requestedBy} · {change.kind} · {change.reason}</p>
        {(["approve", "reject"] as const).map((decision) => <button type="button" key={decision} className={button} disabled={busy || !online} onClick={() => void perform(() => axios.post(`/api/staff/order-changes/${change.id}/decision/`, { decision }))}>{decision === "approve" ? "Approve" : "Reject"}</button>)}
      </div>)}</section>}
    </>}
    {data && <section aria-label="Tickets" className="space-y-3"><h2 className="text-lg font-semibold">Tickets</h2>
      {target && !targetExists && <p role="status" className="text-sm text-slate-600">This ticket is no longer available.</p>}
      {!data.tickets.length && <p className="rounded-xl border border-slate-200 bg-white p-4 text-sm text-slate-600">No active tickets.</p>}
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {data.tickets.map((ticket) => <article key={ticket.id} ref={ticket.id === target ? highlighted : undefined}
          tabIndex={ticket.id === target ? -1 : undefined} className={`rounded-xl border border-slate-200 bg-white p-4 ${ticket.id === target ? "ring-2 ring-blue-600" : ""}`}
          aria-label={`${ticket.tableName} ${ticket.stationLabel} ticket`}>
          <TicketContents ticket={ticket} />
          {!["delivered", "cancelled"].includes(ticket.status) && <>
            {manager && ticket.awaitingPayment && <button className={primary} type="button" disabled={busy || !online} onClick={() => void perform(() => axios.post(`${ticketPath(ticket.id)}/cash/`, { amount: balance(ticket) }))}>Record cash received · {data.restaurant.currency} {balance(ticket)}</button>}
            {(manager || ticket.waiterId === waiterId) && <TicketCorrections ticket={ticket} perform={perform} />}
          </>}
        </article>)}
      </div>
    </section>}
  </main>;
}
