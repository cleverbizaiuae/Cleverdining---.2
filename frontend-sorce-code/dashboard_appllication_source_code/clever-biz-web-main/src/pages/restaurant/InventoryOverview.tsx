import { useState, type ReactNode } from "react";
import { Link } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Boxes, CalendarDays, Check, ChefHat, CircleDollarSign, ClipboardCheck, ClipboardList, Clock3, CookingPot, Package, PackagePlus, Truck } from "lucide-react";
import { errorText } from "./tableService";
import {
  alertPath, criticalAlerts, dateText, getInventory, inventoryKey, moneyText, quantityText,
  type AccuracySummary, type Alert, type Batch, type ItemLink, type NeedsRecipe, type Overview, type Purchase, type Tracking, type UnpaidOrder,
} from "./inventory";
import { buttonClass, linkClass, MetricCard, Modal, Muted, Notice, Panel, Pill, secondaryClass, smallClass, useInventoryTools } from "./InventoryUi";

const pageSize = 5;

function AlertRow({ alert, onOpen, inventoryUrl }: { alert: Alert; onOpen: (materialId: string) => void; inventoryUrl: string }) {
  const bad = criticalAlerts.includes(alert.type);
  const { materialId } = alert;
  return <article className="inventory-alert-row">
    <span className="inventory-alert-dot" data-critical={bad} aria-hidden="true" />
    <div className="min-w-0 flex-1">
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-base font-medium text-slate-900">{materialId ? <button type="button" className="text-left text-[length:inherit]! hover:text-[#0055FE]" onClick={() => onOpen(materialId)}>{alert.message}</button>
          : alert.menuItemId ? <Link className="hover:text-[#0055FE]" to={alertPath(alert, inventoryUrl)}>{alert.message}</Link> : alert.message}</p>
        <span className="px-2 text-xs/[18px] font-medium text-slate-700">{alert.title}</span>
      </div>
      {alert.currentQuantity != null && <p className="text-xs/[18px] font-medium text-slate-600">Current: {quantityText(alert.currentQuantity)} {alert.unit} · Minimum: {quantityText(alert.minimumQuantity)} {alert.unit}
        {Number(alert.reservedQuantity) > 0 && ` · In open orders: ${quantityText(alert.reservedQuantity)} ${alert.unit}`}</p>}
      {alert.variance != null && <p className="text-xs/[18px] font-medium text-slate-600">Last count: {quantityText(alert.variance)} {alert.unit}{alert.variancePercent != null && ` (${quantityText(alert.variancePercent)}%)`}</p>}
      <p className="text-xs/[18px] font-medium text-slate-500">Since: {alert.since ? dateText(alert.since, true) : "unknown"}{alert.batchNumber && ` · Batch ${alert.batchNumber}`}</p>
      <p className="text-xs/[18px] font-medium text-slate-500">{alert.suggestion}</p>
    </div>
  </article>;
}

export function UnpaidOrderList({ orders, currency, busy, onChoose }: {
  orders: UnpaidOrder[]; currency?: string; busy: boolean; onChoose: (order: UnpaidOrder, choice: "served" | "never_cooked") => void;
}) {
  return <div className="divide-y divide-slate-100">{orders.map((order) => <div key={order.source + order.orderId} className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm first:pt-0">
    <div className="min-w-0"><p className="font-medium text-slate-900">{order.table}{order.station && ` · ${order.station}`} · {moneyText(order.total, currency)}</p>
      <p className="text-slate-600">{order.items.map((item) => `${item.quantity} × ${item.name}`).join(", ")}</p>
      <p className="text-xs text-slate-500">{dateText(order.createdAt, true)}{Number(order.paid) > 0 && ` · ${moneyText(order.paid, currency)} already paid`}</p></div>
    <div className="flex gap-2">
      <button type="button" className={smallClass} disabled={busy} onClick={() => onChoose(order, "served")}>Served, not paid</button>
      <button type="button" className={smallClass} disabled={busy || Number(order.paid) > 0} onClick={() => onChoose(order, "never_cooked")}>Never cooked</button>
    </div>
  </div>)}</div>;
}

