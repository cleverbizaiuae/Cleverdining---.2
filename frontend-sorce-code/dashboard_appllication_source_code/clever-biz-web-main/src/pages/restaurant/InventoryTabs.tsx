import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { Archive, Download, Plus, Printer, Search, X } from "lucide-react";
import { errorText } from "./tableService";
import {
  dateText, getInventory, inventoryKey, moneyText, quantityText, wholeLabel,
  type Category, type Deduction, type Material, type MaterialDetail, type Overview, type Purchase, type Row, type Settings, type Supplier,
} from "./inventory";
import {
  areaClass, buttonClass, CategoryTabs, DialogFooter, Field, inputClass, linkClass, Modal, Muted, Notice, Panel, Pill, secondaryClass, smallClass, ToggleRow, useInventoryTools,
} from "./InventoryUi";
import { MaterialPhoto } from "./InventoryForms";

const states = { normal: ["In stock", "good"], low_stock: ["Low stock", "warn"], out_of_stock: ["Out of stock", "bad"], negative_stock: ["Negative stock", "bad"] } as const;
const accuracies = { good: "Count is up to date", needs_count: "Needs a count", unreliable: "Unreliable, check it" } as const;

export type MaterialAction = "use" | "waste" | "add" | "count" | "edit" | "archive" | "view";
function MaterialTile({ material, highlight, onAction }: { material: Material; highlight: boolean; onAction: (action: MaterialAction, material: Material) => void }) {
  const { manager, currency, busy } = useInventoryTools();
  const menu = useRef<HTMLDetailsElement>(null);
  const tile = useRef<HTMLElement>(null);
  useEffect(() => { if (highlight) tile.current?.scrollIntoView({ block: "center", behavior: "smooth" }); }, [highlight]);
  const [label, tone] = states[material.status];
  const run = (action: MaterialAction) => { if (menu.current) menu.current.open = false; onAction(action, material); };
  return <article ref={tile} className="inventory-tile min-w-0 rounded-[6px] border border-slate-200 bg-white p-4" data-highlight={highlight}>
    <div className="flex items-start gap-3"><MaterialPhoto material={material} size="h-12 w-12" />
      <div className="min-w-0 flex-1"><button type="button" className="block min-h-9 max-w-full truncate text-left text-slate-900 hover:text-blue-700" title={material.name} onClick={() => run("view")}>{material.name}</button>
        <p className="mt-0.5 text-xs text-slate-500">Minimum {quantityText(material.effectiveMinimum)} {material.unit}</p></div>
      <Pill tone={tone}>{label}</Pill></div>
    <p className="mt-4 text-2xl font-semibold tabular-nums text-slate-900">{quantityText(material.stockQuantity)} <span className="text-sm font-medium text-slate-500">{material.unit}</span></p>
    <p className="mt-1 text-xs text-slate-500">{[
      Number(material.reservedQuantity) > 0 && `${quantityText(material.reservedQuantity)} ${material.unit} in open orders`,
      material.accuracy ? accuracies[material.accuracy] : material.lastCountedAt ? `Counted ${dateText(material.lastCountedAt)}` : "Not counted yet",
    ].filter(Boolean).join(" · ")}</p>
    {manager && <p className="mt-1 text-xs text-slate-500">{material.unitCost == null ? "Cost not set" : `${unitMoney(material.unitCost, currency)} per ${material.unit === "pieces" ? "piece" : material.unit}`}
      {material.lastPurchaseDate && ` · Bought ${dateText(material.lastPurchaseDate)}`}</p>}
    <div className="mt-4 flex flex-wrap gap-2">
      <button type="button" className="inventory-tile-action" disabled={busy} onClick={() => run("use")}>Use stock</button>
      <button type="button" className="inventory-tile-action" disabled={busy} onClick={() => run("waste")}>Waste</button>
      <details ref={menu} className="inventory-more relative ml-auto" onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false; }}>
        <summary className="inventory-tile-action" aria-label={`More actions for ${material.name}`}>More</summary>
        <div className="absolute right-0 z-10 mt-1 grid min-w-40 gap-1 rounded-[6px] border border-slate-200 bg-white p-1">
          {([["add", "Add stock"], ["count", "Count stock"], ...(manager ? [["edit", "Edit material"]] : [])] as [MaterialAction, string][]).map(([action, title]) =>
            <button key={action} type="button" className="h-9 rounded px-3 text-left hover:bg-slate-50" onClick={() => run(action)}>{title}</button>)}
          {manager && <button type="button" className="h-9 rounded px-3 text-left text-red-700 hover:bg-red-50" onClick={() => run("archive")}><Archive size={14} className="mr-2 inline" />Archive</button>}
        </div>
      </details>
    </div>
  </article>;
}

