import type { Licence } from "./common";

export function Billing({ row }: { row: Licence }) {
  return (
    <div className="space-y-1 text-sm text-slate-600">
      <p>
        {row.package} · {row.status.replace("_", " ")}{" "}
        {row.end && <span className="whitespace-nowrap">· ends {row.end}</span>}
      </p>
      <p>
        {row.currency} {row.amount} · {row.frequency.replace("_", " ")}{" "}
        {row.due && <span className="whitespace-nowrap">· due {row.due}</span>}
        {row.overdue && <strong className="ml-2 text-red-700">Overdue</strong>}
      </p>
    </div>
  );
}