function UnpaidPanel({ orders }: { orders: UnpaidOrder[] }) {
  const { currency, busy, save } = useInventoryTools();
  const [chosen, setChosen] = useState<{ order: UnpaidOrder; choice: "served" | "never_cooked" } | null>(null);
  return <Panel title="Unpaid orders need a decision">
    <p className="mb-4 text-sm text-slate-600">Served orders are written off and taken out of stock. Orders that were never cooked do not change stock.</p>
    <UnpaidOrderList orders={orders} currency={currency} busy={busy} onChoose={(order, choice) => setChosen({ order, choice })} />
    {chosen && <Modal title={chosen.choice === "served" ? "Write off this order?" : "Mark as never cooked?"} busy={busy} onClose={() => setChosen(null)}>
      <p className="text-sm text-slate-600">{chosen.order.table}: {chosen.order.items.map((item) => `${item.quantity} × ${item.name}`).join(", ")}. This closes the order{chosen.choice === "served" ? " and reduces stock" : " without changing stock"}. It cannot be undone.</p>
      <div className="flex justify-end gap-2"><button type="button" className={secondaryClass} disabled={busy} onClick={() => setChosen(null)}>Cancel</button>
        <button type="button" className={buttonClass} disabled={busy} onClick={async () => {
          await save("unpaid-orders", "post", { source: chosen.order.source, orderId: chosen.order.orderId, choice: chosen.choice }, "Order decision saved.");
          setChosen(null);
        }}>{chosen.choice === "served" ? "Write off order" : "Never cooked"}</button></div>
    </Modal>}
  </Panel>;
}

/** Choose which menu items never touch stock, for example bottled water bought and sold as is. */
export function UntrackedDialog({ onClose, recipesUrl }: { onClose: () => void; recipesUrl: string }) {
  const { scope, busy, problem, save } = useInventoryTools();
  const items = useQuery({ queryKey: [...inventoryKey(scope), "untracked-items"], queryFn: ({ signal }) => getInventory<ItemLink[]>(scope, "untracked-items", signal) });
  return <Modal title="Menu items without a recipe" size="wide" busy={busy} problem={problem} onClose={onClose}>
    <p className="text-sm text-slate-600">Every dish needs a recipe so stock can go down when it is sold. Turn tracking off for items you do not count, such as bottled water. <Link className={linkClass} to={recipesUrl}>Open Recipes</Link></p>
    {items.isError && <Notice retry={() => void items.refetch()}>{errorText(items.error)}</Notice>}
    {items.isPending && <Muted>Loading menu items…</Muted>}
    {items.data && !items.data.some((item) => !item.linked) && <Muted>Every menu item has a recipe.</Muted>}
    <div className="divide-y divide-slate-100">{items.data?.filter((item) => !item.linked).map((item) => <div key={item.id} className="flex items-center justify-between gap-3 py-2.5 text-sm">
      <span className="min-w-0"><span className="block font-medium">{item.name}</span><span className="text-xs text-slate-500">{item.category} · {item.tracked ? "Needs a recipe" : "Not tracked"}</span></span>
      <button type="button" className={smallClass} disabled={busy} onClick={() => void save("untracked-items", "post", { itemIds: [item.id], tracked: !item.tracked }, item.tracked ? "Item marked as not tracked." : "Item is tracked again.")}>
        {item.tracked ? "Mark as not tracked" : "Track again"}</button>
    </div>)}</div>
  </Modal>;
}