/** Small unit costs, such as one gram, need more than two decimals. */
const unitMoney = (value: string, currency = "AED") =>
  new Intl.NumberFormat(undefined, { style: "currency", currency, maximumFractionDigits: 4 }).format(Number(value));

export function MaterialsTab({ data, highlight, onAdd, onCount, onAction }: {
  data: Overview; highlight: string | null; onAdd: () => void; onCount: () => void; onAction: (action: MaterialAction, material: Material) => void;
}) {
  const { manager } = useInventoryTools();
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const visible = useMemo(() => data.materials.filter((row) => (!category || row.categoryId === category) &&
    `${row.name} ${row.category}`.toLowerCase().includes(search.trim().toLowerCase())), [data.materials, category, search]);
  return <section className="space-y-4">
    <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
      <div className="min-w-0 flex-1"><h2 className="text-base font-semibold text-slate-900">Materials</h2><p className="mt-1 text-sm text-slate-500">Choose a category to review stock.</p></div>
      <label className="relative min-w-0 flex-1"><Search className="absolute left-3 top-4 h-4 w-4 text-slate-400" /><span className="sr-only">Search materials</span>
        <input type="search" className={`${inputClass} pl-9`} placeholder="Search materials" value={search} onChange={(event) => setSearch(event.target.value)} /></label>
      <button type="button" className={secondaryClass} onClick={onCount}>Count stock</button>
    </div>
    <CategoryTabs label="Material categories" value={category} onChange={setCategory} options={[{ id: "", name: "All" }, ...data.categories]} />
    {data.categories.filter((entry) => visible.some((row) => row.categoryId === entry.id)).map((entry) => <Panel key={entry.id} title={entry.name}
      action={manager && <button type="button" className={secondaryClass} onClick={onAdd}><Plus size={15} />Add</button>}>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4">{visible.filter((row) => row.categoryId === entry.id).map((row) =>
        <MaterialTile key={row.id} material={row} highlight={highlight === row.id} onAction={onAction} />)}</div>
    </Panel>)}
    {!visible.length && <Panel title="No materials found"><p className="text-sm text-slate-500">{data.materials.length ? "Try a different search." : manager ? "Add your first material to begin." : "A manager can add materials."}</p></Panel>}
  </section>;
}

