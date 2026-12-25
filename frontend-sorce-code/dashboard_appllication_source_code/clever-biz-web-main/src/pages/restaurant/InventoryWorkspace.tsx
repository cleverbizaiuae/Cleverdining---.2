import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Box, ChevronLeft, ChevronRight, CircleAlert, Plus } from "lucide-react";
import { MANAGER_DASHBOARD_PATHS } from "@/lib/auth";
import { errorText } from "./tableService";
import {
  dateText, getInventory, inventoryKey, inventoryPath, moneyText, quantityText, saveInventory, useInventoryFeature, useInventoryScope,
  type Alert, type Batch, type Category, type Deduction, type Material, type MaterialDetail, type Overview,
  type Portal, type Purchase, type Row, type Scope, type Settings, type StockDeduction, type Supplier,
} from "./inventory";
import { BatchTable, InventoryDialog, MaterialForm, PurchaseForm, SettingsForm, StockForm, SupplierForm, inventoryField, inventoryPrimary } from "./InventoryForms";
import "./inventory.css";

const managerTabs = ["Overview", "Materials", "Use stock", "Purchases", "Expiry", "Suppliers", "Reports", "Stock history", "Alerts", "Settings"] as const;
type Tab = typeof managerTabs[number];
const chefTabs: Tab[] = ["Overview", "Materials", "Use stock", "Purchases", "Expiry", "Stock history", "Alerts"];
const reportTypes = ["stock", "low-stock", "valuation", "history", "purchases", "supplier-purchases", "usage", "waste", "expenses", "expiry"];
type Dialog =
  | { type: "material" | "usage" | "add-stock" | "count" | "detail" | "archive"; material?: Material; waste?: boolean }
  | { type: "category"; category?: Category } | { type: "purchase" | "supplier" | "dispositions" | "deductions" };

const rowLabel = (value: string) => value.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[_-]+/g, " ").replace(/^./, (letter) => letter.toUpperCase());
const recentCount = 5;
const emptyList: never[] = [];

function useInventoryQuery<T>(scope: Scope, path: string, enabled: boolean, params?: Record<string, string | number>, interval?: number) {
  return useQuery({
    queryKey: [...inventoryKey(scope), path, params],
    queryFn: ({ signal }) => getInventory<T>(scope, path, signal, params),
    enabled, retry: false, staleTime: path === "suppliers" ? 60000 : 10000, refetchInterval: interval,
  });
}

function Notice({ children, retry }: { children: ReactNode; retry?: () => void }) {
  return <div className="inventory-error" role="alert"><CircleAlert size={18} /><span>{children}</span>
    {retry && <button type="button" className="inventory-button" onClick={retry}>Try again</button>}
  </div>;
}

function Pager({ page, previous, next, nextDisabled }: { page: number; previous: () => void; next: () => void; nextDisabled: boolean }) {
  return <div className="inventory-actions inventory-pager">
    <button className="inventory-button" type="button" onClick={previous} disabled={page === 0}><ChevronLeft size={16} /> Previous</button>
    <button className="inventory-button" type="button" onClick={next} disabled={nextDisabled}>Next <ChevronRight size={16} /></button>
  </div>;
}

function InventoryAlerts({ alerts, onOpen }: { alerts: Alert[]; onOpen?: (id: string) => void }) {
  if (!alerts.length) return <p className="inventory-empty">No current stock alerts.</p>;
  return <div className="inventory-alert-list">{alerts.map((alert) => <article key={alert.id} className="inventory-alert-row">
    <div><p className="inventory-alert-title" data-state={alert.type}>{alert.title}</p>
      {onOpen ? <button type="button" className="inventory-text-link" onClick={() => onOpen(alert.materialId)}>{alert.message}</button> : <strong>{alert.message}</strong>}
      <p className="inventory-muted">{alert.suggestion}</p>
    </div>
    <div>{alert.currentQuantity != null && <p>{quantityText(alert.currentQuantity)} / {quantityText(alert.minimumQuantity)} {alert.unit}</p>}
      {alert.batchNumber && <p>{alert.batchNumber}</p>}
      <p className="inventory-muted">Since: {alert.since ? dateText(alert.since, true) : "unknown"}</p>
    </div>
  </article>)}</div>;
}