function SetupStep({ done, number, title, detail, action }: { done: boolean; number: number; title: string; detail: string; action?: ReactNode }) {
  return <li className="flex flex-wrap items-center gap-3 py-3 first:pt-0">
    <span className={`grid h-7 w-7 shrink-0 place-items-center rounded-full border text-xs font-semibold ${done ? "border-emerald-600 bg-emerald-600 text-white" : "border-slate-300 text-slate-600"}`}>{done ? <Check size={14} aria-label="Done" /> : number}</span>
    <span className="min-w-0 flex-1"><span className="block text-sm font-medium text-slate-900">{title}</span><span className="text-sm text-slate-500">{detail}</span></span>
    {action}
  </li>;
}

export function SetupPanel({ tracking, onAddMaterial, onCount, onItems, recipesUrl }: {
  tracking: Tracking; onAddMaterial: () => void; onCount: () => void; onItems: () => void; recipesUrl: string;
}) {
  const { busy, problem, save } = useInventoryTools();
  const [confirming, setConfirming] = useState(false);
  const ready = tracking.readiness;
  if (!ready) return null;
  const paused = tracking.status === "paused";
  const missing = ready.unlinkedItems.length;
  const canStart = ready.materials > 0 && !ready.uncounted.length;
  const start = () => save("start-tracking", "post", { confirmIncomplete: missing > 0 }, "Stock tracking started. Orders paid from now on reduce stock.");
  return <Panel title={paused ? "Resume stock tracking" : "Set up stock tracking"}
    action={<button type="button" className={buttonClass} disabled={busy || !canStart} onClick={() => missing ? setConfirming(true) : void start()}>{paused ? "Resume tracking" : "Start tracking"}</button>}>
    <ol className="divide-y divide-slate-100">
      <SetupStep number={1} done={ready.materials > 0} title="Add your materials" detail={`${ready.materials} ${ready.materials === 1 ? "material" : "materials"}${ready.missingCosts ? ` · ${ready.missingCosts} without a cost` : ""}`}
        action={<button type="button" className={smallClass} onClick={onAddMaterial}>Add material</button>} />
      <SetupStep number={2} done={canStart} title={paused ? "Count every material again" : "Enter an opening count for every material"}
        detail={ready.uncounted.length ? `${ready.uncounted.length} still to count: ${ready.uncounted.slice(0, 4).map((row) => row.name).join(", ")}${ready.uncounted.length > 4 ? "…" : ""}` : ready.materials ? "All counted" : "Add materials first"}
        action={ready.uncounted.length > 0 && <button type="button" className={smallClass} onClick={onCount}>Count now</button>} />
      <SetupStep number={3} done={!missing && !ready.missingDoubles.length} title="Give every menu item a recipe, or mark it as not tracked"
        detail={[missing ? `${missing} of ${ready.items} items have no recipe` : `${ready.items} items ready`,
          ready.missingDoubles.length ? `no double measure for ${ready.missingDoubles.slice(0, 3).map((row) => row.name).join(", ")}` : ""].filter(Boolean).join(" · ")}
        action={<div className="flex gap-2"><button type="button" className={smallClass} onClick={onItems}>Review items</button><Link className={smallClass} to={recipesUrl}>Recipes</Link></div>} />
      <SetupStep number={4} done={false} title={paused ? "Resume tracking" : "Start tracking"} detail="Only orders paid after this moment reduce stock." />
    </ol>
    {confirming && <Modal title="Start with missing recipes?" busy={busy} problem={problem} onClose={() => setConfirming(false)}>
      <p className="text-sm text-slate-600">{missing} menu {missing === 1 ? "item has" : "items have"} no recipe. When {missing === 1 ? "it is" : "they are"} sold, stock will not go down and your numbers will drift until you add the recipes.</p>
      <div className="flex justify-end gap-2"><button type="button" className={secondaryClass} disabled={busy} onClick={() => setConfirming(false)}>Go back</button>
        <button type="button" className={buttonClass} disabled={busy} onClick={async () => { if (await start()) setConfirming(false); }}>Start anyway</button></div>
    </Modal>}
  </Panel>;
}