export function MaterialDetailDialog({ material, onClose }: { material: Material; onClose: () => void }) {
  const { scope, manager, currency } = useInventoryTools();
  const detail = useQuery({ queryKey: [...inventoryKey(scope), "material", material.id], queryFn: ({ signal }) => getInventory<MaterialDetail>(scope, `materials/${material.id}`, signal) });
  const data = detail.data;
  return <Modal title={material.name} onClose={onClose}>
    <div className="flex flex-wrap items-baseline justify-between gap-2 rounded-[6px] bg-slate-50 p-4"><span className="text-sm text-slate-600">Current stock</span>
      <strong className="text-xl tabular-nums">{quantityText(data?.stockQuantity ?? material.stockQuantity)} {material.unit}</strong></div>
    {detail.isError && <Notice retry={() => void detail.refetch()}>{errorText(detail.error)}</Notice>}
    {detail.isPending && <Muted>Loading material…</Muted>}
    {data && <>
      <section><h3 className="mb-2 text-sm font-semibold">Batches</h3>{!data.batches.length ? <Muted>No batches recorded yet.</Muted> :
        <div className="overflow-x-auto"><table className="inventory-table min-w-[520px]" data-dense><thead><tr>{["Batch", "Received", "Remaining", "Expiry", "Status", ...(manager ? ["Unit cost"] : [])].map((title) => <th key={title}>{title}</th>)}</tr></thead>
          <tbody>{data.batches.map((batch) => <tr key={batch.id}><td>{batch.batchNumber}</td><td>{quantityText(batch.quantityReceived)} {batch.unit}</td><td>{quantityText(batch.quantityRemaining)} {batch.unit}</td>
            <td>{batch.expiryDate ? dateText(batch.expiryDate) : "No expiry"}</td><td>{batch.useFirst && Number(batch.quantityRemaining) > 0 && <span className="mr-1 text-blue-700">Use this batch first · </span>}{batch.status}</td>
            {manager && <td>{batch.unitCost == null ? "—" : unitMoney(batch.unitCost, currency)}</td>}</tr>)}</tbody></table></div>}</section>
      <section><h3 className="mb-2 text-sm font-semibold">Counts</h3>{!data.counts.length ? <Muted>Not counted yet.</Muted> :
        <div className="max-h-44 space-y-2 overflow-y-auto">{data.counts.map((count) => <div key={count.countedAt} className="flex flex-wrap justify-between gap-2 border-b border-slate-100 pb-2 text-sm">
          <span>{dateText(count.countedAt, true)}{count.actor && ` · ${count.actor}`}</span>
          <span className={`tabular-nums ${count.high ? "text-red-700" : ""}`}>Counted {quantityText(count.counted)}, expected {quantityText(count.expected)} {material.unit}</span></div>)}</div>}</section>
      <section><h3 className="mb-2 text-sm font-semibold">Recent stock history</h3><div className="max-h-56 space-y-2 overflow-y-auto">{data.movements.slice(0, 20).map((row) =>
        <div key={String(row.id)} className="flex flex-wrap justify-between gap-2 border-b border-slate-100 pb-2 text-sm"><span>{[row.reason, row.actor, row.table].filter(Boolean).join(" · ")}</span>
          <span className="tabular-nums">{quantityText(row.quantityChange as string)} {material.unit} · {dateText(row.recordedAt as string, true)}</span></div>)}</div></section>
    </>}
  </Modal>;
}

