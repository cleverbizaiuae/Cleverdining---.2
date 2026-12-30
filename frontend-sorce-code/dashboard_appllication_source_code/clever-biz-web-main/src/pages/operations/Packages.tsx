import { useState } from "react";
import { BarChart3, Boxes, Check, ChefHat, ConciergeBell, QrCode, Users, Utensils, UserCheck, Wallet, type LucideIcon } from "lucide-react";
import { buttonClass, inputClass, Modal, moneyLabelClass, outlineClass, secondaryClass } from "../restaurant/InventoryUi";
import { moneyText } from "../restaurant/inventory";
import { adminBase, useWrite, values, type AuditEvent, type Package } from "./common";

const regions = { UAE: { name: "United Arab Emirates", currency: "AED" }, UK: { name: "United Kingdom", currency: "GBP" }, Ireland: { name: "Ireland", currency: "EUR" } };
type Region = keyof typeof regions;
const priceFields = { monthly: "Monthly price", yearlyPerMonth: "Price per month on the annual plan", setupHardware: "One-off setup and hardware" };
type Prices = Package["prices"];

const coreFeatures: [string, LucideIcon][] = [
  ["QR ordering", QrCode], ["Table Service", ConciergeBell], ["Kitchen and bar screens", ChefHat], ["Cashier", Wallet],
  ["Menu and tables", Utensils], ["Staff and attendance", UserCheck], ["CRM", Users], ["Basic reports", BarChart3],
];
const small = "text-xs font-medium text-slate-500";

