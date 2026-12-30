import { useQuery } from "@tanstack/react-query";
import axios from "@/lib/axios";
import { useRole } from "@/hooks/useRole";
import { MANAGER_DASHBOARD_PATHS } from "@/lib/auth";

export type Portal = "ts" | "qr";
export type Unit = "g" | "kg" | "ml" | "l" | "pieces";
export type Category = { id: string; name: string };
export type Station = "kitchen" | "bar";
export type Accuracy = "good" | "needs_count" | "unreliable" | null;
export type Material = {
  id: string; name: string; unit: Unit; categoryId: string; category: string; image: string;
  stockQuantity: string; minimumQuantity: string; effectiveMinimum: string; reservedQuantity: string;
  status: "normal" | "low_stock" | "out_of_stock" | "negative_stock"; accuracy: Accuracy;
  station: Station; yieldPercent: string; countFrequency: "daily" | "weekly"; lastCountedAt: string | null;
  lastPurchaseDate: string | null; unitCost?: string | null; countDue: boolean;
  shelfLifeDays: number | null; preferredSupplierId: string | null;
};
export type Batch = {
  id: string; material: string; batchNumber: string; unit: Unit; quantityReceived: string; quantityRemaining: string;
  purchaseDate: string; expiryDate: string | null; remainingDays: number | null; status: string; useFirst: boolean;
  unitCost?: string | null; valueAtRisk?: string;
};
export type PurchaseLine = { id: number; materialId: string; material: string; quantity: string; expiryDate: string | null; unitPrice?: string | null };
export type Purchase = {
  id: string; purchaseNumber: string; purchaseDate: string; status: "draft" | "received"; supplier: string;
  lineCount: number; totalAmount?: string; taxAmount?: string; discountAmount?: string; pricesMissing?: boolean; lines?: PurchaseLine[];
};
export type Supplier = {
  id: string; name: string; contactPerson: string; phone: string; email: string; taxNumber: string;
  address: string; notes: string; purchaseCount: number; totalSpend: string;
};
export type Alert = {
  id: string; title: string; message: string; type: string; materialId: string | null; since: string | null;
  currentQuantity?: string; minimumQuantity?: string; reservedQuantity?: string; unit?: Unit; batchNumber?: string;
  variance?: string | null; variancePercent?: string | null; menuItemId?: number | null; suggestion: string;
};
export type Row = Record<string, string | number | boolean | null | undefined>;
export type Deduction = {
  id: number; item: string; orderId: string; orderItemId: number; source: "staff" | "qr" | "dish";
  status: "deducted" | "needs_recipe" | "not_tracked"; createdAt: string; disposition: string; correctable: boolean;
};
export type Named = { id: string; name: string };
export type Readiness = {
  materials: number; uncounted: Named[]; items: number; untracked: number; unlinkedItems: { id: number; name: string }[];
  missingDoubles: { id: number; name: string }[]; missingCosts: number;
};
export type Tracking = {
  status: "not_started" | "active" | "paused"; startedAt: string | null; pausedAt: string | null; pauseReason: string;
  /** Set only while a free trial is what gives access. */
  trialEndsOn?: string | null;
  readiness?: Readiness | null; pauses?: { from: string; to: string | null; reason: string }[];
};
export type AccuracySummary = {
  coverage: { percent: number | null; sold: number; missing: number }; target: number;
  good: number; needsCount: number; unreliable: number; lastFullCount: string | null; warnings: string[];
};
export type NeedsRecipe = { menuItemId: number | null; item: string; sold: number; since: string; missingIngredients: string[]; reason: string };
export type UnpaidOrder = {
  source: "staff" | "qr"; orderId: string; table: string; station: string; status: string; live: boolean; createdAt: string;
  total: string; paid: string; items: { name: string; quantity: number }[];
};
export type Overview = {
  restaurant: string; currency?: string; categories: Category[]; materials: Material[]; batches: Batch[];
  recentPurchases: Purchase[]; alerts: Alert[]; summary: Record<string, string | number>; tracking: Tracking;
  accuracy: AccuracySummary | null; needsRecipe?: NeedsRecipe[]; unpaidOrders?: UnpaidOrder[]; today?: StockDay | null;
};
export type Settings = {
  enabled: boolean; categories: Category[]; currency: string; taxLabel: string;
  expirySoonDays: number; expiryWatchDays: number; lowStockMode: "minimum" | "average_usage"; digestTime: string;
  alertTypes: string[]; alertEmails: string[]; costMethod: "average" | "last"; varianceThreshold: number;
  ownCategoryOnly: boolean; hideOutOfStock: boolean; emailStatus: "connected" | "not_connected"; digestSentOn: string | null;
};
/** What happened to stock in a period: today so far, or a closed day. */
export type StockDay = {
  unitsSold: number; soldWithoutRecipe: number; costOfSales: string; wasteCost: string; writeOffCost: string;
  counts: number; highVariance: number; varianceCost: string;
};
export type MaterialDetail = Material & {
  batches: Batch[]; movements: Row[];
  counts: { countedAt: string; expected: string; counted: string; variance: string; variancePercent: string | null; high: boolean; actor: string }[];
};
export type ItemLink = { id: number; name: string; category: string; linked: boolean; tracked: boolean; requiresMeasure: boolean };
export type PrepRecipe = { id: string; name: string; outputQuantity: string; unit: Unit; material: string };
export type Feature = { entitled: boolean; enabled: boolean; currency: string; tracking: Tracking | null };
export type Scope = { portal: Portal; restaurantId?: number; userId?: number };
export const inventoryKey = ({ portal, restaurantId, userId }: Scope) => ["inventory", portal, restaurantId, userId] as const;
export const criticalAlerts = ["negative_stock", "out_of_stock", "expired", "unpaid_orders"];
/** The page where an alert can be dealt with. */
export function alertPath(alert: Alert, inventoryUrl: string) {
  if (alert.menuItemId) return `${inventoryUrl.replace(/inventory$/, "recipes")}?itemId=${alert.menuItemId}`;
  return alert.materialId ? `${inventoryUrl}?materialId=${alert.materialId}` : inventoryUrl;
}
export const units: Unit[] = ["g", "kg", "ml", "l", "pieces"];
export const reasons = ["Kitchen use", "Staff meal", "Complimentary", "Wastage", "Testing", "Damaged", "Expired", "Transfer out"];

