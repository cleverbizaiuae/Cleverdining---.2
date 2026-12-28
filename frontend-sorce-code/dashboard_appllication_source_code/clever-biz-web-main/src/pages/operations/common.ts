import { createElement, useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import axios from "@/lib/axios";
import { errorText } from "../restaurant/tableService";

export const card =
  "min-w-0 space-y-4 rounded-[6px] border border-slate-200 bg-white p-5 text-sm sm:p-6 [overflow-wrap:anywhere]";
export const grid = "grid gap-4 sm:grid-cols-2 xl:grid-cols-3";
export const field =
  "mt-1 block w-full min-w-0 max-w-full min-h-10 rounded-[6px] border border-slate-200 bg-white px-3 py-2 text-sm font-normal text-slate-900 outline-none focus:border-[#0055FE] focus:ring-2 focus:ring-[#0055FE]/10";
export const button =
  "inline-flex min-h-9 items-center justify-center rounded-[6px] border border-slate-300 bg-white px-4 py-[7px] text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50";
export const primary =
  "inline-flex min-h-9 items-center justify-center rounded-[6px] bg-[#0055FE] px-4 py-[7px] text-sm font-medium text-white hover:bg-[#0047D1] disabled:opacity-50";
export const heading = "text-base font-semibold text-slate-900";

export const adminBase = "/owners/administration/";
export type Package = {
  key: string;
  name: string;
  description: string;
  prices: Record<string, Record<string, string>>;
  includes_inventory: boolean;
};
export type AuditEvent = {
  action: string;
  created_at: string;
  actor__email: string;
  restaurant__resturent_name: string;
  before: Record<string, unknown>;
  after: Record<string, unknown>;
};

export type Licence = {
  id: number;
  name: string;
  status: string;
  start: string;
  end: string | null;
  package: string;
  term: number;
  amount: string;
  currency: string;
  region: string;
  frequency: string;
  due: string | null;
  overdue: boolean;
  includesInventory: boolean;
  inventory: boolean;
  tracking: "not_started" | "active" | "paused";
  trackingStartedAt: string | null;
  trial: boolean;
  trialEndsOn: string | null;
  trialReason: string;
};

export function values(event: FormEvent<HTMLFormElement>) {
  event.preventDefault();
  return Object.fromEntries(new FormData(event.currentTarget)) as Record<
    string,
    string
  >;
}

export function useWrite() {
  const client = useQueryClient();
  const [notice, setNotice] = useState("");
  const mutation = useMutation({
    mutationFn: async ({
      method,
      url,
      data,
    }: {
      method: string;
      url: string;
      data?: unknown;
    }) => {
      setNotice("");
      return (await axios.request({ method, url, data })).data;
    },
    onSuccess: async () => {
      await Promise.all(
        ["operations", "location-performance", "refunds"].map((key) =>
          client.invalidateQueries({ queryKey: [key] }),
        ),
      );
      setNotice("Saved.");
    },
  });
  return {
    save: mutation.mutate,
    busy: mutation.isPending,
    problem: mutation.isError ? errorText(mutation.error) : undefined,
    message: mutation.isError
      ? createElement(
          "p",
          { role: "alert", className: "text-red-700" },
          errorText(mutation.error),
        )
      : notice &&
        createElement(
          "p",
          { role: "status", className: "text-emerald-700" },
          notice,
        ),
  };
}
