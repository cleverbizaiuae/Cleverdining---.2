import { useQuery } from "@tanstack/react-query";
import axios from "@/lib/axios";
import { useRole } from "@/hooks/useRole";

export type Portal = "ts" | "qr";
export type Unit = "g" | "kg" | "ml" | "l" | "pieces";
export type Category = { id: string; name: string };
export type Material = {
  id: string; name: string; unit: Unit; categoryId: string; category: string; image: string;
  stockQuantity: string; minimumQuantity: string; effectiveMinimum: string; status: string;
  shelfLifeDays: number | null; preferredSupplierId: string | null;
};
export type Batch = {
  id: string; material: string; batchNumber: string; unit: Unit; quantityReceived: string; quantityRemaining: string;
  purchaseDate: string; expiryDate: string | null; remainingDays: number | null; status: string; useFirst: boolean;
  unitCost?: string | null; valueAtRisk?: string;
};
export type Purchase = {
  id: string; purchaseNumber: string; purchaseDate: string; status: "draft" | "received"; supplier: string;
  lineCount: number; totalAmount?: string; pricesMissing?: boolean;
};
export type Supplier = {
  id: string; name: string; contactPerson: string; phone: string; email: string; taxNumber: string;
  address: string; notes: string; purchaseCount: number; totalSpend: string;
};
export type Alert = {
  id: string; title: string; message: string; type: string; materialId: string; since: string | null;
  currentQuantity?: string; minimumQuantity?: string; unit?: Unit; batchNumber?: string; suggestion: string;
};
export type Row = Record<string, string | number | boolean | null | undefined>;
export type Deduction = { id: number; item: string; orderId: string; orderItemId: number; source: "staff" | "qr"; status: "deducted" | "needs_recipe"; createdAt: string; disposition: string; correctable: boolean; details?: { reason?: string; missingIngredients?: string[]; exceeded?: boolean } };
export type StockDeduction = {
  orderId: string; source: "staff" | "qr"; status: "deducted" | "unresolved";
  tableName: string; tableNumber: string; deductedItems: number; unresolvedItems: number;
  exceeded: boolean; createdAt: string; items: Deduction[];
};
export type Overview = {
  restaurant: string; currency?: string; categories: Category[]; materials: Material[]; batches: Batch[];
  recentPurchases: Purchase[]; alerts: Alert[]; summary: Record<string, string | number>; needsRecipe?: Deduction[];
};
export type Settings = {
  enabled: boolean; recipesEnabled: boolean; categories: Category[]; currency: string; taxLabel: string;
  expirySoonDays: number; expiryWatchDays: number; lowStockMode: "minimum" | "average_usage"; digestTime: string;
  alertTypes: string[]; alertEmails: string[];
};
export type MaterialDetail = Material & { batches: Batch[]; movements: Row[] };
export type Recipe = { itemId: number; name: string; category: string; ingredients: { materialId: string; quantity: string; unit: string }[] };
export type Scope = { portal: Portal; restaurantId?: number; userId?: number };
export const inventoryKey = ({ portal, restaurantId, userId }: Scope) => ["inventory", portal, restaurantId, userId] as const;
export const units: Unit[] = ["g", "kg", "ml", "l", "pieces"];
export const reasons = ["Kitchen use", "Staff meal", "Complimentary", "Wastage", "Testing", "Damaged", "Expired", "Order use"];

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
    queryFn: ({ signal }) => getInventory<{ entitled: boolean; enabled: boolean; recipesEnabled: boolean; currency: string }>(scope, "feature", signal),
    enabled: enabled && Boolean(scope.userId), retry: false, staleTime: 10000, refetchInterval: 20000,
  });
}

export function inventoryPath(portal: Portal, manager: boolean) {
  return `/${portal}/${manager ? "manager" : "chef"}admindashboard/inventory`;
}

export function dateText(value: string | null | undefined, time = false) {
  if (!value) return "—";
  const parsed = new Date(value.length === 10 ? value + "T12:00:00" : value);
  if (Number.isNaN(parsed.getTime())) return value;
  return time ? parsed.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })
    : parsed.toLocaleDateString(undefined, { dateStyle: "medium" });
}

export const quantityText = (value: string | number | undefined) =>
  Number(value ?? 0).toLocaleString(undefined, { maximumFractionDigits: 4 });

export const moneyText = (value: string | number | null | undefined, currency = "AED") =>
  value == null ? "—" : new Intl.NumberFormat(undefined, { style: "currency", currency }).format(Number(value));