export function useInventoryScope(portal: Portal) {
  const { userInfo, userRole } = useRole();
  const scope = { portal, userId: userInfo?.id, restaurantId: userInfo?.restaurants?.[0]?.id };
  return { scope, role: userRole, manager: userRole === "owner" || userRole === "manager" };
}

export async function getInventory<T>(scope: Scope, path: string, signal?: AbortSignal, extra?: Record<string, string | number>) {
  return (await axios.get<T>(`/api/staff/inventory/${path}/`, {
    signal, params: { ...extra, portal: scope.portal, restaurantId: scope.restaurantId },
  })).data;
}

export async function saveInventory<T>(scope: Scope, path: string, method: "post" | "put" | "patch", data: unknown) {
  return (await axios[method]<T>(`/api/staff/inventory/${path}/`, data, {
    params: { portal: scope.portal, restaurantId: scope.restaurantId },
  })).data;
}

export function useInventoryFeature(scope: Scope, enabled: boolean) {
  return useQuery({
    queryKey: [...inventoryKey(scope), "feature"],
    queryFn: ({ signal }) => getInventory<Feature>(scope, "feature", signal),
    enabled: enabled && Boolean(scope.userId), retry: false, staleTime: 10000, refetchInterval: 20000,
  });
}

export function inventoryPath(portal: Portal, role?: string | null) {
  const area = role === "chef" ? "chef" : role === "bartender" ? "station" : null;
  return `${area ? `/${portal}/${area}admindashboard` : MANAGER_DASHBOARD_PATHS[portal]}/inventory`;
}

export function wholeLabel(value: string) {
  return value.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[_-]+/g, " ").toLowerCase().replace(/^./, (letter) => letter.toUpperCase());
}

/** Read a chosen photo as a data URL, or explain why it cannot be used. */
export function readPhoto(file: File): Promise<string> {
  if (file.size > 2_000_000 || !["image/png", "image/jpeg", "image/webp"].includes(file.type)) {
    return Promise.reject(new Error("Choose a JPEG, PNG or WebP photo smaller than 2 MB."));
  }
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ""));
    reader.onerror = () => reject(new Error("The photo could not be read. Choose it again."));
    reader.readAsDataURL(file);
  });
}

export function dateText(value: string | null | undefined, time = false) {
  if (!value) return "—";
  const parsed = new Date(value.length === 10 ? value + "T12:00:00" : value);
  if (Number.isNaN(parsed.getTime())) return value;
  return time ? parsed.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })
    : parsed.toLocaleDateString(undefined, { dateStyle: "medium" });
}

export const quantityText = (value: string | number | undefined) =>
  Number(value ?? 0).toLocaleString(undefined, { maximumFractionDigits: 3 });

export const moneyText = (value: string | number | null | undefined, currency = "AED") =>
  value == null ? "—" : new Intl.NumberFormat(undefined, { style: "currency", currency }).format(Number(value));