function PurchasesTable({ items, manager, currency, receive, busy }: {
  items: Purchase[]; manager: boolean; currency?: string; receive?: (id: string) => void; busy: boolean;
}) {
  if (!items.length) return <p className="inventory-empty">No purchases recorded yet.</p>;
  return <div className="inventory-table-wrap"><table><thead><tr>
    {["Purchase", "Date", "Supplier", "Status", "Lines", ...(manager ? ["Total"] : []), ...(receive ? ["Action"] : [])].map((heading) => <th key={heading}>{heading}</th>)}
  </tr></thead><tbody>{items.map((item) => <tr key={item.id}>
    <td>{item.purchaseNumber}</td><td>{dateText(item.purchaseDate)}</td><td>{item.supplier || "—"}</td>
    <td>{rowLabel(item.status)}{item.pricesMissing && <small>Prices missing</small>}</td><td>{item.lineCount}</td>
    {manager && <td>{moneyText(item.totalAmount, currency)}</td>}
    {receive && <td>{item.status === "draft" && <button type="button" className="inventory-button" disabled={busy} onClick={() => receive(item.id)}>Receive delivery</button>}</td>}
  </tr>)}</tbody></table></div>;
}

function reportValue(key: string, value: Row[string]) {
  if (value == null || value === "") return "—";
  if (/Date$|At$/.test(key) && typeof value === "string") return dateText(value, key.endsWith("At"));
  return typeof value === "boolean" ? (value ? "Yes" : "No") : String(value);
}