function PackageCard({ item, core, region, onEdit }: { item: Package; core?: Package; region: Region; onEdit: () => void }) {
  const { currency } = regions[region];
  const price = item.prices[region];
  const monthly = Number(price.monthly);
  const yearly = Number(price.yearlyPerMonth);
  const saving = monthly > 0 ? Math.round((1 - yearly / monthly) * 100) : 0;
  return <article aria-label={`${item.name} package`} className="flex flex-col rounded-[6px] border border-slate-200 bg-white p-6 transition duration-[160ms] hover:-translate-y-1 hover:shadow-lg motion-reduce:transform-none lg:p-7">
    <h3 className="text-base font-semibold text-slate-900">{item.name}</h3>
    <p className="mt-1 text-sm text-slate-600">{item.description}</p>
    <h4 className={`mt-6 ${small}`}>What’s included</h4>
    <ul className="mt-3 space-y-2.5 text-sm text-slate-700 [&_svg]:h-4 [&_svg]:w-4 [&_svg]:shrink-0 [&_svg]:text-[#0055FE]">
      {core ? <li className="flex items-center gap-3 font-semibold text-slate-800"><Check aria-hidden="true" />Everything in {core.name}</li>
        : coreFeatures.map(([label, Icon]) => <li key={label} className="flex items-center gap-3"><Icon aria-hidden="true" strokeWidth={1.8} />{label}</li>)}
      {item.includes_inventory ? <li className="flex items-center gap-3"><Boxes aria-hidden="true" strokeWidth={1.8} />Inventory and Recipes</li>
        : <li className="flex items-center gap-3 text-slate-400 [&_svg]:text-slate-300!"><Boxes aria-hidden="true" strokeWidth={1.8} />Inventory and Recipes: not in this plan</li>}
    </ul>
    <div className="mt-auto">
      <h4 className={`mt-7 ${small}`}>Licence, per month</h4>
      <dl className="mt-2 divide-y divide-slate-100 border-y border-slate-100 text-sm">
        <div className="flex items-center justify-between gap-2 py-3"><dt className="text-slate-700">Monthly plan</dt><dd className="font-semibold tabular-nums text-slate-900">{moneyText(monthly, currency)}</dd></div>
        <div className="flex items-center justify-between gap-2 py-3"><dt className="flex flex-wrap items-center gap-2 text-slate-700">Annual plan{saving > 0 && <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-semibold text-emerald-700">Save {saving}%</span>}</dt>
          <dd className="font-semibold tabular-nums text-slate-900">{moneyText(yearly, currency)}</dd></div>
      </dl>
      <h4 className={`mt-7 ${small}`}>Setup and installation</h4>
      <p className="mt-2 flex justify-between gap-2 text-sm text-slate-700">One-off setup and hardware<strong className="font-semibold tabular-nums text-slate-900">{moneyText(price.setupHardware, currency)}</strong></p>
      <button type="button" className={`${outlineClass} mt-6 w-full`} onClick={onEdit}>Edit prices</button>
    </div>
  </article>;
}

type Draft = { name: string; description: string; prices: Prices };
function PackageEditor({ item, onClose, onSaved }: { item: Package; onClose: () => void; onSaved: () => void }) {
  const { save, busy, problem } = useWrite();
  const [draft, setDraft] = useState<Draft | null>(null);
  const changed = (next: Prices) => (Object.keys(regions) as Region[]).flatMap((region) => Object.entries(priceFields).flatMap(([key, label]) => {
    const before = Number(item.prices[region][key]), after = Number(next[region][key]);
    return before === after ? [] : [`${region}, ${label.toLowerCase()}: ${moneyText(before, regions[region].currency)} to ${moneyText(after, regions[region].currency)}`];
  }));
  const store = (data: Draft) => save({ method: "put", url: `${adminBase}packages/${item.key}/`, data }, { onSuccess: onSaved });
  return <Modal title={`Edit ${item.name} prices`} description="Prices exclude VAT. They are for display and records only." size="wide" look="form" busy={busy} problem={draft ? undefined : problem} onClose={onClose}>
    <form className="rounded-[6px] border border-slate-200 bg-white" onSubmit={(event) => {
      const { name, description, ...input } = values(event);
      const prices = Object.fromEntries(Object.keys(regions).map((region) => [region, Object.fromEntries(Object.keys(priceFields).map((key) => [key, input[region + key]]))]));
      const next = { name, description, prices };
      if (changed(prices).length) setDraft(next); else store(next);
    }}>
      <div className="flex flex-col gap-4 border-b border-slate-100 p-5 sm:flex-row sm:items-end">
        <label className="flex-1">Package name<input className={`${inputClass} mt-2 h-10!`} name="name" required maxLength={60} defaultValue={item.name} /></label>
        <label className="flex-1">Short description<input className={`${inputClass} mt-2 h-10!`} name="description" required maxLength={250} defaultValue={item.description} /></label>
        <button className={buttonClass} disabled={busy}>{busy ? "Saving…" : `Save ${item.name}`}</button>
      </div>
      <div className="p-5">
        <h3 className="text-base font-semibold text-slate-900">Licence prices by country</h3>
        <div className="mt-4 grid gap-4 sm:grid-cols-2">{(Object.keys(regions) as Region[]).map((region) => <fieldset key={region} className="space-y-3 rounded-[6px] border border-slate-200 p-4">
          <legend className="sr-only">{regions[region].name}</legend>
          <div aria-hidden="true"><p className="text-sm font-semibold text-slate-800">{regions[region].name}</p><p className="text-xs text-slate-500">{region} · {regions[region].currency}</p></div>
          {Object.entries(priceFields).map(([key, label]) => <label key={key} className="block">{label}
            <span className={moneyLabelClass}><span className="border-r border-slate-200 px-2.5 text-xs font-medium text-slate-500">{regions[region].currency}</span>
              <input type="number" min="0" step="0.01" required name={region + key} defaultValue={item.prices[region][key]} className="h-full min-w-0 flex-1 bg-transparent px-3 text-sm outline-none" /></span></label>)}
        </fieldset>)}</div>
      </div>
    </form>
    {draft && <Modal title="Confirm price changes" description="These prices are shown and recorded. No payment or billing happens." look="form" busy={busy} problem={problem} onClose={() => setDraft(null)}>
      <ul className="max-h-72 space-y-2 overflow-y-auto rounded-[6px] border border-slate-200 bg-white p-3 text-sm">{changed(draft.prices).map((line) => <li key={line}>{line}</li>)}</ul>
      <div className="flex justify-end gap-2"><button type="button" className={secondaryClass} disabled={busy} onClick={() => setDraft(null)}>Cancel</button>
        <button type="button" className={buttonClass} disabled={busy} onClick={() => store(draft)}>{busy ? "Saving…" : "Confirm and save"}</button></div>
    </Modal>}
  </Modal>;
}

export function Packages({ packages, events }: { packages: Package[]; events: AuditEvent[] }) {
  const [region, setRegion] = useState<Region>("UAE");
  const [editing, setEditing] = useState<string | null>(null);
  const [saved, setSaved] = useState("");
  const item = packages.find((entry) => entry.key === editing);
  const history = events.filter((event) => event.action.endsWith("pricing and details saved"));
  const core = packages.find((entry) => !entry.includes_inventory);
  return <div className="inventory-theme w-full max-w-5xl space-y-6">
    <header className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
      <div><h2 className="text-2xl! leading-8! font-semibold text-slate-900">Packages</h2><p className="mt-1 text-sm text-slate-600">What each plan includes and what it costs. No billing is processed here.</p></div>
      <div role="group" aria-label="Price country" className="grid shrink-0 grid-cols-3 gap-1 rounded-[8px] border border-slate-200 bg-white p-1">{(Object.keys(regions) as Region[]).map((key) =>
        <button key={key} type="button" aria-pressed={region === key} onClick={() => setRegion(key)} className={`min-h-9 rounded-[6px] px-4 text-sm font-medium transition-colors ${region === key ? "bg-[#0055FE] text-white" : "text-slate-600 hover:bg-slate-50"}`}>{key}</button>)}</div>
    </header>
    {saved && <p role="status" className="rounded-[6px] border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">{saved} package saved.</p>}
    <div className="grid gap-5 md:grid-cols-2">{packages.map((entry) => <PackageCard key={entry.key} item={entry} core={entry.includes_inventory ? core : undefined} region={region} onEdit={() => { setSaved(""); setEditing(entry.key); }} />)}</div>
    <details className="rounded-[6px] border border-slate-200 bg-white">
      <summary className="cursor-pointer px-5 py-4 text-sm font-semibold text-slate-900">Recent changes</summary>
      <div className="divide-y divide-slate-100 border-t border-slate-100">{history.map((event, index) => <div key={index} className="flex flex-col gap-1 px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
        <div><p className="text-sm font-medium text-slate-800">{event.action}</p><p className="text-xs text-slate-500">{event.actor__email}</p></div><time className="text-xs text-slate-500">{new Date(event.created_at).toLocaleString()}</time></div>)}
        {!history.length && <p className="p-5 text-sm text-slate-500">No package changes recorded yet.</p>}</div>
    </details>
    {item && <PackageEditor key={item.key} item={item} onClose={() => setEditing(null)} onSaved={() => { setSaved(item.name); setEditing(null); }} />}
  </div>;
}
