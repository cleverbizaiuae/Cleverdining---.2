import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router";
import { ChevronLeft, ChevronRight, LogOut, Menu, X, type LucideIcon } from "lucide-react";
import "./portal-shell.css";

export type NavItem = {
  label: string; to: string; icon: LucideIcon; group: string; active: boolean;
  unread?: number; onPreload?: () => void;
};

function SidebarItem({ item, compact, onNavigate }: { item: NavItem; compact: boolean; onNavigate: () => void }) {
  const { label, to, icon: Icon, active, unread = 0, onPreload } = item;
  return <Link to={to} onClick={onNavigate} onMouseEnter={onPreload} onFocus={onPreload} onTouchStart={onPreload}
    aria-label={label} aria-current={active ? "page" : undefined} title={compact ? label : undefined}
    className={`group relative flex min-h-12 items-center rounded-[6px] px-3 py-3 transition-colors duration-200 ${compact ? "gap-3 lg:justify-center" : "gap-3"} ${active ? "bg-[#0055FE] text-white" : "text-slate-500 hover:bg-slate-50 hover:text-[#0055FE]"}`}>
    <Icon size={20} strokeWidth={1.8} className={`shrink-0 ${active ? "text-white" : "text-slate-400 group-hover:text-[#0055FE]"}`} />
    <span className={`min-w-0 flex-1 truncate text-sm font-medium ${compact ? "lg:hidden" : ""}`}>{label}</span>
    {unread > 0 && <span aria-label={`${unread} unread`} className={`inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-red-600 px-1 text-[10px] font-bold text-white ${compact ? "lg:absolute lg:right-1 lg:top-1" : ""}`}>{unread > 9 ? "9+" : unread}</span>}
  </Link>;
}

/** Sidebar, top bar and page frame shared by the restaurant and Super Admin dashboards. */
export function PortalShell({ storageKey, items, brand, compactBrand, person, title, hideTitle, systemLabel, actions, profile, contentClass, footer, onLogout, children }: {
  storageKey: string; items: NavItem[]; brand: ReactNode; compactBrand: ReactNode;
  /** Who is signed in, shown above Logout. */
  person?: { name: string; role: string };
  title: string; /** The page already shows this title. Screen readers still get it here. */ hideTitle?: boolean;
  /** The ordering system, in plain grey beside the date. */ systemLabel?: string; actions?: ReactNode; profile: ReactNode; contentClass: string; footer?: ReactNode; onLogout: () => void; children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(storageKey) === "true");
  useEffect(() => { localStorage.setItem(storageKey, String(collapsed)); }, [storageKey, collapsed]);
  useEffect(() => {
    if (!open) return;
    const close = (event: KeyboardEvent) => { if (event.key === "Escape") setOpen(false); };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [open]);
  const state = open ? "open" : "closed";
  const wide = collapsed ? "lg:hidden" : "";
  const Toggle = collapsed ? ChevronRight : ChevronLeft;

  return <div className="admin-typography flex min-h-screen overflow-x-clip bg-slate-50 font-inter text-slate-900">
    <div className="portal-backdrop" data-state={state} onClick={() => setOpen(false)} />
    <aside data-state={state} className={`portal-drawer fixed z-50 flex flex-col border-r border-slate-200 bg-white text-slate-600 ${collapsed ? "lg:w-20" : "lg:w-64"}`}>
      <div className={`flex items-center justify-between p-4 ${collapsed ? "lg:justify-center" : ""}`}>
        <div className={`min-w-0 ${wide}`}>{brand}</div>
        {collapsed && <div className="hidden lg:block">{compactBrand}</div>}
        <button type="button" aria-label="Close navigation" className="text-slate-400 hover:text-slate-600 lg:hidden" onClick={() => setOpen(false)}><X size={24} strokeWidth={1.8} /></button>
      </div>
      <button type="button" aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} onClick={() => setCollapsed(!collapsed)}
        className="absolute -right-3 top-20 z-10 hidden h-9 w-6 items-center justify-center rounded-[6px] border border-slate-200 bg-white text-slate-500 transition-colors hover:border-[#0055FE] hover:text-[#0055FE] lg:flex"><Toggle size={14} strokeWidth={1.8} /></button>
      <nav aria-label="Main navigation" className="min-h-0 flex-1 space-y-2 overflow-y-auto px-3 py-4">
        {items.map((item, index) => <div key={item.to + item.label}>
          {item.group !== items[index - 1]?.group && <div className={`${index ? "mt-2 border-t border-slate-100 pt-2" : "mb-2"} px-3 text-xs/[18px] font-medium text-slate-400`}><span className={wide}>{item.group}</span></div>}
          <SidebarItem item={item} compact={collapsed} onNavigate={() => setOpen(false)} />
        </div>)}
      </nav>
      <div className="border-t border-slate-100 p-3">
        {person && <div className={`mb-1 flex items-center gap-3 px-3 py-2 ${collapsed ? "lg:justify-center lg:px-0" : ""}`}>
          <span aria-hidden="true" className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border-2 border-slate-200 text-sm font-semibold text-slate-500">{person.name.charAt(0).toUpperCase()}</span>
          <div className={`min-w-0 ${wide}`}><p className="truncate text-sm font-semibold text-slate-900">{person.name}</p><p className="text-xs font-medium capitalize text-[#0055FE]">{person.role}</p></div>
        </div>}
        <button type="button" onClick={onLogout} title={collapsed ? "Logout" : undefined} aria-label="Logout"
          className={`flex w-full items-center gap-3 rounded-[6px] px-3 py-3 text-slate-500 transition-colors hover:bg-red-50 hover:text-red-500 ${collapsed ? "lg:justify-center" : ""}`}>
          <LogOut size={20} strokeWidth={1.8} /><span className={`text-sm font-medium ${wide}`}>Logout</span></button>
      </div>
    </aside>
    <div className={`flex min-h-screen min-w-0 flex-1 flex-col transition-[margin] duration-300 ${collapsed ? "lg:ml-20" : "lg:ml-64"}`}>
      <header className={`sticky top-0 z-30 flex h-16 items-center justify-between gap-3 border-b border-slate-200 bg-white px-4 sm:h-20 ${systemLabel ? "sm:px-8" : "md:px-5 lg:px-6"}`}>
        <div className="flex min-w-0 items-center gap-4">
          <button type="button" aria-label="Open navigation" className="p-2 text-slate-500 hover:text-[#0055FE] lg:hidden" onClick={() => setOpen(true)}><Menu size={24} strokeWidth={1.8} /></button>
          <div className="min-w-0">
            <h1 className={hideTitle ? "sr-only" : "truncate font-semibold! text-slate-900"}>{title}</h1>
            <p className="text-xs text-slate-500"><span className="hidden sm:inline">{new Date().toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", year: "numeric" })}</span>
              {systemLabel && <span className="sm:ml-2">{systemLabel}</span>}</p>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-3 border-l border-slate-200 pl-4">{actions}{profile}</div>
      </header>
      <main className={`min-w-0 flex-1 overflow-x-clip ${contentClass}`}>{children}</main>
      {footer}
    </div>
  </div>;
}
