import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Plus, Truck } from "lucide-react";
import { MANAGER_DASHBOARD_PATHS } from "@/lib/auth";
import { errorText } from "./tableService";
import {
  getInventory, inventoryKey, inventoryPath, saveInventory, useInventoryFeature, useInventoryScope,
  type Category, type Material, type Overview, type Portal, type Purchase, type Settings, type Supplier,
} from "./inventory";
import { buttonClass, InventoryContext, Modal, Notice, Panel, secondaryClass, Workspace, type InventoryTools } from "./InventoryUi";
import {
  AddStockDialog, CategoryDialog, CountDialog, CountSheet, DishDialog, MaterialDialog, PrepDialog, PurchaseDetailDialog, PurchaseDialog, SupplierDialog, UsageDialog,
} from "./InventoryForms";
import { OverviewTab, SetupPanel, TrackingNotices, UntrackedDialog, type OverviewAction } from "./InventoryOverview";
import {
  CorrectionsDialog, defaultFilters, HistoryTab, MaterialDetailDialog, MaterialsTab, PurchasesTab, SettingsTab, type MaterialAction,
} from "./InventoryTabs";

const tabs = ["Overview", "Materials", "Purchases", "Stock history", "Settings"] as const;
type Tab = typeof tabs[number];
type Dialog =
  | { type: "usage"; material?: Material; waste?: boolean }
  | { type: "add" | "count" | "view" | "archive"; material: Material }
  | { type: "material"; material?: Material }
  | { type: "supplier"; supplier?: Supplier }
  | { type: "category"; category?: Category }
  | { type: "purchase-detail"; purchase: Purchase }
  | { type: "purchase" | "sheet" | "setup-count" | "dish" | "prep" | "items" | "corrections" };

export function NotIncluded({ back }: { back: string }) {
  return <div className="mx-auto grid min-h-[60dvh] w-full max-w-xl place-items-center p-6 text-center">
    <div className="space-y-4"><h1 className="text-2xl font-semibold tracking-tight text-slate-950">Not included in your plan</h1>
      <p className="text-sm text-slate-600">Inventory and Recipes are part of the Growth plan. Contact support to change your plan. Any stock records you had are kept.</p>
      <Link className={secondaryClass} to={back}>Go back</Link></div>
  </div>;
}

export function homePath(portal: Portal, manager: boolean, role?: string | null) {
  return manager ? MANAGER_DASHBOARD_PATHS[portal] : `/${portal}/${role === "bartender" ? "station" : "chef"}admindashboard/orders`;
}

