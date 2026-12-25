import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import axios from "@/lib/axios";
import { useRole } from "@/hooks/useRole";
import { errorText } from "../restaurant/tableService";
import { getDefaultDateRange } from "./store";
import { GroupedBars, HorizontalRevenueChart } from "./components";

type Location = { id: number; name: string; currency: string; paid: string; orders: number; activeStaff: number };
const reportPath = "/owners/location-performance/";

export default function ScreenMultiLocationReports() {
  const { userInfo } = useRole();
  const defaultRange = getDefaultDateRange();
  const [range, setRange] = useState({ start: defaultRange.startDate, end: defaultRange.endDate });
  const [exportError, setExportError] = useState("");
  const report = useQuery({
    queryKey: ["location-performance", userInfo?.id, range],
    queryFn: async ({ signal }) => (await axios.get<Location[]>(reportPath, { params: range, signal })).data,
    enabled: Boolean(userInfo?.id),
  });

  function filter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    setRange({ start: String(fields.get("start")), end: String(fields.get("end")) });
  }

  async function download() {
    setExportError("");
    try {
      const { data } = await axios.get<Blob>(reportPath, { params: { ...range, download: "csv" }, responseType: "blob" });
      const url = URL.createObjectURL(data);
      const link = document.createElement("a");
      link.href = url;
      link.download = "location-performance.csv";
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch {
      setExportError("The report could not be downloaded.");
    }
  }

  const totals = new Map<string, number>();
  for (const row of report.data ?? []) totals.set(row.currency, (totals.get(row.currency) ?? 0) + Number(row.paid));

  return <div className="space-y-5">
    <section className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5">
      <h1 className="text-lg font-semibold text-slate-900">Location performance</h1>
      <p className="text-sm text-slate-600">Recorded payments by local order date. Staff counts reflect current assignments.</p>
      <form className="flex flex-wrap items-end gap-3" onSubmit={filter}>
        <label className="text-sm">Start date<input name="start" type="date" required defaultValue={range.start} className="mt-1 block rounded-lg border border-slate-200 p-2" /></label>
        <label className="text-sm">End date<input name="end" type="date" required defaultValue={range.end} className="mt-1 block rounded-lg border border-slate-200 p-2" /></label>
        <button className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white">Apply dates</button>
        <button type="button" disabled={!report.data?.length} onClick={() => void download()} className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-semibold disabled:opacity-50">Export CSV</button>
      </form>
      {report.isPending && <p role="status">Loading location performance…</p>}
      {(report.error || exportError) && <p role="alert" className="text-sm text-red-800">{exportError || errorText(report.error)}</p>}
    </section>
    {report.data && <section className="overflow-x-auto rounded-2xl border border-slate-200 bg-white p-5">
      {report.data.length ? <>
        <div className="mb-4 flex flex-wrap gap-4 text-sm font-semibold">{[...totals].map(([currency, total]) => <p key={currency}>{currency} {total.toFixed(2)}</p>)}</div>
        <table className="w-full text-left text-sm">
          <thead><tr className="border-b border-slate-200">{["Location", "Recorded payments", "Orders with payments", "Active staff"].map(label => <th className="p-3" key={label}>{label}</th>)}</tr></thead>
          <tbody>{report.data.map(row => <tr className="border-b border-slate-100" key={row.id}>
            <th scope="row" className="p-3 font-medium">{row.name}</th>
            <td className="p-3">{row.currency} {Number(row.paid).toFixed(2)}</td>
            <td className="p-3">{row.orders}</td><td className="p-3">{row.activeStaff}</td>
          </tr>)}</tbody>
        </table>
      </> : <p>No locations are available to report.</p>}
    </section>}
    {[...totals.keys()].map(currency => {
      const rows = (report.data ?? []).filter(row => row.currency === currency).map(row => ({
        location_id: String(row.id), location_name: row.name, revenue: Number(row.paid), orders: row.orders,
      }));
      return <section key={currency} aria-label={`Location charts in ${currency}`} className="grid gap-4 xl:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 bg-white p-5">
          <h2 className="mb-4 text-sm font-semibold">Recorded payments by location · {currency}</h2>
          <HorizontalRevenueChart rows={rows} currency={currency} />
        </div>
        <GroupedBars rows={rows} />
      </section>;
    })}
  </div>;
}
