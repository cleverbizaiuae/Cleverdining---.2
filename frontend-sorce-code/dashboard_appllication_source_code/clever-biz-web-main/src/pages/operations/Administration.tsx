import { Billing } from "./Billing";
import { useEffect, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { MessageCircle } from "lucide-react";
import axios from "@/lib/axios";
import { errorText } from "../restaurant/tableService";
import { Packages } from "./Packages";
import "../restaurant/inventory.css";
import {
  adminBase as base,
  button,
  card,
  field,
  grid,
  heading,
  primary,
  useWrite,
  values,
  type AuditEvent,
  type Licence,
  type Package,
} from "./common";

type Group = {
  id: number;
  name: string;
  email: string;
  count: number;
  enabled: boolean;
};
type Admin = {
  contact: { whatsappNumber: string; effectiveWhatsappNumber: string };
  packages: Package[];
  groups: Group[];
  licences: Licence[];
  events: AuditEvent[];
};

function PageHeading({ title, children }: { title: string; children: ReactNode }) {
  return (
    <header>
      <h2 className="text-2xl! leading-8! font-semibold text-slate-900">{title}</h2>
      <p className="mt-1 max-w-3xl text-sm text-slate-600">{children}</p>
    </header>
  );
}

function Switch({ label, checked, disabled, onChange }: { label: string; checked: boolean; disabled?: boolean; onChange: (value: boolean) => void }) {
  return (
    <button
      type="button"
      role="switch"
      aria-label={label}
      aria-checked={checked}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={`relative h-5 w-9 shrink-0 rounded-full transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${checked ? "bg-[#0055FE]" : "bg-slate-300"}`}
    >
      <span className={`absolute left-0.5 top-0.5 h-4 w-4 rounded-full bg-white transition-transform ${checked ? "translate-x-4" : ""}`} />
    </button>
  );
}

const trackingLabels = {
  not_started: "Stock tracking not started",
  active: "Stock tracking running",
  paused: "Stock tracking paused",
};

type Health = {
  id: number;
  name: string;
  active: boolean;
  status: keyof typeof trackingLabels;
  startedAt: string | null;
  pausedAt: string | null;
  materials: number;
  lastFullCount: string | null;
  coverage: number | null;
  soldWithoutRecipe: number;
  negative: string[];
  unreliable: number;
  trialEndsOn?: string | null;
  lastCheck: { at: string; mismatches: unknown[]; recovered: number } | null;
};

function InventoryHealth() {
  const query = useQuery({
    queryKey: ["operations", "inventory-health"],
    queryFn: async () =>
      (await axios.get<Health[]>(base + "inventory-health/")).data,
  });
  const day = (value: string | null) =>
    value ? new Date(value).toLocaleDateString() : "Never";
  if (query.isError) return <p role="alert">{errorText(query.error)}</p>;
  if (!query.data) return <p role="status">Loading inventory health…</p>;
  const headings = [
    "Restaurant",
    "Tracking",
    "Last full count",
    "Recipe coverage",
    "Sold without recipe this week",
    "Negative stock",
    "Unreliable materials",
    "Last nightly check",
  ];
  return (
    <>
    <PageHeading title="Inventory health">
      Restaurants with Inventory and Recipes, by plan or free trial. Recipe
      coverage below 95%, negative stock or a failed check means the
      restaurant's numbers need attention.
    </PageHeading>
    <section className={card}>
      {!query.data.length && <p>No restaurant has Inventory yet.</p>}
      {query.data.length > 0 && (
        <div className="overflow-x-auto">
          <table className="inventory-table min-w-[1040px] [overflow-wrap:normal] [&_th]:whitespace-normal!">
            <thead>
              <tr>
                {headings.map((title) => (
                  <th className="py-2 pr-4 align-bottom" key={title}>
                    {title}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {query.data.map((row) => (
                <tr className="border-t border-slate-100 align-top" key={row.id}>
                  <td className="font-semibold!">
                    {row.name}
                    {row.trialEndsOn && <span className="block font-normal text-slate-500">Trial until {new Date(row.trialEndsOn).toLocaleDateString()}</span>}
                  </td>
                  <td className="py-3 pr-4">
                    {row.active ? trackingLabels[row.status] : "Switched off"}
                    <span className="block text-slate-500">
                      {row.pausedAt
                        ? `Since ${day(row.pausedAt)}`
                        : row.startedAt && `Since ${day(row.startedAt)}`}
                    </span>
                  </td>
                  <td className="py-3 pr-4">{day(row.lastFullCount)}</td>
                  <td
                    className={`py-3 pr-4 ${row.coverage !== null && row.coverage < 95 ? "font-semibold text-amber-700" : ""}`}
                  >
                    {row.coverage === null ? "No sales" : `${row.coverage}%`}
                  </td>
                  <td className="py-3 pr-4">{row.soldWithoutRecipe}</td>
                  <td
                    className={`py-3 pr-4 ${row.negative.length ? "font-semibold text-red-700" : ""}`}
                  >
                    {row.negative.join(", ") || "None"}
                  </td>
                  <td className="py-3 pr-4">{row.unreliable}</td>
                  <td className="py-3 pr-4">
                    {!row.lastCheck
                      ? "Not run yet"
                      : row.lastCheck.mismatches.length
                        ? `${row.lastCheck.mismatches.length} differences`
                        : "Matches"}
                    {row.lastCheck && (
                      <span className="block text-slate-500">
                        {new Date(row.lastCheck.at).toLocaleString()}
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
    </>
  );
}

/** Show only what changed between the two records of an audit entry. */
function changes(before: Record<string, unknown>, after: Record<string, unknown>) {
  const show = (value: unknown) =>
    value === true ? "on" : value === false ? "off" : value === null || value === "" ? "none" : String(value).replace(/_/g, " ");
  return Object.keys(after ?? {})
    .filter((key) => key in (before ?? {}) && JSON.stringify(before?.[key]) !== JSON.stringify(after[key]))
    .map((key) => {
      const label = key.replace(/_id$/, "").replace(/_/g, " ");
      return typeof after[key] === "object" && after[key] !== null
        ? `${label} updated`
        : `${label}: ${show(before?.[key])} to ${show(after[key])}`;
    })
    .join(" · ");
}

function LicenceEditor({
  row,
  packages,
}: {
  row: Licence;
  packages: Package[];
}) {
  const { save, busy, message } = useWrite();
  const [plan, setPlan] = useState(row.package);
  const [frequency, setFrequency] = useState(row.frequency);
  const [amount, setAmount] = useState(row.amount);
  const includes = Boolean(
    packages.find((p) => p.key === plan)?.includes_inventory,
  );
  const available = includes || (plan === row.package && row.trial);
  const [inventory, setInventory] = useState(row.inventory);
  // Starting or ending a trial changes the switch while this form is open.
  useEffect(() => setInventory(row.inventory), [row.inventory]);
  const prices = packages.find((p) => p.key === plan)?.prices[row.region];
  const projected =
    prices &&
    {
      monthly: Number(prices.monthly),
      quarterly: Number(prices.monthly) * 3,
      annual: Number(prices.yearlyPerMonth) * 12,
      one_time: Number(prices.setupHardware),
    }[frequency];
  return (
    <details className={card}>
      <summary className="cursor-pointer font-semibold">
        {row.name}{" "}
        <span className="font-normal text-slate-500">
          #{row.id} · {row.package} · {row.status.replace("_", " ")}
          {row.trial && " · Inventory trial"}
        </span>
      </summary>
      <Billing row={row} />
      <form
        className="space-y-4"
        onSubmit={(e) => {
          const v = values(e);
          save({
            method: "put",
            url: base + "licences/" + row.id + "/",
            data: {
              ...v,
              due: v.due || null,
              end: v.end || null,
              inventory,
            },
          });
        }}
      >
        <div className={grid}>
          <label>
            Operations package
            <select
              aria-label="Operations package"
              className={field}
              name="package"
              value={plan}
              onChange={(e) => {
                const next = e.target.value;
                setPlan(next);
                // The module is on by default when a plan brings it in.
                setInventory(
                  next === row.package && row.includesInventory
                    ? row.inventory
                    : Boolean(
                        packages.find((p) => p.key === next)
                          ?.includes_inventory,
                      ),
                );
              }}
            >
              {packages.map((p) => (
                <option key={p.key} value={p.key}>
                  {p.name} ({p.key})
                </option>
              ))}
            </select>
          </label>
          <label>
            Licence start
            <input
              className={field}
              name="start"
              type="date"
              required
              defaultValue={row.start}
              onChange={(e) => {
                (
                  e.currentTarget.form!.elements.namedItem(
                    "end",
                  ) as HTMLInputElement
                ).value = "";
              }}
            />
          </label>
          <label>
            Term
            <select
              aria-label="Term"
              className={field}
              name="term"
              defaultValue={row.term}
              onChange={(e) => {
                (
                  e.currentTarget.form!.elements.namedItem(
                    "end",
                  ) as HTMLInputElement
                ).value = "";
              }}
            >
              <option value="6">6 months</option>
              <option value="12">1 year</option>
              <option value="24">2 years</option>
            </select>
          </label>
          <label>
            End date (blank for automatic)
            <input
              className={field}
              name="end"
              type="date"
              defaultValue={row.end ?? ""}
            />
          </label>
          <label>
            Next due date
            <input
              className={field}
              name="due"
              type="date"
              defaultValue={row.due ?? ""}
            />
          </label>
          <label>
            Frequency
            <select
              aria-label="Frequency"
              className={field}
              name="frequency"
              value={frequency}
              onChange={(e) => setFrequency(e.target.value)}
            >
              {["monthly", "quarterly", "annual", "one_time"].map((f) => (
                <option key={f} value={f}>
                  {f.replace("_", " ")}
                </option>
              ))}
            </select>
          </label>
          <label>
            Amount ({row.currency})
            <input
              className={field}
              type="number"
              required
              name="amount"
              step=".01"
              min="0"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
          </label>
          {projected !== undefined && (
            <div className="self-end">
              <button
                type="button"
                className={button}
                onClick={() => setAmount(projected.toFixed(2))}
              >
                Use {frequency === "one_time" ? "setup" : "catalogue"} price ·{" "}
                {projected.toFixed(2)}
              </button>
            </div>
          )}
        </div>
        <div className="flex items-center justify-between gap-4 rounded-[6px] border border-slate-200 px-4 py-3">
          <span className={available ? "" : "text-slate-400"}>
            <span className="font-medium">Inventory and Recipes</span>
            <span className="block text-xs text-slate-500">
              {!available
                ? "Not in this plan"
                : !inventory
                  ? "Off. Records are kept."
                  : row.inventory
                    ? trackingLabels[row.tracking] +
                      (row.trackingStartedAt ? ` since ${new Date(row.trackingStartedAt).toLocaleDateString()}` : "")
                    : "On after you save"}
            </span>
          </span>
          <Switch label="Inventory and Recipes" checked={available && inventory} disabled={!available} onChange={setInventory} />
        </div>
        <p className="text-sm text-slate-600">
          Inventory and Recipes also stop when the licence expires. Stock
          records are never deleted. Saving these terms does not collect a
          payment.
        </p>
        <button disabled={busy} className={primary}>
          Save licence
        </button>
        {message}
      </form>
      {!row.includesInventory && <Trial row={row} />}
    </details>
  );
}

const isoDay = (days: number) => {
  const date = new Date();
  date.setDate(date.getDate() + days);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
};

/** Lets a restaurant without the plan try Inventory and Recipes until a date. */
function Trial({ row }: { row: Licence }) {
  const { save, busy, message } = useWrite();
  const latest = [isoDay(90), row.end].filter(Boolean).sort()[0]!;
  const allowed = row.status === "active" || row.status === "expiring_soon";
  return (
    <form
      className="space-y-4 border-t border-slate-200 pt-4"
      onSubmit={(event) => {
        const stop = (event.nativeEvent as SubmitEvent).submitter?.getAttribute("value") === "stop";
        const { end, reason } = values(event);
        save({
          method: "put",
          url: `${base}trials/${row.id}/`,
          data: { end: stop ? null : end, reason },
        });
      }}
    >
      <div>
        <h3 className="font-semibold">Free trial of Inventory and Recipes</h3>
        <p className="text-slate-500">
          {row.trial
            ? `Running until ${new Date(row.trialEndsOn!).toLocaleDateString()}. Reason: ${row.trialReason}`
            : "Up to 90 days. It ends by itself, and the restaurant's stock records are kept."}
        </p>
      </div>
      {!allowed ? (
        <p>This restaurant needs an active licence before a trial can start.</p>
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2">
            <label>
              Trial end date
              <input
                key={row.trialEndsOn ?? ""}
                className={field}
                name="end"
                type="date"
                required
                min={isoDay(0)}
                max={latest}
                defaultValue={row.trialEndsOn ?? [isoDay(14), latest].sort()[0]}
              />
            </label>
            <label>
              Reason
              <input className={field} name="reason" required minLength={3} maxLength={300} placeholder="Why this restaurant gets a trial" />
            </label>
          </div>
          <div className="flex flex-wrap gap-2">
            <button className={primary} disabled={busy}>{row.trial ? "Change trial" : "Start trial"}</button>
            {row.trial && <button className={button} disabled={busy} value="stop">End trial now</button>}
          </div>
        </>
      )}
      {message}
    </form>
  );
}

function GroupEditor({ row }: { row: Group }) {
  const { save, busy, message } = useWrite();
  return (
    <form
      className={card}
      onSubmit={(e) => {
        const data = values(e);
        save({
          method: "put",
          url: base + "groups/" + row.id + "/",
          data: { ...data, enabled: !!data.enabled },
        });
      }}
    >
      <h2 className="font-semibold">
        {row.email} · {row.count} locations
      </h2>
      <label className="block">
        Group name
        <input
          className={field}
          name="name"
          required
          maxLength={120}
          defaultValue={row.name}
        />
      </label>
      <label className="block">
        <input name="enabled" type="checkbox" defaultChecked={row.enabled} />{" "}
        Enable owner management
      </label>
      <button className={primary} disabled={busy}>
        Save group
      </button>
      {message}
    </form>
  );
}

export default function Administration({
  section,
}: {
  section:
    | "packages"
    | "licences"
    | "inventory-health"
    | "groups"
    | "settings";
}) {
  const { save, busy, message } = useWrite();
  const [filter, setFilter] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(0);
  const query = useQuery({
    queryKey: ["operations", "admin"],
    queryFn: async () => (await axios.get<Admin>(base)).data,
    staleTime: 0,
  });
  if (query.isError) return <p role="alert">{errorText(query.error)}</p>;
  const data = query.data;
  if (!data) return <p>Loading administration…</p>;
  const matches = (s: string) =>
    s.toLowerCase().includes(filter.trim().toLowerCase());
  const rows = data.licences.filter(
    (row) =>
      matches(row.name + " " + row.id) && (!status || status === row.status),
  );
  return (
    <div className="inventory-theme max-w-6xl space-y-5">
      {section === "packages" && (
        <Packages packages={data.packages} events={data.events} />
      )}
      {section === "licences" && (
        <PageHeading title="Licences">
          Each restaurant's plan, dates and payment terms, and its Inventory
          and Recipes switch.
        </PageHeading>
      )}
      {section === "inventory-health" && <InventoryHealth />}
      {(section === "licences" || section === "groups") && (
        <div className={grid}>
          <label>
            Search
            <input
              className={field}
              type="search"
              value={filter}
              onChange={(e) => {
                setFilter(e.target.value);
                setPage(0);
              }}
            />
          </label>
          {section === "licences" && (
            <label>
              Licence status
              <select
                aria-label="Licence status"
                className={field}
                value={status}
                onChange={(e) => {
                  setStatus(e.target.value);
                  setPage(0);
                }}
              >
                <option value="">All statuses</option>
                {["active", "expiring_soon", "expired", "unassigned"].map(
                  (s) => (
                    <option key={s} value={s}>
                      {s.replace("_", " ")}
                    </option>
                  ),
                )}
              </select>
            </label>
          )}
        </div>
      )}
      {section === "groups" && (
        <div className={grid}>
          {data.groups
            .filter((g) => matches(g.email + " " + g.name))
            .map((g) => (
              <GroupEditor row={g} key={g.id} />
            ))}
        </div>
      )}
      {section === "licences" && (
        <>
          {rows.slice(page * 10, page * 10 + 10).map((row) => (
            <LicenceEditor key={row.id} row={row} packages={data.packages} />
          ))}
          <div className="flex flex-wrap items-center gap-3">
            <button
              className={button}
              disabled={!page}
              onClick={() => setPage(page - 1)}
            >
              Previous
            </button>
            <span>
              {rows.length} results · Page {page + 1}
            </span>
            <button
              className={button}
              disabled={(page + 1) * 10 >= rows.length}
              onClick={() => setPage(page + 1)}
            >
              Next
            </button>
          </div>
        </>
      )}
      {section === "settings" && (
        <div className="max-w-3xl space-y-4">
          <section className={card}>
            <div className="flex items-start gap-4">
              <MessageCircle aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-[#0055FE]" strokeWidth={1.8} />
              <div>
                <h2 className={heading}>WhatsApp service contact</h2>
                <p className="mt-1 text-slate-500">
                  Shown on the staff sign-in page and the public support link.
                  Include the country code.
                </p>
              </div>
            </div>
            <form
              key={data.contact.whatsappNumber}
              onSubmit={(event) =>
                save({
                  method: "put",
                  url: base + "settings/contact/",
                  data: values(event),
                })
              }
            >
              <label className="block">
                WhatsApp number
                <input
                  className={field}
                  name="whatsappNumber"
                  type="tel"
                  maxLength={40}
                  defaultValue={data.contact.whatsappNumber}
                />
              </label>
              <div className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <p className="text-xs text-slate-500">
                  Leave blank to use the server's contact, if it has one.
                </p>
                <button className={primary} disabled={busy}>
                  {busy ? "Saving…" : "Save settings"}
                </button>
              </div>
            </form>
            {message}
          </section>
          <section className="rounded-[6px] border border-slate-200 bg-white px-5 py-4">
            <p className="text-xs font-medium text-slate-500">Contact in use</p>
            <p className="mt-1.5 text-sm font-semibold text-slate-800">
              {data.contact.effectiveWhatsappNumber || "No contact is set. Add a number above."}
            </p>
          </section>
          <section className={card}>
            <h2 className={heading}>Administration history</h2>
            {!data.events.length && <p>No changes recorded.</p>}
            {data.events.map((e, i) => (
              <div className="border-t border-slate-100 pt-3" key={i}>
                <p className="font-medium">
                  {[e.action, e.restaurant__resturent_name].filter(Boolean).join(" · ")}
                </p>
                <p className="text-xs text-slate-500">
                  {e.actor__email} · {new Date(e.created_at).toLocaleString()}
                </p>
                <p className="text-slate-600">{changes(e.before, e.after)}</p>
              </div>
            ))}
          </section>
        </div>
      )}
    </div>
  );
}