export default function InventoryWorkspace({ portal }: { portal: Portal }) {
  const { scope, manager, role } = useInventoryScope(portal);
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const highlighted = params.get("materialId");
  const [tab, setTab] = useState<Tab>(highlighted ? "Materials" : "Overview");
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [filters, setFilters] = useState(defaultFilters);
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const [problem, setProblem] = useState("");
  const [notice, setNotice] = useState("");
  const feature = useInventoryFeature(scope, true);
  const available = Boolean(feature.data?.enabled);
  const overview = useQuery({
    queryKey: [...inventoryKey(scope), "overview"], queryFn: ({ signal }) => getInventory<Overview>(scope, "overview", signal),
    enabled: available, retry: false, staleTime: 10000, refetchInterval: 20000,
  });
  const taxLabel = useQuery({
    queryKey: [...inventoryKey(scope), "settings"], queryFn: ({ signal }) => getInventory<Settings>(scope, "settings", signal),
    enabled: available && manager && dialog?.type === "supplier", staleTime: 60000, select: (settings) => settings.taxLabel,
  });
  const data = overview.data;
  const currency = data?.currency ?? feature.data?.currency;
  const { restaurantId, userId } = scope;

  const save = useCallback<InventoryTools["save"]>(async (path, method, values, message) => {
    // One change at a time, so a double tap cannot record the same stock twice.
    if (lock.current) return false;
    const target = { portal, restaurantId, userId };
    lock.current = true;
    setBusy(true);
    setProblem("");
    setNotice("");
    try {
      const result = await saveInventory<{ alert?: string | null } | "">(target, path, method, values);
      setNotice((result && result.alert) || message);
      void client.invalidateQueries({ queryKey: inventoryKey(target) });
      return true;
    } catch (failure) {
      setProblem(errorText(failure));
      return false;
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }, [client, portal, restaurantId, userId]);
  const tools = useMemo<InventoryTools>(() => ({ scope: { portal, restaurantId, userId }, manager, currency, busy, problem, save }),
    [portal, restaurantId, userId, manager, currency, busy, problem, save]);

  useEffect(() => { if (highlighted) setTab("Materials"); }, [highlighted]);

  function select(next: Tab) {
    setTab(next);
    setProblem("");
    setNotice("");
    if (highlighted) setParams({}, { replace: true });
  }
  function open(next: Dialog) { setProblem(""); setNotice(""); setDialog(next); }
  function close() { setProblem(""); setDialog(null); }
  function act(action: OverviewAction) {
    if (action === "history") { setFilters(defaultFilters); select("Stock history"); } else open({ type: action === "count" ? "sheet" : action });
  }
  function onMaterial(action: MaterialAction, material: Material) {
    if (action === "use" || action === "waste") open({ type: "usage", material, waste: action === "waste" });
    else open({ type: action === "edit" ? "material" : action, material });
  }

  const home = homePath(portal, manager, role);
  const recipesUrl = inventoryPath(portal, role).replace(/inventory$/, "recipes");
  const materials = data?.materials ?? [];
  const uncounted = new Set(data?.tracking.readiness?.uncounted.map((row) => row.id));
  const visibleTabs = tabs.filter((entry) => manager || entry !== "Settings");

  const Heading = manager ? "h2" : "h1";

  if (feature.data && !available) return <NotIncluded back={home} />;
  return <InventoryContext.Provider value={tools}>
    <Workspace framed={manager} className={`space-y-5 ${manager ? "px-4 pb-8 pt-4 sm:px-6 lg:px-8" : ""}`}>
      <header className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>{!manager && <Link to={home} className="mb-2 inline-flex items-center gap-1.5 text-sm font-medium text-[#0055FE] hover:underline"><ArrowLeft size={16} />Orders</Link>}
          <Heading className="text-2xl! font-semibold tracking-tight text-slate-950">{tab === "Overview" ? "Inventory" : tab}</Heading><p className="mt-1 text-sm text-slate-500">{data?.restaurant ?? "Restaurant inventory"}</p></div>
        {manager && data && <div className="flex flex-wrap gap-2"><button type="button" className={secondaryClass} onClick={() => open({ type: "purchase" })}><Truck size={16} />New purchase</button>
          <button type="button" className={buttonClass} onClick={() => open({ type: "material" })}><Plus size={16} />Add material</button></div>}
      </header>
      {feature.isError && <Notice retry={() => void feature.refetch()}>{errorText(feature.error)}</Notice>}
      {available && <nav className="inventory-main-tabs" aria-label="Inventory sections">{visibleTabs.map((entry) =>
        <button key={entry} type="button" aria-current={tab === entry ? "page" : undefined} onClick={() => select(entry)}>{entry}</button>)}</nav>}
      {data && <TrackingNotices tracking={data.tracking} />}
      {problem && !dialog && <Notice>{problem}</Notice>}
      {notice && <Notice tone="good">{notice}</Notice>}
      {!data && !feature.isError && (overview.isError ? <Panel title="Inventory could not be loaded"><p className="text-sm text-slate-600">{errorText(overview.error)}</p>
        <button type="button" className={`${secondaryClass} mt-3`} onClick={() => void overview.refetch()}>Try again</button></Panel> :
        <div className="space-y-5" role="status" aria-label="Loading inventory"><div className="grid grid-cols-2 gap-4 sm:grid-cols-3 xl:grid-cols-4">{Array.from({ length: manager ? 7 : 5 }, (_, index) =>
          <div key={index} className="h-[132px] animate-pulse rounded-[6px] border border-slate-200 bg-white" />)}</div><div className="h-[340px] animate-pulse rounded-[6px] border border-slate-200 bg-white" /></div>)}
      {data && <>
        {manager && data.tracking.status !== "active" && (tab === "Overview" || tab === "Materials") && <SetupPanel tracking={data.tracking} recipesUrl={recipesUrl}
          onAddMaterial={() => open({ type: "material" })} onCount={() => open({ type: "setup-count" })} onItems={() => open({ type: "items" })} />}
        {tab === "Overview" && <OverviewTab data={data} onAction={act} onMaterial={(id) => setParams({ materialId: id }, { replace: true })} recipesUrl={recipesUrl} />}
        {tab === "Materials" && <MaterialsTab data={data} highlight={highlighted} onAdd={() => open({ type: "material" })} onCount={() => open({ type: "sheet" })} onAction={onMaterial} />}
        {tab === "Purchases" && <PurchasesTab onNew={() => open({ type: "purchase" })} onOpen={(purchase) => open({ type: "purchase-detail", purchase })} onSupplier={(supplier) => open({ type: "supplier", supplier })}
          onHistory={(supplierId) => { select("Stock history"); setFilters({ ...defaultFilters, type: "supplier-purchases", supplierId }); }} />}
        {tab === "Stock history" && <HistoryTab data={data} filters={filters} setFilters={setFilters} onCorrections={() => open({ type: "corrections" })} />}
        {tab === "Settings" && manager && <SettingsTab onCategory={(category) => open({ type: "category", category })} onItems={() => open({ type: "items" })} />}
      </>}
      {dialog?.type === "usage" && <UsageDialog materials={materials} categories={data?.categories ?? []} material={dialog.material} waste={dialog.waste} onClose={close} />}
      {dialog?.type === "add" && <AddStockDialog material={dialog.material} onClose={close} />}
      {dialog?.type === "count" && <CountDialog material={dialog.material} tracking={data?.tracking.status === "active"} onClose={close} />}
      {dialog?.type === "view" && <MaterialDetailDialog material={dialog.material} onClose={close} />}
      {dialog?.type === "material" && <MaterialDialog material={dialog.material} categories={data?.categories ?? []} onClose={close} />}
      {dialog?.type === "sheet" && <CountSheet quick title="Count stock" materials={materials} reason="Stock count" onClose={close} />}
      {dialog?.type === "setup-count" && <CountSheet title={data?.tracking.status === "paused" ? "Count every material" : "Opening count"} reason={data?.tracking.status === "paused" ? "Count after a pause" : "Opening count"}
        materials={materials.filter((row) => uncounted.has(row.id))} onClose={close} />}
      {dialog?.type === "purchase" && <PurchaseDialog materials={materials} onClose={close} />}
      {dialog?.type === "purchase-detail" && <PurchaseDetailDialog purchase={dialog.purchase} onClose={close} />}
      {dialog?.type === "supplier" && <SupplierDialog supplier={dialog.supplier} taxLabel={taxLabel.data ?? "Tax registration number"} onClose={close} />}
      {dialog?.type === "category" && <CategoryDialog category={dialog.category} onClose={close} />}
      {dialog?.type === "dish" && <DishDialog onClose={close} />}
      {dialog?.type === "prep" && <PrepDialog onClose={close} />}
      {dialog?.type === "items" && <UntrackedDialog recipesUrl={recipesUrl} onClose={close} />}
      {dialog?.type === "corrections" && <CorrectionsDialog onClose={close} />}
      {dialog?.type === "archive" && <Modal title={`Archive ${dialog.material.name}?`} busy={busy} problem={problem} onClose={close}>
        <p className="text-sm text-slate-600">It will no longer appear in Inventory. Its stock history is kept.</p>
        <div className="flex justify-end gap-2"><button type="button" className={secondaryClass} disabled={busy} onClick={close}>Cancel</button>
          <button type="button" className={buttonClass} disabled={busy} onClick={async () => { if (await save(`materials/${dialog.material.id}/archive`, "post", {}, "Material archived.")) close(); }}>Archive material</button></div>
      </Modal>}
    </Workspace>
  </InventoryContext.Provider>;
}
