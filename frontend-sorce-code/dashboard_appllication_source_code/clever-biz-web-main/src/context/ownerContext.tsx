/* eslint-disable @typescript-eslint/no-explicit-any */
import axiosInstance from "@/lib/axios";
import { MANAGER_DASHBOARD_BASES } from "@/lib/auth";
import { cachedGet, invalidateApiCache } from "@/lib/requestCache";
import {
  createContext,
  useContext,
  useState,
  ReactNode,
  useCallback,
  useEffect,
  useRef,
} from "react";
import { useLocation } from "react-router";
import toast from "react-hot-toast";
import { Member, FoodItem } from "@/types";
import { WebSocketContext } from "@/hooks/WebSocketProvider";
import { useRole } from "@/hooks/useRole";
import { useRestaurantContext } from "@/lib/useRestaurantContext";

export type MenuSection = "menu" | "bar";

// Define the type of each category (adjust fields based on actual API)
// Define the type of each category (adjust fields based on actual API)
export interface Category {
  id: number;
  Category_name: string;
  image?: string; // Mapped from imageUrl in spec if needed, or stick to backend naming
  parent_category?: number | null;
  display_order?: number;
  menu_section?: MenuSection;
}

export interface SubCategory {
  id: number;
  Category_name: string;
  parent_category: number;
  image?: string;
  display_order?: number;
}

// Define device item type
interface DeviceItem {
  id: number;
  table_name: string;
  table_url?: string | null;
  capacity?: number;
  restaurant: number;
  action: string;
  restaurant_name: string;
  username: string;
}
interface OrderItem {
  id: number;
  userName: string;
  guestNo: number;
  tableNo: string;
  orderedItems: number;
  timeOfOrder: string;
  orderId: string;
  status: "Pending" | "Completed" | "Served" | "Cancelled" | "Preparing";
}

// Define reservation item type
interface ReservationItem {
  id: number;
  reservationId: string;
  customerName: string;
  tableNo: string;
  tableName?: string;
  tableCapacity?: number | null;
  deviceName?: string;
  guestNo: number;
  cellNumber: string;
  email: string;
  reservationTime: string;
  endTime?: string | null;
  durationMinutes?: number;
  bufferMinutes?: number;
  customRequest: string;
  status?: string;
  source?: string;
  actualSeatedTime?: string | null;
  actualEndTime?: string | null;
  extensionMinutes?: number;
  statusReason?: string | null;
  createdAt?: string;
  updatedAt?: string;
  restaurant?: number;
}

// Define reservation status report type
interface ReservationStatusReport {
  total_active_accepted_reservations: number;
  last_month_reservations: number;
  running_month_reservations: number;
}

// Define device stats type
interface DeviceStats {
  total_devices: number;
  active_devices: number;
  hold_devices: number;
  restaurant: string;
  table_limit?: number;
  can_create_table?: boolean;
}

interface OrdersStats {
  total_ongoing_orders: number;
  ongoing_orders: number;
  today_completed_order_count: number;
  total_completed_orders: number;
  walk_ins?: number;
}

// Define the context type
interface OwnerContextType {
  categories: Category[];
  foodItems: FoodItem[];
  foodItemsCount: number;
  currentPage: number;
  searchQuery: string;
  orders: OrderItem[];
  ordersCount: number;
  ordersCurrentPage: number;
  ordersSearchQuery: string;
  reservations: ReservationItem[];
  reservationsCount: number;
  reservationsCurrentPage: number;
  reservationsSearchQuery: string;
  reservationStatusReport: ReservationStatusReport | null;
  allDevices: DeviceItem[];
  devicesSearchQuery: string;
  devicesCurrentPage: number;
  devicesCount: number;
  devicesError: string | null;
  ordersStats: OrdersStats | null;
  deviceStats: DeviceStats | null;
  members: Member[];
  membersSearchQuery: string;
  fetchCategories: () => Promise<void>;
  fetchFoodItems: (
    page?: number,
    search?: string,
    pageSize?: number
  ) => Promise<void>;
  fetchOrders: (page?: number, search?: string) => Promise<void>;
  fetchReservations: (
    page?: number,
    search?: string,
    date?: string
  ) => Promise<void>;
  fetchReservationStatusReport: () => Promise<void>;
  fetchAllDevices: (page?: number, search?: string) => Promise<void>;
  fetchDeviceStats: () => Promise<void>;
  fetchMembers: (search?: string) => Promise<void>;
  createMember: (formData: FormData) => Promise<void>;
  updateMemberStatus: (id: number, action: string) => Promise<void>;
  updateFoodItem: (id: number, formData: FormData) => Promise<void>;
  createFoodItem: (formData: FormData) => Promise<void>;
  deleteFoodItem: (id: number) => Promise<void>;
  updateAvailability: (id: number, available: boolean) => Promise<void>;
  updateOrderStatus: (id: number, status: string, showToast?: boolean) => Promise<void>;
  updateReservationStatus: (id: number, status: string) => Promise<void>;
  setCurrentPage: (page: number) => void;
  setSearchQuery: (query: string) => void;
  setOrdersCurrentPage: (page: number) => void;
  setOrdersSearchQuery: (query: string) => void;
  setReservationsCurrentPage: (page: number) => void;
  setReservationsSearchQuery: (query: string) => void;
  setAllDevices: (devices: DeviceItem[]) => void;
  setDevicesSearchQuery: (query: string) => void;
  setDevicesCurrentPage: (page: number) => void;
  setMembersSearchQuery: (query: string) => void;
  updateDeviceStatus: (id: number, action: string) => Promise<void>;