export function PurchasesTab({ onNew, onOpen, onSupplier, onHistory }: {
  onNew: () => void; onOpen: (purchase: Purchase) => void; onSupplier: (supplier?: Supplier) => void; onHistory: (supplierId: string) => void;
}) {
  const { scope, manager, currency, busy, save } = useInventoryTools();
  const purchases = useQuery({ queryKey: [...inventoryKey(scope), "purchases"], queryFn: ({ signal }) => getInventory<Purchase[]>(scope, "purchases", signal, { limit: 300 }), staleTime: 10000 });
  const suppliers = useQuery({ queryKey: [...inventoryKey(scope), "suppliers"], queryFn: ({ signal }) => getInventory<Supplier[]>(scope, "suppliers", signal), enabled: manager, staleTime: 60000 });
  return <div className="space-y-5">
    <Panel title="Purchases" action={<button type="button" className={buttonClass} onClick={onNew}><Plus size={16} />New purchase</button>}>
      {purchases.isError && <Notice retry={() => void purchases.refetch()}>{errorText(purchases.error)}</Notice>}
      {!purchases.data?.length ? !purchases.isError && <Muted>{purchases.isPending ? "Loading purchases…" : "No purchases recorded yet."}</Muted> :
        <div className="max-h-[60dvh] overflow-auto"><table className="inventory-table min-w-[640px]"><thead><tr>{["Purchase", "Date", "Supplier", "Status", "Lines", ...(manager ? ["Total"] : []), "Action"].map((title) => <th key={title}>{title}</th>)}</tr></thead>
          <tbody>{purchases.data.map((row) => <tr key={row.id}><td><button type="button" className={linkClass} onClick={() => onOpen(row)}>{row.purchaseNumber}</button></td><td>{dateText(row.purchaseDate)}</td><td>{row.supplier || "Not set"}</td>
            <td><span className="px-2.5 text-xs">{row.status === "draft" ? "Draft" : "Received"}</span></td><td>{row.lineCount}</td>
            {manager && <td>{moneyText(row.totalAmount, currency)}{row.pricesMissing && <span className="block text-xs text-amber-700">Prices missing</span>}</td>}
            <td>{row.status === "draft" ? <button type="button" className={linkClass} disabled={busy} onClick={() => void save(`purchases/${row.id}/receive`, "post", {}, "Delivery received and stock updated.")}>Receive delivery</button>
              : manager && row.pricesMissing ? <button type="button" className={linkClass} onClick={() => onOpen(row)}>Add prices</button> : "—"}</td></tr>)}</tbody></table></div>}
    </Panel>
    {manager && <Panel title="Suppliers" action={<button type="button" className={secondaryClass} onClick={() => onSupplier()}><Plus size={16} />Add supplier</button>}>
      {suppliers.isError && <Notice retry={() => void suppliers.refetch()}>{errorText(suppliers.error)}</Notice>}
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">{suppliers.data?.map((row) => <article key={row.id} className="min-w-0 rounded-[6px] border border-slate-200 p-4 [overflow-wrap:anywhere]">
        <h3 className="font-semibold">{row.name}</h3><p className="mt-1 text-sm text-slate-600">{row.contactPerson || "Contact not set"}{row.phone && ` · ${row.phone}`}</p>
        <p className="mt-2 text-xs text-slate-500">{row.email || "No email"}{row.taxNumber && ` · ${row.taxNumber}`}</p>{row.address && <p className="mt-2 text-sm text-slate-600">{row.address}</p>}
        <p className="mt-3 border-t border-slate-100 pt-3 text-xs text-slate-500">{row.purchaseCount} {row.purchaseCount === 1 ? "purchase" : "purchases"} · {moneyText(row.totalSpend, currency)} total</p>
        <div className="mt-3 flex gap-4 text-sm"><button type="button" className={linkClass} onClick={() => onHistory(row.id)}>View purchase history</button><button type="button" className={linkClass} onClick={() => onSupplier(row)}>Edit</button></div>
      </article>)}</div>
      {suppliers.data && !suppliers.data.length && <Muted>No suppliers have been added.</Muted>}
    </Panel>}
  </div>;
}

const reportNames: Record<string, string> = {
  history: "Stock history", stock: "Current stock", "low-stock": "Low stock", valuation: "Stock value", dishes: "Dish cost and margin", variance: "Variance by material", counts: "Stock counts",
  usage: "Stock use", waste: "Waste and free items", expenses: "Stock expenses", purchases: "Purchases", "supplier-purchases": "Purchases by supplier", expiry: "Expiry",
};
// Only show the filters that change the chosen report.
type Filter = "dates" | "material" | "category" | "supplier" | "staff";
const reportFilters: Record<string, Filter[]> = {
  dishes: ["dates"], purchases: ["dates", "supplier"], "supplier-purchases": ["dates", "supplier"], expiry: ["dates", "material", "category"],
  stock: ["material", "category"], "low-stock": ["material", "category"], valuation: ["material", "category"], counts: ["dates", "material", "category"], variance: ["dates", "material", "category"],
};
const movementFilters: Filter[] = ["dates", "material", "category", "supplier", "staff"];
// These reports show money that is only as good as the recipes and counts behind it.
const costReports = ["dishes", "valuation", "variance", "expenses", "stock"];
const hiddenColumns = /^(id|materialId|categoryId|supplierId|orderItem|menuItem|purchase|payment)$/;
const moneyColumns = /cost|value|amount|revenue/i;

