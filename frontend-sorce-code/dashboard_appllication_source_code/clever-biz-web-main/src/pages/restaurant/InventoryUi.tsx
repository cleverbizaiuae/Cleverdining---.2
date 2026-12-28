import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { X, type LucideIcon } from "lucide-react";
import type { Scope } from "./inventory";
import "./inventory.css";

export const inputClass = "h-12 w-full rounded-[6px] border border-slate-300 bg-white px-3 text-sm text-slate-900 outline-none focus:border-[#0055FE] focus:ring-2 focus:ring-[#0055FE]/10";
export const areaClass = inputClass.replace("h-12 ", "") + " min-h-20 py-2";
const button = "inline-flex min-h-9 items-center justify-center gap-2 rounded-[6px] border px-4 py-[7px] text-sm font-medium transition-colors duration-[180ms] disabled:cursor-not-allowed disabled:opacity-50";
export const buttonClass = `${button} border-slate-200 bg-[#0055FE] text-white hover:bg-[#0047D1]`;
export const secondaryClass = `${button} border-slate-300 bg-white text-slate-700 hover:bg-slate-50`;
export const outlineClass = `${button} border-slate-900 text-slate-900 hover:bg-slate-100`;
export const smallClass = outlineClass.replace("px-4", "px-3");
export const linkClass = "text-left font-medium text-[#0055FE] hover:underline disabled:opacity-50";

type Save = (path: string, method: "post" | "put" | "patch", values: unknown, message: string) => Promise<boolean>;
/** What every Inventory section needs: who is looking, the current problem, and how to save. */
export type InventoryTools = { scope: Scope; manager: boolean; currency?: string; busy: boolean; problem: string; save: Save };
export const InventoryContext = createContext<InventoryTools | null>(null);
export function useInventoryTools() {
  const tools = useContext(InventoryContext);
  if (!tools) throw new Error("Inventory sections must be used inside InventoryContext.");
  return tools;
}

export function Field({ label, hint, wide, children }: { label: string; hint?: string; wide?: boolean; children: ReactNode }) {
  return <label className={`grid min-w-0 content-start gap-1.5 text-sm font-medium text-slate-700 ${wide ? "sm:col-span-2" : ""}`}>
    <span className="font-normal">{label}</span>{children}{hint && <small className="text-xs font-normal text-slate-500">{hint}</small>}
  </label>;
}

export function Panel({ title, action, children, className = "" }: { title: string; action?: ReactNode; children: ReactNode; className?: string }) {
  return <section className={`min-w-0 rounded-[6px] border border-slate-200 bg-white ${className}`}>
    <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
      <h2 className="text-base font-semibold text-slate-900">{title}</h2>{action}
    </header>
    <div className="p-5">{children}</div>
  </section>;
}

export function MetricCard({ label, value, icon: Icon, accent = false }: { label: string; value: ReactNode; icon: LucideIcon; accent?: boolean }) {
  return <article aria-label={label} className={`min-h-[132px] min-w-0 rounded-[6px] border bg-white p-5 ${accent ? "border-blue-200" : "border-slate-200"}`}>
    <div className="flex items-start justify-between gap-3">
      <p className={`min-w-0 text-xs/[18px] font-medium ${accent ? "text-[#0055FE]" : "text-slate-500"}`}>{label}</p>
      <Icon aria-hidden="true" strokeWidth={1.8} className={`-mb-1 h-5 w-5 shrink-0 ${accent ? "text-[#0055FE]/60" : "text-slate-300"}`} />
    </div>
    <p className="mt-1 text-2xl font-semibold tabular-nums text-slate-900 [overflow-wrap:break-word]">{typeof value === "string" ? value.replace(/\u00a0/g, " ") : value}</p>
  </article>;
}

const noticeTones = {
  bad: "border-red-200 bg-red-50 text-red-800", good: "border-emerald-200 bg-emerald-50 text-emerald-800",
  warn: "border-amber-200 bg-amber-50 text-amber-900",
};
export function Notice({ tone = "bad", retry, children }: { tone?: keyof typeof noticeTones; retry?: () => void; children: ReactNode }) {
  return <div role={tone === "bad" ? "alert" : "status"} className={`flex flex-wrap items-center justify-between gap-3 rounded-[6px] border px-4 py-3 text-sm ${noticeTones[tone]}`}>
    <div className="min-w-0">{children}</div>
    {retry && <button type="button" className={smallClass} onClick={retry}>Try again</button>}
  </div>;
}