  // Category & SubCategory Management
  subCategories: SubCategory[];
  fetchSubCategories: () => Promise<void>;
  createCategory: (formData: FormData) => Promise<void>;
  updateCategory: (id: number, formData: FormData) => Promise<void>;
  deleteCategory: (id: number) => Promise<void>;
  createSubCategory: (formData: FormData) => Promise<void>;
  updateSubCategory: (id: number, formData: FormData) => Promise<void>;
  deleteSubCategory: (id: number) => Promise<void>;
  moveCategory: (id: number, direction: "up" | "down") => Promise<void>;
  moveSubCategory: (id: number, direction: "up" | "down") => Promise<void>;

  setOrders: React.Dispatch<React.SetStateAction<OrderItem[]>>;
  setReservations: React.Dispatch<React.SetStateAction<ReservationItem[]>>;
  setMembers: React.Dispatch<React.SetStateAction<Member[]>>;
  // Analytics & Selling Items State
  analytics: any;
  sellingItems: any[];
  isAnalyticsLoading: boolean;
  fetchAnalytics: (timeRange?: string, compare?: boolean, force?: boolean) => Promise<void>;
  fetchMostSellingItems: (force?: boolean) => Promise<void>;
}

// Create the context
export const OwnerContext = createContext<OwnerContextType | undefined>(
  undefined
);

const LIVE_CACHE_TTL_MS = 1_500;
const SUMMARY_CACHE_TTL_MS = 10_000;
const LIST_CACHE_TTL_MS = 20_000;
const REFERENCE_CACHE_TTL_MS = 120_000;