function reportCell(key: string, value: Row[string], currency?: string) {
  if (value == null || value === "") return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "string" && /(Date|At)$/.test(key)) return dateText(value, key.endsWith("At"));
  if (moneyColumns.test(key) && Number.isFinite(Number(value))) return /^unitCost$/.test(key) ? unitMoney(String(value), currency) : moneyText(String(value), currency);
  if (/percent/i.test(key)) return `${quantityText(String(value))}%`;
  if (typeof value === "string" && /^-?\d+(\.\d+)?$/.test(value)) return quantityText(value);
  return key === "status" || key === "type" || key === "kind" ? wholeLabel(String(value)) : String(value);
}

function exportRows(rows: Row[], name: string) {
  const keys = Object.keys(rows[0] ?? {});
  const cell = (value: unknown) => {
    const text = String(value ?? "");
    // Spreadsheet applications can interpret a text value as a formula.
    return `"${/^[=+\-@\t\r]/.test(text) && !/^-?\d+(\.\d+)?$/.test(text) ? "'" : ""}${text.replace(/"/g, '""')}"`;
  };
  const contents = [keys.map((key) => cell(wholeLabel(key))), ...rows.map((row) => keys.map((key) => cell(row[key])))].map((row) => row.join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["\ufeff", contents], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `inventory-${name}.csv`;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export type ReportFilters = { type: string; fromDate: string; toDate: string; materialId: string; categoryId: string; supplierId: string; staff: string };
export const defaultFilters: ReportFilters = { type: "history", fromDate: "", toDate: "", materialId: "", categoryId: "", supplierId: "", staff: "" };

export function HistoryTab({ data, filters, setFilters, onCorrections }: {
  data: Overview; filters: ReportFilters; setFilters: (filters: ReportFilters) => void; onCorrections: () => void;
}) {
  const { scope, manager, currency } = useInventoryTools();
  const [staff, setStaff] = useState(filters.staff);
  useEffect(() => {
    const timer = window.setTimeout(() => setStaff(filters.staff.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [filters.staff]);
  const suppliers = useQuery({ queryKey: [...inventoryKey(scope), "suppliers"], queryFn: ({ signal }) => getInventory<Supplier[]>(scope, "suppliers", signal), enabled: manager, staleTime: 60000 });
  const allowed = reportFilters[filters.type] ?? movementFilters;
  const uses = (filter: Filter) => allowed.includes(filter);
  const params = Object.fromEntries(Object.entries({
    type: filters.type, fromDate: uses("dates") && filters.fromDate, toDate: uses("dates") && filters.toDate, materialId: uses("material") && filters.materialId,
    categoryId: uses("category") && filters.categoryId, supplierId: uses("supplier") && filters.supplierId, staff: uses("staff") && staff,
  }).filter((entry): entry is [string, string] => Boolean(entry[1])));
  const report = useQuery({ queryKey: [...inventoryKey(scope), "reports", params], queryFn: ({ signal }) => getInventory<Row[]>(scope, "reports", signal, params), staleTime: 10000 });
  const rows = report.data ?? [];
  const columns = Object.keys(rows[0] ?? {}).filter((key) => !hiddenColumns.test(key) && rows.some((row) => row[key] !== "" && row[key] != null));
  const set = (key: keyof ReportFilters) => (event: { target: { value: string } }) => setFilters({ ...filters, [key]: event.target.value });
  const warnings = costReports.includes(filters.type) ? data.accuracy?.warnings ?? [] : [];
  return <Panel className="inventory-report" title={reportNames[filters.type]} action={<div className="inventory-print-hidden flex flex-wrap gap-2">
    {manager && <button type="button" className={secondaryClass} onClick={onCorrections}>Refunds and cancelled items</button>}
    <button type="button" className={secondaryClass} disabled={!rows.length} onClick={() => exportRows(rows, filters.type)}><Download size={15} />Export CSV</button>
    <button type="button" className={secondaryClass} onClick={() => window.print()}><Printer size={15} />Print</button></div>}>
    <div className="inventory-print-hidden mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {manager && <Field label="Report"><select className={inputClass} value={filters.type} onChange={set("type")}>{Object.entries(reportNames).map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select></Field>}
      {uses("dates") && <Field label="From"><input type="date" className={inputClass} value={filters.fromDate} onChange={set("fromDate")} /></Field>}
      {uses("dates") && <Field label="To"><input type="date" className={inputClass} value={filters.toDate} onChange={set("toDate")} /></Field>}
      {uses("material") && <Field label="Material"><select className={inputClass} value={filters.materialId} onChange={set("materialId")}><option value="">All materials</option>{data.materials.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</select></Field>}
      {uses("category") && <Field label="Category"><select className={inputClass} value={filters.categoryId} onChange={set("categoryId")}><option value="">All categories</option>{data.categories.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</select></Field>}
      {manager && uses("supplier") && <Field label="Supplier"><select className={inputClass} value={filters.supplierId} onChange={set("supplierId")}><option value="">All suppliers</option>{suppliers.data?.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</select></Field>}
      {uses("staff") && <Field label="Staff member"><input className={inputClass} value={filters.staff} onChange={set("staff")} placeholder="Filter by name" /></Field>}
    </div>
    {warnings.length > 0 && <div className="mb-4"><Notice tone="warn"><strong>Treat these numbers with care.</strong> {warnings.join(" ")}</Notice></div>}
    {report.isError ? <Notice retry={() => void report.refetch()}>{errorText(report.error)}</Notice> : report.isPending ? <Muted>Loading report…</Muted> : !rows.length ? <Muted>No records match this report.</Muted> :
      <div className="inventory-report-scroll max-h-[65dvh] overflow-auto"><table className={`inventory-table ${columns.length > 9 ? "min-w-[1400px]" : "min-w-[700px]"}`} data-dense><thead><tr>{columns.map((key) => <th key={key}>{wholeLabel(key)}</th>)}</tr></thead>
        <tbody>{rows.map((row, index) => <tr key={String(row.id ?? index)}>{columns.map((key) => <td key={key}>{key === "order" && row[key] ? String(row[key]).slice(0, 8) : reportCell(key, row[key], currency)}</td>)}</tr>)}</tbody></table></div>}
  </Panel>;
}

/** After a refund or a cancelled paid order: did the food go back on the shelf or in the bin? */
export function CorrectionsDialog({ onClose }: { onClose: () => void }) {
  const { scope, busy, problem, save } = useInventoryTools();
  const [chosen, setChosen] = useState<Deduction | null>(null);
  const items = useQuery({ queryKey: [...inventoryKey(scope), "served-item-dispositions"], queryFn: ({ signal }) => getInventory<Deduction[]>(scope, "served-item-dispositions", signal) });
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!chosen) return;
    const values = { ...Object.fromEntries(new FormData(event.currentTarget)), source: chosen.source };
    if (await save(`served-item-dispositions/${chosen.orderItemId}`, "post", values, "Stock correction saved.")) setChosen(null);
  }
  return <Modal title="Refunds and cancelled items" busy={busy} problem={problem} onClose={onClose}>
    <p className="text-sm text-slate-600">These items were taken from stock and then refunded or cancelled. Choose what happened to the food.</p>
    {items.isError && <Notice retry={() => void items.refetch()}>{errorText(items.error)}</Notice>}
    {items.isPending && <Muted>Loading items…</Muted>}
    {items.data && !items.data.length && <Muted>No refunded or cancelled items need a decision.</Muted>}
    {!chosen && <div className="divide-y divide-slate-100">{items.data?.map((item) => <div key={item.id} className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm">
      <span><span className="block font-medium">{item.item}</span><span className="text-xs text-slate-500">Order {item.orderId.slice(0, 8)} · {dateText(item.createdAt, true)}</span></span>
      {item.correctable ? <button type="button" className={smallClass} onClick={() => setChosen(item)}>Choose</button> : <Pill>{item.disposition === "recorded_as_waste" ? "Recorded as waste" : "Returned to stock"}</Pill>}
    </div>)}</div>}
    {chosen && <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
      <p className="font-medium sm:col-span-2">{chosen.item}</p>
      <Field label="What happened to it" wide><select name="disposition" className={inputClass}><option value="recorded_as_waste">It was cooked, record it as waste</option><option value="returned">It was not used, return it to stock</option></select></Field>
      <Field label="Explanation" wide><textarea name="note" required minLength={3} maxLength={2000} className={areaClass} /></Field>
      <DialogFooter busy={busy} onCancel={() => setChosen(null)}><button className={buttonClass} disabled={busy}>Save</button></DialogFooter>
    </form>}
  </Modal>;
}

const alertLabels: Record<string, string> = {
  out_of_stock: "Out of stock", low_stock: "Low stock", expiring: "Expiring", expired: "Expired", needs_recipe: "Needs recipe", high_variance: "High variance", count_due: "Count due", unpaid_orders: "Unpaid orders",
};
export function SettingsTab({ onCategory, onItems }: { onCategory: (category?: Category) => void; onItems: () => void }) {
  const { scope } = useInventoryTools();
  const settings = useQuery({ queryKey: [...inventoryKey(scope), "settings"], queryFn: ({ signal }) => getInventory<Settings>(scope, "settings", signal) });
  if (settings.isError) return <Notice retry={() => void settings.refetch()}>{errorText(settings.error)}</Notice>;
  if (!settings.data) return <Panel title="Inventory settings"><Muted>Loading settings…</Muted></Panel>;
  return <SettingsForm settings={settings.data} onCategory={onCategory} onItems={onItems} />;
}

function SettingsForm({ settings, onCategory, onItems }: { settings: Settings; onCategory: (category?: Category) => void; onItems: () => void }) {
  const { busy, save } = useInventoryTools();
  const [draft, setDraft] = useState(settings);
  const [email, setEmail] = useState("");
  const set = <K extends keyof Settings>(key: K, value: Settings[K]) => setDraft((current) => ({ ...current, [key]: value }));
  function submit(event: FormEvent) {
    event.preventDefault();
    const { expirySoonDays, expiryWatchDays, lowStockMode, digestTime, alertTypes, alertEmails, costMethod, varianceThreshold, ownCategoryOnly, hideOutOfStock } = draft;
    void save("settings", "put", { expirySoonDays, expiryWatchDays, lowStockMode, digestTime, alertTypes, alertEmails, costMethod, varianceThreshold, ownCategoryOnly, hideOutOfStock }, "Inventory settings saved.");
  }
  const validEmail = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim());
  return <form onSubmit={submit} className="space-y-5">
    <Panel title="Stock alerts">
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Use soon window (days)" hint="Batches that expire within this many days are marked Use soon, so the kitchen uses them first."><input type="number" min="1" max="30" required className={inputClass} value={draft.expirySoonDays} onChange={(event) => set("expirySoonDays", Number(event.target.value))} /></Field>
        <Field label="Watch window (days)" hint="Batches that expire within this many days are listed as Watch so you can plan ahead. It must be longer than the Use soon window."><input type="number" min={Math.max(8, draft.expirySoonDays + 1)} max="90" required className={inputClass} value={draft.expiryWatchDays} onChange={(event) => set("expiryWatchDays", Number(event.target.value))} /></Field>
        <Field label="Low stock calculation"><select className={inputClass} value={draft.lowStockMode} onChange={(event) => set("lowStockMode", event.target.value as Settings["lowStockMode"])}><option value="minimum">Set minimum level</option><option value="average_usage">Average daily use</option></select></Field>
        <Field label="Daily digest time"><input type="time" required className={inputClass} value={draft.digestTime} onChange={(event) => set("digestTime", event.target.value)} /></Field>
        <Field label="High variance above (%)" hint="Warn when a count differs from expected stock by more than this."><input type="number" min="1" max="100" required className={inputClass} value={draft.varianceThreshold} onChange={(event) => set("varianceThreshold", Number(event.target.value))} /></Field>
      </div>
      <div className="mt-4 flex flex-wrap gap-x-5 gap-y-2">{Object.entries(alertLabels).map(([type, label]) => <label key={type} className="flex min-h-10 items-center gap-2 text-slate-700">
        <input type="checkbox" checked={draft.alertTypes.includes(type)} onChange={(event) => set("alertTypes", event.target.checked ? [...draft.alertTypes, type] : draft.alertTypes.filter((entry) => entry !== type))} />{label}</label>)}</div>
      <p className="text-xs text-slate-500">Negative stock is always shown, because it means a delivery, count or recipe is wrong.</p>
      <div className="mt-4 flex flex-wrap items-center gap-2"><input type="email" aria-label="Alert recipient email" placeholder="Alert recipient email" className={`${inputClass} max-w-sm`} value={email} onChange={(event) => setEmail(event.target.value)} />
        <button type="button" className={secondaryClass} disabled={!validEmail || draft.alertEmails.length >= 20} onClick={() => { set("alertEmails", [...new Set([...draft.alertEmails, email.trim()])]); setEmail(""); }}><Plus size={15} />Add email</button></div>
      <div className="mt-2 flex flex-wrap gap-2">{draft.alertEmails.map((entry) => <span key={entry} className="inline-flex items-center gap-2 rounded-full bg-slate-100 px-3 py-1.5 text-xs">{entry}
        <button type="button" aria-label={`Remove ${entry}`} onClick={() => set("alertEmails", draft.alertEmails.filter((address) => address !== entry))}><X size={13} /></button></span>)}</div>
      <p className="mt-3 text-xs text-slate-500">{draft.emailStatus === "connected"
        ? `Alerts show in the app all day. These addresses also get one summary email a day at ${draft.digestTime}, when there is something to report.${draft.digestSentOn ? ` Last checked ${dateText(draft.digestSentOn)}.` : ""}`
        : "Alerts show in the app. Email is not connected yet, so no emails are sent."}</p>
    </Panel>
    <Panel title="Costs and access">
      <div className="mb-4 max-w-md"><Field label="Material cost" hint="Used for recipe cost, margins and stock value."><select className={inputClass} value={draft.costMethod} onChange={(event) => set("costMethod", event.target.value as Settings["costMethod"])}><option value="average">Average of the stock on hand</option><option value="last">Last purchase price</option></select></Field></div>
      <div className="divide-y divide-slate-100">
        <ToggleRow label="Kitchen and bar staff see only their own materials" hint="Chefs see kitchen materials and bartenders see bar materials." checked={draft.ownCategoryOnly} onChange={(value) => set("ownCategoryOnly", value)} />
        <ToggleRow label="Mark dishes as sold out when a material runs out" hint="They come back when the material is restocked." checked={draft.hideOutOfStock} onChange={(value) => set("hideOutOfStock", value)} />
      </div>
    </Panel>
    <Panel title="Categories" action={<button type="button" className={secondaryClass} onClick={() => onCategory()}><Plus size={15} />Add category</button>}>
      <div className="flex flex-wrap gap-2">{settings.categories.map((entry) => <button key={entry.id} type="button" className="h-9 rounded-[6px] border border-slate-200 px-3 hover:bg-slate-50" onClick={() => onCategory(entry)}>{entry.name} · Rename</button>)}</div>
      {!settings.categories.length && <Muted>Add a category before adding materials.</Muted>}
    </Panel>
    <Panel title="Menu items without a recipe" action={<button type="button" className={secondaryClass} onClick={onItems}>Review items</button>}><p className="text-sm text-slate-600">Choose which items are not tracked, such as bottled water.</p></Panel>
    <div className="flex justify-end"><button className={buttonClass} disabled={busy}>Save settings</button></div>
  </form>;
}
