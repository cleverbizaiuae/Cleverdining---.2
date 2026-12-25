/* eslint-disable @typescript-eslint/no-explicit-any */
import { useOwner } from "@/context/ownerContext";
import { getActiveRestaurantLocale, getActiveRestaurantTimezone } from "@/lib/utils";
import axiosInstance from "@/lib/axios";
import { useRole } from "@/hooks/useRole";
import { Fragment } from "react";
import {
  ArrowRight,
  ArrowRightLeft,
  CalendarCheck,
  CalendarDays,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Download,
  Eye,
  History,
  Lock,
  Mail,
  MessageCircle,
  MoreHorizontal,
  Phone,
  Plus,
  RefreshCw,
  Search,
  Table2,
  Timer,
  Trash2,
  Unlock,
  UserCheck,
  Users,
  UserX,
  X,
  XCircle,
  Zap,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import toast from "react-hot-toast";

type TabKey = "reservations" | "tables" | "history";
type ViewMode = "list" | "timeline" | "board";
type StatusFilter = "all" | "pending" | "confirmed" | "seated" | "finished" | "cancelled" | "no_show";

type ReservationStatusKey =
  | "draft"
  | "pending"
  | "confirmed"
  | "overdue"
  | "seated"
  | "extended"
  | "finished"
  | "cancelled"
  | "no_show";

type SourceKey = "whatsapp" | "walk_in" | "dashboard" | "phone" | "web" | "google";
type CreateMode = "reservation" | "walk_in";

type CreateReservationForm = {
  customerName: string;
  phone: string;
  email: string;
  tableId: string;
  date: string;
  time: string;
  guestCount: string;
  durationMinutes: string;
  customRequest: string;
};

type Dialog360Settings = {
  provider: string;
  enabled: boolean;
  chatbotEnabled: boolean;
  configured: boolean;
  wabaId: string;
  phoneNumberId: string;
  displayNumber: string;
  channelId: string;
  callbackUrl: string;
  webhookRegistered: boolean;
  verifyToken: string;
};

type ReservationSummary = {
  total: number;
  statusCounts: Record<string, number>;
  sourceCounts: Record<string, number>;
  averagePartySize: number;
  busiestHours: Array<{ hour: number; count: number }>;
  completed: number;
  noShows: number;
};

const BRAND = "#0055FE";
const WHATSAPP = "#25D366";
const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

const formatApiError = (data: any, fallback: string) => {
  if (!data) return fallback;
  if (typeof data === "string") return data;
  if (data.conflict) return data.error || "Table has a conflicting reservation";
  if (typeof data.error === "string") return data.error;
  if (typeof data.detail === "string") return data.detail;
  const firstField = Object.entries(data).find(([, value]) => Array.isArray(value) || typeof value === "string");
  if (firstField) {
    const [field, value] = firstField;
    const message = Array.isArray(value) ? value[0] : value;
    return `${field.replace(/_/g, " ")}: ${message}`;
  }
  return fallback;
};

const statusConfig: Record<ReservationStatusKey, { label: string; bg: string; text: string; dot: string; border: string }> = {
  draft: { label: "Needs Approval", bg: "bg-violet-50", text: "text-violet-700", dot: "bg-violet-500", border: "border-l-violet-400" },
  pending: { label: "Pending", bg: "bg-amber-50", text: "text-amber-700", dot: "bg-amber-500", border: "border-l-amber-400" },
  confirmed: { label: "Confirmed", bg: "bg-blue-50", text: "text-blue-700", dot: "bg-blue-500", border: "border-l-blue-400" },
  overdue: { label: "Overdue", bg: "bg-orange-50", text: "text-orange-700", dot: "bg-orange-500", border: "border-l-orange-400" },
  seated: { label: "Seated", bg: "bg-emerald-50", text: "text-emerald-700", dot: "bg-emerald-500", border: "border-l-emerald-400" },
  extended: { label: "Extended", bg: "bg-purple-50", text: "text-purple-700", dot: "bg-purple-500", border: "border-l-purple-400" },
  finished: { label: "Completed", bg: "bg-slate-100", text: "text-slate-500", dot: "bg-slate-400", border: "border-l-slate-300" },
  cancelled: { label: "Cancelled", bg: "bg-red-50", text: "text-red-700", dot: "bg-red-500", border: "border-l-red-400" },
  no_show: { label: "No-Show", bg: "bg-rose-50", text: "text-rose-700", dot: "bg-rose-600", border: "border-l-rose-400" },
};

const sourceConfig: Record<SourceKey, { label: string; style: string; color: string }> = {
  whatsapp: { label: "WhatsApp", style: "bg-[#25D366] text-white", color: WHATSAPP },
  walk_in: { label: "Walk-in", style: "bg-sky-500 text-white", color: "#0EA5E9" },
  dashboard: { label: "Dashboard", style: "bg-indigo-500 text-white", color: "#6366F1" },
  phone: { label: "Phone", style: "bg-amber-500 text-white", color: "#F59E0B" },
  web: { label: "Web", style: "bg-slate-500 text-white", color: "#64748B" },
  google: { label: "Google", style: "bg-[#4285F4] text-white", color: "#4285F4" },
};

const tableStatusConfig: Record<string, { label: string; bg: string; text: string; dot: string }> = {
  available: { label: "Available", bg: "bg-emerald-50", text: "text-emerald-700", dot: "bg-emerald-500" },
  occupied: { label: "Occupied", bg: "bg-amber-50", text: "text-amber-700", dot: "bg-amber-500" },
  reserved: { label: "Reserved", bg: "bg-blue-50", text: "text-blue-700", dot: "bg-blue-500" },
  unavailable: { label: "Unavailable", bg: "bg-slate-100", text: "text-slate-600", dot: "bg-slate-400" },
  inactive: { label: "Inactive", bg: "bg-gray-100", text: "text-gray-500", dot: "bg-gray-400" },
};

const backendStatusToUi = (status?: string): ReservationStatusKey => {
  const value = String(status || "hold").toLowerCase();
  if (["accept", "accepted", "confirmed"].includes(value)) return "confirmed";
  if (["cancel", "cancelled", "canceled"].includes(value)) return "cancelled";
  if (["no_show", "no-show", "noshow"].includes(value)) return "no_show";
  if (["seated"].includes(value)) return "seated";
  if (["extended"].includes(value)) return "extended";
  if (["finished", "completed", "complete"].includes(value)) return "finished";
  if (["draft"].includes(value)) return "draft";
  return "pending";
};

const filterToStatus = (status: ReservationStatusKey): StatusFilter => {
  if (status === "draft" || status === "overdue") return "pending";
  if (status === "extended") return "seated";
  return status as StatusFilter;
};

const normaliseDateInput = (date: Date) => {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
};

const parseDateInput = (value: string) => {
  if (!value) return null;
  const [year, month, day] = value.split("-").map(Number);
  if (!year || !month || !day) return null;
  return new Date(year, month - 1, day);
};

const formatDate = (date: Date, locale: string, timezone: string) =>
  date.toLocaleDateString(locale, { weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: timezone });

const formatShortDateTime = (value: string, locale: string, timezone: string) =>
  new Date(value).toLocaleString(locale, { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", timeZone: timezone });

const formatTime = (value: string, locale: string, timezone: string) =>
  new Date(value).toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit", timeZone: timezone });

const relativeTime = (value: string) => {
  const target = new Date(value).getTime();
  const diff = target - Date.now();
  const abs = Math.abs(diff);
  const minutes = Math.round(abs / 60000);
  if (minutes < 1) return diff >= 0 ? "Now" : "Just now";
  if (minutes < 60) return diff >= 0 ? `In ${minutes}m` : `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return diff >= 0 ? `In ${hours}h` : `${hours}h ago`;
  const days = Math.round(hours / 24);
  return diff >= 0 ? `In ${days}d` : `${days}d ago`;
};

const initials = (name?: string) => String(name || "Guest").split(" ").filter(Boolean).map((part) => part[0]).join("").slice(0, 2).toUpperCase() || "G";

const StatusBadge = ({ status }: { status: ReservationStatusKey }) => {
  const config = statusConfig[status];
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-semibold ${config.bg} ${config.text}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${config.dot}`} />
      {config.label}
    </span>
  );
};

const SourceBadge = ({ source }: { source: SourceKey }) => {
  const config = sourceConfig[source];
  return <span className={`inline-flex items-center rounded px-2 py-0.5 text-[10px] font-semibold ${config.style}`}>{config.label}</span>;
};

const TableStatusBadge = ({ status }: { status: string }) => {
  const config = tableStatusConfig[status] || tableStatusConfig.available;
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ${config.bg} ${config.text}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${config.dot}`} />
      {config.label}
    </span>
  );
};

const KpiCard = ({ label, value, color }: { label: string; value: number | string; color: string }) => (
  <div className="rounded-xl border border-slate-200 bg-white p-4">
    <div className="flex items-center gap-3">
      <span className={`h-10 w-1 flex-shrink-0 rounded-full ${color}`} />
      <div>
        <p className="text-xl font-bold text-slate-900">{value}</p>
        <p className="text-[11px] leading-tight text-slate-500">{label}</p>
      </div>
    </div>
  </div>
);

const Dialog360StatusCard = ({
  settings,
  loading,
  onSaved,
}: {
  settings: Dialog360Settings | null;
  loading: boolean;
  onSaved: (settings: Dialog360Settings) => void;
}) => {
  const isConfigured = Boolean(settings?.configured);
  const isEnabled = Boolean(settings?.enabled);
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [form, setForm] = useState({
    enabled: false,
    chatbotEnabled: false,
    wabaId: "",
    phoneNumberId: "",
    displayNumber: "",
    channelId: "",
    verifyToken: "",
    apiKey: "",
  });

  useEffect(() => {
    setForm((prev) => ({
      ...prev,
      enabled: Boolean(settings?.enabled),
      chatbotEnabled: Boolean(settings?.chatbotEnabled),
      wabaId: settings?.wabaId || "",
      phoneNumberId: settings?.phoneNumberId || "",
      displayNumber: settings?.displayNumber || "",
      channelId: settings?.channelId || "",
      verifyToken: settings?.verifyToken || "",
      apiKey: "",
    }));
  }, [settings]);

  const updateForm = (key: keyof typeof form, value: string | boolean) => {
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const saveSettings = async () => {
    if (form.enabled && form.chatbotEnabled && !form.phoneNumberId.trim()) {
      toast.error("Phone Number ID is required to enable WhatsApp reservations");
      return;
    }
    if (form.enabled && form.chatbotEnabled && !form.apiKey.trim() && !settings?.configured) {
      toast.error("360dialog API key is required to complete the first setup");
      return;
    }
    setSaving(true);
    try {
      const payload: Record<string, string | boolean> = {
        provider: "360dialog",
        enabled: form.enabled,
        chatbotEnabled: form.chatbotEnabled,
        wabaId: form.wabaId.trim(),
        phoneNumberId: form.phoneNumberId.trim(),
        displayNumber: form.displayNumber.trim(),
        channelId: form.channelId.trim(),
        verifyToken: form.verifyToken.trim(),
        registerWebhook: form.enabled && form.chatbotEnabled,
      };
      if (form.apiKey.trim()) payload.apiKey = form.apiKey.trim();
      const response = await axiosInstance.patch("/owners/whatsapp/360dialog-settings/", payload);
      onSaved(response.data);
      setEditing(false);
      toast.success(response.data?.webhookRegistered ? "360dialog connected and webhook registered" : "360dialog settings saved");
    } catch (error: any) {
      toast.error(formatApiError(error?.response?.data, "Could not save 360dialog settings"));
    } finally {
      setSaving(false);
    }
  };

  const copyWebhook = async () => {
    if (!settings?.callbackUrl) return;
    try {
      await navigator.clipboard.writeText(settings.callbackUrl);
      toast.success("360dialog webhook URL copied");
    } catch {
      toast.error("Clipboard unavailable. Select and copy the webhook URL.");
    }
  };

  return (
    <div className="mb-6 rounded-2xl border border-emerald-100 bg-white p-4 shadow-sm">
      <div className="flex flex-col gap-4 xl:flex-row xl:items-start xl:justify-between">
        <div className="flex gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600">
            <MessageCircle className="h-5 w-5" strokeWidth={1.8} />
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-bold text-slate-900">360dialog WhatsApp Reservations</h2>
              <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-semibold ${isConfigured ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700"}`}>
                <span className={`h-1.5 w-1.5 rounded-full ${isConfigured ? "bg-emerald-500" : "bg-amber-500"}`} />
                {loading ? "Checking" : isConfigured ? "Connected" : "Setup required"}
              </span>
              {isEnabled && (
                <span className="inline-flex items-center gap-1.5 rounded-full bg-blue-50 px-2.5 py-1 text-[11px] font-semibold text-blue-700">
                  Chatbot {settings?.chatbotEnabled ? "on" : "ready"}
                </span>
              )}
            </div>
            <p className="mt-1 text-xs text-slate-500">
              Incoming WhatsApp bookings are mapped by WABA ID or phone-number ID, then shown here as WhatsApp reservations.
            </p>
            <button
              type="button"
              onClick={() => setEditing((value) => !value)}
              className="mt-3 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 transition-colors hover:border-emerald-200 hover:bg-emerald-50"
            >
              {editing ? "Hide setup" : isConfigured ? "Edit setup" : "Complete setup"}
            </button>
          </div>
        </div>

        <div className="grid min-w-0 grid-cols-1 gap-2 text-xs text-slate-600 sm:grid-cols-2 xl:min-w-[480px]">
          <div className="rounded-xl bg-slate-50 p-3">
            <p className="font-semibold uppercase tracking-wide text-slate-400">WABA ID</p>
            <p className="mt-1 truncate font-medium text-slate-800">{settings?.wabaId || "Not set"}</p>
          </div>
          <div className="rounded-xl bg-slate-50 p-3">
            <p className="font-semibold uppercase tracking-wide text-slate-400">Phone Number ID</p>
            <p className="mt-1 truncate font-medium text-slate-800">{settings?.phoneNumberId || "Not set"}</p>
          </div>
          <div className="rounded-xl bg-slate-50 p-3">
            <p className="font-semibold uppercase tracking-wide text-slate-400">Display Number</p>
            <p className="mt-1 truncate font-medium text-slate-800">{settings?.displayNumber || "Not set"}</p>
          </div>
          <button
            type="button"
            onClick={copyWebhook}
            disabled={!settings?.callbackUrl}
            className="min-w-0 rounded-xl border border-slate-200 bg-white p-3 text-left transition-colors hover:border-emerald-200 hover:bg-emerald-50 disabled:cursor-not-allowed disabled:opacity-60"
          >
            <p className="font-semibold uppercase tracking-wide text-slate-400">Webhook URL</p>
            <p className="mt-1 break-all font-medium text-slate-800 select-text">{settings?.callbackUrl || "Unavailable"}</p>
            <p className={`mt-1 text-[10px] font-semibold ${settings?.webhookRegistered ? "text-emerald-600" : "text-amber-600"}`}>
              {settings?.webhookRegistered ? "Registered with 360dialog" : "Not registered"}
            </p>
          </button>
        </div>
      </div>

      {editing && (
        <div className="mt-4 border-t border-slate-100 pt-4">
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            <label className="space-y-1.5">
              <span className="text-xs font-semibold text-slate-500">WABA ID</span>
              <input value={form.wabaId} onChange={(event) => updateForm("wabaId", event.target.value)} className="h-10 w-full rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-emerald-500" />
            </label>
            <label className="space-y-1.5">
              <span className="text-xs font-semibold text-slate-500">Phone Number ID</span>
              <input value={form.phoneNumberId} onChange={(event) => updateForm("phoneNumberId", event.target.value)} className="h-10 w-full rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-emerald-500" />
            </label>
            <label className="space-y-1.5">
              <span className="text-xs font-semibold text-slate-500">Display Number</span>
              <input value={form.displayNumber} onChange={(event) => updateForm("displayNumber", event.target.value)} placeholder="+971..." className="h-10 w-full rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-emerald-500" />
            </label>
            <label className="space-y-1.5">
              <span className="text-xs font-semibold text-slate-500">360dialog Channel ID</span>
              <input value={form.channelId} onChange={(event) => updateForm("channelId", event.target.value)} className="h-10 w-full rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-emerald-500" />
            </label>
            <label className="space-y-1.5 md:col-span-2">
              <span className="text-xs font-semibold text-slate-500">Webhook Verify Token</span>
              <input value={form.verifyToken} onChange={(event) => updateForm("verifyToken", event.target.value)} className="h-10 w-full rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-emerald-500" />
            </label>
            <label className="space-y-1.5 md:col-span-2">
              <span className="text-xs font-semibold text-slate-500">360dialog API Key</span>
              <input value={form.apiKey} onChange={(event) => updateForm("apiKey", event.target.value)} type="password" placeholder={settings?.configured ? "Leave blank to keep existing key" : "Paste API key"} className="h-10 w-full rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-emerald-500" />
            </label>
          </div>
          <div className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex flex-wrap gap-3">
              <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-600">
                <input type="checkbox" checked={form.enabled} onChange={(event) => updateForm("enabled", event.target.checked)} className="h-4 w-4 rounded border-slate-300 text-emerald-600" />
                Enable WhatsApp
              </label>
              <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-600">
                <input type="checkbox" checked={form.chatbotEnabled} onChange={(event) => updateForm("chatbotEnabled", event.target.checked)} className="h-4 w-4 rounded border-slate-300 text-emerald-600" />
                Enable booking chatbot
              </label>
            </div>
            <button
              type="button"
              onClick={saveSettings}
              disabled={saving}
              className="inline-flex h-9 items-center justify-center rounded-lg bg-emerald-600 px-4 text-sm font-semibold text-white transition-colors hover:bg-emerald-700 disabled:opacity-60"
            >
              {saving ? "Saving..." : "Save 360dialog Setup"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
};

const GhostAction = ({ children, onClick, danger = false }: { children: React.ReactNode; onClick?: () => void; danger?: boolean }) => (
  <button
    type="button"
    onClick={onClick}
    className={`flex w-full items-center rounded-md px-3 py-2 text-left text-xs font-medium transition-colors ${
      danger ? "text-red-600 hover:bg-red-50" : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"
    }`}
  >
    {children}
  </button>
);

const getReservationBase = (role?: string | null) => {
  const normalizedRole = String(role || "").toLowerCase();
  if (normalizedRole === "owner" || normalizedRole === "manager") return "/owners/reservations";
  if (normalizedRole === "chef") return "/api/chef/reservations";
  return "/api/staff/reservations";
};

const buildLocalDateTime = (date: string, timeValue: string) => {
  const [year, month, day] = date.split("-").map(Number);
  const [hour, minute] = timeValue.split(":").map(Number);
  return new Date(year, month - 1, day, hour || 0, minute || 0).toISOString();
};

const makeDefaultCreateForm = (date: Date | null, mode: CreateMode): CreateReservationForm => {
  const nowDate = new Date();
  const base = mode === "walk_in" ? nowDate : date || nowDate;
  return {
    customerName: "",
    phone: "",
    email: "",
    tableId: "",
    date: normaliseDateInput(base),
    time: `${String(base.getHours()).padStart(2, "0")}:${String(base.getMinutes()).padStart(2, "0")}`,
    guestCount: "2",
    durationMinutes: "90",
    customRequest: "",
  };
};

const normalizeReservation = (reservation: any, devices: any[]) => {
  const status = backendStatusToUi(reservation.status);
  const source: SourceKey = reservation.source || reservation.bookingSource || reservation.source_type || "dashboard";
  const tableId = Number(reservation.tableNo || reservation.device || 0);
  const table = devices.find((device: any) => Number(device.id) === tableId);
  return {
    ...reservation,
    statusKey: status,
    sourceKey: sourceConfig[source] ? source : "dashboard",
    tableId,
    tableName: reservation.deviceName || reservation.device_name || reservation.tableName || reservation.tableNoName || table?.table_name || table?.name || `Table ${reservation.tableNo || "-"}`,
    area: table?.region || table?.area || "Primary",
    duration: reservation.duration || `${reservation.durationMinutes || reservation.duration_minutes || 90} min`,
    occasion: reservation.occasion || "-",
    seating: reservation.seating || "Standard",
    createdAt: reservation.createdAt || reservation.created_at || reservation.reservationTime,
    updatedAt: reservation.updatedAt || reservation.updated_at || reservation.reservationTime,
  };
};

const ScreenRestaurantReservations = () => {
  const locale = getActiveRestaurantLocale();
  const timezone = getActiveRestaurantTimezone();
  const { userRole } = useRole();
  const {
    reservations,
    reservationsCount,
    reservationsCurrentPage,
    reservationsSearchQuery,
    reservationStatusReport,
    fetchReservations,
    fetchReservationStatusReport,
    fetchDeviceStats,
    updateDeviceStatus,
    setReservationsCurrentPage,
    setReservationsSearchQuery,
  } = useOwner();

  const [tab, setTab] = useState<TabKey>("reservations");
  const [viewMode, setViewMode] = useState<ViewMode>("list");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [selectedDate, setSelectedDate] = useState<Date | null>(new Date());
  const [debouncedSearchQuery, setDebouncedSearchQuery] = useState("");
  const [selectedReservation, setSelectedReservation] = useState<any | null>(null);
  const [expandedHistoryId, setExpandedHistoryId] = useState<number | null>(null);
  const [openMenuId, setOpenMenuId] = useState<number | null>(null);
  const [createMode, setCreateMode] = useState<CreateMode | null>(null);
  const [createForm, setCreateForm] = useState<CreateReservationForm>(() => makeDefaultCreateForm(new Date(), "reservation"));
  const [actionLoading, setActionLoading] = useState(false);
  const [areaFilter, setAreaFilter] = useState("All Areas");
  const [historySearch, setHistorySearch] = useState("");
  const [historyStatus, setHistoryStatus] = useState("all");
  const [historySource, setHistorySource] = useState("all");
  const [historyStart, setHistoryStart] = useState("");
  const [historyEnd, setHistoryEnd] = useState("");
  const [reservationDevices, setReservationDevices] = useState<any[]>([]);
  const [daySummary, setDaySummary] = useState<ReservationSummary | null>(null);
  const [historyReservations, setHistoryReservations] = useState<any[]>([]);
  const [historySummary, setHistorySummary] = useState<ReservationSummary | null>(null);
  const [historyCount, setHistoryCount] = useState(0);
  const [historyPage, setHistoryPage] = useState(1);
  const [debouncedHistorySearch, setDebouncedHistorySearch] = useState("");
  const [dialog360Settings, setDialog360Settings] = useState<Dialog360Settings | null>(null);
  const [dialog360Loading, setDialog360Loading] = useState(true);

  const loadReservationDevices = useCallback(async () => {
    try {
      const response = await axiosInstance.get("/owners/devicesall/");
      setReservationDevices(Array.isArray(response.data) ? response.data : response.data?.results || []);
    } catch {
      setReservationDevices([]);
    }
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedSearchQuery(reservationsSearchQuery), 350);
    return () => window.clearTimeout(timer);
  }, [reservationsSearchQuery]);

  useEffect(() => {
    const dateString = selectedDate ? normaliseDateInput(selectedDate) : undefined;
    fetchReservations(reservationsCurrentPage, debouncedSearchQuery, dateString);
    fetchReservationStatusReport();
  }, [reservationsCurrentPage, debouncedSearchQuery, selectedDate, fetchReservations, fetchReservationStatusReport]);

  useEffect(() => {
    const refreshVisibleReservations = () => {
      if (document.visibilityState !== "visible") return;
      const dateString = selectedDate ? normaliseDateInput(selectedDate) : undefined;
      fetchReservations(reservationsCurrentPage, debouncedSearchQuery, dateString);
      fetchReservationStatusReport();
    };

    const interval = window.setInterval(refreshVisibleReservations, 15_000);
    window.addEventListener("focus", refreshVisibleReservations);
    return () => {
      window.clearInterval(interval);
      window.removeEventListener("focus", refreshVisibleReservations);
    };
  }, [
    debouncedSearchQuery,
    fetchReservationStatusReport,
    fetchReservations,
    reservationsCurrentPage,
    selectedDate,
  ]);

  useEffect(() => {
    loadReservationDevices();
    fetchDeviceStats();
  }, [fetchDeviceStats, loadReservationDevices]);

  useEffect(() => {
    let mounted = true;
    const date = selectedDate ? normaliseDateInput(selectedDate) : undefined;
    axiosInstance
      .get(`${getReservationBase(userRole)}/summary/`, { params: { date } })
      .then((response) => {
        if (mounted) setDaySummary(response.data);
      })
      .catch(() => {
        if (mounted) setDaySummary(null);
      });
    return () => {
      mounted = false;
    };
  }, [reservations, selectedDate, userRole]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedHistorySearch(historySearch);
      setHistoryPage(1);
    }, 350);
    return () => window.clearTimeout(timer);
  }, [historySearch]);

  useEffect(() => {
    setHistoryPage(1);
  }, [historyStatus, historySource, historyStart, historyEnd]);

  useEffect(() => {
    if (tab !== "history") return;
    let mounted = true;
    const params: Record<string, string | number> = { page: historyPage, page_size: 10 };
    if (debouncedHistorySearch) params.search = debouncedHistorySearch;
    if (historyStatus !== "all") params.status = historyStatus;
    if (historySource !== "all") params.source = historySource;
    if (historyStart) params.start_date = historyStart;
    if (historyEnd) params.end_date = historyEnd;

    Promise.all([
      axiosInstance.get(`${getReservationBase(userRole)}/`, { params }),
      axiosInstance.get(`${getReservationBase(userRole)}/summary/`, { params }),
    ])
      .then(([historyResponse, summaryResponse]) => {
        if (!mounted) return;
        const payload = historyResponse.data;
        setHistoryReservations(Array.isArray(payload) ? payload : payload?.results || []);
        setHistoryCount(Array.isArray(payload) ? payload.length : Number(payload?.count || 0));
        setHistorySummary(summaryResponse.data);
      })
      .catch(() => {
        if (!mounted) return;
        setHistoryReservations([]);
        setHistoryCount(0);
        setHistorySummary(null);
      });
    return () => {
      mounted = false;
    };
  }, [debouncedHistorySearch, historyEnd, historyPage, historySource, historyStart, historyStatus, reservations, tab, userRole]);

  useEffect(() => {
    let mounted = true;
    if (userRole !== "owner" && userRole !== "manager") return;
    setDialog360Loading(true);
    axiosInstance
      .get("/owners/whatsapp/360dialog-settings/")
      .then((response) => {
        if (mounted) setDialog360Settings(response.data);
      })
      .catch(() => {
        if (mounted) setDialog360Settings(null);
      })
      .finally(() => {
        if (mounted) setDialog360Loading(false);
      });
    return () => {
      mounted = false;
    };
  }, [userRole]);

  const normalizedReservations = useMemo(() => {
    return (reservations || []).map((reservation: any) => normalizeReservation(reservation, reservationDevices));
  }, [reservationDevices, reservations]);

  const filteredReservations = useMemo(() => {
    return normalizedReservations.filter((reservation) => {
      if (statusFilter !== "all" && filterToStatus(reservation.statusKey) !== statusFilter) return false;
      return true;
    });
  }, [normalizedReservations, statusFilter]);

  const counts = useMemo(() => {
    const base = {
      all: daySummary?.total ?? normalizedReservations.length,
      pending: 0,
      confirmed: 0,
      seated: 0,
      finished: 0,
      cancelled: 0,
      no_show: 0,
      whatsapp: 0,
    };
    if (daySummary) {
      const statusCounts = daySummary.statusCounts || {};
      base.pending = Number(statusCounts.pending || 0);
      base.confirmed = Number(statusCounts.confirmed || 0);
      base.seated = Number(statusCounts.seated || 0);
      base.finished = Number(statusCounts.finished || 0);
      base.cancelled = Number(statusCounts.cancelled || 0);
      base.no_show = Number(statusCounts.no_show || 0);
      base.whatsapp = Number(daySummary.sourceCounts?.whatsapp || 0);
    } else {
      normalizedReservations.forEach((reservation) => {
        const status = filterToStatus(reservation.statusKey);
        if (status in base) base[status as keyof typeof base] += 1;
        if (reservation.sourceKey === "whatsapp") base.whatsapp += 1;
      });
    }
    return base;
  }, [daySummary, normalizedReservations]);

  const areas = useMemo(() => {
    const set = new Set<string>(["All Areas"]);
    reservationDevices.forEach((device: any) => set.add(device.region || device.area || "Primary"));
    return Array.from(set);
  }, [reservationDevices]);

  const tableRows = useMemo(() => {
    return reservationDevices
      .filter((device: any) => areaFilter === "All Areas" || (device.region || device.area || "Primary") === areaFilter)
      .map((device: any) => {
        const deviceReservations = normalizedReservations
          .filter((reservation) => Number(reservation.tableId) === Number(device.id))
          .sort((a, b) => new Date(a.reservationTime).getTime() - new Date(b.reservationTime).getTime());
        const current = deviceReservations.find((reservation) => ["seated", "extended"].includes(reservation.statusKey));
        const next = deviceReservations.find((reservation) => new Date(reservation.reservationTime).getTime() >= Date.now() && !["cancelled", "finished", "no_show"].includes(reservation.statusKey));
        const action = String(device.action || "active").toLowerCase();
        const tableStatus = action === "hold" ? "unavailable" : current ? "occupied" : next ? "reserved" : "available";
        return { device, current, next, tableStatus };
      });
  }, [areaFilter, normalizedReservations, reservationDevices]);

  const availableWalkInTables = useMemo(
    () => tableRows.filter((row) => row.tableStatus === "available").map((row) => row.device),
    [tableRows],
  );

  const historyRows = useMemo(
    () => historyReservations.map((reservation: any) => normalizeReservation(reservation, reservationDevices)),
    [historyReservations, reservationDevices],
  );

  const historyStats = useMemo(() => {
    const total = Number(historySummary?.total || 0);
    const completed = Number(historySummary?.completed || 0);
    const noShows = Number(historySummary?.noShows || 0);
    const avgParty = Math.round(Number(historySummary?.averagePartySize || 0));
    return { total, completed, noShows, avgParty };
  }, [historySummary]);

  const sourceStats = useMemo(() => {
    const total = Math.max(Number(historySummary?.total || 0), 1);
    return (Object.keys(sourceConfig) as SourceKey[]).map((source) => {
      const count = Number(historySummary?.sourceCounts?.[source] || 0);
      return { source, count, pct: Math.round((count / total) * 100) };
    });
  }, [historySummary]);

  const busiestHours = useMemo(() => {
    const hours = Array.from({ length: 24 }, (_, hour) => ({ hour, count: 0 }));
    (historySummary?.busiestHours || []).forEach((row) => {
      if (hours[row.hour]) hours[row.hour].count = Number(row.count || 0);
    });
    const max = Math.max(...hours.map((hour) => hour.count), 1);
    return { hours, max, peak: hours.reduce((best, hour) => (hour.count > best.count ? hour : best), hours[0]) };
  }, [historySummary]);

  const openWhatsApp = (phone?: string) => {
    const digits = String(phone || "").replace(/\D/g, "");
    if (!digits) {
      toast.error("No phone number available");
      return;
    }
    window.open(`https://wa.me/${digits}`, "_blank", "noopener,noreferrer");
  };

  const openCreateDialog = (mode: CreateMode) => {
    setCreateForm(makeDefaultCreateForm(selectedDate, mode));
    setCreateMode(mode);
  };

  const updateCreateForm = (key: keyof CreateReservationForm, value: string) => {
    setCreateForm((prev) => ({ ...prev, [key]: value }));
  };

  const submitCreateReservation = async () => {
    if (!createMode) return;
    const isWalkIn = createMode === "walk_in";
    if (!isWalkIn && !createForm.customerName.trim()) return toast.error("Customer name is required");
    if (!isWalkIn && !createForm.phone.trim()) return toast.error("Phone is required");
    if (!createForm.tableId) return toast.error("Select a table");
    if (!createForm.date || !createForm.time) return toast.error("Date and time are required");
    const email = createForm.email.trim();
    if (email && !EMAIL_PATTERN.test(email)) {
      return toast.error("Email is optional. Enter a valid email address or leave it blank.");
    }
    setActionLoading(true);
    try {
      const reservationTime = buildLocalDateTime(createForm.date, createForm.time);
      await axiosInstance.post(`${getReservationBase(userRole)}/`, {
        customerName: createForm.customerName.trim() || "Walk-in Guest",
        phone: createForm.phone.trim() || "Not provided",
        email: email || null,
        tableId: createForm.tableId,
        guestCount: Number(createForm.guestCount) || 1,
        reservationTime,
        durationMinutes: Number(createForm.durationMinutes) || 90,
        customRequest: createForm.customRequest.trim(),
        source: isWalkIn ? "walk_in" : "dashboard",
        status: isWalkIn ? "seated" : "confirmed",
        actualSeatedTime: isWalkIn ? new Date().toISOString() : null,
      });
      toast.success(createMode === "walk_in" ? "Walk-in seated" : "Reservation created");
      setCreateMode(null);
      await refreshReservationData();
    } catch (error: any) {
      toast.error(formatApiError(error?.response?.data, "Failed to create reservation"));
    } finally {
      setActionLoading(false);
    }
  };

  const refreshReservationData = async () => {
    const dateString = selectedDate ? normaliseDateInput(selectedDate) : undefined;
    await fetchReservations(reservationsCurrentPage, debouncedSearchQuery, dateString);
  };

  const setTableAvailability = async (deviceId: number, action: string) => {
    await updateDeviceStatus(deviceId, action);
    await loadReservationDevices();
  };

  const runReservationAction = async (reservation: any, action: string, body: Record<string, any> = {}) => {
    setOpenMenuId(null);
    setActionLoading(true);
    try {
      await axiosInstance.post(`${getReservationBase(userRole)}/${reservation.id}/${action}/`, body);
      toast.success("Reservation updated successfully");
      await refreshReservationData();
    } catch (error: any) {
      const message = error?.response?.data?.error || error?.response?.data?.detail || "Failed to update reservation";
      toast.error(message);
      throw error;
    } finally {
      setActionLoading(false);
    }
  };

  const deleteReservation = async (reservation: any) => {
    setOpenMenuId(null);
    if (!window.confirm(`Delete reservation for ${reservation.customerName}? This cannot be undone.`)) return;
    setActionLoading(true);
    try {
      await axiosInstance.delete(`${getReservationBase(userRole)}/${reservation.id}/`);
      toast.success("Reservation deleted");
      await refreshReservationData();
    } catch (error: any) {
      toast.error(formatApiError(error?.response?.data, "Failed to delete reservation"));
    } finally {
      setActionLoading(false);
    }
  };

  const extendReservation = async (reservation: any) => {
    const value = window.prompt("Extend by how many minutes?", "30");
    if (!value) return;
    const minutes = Number(value);
    if (!Number.isFinite(minutes) || minutes <= 0) {
      toast.error("Enter a valid extension in minutes");
      return;
    }
    await runReservationAction(reservation, "extend", { minutes });
  };

  const moveReservation = async (reservation: any) => {
    const options = reservationDevices.map((device: any) => `${device.id}: ${device.table_name || device.name}`).join("\n");
    const tableId = window.prompt(`Move to table ID:\n${options}`);
    if (!tableId) return;
    await runReservationAction(reservation, "move-table", { tableId });
  };

  const cancelReservation = async (reservation: any) => {
    const reason = window.prompt("Cancellation reason", "Cancelled by staff");
    if (reason === null) return;
    await runReservationAction(reservation, "cancel", { reason });
  };

  const exportHistory = async () => {
    try {
      const exported: any[] = [];
      let page = 1;
      let hasNext = true;
      while (hasNext) {
        const params: Record<string, string | number> = { page, page_size: 200 };
        if (debouncedHistorySearch) params.search = debouncedHistorySearch;
        if (historyStatus !== "all") params.status = historyStatus;
        if (historySource !== "all") params.source = historySource;
        if (historyStart) params.start_date = historyStart;
        if (historyEnd) params.end_date = historyEnd;
        const response = await axiosInstance.get(`${getReservationBase(userRole)}/`, { params });
        const payload = response.data;
        const pageRows = Array.isArray(payload) ? payload : payload?.results || [];
        exported.push(...pageRows);
        hasNext = !Array.isArray(payload) && Boolean(payload?.next);
        page += 1;
      }
      const rows = [
        ["Guest", "Phone", "Date", "Guests", "Table", "Source", "Status"],
        ...exported.map((item) => normalizeReservation(item, reservationDevices)).map((row) => [row.customerName, row.cellNumber, row.reservationTime, row.guestNo, row.tableName, sourceConfig[row.sourceKey].label, statusConfig[row.statusKey].label]),
      ];
      const csv = rows.map((row) => row.map((cell) => `"${String(cell || "").replace(/"/g, '""')}"`).join(",")).join("\n");
      const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `reservations-${normaliseDateInput(new Date())}.csv`;
      link.click();
      URL.revokeObjectURL(url);
    } catch {
      toast.error("Failed to export reservation history");
    }
  };

  const filterPills: { key: StatusFilter; label: string; count: number }[] = [
    { key: "all", label: "All", count: counts.all },
    { key: "pending", label: "Pending", count: counts.pending },
    { key: "confirmed", label: "Confirmed", count: counts.confirmed },
    { key: "seated", label: "Seated", count: counts.seated },
    { key: "finished", label: "Completed", count: counts.finished },
    { key: "cancelled", label: "Cancelled", count: counts.cancelled },
    { key: "no_show", label: "No-Show", count: counts.no_show },
  ];

  return (
    <div className="font-sans text-slate-900">
      <div className="mb-6 flex flex-col items-start justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-lg font-bold text-slate-900 sm:text-xl">
            {selectedDate ? formatDate(selectedDate, locale, timezone) : "Reservations"}
          </h1>
          <p className="mt-0.5 text-xs text-slate-400">Reservation Management</p>
        </div>
        <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
          <button
            type="button"
            onClick={() => openCreateDialog("walk_in")}
            disabled={actionLoading}
            className="inline-flex h-9 items-center rounded-lg border border-amber-200 bg-white px-3 text-sm font-semibold text-amber-700 transition-colors hover:bg-amber-50"
          >
            <Zap className="mr-1.5 h-4 w-4" strokeWidth={2} />
            Walk-in
          </button>
          <button
            type="button"
            onClick={() => openCreateDialog("reservation")}
            disabled={actionLoading}
            className="inline-flex h-9 items-center rounded-lg bg-[#0055FE] px-3 text-sm font-semibold text-white shadow-lg shadow-blue-500/20 transition-colors hover:bg-[#0047D1]"
          >
            <Plus className="mr-1.5 h-4 w-4" strokeWidth={2} />
            New Reservation
          </button>
        </div>
      </div>

      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <KpiCard label="Total Today" value={counts.all} color="bg-[#0055FE]" />
        <KpiCard label="Confirmed" value={counts.confirmed} color="bg-blue-500" />
        <KpiCard label="Pending Approval" value={counts.pending} color="bg-amber-500" />
        <KpiCard label="Seated Now" value={counts.seated} color="bg-emerald-500" />
        <KpiCard label="No-Shows Today" value={counts.no_show} color="bg-rose-500" />
        <KpiCard label="WhatsApp Requests" value={counts.whatsapp} color="bg-[#25D366]" />
      </div>

      {(userRole === "manager" || userRole === "owner") && <Dialog360StatusCard settings={dialog360Settings} loading={dialog360Loading} onSaved={setDialog360Settings} />}

      <div className="mb-6">
        <div className="flex flex-wrap gap-1 sm:inline-flex max-w-full rounded-xl bg-slate-100 p-1">
          {[
            { key: "reservations" as TabKey, label: "Reservations", icon: CalendarCheck },
            { key: "tables" as TabKey, label: "Table Availability", icon: Table2 },
            { key: "history" as TabKey, label: "Reservation History", icon: History },
          ].map(({ key, label, icon: Icon }) => (
            <button
              key={key}
              type="button"
              onClick={() => setTab(key)}
              className={`inline-flex items-center rounded-lg px-3 py-2 text-sm font-semibold transition-colors ${tab === key ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-700"}`}
            >
              <Icon className="mr-2 h-4 w-4" strokeWidth={1.8} />
              {label}
            </button>
          ))}
        </div>
      </div>

      {tab === "reservations" && (
        <div>
          <div className="mb-4 flex flex-col gap-3">
            <div className="flex flex-col items-start justify-between gap-3 sm:flex-row sm:items-center">
              <div className="flex w-full flex-col gap-3 sm:w-auto sm:flex-row">
                <div className="relative sm:w-44">
                  <CalendarDays className="absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" strokeWidth={1.8} />
                  <input
                    type="date"
                    value={selectedDate ? normaliseDateInput(selectedDate) : ""}
                    onChange={(event) => {
                      setSelectedDate(parseDateInput(event.target.value));
                      setReservationsCurrentPage(1);
                    }}
                    className="h-9 w-full rounded-lg border border-slate-200 bg-white pl-9 pr-3 text-sm text-slate-700 outline-none focus:border-[#0055FE] focus:ring-1 focus:ring-[#0055FE]/30"
                  />
                </div>
                <div className="relative sm:w-60">
                  <Search className="absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" strokeWidth={1.8} />
                  <input
                    type="text"
                    placeholder="Search by name or ID"
                    value={reservationsSearchQuery}
                    onChange={(event) => {
                      setReservationsSearchQuery(event.target.value);
                      setReservationsCurrentPage(1);
                    }}
                    className="h-9 w-full rounded-lg border border-slate-200 bg-white pl-9 pr-3 text-sm text-slate-700 outline-none focus:border-[#0055FE] focus:ring-1 focus:ring-[#0055FE]/30"
                  />
                </div>
              </div>
              <div className="flex items-center gap-0.5 rounded-lg bg-slate-100 p-1">
                {(["list", "timeline", "board"] as ViewMode[]).map((mode) => (
                  <button
                    key={mode}
                    type="button"
                    onClick={() => setViewMode(mode)}
                    className={`rounded-md px-3 py-1.5 text-xs font-medium capitalize transition-colors ${viewMode === mode ? "bg-white text-slate-800 shadow-sm" : "text-slate-500 hover:text-slate-700"}`}
                  >
                    {mode}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {filterPills.map((pill) => (
                <button
                  key={pill.key}
                  type="button"
                  onClick={() => setStatusFilter(pill.key)}
                  className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium transition-colors ${
                    statusFilter === pill.key ? "border-[#0055FE] bg-[#0055FE] text-white" : "border-slate-200 bg-white text-slate-600 hover:border-slate-300"
                  }`}
                >
                  {pill.label}
                  <span className={`rounded-full px-1.5 py-0.5 text-[10px] ${statusFilter === pill.key ? "bg-white/20 text-white" : "bg-slate-100 text-slate-400"}`}>{pill.count}</span>
                </button>
              ))}
            </div>
          </div>

          <div className="hidden overflow-visible rounded-xl border border-slate-200 bg-white md:block">
            <div className="overflow-x-auto rounded-xl">
              <table className="w-full text-left">
                <thead className="border-b border-slate-200 bg-slate-50">
                  <tr>
                    {[
                      "Customer",
                      "Table",
                      "Guests",
                      "Time",
                      "Duration",
                      "Occasion",
                      "Source",
                      "Status",
                      "",
                    ].map((heading) => (
                      <th key={heading} className="whitespace-nowrap px-4 py-3 text-[10px] font-semibold uppercase tracking-wider text-slate-400">{heading}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {filteredReservations.length > 0 ? filteredReservations.map((reservation) => {
                    const config = statusConfig[reservation.statusKey];
                    return (
                      <tr key={reservation.id} className={`border-l-4 transition-colors hover:bg-slate-50/60 ${config.border} ${reservation.statusKey === "pending" ? "bg-amber-50/30" : ""}`}>
                        <td className="px-4 py-3">
                          <button type="button" onClick={() => setSelectedReservation(reservation)} className="text-left">
                            <p className="text-sm font-semibold text-slate-900 hover:text-[#0055FE]">{reservation.customerName}</p>
                            <p className="text-xs text-slate-400">{reservation.cellNumber}</p>
                          </button>
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 text-sm text-slate-600">{reservation.tableName}</td>
                        <td className="px-4 py-3"><span className="inline-flex items-center gap-1 text-sm text-slate-600"><Users className="h-3 w-3 text-slate-400" strokeWidth={1.8} />{reservation.guestNo}</span></td>
                        <td className="px-4 py-3"><p className="text-sm font-medium text-slate-800">{formatTime(reservation.reservationTime, locale, timezone)}</p><p className="text-[10px] text-slate-400">{relativeTime(reservation.reservationTime)}</p></td>
                        <td className="whitespace-nowrap px-4 py-3 text-sm text-slate-500">{reservation.duration}</td>
                        <td className="px-4 py-3 text-sm text-slate-500">{reservation.occasion}</td>
                        <td className="px-4 py-3"><SourceBadge source={reservation.sourceKey} /></td>
                        <td className="px-4 py-3"><StatusBadge status={reservation.statusKey} /></td>
                        <td className="relative px-4 py-3 text-right">
                          <button type="button" onClick={() => setOpenMenuId(openMenuId === reservation.id ? null : reservation.id)} className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 hover:bg-slate-50 hover:text-slate-700">
                            <MoreHorizontal className="h-4 w-4" strokeWidth={1.8} />
                          </button>
                          {openMenuId === reservation.id && (
                            <div className="absolute right-4 top-10 z-20 w-52 rounded-xl border border-slate-200 bg-white p-1 shadow-xl">
                              <GhostAction onClick={() => { setSelectedReservation(reservation); setOpenMenuId(null); }}><Eye className="mr-2 h-4 w-4 text-slate-500" strokeWidth={1.8} />View Details</GhostAction>
                              <GhostAction onClick={() => openWhatsApp(reservation.cellNumber)}><MessageCircle className="mr-2 h-4 w-4 text-[#25D366]" strokeWidth={1.8} />Message on WhatsApp</GhostAction>
                              <GhostAction onClick={() => runReservationAction(reservation, "confirm")}><CheckCircle2 className="mr-2 h-4 w-4 text-blue-600" strokeWidth={1.8} />Confirm Booking</GhostAction>
                              <GhostAction onClick={() => runReservationAction(reservation, "mark-seated")}><UserCheck className="mr-2 h-4 w-4 text-emerald-600" strokeWidth={1.8} />Mark as Seated</GhostAction>
                              <GhostAction onClick={() => extendReservation(reservation)}><Timer className="mr-2 h-4 w-4 text-purple-600" strokeWidth={1.8} />Extend Time</GhostAction>
                              <GhostAction onClick={() => runReservationAction(reservation, "free-table")}><Unlock className="mr-2 h-4 w-4 text-slate-500" strokeWidth={1.8} />Free Table</GhostAction>
                              <GhostAction onClick={() => moveReservation(reservation)}><ArrowRightLeft className="mr-2 h-4 w-4 text-slate-500" strokeWidth={1.8} />Reassign Table</GhostAction>
                              <GhostAction danger onClick={() => cancelReservation(reservation)}><XCircle className="mr-2 h-4 w-4" strokeWidth={1.8} />Cancel Reservation</GhostAction>
                              <GhostAction danger onClick={() => runReservationAction(reservation, "no-show")}><UserX className="mr-2 h-4 w-4 text-rose-700" strokeWidth={1.8} />Mark No-Show</GhostAction>
                              {(userRole === "owner" || userRole === "manager") && (
                                <GhostAction danger onClick={() => deleteReservation(reservation)}><Trash2 className="mr-2 h-4 w-4" strokeWidth={1.8} />Delete Reservation</GhostAction>
                              )}
                            </div>
                          )}
                        </td>
                      </tr>
                    );
                  }) : (
                    <tr><td colSpan={9} className="px-6 py-12 text-center text-sm text-slate-500">No reservations found</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <div className="divide-y divide-slate-100 rounded-xl border border-slate-200 bg-white md:hidden">
            {filteredReservations.length > 0 ? filteredReservations.map((reservation) => {
              const config = statusConfig[reservation.statusKey];
              return (
                <button key={reservation.id} type="button" onClick={() => setSelectedReservation(reservation)} className={`block w-full border-l-4 p-4 text-left hover:bg-slate-50/50 ${config.border}`}>
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <p className="text-sm font-semibold text-slate-900">{reservation.customerName}</p>
                        <StatusBadge status={reservation.statusKey} />
                        <SourceBadge source={reservation.sourceKey} />
                      </div>
                      <p className="mt-1 text-xs text-slate-500">{reservation.tableName} · {reservation.guestNo} guests</p>
                      <p className="mt-0.5 text-xs text-slate-400">{formatShortDateTime(reservation.reservationTime, locale, timezone)} · {relativeTime(reservation.reservationTime)}</p>
                      {reservation.customRequest && <p className="mt-1 truncate text-xs text-amber-600">Note: {reservation.customRequest}</p>}
                    </div>
                    <ChevronRight className="h-4 w-4 flex-shrink-0 text-slate-300" strokeWidth={1.8} />
                  </div>
                </button>
              );
            }) : <div className="p-12 text-center text-sm text-slate-500">No reservations found</div>}
          </div>

          <div className="flex items-center justify-between py-6 text-sm text-slate-500">
            <span>{filteredReservations.length} of {reservationsCount || normalizedReservations.length} reservations</span>
            <div className="flex gap-2">
              <button type="button" onClick={() => setReservationsCurrentPage(Math.max(1, reservationsCurrentPage - 1))} disabled={reservationsCurrentPage === 1} className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-50">Previous</button>
              <span className="rounded-lg border border-transparent px-3 py-1.5 text-xs font-medium text-slate-500">Page {reservationsCurrentPage}</span>
              <button type="button" onClick={() => setReservationsCurrentPage(reservationsCurrentPage + 1)} disabled={normalizedReservations.length < 10} className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-50">Next</button>
            </div>
          </div>
        </div>
      )}

      {tab === "tables" && (
        <div>
          <div className="mb-4 flex flex-wrap gap-2">
            {areas.map((area) => (
              <button key={area} type="button" onClick={() => setAreaFilter(area)} className={`rounded-full border px-4 py-1.5 text-sm font-medium transition-colors ${areaFilter === area ? "border-[#0055FE] bg-[#0055FE] text-white" : "border-slate-200 bg-white text-slate-600 hover:border-slate-300"}`}>{area}</button>
            ))}
          </div>
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
            <div className="overflow-x-auto">
              <table className="w-full text-left">
                <thead className="border-b border-slate-200 bg-slate-50">
                  <tr>{["Table", "Location", "Capacity", "Current Status", "Next Booking", "Actions"].map((heading) => <th key={heading} className="px-4 py-3 text-left text-[10px] font-semibold uppercase tracking-wider text-slate-400">{heading}</th>)}</tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-sm">
                  {tableRows.length > 0 ? tableRows.map(({ device, next, tableStatus }) => (
                    <tr key={device.id} className="hover:bg-slate-50/50">
                      <td className="px-4 py-3 font-semibold text-slate-900">{device.table_name || device.name}</td>
                      <td className="px-4 py-3 text-slate-500">{device.region || device.area || "Primary"}</td>
                      <td className="px-4 py-3 text-slate-500">{device.capacity || "-"}</td>
                      <td className="px-4 py-3"><TableStatusBadge status={tableStatus} /></td>
                      <td className="px-4 py-3 text-xs text-slate-500">{next ? `${formatTime(next.reservationTime, locale, timezone)} - ${next.customerName} (${next.guestNo} guests)` : "No upcoming booking"}</td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap gap-2">
                          {String(device.action || "active") === "hold" ? (
                            <button type="button" onClick={() => setTableAvailability(device.id, "active")} className="inline-flex h-8 items-center rounded-lg border border-emerald-200 px-2 text-xs font-medium text-emerald-700 hover:bg-emerald-50"><Unlock className="mr-1 h-3 w-3" strokeWidth={1.8} />Free</button>
                          ) : (
                            <button type="button" onClick={() => setTableAvailability(device.id, "hold")} className="inline-flex h-8 items-center rounded-lg border border-slate-200 px-2 text-xs font-medium text-slate-600 hover:bg-slate-50"><Lock className="mr-1 h-3 w-3" strokeWidth={1.8} />Block</button>
                          )}
                          <button type="button" onClick={() => next ? setSelectedReservation(next) : toast("No active booking for this table")} className="inline-flex h-8 items-center rounded-lg border border-blue-200 px-2 text-xs font-medium text-blue-700 hover:bg-blue-50"><Eye className="mr-1 h-3 w-3" strokeWidth={1.8} />View Booking</button>
                          <button type="button" onClick={() => next ? extendReservation(next) : toast("No active booking for this table")} className="inline-flex h-8 items-center rounded-lg border border-slate-200 px-2 text-xs font-medium text-slate-600 hover:bg-slate-50"><Timer className="mr-1 h-3 w-3" strokeWidth={1.8} />Extend</button>
                          <button type="button" onClick={loadReservationDevices} className="inline-flex h-8 items-center rounded-lg border border-blue-200 px-2 text-xs font-medium text-blue-700 hover:bg-blue-50"><RefreshCw className="mr-1 h-3 w-3" strokeWidth={1.8} />Refresh</button>
                        </div>
                      </td>
                    </tr>
                  )) : <tr><td colSpan={6} className="px-6 py-12 text-center text-sm text-slate-500">No tables found</td></tr>}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {tab === "history" && (
        <div>
          <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
            <KpiCard label="Total Past" value={historyStats.total} color="bg-slate-400" />
            <KpiCard label="Completed" value={historyStats.completed} color="bg-emerald-500" />
            <KpiCard label="No-Shows" value={historyStats.noShows} color="bg-rose-500" />
            <KpiCard label="Avg Party" value={historyStats.avgParty} color="bg-[#0055FE]" />
          </div>

          <div className="mb-6 grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="rounded-lg border border-slate-200 bg-white p-5">
              <h3 className="mb-4 text-sm font-bold text-slate-900">Booking Source</h3>
              <div className="space-y-3">
                {sourceStats.map(({ source, count, pct }) => (
                  <div key={source}>
                    <div className="mb-1.5 flex items-center justify-between"><span className="text-xs font-medium text-slate-700">{sourceConfig[source].label}</span><span className="text-xs text-slate-400">{count} · {pct}%</span></div>
                    <div className="h-1.5 overflow-hidden rounded-full bg-slate-100"><div className="h-full rounded-full transition-all duration-500" style={{ width: `${pct}%`, backgroundColor: sourceConfig[source].color }} /></div>
                  </div>
                ))}
              </div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-white p-5">
              <div className="mb-4 flex items-center justify-between"><h3 className="text-sm font-bold text-slate-900">Busiest Hours</h3><span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-500">Peak {String(busiestHours.peak.hour).padStart(2, "0")}:00</span></div>
              <div className="flex h-16 items-end gap-0.5">
                {busiestHours.hours.map(({ hour, count }) => <div key={hour} className="flex-1 rounded-t" style={{ height: `${Math.max(8, (count / busiestHours.max) * 100)}%`, backgroundColor: count === 0 ? "#F1F5F9" : hour === busiestHours.peak.hour ? BRAND : "#BFDBFE" }} />)}
              </div>
              <div className="mt-2 grid grid-cols-4 text-[8px] leading-none text-slate-300"><span>00:00</span><span>06:00</span><span>12:00</span><span>18:00</span></div>
            </div>
          </div>

          <div className="mb-3 flex flex-wrap items-center gap-2 rounded-lg border border-slate-200 bg-white px-4 py-3">
            <div className="relative min-w-[140px] flex-1 sm:max-w-xs"><Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" strokeWidth={1.8} /><input value={historySearch} onChange={(event) => setHistorySearch(event.target.value)} placeholder="Search history" className="h-8 w-full rounded-md border border-slate-200 pl-8 pr-2 text-xs outline-none focus:border-[#0055FE]" /></div>
            <select value={historyStatus} onChange={(event) => setHistoryStatus(event.target.value)} className="h-8 rounded-md border border-slate-200 px-2 text-xs text-slate-600"><option value="all">All statuses</option>{Object.entries(statusConfig).map(([key, value]) => <option key={key} value={key}>{value.label}</option>)}</select>
            <select value={historySource} onChange={(event) => setHistorySource(event.target.value)} className="h-8 rounded-md border border-slate-200 px-2 text-xs text-slate-600"><option value="all">All sources</option>{Object.entries(sourceConfig).map(([key, value]) => <option key={key} value={key}>{value.label}</option>)}</select>
            <CalendarDays className="h-3.5 w-3.5 text-slate-400" strokeWidth={1.8} /><input type="date" value={historyStart} onChange={(event) => setHistoryStart(event.target.value)} className="h-8 rounded-md border border-slate-200 px-2 text-xs" /><span className="text-slate-300">-</span><input type="date" value={historyEnd} onChange={(event) => setHistoryEnd(event.target.value)} className="h-8 rounded-md border border-slate-200 px-2 text-xs" />
            <button type="button" onClick={exportHistory} className="ml-auto inline-flex h-8 items-center gap-1.5 rounded-md border border-slate-200 px-3 text-xs font-medium text-slate-600 hover:bg-slate-50"><Download className="h-3.5 w-3.5" strokeWidth={1.8} />Export CSV</button>
          </div>

          <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
            <div className="overflow-x-auto">
              <table className="w-full text-left">
                <thead className="border-b border-slate-100 bg-slate-50/60"><tr>{["Guest", "Date & Time", "Guests", "Table", "Duration", "Source", "Status", ""].map((heading) => <th key={heading} className="px-4 py-3 text-[10px] font-bold uppercase tracking-wider text-slate-400">{heading}</th>)}</tr></thead>
                <tbody>
                  {historyRows.length > 0 ? historyRows.map((reservation) => (
                    <Fragment key={reservation.id}>
                      <tr key={reservation.id} onClick={() => setExpandedHistoryId(expandedHistoryId === reservation.id ? null : reservation.id)} className="cursor-pointer border-b border-slate-50 transition-colors hover:bg-slate-50/60">
                        <td className="px-4 py-3"><div className="flex items-center gap-2"><span className="flex h-7 w-7 items-center justify-center rounded-full bg-slate-100 text-[11px] font-bold text-slate-500">{initials(reservation.customerName)}</span><div><p className="text-xs font-semibold text-slate-900">{reservation.customerName}</p><p className="text-[10px] text-slate-400">{reservation.cellNumber}</p></div></div></td>
                        <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-500">{formatShortDateTime(reservation.reservationTime, locale, timezone)}</td>
                        <td className="px-4 py-3 text-xs text-slate-500"><Users className="mr-1 inline h-3 w-3 text-slate-400" strokeWidth={1.8} />{reservation.guestNo}</td>
                        <td className="px-4 py-3 text-xs text-slate-500">{reservation.tableName}</td>
                        <td className="px-4 py-3 text-xs text-slate-400">{reservation.duration}</td>
                        <td className="px-4 py-3"><SourceBadge source={reservation.sourceKey} /></td>
                        <td className="px-4 py-3"><StatusBadge status={reservation.statusKey} /></td>
                        <td className="px-4 py-3"><ChevronDown className={`h-3.5 w-3.5 text-slate-300 transition-transform ${expandedHistoryId === reservation.id ? "rotate-180" : ""}`} /></td>
                      </tr>
                      {expandedHistoryId === reservation.id && <tr className="border-b border-slate-100 bg-slate-50/80"><td colSpan={8} className="px-6 py-4"><div className="grid grid-cols-2 gap-4 text-xs sm:grid-cols-4"><div><p className="mb-0.5 text-[10px] font-semibold uppercase tracking-wide text-slate-400">Email</p><p className="text-slate-700">{reservation.email || "-"}</p></div><div><p className="mb-0.5 text-[10px] font-semibold uppercase tracking-wide text-slate-400">Occasion</p><p className="text-slate-700">{reservation.occasion}</p></div><div><p className="mb-0.5 text-[10px] font-semibold uppercase tracking-wide text-slate-400">Seating</p><p className="text-slate-700">{reservation.seating}</p></div><div><p className="mb-0.5 text-[10px] font-semibold uppercase tracking-wide text-slate-400">Request</p><p className="text-slate-700">{reservation.customRequest || "-"}</p></div></div></td></tr>}
                    </Fragment>
                  )) : <tr><td colSpan={8} className="px-6 py-12 text-center text-sm text-slate-500">No reservation history found</td></tr>}
                </tbody>
              </table>
            </div>
            <div className="flex items-center justify-between border-t border-slate-100 px-4 py-3 text-xs text-slate-400">
              <span>{historyRows.length} of {historyCount} reservations</span>
              <div className="flex items-center gap-2">
                <button type="button" onClick={() => setHistoryPage((page) => Math.max(1, page - 1))} disabled={historyPage === 1} className="rounded-md border border-slate-200 px-2.5 py-1 text-slate-600 disabled:opacity-40">Previous</button>
                <span>Page {historyPage}</span>
                <button type="button" onClick={() => setHistoryPage((page) => page + 1)} disabled={historyPage * 10 >= historyCount} className="rounded-md border border-slate-200 px-2.5 py-1 text-slate-600 disabled:opacity-40">Next</button>
              </div>
            </div>
          </div>
        </div>
      )}

      {selectedReservation && (
        <div className="fixed inset-0 z-50">
          <button type="button" aria-label="Close reservation details" onClick={() => setSelectedReservation(null)} className="absolute inset-0 bg-black/30 backdrop-blur-[2px]" />
          <aside className="absolute inset-y-0 right-0 w-full max-w-md overflow-y-auto bg-white shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 p-5">
              <h2 className="inline-flex items-center text-base font-semibold text-slate-900"><CalendarCheck className="mr-2 h-4 w-4 text-[#0055FE]" strokeWidth={1.8} />Reservation Details</h2>
              <button type="button" onClick={() => setSelectedReservation(null)} className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 hover:bg-slate-50 hover:text-slate-700"><X className="h-4 w-4" strokeWidth={1.8} /></button>
            </div>
            <div className="space-y-5 p-5">
              <section>
                <p className="text-lg font-bold text-slate-900">{selectedReservation.customerName}</p>
                <p className="mt-0.5 text-xs text-slate-400">#{String(selectedReservation.id).padStart(8, "0").slice(0, 8).toUpperCase()}</p>
                <div className="mt-2 flex flex-wrap gap-2"><StatusBadge status={selectedReservation.statusKey} /><SourceBadge source={selectedReservation.sourceKey} /></div>
                <button type="button" onClick={() => openWhatsApp(selectedReservation.cellNumber)} className="mt-3 inline-flex items-center rounded-lg bg-[#25D366] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#1ea855]"><MessageCircle className="mr-1.5 h-3.5 w-3.5" strokeWidth={2} />Message on WhatsApp</button>
              </section>

              <section className="rounded-xl bg-slate-50 p-4">
                <p className="mb-3 text-[10px] font-semibold uppercase tracking-wider text-slate-400">Booking Info</p>
                <div className="grid grid-cols-2 gap-3 text-sm">
                  {[{ label: "Date", value: new Date(selectedReservation.reservationTime).toLocaleDateString(locale, { day: "2-digit", month: "short", year: "numeric", timeZone: timezone }) }, { label: "Time", value: formatTime(selectedReservation.reservationTime, locale, timezone) }, { label: "Table", value: selectedReservation.tableName }, { label: "Guests", value: selectedReservation.guestNo }, { label: "Duration", value: selectedReservation.duration }, { label: "Occasion", value: selectedReservation.occasion }, { label: "Seating", value: selectedReservation.seating }].map((field) => <div key={field.label}><p className="mb-0.5 text-[10px] text-slate-400">{field.label}</p><p className="font-semibold text-slate-800">{field.value}</p></div>)}
                </div>
              </section>

              <section>
                <p className="mb-3 text-[10px] font-semibold uppercase tracking-wider text-slate-400">Contact</p>
                <div className="space-y-2"><p className="flex items-center gap-2 text-sm text-slate-700"><Phone className="h-3.5 w-3.5 text-slate-400" strokeWidth={1.8} />{selectedReservation.cellNumber || "-"}</p><p className="flex items-center gap-2 text-sm text-slate-700"><Mail className="h-3.5 w-3.5 text-slate-400" strokeWidth={1.8} />{selectedReservation.email || "-"}</p></div>
              </section>

              <section className="rounded-lg border border-amber-100 bg-amber-50 p-3"><p className="text-sm text-slate-700">{selectedReservation.customRequest || "No special requests recorded."}</p></section>

              <section>
                <p className="mb-3 text-[10px] font-semibold uppercase tracking-wider text-slate-400">Activity Timeline</p>
                {[{ label: "Reservation created", time: selectedReservation.createdAt }, { label: `Current status: ${statusConfig[selectedReservation.statusKey].label}`, time: selectedReservation.updatedAt }].map((event, index, arr) => <div key={event.label} className="flex items-start gap-3 pb-3"><div className="flex flex-col items-center"><span className="mt-1 h-2 w-2 rounded-full bg-[#0055FE]" />{index < arr.length - 1 && <span className="mt-1 min-h-4 w-px bg-slate-200" />}</div><div><p className="text-xs font-medium text-slate-700">{event.label}</p><p className="text-[10px] text-slate-400">{event.time ? relativeTime(event.time) : "-"}</p></div></div>)}
              </section>
            </div>
          </aside>
        </div>
      )}

      {createMode === "walk_in" && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <button type="button" aria-label="Close quick walk-in backdrop" onClick={() => setCreateMode(null)} className="absolute inset-0 bg-black/60" />
          <section role="dialog" aria-modal="true" aria-labelledby="quick-walk-in-title" className="relative z-10 w-full max-w-[440px] rounded-[14px] border border-slate-200 bg-white px-7 pb-7 pt-6 shadow-2xl">
            <div className="flex items-start justify-between gap-4">
              <div>
                <div className="flex items-center gap-2">
                  <ArrowRight className="h-4 w-4 text-amber-500" strokeWidth={2} />
                  <h2 id="quick-walk-in-title" className="text-lg font-bold text-slate-900">Quick Walk-in</h2>
                </div>
                <p className="mt-1 text-sm text-slate-400">Seat a customer immediately</p>
              </div>
              <button type="button" aria-label="Close quick walk-in" onClick={() => setCreateMode(null)} className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-50 hover:text-slate-800">
                <X className="h-4 w-4" strokeWidth={2} />
              </button>
            </div>

            <div className="mt-8 space-y-5">
              <label className="block">
                <span className="mb-1 block text-[13px] font-medium text-slate-600">Table *</span>
                <span className="relative block">
                  <select value={createForm.tableId} onChange={(event) => updateCreateForm("tableId", event.target.value)} required className="h-12 w-full appearance-none rounded-[10px] border border-[#3478F6] bg-white px-3 pr-10 text-sm text-slate-700 outline-none ring-1 ring-[#3478F6]/30 focus:border-[#0055FE] focus:ring-[#0055FE]/30">
                    <option value="">Select available table</option>
                    {availableWalkInTables.map((device: any) => <option key={device.id} value={device.id}>{device.table_name || device.name || `Table ${device.id}`}</option>)}
                  </select>
                  <ChevronDown className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" strokeWidth={1.8} />
                </span>
              </label>

              <div>
                <span className="mb-1 block text-[13px] font-medium text-slate-600">Guests *</span>
                <div className="grid grid-cols-[38px_minmax(0,1fr)_38px] gap-2">
                  <button
                    type="button"
                    aria-label="Decrease guests"
                    onClick={() => updateCreateForm("guestCount", String(Math.max(1, (Number(createForm.guestCount) || 1) - 1)))}
                    disabled={(Number(createForm.guestCount) || 1) <= 1}
                    className="h-12 rounded-[10px] border border-slate-700 bg-white text-lg text-slate-700 transition-colors hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    −
                  </button>
                  <div className="flex h-12 items-center justify-center rounded-[10px] border border-slate-200 bg-white text-sm font-medium text-slate-700 shadow-sm">{Math.max(1, Number(createForm.guestCount) || 1)}</div>
                  <button
                    type="button"
                    aria-label="Increase guests"
                    onClick={() => updateCreateForm("guestCount", String((Number(createForm.guestCount) || 1) + 1))}
                    className="h-12 rounded-[10px] border border-slate-700 bg-white text-lg text-slate-700 transition-colors hover:bg-slate-50"
                  >
                    +
                  </button>
                </div>
              </div>

              <label className="block">
                <span className="mb-1 block text-[13px] font-medium text-slate-600">Name (optional)</span>
                <input value={createForm.customerName} onChange={(event) => updateCreateForm("customerName", event.target.value)} placeholder="Leave blank if not given" className="h-12 w-full rounded-[10px] border border-slate-200 px-3 text-sm text-slate-700 shadow-sm outline-none placeholder:text-slate-400 focus:border-[#0055FE]" />
              </label>

              <label className="block">
                <span className="mb-1 block text-[13px] font-medium text-slate-600">Duration</span>
                <span className="relative block">
                  <select value={createForm.durationMinutes} onChange={(event) => updateCreateForm("durationMinutes", event.target.value)} className="h-12 w-full appearance-none rounded-[10px] border border-slate-200 bg-white px-3 pr-10 text-sm text-slate-700 shadow-sm outline-none focus:border-[#0055FE]">
                    {[30, 45, 60, 75, 90, 120, 150, 180].map((minutes) => <option key={minutes} value={minutes}>{minutes} min</option>)}
                  </select>
                  <ChevronDown className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" strokeWidth={1.8} />
                </span>
              </label>
            </div>

            <button type="button" onClick={submitCreateReservation} disabled={actionLoading} className="mt-7 inline-flex h-12 w-full items-center justify-center gap-4 rounded-[10px] bg-[#7EDCB8] px-4 text-sm font-semibold text-white transition-colors hover:bg-[#69D3AA] disabled:cursor-not-allowed disabled:opacity-60">
              <ArrowRight className="h-4 w-4" strokeWidth={2.2} />
              {actionLoading ? "Seating..." : "Seat Immediately"}
            </button>
          </section>
        </div>
      )}

      {createMode === "reservation" && (
        <div className="fixed inset-0 z-50">
          <button type="button" aria-label="Close create reservation backdrop" onClick={() => setCreateMode(null)} className="absolute inset-0 bg-black/30 backdrop-blur-[2px]" />
          <div className="absolute left-1/2 top-1/2 w-[calc(100%-2rem)] max-w-lg -translate-x-1/2 -translate-y-1/2 rounded-2xl bg-white shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
              <div>
                <h2 className="text-base font-bold text-slate-900">New Reservation</h2>
                <p className="text-xs text-slate-400">Creates a confirmed dashboard reservation.</p>
              </div>
              <button type="button" aria-label="Close create reservation" onClick={() => setCreateMode(null)} className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 hover:bg-slate-50 hover:text-slate-700"><X className="h-4 w-4" strokeWidth={1.8} /></button>
            </div>
            <div className="grid gap-3 p-5 sm:grid-cols-2">
              <label className="sm:col-span-2">
                <span className="mb-1 block text-xs font-medium text-slate-600">Customer name <span className="text-red-500">*</span></span>
                <input value={createForm.customerName} onChange={(event) => updateCreateForm("customerName", event.target.value)} required className="h-10 w-full rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-[#0055FE]" />
              </label>
              <label>
                <span className="mb-1 block text-xs font-medium text-slate-600">Phone <span className="text-red-500">*</span></span>
                <input value={createForm.phone} onChange={(event) => updateCreateForm("phone", event.target.value)} required className="h-10 w-full rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-[#0055FE]" />
              </label>
              <label>
                <span className="mb-1 block text-xs font-medium text-slate-600">Email <span className="text-slate-400">(optional)</span></span>
                <input type="email" value={createForm.email} onChange={(event) => updateCreateForm("email", event.target.value)} placeholder="guest@example.com" className="h-10 w-full rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-[#0055FE]" />
              </label>
              <label>
                <span className="mb-1 block text-xs font-medium text-slate-600">Table <span className="text-red-500">*</span></span>
                <select value={createForm.tableId} onChange={(event) => updateCreateForm("tableId", event.target.value)} required className="h-10 w-full rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-[#0055FE]">
                  <option value="">Select table</option>
                  {reservationDevices.map((device: any) => <option key={device.id} value={device.id}>{device.table_name || device.name || `Table ${device.id}`} ({device.capacity || 0} seats)</option>)}
                </select>
              </label>
              <label>
                <span className="mb-1 block text-xs font-medium text-slate-600">Guests <span className="text-red-500">*</span></span>
                <input type="number" min="1" value={createForm.guestCount} onChange={(event) => updateCreateForm("guestCount", event.target.value)} required className="h-10 w-full rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-[#0055FE]" />
              </label>
              <label>
                <span className="mb-1 block text-xs font-medium text-slate-600">Date <span className="text-red-500">*</span></span>
                <input type="date" value={createForm.date} onChange={(event) => updateCreateForm("date", event.target.value)} required className="h-10 w-full rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-[#0055FE]" />
              </label>
              <label>
                <span className="mb-1 block text-xs font-medium text-slate-600">Time <span className="text-red-500">*</span></span>
                <input type="time" value={createForm.time} onChange={(event) => updateCreateForm("time", event.target.value)} required className="h-10 w-full rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-[#0055FE]" />
              </label>
              <label className="sm:col-span-2">
                <span className="mb-1 block text-xs font-medium text-slate-600">Duration minutes <span className="text-red-500">*</span></span>
                <input type="number" min="15" step="15" value={createForm.durationMinutes} onChange={(event) => updateCreateForm("durationMinutes", event.target.value)} required className="h-10 w-full rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-[#0055FE]" />
              </label>
              <label className="sm:col-span-2">
                <span className="mb-1 block text-xs font-medium text-slate-600">Special request</span>
                <textarea value={createForm.customRequest} onChange={(event) => updateCreateForm("customRequest", event.target.value)} rows={3} className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-[#0055FE]" />
              </label>
            </div>
            <div className="flex justify-end gap-2 border-t border-slate-100 px-5 py-4">
              <button type="button" onClick={() => setCreateMode(null)} className="h-9 rounded-lg border border-slate-200 px-4 text-sm font-medium text-slate-600 hover:bg-slate-50">Cancel</button>
              <button type="button" onClick={submitCreateReservation} disabled={actionLoading} className="h-9 rounded-lg bg-[#0055FE] px-4 text-sm font-semibold text-white hover:bg-[#0047D1] disabled:opacity-60">
                {actionLoading ? "Saving..." : "Create Reservation"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default ScreenRestaurantReservations;