export function TrackingNotices({ tracking }: { tracking: Tracking }) {
  const last = tracking.pauses?.find((pause) => pause.to);
  return <>
    {tracking.trialEndsOn && <Notice tone="warn"><strong>Free trial until {dateText(tracking.trialEndsOn)}.</strong> After that Inventory and Recipes switch off. Your stock records are kept.</Notice>}
    {tracking.status === "not_started" && <Notice tone="warn"><strong>Stock tracking not started.</strong> Orders do not change stock yet.</Notice>}
    {tracking.status === "paused" && <Notice tone="warn"><strong>Stock is not tracked since {dateText(tracking.pausedAt, true)}.</strong> Count every material to resume.</Notice>}
    {tracking.status === "active" && last && <Notice tone="warn">Stock was not tracked from {dateText(last.from, true)} to {dateText(last.to, true)}. Sales in that time are not in your stock reports.</Notice>}
  </>;
}

export function AccuracyPanel({ accuracy }: { accuracy: AccuracySummary }) {
  const percent = accuracy.coverage.percent;
  const low = percent != null && percent < accuracy.target;
  return <Panel title="Stock accuracy" action={accuracy.warnings.length ? <Pill tone="warn">Check before you rely on it</Pill> : <Pill tone="good">Good</Pill>}>
    <div className="space-y-4">
      <div>
        <div className="flex items-baseline justify-between gap-3 text-sm"><span className="text-slate-600">Paid items that had a recipe</span><strong className="text-lg tabular-nums">{percent == null ? "No sales yet" : `${percent}%`}</strong></div>
        <div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-100"><div className={`h-full rounded-full ${low ? "bg-amber-500" : "bg-emerald-600"}`} style={{ width: `${percent ?? 0}%` }} /></div>
        <p className="mt-1.5 text-xs text-slate-500">Aim for {accuracy.target}% or more.</p>
      </div>
      <dl className="grid grid-cols-3 gap-3 text-sm">
        {([["Good", accuracy.good], ["Needs count", accuracy.needsCount], ["Unreliable", accuracy.unreliable]] as const).map(([label, value]) =>
          <div key={label} className="rounded-[6px] bg-slate-50 p-3"><dt className="text-xs text-slate-500">{label}</dt><dd className="text-lg font-semibold tabular-nums">{value}</dd></div>)}
      </dl>
      {accuracy.warnings.map((warning) => <p key={warning} className="text-sm text-amber-800">{warning}</p>)}
      <p className="text-xs text-slate-500">These are expected amounts. Portion size, spoilage and unrecorded waste change the real shelf. Last full count: {accuracy.lastFullCount ? dateText(accuracy.lastFullCount) : "not yet"}.</p>
    </div>
  </Panel>;
}

function NeedsRecipePanel({ rows, onItems, recipesUrl }: { rows: NeedsRecipe[]; onItems: () => void; recipesUrl: string }) {
  return <Panel title="Needs recipe" action={<div className="flex gap-2"><button type="button" className={smallClass} onClick={onItems}>Review items</button><Link className={smallClass} to={recipesUrl}>Open Recipes</Link></div>}>
    <p className="mb-3 text-sm text-slate-600">Stock did not go down for these paid items. Add a complete recipe, then count the materials they use.</p>
    <div className="divide-y divide-slate-100">{rows.map((row) => <div key={row.menuItemId ?? row.item} className="flex flex-wrap items-center justify-between gap-2 py-3 text-sm">
      {row.menuItemId ? <Link className="font-medium text-slate-900 hover:text-[#0055FE]" to={`${recipesUrl}?itemId=${row.menuItemId}`}>{row.item}</Link> : <span className="font-medium text-slate-900">{row.item}</span>}
      <span className="text-slate-500">{row.sold} sold since {dateText(row.since)}{row.missingIngredients.length > 0 && ` · Not linked: ${row.missingIngredients.join(", ")}`}</span>
    </div>)}</div>
  </Panel>;
}

