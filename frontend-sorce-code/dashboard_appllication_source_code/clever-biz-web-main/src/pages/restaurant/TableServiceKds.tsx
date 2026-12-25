import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Maximize, Minimize, Volume2, VolumeX } from "lucide-react";
import axios from "@/lib/axios";
import { getStaffLoginPath } from "@/lib/auth";
import { useRole } from "@/hooks/useRole";
import { accessDenied, errorText, statusLabels, ticketPath, useClock, useOnline, type Ticket, type TicketStatus } from "./tableService";
import { getInventory, inventoryPath, useInventoryFeature, useInventoryScope, type Alert } from "./inventory";
import { useStationSound } from "./useStationSound";
import "./service-kds.css";

const RecipesWorkspace = lazy(() => import("./RecipesWorkspace"));

const lanes = ["pending", "preparing", "ready"] as const;
type Lane = typeof lanes[number];
type Snapshot = { restaurant: { id: number; name: string; stationLabel: string; timezone: string }; tickets: Ticket[] };
type Transition = { id: number; createdAt: string } & (
  { fromStatus: TicketStatus; toStatus: TicketStatus; actor: string | null } | { undid: number }
);
type Undo = { token: number; expiresAt: string; ticketId: string; previous: TicketStatus };
const EMPTY_TICKETS: Ticket[] = [];

function tableTitle(ticket: Ticket) {
  return ticket.tableName || (ticket.tableNumber ? `Table ${ticket.tableNumber}` : "Table");
}