// Create the provider
export const OwnerProvider: React.FC<{ children: ReactNode }> = ({
  children,
}) => {
  const { userRole, isLoading } = useRole();

  const [categories, setCategories] = useState<Category[]>([]);
  const [subCategories, setSubCategories] = useState<SubCategory[]>([]);
  const [foodItems, setFoodItems] = useState<FoodItem[]>([]);

  const [foodItemsCount, setFoodItemsCount] = useState(0);
  const [currentPage, setCurrentPage] = useState(1);
  const [searchQuery, setSearchQuery] = useState("");
  const [orders, setOrders] = useState<OrderItem[]>([]);
  const [ordersCount, setOrdersCount] = useState(0);
  const [ordersCurrentPage, setOrdersCurrentPage] = useState(1);
  const [ordersSearchQuery, setOrdersSearchQuery] = useState("");
  const [reservations, setReservations] = useState<ReservationItem[]>([]);
  const [reservationsCount, setReservationsCount] = useState(0);
  const [reservationsCurrentPage, setReservationsCurrentPage] = useState(1);
  const [reservationsSearchQuery, setReservationsSearchQuery] = useState("");
  const reservationQueryRef = useRef<{ page: number; search: string; date?: string }>({
    page: 1,
    search: "",
  });
  const [reservationStatusReport, setReservationStatusReport] =
    useState<ReservationStatusReport | null>(null);
  const [allDevices, setAllDevices] = useState<DeviceItem[]>([]);
  const [devicesSearchQuery, setDevicesSearchQuery] = useState("");
  const [devicesCurrentPage, setDevicesCurrentPage] = useState(1);
  const [devicesCount, setDevicesCount] = useState(0);
  const [deviceStats, setDeviceStats] = useState<DeviceStats | null>(null);
  const [devicesError, setDevicesError] = useState<string | null>(null);
  const [ordersStats, setOrdersStats] = useState<OrdersStats | null>(null);
  const [members, setMembers] = useState<Member[]>([]);
  const [membersSearchQuery, setMembersSearchQuery] = useState("");
  const { response } = useContext(WebSocketContext);
  const location = useLocation();
  const { restaurantId } = useRestaurantContext();
  const currentPath = location.pathname;
  const isDashboardIndexPath =
    MANAGER_DASHBOARD_BASES.includes(currentPath) ||
    currentPath === "/staff" ||
    currentPath === "/chef";
  const isOrdersPath =
    currentPath.includes("/orders") ||
    currentPath === "/staffadmindashboard" ||
    currentPath === "/chefadmindashboard";


  // New State for Analytics & Selling Items
  const [analytics, setAnalytics] = useState<any>(null);
  const [sellingItems, setSellingItems] = useState<any[]>([]);
  const [isAnalyticsLoading, setIsAnalyticsLoading] = useState(false);

  // Define fetchAnalytics functions (hoisted for usage in effect)
  const fetchAnalytics = useCallback(async (timeRange = "year", compare = true, force = false) => {
    if (!userRole) return;
    try {
      setIsAnalyticsLoading(true);
      const res = await cachedGet("/owners/orders/analytics/", { params: { time_range: timeRange, compare } }, { ttlMs: 30_000, force });
      setAnalytics(res.data);
    } catch (err) {
      console.warn("Failed to load analytics", err);
    } finally {
      setIsAnalyticsLoading(false);
    }
  }, [userRole]);

  const fetchMostSellingItems = useCallback(async (force = false) => {
    if (!userRole) return;
    try {
      const res = await cachedGet("/owners/most-selling-items/", {}, { ttlMs: 30_000, force });
      setSellingItemDataState(res.data); // Use local state setter wrapper if needed, or direct setSellingItems
    } catch (err) {
      console.warn("Failed to load selling items", err);
    }
  }, [userRole]);

  // Wrapper to match interface (modify setSellingItems to match expected type if needed)
  const setSellingItemDataState = (data: any[]) => setSellingItems(data);


  // Keep the provider render-only. Each dashboard segment now loads only the
  // data it needs, which avoids a six-request waterfall on every route entry.

  const fetchCategories = useCallback(async () => {
    if (isLoading || !userRole) return;
    try {
      // Assuming generic endpoint pattern or specific one
      const endpoint = (userRole === "owner" || userRole === "manager" || userRole === "staff") ? "/owners/categories/" : "/api/chef/categories/";
      const res = await cachedGet(endpoint, { params: { restaurant_id: restaurantId } }, { ttlMs: REFERENCE_CACHE_TTL_MS });
      setCategories(res.data);
    } catch (err: any) {
      console.error("Failed to load categories.", err);
      // toast.error(`Failed to load categories: ${err.response?.status || 'Error'}`);
    }
  }, [userRole, isLoading, restaurantId]);

  const fetchSubCategories = useCallback(async () => {
    if (isLoading || !userRole) return;
    try {
      const endpoint = (userRole === "owner" || userRole === "manager" || userRole === "staff") ? "/owners/sub-categories/" : "/api/chef/sub-categories/";
      const res = await cachedGet(endpoint, { params: { restaurant_id: restaurantId } }, { ttlMs: REFERENCE_CACHE_TTL_MS });
      setSubCategories(res.data);
    } catch (err) {
      console.error("Failed to load sub-categories.");
    }
  }, [userRole, isLoading, restaurantId]);

  // CATEGORY CRUD
  const createCategory = useCallback(async (formData: FormData) => {
    try {
      const endpoint = (userRole === "owner" || userRole === "manager") ? "/owners/categories/" : "/api/staff/categories/";
      await axiosInstance.post(endpoint, formData, {
        params: { restaurant_id: restaurantId },
        headers: { "Content-Type": "multipart/form-data" },
      });
      invalidateApiCache("categories");
      toast.success("Category created successfully");
      fetchCategories();
    } catch (err) {
      console.error("Failed to create category", err);
      toast.error("Failed to create category");
      throw err;
    }
  }, [userRole, restaurantId, fetchCategories]);

  const updateCategory = useCallback(async (id: number, formData: FormData) => {
    try {
      const endpoint = (userRole === "owner" || userRole === "manager") ? `/owners/categories/${id}/` : `/api/staff/categories/${id}/`;
      await axiosInstance.patch(endpoint, formData, { headers: { "Content-Type": "multipart/form-data" } });
      invalidateApiCache("categories");
      toast.success("Category updated successfully");
      fetchCategories();
    } catch (err) {
      console.error("Failed to update category", err);
      toast.error("Failed to update category");
      throw err;
    }
  }, [userRole, fetchCategories]);

  const deleteCategory = useCallback(async (id: number) => {
    try {
      const endpoint = (userRole === "owner" || userRole === "manager") ? `/owners/categories/${id}/` : `/api/staff/categories/${id}/`;
      await axiosInstance.delete(endpoint);
      invalidateApiCache("categories");
      toast.success("Category deleted successfully");
      fetchCategories();
      fetchSubCategories(); // Cascade
    } catch (err) {
      console.error("Failed to delete category", err);
      toast.error("Failed to delete category");
      throw err;
    }
  }, [userRole, fetchCategories]);

  // SUBCATEGORY CRUD
  const createSubCategory = useCallback(async (formData: FormData) => {
    try {
      const endpoint = (userRole === "owner" || userRole === "manager") ? "/owners/sub-categories/" : "/api/staff/sub-categories/";
      const response = await axiosInstance.post(endpoint, formData, {
        params: { restaurant_id: restaurantId },
        headers: { "Content-Type": "multipart/form-data" },
      });
      invalidateApiCache("categories");
      toast.success("Sub-Category created successfully");
      const createdSubCategory = response?.data;
      if (createdSubCategory?.id) {
        setSubCategories((prev) => [createdSubCategory, ...prev.filter((c: any) => c.id !== createdSubCategory.id)]);
        setCategories((prev) => [createdSubCategory, ...prev.filter((c: any) => c.id !== createdSubCategory.id)]);
      } else {
        fetchSubCategories();
        fetchCategories();
      }
    } catch (err) {
      console.error("Failed to create sub-category", err);
      toast.error("Failed to create sub-category");
      throw err;
    }
  }, [userRole, restaurantId, fetchSubCategories, fetchCategories]);

  const updateSubCategory = useCallback(async (id: number, formData: FormData) => {
    try {
      const endpoint = (userRole === "owner" || userRole === "manager") ? `/owners/sub-categories/${id}/` : `/api/staff/sub-categories/${id}/`;
      const response = await axiosInstance.patch(endpoint, formData, { headers: { "Content-Type": "multipart/form-data" } });
      invalidateApiCache("categories");
      toast.success("Sub-Category updated successfully");
      const updatedSubCategory = response?.data;
      if (updatedSubCategory?.id) {
        setSubCategories((prev) => prev.map((c: any) => c.id === id ? updatedSubCategory : c));
        setCategories((prev) => prev.map((c: any) => c.id === id ? updatedSubCategory : c));
      } else {
        fetchSubCategories();
        fetchCategories();
      }
    } catch (err) {
      console.error("Failed to update sub-category", err);
      toast.error("Failed to update sub-category");
      throw err;
    }
  }, [userRole, fetchSubCategories, fetchCategories]);

  const deleteSubCategory = useCallback(async (id: number) => {
    try {
      const endpoint = (userRole === "owner" || userRole === "manager") ? `/owners/sub-categories/${id}/` : `/api/staff/sub-categories/${id}/`;
      await axiosInstance.delete(endpoint);
      invalidateApiCache("categories");
      toast.success("Sub-Category deleted successfully");
      setSubCategories((prev) => prev.filter((c: any) => c.id !== id));
      setCategories((prev) => prev.filter((c: any) => c.id !== id));
    } catch (err) {
      console.error("Failed to delete sub-category", err);
      toast.error("Failed to delete sub-category");
      throw err;
    }
  }, [userRole]);

  const moveCategory = useCallback(async (
    id: number,
    direction: "up" | "down",
  ) => {
    try {
      const endpoint =
        userRole === "owner" || userRole === "manager"
          ? `/owners/categories/${id}/move/`
          : `/api/staff/categories/${id}/move/`;
      await axiosInstance.post(endpoint, { direction });
      invalidateApiCache("categories");
      await fetchCategories();
    } catch (err) {
      console.error("Failed to reorder category", err);
      toast.error("Failed to reorder category");
      throw err;
    }
  }, [userRole, fetchCategories]);

  const moveSubCategory = useCallback(async (
    id: number,
    direction: "up" | "down",
  ) => {
    try {
      const endpoint =
        userRole === "owner" || userRole === "manager"
          ? `/owners/sub-categories/${id}/move/`
          : `/api/staff/sub-categories/${id}/move/`;
      await axiosInstance.post(endpoint, { direction });
      invalidateApiCache("categories");
      await Promise.all([fetchSubCategories(), fetchCategories()]);
    } catch (err) {
      console.error("Failed to reorder sub-category", err);
      toast.error("Failed to reorder sub-category");
      throw err;
    }
  }, [userRole, fetchSubCategories, fetchCategories]);

  const fetchFoodItems = useCallback(
    async (page: number = currentPage, search?: string, pageSize?: number) => {
      // Don't fetch if still loading or if userRole is null
      if (isLoading || !userRole) {
        return;
      }

      try {
        if (!["owner", "manager", "staff", "chef"].includes(userRole)) return;
        const endpoint = userRole === "chef" ? "/api/chef/items/" : "/owners/items/";
        const dashboardPageSize = isDashboardIndexPath && (userRole === "owner" || userRole === "manager") ? 1000 : undefined;
        const response = await cachedGet(endpoint, {
          params: { page, search, page_size: pageSize ?? dashboardPageSize, restaurant_id: restaurantId },
        }, { ttlMs: LIST_CACHE_TTL_MS });
        const { results, count } = response.data;
        const formattedItems = results.map((item: any) => ({
          id: item.id,
          image1: item.image1 ?? "",
          image: item.image1 ?? "https://source.unsplash.com/80x80/?food",
          item_name: item.item_name,
          name: item.item_name,
          price: parseFloat(item.price),
          category: item.category_name, // Display Name
          category_id: item.category,   // ID for editing
          category_name: item.category_name, // Explicit Name
          menu_section: item.menu_section === "bar" ? "bar" as const : "menu" as const,
          station_id: item.station_id === "bar" ? "bar" as const : "kitchen" as const,
          is_alcoholic: Boolean(item.is_alcoholic),
          double_upgrade_price: item.double_upgrade_price,
          sold_out_today: Boolean(item.sold_out_today),
          sub_category: item.sub_category ?? null,
          sub_category_id: item.sub_category ?? null,
          sub_category_name: item.sub_category_name ?? "",
          available: !!item.availability,
          availability: item.availability,
          description: item.description,
          discount_percentage: item.discount_percentage,
          video: item.video ?? null
        }));

        setFoodItems(formattedItems);
        setFoodItemsCount(count || 0);
        setCurrentPage(page);
      } catch (error) {
        console.error("Failed to load food items", error);
        // toast.error("Failed to load food items.");
      }
    },
    [currentPage, userRole, isLoading, isDashboardIndexPath, restaurantId]
  );

  const fetchOrders = useCallback(async (page?: number, search?: string) => {
    if (isLoading || !userRole) return;
    try {
      // Choose endpoint based on role
      let endpoint;
      if (userRole === "owner" || (userRole as string) === "manager") {
        endpoint = "/owners/orders/";
      } else if (userRole === "staff" || userRole === "chef") {
        // Route managers and chefs/staff to the Staff/Chef API
        // Note: The backend ChefStaffOrdersAPIView should handle 'manager' if they are ChefStaff
        endpoint = "/api/staff/orders/";
      } else {
        // Fallback
        endpoint = "/owners/orders/";
      }

      const response = await cachedGet(endpoint, {
        params: { page: page || 1, search: search || "" },
      }, { ttlMs: LIVE_CACHE_TTL_MS });
      const { results, count } = response.data;

      setOrdersStats(results.stats);

      // Handle both array and object with orders property
      const ordersData = Array.isArray(results)
        ? results
        : results?.orders || [];

      const formattedOrders = ordersData.map((order: any) => ({
        ...order,
        tableNo: order.device_name || 'N/A',
        timeOfOrder: order.created_time
      }));

      setOrders(formattedOrders);
      setOrdersCount(count || 0);
      setOrdersCurrentPage(page || 1);
    } catch (error: any) {
      console.warn("Failed to load orders", error);
      // Only show toast for non-auth errors since interceptor handles auth
    }
  }, [userRole, isLoading]);
  // const fetchOrders = useCallback(async (page?: number, search?: string) => {
  //   try {
  //     const endpoint = `/owners/orders/`;

  //     const response = await axiosInstance.get(endpoint, {
  //       params: {
  //         page: page || 1,
  //         ...(search?.trim() ? { restaurant_name: search.trim() } : {}), // ✅ only include if not empty
  //       },
  //     });

  //     console.log("Fetching orders with:", { page, search });
  //     console.log("API response:", response.data);

  //     const { results, count } = response.data;

  //     if (!Array.isArray(results) && results?.stats) {
  //       setOrdersStats(results.stats);
  //     }

  //     const ordersData = Array.isArray(results)
  //       ? results
  //       : results?.orders || [];

  //     setOrders(ordersData);
  //     setOrdersCount(count || 0);
  //     setOrdersCurrentPage(page || 1);
  //   } catch (error: any) {
  //     console.error("Failed to load orders", error);
  //   }
  // }, []);

  const fetchReservations = useCallback(
    async (
      page: number = reservationsCurrentPage,
      search?: string,
      date?: string
    ) => {
      reservationQueryRef.current = { page, search: search || "", date };
      // Don't fetch if still loading or if userRole is null
      if (isLoading || !userRole) {
        return;
      }

      try {
        let endpoint;
        if (userRole === "owner" || (userRole as string) === "manager") {
          endpoint = `/owners/reservations/?page=${page}&search=${search || ""}`;
        } else if (userRole === "staff") {
          endpoint = `/api/staff/reservations/?page=${page}&search=${search || ""}`;
        } else if (userRole === "chef") {
          endpoint = `/api/chef/reservations/?page=${page}&search=${search || ""}`;
        } else {
          endpoint = `/owners/reservations/?page=${page}&search=${search || ""}`;
        }

        // Add date parameter if provided
        if (date) {
          endpoint += `&date=${date}`;
        }

        const response = await cachedGet(endpoint, {}, { ttlMs: LIVE_CACHE_TTL_MS });

        const { results, count } = response.data;
        const formattedReservations = results?.map((item: any) => ({
          id: item.id,
          reservationId: String(item.id),
          customerName: item.customer_name,
          tableNo: item.device,
          tableName: item.table_name || item.tableName,
          tableCapacity: item.table_capacity,
          deviceName: item.device_name,
          guestNo: item.guest_no,
          cellNumber: item.cell_number,
          email: item.email,
          reservationTime: item.reservation_time,
          endTime: item.end_time || item.endTime,
          durationMinutes: item.duration_minutes || item.durationMinutes,
          bufferMinutes: item.buffer_minutes || item.bufferMinutes,
          customRequest: item.custom_request || item.customRequest || item.special_request || "",
          status: item.status || "confirmed", // Correct mapping
          source: item.source || "dashboard",
          actualSeatedTime: item.actual_seated_time || item.actualSeatedTime,
          actualEndTime: item.actual_end_time || item.actualEndTime,
          extensionMinutes: item.extension_minutes || item.extensionMinutes,
          statusReason: item.status_reason,
          createdAt: item.created_at,
          updatedAt: item.updated_at,
          restaurant: item.restaurant,
        }));

        setReservations(formattedReservations);
        setReservationsCount(count || 0);
        setReservationsCurrentPage(page);
      } catch (error) {
        console.error("Failed to load reservations", error);
        toast.error("Failed to load reservations.");
      }
    },
    [reservationsCurrentPage, userRole, isLoading]
  );
  useEffect(() => {
    if (response.type === "reservation_created" && currentPath.includes("/reservations")) {
      const query = reservationQueryRef.current;
      fetchReservations(query.page, query.search, query.date);
      // } else if (
      //   response.type === "order_created" ||
      //   response.type === "order_updated" ||
      //   response.type === "order_status_update" ||
      //   response.type === "order_paid" ||
      //   response.type === "cash_payment_alert"
      // ) {
      //   console.log("WebSocket Order Event Received:", response.type);
      //   fetchOrders();
    }
  }, [fetchReservations, fetchOrders, response, currentPath]);

  const fetchReservationStatusReport = useCallback(async () => {
    // Don't fetch if still loading or if userRole is null

    if (isLoading || !userRole) {
      return;
    }

    try {
      let endpoint =
        (userRole === "owner" || (userRole as string) === "manager" || userRole === "staff")
          ? "/owners/reservations/report-reservation-status/"
          : "/api/chef/reservations/report-reservation-status/";

      if (userRole === "staff") {
        endpoint = "/api/staff/reservations/report-reservation-status/";
      }

      const response = await cachedGet(endpoint, {}, { ttlMs: SUMMARY_CACHE_TTL_MS });
      setReservationStatusReport(response.data);
    } catch (error) {
      console.error("Failed to load reservation status report", error);
      toast.error("Failed to load reservation status report.");
    }
  }, [userRole, isLoading]);
  const fetchOrdersStats = useCallback(async () => {
    // Don't fetch if still loading or if userRole is null

    if (isLoading || !userRole) {
      return;
    }

    try {
      let endpoint =
        (userRole === "owner" || (userRole as string) === "manager" || userRole === "staff") ? "/owners/orders/" : "/api/chef/orders/";

      if (userRole === "staff") {
        endpoint = "/api/staff/orders/";
      }

      const response = await cachedGet(endpoint, {}, { ttlMs: SUMMARY_CACHE_TTL_MS });
      setReservationStatusReport(response.data);
    } catch (error) {
      console.error("Failed to load reservation status report", error);
      toast.error("Failed to load reservation status report.");
    }
  }, [userRole, isLoading]);

  const fetchAllDevices = useCallback(
    async (page: number = devicesCurrentPage, search?: string) => {
      // Don't fetch if still loading or if userRole is null
      if (isLoading || !userRole) {
        return;
      }

      try {
        const searchParam = search ?? devicesSearchQuery;
        let endpoint;
        if (userRole === "owner" || (userRole as string) === "manager") {
          endpoint = `/owners/devices/?page=${page}&search=${encodeURIComponent(searchParam || "")}`;
        } else if (userRole === "staff" || userRole === "chef") {
          // Unify Manager/Staff/Chef to use the robust Chef/Staff API
          endpoint = `/api/chef/devices/?page=${page}&search=${encodeURIComponent(searchParam || "")}`;
        } else {
          // Fallback
          endpoint = `/owners/devices/?page=${page}&search=${encodeURIComponent(searchParam || "")}`;
        }

        const response = await cachedGet(endpoint, {}, { ttlMs: 0, force: true });
        const devices = Array.isArray(response.data?.results)
          ? response.data?.results
          : [];
        setAllDevices(devices);
        setDevicesCount(response.data?.count || 0);
        setDevicesCurrentPage(page);
        setDevicesError(null);
      } catch (error) {
        console.warn("Failed to load devices, trying fallback list", error);
        try {
          const fallbackResponse = await cachedGet("/owners/devicesall/", {}, { ttlMs: 0, force: true });
          const fallbackDevices = Array.isArray(fallbackResponse.data)
            ? fallbackResponse.data
            : Array.isArray(fallbackResponse.data?.results)
              ? fallbackResponse.data.results
              : [];
          setAllDevices(fallbackDevices);
          setDevicesCount(fallbackDevices.length);
          setDevicesCurrentPage(1);
          setDevicesError(null);
        } catch (fallbackError) {
          const primaryStatus = (error as any)?.response?.status;
          const fallbackStatus = (fallbackError as any)?.response?.status;
          console.warn("Fallback device list failed; showing an empty table list", {
            primaryStatus,
            fallbackStatus,
            error,
            fallbackError,
          });

          setAllDevices([]);
          setDevicesCount(0);
          setDevicesCurrentPage(1);

          if (primaryStatus === 401 || fallbackStatus === 401) {
            setDevicesError("Session expired. Please login again.");
            return;
          }

          setDevicesError(null);
        }
      }
    },
    [devicesCurrentPage, devicesSearchQuery, userRole, isLoading]
  );

  const fetchDeviceStats = useCallback(async () => {
    // Don't fetch if still loading or if userRole is null
    if (isLoading || !userRole) {
      return;
    }

    try {
      let endpoint;
      if (userRole === "owner" || (userRole as string) === "manager") {
        endpoint = "/owners/devices/stats/";
      } else if (userRole === "staff" || userRole === "chef") {
        endpoint = "/api/chef/devices/stats/";
      } else {
        endpoint = "/owners/devices/stats/";
      }

      const response = await cachedGet(endpoint, {}, { ttlMs: 0, force: true });
      setDeviceStats(response.data);
    } catch (error) {
      console.warn("Failed to load device stats", error);
      setDeviceStats((current) => current || {
        total_devices: 0,
        active_devices: 0,
        hold_devices: 0,
        restaurant: "",
        table_limit: 0,
        can_create_table: true,
      });
    }
  }, [userRole, isLoading]);

  const fetchMembers = useCallback(
    async (search?: string) => {
      if (isLoading || !userRole) {
        return;
      }

      try {
        const searchParam = search || membersSearchQuery;
        const endpoint = `/owners/chef-staff/?search=${searchParam}`;
        const response = await cachedGet(endpoint, {}, { ttlMs: LIST_CACHE_TTL_MS });
        setMembers(response.data.results || []);
      } catch (error) {
        console.error("Failed to load members", error);
        toast.error("Failed to load members.");
      }
    },
    [userRole, isLoading, membersSearchQuery]
  );
  useEffect(() => {
    if (!currentPath.includes("/management")) return;
    if (response.type == "chefstaff_created") {
      fetchMembers();
    } else if (response.type == "chefstaff_deleted") {
      fetchMembers();
    }
  }, [response, fetchMembers, currentPath]);
  const createMember = useCallback(
    async (formData: FormData) => {
      if (isLoading || !userRole) {
        return;
      }

      try {
        const res = await axiosInstance.post("/owners/chef-staff/", formData, {
          headers: { "Content-Type": "multipart/form-data" },
        });
        console.log(res);
        toast.success("Member created successfully!");
        // Refresh the members list
        invalidateApiCache("chef-staff");
        await fetchMembers();
      } catch (error: any) {
        console.error("Failed to create member", error);
        const errorData = error.response?.data;

        let errorMessage = "Failed to create member.";

        // Robust Error Parsing
        if (errorData) {
          if (typeof errorData === "string") {
            errorMessage = errorData;
          } else if (errorData.detail) {
            errorMessage = errorData.detail;
          } else if (errorData.error) { // some custom error
            errorMessage = errorData.error;
          } else {
            // DRF Validation Error: Object of arrays { field: ["error"] }
            const keys = Object.keys(errorData);
            if (keys.length > 0) {
              const firstKey = keys[0];
              const firstError = errorData[firstKey];
              // Format: "Field: Error" or just "Error"
              const errorStr = Array.isArray(firstError) ? firstError[0] : firstError;
              errorMessage = `${firstKey}: ${errorStr}`;
              // If key is 'non_field_errors', just show string
              if (firstKey === 'non_field_errors') errorMessage = errorStr;
            }
          }
        }

        toast.error(errorMessage);
        throw error;
      }
    },
    [userRole, isLoading, fetchMembers]
  );

  const updateMemberStatus = useCallback(
    async (id: number, action: string) => {
      if (isLoading || !userRole) {
        return;
      }

      try {
        await axiosInstance.patch(`/owners/chef-staff/${id}/`, {
          action: action.toLowerCase(),
        });
        invalidateApiCache("chef-staff");
        toast.success("Member status updated successfully!");
        // Update local state immediately for instant feedback
        setMembers((prevMembers) =>
          prevMembers.map((member) =>
            member.id === id
              ? { ...member, action: action.toLowerCase() }
              : member
          )
        );
      } catch (error) {
        console.error("Failed to update member status", error);
        toast.error("Failed to update member status.");
        throw error;
      }
    },
    [userRole, isLoading]
  );

  const updateFoodItem = useCallback(
    async (id: number, formData: FormData) => {
      // Don't update if still loading or if userRole is null
      if (isLoading || !userRole) {
        return;
      }
      console.log(userRole, "user role in update food item");
      try {
        let endpoint;
        if (userRole === "owner" || (userRole as string) === "manager") {
          endpoint = `/owners/items/${id}/`;
        } else if (userRole === "staff") {
          endpoint = `/api/staff/items/${id}/`;
        } else if (userRole === "chef") {
          endpoint = `/api/chef/items/${id}/`;
        } else {
          throw new Error("Invalid user role");
        }

        await axiosInstance.patch(endpoint, formData, {
          headers: { "Content-Type": "multipart/form-data" },
        });
        invalidateApiCache("items");
        toast.success("Food item updated successfully!");
        // Refresh the current page to show updated data
        await fetchFoodItems(currentPage, searchQuery);
      } catch (err) {
        console.error("Failed to update food item", err);
        toast.error("Failed to update food item.");
        throw err;
      }
    },
    [fetchFoodItems, currentPage, searchQuery, userRole, isLoading]
  );

  const createFoodItem = useCallback(
    async (formData: FormData) => {
      // Don't create if still loading or if userRole is null
      if (isLoading || !userRole) {
        return;
      }

      try {
        const endpoint =
          (userRole === "owner" || (userRole as string) === "manager") ? "/owners/items/" : "/api/staff/items/";

        await axiosInstance.post(endpoint, formData, {
          headers: { "Content-Type": "multipart/form-data" },
        });
        invalidateApiCache("items");
        toast.success("Food item created successfully!");
        // Refresh the current page to show new data
        await fetchFoodItems(currentPage, searchQuery);
      } catch (err) {
        console.error("Failed to create food item", err);
        toast.error("Failed to create food item.");
        throw err;
      }
    },
    [fetchFoodItems, currentPage, searchQuery, userRole, isLoading]
  );

  const deleteFoodItem = useCallback(
    async (id: number) => {
      // Don't delete if still loading or if userRole is null
      if (isLoading || !userRole) {
        return;
      }

      try {
        // Use role-based API endpoint
        let endpoint;
        if (userRole === "owner" || (userRole as string) === "manager") {
          endpoint = `/owners/items/${id}/`;
        } else if (userRole === "staff") {
          endpoint = `/api/staff/items/${id}/`;
        } else if (userRole === "chef") {
          endpoint = `/api/chef/items/${id}/`;
        } else {
          throw new Error("Invalid user role");
        }

        await axiosInstance.delete(endpoint);
        invalidateApiCache("items");
        toast.success("Food item deleted successfully!");
        // Refresh the current page to show updated data
        await fetchFoodItems(currentPage, searchQuery);
      } catch (err) {
        console.error("Failed to delete food item", err);
        toast.error("Failed to delete food item.");
        throw err;
      }
    },
    [fetchFoodItems, currentPage, searchQuery, userRole, isLoading]
  );

  const updateAvailability = useCallback(
    async (id: number, available: boolean) => {
      // Don't update if still loading or if userRole is null
      if (isLoading || !userRole) {
        return;
      }

      try {
        let endpoint;
        if (userRole === "owner" || (userRole as string) === "manager") {
          endpoint = `/owners/items/${id}/`;
        } else if (userRole === "staff") {
          endpoint = `/api/staff/items/${id}/`;
        } else if (userRole === "chef") {
          endpoint = `/api/chef/items/${id}/`;
        } else {
          throw new Error("Invalid user role");
        }

        await axiosInstance.patch(endpoint, {
          availability: available.toString(),
        });
        invalidateApiCache("items");
        toast.success("Food item availability updated successfully!");
        // Refresh the current page to show updated data
        await fetchFoodItems(currentPage, searchQuery);
      } catch (err) {
        console.error("Failed to update food item availability", err);
        toast.error("Failed to update food item availability.");
        throw err;
      }
    },
    [fetchFoodItems, currentPage, searchQuery, userRole, isLoading]
  );

  const updateOrderStatus = useCallback(
    async (id: number, status: string, showToast: boolean = true) => {
      // Don't update if still loading or if userRole is null
      if (isLoading || !userRole) {
        return;
      }

      try {
        let endpoint;
        if (userRole === "owner" || userRole === "manager" || userRole === "staff" || userRole === "chef") {
          endpoint = `/owners/orders/status/${id}/`;
        } else {
          throw new Error("Invalid user role");
        }

        const response = await axiosInstance.patch(endpoint, {
          status: status.toLowerCase(),
        });
        invalidateApiCache("orders");
        if (showToast) {
          toast.success("Order status updated successfully!");
        }

        // Update local orders state immediately for instant feedback
        setOrders((prevOrders) =>
          prevOrders.map((order) =>
            order.id === id ? { ...order, status: status as any } : order
          )
        );

        // Optionally refresh the orders list
        // await fetchOrders(ordersCurrentPage, ordersSearchQuery);
      } catch (err) {
        console.error("Failed to update order status", err);

        toast.error("Failed to update order status.");
        throw err;
      }
    },
    [userRole, isLoading, setOrders]
  );

  const updateReservationStatus = useCallback(
    async (id: number, status: string) => {
      // Don't update if still loading or if userRole is null
      if (isLoading || !userRole) {
        return;
      }

      try {
        const endpoint =
          userRole === "owner"
            ? `/owners/reservations/${id}/`
            : `/api/staff/reservations/${id}/`;

        const response = await axiosInstance.patch(endpoint, {
          status: status.toLowerCase(),
        });
        invalidateApiCache("reservations");

        toast.success("Reservation status updated successfully!");

        // Update local reservations state immediately for instant feedback
        setReservations((prevReservations) =>
          prevReservations.map((reservation) =>
            reservation.id === id
              ? { ...reservation, status: status.toLowerCase() }
              : reservation
          )
        );

        // Optionally refresh the reservations list
        // await fetchReservations(reservationsCurrentPage, reservationsSearchQuery);
      } catch (err) {
        console.error("Failed to update reservation status", err);
        toast.error("Failed to update reservation status.");
        throw err;
      }
    },
    [userRole, isLoading, setReservations]
  );

  const updateDeviceStatus = useCallback(
    async (id: number, action: string) => {
      // Don't update if still loading or if userRole is null
      if (isLoading || !userRole) {
        return;
      }

      try {
        const endpoint =
          userRole === "owner"
            ? `/owners/devices/${id}/`
            : `/api/staff/devices/${id}/`;

        await axiosInstance.patch(endpoint, { action });
        invalidateApiCache("devices");
        toast.success("Device status updated successfully!");
        // Refresh both device list and stats
        await Promise.all([
          fetchAllDevices(devicesCurrentPage, devicesSearchQuery),
          fetchDeviceStats(),
        ]);
      } catch (err) {
        console.error("Failed to update device status", err);
        toast.error("Failed to update device status.");
        throw err;
      }
    },
    [
      fetchAllDevices,
      fetchDeviceStats,
      devicesCurrentPage,
      devicesSearchQuery,
      userRole,
      isLoading,
    ]
  );

  useEffect(() => {
    if (
      response.type === "item_updated" ||
      response.type === "item_created" ||
      response.type === "item_deleted"
    ) {
      if (!isDashboardIndexPath) return;
      fetchFoodItems(currentPage, searchQuery);
      // } else if (
      //   response.type === "order_created" ||
      //   response.type === "order_updated"
      // ) {
      //   fetchOrders(ordersCurrentPage, ordersSearchQuery);
    } else if (
      response.type === "reservation_created" ||
      response.type === "reservation_updated"
      // response.type === "device_updated" ||
      // response.type === "device_deleted"
    ) {
      if (!currentPath.includes("/reservations")) return;
      // fetchAllDevices(devicesCurrentPage, devicesSearchQuery);
      const query = reservationQueryRef.current;
      fetchReservations(query.page, query.search, query.date);
    } else if (
      response.type === "device_updated" ||
      response.type === "device_deleted"
    ) {
      if (!currentPath.includes("/devices")) return;
      fetchAllDevices(devicesCurrentPage, devicesSearchQuery);
    } else if (response.type === "paid_order") {
      if (!isOrdersPath) return;
      fetchOrders(ordersCurrentPage, ordersSearchQuery);
    }
  }, [
    response,
    currentPath,
    isDashboardIndexPath,
    isOrdersPath,
    currentPage,
    searchQuery,
    fetchFoodItems,
    ordersCurrentPage,
    ordersSearchQuery,
    fetchOrders,
    reservationsCurrentPage,
    reservationsSearchQuery,
    fetchReservations,
    devicesCurrentPage,
    devicesSearchQuery,
    fetchAllDevices,
  ]);

  const value: OwnerContextType = {
    categories,
    foodItems,
    foodItemsCount,
    currentPage,
    searchQuery,
    orders,
    ordersStats,
    subCategories,
    fetchSubCategories,
    createCategory,
    updateCategory,
    deleteCategory,
    createSubCategory,
    updateSubCategory,
    deleteSubCategory,
    moveCategory,
    moveSubCategory,
    ordersCount,
    ordersCurrentPage,
    ordersSearchQuery,
    reservations,
    reservationsCount,
    reservationsCurrentPage,
    reservationsSearchQuery,
    reservationStatusReport,
    allDevices,
    devicesSearchQuery,
    devicesCurrentPage,
    devicesCount,
    devicesError,
    deviceStats,
    members,
    membersSearchQuery,
    fetchCategories,
    fetchFoodItems,
    fetchOrders,
    fetchReservations,
    fetchReservationStatusReport,
    fetchAllDevices,
    fetchDeviceStats,
    fetchMembers,
    createMember,
    updateMemberStatus,
    updateFoodItem,
    createFoodItem,
    deleteFoodItem,
    updateAvailability,
    updateOrderStatus,
    updateReservationStatus,
    setCurrentPage,
    setSearchQuery,
    setOrdersCurrentPage,
    setOrdersSearchQuery,
    setReservationsCurrentPage,
    setReservationsSearchQuery,
    setAllDevices,
    setDevicesSearchQuery,
    setDevicesCurrentPage,
    setMembersSearchQuery,
    updateDeviceStatus,

    // Analytics & Selling Items (Render-First)
    analytics,
    sellingItems,
    isAnalyticsLoading,
    fetchAnalytics,
    fetchMostSellingItems,

    setOrders,
    setReservations,
    setMembers,
  };

  return (
    <OwnerContext.Provider value={value}>{children}</OwnerContext.Provider>
  );
};

// Custom hook to consume the context
export const useOwner = () => {
  const context = useContext(OwnerContext);
  if (!context) {
    throw new Error("useOwner must be used within an OwnerProvider");
  }
  return context;
};

export function formatDateTime(isoString: string): string {
  const date = new Date(isoString);
  // Example: 26 Jun 2025, 11:03 AM
  return date.toLocaleString("en-US", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: true,
  });
}