export function ExpiryPanel({ batches, manager, currency }: { batches: Batch[]; manager: boolean; currency?: string }) {
  const rows = batches.filter((row) => row.expiryDate && ["Expired", "Use soon", "Watch"].includes(row.status));
  const count = (status: string) => rows.filter((row) => row.status === status).length;
  return <Panel title="Expiry tracker" action={<span className="text-xs text-slate-500">{count("Expired")} expired · {count("Use soon")} to use soon · {count("Watch")} to watch</span>}>
    {!rows.length ? <Muted>Nothing expires soon.</Muted> : <div className="overflow-x-auto"><table className="inventory-table min-w-[640px]"><thead><tr>
      {["Material", "Batch", "Remaining", "Expiry date", "Status", ...(manager ? ["Value at risk"] : [])].map((title) => <th key={title}>{title}</th>)}
    </tr></thead><tbody>{rows.map((row) => <tr key={row.id}>
      <td className="font-medium">{row.material}</td><td className="text-xs font-medium">{row.batchNumber}</td><td>{quantityText(row.quantityRemaining)} {row.unit}</td><td>{dateText(row.expiryDate)}</td>
      <td><Pill tone={row.status === "Expired" ? "bad" : row.status === "Use soon" ? "warn" : undefined}>{row.status}</Pill>{row.useFirst && row.status !== "Expired" && <span className="ml-2 text-xs text-blue-700">Use this batch first</span>}</td>
      {manager && <td>{moneyText(row.valueAtRisk, currency)}</td>}
    </tr>)}</tbody></table></div>}
  </Panel>;
}

function RecentPurchases({ first }: { first: Purchase[] }) {
  const { scope } = useInventoryTools();
  const [page, setPage] = useState(0);
  const params = { limit: pageSize + 1, offset: page * pageSize };
  const query = useQuery({ queryKey: [...inventoryKey(scope), "purchases", params], queryFn: ({ signal }) => getInventory<Purchase[]>(scope, "purchases", signal, params), staleTime: 10000 });
  const rows = (query.data ?? (page ? [] : first)).slice(0, pageSize);
  return <Panel title="Recent purchases" action={<div className="flex gap-2">
    <button type="button" className={smallClass} disabled={!page} onClick={() => setPage(page - 1)}>Previous</button>
    <button type="button" className={smallClass} disabled={(query.data?.length ?? 0) <= pageSize} onClick={() => setPage(page + 1)}>Next</button></div>}>
    {!rows.length ? <Muted>{query.isPending ? "Loading purchases…" : "No purchases recorded yet."}</Muted> :
      <table className="inventory-table table-fixed" data-compact><colgroup><col className="w-[28%]" /><col className="w-[20%]" /><col className="w-[32%]" /><col className="w-[20%]" /></colgroup>
        <thead><tr>{["Purchase", "Date", "Supplier", "Status"].map((title) => <th key={title}>{title}</th>)}</tr></thead>
        <tbody>{rows.map((row) => <tr key={row.id}><td className="truncate">{row.purchaseNumber}</td>
          <td className="truncate">{new Date(row.purchaseDate).toLocaleDateString(undefined, { month: "short", day: "numeric" })}</td>
          <td className="truncate" title={row.supplier || "Not set"}>{row.supplier || "Not set"}</td><td className="truncate">{row.status === "draft" ? "Draft" : "Received"}</td></tr>)}</tbody></table>}
  </Panel>;
}

function ActionButton({ icon, label, onClick }: { icon: ReactNode; label: string; onClick: () => void }) {
  return <button type="button" onClick={onClick}>{icon}<span>{label}</span></button>;
}

