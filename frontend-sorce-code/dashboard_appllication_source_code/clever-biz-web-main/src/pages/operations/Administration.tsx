import { Billing } from "./Billing";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import axios from "@/lib/axios";
import { errorText } from "../restaurant/tableService";
import {
  button,
  card,
  field,
  grid,
  heading,
  primary,
  useWrite,
  values,
  type Licence,
} from "./common";

const base = "/owners/administration/";
const regions = { UAE: "AED", UK: "GBP", Ireland: "EUR" };
const priceFields = {
  monthly: "Monthly",
  yearlyPerMonth: "Monthly on annual plan",
  setupHardware: "Hardware setup",
};
type Package = {
  key: string;
  name: string;
  description: string;
  prices: Record<string, Record<string, string>>;
  includes_inventory: boolean;
};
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
  events: {
    action: string;
    created_at: string;
    actor__email: string;
    restaurant__resturent_name: string;
    before: Record<string, unknown>;
    after: Record<string, unknown>;
  }[];
};

function PackageEditor({ item }: { item: Package }) {
  const { save, busy, message } = useWrite();
  return (
    <form
      className={card}
      onSubmit={(e) => {
        const { name, description, ...input } = values(e);
        const prices = Object.fromEntries(
          Object.keys(regions).map((region) => [
            region,
            Object.fromEntries(
              Object.keys(priceFields).map((k) => [k, input[region + k]]),
            ),
          ]),
        );
        save({
          method: "put",
          url: base + "packages/" + item.key + "/",
          data: { name, description, prices },
        });
      }}
    >
      <h2 className={heading}>{item.key}</h2>
      <label className="block">
        Display name
        <input
          className={field}
          name="name"
          required
          maxLength={60}
          defaultValue={item.name}
        />
      </label>
      <label className="block">
        Description
        <input
          className={field}
          name="description"
          required
          maxLength={250}
          defaultValue={item.description}
        />
      </label>
      {Object.entries(regions).map(([region, currency]) => (
        <fieldset
          key={region}
          className="min-w-0 space-y-2 border-t border-slate-200 pt-3"
        >
          <legend className="pr-3 font-semibold">
            {region} · {currency}
          </legend>
          <div className="grid gap-3 md:grid-cols-3">
            {Object.entries(priceFields).map(([key, label]) => (
              <label
                className="flex min-w-0 flex-col justify-end text-sm"
                key={key}
              >
                {label}
                <input
                  className={field}
                  type="number"
                  min="0"
                  step=".01"
                  name={region + key}
                  required
                  defaultValue={item.prices[region][key]}
                />
              </label>
            ))}
          </div>
        </fieldset>
      ))}
      <button disabled={busy} className={primary}>
        Save {item.key}
      </button>
      {message}
    </form>
  );
}

const coreFeatures = [
  "QR ordering",
  "Table Service",
  "Kitchen and bar screens",
  "Cashier",
  "Menu and tables",
  "Staff and attendance",
  "CRM",
  "Basic reports",
];

function FeatureMatrix({ packages }: { packages: Package[] }) {
  const included = (value: boolean) => (value ? "Included" : "Not included");
  return (
    <section className={card}>
      <h2 className={heading}>What each plan includes</h2>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[420px] text-left text-sm">
          <thead>
            <tr>
              <th className="py-2 pr-4">Feature</th>
              {packages.map((p) => (
                <th className="py-2 pr-4" key={p.key}>
                  {p.name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {coreFeatures.map((name) => (
              <tr className="border-t border-slate-100" key={name}>
                <td className="py-2 pr-4">{name}</td>
                {packages.map((p) => (
                  <td className="py-2 pr-4" key={p.key}>
                    {included(true)}
                  </td>
                ))}
              </tr>
            ))}
            <tr className="border-t border-slate-100 font-semibold">
              <td className="py-2 pr-4">Inventory and Recipes</td>
              {packages.map((p) => (
                <td
                  className={`py-2 pr-4 ${p.includes_inventory ? "text-emerald-700" : "text-slate-500"}`}
                  key={p.key}
                >
                  {included(p.includes_inventory)}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
    </section>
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
    <section className={card}>
      <h2 className={heading}>Inventory health</h2>
      <p className="text-sm text-slate-600">
        Restaurants whose plan includes Inventory and Recipes. Coverage below
        95%, negative stock or a failed check means the restaurant's numbers
        need attention.
      </p>
      {!query.data.length && <p>No restaurant has this plan yet.</p>}
      {query.data.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[980px] text-left text-sm [overflow-wrap:normal]">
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
                  <td className="py-3 pr-4 font-semibold">{row.name}</td>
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
  const [inventory, setInventory] = useState(row.inventory);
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
        {row.name} · #{row.id} · {row.status.replace("_", " ")}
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
        <fieldset className="border-t border-slate-200 pt-3">
          <legend className="pr-3 font-semibold">Modules</legend>
          <label
            className={`flex items-center justify-between gap-4 ${includes ? "" : "text-slate-500"}`}
          >
            <span>
              Inventory and Recipes
              <span className="block text-sm text-slate-500">
                {!includes
                  ? "Not in this plan"
                  : row.includesInventory && row.inventory
                    ? trackingLabels[row.tracking] +
                      (row.trackingStartedAt
                        ? ` since ${new Date(row.trackingStartedAt).toLocaleDateString()}`
                        : "")
                    : "Records are kept while this is off"}
              </span>
            </span>
            <input
              type="checkbox"
              role="switch"
              className="h-5 w-5 accent-blue-600"
              checked={includes && inventory}
              disabled={!includes}
              onChange={(e) => setInventory(e.target.checked)}
            />
          </label>
        </fieldset>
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
    </details>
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
    <div className="mx-auto max-w-6xl space-y-4">
      {section === "packages" && (
        <>
          <FeatureMatrix packages={data.packages} />
          {data.packages.map((p) => (
            <PackageEditor item={p} key={p.key} />
          ))}
        </>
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
        <section className={card}>
          <form
            key={data.contact.whatsappNumber}
            className="space-y-3"
            onSubmit={(event) =>
              save({
                method: "put",
                url: base + "settings/contact/",
                data: values(event),
              })
            }
          >
            <h2 className={heading}>Support contact</h2>
            <label className="block">
              WhatsApp number with country code
              <input
                className={field}
                name="whatsappNumber"
                type="tel"
                maxLength={40}
                defaultValue={data.contact.whatsappNumber}
              />
            </label>
            <p>
              Staff sign-in and public support link ·{" "}
              {data.contact.effectiveWhatsappNumber || "Unconfigured"}
            </p>
            <button className={primary} disabled={busy}>
              Save contact
            </button>
          </form>
          {message}
          <h2 className={heading}>Administration history</h2>
          {!data.events.length && <p>No changes recorded.</p>}
          {data.events.map((e, i) => (
            <p className="border-t border-slate-100 pt-3" key={i}>
              {e.action} · {e.restaurant__resturent_name} {e.actor__email} ·{" "}
              {new Date(e.created_at).toLocaleString()}
              <span className="block text-sm text-slate-500">
                {changes(e.before, e.after)}
              </span>
            </p>
          ))}
        </section>
      )}
    </div>
  );
}
