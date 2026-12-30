import { useEffect, useState } from "react";
import { isAxiosError } from "axios";

export type Station = "kitchen" | "bar";
export type TicketStatus = "pending" | "preparing" | "ready" | "delivered" | "cancelled";
export type Ticket = {
  id: string;
  source?: "staff" | "qr";
  orderId?: number;
  ticketGroupId: string;
  tableId: number;
  tableName: string;
  tableNumber: string | null;
  tableArea: string;
  stationId: Station;
  stationLabel: string;
  status: TicketStatus;
  groupStatus?: TicketStatus;
  priority?: boolean;
  notes: string;
  allergies: string;
  /** Allergies and dietary needs saved on the guest's customer profile. */
  guestAllergies?: string;
  drinksTiming?: string;
  awaitingPayment?: boolean;
  guestCount?: number;
  total?: string;
  paidAmount?: string;
  waiterId?: number;
  createdAt: string;
  sentAt: string | null;
  updatedAt: string;
  readyAt: string | null;
  preparingSince?: string | null;
  items: {
    id: number;
    name: string;
    quantity: number;
    notes: string;
    allergies: string;
    allergy: boolean;
    selectedOptions: Record<string, string | undefined>;
  }[];
};

export const statusLabels: Record<TicketStatus, string> = {
  pending: "New", preparing: "Preparing", ready: "Ready", delivered: "Delivered", cancelled: "Cancelled",
};
/** What staff see for the ordering system they signed in to. */
export const portalLabels = { qr: "QR ordering", ts: "Table Service" } as const;
export const ticketPath = (id: string) => `/api/staff/orders/${id}`;
export const waiterNoticeKey = (waiterId: number, restaurantId: number) => ["waiter-ticket-notifications", waiterId, restaurantId] as const;

export function errorText(error: unknown) {
  if (isAxiosError(error)) {
    const data: unknown = error.response?.data;
    if (data && typeof data === "object") {
      const detail = Object.values(data)[0];
      if (typeof detail === "string") return detail;
      if (Array.isArray(detail) && typeof detail[0] === "string") return detail[0];
    }
  }
  return error instanceof Error ? error.message : "The request could not be completed.";
}

export function accessDenied(error: unknown) {
  return isAxiosError(error) && [401, 403].includes(error.response?.status ?? 0);
}

export function useOnline() {
  const [online, setOnline] = useState(() => navigator.onLine);
  useEffect(() => {
    const update = () => setOnline(navigator.onLine);
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
    };
  }, []);
  return online;
}

export function useClock(interval: number) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), interval);
    return () => window.clearInterval(timer);
  }, [interval]);
  return now;
}