/** Managers see these pages inside the dashboard, which already has the page frame and heading. Kitchen and bar staff do not. */
export function Workspace({ framed, className = "", children }: { framed: boolean; className?: string; children: ReactNode }) {
  return framed ? <div className={`inventory-theme mx-auto w-full max-w-[1600px] text-slate-900 ${className}`}>{children}</div>
    : <main className="inventory-theme min-h-dvh bg-slate-50 text-slate-900"><div className={`mx-auto w-full max-w-[1600px] px-4 pb-8 pt-4 sm:px-6 lg:px-8 ${className}`}>{children}</div></main>;
}

export const Muted = ({ children }: { children: ReactNode }) => <p className="py-3 text-sm text-slate-500">{children}</p>;

export function Pill({ tone, children }: { tone?: "good" | "warn" | "bad"; children: ReactNode }) {
  return <span className="inventory-pill" data-tone={tone}>{children}</span>;
}

export function CategoryTabs({ label, options, value, onChange }: {
  label: string; options: { id: string; name: string }[]; value: string; onChange: (id: string) => void;
}) {
  return <div className="inventory-category-tabs" role="group" aria-label={label}>
    {options.map((option) => <button key={option.id} type="button" aria-pressed={value === option.id} onClick={() => onChange(option.id)}>{option.name}</button>)}
  </div>;
}

const widths = { standard: "max-w-2xl", detail: "max-w-3xl", wide: "max-w-4xl", large: "max-w-5xl", confirm: "max-w-md" };
/** Recipe dialogs have their own look: "form" and "confirm" on a tinted card, "photo" with the picture instead of a heading. */
const looks = {
  stock: { header: "items-center border-b border-slate-200 bg-[#f9fafb] px-5 py-4", body: "space-y-4 p-5" },
  form: { header: "items-start border-b border-slate-200 px-6 py-4", body: "space-y-4 px-6 py-5" },
  photo: { header: "", body: "pb-6" },
  confirm: { header: "items-start px-6 pt-6", body: "space-y-4 px-6 pb-6 pt-1.5" },
};
export function Modal({ title, description, onClose, size = "standard", look = "stock", busy = false, problem, children }: {
  title: string; description?: string; onClose: () => void; size?: keyof typeof widths; look?: keyof typeof looks; busy?: boolean; problem?: string; children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const timer = useRef(0);
  const [closing, setClosing] = useState(false);
  useEffect(() => {
    const node = ref.current;
    node?.showModal();
    return () => { window.clearTimeout(timer.current); node?.close(); };
  }, []);
  function close() {
    if (closing || busy) return;
    setClosing(true);
    timer.current = window.setTimeout(onClose, 150);
  }
  const photo = look === "photo";
  return <dialog ref={ref} className="inventory-dialog" data-look={look} data-state={closing ? "closed" : "open"} aria-label={title}
    onCancel={(event) => { event.preventDefault(); close(); }}
    onMouseDown={(event) => { if (event.target === event.currentTarget) close(); }}>
    <section className={`inventory-dialog-card relative flex max-h-[90dvh] w-full ${widths[size]} flex-col overflow-hidden rounded-[6px] border border-slate-200 ${look === "stock" ? "bg-white" : "bg-[#f9fafb]"}`}>
      <header className={`flex shrink-0 justify-between gap-3 ${looks[look].header}`}>
        {!photo && <div><h2 className="text-base font-semibold">{title}</h2>{description && <p className="text-sm text-slate-500">{description}</p>}</div>}
        <button type="button" className={`grid h-9 w-9 shrink-0 place-items-center rounded-[6px] text-slate-500 hover:bg-slate-100 ${photo ? "absolute right-3 top-3 z-10 bg-white/80" : ""}`} aria-label="Close" onClick={close}><X size={18} /></button>
      </header>
      <div className={`min-h-0 flex-1 overflow-y-auto ${looks[look].body}`}>
        {problem && <Notice>{problem}</Notice>}
        {children}
      </div>
    </section>
  </dialog>;
}

export function DialogFooter({ onCancel, busy, children }: { onCancel: () => void; busy: boolean; children: ReactNode }) {
  return <div className="inventory-dialog-footer flex flex-wrap items-center justify-end gap-2 sm:col-span-2">
    <button type="button" className={secondaryClass} disabled={busy} onClick={onCancel}>Cancel</button>{children}
  </div>;
}

export function ToggleRow({ label, hint, name, checked, onChange }: { label: string; hint?: string; name?: string; checked: boolean; onChange: (value: boolean) => void }) {
  return <label className="flex min-h-12 items-center justify-between gap-4">
    <span className="text-sm font-medium text-slate-800">{label}{hint && <small className="block text-xs font-normal text-slate-500">{hint}</small>}</span>
    <input type="checkbox" role="switch" name={name} checked={checked} onChange={(event) => onChange(event.target.checked)} className="h-5 w-5 shrink-0 accent-blue-600" />
  </label>;
}