function exportRows(rows: Row[], kind: string) {
  const keys = Object.keys(rows[0] || {});
  const cell = (value: unknown) => {
    const text = String(value ?? "");
    // Spreadsheet applications can interpret a text value as a formula.
    return '"' + (/^[=+\-@\t\r]/.test(text) && !/^-?\d+(\.\d+)?$/.test(text) ? "'" : "") + text.replace(/"/g, '""') + '"';
  };
  const contents = [keys.map((key) => cell(rowLabel(key))).join(","), ...rows.map((row) => keys.map((key) => cell(row[key])).join(","))].join("\r\n");
  const url = URL.createObjectURL(new Blob(["\ufeff", contents], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `inventory-${kind}.csv`;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function ReportTable({ items }: { items: Row[] }) {
  if (!items.length) return <p className="inventory-empty">No records match this report.</p>;
  const keys = Object.keys(items[0]);
  return <div className="inventory-table-wrap inventory-report-table"><table><thead><tr>{keys.map((key) => <th key={key}>{rowLabel(key)}</th>)}</tr></thead>
    <tbody>{items.map((entry, index) => <tr key={index}>{keys.map((key) => <td key={key}>{reportValue(key, entry[key])}</td>)}</tr>)}</tbody>
  </table></div>;
}

const summaryLabels: Record<string, string> = {
  inventoryValue: "Inventory value", materials: "Materials", lowStock: "Low stock", outOfStock: "Out of stock",
  expiring: "Expiring in 7 days", expired: "Expired", valueAtRisk: "Value at risk",
};
const defaultReport = { type: "stock", fromDate: "", toDate: "", materialId: "", categoryId: "", supplierId: "", staff: "" };

export default function InventoryWorkspace({ portal }: { portal: Portal }) {
  const { scope, manager } = useInventoryScope(portal);
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useState<Tab>("Overview");
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [formRevision, setFormRevision] = useState(0);
  const [busy, setBusy] = useState(false);
  const actionLock = useRef(false);
  const [error, setError] = useState("");
  const [feedback, setFeedback] = useState("");
  const [search, setSearch] = useState("");
  const [categoryId, setCategory] = useState("");
  const [alertPage, setAlertPage] = useState(0);
  const [recentPage, setRecentPage] = useState(0);
  const [report, setReport] = useState(defaultReport);
  const [staff, setStaff] = useState("");
  const [adjustment, setAdjustment] = useState<Deduction | null>(null);
  const feature = useInventoryFeature(scope, true);
  const available = Boolean(feature.data?.entitled && feature.data.enabled);
  const overview = useInventoryQuery<Overview>(scope, "overview", available, undefined, 20000);
  const showSuppliers = manager && available && (tab === "Suppliers" || tab === "Reports" || dialog?.type === "purchase" || dialog?.type === "material");
  const suppliers = useInventoryQuery<Supplier[]>(scope, "suppliers", showSuppliers);
  const purchases = useInventoryQuery<Purchase[]>(scope, "purchases", available && (tab === "Purchases" || (tab === "Overview" && recentPage > 0)), tab === "Purchases" ?
    { limit: 300 } : { limit: recentCount + 1, offset: recentPage * recentCount });
  const expiry = useInventoryQuery<Batch[]>(scope, "expiry", available && tab === "Expiry");
  const alerts = useInventoryQuery<Alert[]>(scope, "alerts", available && tab === "Alerts");
  const settings = useInventoryQuery<Settings>(scope, "settings", manager && Boolean(feature.data?.entitled) && (tab === "Settings" || !available || dialog?.type === "supplier"));
  const showReport = available && (tab === "Reports" || tab === "Stock history");
  const reportOptions = Object.fromEntries(Object.entries({ ...report, staff, type: tab === "Stock history" ? "history" : report.type }).filter(([, value]) => value));
  const reportResult = useInventoryQuery<Row[]>(scope, "reports", showReport, reportOptions);
  const detailPath = dialog?.type === "detail" && dialog.material?.id ? `materials/${dialog.material.id}` : "";
  const detail = useInventoryQuery<MaterialDetail>(scope, detailPath, available && Boolean(detailPath));
  const dispositions = useInventoryQuery<Deduction[]>(scope, "served-item-dispositions", available && manager && dialog?.type === "dispositions");
  const deductions = useInventoryQuery<StockDeduction[]>(scope, "recipe-deductions", available && manager && dialog?.type === "deductions");
  const data = overview.data;
  const materials = data?.materials ?? emptyList;
  const categories = data?.categories ?? settings.data?.categories ?? emptyList;
  const tabs = manager ? managerTabs : chefTabs;
  const highlighted = params.get("materialId");
  const hasHighlighted = materials.some(({ id }) => id === highlighted);
  const currency = data?.currency ?? settings.data?.currency;
  const dashboardLink = manager ? MANAGER_DASHBOARD_PATHS[portal] : `/${portal}/chefadmindashboard/orders`;
  const filtered = useMemo(() => materials.filter((material) => (!categoryId || categoryId === material.categoryId) &&
    `${material.name} ${material.category}`.toLowerCase().includes(search.trim().toLowerCase())), [materials, categoryId, search]);

  useEffect(() => {
    const timer = window.setTimeout(() => setStaff(report.staff), 250);
    return () => window.clearTimeout(timer);
  }, [report.staff]);

  useEffect(() => {
    if (!highlighted || !hasHighlighted) return;
    setTab("Materials");
    setCategory("");
    setSearch("");
    const timer = window.setTimeout(() => document.getElementById(`inventory-material-${highlighted}`)?.scrollIntoView({ block: "center" }), 80);
    return () => window.clearTimeout(timer);
  }, [highlighted, hasHighlighted]);

  function select(next: Tab) {
    setTab(next);
    setError("");
    if (highlighted) setParams({}, { replace: true });
  }

  function open(next: Dialog) {
    setError("");
    setDialog(next);
    setAdjustment(null);
  }

  async function mutate(path: string, method: "post" | "put" | "patch", values: unknown, message: string, repeat = false) {
    if (actionLock.current) return;
    actionLock.current = true;
    setBusy(true);
    setError("");
    setFeedback("");
    try {
      const result = await saveInventory<{ alert?: string }>(scope, path, method, values);
      setFeedback(result?.alert || message);
      void client.invalidateQueries({ queryKey: inventoryKey(scope) });
      if (repeat) setFormRevision((current) => current + 1);
      else setDialog(null);
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      actionLock.current = false;
      setBusy(false);
    }
  }

  function showMaterial(id: string) { setParams({ materialId: id }, { replace: true }); }
  const recent = recentPage === 0 ? data?.recentPurchases ?? [] : (purchases.data ?? []).slice(0, recentCount);
  const allAlerts = data?.alerts ?? emptyList;
  const selectedAlerts = allAlerts.slice(alertPage * recentCount, (alertPage + 1) * recentCount);

  return <main className="inventory-workspace">
    <header className="inventory-header">
      <div><Link to={dashboardLink} className="inventory-back"><ArrowLeft size={16} />{manager ? "Dashboard" : "Orders"}</Link>
        <h1>Inventory</h1>{data && <p className="inventory-muted">{data.restaurant}</p>}</div>
      {feature.data?.entitled && feature.data.recipesEnabled && <Link className="inventory-button" to={inventoryPath(portal, manager).replace(/inventory$/, "recipes")}>Recipes</Link>}
    </header>
    {feature.isPending && <p role="status">Loading inventory…</p>}
    {feature.isError && <Notice retry={() => void feature.refetch()}>{errorText(feature.error)}</Notice>}
    {feature.data && !feature.data.entitled && <Notice>Inventory is available on the Pro and Enterprise plans.</Notice>}
    {feature.data?.entitled && !available && <p className="inventory-panel">Inventory is disabled for this restaurant.</p>}
    {error && !dialog && <Notice>{error}</Notice>}
    {feedback && <p className="inventory-feedback" role="status">{feedback}</p>}
    {available && <>
      <nav className="inventory-main-tabs" aria-label="Inventory tabs">
        {tabs.map((entry) => <button type="button" key={entry} aria-current={tab === entry ? "page" : undefined}
          onClick={() => select(entry)}>{entry}</button>)}
      </nav>
      {overview.isPending && <div className="inventory-metrics" role="status" aria-label="Loading inventory">
        {[0, 1, 2, 3].map((entry) => <div className="inventory-skeleton" key={entry} />)}
      </div>}
      {overview.isError && !data && <Notice retry={() => void overview.refetch()}>Inventory could not be loaded.</Notice>}
    </>}
    {available && data && <>
      {tab === "Overview" && <>
        <div className="inventory-metrics">{Object.keys(summaryLabels).filter((key) => data.summary[key] != null).map((key) => <div className="inventory-panel inventory-metric" key={key}>
          <p>{summaryLabels[key]}</p><strong>{key === "valueAtRisk" || key === "inventoryValue" ? moneyText(data.summary[key], currency) : data.summary[key]}</strong>
        </div>)}</div>
        <section className="inventory-panel"><h2>Quick actions</h2><div className="inventory-actions">
          <button type="button" className={inventoryPrimary} onClick={() => open({ type: "usage" })}>Use stock</button>
          <button type="button" className="inventory-button" onClick={() => open({ type: "purchase" })}>Add purchase</button>
          <button type="button" className="inventory-button" onClick={() => manager ? open({ type: "material" }) : select("Materials")}>Add material</button>
          <button type="button" className="inventory-button" onClick={() => select("Stock history")}>View stock history</button>
        </div></section>
        <section className="inventory-panel"><div className="inventory-section-header"><h2>Stock alerts</h2><button type="button" className="inventory-text-link" onClick={() => select("Alerts")}>View all alerts</button></div>
          <InventoryAlerts alerts={selectedAlerts} onOpen={showMaterial} />
          {allAlerts.length > recentCount && <Pager page={alertPage} previous={() => setAlertPage(alertPage - 1)} next={() => setAlertPage(alertPage + 1)}
            nextDisabled={(alertPage + 1) * recentCount >= allAlerts.length} />}
        </section>
        <section className="inventory-panel"><h2>Recent purchases</h2>
          {recentPage > 0 && purchases.isPending ? <p role="status">Loading purchases…</p> : <PurchasesTable items={recent} manager={manager} currency={currency} busy={busy} />}
          {recent.length >= recentCount || recentPage > 0 ? <Pager page={recentPage} previous={() => setRecentPage(recentPage - 1)} next={() => setRecentPage(recentPage + 1)}
            nextDisabled={recentPage > 0 && (purchases.data?.length ?? 0) <= recentCount} /> : null}
        </section>
        {manager && Boolean(data.needsRecipe?.length) && <section className="inventory-panel"><h2>Needs recipe</h2>
          <ul className="inventory-simple-list">{data.needsRecipe?.map((item) => <li key={item.id}>{item.item}<span>Order {item.orderId} · {dateText(item.createdAt)}{item.details?.missingIngredients?.length ? " · " + item.details.missingIngredients.join(", ") : ""}</span></li>)}</ul></section>}
      </>}
      {tab === "Materials" && <section className="inventory-panel">
        <div className="inventory-section-header"><h2>Materials</h2>{manager && <button type="button" className={inventoryPrimary} onClick={() => open({ type: "material" })}><Plus size={17} />Add material</button>}</div>
        <label className="inventory-search">Search materials<input type="search" value={search} onChange={(event) => setSearch(event.target.value)} className={inventoryField} /></label>
        <div className="inventory-actions" aria-label="Material categories">{[{ id: "", name: "All" }, ...categories].map((entry) =>
          <button key={entry.id} type="button" className="inventory-button" aria-pressed={categoryId === entry.id} onClick={() => setCategory(entry.id)}>{entry.name}</button>)}</div>
        {!filtered.length && <p className="inventory-empty">No materials found.</p>}
        {categories.filter((entry) => filtered.some((item) => item.categoryId === entry.id)).map((entry) => <div key={entry.id} className="inventory-category">
          <h3>{entry.name}</h3><div className="inventory-material-grid">{filtered.filter((item) => item.categoryId === entry.id).map((item) =>
            <article key={item.id} id={`inventory-material-${item.id}`} className="inventory-material" data-highlight={item.id === highlighted}>
              <div className="inventory-material-heading">
                {item.image ? <img className="inventory-thumb" src={item.image} alt="" loading="lazy" /> : <span className="inventory-thumb"><Box size={21} /></span>}
                <div><button type="button" className="inventory-text-link" onClick={() => open({ type: "detail", material: item })}>{item.name}</button>
                  <p className="inventory-muted">Minimum {quantityText(item.effectiveMinimum)} {item.unit}</p></div></div>
              <p className="inventory-stock"><strong>{quantityText(item.stockQuantity)} {item.unit}</strong>
                <span className="inventory-badge" data-state={item.status}>{item.status === "normal" ? "In stock" : rowLabel(item.status)}</span></p>
              <div className="inventory-actions">
                <button type="button" className="inventory-button" onClick={() => open({ type: "usage", material: item })}>Use stock</button>
                <button type="button" className="inventory-button" onClick={() => open({ type: "usage", material: item, waste: true })}>Waste</button>
                <details className="inventory-more"><summary>More</summary><div>
                  <button type="button" onClick={() => open({ type: "add-stock", material: item })}>Add stock</button>
                  <button type="button" onClick={() => open({ type: "count", material: item })}>Count stock</button>
                  {manager && <><button type="button" onClick={() => open({ type: "material", material: item })}>Edit material</button>
                    <button type="button" onClick={() => open({ type: "archive", material: item })}>Archive</button></>}
                </div></details>
              </div>
            </article>)}</div></div>)}
      </section>}
      {tab === "Use stock" && <section className="inventory-panel inventory-form-panel"><h2>Use stock</h2>
        <StockForm mode="usage" key={formRevision} materials={materials} categories={categories} manager={manager} busy={busy}
          save={(values) => void mutate("usage", "post", values, "Stock use saved.", true)} /></section>}
      {tab === "Purchases" && <section className="inventory-panel">
        <div className="inventory-section-header"><h2>Purchases</h2><button type="button" className={inventoryPrimary} onClick={() => open({ type: "purchase" })}>New purchase</button></div>
        {purchases.isError ? <Notice retry={() => void purchases.refetch()}>{errorText(purchases.error)}</Notice> :
          purchases.isPending ? <p role="status">Loading purchases…</p> : <PurchasesTable items={purchases.data ?? []} manager={manager} currency={currency}
            busy={busy} receive={(id) => void mutate(`purchases/${id}/receive`, "post", {}, "Delivery received.")} />}
      </section>}
      {tab === "Expiry" && <section className="inventory-panel"><h2>Expiry</h2>
        {expiry.isError ? <Notice retry={() => void expiry.refetch()}>{errorText(expiry.error)}</Notice> : expiry.isPending ? <p role="status">Loading batches…</p> : <>
          <div className="inventory-metrics">
            {["Expired", "Use soon", "Watch"].map((state) => <div className="inventory-panel inventory-metric" key={state}>
              <p>{{ Expired: "Expired batches", "Use soon": "Expiring soon", Watch: "Within 30 days" }[state]}</p>
              <strong>{expiry.data?.filter((item) => item.status === state).length ?? 0}</strong></div>)}
            {manager && <div className="inventory-panel inventory-metric"><p>Value at risk</p>
              <strong>{moneyText(expiry.data?.reduce((sum, item) => sum + Number(item.valueAtRisk ?? 0), 0), currency)}</strong></div>}
          </div><BatchTable batches={expiry.data ?? []} manager={manager} currency={currency} />
        </>}
      </section>}
      {tab === "Suppliers" && manager && <section className="inventory-panel">
        <div className="inventory-section-header"><h2>Suppliers</h2><button type="button" className={inventoryPrimary} onClick={() => open({ type: "supplier" })}>Add supplier</button></div>
        {suppliers.isError ? <Notice retry={() => void suppliers.refetch()}>{errorText(suppliers.error)}</Notice> : suppliers.isPending ? <p role="status">Loading suppliers…</p> :
          !suppliers.data?.length ? <p className="inventory-empty">No suppliers have been added.</p> : <div className="inventory-material-grid">{suppliers.data.map((supplier) =>
            <article className="inventory-material" key={supplier.id}><h3>{supplier.name}</h3>
              {[supplier.contactPerson, supplier.phone, supplier.email, supplier.taxNumber, supplier.address].filter(Boolean).map((line, index) => <p key={index}>{line}</p>)}
              <p>{supplier.purchaseCount} purchases · {moneyText(supplier.totalSpend, currency)}</p>
              <button type="button" className="inventory-text-link" onClick={() => { setReport({ ...defaultReport, type: "supplier-purchases", supplierId: supplier.id }); select("Reports"); }}>View purchase history</button>
            </article>)}</div>}
      </section>}
      {(tab === "Reports" || tab === "Stock history") && <section className="inventory-panel inventory-report">
        <div className="inventory-section-header"><h2>{tab}</h2>{tab === "Reports" && <div className="inventory-actions inventory-print-hidden">
          <button type="button" className="inventory-button" disabled={!reportResult.data?.length} onClick={() => exportRows(reportResult.data ?? [], report.type)}>Export CSV</button>
          <button type="button" className="inventory-button" onClick={() => window.print()}>Print</button></div>}</div>
        {tab === "Reports" && <div className="inventory-fields inventory-print-hidden">
          <label>Report<select className={inventoryField} value={report.type} onChange={(event) => setReport({ ...report, type: event.target.value })}>
            {reportTypes.map((kind) => <option key={kind} value={kind}>{rowLabel(kind)}</option>)}</select></label>
          {(["fromDate", "toDate", "staff"] as const).map((key) => <label key={key}>{{ fromDate: "From", toDate: "To", staff: "Staff member" }[key]}
            <input type={key === "staff" ? "search" : "date"} className={inventoryField} value={report[key]} onChange={(event) => setReport({ ...report, [key]: event.target.value })} /></label>)}
          {([{ key: "materialId", name: "Material", records: materials }, { key: "categoryId", name: "Category", records: categories },
            { key: "supplierId", name: "Supplier", records: suppliers.data ?? [] }] as const).map(({ key, name, records }) =>
            <label key={key}>{name}<select className={inventoryField} value={report[key]} onChange={(event) => setReport({ ...report, [key]: event.target.value })}>
              <option value="">All</option>{records.map((record) => <option key={record.id} value={record.id}>{record.name}</option>)}</select></label>)}
        </div>}
        {reportResult.isError ? <Notice retry={() => void reportResult.refetch()}>{errorText(reportResult.error)}</Notice> :
          reportResult.isPending ? <p role="status">Loading report…</p> : <ReportTable items={reportResult.data ?? []} />}
        {manager && tab === "Stock history" && <div className="inventory-actions">
          <button type="button" className="inventory-button" onClick={() => open({ type: "deductions" })}>Recipe deductions</button>
          <button type="button" className="inventory-button" onClick={() => open({ type: "dispositions" })}>Served item dispositions</button>
        </div>}
      </section>}
      {tab === "Alerts" && <section className="inventory-panel"><h2>Alerts</h2>
        {alerts.isError ? <Notice retry={() => void alerts.refetch()}>{errorText(alerts.error)}</Notice> : alerts.isPending ?
          <p role="status">Loading alerts…</p> : <InventoryAlerts alerts={alerts.data ?? []} onOpen={showMaterial} />}</section>}
    </>}
    {manager && feature.data?.entitled && (tab === "Settings" || !available) && (settings.isError ?
      <Notice retry={() => void settings.refetch()}>{errorText(settings.error)}</Notice> : settings.isPending ? <p role="status">Loading settings…</p> :
        settings.data && <SettingsForm settings={settings.data} busy={busy}
          save={(values) => void mutate("settings", "put", values, "Inventory settings saved.")} editCategory={(category) => open({ type: "category", category })} />)}
    {dialog && <InventoryDialog close={() => { if (!busy) { setDialog(null); setError(""); } }}
      title={{ material: dialog.type === "material" && dialog.material ? "Edit material" : "Add material", usage: "Record stock use or waste", "add-stock": "Add stock",
        count: "Count stock", detail: dialog.type === "detail" ? dialog.material?.name || "Material details" : "Material details",
        archive: "Archive material?", purchase: "New purchase or delivery", supplier: "Add supplier", category: "Inventory category", dispositions: "Served item dispositions", deductions: "Recipe deductions" }[dialog.type]}>
      {error && <Notice>{error}</Notice>}
      {feedback && <p role="status" className="inventory-feedback">{feedback}</p>}
      {(dialog.type === "usage" || dialog.type === "add-stock" || dialog.type === "count") &&
        <StockForm key={formRevision} mode={dialog.type} material={dialog.material} materials={materials} categories={categories} manager={manager}
          busy={busy} repeat={dialog.type === "usage"} waste={dialog.waste}
          save={(values, repeat) => void mutate(dialog.type === "usage" ? "usage" : `materials/${dialog.material?.id}/${dialog.type}`, "post", values,
            dialog.type === "usage" ? "Stock use saved." : dialog.type === "count" ? "Stock count saved." : "Stock added.", repeat)} />}
      {dialog.type === "material" && <MaterialForm material={dialog.material} categories={categories} suppliers={suppliers.data ?? []} busy={busy}
        save={(values) => void mutate(dialog.material ? `materials/${dialog.material.id}` : "materials", dialog.material ? "patch" : "post", values, "Material saved.")} />}
      {dialog.type === "purchase" && <PurchaseForm materials={materials} suppliers={suppliers.data ?? []} manager={manager} currency={currency} busy={busy}
        save={(values) => void mutate("purchases", "post", values, values.status === "draft" ? "Draft saved." : "Purchase received.")} />}
      {dialog.type === "supplier" && <SupplierForm busy={busy} taxLabel={settings.data?.taxLabel ?? "Tax registration number"}
        save={(values) => void mutate("suppliers", "post", values, "Supplier added.")} />}
      {dialog.type === "category" && <form className="inventory-form" onSubmit={(event) => {
        event.preventDefault(); const name = new FormData(event.currentTarget).get("name");
        void mutate(dialog.category ? `categories/${dialog.category.id}` : "categories", dialog.category ? "patch" : "post", { name }, "Category saved.");
      }}><label>Category name<input className={inventoryField} name="name" defaultValue={dialog.category?.name} maxLength={80} required /></label>
        <button className={inventoryPrimary} disabled={busy}>Save category</button></form>}
      {dialog.type === "archive" && <><p>{dialog.material?.name} will be removed from active inventory. Its stock history will be kept.</p>
        <button className={inventoryPrimary} type="button" disabled={busy} onClick={() => void mutate(`materials/${dialog.material?.id}/archive`, "post", {}, "Material archived.")}>Archive material</button></>}
      {dialog.type === "detail" && (detail.isError ? <Notice retry={() => void detail.refetch()}>{errorText(detail.error)}</Notice> :
        detail.isPending ? <p role="status">Loading material…</p> : detail.data && <>
          <p><strong>{quantityText(detail.data.stockQuantity)} {detail.data.unit}</strong> in stock</p>
          <h3>Batches</h3><BatchTable batches={detail.data.batches} manager={manager} currency={currency} />
          <h3>Recent movements</h3><ReportTable items={detail.data.movements.slice(0, 20)} />
        </>)}
      {dialog.type === "deductions" && (deductions.isError ? <Notice retry={() => void deductions.refetch()}>{errorText(deductions.error)}</Notice> :
        deductions.isPending ? <p role="status">Loading recipe deductions…</p> : !deductions.data?.length ?
          <p className="inventory-empty">No recipe deductions have been recorded.</p> : deductions.data.map((row) =>
            <article key={row.source + row.orderId} className="inventory-panel">
              <h3>{row.tableName || (row.tableNumber ? "Table " + row.tableNumber : "Order " + row.orderId)}</h3>
              <p className="inventory-muted">{row.source === "qr" ? "QR" : "Table Service"} · {dateText(row.createdAt, true)}</p>
              <p>{row.deductedItems} deducted · {row.unresolvedItems} unresolved{row.exceeded && " · Stock exceeded"}</p>
              <ul className="inventory-simple-list">
                {row.items.map((entry) => <li key={entry.id}>{entry.item}<span>
                  {entry.status === "needs_recipe" ? "Needs recipe" : entry.details?.exceeded ? "Deducted with a shortage" : "Deducted"}
                  {entry.details?.missingIngredients?.length ? " · " + entry.details.missingIngredients.join(", ") : ""}
                </span></li>)}
              </ul>
            </article>))}
      {dialog.type === "dispositions" && (dispositions.isError ? <Notice retry={() => void dispositions.refetch()}>{errorText(dispositions.error)}</Notice> :
        dispositions.isPending ? <p role="status">Loading dispositions…</p> : <>
          {!dispositions.data?.length && <p className="inventory-empty">No served items need a stock correction.</p>}
          {dispositions.data?.map((item) => <div className="inventory-actions" key={item.id}>{item.item} · Order {item.orderId}
            {item.correctable ? <button type="button" className="inventory-button" onClick={() => setAdjustment(item)}>Record disposition</button> : item.disposition === "recorded_as_waste" ? "Recorded as waste" : "Returned to stock"}</div>)}
          {adjustment && <form className="inventory-form" onSubmit={(event) => {
            event.preventDefault(); const input = Object.fromEntries(new FormData(event.currentTarget));
            void mutate(`served-item-dispositions/${adjustment.orderItemId}`, "post", { ...input, source: adjustment.source }, "Stock disposition saved.");
          }}>
            <label>Disposition<select name="disposition" className={inventoryField}><option value="returned">Return to stock</option><option value="recorded_as_waste">Record as waste</option></select></label>
            <label>Explanation<textarea name="note" minLength={3} maxLength={2000} required className={inventoryField} /></label>
            <button className={inventoryPrimary} disabled={busy}>Save disposition</button></form>}
        </>)}
    </InventoryDialog>}
  </main>;
}
