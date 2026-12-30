import { useQuery } from "@tanstack/react-query";
import { useRole } from "@/hooks/useRole";
import axios from "@/lib/axios";
import { errorText } from "../restaurant/tableService";
import { button, card, heading, primary, useWrite } from "./common";

export type Adjustment = {
  id: number;
  order: number;
  kind: "discount" | "void";
  amount: string;
  total: string;
  restaurant: string;
  table: string;
  cashier: string;
  reason: string;
  currency: string;
  status: string;
};
export type Refund = {
  id: number;
  receipt: number;
  reason: string;
  status: string;
  table: string;
  portal: string;
  restaurant: string;
  cashier: string;
  amount: string;
  currency: string;
  kind: string;
  created: string;
  refund: number | null;
};
export default function Refunds() {
  const { userInfo } = useRole();
  const { save, busy, message } = useWrite();
  const path = "/owners/refunds/";
  const { data, error } = useQuery({
    queryKey: ["refunds", userInfo?.id],
    queryFn: async () => (await axios.get<Refund[]>(path)).data,
    refetchInterval: 5000,
    enabled: !!userInfo?.id,
  });
  const adjustments = useQuery({
    queryKey: ["refunds", userInfo?.id, "adjustments"],
    queryFn: async () =>
      (await axios.get<Adjustment[]>("/owners/adjustments/")).data,
    refetchInterval: 5000,
    enabled: !!userInfo?.id,
  });
  if (error) return <p role="alert">{errorText(error)}</p>;
  if (!data) return <p>Loading requests…</p>;
  return (
    <div className="space-y-4">
      <h2 className={heading}>Refund approvals</h2>
      <p>
        After approval the cashier must confirm the cash return or record a
        completed terminal reversal.
      </p>
      {message}
      {adjustments.error && <p role="alert">{errorText(adjustments.error)}</p>}
      {adjustments.data?.map((a) => (
        <article key={"adjustment-" + a.id} className={card}>
          <h3 className="font-semibold">
            QR order #{a.order} · {a.kind} · {a.status}
          </h3>
          <p>
            {a.restaurant} · {a.table} · {a.cashier}
          </p>
          <p>
            {a.currency} {a.amount} of {a.total} · {a.reason}
          </p>
          {a.status === "pending" && (
            <div className="flex flex-wrap gap-3">
              {["approved", "rejected"].map((decision) => (
                <button
                  key={decision}
                  className={decision === "approved" ? primary : button}
                  disabled={busy}
                  onClick={() =>
                    save({
                      method: "post",
                      url: "/owners/adjustments/" + a.id + "/",
                      data: { decision },
                    })
                  }
                >
                  {decision === "approved"
                    ? "Approve " + a.kind
                    : "Reject adjustment"}
                </button>
              ))}
            </div>
          )}
        </article>
      ))}
      {!data.length && <p className={card}>No refund requests.</p>}
      {data.map((r) => (
        <article className={card} key={r.id}>
          <h3 className="font-semibold">
            Receipt {r.receipt} · {r.currency} {r.amount} · {r.kind} ·{" "}
            {r.status}
          </h3>
          <p>
            {r.restaurant} · {r.portal === "ts" ? "Table Service" : "QR"} ·{" "}
            {r.table} · {r.cashier} · {new Date(r.created).toLocaleString()}
          </p>
          <p>{r.reason}</p>
          {r.status === "pending" && (
            <div className="flex flex-wrap gap-2">
              {["approved", "rejected"].map((decision) => (
                <button
                  key={decision}
                  disabled={busy}
                  className={decision === "approved" ? primary : button}
                  onClick={() =>
                    save({
                      method: "post",
                      url: path + r.id + "/",
                      data: { decision },
                    })
                  }
                >
                  {decision === "approved"
                    ? "Approve refund"
                    : "Reject request"}
                </button>
              ))}
            </div>
          )}
        </article>
      ))}
    </div>
  );
}