function elapsed(ms: number) {
  if (!Number.isFinite(ms)) return "—";
  const seconds = Math.max(0, Math.floor(ms / 1000));
  const minutes = Math.floor(seconds / 60);
  const hours = Math.floor(minutes / 60);
  if (hours >= 168) return "7d+";
  if (hours >= 24) return `${Math.floor(hours / 24)}d ${hours % 24}h`;
  if (hours) return `${hours}h ${String(minutes % 60).padStart(2, "0")}m`;
  return `${String(minutes).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
}

function TicketLines({ ticket }: { ticket: Ticket }) {
  const allergies = [ticket.allergies.trim(), ...ticket.items.flatMap((line) => (
    line.allergies && line.allergies.trim() !== ticket.allergies.trim() ? [`${line.name}: ${line.allergies}`]
      : line.allergy && !line.allergies ? [`${line.name}: Allergy noted`] : []
  ))].filter(Boolean);
  const lineNotes = ticket.items.map(({ notes }) => notes.trim()).filter(Boolean);
  const notes = ticket.notes.trim();
  const distinctNotes = notes && ![...lineNotes, lineNotes.join("\n"), lineNotes.join("; ")].includes(notes);
  return <>
    {allergies.length > 0 && <p className="service-kds-allergies"><strong>Allergies</strong> {allergies.join(" · ")}</p>}
    <ul className="service-kds-items">
      {ticket.items.map((line) => <li key={line.id}>
        <strong>{line.quantity} ×</strong><span><strong>{line.name}</strong>
          {line.selectedOptions.serve && <small>Serve: {line.selectedOptions.serve === "double" ? "Double" : "Single"}</small>}
          {line.notes && <small>{line.notes}</small>}
        </span>
      </li>)}
    </ul>
    {distinctNotes && <p className="service-kds-notes"><strong>Order notes</strong> {ticket.notes}</p>}
  </>;
}

function TicketDialog({ ticket, detailPath, time, blocked, error, move, onClose }: {
  ticket: Ticket; detailPath: string; time: (iso: string) => string; blocked: boolean; error: string;
  move: (ticket: Ticket, status: Lane) => Promise<boolean>; onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [confirmFrom, setConfirmFrom] = useState<TicketStatus | null>(null);
  const detail = useQuery({
    queryKey: ["service-kds-ticket", detailPath, ticket.updatedAt],
    queryFn: async ({ signal }) => (await axios.get<Ticket & { timeline: Transition[] }>(detailPath, { signal })).data,
    retry: false,
  });
  const backward = ticket.status === "ready" ? "preparing" : ticket.status === "preparing" ? "pending" : null;
  const confirm = confirmFrom === ticket.status;
  const timeline = detail.data?.timeline ?? [];
  const undone = new Set(timeline.flatMap((event) => "undid" in event ? [event.undid] : []));
  const effective = [...timeline].reverse().flatMap((event) => "undid" in event || undone.has(event.id) ? [] : [event]);
  const started = effective.find((event) => event.fromStatus === "pending" && event.toStatus === "preparing");
  const markedReady = effective.find((event) => event.toStatus === "ready");
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);
  return <dialog ref={dialog} className="service-kds-dialog" aria-labelledby="service-kds-detail-title"
    onCancel={(event) => { event.preventDefault(); if (confirm) setConfirmFrom(null); else onClose(); }}
    onClick={(event) => { if (event.currentTarget === event.target) onClose(); }}>
    <div className="service-kds-dialog-body">
      <header><h2 id="service-kds-detail-title">FULL TICKET</h2><button type="button" className="service-kds-button" onClick={onClose}>Close</button></header>
      <h3>{tableTitle(ticket)} · {ticket.stationLabel}</h3>
      <dl className="service-kds-metadata">
        <div><dt>Order ID</dt><dd>{ticket.orderId ?? ticket.id}</dd></div>
        <div><dt>Source</dt><dd>{ticket.source === "qr" ? "QR" : "Table Service"}</dd></div>
        <div><dt>Received</dt><dd>{time(ticket.sentAt ?? ticket.createdAt)}</dd></div>
        {ticket.guestCount != null && <div><dt>Guests</dt><dd>{ticket.guestCount}</dd></div>}
        <div><dt>Status</dt><dd>{statusLabels[ticket.status]}</dd></div>
        {ticket.drinksTiming && <div><dt>Drinks timing</dt><dd>{ticket.drinksTiming === "with_food" ? "With food" : "Now"}</dd></div>}
        {started?.actor && <div><dt>Started by</dt><dd>{started.actor}</dd></div>}
        {ticket.status === "ready" && markedReady?.actor && <div><dt>Marked ready by</dt><dd>{markedReady.actor}</dd></div>}
      </dl>
      <TicketLines ticket={ticket} />
      {detail.isError && <p role="status">The ticket timeline is unavailable.</p>}
      {!!timeline.length && <section><h4>Ticket timeline</h4><ol className="service-kds-timeline">
        {timeline.map((event) => <li key={event.id}>{time(event.createdAt)} · {"undid" in event
          ? "Status change undone" : `${statusLabels[event.fromStatus]} → ${statusLabels[event.toStatus]}${event.actor ? ` · ${event.actor}` : ""}`}</li>)}
      </ol></section>}
      {error && <p className="service-kds-alert" role="alert">{error}</p>}
      {backward && (confirm ? <section className="service-kds-confirm" aria-label="Move this ticket backward?">
        <h4>Move this ticket backward?</h4>
        <button type="button" className="service-kds-button" onClick={() => setConfirmFrom(null)}>Keep current status</button>
        <button type="button" className="service-kds-button service-kds-primary" disabled={blocked}
          onClick={async () => { if (await move(ticket, backward)) onClose(); }}>Confirm move back</button>
      </section> : <button type="button" className="service-kds-button" disabled={blocked} onClick={() => setConfirmFrom(ticket.status)}>Back to {statusLabels[backward]}</button>)}
    </div>
  </dialog>;
}

export default function TableServiceKds({ qr = false }: { qr?: boolean }) {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const client = useQueryClient();
  const { userInfo, userRole, clearUserData } = useRole();
  const portal = qr ? "qr" : "ts";
  const inventoryAccess = useInventoryScope(portal);
  const inventory = useInventoryFeature(inventoryAccess.scope, userRole === "chef");
  const canViewRecipes = userRole === "chef" && Boolean(inventory.data?.entitled && inventory.data.recipesEnabled);
  const showingRecipes = !qr && canViewRecipes && params.get("view") === "recipes";
  const stockAlerts = useQuery({
    queryKey: ["station-stock-alerts", portal, userInfo?.id, inventoryAccess.scope.restaurantId],
    queryFn: ({ signal }) => getInventory<Alert[]>(inventoryAccess.scope, "alerts", signal),
    enabled: Boolean(userInfo?.id) && (userRole === "bartender" || Boolean(inventory.data?.entitled && inventory.data.enabled)),
    retry: false, refetchInterval: 20000,
  });
  const activeAlerts = stockAlerts.isError ? [] : stockAlerts.data ?? [];
  const online = useOnline();
  const now = useClock(1000);
  const [lane, setLane] = useState<Lane>("pending");
  const [selected, setSelected] = useState<string | null>(null);
  const [textSize, setTextSize] = useState<string>(() => {
    const value = localStorage.getItem("service-kds-text-size");
    return value === "small" || value === "large" ? value : "medium";
  });
  const [fullscreen, setFullscreen] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const lock = useRef(new Set<string>());
  const [error, setError] = useState("");
  const [undo, setUndo] = useState<Undo | null>(null);
  const snapshot = useQuery({
    queryKey: [qr ? "qr-station-snapshot" : "table-service-snapshot", userInfo?.id, userRole, userInfo?.restaurants?.[0]?.id],
    enabled: Boolean(userInfo?.id),
    queryFn: async ({ signal }) => (await axios.get<Snapshot>(qr ? "/api/staff/qr/stations/" : "/api/staff/snapshot/", { signal })).data,
    refetchInterval: online ? (qr ? 1200 : 1000) : false,
    retry: false,
  });
  const denied = accessDenied(snapshot.error);
  const data = denied ? undefined : snapshot.data;
  const tickets = data?.tickets ?? EMPTY_TICKETS;
  const sound = useStationSound(data?.tickets, now);
  const offline = !online || (snapshot.isError && !denied);
  const current = tickets.find(({ id }) => id === selected);
  const visibleUndo = undo && Date.parse(undo.expiresAt) > now ? undo : null;
  const formatter = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", timeZone: safeTimezone(data?.restaurant.timezone) });
  const time = (iso: string) => {
    const stamp = Date.parse(iso);
    return Number.isFinite(stamp) ? formatter.format(stamp) : "—";
  };
  const sorted = [...tickets].sort((a, b) => Number(Boolean(b.priority)) - Number(Boolean(a.priority))
    || Date.parse(a.sentAt ?? a.createdAt) - Date.parse(b.sentAt ?? b.createdAt) || a.id.localeCompare(b.id));

  useEffect(() => {
    const update = () => setFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener("fullscreenchange", update);
    return () => document.removeEventListener("fullscreenchange", update);
  }, []);
  useEffect(() => { localStorage.setItem("service-kds-text-size", textSize); }, [textSize]);

  async function setStatus(ticketId: string, action: () => Promise<void>) {
    if (offline || denied || lock.current.size || !navigator.onLine) return false;
    lock.current.add(ticketId);
    setBusy(ticketId);
    setError("");
    try {
      await action();
      return true;
    } catch (failure) {
      setError(errorText(failure));
      return false;
    } finally {
      await snapshot.refetch();
      lock.current.delete(ticketId);
      setBusy(null);
    }
  }

  const statusPath = (id: string) => qr ? `/api/staff/qr/stations/${id}/status/` : `${ticketPath(id)}/status/`;

  function move(ticket: Ticket, status: Lane) {
    return setStatus(ticket.id, async () => {
      const { data: result } = await axios.patch<{ changed: boolean; undo: Omit<Undo, "ticketId" | "previous"> | null }>(
        statusPath(ticket.id), { status, expectedStatus: ticket.status },
      );
      if (result.undo) setUndo({ ...result.undo, ticketId: ticket.id, previous: ticket.status });
      if (result.changed && status === "ready") sound.play("ready");
      if (result.changed) setLane(status);
    });
  }

  function logout() {
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
    client.removeQueries({ queryKey: [qr ? "qr-station-snapshot" : "table-service-snapshot"] });
    client.removeQueries({ queryKey: ["service-kds-ticket"] });
    clearUserData();
    sessionStorage.removeItem("profile_synced");
    navigate(getStaffLoginPath(qr ? "/qr/adminlogin" : "/ts/staff-ordering/login"), { replace: true });
  }

  return <main className="service-kds" data-text-size={textSize}>
    <header className="service-kds-header">
      <div className="service-kds-identity"><p>{data?.restaurant.name}</p><h1>{data?.restaurant.stationLabel ?? "Station tickets"}</h1></div>
      {data && !showingRecipes && <nav className="service-kds-tabs" aria-label="Ticket status">
        {lanes.map((status) => <button type="button" key={status} aria-pressed={lane === status} aria-controls={tickets.length ? `service-kds-lane-${status}` : undefined}
          onClick={() => setLane(status)}>{statusLabels[status]} <span>{tickets.filter((ticket) => ticket.status === status).length}</span></button>)}
      </nav>}
      <div className="service-kds-controls">
        {inventory.data?.entitled && inventory.data.enabled && <Link className="service-kds-button" to={inventoryPath(portal, false)}>Inventory</Link>}
        {canViewRecipes && (qr ? <Link className="service-kds-button" to={inventoryPath(portal, false).replace(/inventory$/, "recipes")}>Recipes</Link>
          : <nav aria-label="Kitchen display views" className="service-kds-views">
            <Link className="service-kds-button" to={{ search: "" }} aria-current={!showingRecipes ? "page" : undefined}>Orders</Link>
            <Link className="service-kds-button" to={{ search: "?view=recipes" }} aria-current={showingRecipes ? "page" : undefined}>Recipes</Link>
          </nav>)}
        {activeAlerts.length > 0 && <details className="service-kds-stock-alerts"><summary className="service-kds-button">Stock alerts ({activeAlerts.length})</summary>
          <ul>{activeAlerts.slice(0, 8).map((alert) => <li key={alert.id}>{alert.title} · {alert.message}
            {userRole === "chef" && <Link to={`${inventoryPath(portal, false)}?materialId=${alert.materialId}`}>View material</Link>}
          </li>)}</ul>
        </details>}
        <button type="button" className="service-kds-button" onClick={() => void sound.toggle()}>
          {sound.enabled ? <Volume2 size={18} /> : <VolumeX size={18} />}
          {sound.enabled ? "Sound on" : sound.activated ? "Muted" : "Enable sound"}
        </button>
        {sound.enabled && <input className="service-kds-volume" aria-label="Sound volume" type="range" min={0} max={100} value={sound.volume}
          onChange={(event) => sound.setVolume(Number(event.currentTarget.value))} />}
        <select className="service-kds-button" aria-label="Text size" value={textSize}
          onChange={(event) => setTextSize(event.target.value)}>
          <option value="small">Small</option><option value="medium">Medium</option><option value="large">Large</option>
        </select>
        {document.fullscreenEnabled && <button type="button" className="service-kds-button" onClick={() => {
          const operation = fullscreen ? document.exitFullscreen() : document.documentElement.requestFullscreen();
          void operation.catch(() => setError("Full screen is unavailable."));
        }}>{fullscreen ? <Minimize size={18} /> : <Maximize size={18} />}{fullscreen ? "Exit full screen" : "Full screen"}</button>}
        <button type="button" className="service-kds-button" onClick={logout}>Log out</button>
      </div>
    </header>
    {offline && <p className="service-kds-alert" role="status">Connection lost, reconnecting. Ticket updates cannot be sent until the connection returns.</p>}
    {denied && <p className="service-kds-alert" role="alert">{errorText(snapshot.error)}</p>}
    {error && !current && <p className="service-kds-alert" role="alert">{error}</p>}
    {snapshot.isPending && online && <p role="status">Loading tickets…</p>}
    {showingRecipes && <div className="service-kds-recipes">
      <Suspense fallback={<p role="status">Loading recipes…</p>}><RecipesWorkspace portal={portal} embedded /></Suspense>
    </div>}
    {!showingRecipes && data && visibleUndo && <div className="service-kds-undo" role="status">
      Status updated <button className="service-kds-button" type="button" disabled={offline || Boolean(busy)} onClick={() => void setStatus(visibleUndo.ticketId, async () => {
        await axios.post(`${ticketPath(visibleUndo.ticketId)}/transitions/${visibleUndo.token}/undo/`);
        if (visibleUndo.previous !== "cancelled" && visibleUndo.previous !== "delivered") setLane(visibleUndo.previous);
        setUndo(null);
      })}>Undo</button>
    </div>}
    {!showingRecipes && data && !tickets.length && <section className="service-kds-empty"><h2>No active orders</h2><p>New tickets will appear here in arrival order.</p></section>}
    {!showingRecipes && data && tickets.length > 0 && <div className="service-kds-board">
      {lanes.map((status) => {
        const laneTickets = sorted.filter((ticket) => ticket.status === status);
        return <section className="service-kds-lane" id={`service-kds-lane-${status}`} key={status} data-lane={status} data-selected={lane === status}
          aria-labelledby={`service-kds-heading-${status}`}>
          <h2 id={`service-kds-heading-${status}`}>{statusLabels[status]} <span>{laneTickets.length}</span></h2>
          <div className="service-kds-cards">
            {!laneTickets.length && <p className="service-kds-lane-empty">No {statusLabels[status].toLowerCase()} tickets</p>}
            {laneTickets.map((ticket) => {
              const age = now - Date.parse(ticket.sentAt ?? ticket.createdAt);
              const grade = age >= 900_000 ? "Late" : age >= 600_000 ? "Slow" : null;
              return <article className="service-kds-card" key={ticket.id} aria-label={`${tableTitle(ticket)} ${ticket.stationLabel} ticket`}
                onClick={() => { setError(""); setSelected(ticket.id); }}>
                <div className="service-kds-card-top">
                  <div><h3><button type="button" aria-label={`Open full ticket for ${tableTitle(ticket)}`}>{tableTitle(ticket)}</button></h3>
                    <p>{[ticket.tableNumber && `Table ${ticket.tableNumber}`, ticket.tableArea].filter(Boolean).join(" · ")}</p></div>
                  <div className="service-kds-card-time"><strong data-grade={grade ?? undefined}>{elapsed(age)}{grade && <small>{grade}</small>}</strong>
                    <p>{time(ticket.sentAt ?? ticket.createdAt)}</p></div>
                </div>
                <TicketLines ticket={ticket} />
                {status !== "ready" && <button type="button" className="service-kds-button service-kds-primary service-kds-card-action" disabled={offline || Boolean(busy)}
                  onClick={(event) => { event.stopPropagation(); void move(ticket, status === "pending" ? "preparing" : "ready"); }}>
                  {status === "pending" ? "Start preparing" : "Mark ready"}
                </button>}
              </article>;
            })}
          </div>
        </section>;
      })}
    </div>}
    {!showingRecipes && current && <TicketDialog key={current.id} ticket={current} detailPath={qr ? `/api/staff/qr/stations/${current.id}/` : `${ticketPath(current.id)}/station-detail/`} time={time} blocked={offline || Boolean(busy)} error={error}
      move={move} onClose={() => setSelected(null)} />}
  </main>;
}

function safeTimezone(timezone: string | undefined) {
  if (timezone) {
    try { return new Intl.DateTimeFormat("en", { timeZone: timezone }).resolvedOptions().timeZone; }
    catch { return "UTC"; }
  }
  return "UTC";
}