export type OverviewAction = "usage" | "purchase" | "material" | "history" | "count" | "dish" | "prep" | "items";
export function OverviewTab({ data, onAction, onMaterial, recipesUrl }: {
  data: Overview; onAction: (action: OverviewAction) => void; onMaterial: (id: string) => void; recipesUrl: string;
}) {
  const { manager, currency } = useInventoryTools();
  const [offset, setOffset] = useState(0);
  const { summary, alerts, today } = data;
  const start = offset < alerts.length ? offset : 0;
  const active = data.tracking.status === "active";
  const money = (key: string) => moneyText(summary[key], currency);
  return <div className="space-y-5">
    <section className="grid grid-cols-2 gap-4 sm:grid-cols-3 xl:grid-cols-4" aria-label="Inventory summary">
      {manager && <MetricCard accent label="Inventory value" value={money("inventoryValue")} icon={CircleDollarSign} />}
      <MetricCard label="Materials" value={summary.materials} icon={Boxes} />
      <MetricCard label="Low stock" value={summary.lowStock} icon={AlertTriangle} />
      <MetricCard label="Out of stock" value={Number(summary.outOfStock) + Number(summary.negativeStock)} icon={Package} />
      <MetricCard label="Expiring soon" value={summary.expiring} icon={Clock3} />
      <MetricCard label="Expired" value={summary.expired} icon={CalendarDays} />
      {manager && <MetricCard label="Value at risk" value={money("valueAtRisk")} icon={CircleDollarSign} />}
      {manager && today && <MetricCard label="Cost of sales today" value={moneyText(today.costOfSales, currency)} icon={ChefHat} />}
    </section>
    {manager && Boolean(data.unpaidOrders?.length) && <UnpaidPanel orders={data.unpaidOrders ?? []} />}
    <section className="grid gap-5 xl:grid-cols-[minmax(0,1.2fr)_minmax(320px,.8fr)]">
      <div className="flex min-w-0 flex-col gap-5">
        <Panel title="Stock alerts" className="flex-1" action={<div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-slate-500">{alerts.length ? `${start + 1}–${Math.min(start + pageSize, alerts.length)} of ${alerts.length}` : "0 alerts"}</span>
          <button type="button" className={smallClass} disabled={!start} onClick={() => setOffset(start - pageSize)}>Previous</button>
          <button type="button" className={smallClass} disabled={start + pageSize >= alerts.length} onClick={() => setOffset(start + pageSize)}>Next</button>
        </div>}>
          <div className="divide-y divide-slate-100">{alerts.slice(start, start + pageSize).map((alert) => <AlertRow key={alert.id} alert={alert} onOpen={onMaterial} inventoryUrl={recipesUrl.replace(/recipes$/, "inventory")} />)}</div>
          {!alerts.length && <Muted>{active ? "No current stock alerts." : "Alerts begin when stock tracking starts."}</Muted>}
        </Panel>
        {manager && Boolean(data.needsRecipe?.length) && <NeedsRecipePanel rows={data.needsRecipe ?? []} onItems={() => onAction("items")} recipesUrl={recipesUrl} />}
      </div>
      <div className="min-w-0 space-y-5">
        <Panel title="Quick actions"><div className="inventory-quick-actions">
          <ActionButton icon={<Boxes size={18} />} label="Use stock" onClick={() => onAction("usage")} />
          <ActionButton icon={<Truck size={18} />} label="Add purchase" onClick={() => onAction("purchase")} />
          {manager && <ActionButton icon={<PackagePlus size={18} />} label="Add material" onClick={() => onAction("material")} />}
          <ActionButton icon={<ClipboardList size={18} />} label="View stock history" onClick={() => onAction("history")} />
          <ActionButton icon={<ClipboardCheck size={18} />} label="Count stock" onClick={() => onAction("count")} />
          {active && <ActionButton icon={<ChefHat size={18} />} label="Record a dish" onClick={() => onAction("dish")} />}
          <ActionButton icon={<CookingPot size={18} />} label="Make a prep batch" onClick={() => onAction("prep")} />
        </div></Panel>
        {data.accuracy && <AccuracyPanel accuracy={data.accuracy} />}
        <RecentPurchases first={data.recentPurchases} />
      </div>
    </section>
    <ExpiryPanel batches={data.batches} manager={manager} currency={currency} />
  </div>;
}
