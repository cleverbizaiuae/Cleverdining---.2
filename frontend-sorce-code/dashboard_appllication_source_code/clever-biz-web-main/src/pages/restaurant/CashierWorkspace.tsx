import { useRef, useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router";
import axios from "@/lib/axios";
import { CASHIER_DASHBOARD_PATHS, getStaffLoginPath } from "@/lib/auth";
import { useRole } from "@/hooks/useRole";
import type { Adjustment, Refund } from "../operations/Refunds";
import { errorText, useOnline } from "./tableService";

type Portal = "ts" | "qr";
type Shift = {
  totals: Record<string, string>;
  openedAt: string;
  closedAt: string | null;
  closingNote: string;
  id: number;
  expectedCash: string;
  openingCash: string;
  countedCash: string | null;
  variance: string | null;
};
type Bill = {
  canVoid?: boolean;
  count?: number;
  split?: string;
  lines?: { id: number; name: string; quantity: number; amount: string }[];
  id: string;
  table: string;
  station: string;
  total: string;
  paid: string;
};
type Entry = {
  id: number;
  kind: string;
  table: string;
  amount: string;
  tendered: string | null;
  remaining: string | null;
  change: string | null;
  reference: string;
  createdAt: string;
};
type Till = {
  adjustments: Adjustment[];
  history: Entry[];
  refunds: Refund[];
  device: { terminal: string; paper: string };
  both: boolean;
  restaurant: string;
  currency: string;
  shift: Shift | null;
  lastShift: Shift | null;
  orders: Bill[];
  entries: Entry[];
};

const panel =
  "min-w-0 [overflow-wrap:anywhere] space-y-4 rounded-xl border border-slate-200 bg-white p-4 sm:p-5";
const field =
  "mt-1 block min-w-0 w-full rounded-lg border border-slate-300 bg-white px-3 py-2";
const button =
  "min-h-11 rounded-lg border border-slate-300 bg-white px-4 py-2 font-semibold";
const primary =
  "min-h-11 rounded-lg bg-[#0055FE] px-4 py-2 font-semibold text-white disabled:opacity-50";
const labels: Record<string, string> = {
  refund: "Cash refund",
  reversal: "Card reversal",
  cash: "Cash payment",
  card: "Card terminal payment",
  in: "Cash in",
  out: "Cash out",
  drop: "Cash drop",
  no_sale: "No sale",
};

function AdjustmentRequest({
  bill,
  disabled,
  submit,
}: {
  bill: Bill;
  disabled: boolean;
  submit: (event: FormEvent<HTMLFormElement>) => void;
}) {
  const [kind, setKind] = useState("discount");
  return (
    <details className="mt-3">
      <summary className="cursor-pointer font-semibold text-blue-700">
        Request adjustment
      </summary>
      <form className="mt-3 grid gap-3" onSubmit={submit}>
        <label>
          Adjustment
          <select
            aria-label="Adjustment"
            className={field}
            name="kind"
            value={kind}
            onChange={(event) => setKind(event.target.value)}
          >
            <option value="discount">Discount</option>
            {bill.canVoid && <option value="void">Void bill</option>}
          </select>
        </label>
        {kind === "discount" && (
          <label>
            Discount amount
            <input
              className={field}
              type="number"
              min=".01"
              step=".01"
              name="amount"
              required
            />
          </label>
        )}
        <label>
          Adjustment reason
          <input className={field} name="reason" maxLength={300} required />
        </label>
        <button className={button} disabled={disabled}>
          Send for review
        </button>
      </form>
    </details>
  );
}

export default function CashierWorkspace({ portal }: { portal: Portal }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { userInfo, clearUserData } = useRole();
  const online = useOnline();
  const path = `/api/staff/cashier/${portal}/`;
  const key = ["cashier-till", portal, userInfo?.id];
  const till = useQuery({
    queryKey: key,
    queryFn: async ({ signal }) =>
      (await axios.get<Till>(path, { signal })).data,
    refetchInterval: online ? 5000 : false,
    enabled: Boolean(userInfo?.id),
    retry: false,
  });
  const [selected, setSelected] = useState<Bill>();
  const [provider, setProvider] = useState("cash");
  const [movement, setMovement] = useState("in");
  const [receipt, setReceipt] = useState<Entry>();
  const [feedback, setFeedback] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const lastAttempt = useRef<{ payload: string; id: string }>(null);
  const data = till.data;
  const [lookup, setLookup] = useState("");
  const searchTerm = lookup.trim();
  const receiptSearch = useQuery({
    queryKey: [...key, "receipts", searchTerm],
    queryFn: async ({ signal }) =>
      (
        await axios.get<Entry[]>(path, {
          signal,
          params: { receipt: searchTerm },
        })
      ).data,
    enabled: Boolean(searchTerm && data?.shift && online),
    retry: false,
  });
  const history = searchTerm
    ? (receiptSearch.data ?? [])
    : (data?.history ?? []);
  const [report, setReport] = useState<Shift>();
  const activeBill = data?.orders.find(
    (b) => b.id === selected?.id && Number(b.total) > Number(b.paid),
  );
  const [mode, setMode] = useState("custom");
  const [count, setCount] = useState(2);
  const [lines, setLines] = useState<number[]>([]);
  const splitMode =
    activeBill?.split === "evenly"
      ? "equal"
      : activeBill?.split === "my_items"
        ? "items"
        : activeBill?.split === "full_bill"
          ? "custom"
          : mode;
  const split = {
    mode: splitMode,
    count:
      activeBill?.count && activeBill.split === "evenly"
        ? activeBill.count
        : count,
    lines,
  };
  const quote = useQuery({
    queryKey: [
      "cashier-till",
      portal,
      userInfo?.id,
      "quote",
      activeBill?.id,
      activeBill?.paid,
      split,
    ],
    queryFn: async ({ signal }) =>
      (
        await axios.post<{ amount: string }>(
          path + "quote/",
          { orderId: activeBill?.id, ...split },
          { signal },
        )
      ).data,
    enabled:
      !!activeBill &&
      portal === "qr" &&
      (splitMode === "equal" || (splitMode === "items" && lines.length > 0)),
    retry: false,
  });
  const disabled = busy || !online || till.isError;
  const amount = (value: string | number) =>
    `${data?.currency ?? ""} ${Number(value).toFixed(2)}`.trim();

  const post =
    (action: string, extra: Record<string, unknown> = {}) =>
    async (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (pending.current || disabled) return;
      const form = event.currentTarget;
      const values = { ...Object.fromEntries(new FormData(form)), ...extra };
      const payload = JSON.stringify([action, values]);
      if (action === "payment" || action === "movement") {
        if (lastAttempt.current?.payload !== payload)
          lastAttempt.current = { payload, id: crypto.randomUUID() };
        Object.assign(values, { requestId: lastAttempt.current.id });
      }
      pending.current = true;
      setBusy(true);
      setError("");
      setFeedback("");
      try {
        const response = await axios.post<Entry>(`${path}${action}/`, values);
        lastAttempt.current = null;
        if (action === "payment" || action === "payout") {
          setReport(undefined);
          setReceipt(response.data);
          setSelected(undefined);
        }
        if (action === "close") {
          setReceipt(undefined);
          setLookup("");
          setSelected(undefined);
          setReport(undefined);
        }
        if (action !== "device") form.reset();
        setFeedback(
          {
            refund: "Sent for manager approval.",
            adjust: "Adjustment sent for manager approval.",
            payout: "Refund recorded.",
            device: "Device preferences saved.",
            open: "Shift opened.",
            close: "Shift closed.",
            payment: "Payment recorded.",
            movement: "Till movement recorded.",
          }[action] ?? "",
        );
        await queryClient.invalidateQueries({ queryKey: key });
      } catch (failure) {
        setError(errorText(failure));
      } finally {
        pending.current = false;
        setBusy(false);
      }
    };

  const logout = () => {
    queryClient.removeQueries({ queryKey: ["cashier-till"] });
    clearUserData();
    navigate(getStaffLoginPath(), { replace: true });
  };

  return (
    <main className="mx-auto min-h-full max-w-7xl space-y-5 bg-slate-50 p-4 text-slate-900 sm:p-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <p className="text-sm text-slate-600">{data?.restaurant}</p>
          <h1 className="text-2xl font-bold">
            Cashier · {portal === "ts" ? "Table Service" : "QR"}
          </h1>
        </div>
        <nav aria-label="Cashier portals" className="flex flex-wrap gap-2">
          {(data?.both || till.isError) && (
            <Link
              className={button}
              to={CASHIER_DASHBOARD_PATHS[portal === "ts" ? "qr" : "ts"]}
              onClick={() => {
                setSelected(undefined);
                setReceipt(undefined);
                setReport(undefined);
                setLookup("");
                setError("");
                setFeedback("");
              }}
            >
              {portal === "ts" ? "QR cashier" : "Table Service cashier"}
            </Link>
          )}
          <button className={button} type="button" onClick={logout}>
            Log out
          </button>
        </nav>
      </header>
      {till.isPending && <p role="status">Loading till…</p>}
      {!online && (
        <p role="status">
          Connection lost. The till will reconnect automatically.
        </p>
      )}
      {(error || till.isError) && (
        <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800">
          {error || errorText(till.error)}
        </p>
      )}
      {feedback && (
        <p role="status" className="rounded-lg bg-emerald-50 p-3">
          {feedback}
        </p>
      )}
      {data && !till.isError && (
        <>
          {!data.shift ? (
            <section className={panel}>
              <h2 className="text-lg font-semibold">Open shift</h2>
              <form className="grid gap-4 sm:max-w-lg" onSubmit={post("open")}>
                <label>
                  Opening cash
                  <input
                    className={field}
                    name="openingCash"
                    type="number"
                    min="0"
                    step="0.01"
                    required
                  />
                </label>
                <label>
                  Till passcode
                  <input
                    className={field}
                    name="passcode"
                    type="password"
                    inputMode="numeric"
                    pattern="[0-9]{6,10}"
                    autoComplete="off"
                    required
                  />
                </label>
                <button className={primary} disabled={disabled}>
                  Open shift
                </button>
              </form>
              {data.lastShift && (
                <p>
                  Last shift · Expected {amount(data.lastShift.expectedCash)} ·
                  Counted {amount(data.lastShift.countedCash ?? 0)} · Variance{" "}
                  {amount(data.lastShift.variance ?? 0)}
                </p>
              )}
            </section>
          ) : (
            <>
              <section className={panel}>
                <h2 className="text-lg font-semibold">Open bills</h2>
                <p>
                  Expected cash in till{" "}
                  <strong>{amount(data.shift.expectedCash)}</strong>
                </p>
                {data.adjustments.map((a) => (
                  <p key={a.id} className="text-sm">
                    Order #{a.order} · {a.kind} {amount(a.amount)} · {a.status}
                  </p>
                ))}
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  {data.orders
                    .filter((bill) => Number(bill.total) > Number(bill.paid))
                    .map((bill) => (
                      <article
                        className="rounded-lg border border-slate-200 p-4"
                        key={bill.id}
                      >
                        <h3 className="font-semibold">
                          {bill.table} · #{bill.id.slice(0, 8)}
                          {bill.station && ` · ${bill.station}`}
                        </h3>
                        <p>
                          {amount(Number(bill.total) - Number(bill.paid))} due
                        </p>
                        <button
                          className={`${button} mt-3`}
                          type="button"
                          onClick={() => {
                            setSelected(bill);
                            setProvider("cash");
                            setLines([]);
                            setMode("custom");
                            setCount(2);
                          }}
                        >
                          Take payment
                        </button>
                        {portal === "qr" &&
                          !Number(bill.paid) &&
                          !data.adjustments.some(
                            (a) =>
                              String(a.order) === bill.id &&
                              a.status === "pending",
                          ) && (
                            <AdjustmentRequest
                              bill={bill}
                              disabled={disabled}
                              submit={post("adjust", { orderId: bill.id })}
                            />
                          )}
                      </article>
                    ))}
                </div>
                {!data.orders.some(
                  (bill) => Number(bill.total) > Number(bill.paid),
                ) && <p>No outstanding bills.</p>}
                {selected && activeBill && (
                  <form
                    key={activeBill.id + activeBill.paid + activeBill.total}
                    className="grid gap-3 rounded-lg bg-slate-50 p-4 sm:max-w-lg"
                    onSubmit={post("payment", {
                      orderId: selected.id,
                      ...split,
                    })}
                  >
                    <h3 className="font-semibold">
                      Payment · {selected.table}
                    </h3>
                    {portal === "qr" && (
                      <>
                        <label>
                          Split method
                          <select
                            aria-label="Split method"
                            className={field}
                            value={splitMode}
                            disabled={!!activeBill.split}
                            onChange={(e) => {
                              setMode(e.target.value);
                              setLines([]);
                            }}
                          >
                            <option value="custom">
                              Full or custom amount
                            </option>
                            <option value="equal">Equal shares</option>
                            {!!activeBill.lines?.length && (
                              <option value="items">Selected items</option>
                            )}
                          </select>
                        </label>
                        {splitMode === "equal" && (
                          <label>
                            Guests
                            <select
                              aria-label="Guests"
                              className={field}
                              disabled={!!activeBill.split}
                              value={split.count}
                              onChange={(e) => setCount(Number(e.target.value))}
                            >
                              {Array.from({ length: 99 }, (_, i) => (
                                <option key={i} value={i + 2}>
                                  {i + 2}
                                </option>
                              ))}
                            </select>
                          </label>
                        )}
                        {splitMode === "items" &&
                          activeBill.lines?.map((line) => (
                            <label key={line.id}>
                              <input
                                type="checkbox"
                                checked={lines.includes(line.id)}
                                onChange={(e) =>
                                  setLines(
                                    e.target.checked
                                      ? [...lines, line.id]
                                      : lines.filter((id) => id !== line.id),
                                  )
                                }
                              />{" "}
                              {line.quantity} × {line.name} ·{" "}
                              {amount(line.amount)}
                            </label>
                          ))}
                        {splitMode !== "custom" && quote.isError && (
                          <p role="alert">{errorText(quote.error)}</p>
                        )}
                      </>
                    )}
                    {splitMode !== "custom" ? (
                      <label>
                        Amount
                        <input
                          className={field}
                          name="amount"
                          readOnly
                          value={quote.data?.amount ?? ""}
                          placeholder="Choose a share"
                        />
                      </label>
                    ) : (
                      <label>
                        Amount
                        <input
                          className={field}
                          name="amount"
                          type="number"
                          min="0.01"
                          step="0.01"
                          required
                          max={(
                            Number(activeBill.total) - Number(activeBill.paid)
                          ).toFixed(2)}
                          defaultValue={(
                            Number(activeBill.total) - Number(activeBill.paid)
                          ).toFixed(2)}
                        />
                      </label>
                    )}
                    <label>
                      Method
                      <select
                        aria-label="Method"
                        className={field}
                        name="provider"
                        value={provider}
                        onChange={(event) => setProvider(event.target.value)}
                      >
                        <option value="cash">Cash</option>
                        <option value="card">
                          Card already paid on terminal
                        </option>
                      </select>
                    </label>
                    {provider === "cash" ? (
                      <label>
                        Cash tendered
                        <input
                          className={field}
                          name="cashTendered"
                          type="number"
                          min="0.01"
                          step="0.01"
                          required
                        />
                      </label>
                    ) : (
                      <label>
                        Terminal receipt reference
                        <input
                          className={field}
                          name="reference"
                          maxLength={150}
                          required
                        />
                      </label>
                    )}
                    <div className="flex gap-2">
                      <button
                        className={primary}
                        disabled={
                          disabled ||
                          (splitMode !== "custom" &&
                            (!quote.data || quote.isFetching || quote.isError))
                        }
                      >
                        Record payment
                      </button>
                      <button
                        className={button}
                        type="button"
                        onClick={() => setSelected(undefined)}
                      >
                        Cancel
                      </button>
                    </div>
                  </form>
                )}
              </section>
              <div className="grid gap-4 md:grid-cols-2">
                <section className={panel}>
                  <h2 className="text-lg font-semibold">Till movement</h2>
                  <form
                    className="grid gap-3"
                    onSubmit={post(
                      "movement",
                      movement === "no_sale" ? { amount: "0" } : {},
                    )}
                  >
                    <label>
                      Type
                      <select
                        aria-label="Type"
                        className={field}
                        name="kind"
                        value={movement}
                        onChange={(event) => setMovement(event.target.value)}
                      >
                        <option value="in">Cash in</option>
                        <option value="out">Cash out</option>
                        <option value="drop">Cash drop</option>
                        <option value="no_sale">No sale</option>
                      </select>
                    </label>
                    {movement !== "no_sale" && (
                      <label>
                        Movement amount
                        <input
                          className={field}
                          type="number"
                          name="amount"
                          min="0.01"
                          step="0.01"
                          required
                        />
                      </label>
                    )}
                    <label>
                      Reason
                      <input
                        className={field}
                        name="note"
                        maxLength={400}
                        required
                      />
                    </label>
                    <button className={primary} disabled={disabled}>
                      Record movement
                    </button>
                  </form>
                </section>
                <section className={panel}>
                  <h2 className="text-lg font-semibold">Close shift</h2>
                  <form className="grid gap-3" onSubmit={post("close")}>
                    <label>
                      Counted cash
                      <input
                        className={field}
                        name="countedCash"
                        type="number"
                        min="0"
                        step="0.01"
                        required
                      />
                    </label>
                    <label>
                      Variance note
                      <input className={field} name="note" maxLength={400} />
                    </label>
                    <button className={primary} disabled={disabled}>
                      Close shift
                    </button>
                  </form>
                </section>
              </div>
            </>
          )}
          <div className="flex flex-wrap gap-2">
            {data.shift && (
              <button
                className={button}
                onClick={() => {
                  setReceipt(undefined);
                  setReport(data.shift!);
                }}
              >
                X report
              </button>
            )}
            {data.lastShift && (
              <button
                className={button}
                onClick={() => {
                  setReceipt(undefined);
                  setReport(data.lastShift!);
                }}
              >
                Z report
              </button>
            )}
          </div>
          {report && (
            <section className={panel}>
              <div className="flex flex-wrap gap-2 print:hidden">
                <button className={button} onClick={() => window.print()}>
                  Print report
                </button>
                <button className={button} onClick={() => setReport(undefined)}>
                  Close report
                </button>
              </div>
              <div id="cashier-print-receipt">
                <h2 className="text-lg font-semibold">
                  {report.closedAt ? "Z" : "X"} report · Shift {report.id}
                </h2>
                <p>
                  {data.restaurant} · {portal.toUpperCase()} ·{" "}
                  {new Date(report.openedAt).toLocaleString()}
                </p>
                <p>Opening {amount(report.openingCash)}</p>
                {Object.entries(report.totals).map(([kind, total]) => (
                  <p key={kind}>
                    {labels[kind]} · {amount(total)}
                  </p>
                ))}
                <p>Expected {amount(report.expectedCash)}</p>
                {report.closedAt && (
                  <p>
                    Closed {new Date(report.closedAt).toLocaleString()} ·
                    Counted {amount(report.countedCash!)} · Variance{" "}
                    {amount(report.variance!)} · {report.closingNote}
                  </p>
                )}
              </div>
            </section>
          )}
          {data.shift && (
            <>
              <details className={panel}>
                <summary className="cursor-pointer font-semibold">
                  Receipt and terminal settings
                </summary>
                <form
                  className="grid gap-3 sm:max-w-md"
                  key={data.device.terminal + data.device.paper}
                  onSubmit={post("device")}
                >
                  <label>
                    Terminal label
                    <input
                      className={field}
                      name="terminal"
                      defaultValue={data.device.terminal}
                      maxLength={80}
                    />
                  </label>
                  <label>
                    Paper width
                    <select
                      className={field}
                      name="paper"
                      defaultValue={data.device.paper}
                    >
                      <option value="auto">Browser default</option>
                      <option>58mm</option>
                      <option>80mm</option>
                    </select>
                  </label>
                  <p className="text-sm">
                    Browser printing only. Terminal transactions must be
                    completed separately.
                  </p>
                  <button className={primary} disabled={disabled}>
                    Save preferences
                  </button>
                </form>
              </details>
              <section className={panel}>
                <h2 className="text-lg font-semibold">Refunds</h2>
                {data.refunds.map((r) => (
                  <div key={r.id} className="space-y-2 border-t pt-3">
                    <p>
                      Receipt {r.receipt} · {amount(r.amount)} · {r.status} ·{" "}
                      {r.reason}
                    </p>
                    {r.status === "approved" && (
                      <form
                        className="grid gap-2 sm:max-w-md"
                        onSubmit={post("payout", { id: String(r.id) })}
                      >
                        {r.kind === "card" && (
                          <label>
                            Terminal reversal reference
                            <input
                              className={field}
                              name="reference"
                              required
                              maxLength={150}
                            />
                          </label>
                        )}
                        <label>
                          <input type="checkbox" required />{" "}
                          {r.kind === "cash"
                            ? "Cash returned to guest"
                            : "Reversal completed on terminal"}
                        </label>
                        <button disabled={disabled} className={primary}>
                          Confirm refund
                        </button>
                      </form>
                    )}
                  </div>
                ))}
                <details className="space-y-3">
                  <summary className="cursor-pointer font-semibold text-blue-700">
                    Receipt history and refund requests
                  </summary>
                  <input
                    aria-label="Find receipt"
                    className={field}
                    placeholder="Receipt ID or table"
                    maxLength={120}
                    type="search"
                    value={lookup}
                    onChange={(e) => setLookup(e.target.value)}
                  />
                  {searchTerm && receiptSearch.isError ? (
                    <p role="alert">{errorText(receiptSearch.error)}</p>
                  ) : searchTerm && receiptSearch.isPending ? (
                    <p role="status">Searching receipts…</p>
                  ) : history.length === 0 ? (
                    <p role="status">No matching receipts.</p>
                  ) : history.length === 200 ? (
                    <p>
                      Showing up to 200 receipts. Enter a receipt ID to find an
                      older payment.
                    </p>
                  ) : null}
                  {history.map((r) => (
                    <div className="space-y-2 border-t pt-3" key={r.id}>
                      <p>
                        Receipt {r.id} · {r.table} · {amount(r.amount)} ·{" "}
                        {labels[r.kind]} ·{" "}
                        {new Date(r.createdAt).toLocaleString()}
                      </p>
                      <button
                        className={button}
                        onClick={() => {
                          setReport(undefined);
                          setReceipt(r);
                        }}
                      >
                        Reprint {r.id}
                      </button>
                      {!data.refunds.some(
                        (a) => a.receipt === r.id && a.status !== "rejected",
                      ) && (
                        <form
                          className="grid items-end gap-2 sm:grid-cols-[1fr_auto]"
                          onSubmit={post("refund", { receipt: String(r.id) })}
                        >
                          <label>
                            Reason for refund
                            <input
                              className={field}
                              name="reason"
                              required
                              maxLength={300}
                            />
                          </label>
                          <button disabled={disabled} className={button}>
                            Request refund
                          </button>
                        </form>
                      )}
                    </div>
                  ))}
                </details>
              </section>
            </>
          )}
          {receipt && (
            <section aria-label="Receipt" className={panel}>
              <div className="print:hidden flex flex-wrap gap-2">
                <button
                  className={button}
                  type="button"
                  onClick={() => window.print()}
                >
                  Print receipt
                </button>
                <button
                  className={button}
                  type="button"
                  onClick={() => setReceipt(undefined)}
                >
                  Close receipt
                </button>
              </div>
              <div id="cashier-print-receipt">
                <h2 className="text-lg font-semibold">Receipt {receipt.id}</h2>
                <p>
                  {data.restaurant} · {receipt.table} ·{" "}
                  {new Date(receipt.createdAt).toLocaleString()}
                </p>
                <p>
                  {labels[receipt.kind]} · {amount(receipt.amount)}
                </p>
                {receipt.reference && <p>{receipt.reference}</p>}
                {data.device.terminal && <p>{data.device.terminal}</p>}
                {receipt.change !== null && (
                  <p>Change {amount(receipt.change)}</p>
                )}
                <p>Remaining {amount(receipt.remaining ?? 0)}</p>
              </div>
            </section>
          )}
          <section className={panel}>
            <h2 className="text-lg font-semibold">Shift activity</h2>
            {data.entries.map((entry) => (
              <div
                className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3"
                key={entry.id}
              >
                <span>
                  {labels[entry.kind]} · {amount(entry.amount)}{" "}
                  {entry.table && `· ${entry.table}`}
                </span>
                {entry.remaining !== null && (
                  <button
                    className={button}
                    type="button"
                    onClick={() => {
                      setReport(undefined);
                      setReceipt(entry);
                    }}
                  >
                    View receipt {entry.id}
                  </button>
                )}
              </div>
            ))}
            {!data.entries.length && <p>No till activity.</p>}
          </section>
        </>
      )}
      <style>{`@media print {
      body * { visibility: hidden; }
      #cashier-print-receipt, #cashier-print-receipt * { visibility: visible; }
      #cashier-print-receipt { position: absolute; top: 0; left: 0; padding: 3mm; width: ${data?.device.paper || "auto"}; overflow-wrap:anywhere; }
    }`}</style>
    </main>
  );
}
