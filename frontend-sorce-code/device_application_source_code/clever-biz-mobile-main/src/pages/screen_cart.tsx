import { useNavigate } from "react-router-dom";
import { AlertCircle, ArrowRight, Banknote, Clock3, Coffee, CreditCard, MapPin, Minus, Plus, ShoppingCart, Smartphone, Trash2, UtensilsCrossed, X, Zap } from "lucide-react";
import { useCart, type CartItem } from "../context/CartContext";
import axiosInstance from "../lib/axios";
import { API_BASE_URL } from "../lib/axios";
import toast from "react-hot-toast";
import { AnimatePresence, motion } from "framer-motion"; // Corrected from "motion/react"
import { useEffect, useMemo, useRef, useState } from "react";
import { getSessionCurrencyCode } from "../utils/regionSession";
import {
  fetchUpsellSettings,
  fetchUpsellSuggestions,
  isUpsellTriggerEnabled,
  logUpsellAssociationStat,
  logUpsellEvent,
  logUpsellShownBatch,
  prefetchUpsellSuggestions,
  summarizeCart,
  type UpsellSettingsSnapshot,
  type UpsellSuggestion,
} from "../lib/upsellApi";
import {
  canShowUpsellSession,
  canShowUpsellTouchpoint,
  getUpsellExcludedItemIds,
  getPendingUpsellAcceptances,
  getUpsellSessionId,
  getRemainingUpsellAllowance,
  getUpsellSessionCap,
  getUpsellTriggerLimit,
  incrementUpsellTouchpointCount,
  clearPendingUpsellAcceptances,
  markUpsellItemAccepted,
  markUpsellItemDismissed,
  markUpsellItemsShown,
  trackUpsellCategoryDecline,
} from "../lib/upsellSession";
import { getTableIdentity, setLocalStorageSynced } from "../lib/tableIdentity";
import { OptimizedImage } from "../components/OptimizedImage";
import { useActiveBrandConfig } from "../lib/useBrandConfig";
import {
  getDiscountPercent,
  getEffectiveItemPrice,
  getLineTotal,
  getOriginalItemPrice,
  hasItemDiscount,
  toSafeNumber,
} from "../utils/pricing";
import { shouldShowReviewOrderModal } from "./cart-review";
import { getCustomerErrorMessage } from "../lib/customerErrorMessage";
import { useOnlinePaymentAvailability } from "../hooks/useOnlinePaymentAvailability";
import { getPreparationTimeLabel } from "../utils/preparationTime";
import {
  checkoutProviderFor,
  shouldStartCheckoutAfterOrder,
  type OrderPaymentMethod,
} from "./cart-payment";

const DRINK_CATS = ["c2"];
const COFFEE_CATS = ["c6"];
const DESSERT_CATS = ["c3"];

const DEFAULT_UPSELL_SETTINGS: UpsellSettingsSnapshot = {
  enabled: true,
  show_after_add_to_cart: true,
  show_in_cart: true,
  show_before_payment: true,
  aggressiveness: "moderate",
};

type TimingValue = "now" | "with_food" | "after_food";

const TIMING_LABEL: Record<TimingValue, string> = {
  now: "Serve now",
  with_food: "Serve with food",
  after_food: "Serve after food",
};

function TimingButton({
  label,
  sublabel,
  icon: Icon,
  active,
  onClick,
}: {
  label: string;
  sublabel: string;
  icon: typeof Clock3;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      className={`flex-1 flex flex-col items-center gap-1 py-2.5 rounded-xl border text-center transition-all active:scale-95 ${
        active
          ? "bg-primary text-primary-text border-primary shadow-sm shadow-primary/20"
          : "bg-secondary text-secondary-foreground border-border hover:border-primary/40 hover:bg-primary/10"
      }`}
    >
      <Icon className={`w-4 h-4 ${active ? "text-primary-text" : "text-muted-foreground"}`} strokeWidth={1.8} />
      <span className="text-xs font-bold leading-tight">{label}</span>
      <span className={`text-[10px] leading-tight ${active ? "text-primary-text/70" : "text-muted-foreground"}`}>
        {sublabel}
      </span>
    </button>
  );
}

const ScreenCart = () => {
  const navigate = useNavigate();
  const { cart, addToCart, removeFromCart, clearCart, incrementQuantity, decrementQuantity } = useCart();
  const [upsellSuggestions, setUpsellSuggestions] = useState<UpsellSuggestion[]>([]);
  const [upsellSettings, setUpsellSettings] = useState<UpsellSettingsSnapshot | null>(null);
  const [, setUpsellLoading] = useState(false);
  const [showReviewModal, setShowReviewModal] = useState(false);
  const [itemTimings, setItemTimings] = useState<Record<string, TimingValue>>({});
  const [paymentMethod, setPaymentMethod] = useState<OrderPaymentMethod>("card");
  const [specialRequest, setSpecialRequest] = useState("");
  const [isSubmittingOrder, setIsSubmittingOrder] = useState(false);
  const cartShownSignatureRef = useRef("");
  const tableInfo = useMemo(() => getTableIdentity(), []);
  const brandConfig = useActiveBrandConfig();
  const payBeforeOrder = brandConfig.payBeforeOrder;
  const {
    available: onlinePaymentAvailable,
    mobileMoneyAvailable,
    loading: onlinePaymentLoading,
  } = useOnlinePaymentAvailability(tableInfo.restaurantId);

  useEffect(() => {
    if (onlinePaymentLoading) return;
    if (
      (paymentMethod === "card" && !onlinePaymentAvailable) ||
      (paymentMethod === "mobile_money" && !mobileMoneyAvailable)
    ) {
      setPaymentMethod("cash");
    }
  }, [onlinePaymentAvailable, mobileMoneyAvailable, onlinePaymentLoading, paymentMethod]);

  const getCategoryKey = (item: CartItem): string => {
    if (Number.isInteger(item.category) && item.category > 0) {
      return `c${item.category}`;
    }
    return String(item.category_name || "").trim().toLowerCase();
  };

  const setTiming = (itemId: string, timing: TimingValue) => {
    setItemTimings((prev) => ({ ...prev, [itemId]: timing }));
  };

  const validCartItems = useMemo(
    () =>
      cart.filter(
        (item) =>
          item &&
          Number.isInteger(item.id) &&
          item.id > 0 &&
          typeof item.item_name === "string" &&
          item.item_name.trim().length > 0 &&
          Number.isFinite(toSafeNumber(item.price))
      ),
    [cart]
  );

  const resolveVideoUrl = (url?: string) => {
    if (!url) return "";
    if (url.startsWith("http://")) return url.replace("http://", "https://");
    if (url.startsWith("https://")) return url;
    if (url.startsWith("/")) return `${API_BASE_URL}${url.replace(/^\/+/, "")}`;
    return "";
  };

  const totalQuantity = validCartItems.reduce((sum, item) => sum + item.quantity, 0);
  const totalCost = validCartItems.reduce(
    (sum, item) => sum + getLineTotal(item, item.quantity),
    0
  );
  const reviewModalVisible = shouldShowReviewOrderModal(
    showReviewModal,
    validCartItems.length,
  );
  const activeCartUpsells = useMemo(() => upsellSuggestions, [upsellSuggestions]);
  const upsellUiEnabled = upsellSettings?.enabled ?? true;
  const currencyCode = getSessionCurrencyCode();
  const tableNumber = useMemo(() => {
    try {
      const userInfo = localStorage.getItem("userInfo");
      if (!userInfo) return "N/A";
      const parsed = JSON.parse(userInfo);
      const fromRestaurant = parsed?.user?.restaurants?.[0]?.table_name;
      const fromUser = parsed?.table_name;
      const value = String(fromRestaurant || fromUser || "").trim();
      return value || "N/A";
    } catch {
      return "N/A";
    }
  }, []);
  const cartFingerprint = useMemo(
    () => validCartItems.map((item) => `${item.id}:${item.quantity}`).sort().join("|"),
    [validCartItems]
  );
  const cartMetrics = useMemo(() => summarizeCart(validCartItems), [validCartItems]);
  const validCartItemIds = useMemo(() => validCartItems.map((item) => item.id), [validCartItems]);
  const cartRestaurantId = useMemo(() => {
    const fromCart = validCartItems
      .map((item) => Number(item.restaurant || 0))
      .find((id) => Number.isInteger(id) && id > 0);
    if (fromCart) return fromCart;
    try {
      const raw = localStorage.getItem("userInfo");
      if (!raw) return undefined;
      const parsed = JSON.parse(raw);
      const fromSession = Number(parsed?.user?.restaurants?.[0]?.id ?? parsed?.restaurant_id ?? parsed?.restaurant);
      return Number.isInteger(fromSession) && fromSession > 0 ? fromSession : undefined;
    } catch {
      return undefined;
    }
  }, [validCartItems]);

  useEffect(() => {
    const userInfo = localStorage.getItem("userInfo");
    const guestSessionToken = localStorage.getItem("guest_session_token");

    if (userInfo && !guestSessionToken) {
      toast.error("Table session expired. Please scan the QR code again.");
    }
  }, []);

  useEffect(() => {
    const validKeys = new Set(validCartItems.map((item) => String(item.id)));
    setItemTimings((prev) => {
      let changed = false;
      const next: Record<string, TimingValue> = {};
      Object.entries(prev).forEach(([key, value]) => {
        if (validKeys.has(key)) {
          next[key] = value;
        } else {
          changed = true;
        }
      });
      return changed ? next : prev;
    });
  }, [validCartItems]);

  useEffect(() => {
    let cancelled = false;
    if (validCartItems.length === 0) {
      setUpsellSuggestions([]);
      setUpsellLoading(false);
      cartShownSignatureRef.current = "";
      return;
    }

    const cartIds = new Set(validCartItems.map((item) => item.id));
    const excludedItemIds = Array.from(new Set([...validCartItemIds, ...getUpsellExcludedItemIds()]));
    const currentSettings = upsellSettings || DEFAULT_UPSELL_SETTINGS;
    const currentAggressiveness = currentSettings.aggressiveness || "moderate";
    const triggerLimit = getUpsellTriggerLimit("cart", currentAggressiveness);
    const sessionLimit = getUpsellSessionCap(currentAggressiveness);
    const shouldRenderCart =
      isUpsellTriggerEnabled(currentSettings, "cart") &&
      canShowUpsellSession(currentAggressiveness) &&
      canShowUpsellTouchpoint("cart", triggerLimit, sessionLimit);

    const recordCartShown = (suggestions: UpsellSuggestion[]) => {
      if (!suggestions.length) {
        cartShownSignatureRef.current = "";
        return;
      }

      const signature = `${cartFingerprint}|${suggestions.map((item) => item.id).join(",")}`;
      if (signature === cartShownSignatureRef.current) return;

      cartShownSignatureRef.current = signature;
      markUpsellItemsShown(suggestions.map((suggestion) => suggestion.id));
      incrementUpsellTouchpointCount("cart", suggestions.length);
      void logUpsellShownBatch({
        triggerPoint: "cart",
        suggestions,
        cartValueAtTime: cartMetrics.cartValueAtTime,
        cartItemCount: cartMetrics.cartItemCount,
      });
      void Promise.allSettled(
        suggestions.map((suggestion) =>
          logUpsellAssociationStat({
            triggerPoint: "cart",
            action: "shown",
            sourceItemIds: validCartItemIds,
            upsellItemId: suggestion.id,
          })
        )
      );
    };

    const applyCartSuggestions = (
      resolvedSuggestions: UpsellSuggestion[],
      aggressiveness = currentAggressiveness,
    ) => {
      if (cancelled) return;
      const remainingAllowance = getRemainingUpsellAllowance("cart", aggressiveness);
      const suggestions = resolvedSuggestions
        .filter((item) => item && Number.isInteger(item.id) && !cartIds.has(item.id))
        .slice(0, remainingAllowance);
      setUpsellSuggestions(suggestions);
      setUpsellLoading(false);
      recordCartShown(suggestions);
    };

    setUpsellLoading(shouldRenderCart);

    const loadCartUpsells = async () => {
      try {
        const settingsPromise = fetchUpsellSettings().catch(() => null);
        const suggestionsPromise = fetchUpsellSuggestions({
          triggerPoint: "cart",
          limit: triggerLimit,
          restaurantId: cartRestaurantId,
          cartItemIds: validCartItemIds,
          excludeItemIds: excludedItemIds,
        }, { preferRecent: true });
        const [settingsSnapshot, rawSuggestions] = await Promise.all([
          settingsPromise,
          suggestionsPromise,
        ]);
        if (cancelled) return;

        if (settingsSnapshot) {
          setUpsellSettings(settingsSnapshot);
        }

        const effectiveSettings: UpsellSettingsSnapshot = settingsSnapshot || currentSettings;

        const effectiveAggressiveness = effectiveSettings.aggressiveness || "moderate";
        const effectiveTriggerLimit = getUpsellTriggerLimit("cart", effectiveAggressiveness);
        const effectiveSessionLimit = getUpsellSessionCap(effectiveAggressiveness);
        const shouldRenderCart =
          isUpsellTriggerEnabled(effectiveSettings, "cart") &&
          canShowUpsellSession(effectiveAggressiveness) &&
          canShowUpsellTouchpoint("cart", effectiveTriggerLimit, effectiveSessionLimit);

        if (!shouldRenderCart) {
          setUpsellSuggestions([]);
          setUpsellLoading(false);
          cartShownSignatureRef.current = "";
          return;
        }

        applyCartSuggestions(rawSuggestions, effectiveAggressiveness);
      } catch {
        // Keep the last valid LLM result visible during transient mobile
        // network failures. A later cart change will request fresh context.
      } finally {
        if (!cancelled) {
          setUpsellLoading(false);
        }
      }
    };

    void loadCartUpsells();

    return () => {
      cancelled = true;
    };
  }, [cartFingerprint, cartMetrics.cartItemCount, cartMetrics.cartValueAtTime, cartRestaurantId, validCartItems, validCartItemIds]);

  const suggestionToCartItem = (item: UpsellSuggestion): Omit<CartItem, "quantity"> => ({
    id: item.id,
    item_name: item.item_name,
    price: String(toSafeNumber(item.price)),
    discount_percentage: getDiscountPercent(item),
    final_price: item.final_price,
    description: item.description || "",
    slug: item.slug || "",
    category: Number(item.category || 0),
    restaurant: Number(item.restaurant || 0),
    category_name: item.category_name || "",
    image1: item.image1 || "",
    availability: item.availability !== false,
    video: item.video || "",
    restaurant_name: item.restaurant_name || "",
  });

  const addSuggestedItem = async (item: UpsellSuggestion) => {
    const added = await addToCart(suggestionToCartItem(item), 1);
    if (!added) {
      toast.error("Could not add this suggestion. Please try again.");
      return;
    }
    if (item.id) {
      markUpsellItemAccepted(item.id, "cart");
    }
    setUpsellSuggestions((prev) => prev.filter((candidate) => candidate.id !== item.id));
    toast.success(`${item.item_name} added to cart`);
    void Promise.allSettled([
      logUpsellEvent({
        triggerPoint: "cart",
        action: "accepted",
        suggestion: item,
        cartValueAtTime: cartMetrics.cartValueAtTime,
        cartItemCount: cartMetrics.cartItemCount,
      }),
      logUpsellAssociationStat({
        triggerPoint: "cart",
        action: "accepted",
        sourceItemIds: validCartItemIds,
        upsellItemId: item.id,
        upsellPrice: getEffectiveItemPrice(item),
      }),
    ]);
  };

  const dismissSuggestedItem = async (
    item: UpsellSuggestion,
    action: "declined" | "dismissed" = "declined"
  ) => {
    if (item.id) {
      markUpsellItemDismissed(item.id);
    }
    if (item.category) {
      trackUpsellCategoryDecline(item.category, action === "dismissed" ? 0.5 : 1);
    }
    setUpsellSuggestions((prev) => prev.filter((candidate) => candidate.id !== item.id));

    void Promise.allSettled([
      logUpsellEvent({
        triggerPoint: "cart",
        action,
        suggestion: item,
        cartValueAtTime: cartMetrics.cartValueAtTime,
        cartItemCount: cartMetrics.cartItemCount,
      }),
      logUpsellAssociationStat({
        triggerPoint: "cart",
        action: "dismissed",
        sourceItemIds: validCartItemIds,
        upsellItemId: item.id,
      }),
    ]);
  };

  const handleOrderNow = async () => {
    if (isSubmittingOrder) return;
    setIsSubmittingOrder(true);
    try {
      const userInfo = localStorage.getItem("userInfo");
      if (!userInfo) {
        toast.error("We could not identify your table. Please scan the QR code again.");
        setIsSubmittingOrder(false);
        return;
      }

      const userData = JSON.parse(userInfo);
      const restaurant = userData.user.restaurants[0].id;
      const device = userData.user.restaurants[0].device_id;

      const orderItems = validCartItems.map((item) => ({
        item: item.id,
        quantity: item.quantity,
      }));

      const guestSessionToken = localStorage.getItem("guest_session_token");
      if (!guestSessionToken) {
        // Redundant check since useEffect handles it, but good for safety
        toast.error("Your table session has expired. Refreshing...");
        window.location.reload();
        setIsSubmittingOrder(false);
        return;
      }

      const timingNotes = validCartItems
        .filter((item) => itemTimings[String(item.id)])
        .map((item) => {
          const timingValue = itemTimings[String(item.id)];
          const safeName = String(item.item_name || "").replace(/[\]=]/g, "").trim();
          return safeName ? `[TIMING:${safeName}=${timingValue}]` : "";
        })
        .filter(Boolean)
        .join(" ");

      const paymentTag = `[PAYMENT:${paymentMethod}]`;
      const mergedNotes = [specialRequest.trim(), timingNotes, paymentTag].filter(Boolean).join(" ");
      const pendingUpsellAcceptances = getPendingUpsellAcceptances()
        .filter((acceptance) => validCartItemIds.includes(acceptance.item));

      const orderData: Record<string, unknown> = {
        restaurant,
        device,
        order_items: orderItems,
        guest_session_token: guestSessionToken,
        payment_method: paymentMethod,
        upsell_session_id: getUpsellSessionId(),
        upsell_acceptances: pendingUpsellAcceptances,
      };

      if (mergedNotes) {
        orderData.notes = mergedNotes;
        orderData.special_request = mergedNotes;
      }

      let response;
      try {
        response = await axiosInstance.post(
          `/api/customer/orders/?guest_token=${guestSessionToken}`,
          orderData,
          {
            headers: {
              "X-Guest-Session-Token": guestSessionToken,
            },
          }
        );
      } catch (postError: any) {
        // Backward-compatible fallback for backends that still reject notes/special_request
        const responseData = postError?.response?.data;
        const isTimingFieldValidationError =
          responseData &&
          typeof responseData === "object" &&
          ("notes" in responseData ||
            "special_request" in responseData ||
            JSON.stringify(responseData).toLowerCase().includes("unknown field"));
        if (
          mergedNotes &&
          postError?.response?.status === 400 &&
          isTimingFieldValidationError
        ) {
          const fallbackOrderData = { ...orderData };
          delete fallbackOrderData.notes;
          delete fallbackOrderData.special_request;
          response = await axiosInstance.post(
            `/api/customer/orders/?guest_token=${guestSessionToken}`,
            fallbackOrderData,
            {
              headers: {
                "X-Guest-Session-Token": guestSessionToken,
              },
            }
          );
        } else {
          throw postError;
        }
      }

      const placedAt = new Date().toISOString();
      clearPendingUpsellAcceptances(
        pendingUpsellAcceptances.map((acceptance) => acceptance.item),
      );
      const backendItemsSnapshot = Array.isArray(response?.data?.order_items)
        ? response.data.order_items
        : Array.isArray(response?.data?.items)
          ? response.data.items
          : null;
      const placedItemsSnapshot = backendItemsSnapshot || validCartItems.map((item) => ({
        id: item.id,
        item_id: item.id,
        item_name: item.item_name,
        name: item.item_name,
        quantity: item.quantity,
        price: getEffectiveItemPrice(item),
      }));
      const orderTotal = Number(
        toSafeNumber(response?.data?.total_price ?? response?.data?.total ?? totalCost).toFixed(2)
      );
      const shouldStartCardCheckout = shouldStartCheckoutAfterOrder(
        response?.data?.status,
        paymentMethod,
      );

      if (!payBeforeOrder) {
        prefetchUpsellSuggestions({
          triggerPoint: "before_payment",
          restaurantId: cartRestaurantId,
          limit: 1,
          cartItemIds: validCartItemIds,
          excludeItemIds: Array.from(new Set([
            ...validCartItemIds,
            ...getUpsellExcludedItemIds(),
          ])),
        });
      }

      toast.success(
        shouldStartCardCheckout
          ? "Order saved. Redirecting to secure payment..."
          : "Order placed successfully!"
      );

      try {
        const { getPlayerSession } = await import("../lib/playerSession");
        const player = getPlayerSession();
        if (player?.phone && player?.name && player.name !== "Guest") {
          const points = Math.max(1, Math.floor(orderTotal));
          await axiosInstance.post("/api/loyalty/earn", {
            phone: player.phone,
            name: player.name,
            points,
            orderId: response?.data?.id,
            restaurantId: tableInfo.restaurantId,
            amount: orderTotal,
            description: `Order ${currencyCode} ${orderTotal.toFixed(0)} - ${points} pts earned`,
          });
        }
      } catch {
        // Loyalty is non-blocking. Order placement must never fail because points failed.
      }

      // Close the populated review before clearing its backing cart data.
      // clearCart also waits for the server, so clearing first briefly rendered
      // the same modal a second time with no items and a zero total.
      setShowReviewModal(false);
      await clearCart();
      setItemTimings({});
      setSpecialRequest("");
      setPaymentMethod("card");
      // Double check cleanup
      if (guestSessionToken) {
        localStorage.removeItem(`cb:cart:${guestSessionToken}`);
      }

      // Navigate to checkout with the new Order ID
      if (response.data && response.data.id) {
        // Prime local orders storage so Orders page updates instantly after navigation.
        const ordersStorageKey = tableInfo.ordersStorageKey;
        const orderId = String(response.data.id);
        const pendingOrder = {
          id: `local-${orderId}`,
          backendId: orderId,
          items: placedItemsSnapshot,
          total: orderTotal,
          total_price: orderTotal,
          status: "Pending",
          paymentStatus: "Unpaid",
          payment_status: "unpaid",
          timestamp: placedAt,
          created_time: placedAt,
        };
        try {
          const existingRaw = localStorage.getItem(ordersStorageKey);
          const existingOrders = existingRaw ? JSON.parse(existingRaw) : [];
          if (Array.isArray(existingOrders)) {
            const alreadyExists = existingOrders.some((order: any) => String(order?.backendId || "") === orderId);
            if (!alreadyExists) {
              setLocalStorageSynced(ordersStorageKey, JSON.stringify([pendingOrder, ...existingOrders]));
            }
          } else {
            setLocalStorageSynced(ordersStorageKey, JSON.stringify([pendingOrder]));
          }
        } catch {
          setLocalStorageSynced(ordersStorageKey, JSON.stringify([pendingOrder]));
        }

        // Robust Persistence
        setLocalStorageSynced("pending_order_id", String(response.data.id));

        if (shouldStartCardCheckout) {
          try {
            const checkoutResponse = await axiosInstance.post(
              `/api/customer/create-checkout-session/${response.data.id}/?guest_token=${guestSessionToken}`,
              { provider: checkoutProviderFor(paymentMethod) },
              {
                headers: {
                  "X-Guest-Session-Token": guestSessionToken,
                },
              }
            );
            const checkoutUrl = checkoutResponse?.data?.url;
            const stripeSessionId =
              checkoutResponse?.data?.sessionId || checkoutResponse?.data?.session_id;

            if (checkoutUrl) {
              window.location.assign(checkoutUrl);
              return;
            }

            if (stripeSessionId && import.meta.env.VITE_STRIPE_PK) {
              const { loadStripe } = await import("@stripe/stripe-js");
              const stripe = await loadStripe(import.meta.env.VITE_STRIPE_PK);
              const result = await stripe?.redirectToCheckout({ sessionId: stripeSessionId });
              if (result?.error) throw result.error;
              return;
            }

            throw new Error("The payment provider did not return a checkout link.");
          } catch (checkoutError: any) {
            console.error("Order created but checkout could not start:", checkoutError);
            toast.error(getCustomerErrorMessage(
              checkoutError,
              "Payment could not start. Please try again from My Orders.",
            ));
            navigate("/dashboard/orders");
            return;
          }
        }

        navigate(`/dashboard/orders`);
      } else {
        // Fallback if ID is missing (should not happen with backend fix)
        console.error("Order ID missing in response", response.data);
        toast.error("Your order was received, but we could not open it. Please check My Orders.");
        navigate("/dashboard/orders");
      }
    } catch (error: any) {
      console.error("Failed to place order:", error);
      const rawErrorText = JSON.stringify(
        error?.response?.data ?? error?.message ?? "",
      ).toLowerCase();
      const errorMessage = getCustomerErrorMessage(
        error,
        "We could not place your order. Please try again.",
      );

      if (
        rawErrorText.includes("device not found") ||
        rawErrorText.includes("invalid or expired session")
      ) {
        toast.error("Session expired. Refreshing...");
        localStorage.removeItem("userInfo");
        localStorage.removeItem("guest_session_token");
        // Add a small delay to let the toast show
        setTimeout(() => window.location.reload(), 1500);
        return;
      }

      // Check for "writable nested fields" error (Backend issue workaround)
      if (rawErrorText.includes("writable nested fields")) {
        toast.success("Order placed successfully!");
        setShowReviewModal(false);
        void clearCart();
        navigate("/dashboard/orders");
        return;
      }

      toast.error(errorMessage);
    } finally {
      setIsSubmittingOrder(false);
    }
  };

  return (
    <div className="min-h-full bg-background text-foreground flex flex-col items-center pb-[160px]">
      <div className="w-full border-b border-border/30 bg-background/80 p-6 pb-4 shadow-sm shadow-black/20 backdrop-blur-md z-10">
        <h1 className="text-2xl font-black tracking-tight text-foreground">Your Order</h1>
        <p className="text-sm text-muted-foreground mt-1">Table {tableNumber} · Check your items before ordering</p>
      </div>
      <div className="flex-1 flex flex-col gap-y-3 w-full max-w-2xl overflow-y-auto px-4 pt-4 pb-48">
        {validCartItems.length === 0 ? (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            className="flex flex-col items-center justify-center h-64 space-y-4"
          >
            <div className="w-16 h-16 bg-secondary rounded-2xl flex items-center justify-center text-2xl">
              <ShoppingCart className="w-7 h-7 text-muted-foreground" strokeWidth={1.8} />
            </div>
            <p className="text-muted-foreground">Your cart is empty</p>
            <button
              onClick={() => navigate("/")}
              className="px-6 py-2.5 border border-border rounded-xl bg-card text-sm font-medium hover:bg-secondary transition-colors"
            >
              Browse Menu
            </button>
          </motion.div>
        ) : (
          <AnimatePresence mode="popLayout">
            {validCartItems.map((item) => (
              <motion.div
                layout
                key={item.id}
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, x: -100 }}
                transition={{ duration: 0.3 }}
                className="bg-card rounded-2xl p-3 pr-4 shadow-[0_16px_36px_rgba(0,0,0,0.18)] border border-border"
              >
                {(() => {
                  const categoryKey = getCategoryKey(item);
                  const categoryName = String(item.category_name || "").toLowerCase();
                  const isDrink =
                    DRINK_CATS.includes(categoryKey) ||
                    (!COFFEE_CATS.includes(categoryKey) && /drink|beverage|juice|soda/.test(categoryName));
                  const isCoffee =
                    COFFEE_CATS.includes(categoryKey) || /coffee|espresso|latte|cappuccino/.test(categoryName);
                  const isDessert =
                    DESSERT_CATS.includes(categoryKey) || /dessert|sweet|cake|ice\s?cream/.test(categoryName);
                  const needsTiming = isDrink || isCoffee || isDessert;
                  const itemTiming = itemTimings[String(item.id)];
                  const unitPrice = getEffectiveItemPrice(item);
                  const originalPrice = getOriginalItemPrice(item);
                  const discounted = hasItemDiscount(item);

                  return (
                    <>
                      <div className="flex items-center">
                        <div className="w-20 h-20 shrink-0 rounded-xl bg-secondary overflow-hidden relative shadow-md shadow-black/20">
                          {item.video && !item.image1 ? (
                            <video
                              src={resolveVideoUrl(item.video)}
                              className="w-full h-full object-cover"
                              muted
                              playsInline
                              webkit-playsinline="true"
                              loop
                              autoPlay
                            />
                          ) : (
                            <OptimizedImage
                              src={item.image1}
                              alt={item.item_name}
                              width={80}
                              height={80}
                              className="w-full h-full object-cover"
                            />
                          )}
                        </div>
                        <div className="ml-4 flex-1 min-w-0 flex flex-col justify-between">
                          <div>
                            <h2 className="font-bold text-sm text-foreground leading-tight truncate">{item.item_name}</h2>
                            <div className="mb-3">
                              <p className="text-primary font-bold text-sm">
                                {currencyCode} {unitPrice.toFixed(2)}
                              </p>
                              {discounted && (
                                <p className="text-[11px] text-muted-foreground line-through">
                                  {currencyCode} {originalPrice.toFixed(2)}
                                </p>
                              )}
                            </div>
                          </div>
                          <div className="flex items-center space-x-2">
                            <button
                              onClick={() => decrementQuantity(item.id)}
                              className="w-7 h-7 flex items-center justify-center bg-secondary hover:bg-white/10 rounded-full text-secondary-foreground transition-colors active:scale-90 duration-200"
                              aria-label={`Decrease ${item.item_name} quantity`}
                            >
                              <Minus className="w-3 h-3" strokeWidth={1.8} />
                            </button>
                            <span className="text-sm font-semibold w-4 text-center text-foreground">{item.quantity}</span>
                            <button
                              onClick={() => incrementQuantity(item.id)}
                              className="w-7 h-7 flex items-center justify-center bg-primary hover:bg-primary/90 rounded-full text-primary-text transition-colors active:scale-90 duration-200"
                              aria-label={`Increase ${item.item_name} quantity`}
                            >
                              <Plus className="w-3 h-3" strokeWidth={1.8} />
                            </button>
                          </div>
                        </div>
                        <button
                          className="ml-4 self-start text-muted-foreground hover:text-red-500 transition-colors"
                          onClick={() => removeFromCart(item.id)}
                          aria-label={`Remove ${item.item_name}`}
                        >
                          <Trash2 className="w-4 h-4" strokeWidth={1.8} />
                        </button>
                      </div>

                      {needsTiming && (
                        <div className="border-t border-border mt-3 pt-3">
                          <p className="text-[10px] font-semibold text-muted-foreground uppercase tracking-widest mb-2">
                            {isDrink
                              ? "When would you like your drink?"
                              : isCoffee
                              ? "When would you like your coffee?"
                              : "When would you like your dessert?"}
                          </p>
                          <div className="flex gap-2">
                            {isDrink && (
                              <>
                                <TimingButton
                                  label="Right now"
                                  sublabel="Bring immediately"
                                  icon={Zap}
                                  active={itemTiming === "now"}
                                  onClick={() => setTiming(String(item.id), "now")}
                                />
                                <TimingButton
                                  label="With food"
                                  sublabel="Serve together"
                                  icon={Clock3}
                                  active={itemTiming === "with_food"}
                                  onClick={() => setTiming(String(item.id), "with_food")}
                                />
                              </>
                            )}

                            {isCoffee && (
                              <>
                                <TimingButton
                                  label="Right now"
                                  sublabel="Bring immediately"
                                  icon={Zap}
                                  active={itemTiming === "now"}
                                  onClick={() => setTiming(String(item.id), "now")}
                                />
                                <TimingButton
                                  label="After food"
                                  sublabel="End of meal"
                                  icon={Coffee}
                                  active={itemTiming === "after_food"}
                                  onClick={() => setTiming(String(item.id), "after_food")}
                                />
                              </>
                            )}

                            {isDessert && (
                              <>
                                <TimingButton
                                  label="With food"
                                  sublabel="Together"
                                  icon={Clock3}
                                  active={itemTiming === "with_food"}
                                  onClick={() => setTiming(String(item.id), "with_food")}
                                />
                                <TimingButton
                                  label="After food"
                                  sublabel="End of meal"
                                  icon={Coffee}
                                  active={itemTiming === "after_food"}
                                  onClick={() => setTiming(String(item.id), "after_food")}
                                />
                              </>
                            )}
                          </div>
                        </div>
                      )}
                    </>
                  );
                })()}
              </motion.div>
            ))}
          </AnimatePresence>
        )}

        {validCartItems.length > 0 && upsellUiEnabled && activeCartUpsells.length > 0 && (
          <div className="mt-2">
            <p className="px-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
              Also worth adding
            </p>
            <div className="mt-1.5 bg-card border border-border rounded-2xl p-3 shadow-[0_16px_36px_rgba(0,0,0,0.18)]">
              {activeCartUpsells.map((suggestion) => (
                  <div
                    key={suggestion.id}
                    className="flex items-center gap-3 py-2 first:pt-0 last:pb-0 border-b border-border last:border-0"
                  >
                    <div className="w-14 h-14 rounded-xl overflow-hidden border border-border bg-secondary shrink-0">
                      <OptimizedImage
                        src={suggestion.image1}
                        alt={suggestion.item_name}
                        width={56}
                        height={56}
                        className="w-full h-full object-cover"
                      />
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="text-[10px] font-semibold uppercase tracking-[0.12em] text-primary">
                        Complete your order
                      </p>
                      <p className="text-[15px] font-bold text-foreground leading-tight truncate">
                        {suggestion.item_name}
                      </p>
                      <p className="text-[11px] text-muted-foreground leading-tight line-clamp-2">
                        {suggestion.upsell_message || "A starter to keep things going before the main arrives."}
                      </p>
                      <p className="text-base font-bold text-primary mt-1">
                        {currencyCode} {getEffectiveItemPrice(suggestion).toFixed(2)}
                      </p>
                    </div>
                    <div className="shrink-0 flex flex-col items-end gap-2">
                      <button
                        onClick={() => dismissSuggestedItem(suggestion, "declined")}
                        className="rounded-full border border-border px-3 py-1 text-xs font-semibold text-muted-foreground hover:bg-secondary"
                      >
                        No Thanks
                      </button>
                      <button
                        onClick={() => addSuggestedItem(suggestion)}
                        className="rounded-full bg-primary text-primary-text px-3.5 py-1.5 text-sm font-bold hover:bg-primary/90 transition-colors"
                      >
                        + Add
                      </button>
                    </div>
                  </div>
                ))}
            </div>
          </div>
        )}
      </div>
      {validCartItems.length > 0 && (
        <div className="w-full mt-auto">
          <div className="fixed bottom-[calc(80px+env(safe-area-inset-bottom))] left-1/2 z-40 w-full max-w-[430px] -translate-x-1/2 rounded-t-3xl border-t border-border bg-card/95 p-4 shadow-[0_-14px_34px_rgba(0,0,0,0.34)] backdrop-blur-lg">
            <div className="grid grid-cols-2 gap-4 mb-3">
              <div>
                <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Total Quantity</p>
                <p className="font-bold text-lg text-foreground">
                  {totalQuantity} Items
                </p>
              </div>
              <div className="text-right">
                <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Total Cost</p>
                <p className="font-bold text-2xl text-primary">
                  {currencyCode} {totalCost.toFixed(2)}
                </p>
              </div>
            </div>
            <button
              onClick={() => setShowReviewModal(true)}
              className="w-full h-14 bg-primary text-primary-text text-lg font-bold px-6 rounded-xl shadow-xl shadow-primary/30 hover:bg-primary/90 active:scale-95 transition-all flex items-center justify-between group"
            >
              <span>Place Order</span>
              <span className="flex items-center gap-2">
                {currencyCode} {totalCost.toFixed(2)}
                <span className="bg-white/20 rounded-full p-0.5 group-hover:bg-white/30 transition-colors">
                  <ArrowRight className="w-5 h-5" strokeWidth={1.8} />
                </span>
              </span>
            </button>
          </div>
        </div>
      )}

      {reviewModalVisible && (
        <div className="fixed inset-0 z-[100] flex h-[100dvh] items-center justify-center bg-black/55 p-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-[max(1rem,env(safe-area-inset-top))] backdrop-blur-[1px]">
          <div className="flex max-h-[min(640px,calc(100dvh-4rem))] min-h-0 w-full max-w-[22rem] flex-col gap-0 overflow-hidden rounded-2xl border border-border bg-card p-0 text-foreground shadow-2xl shadow-black/40 sm:rounded-3xl">
            <div className="relative shrink-0 border-b border-border p-3 pb-2.5 sm:p-4 sm:pb-3">
              <button
                type="button"
                onClick={() => setShowReviewModal(false)}
                className="absolute right-3 top-3 flex h-7 w-7 items-center justify-center rounded-full border border-border text-muted-foreground hover:bg-secondary"
              >
                <X className="w-4 h-4" />
              </button>

              <div className="flex items-center gap-2">
                <UtensilsCrossed className="h-5 w-5 shrink-0 text-slate-400" strokeWidth={1.8} />
                <div>
                  <h3 className="text-base font-bold text-foreground leading-tight">Review Your Order</h3>
                  <p className="text-xs text-slate-500">Check everything looks right</p>
                </div>
              </div>

              <div className="mt-2 flex items-center gap-2">
                <span className="flex items-center gap-1 bg-secondary text-secondary-foreground text-xs font-semibold px-2.5 py-1 rounded-full">
                  <MapPin className="w-3 h-3" strokeWidth={1.8} />
                  Table {tableNumber}
                </span>
              </div>
            </div>

            <div className="flex min-h-0 flex-col gap-2.5 overflow-hidden p-2.5 sm:p-3">
              <div className="flex min-h-0 flex-col">
                <p className="mb-1.5 shrink-0 text-[10px] font-bold uppercase tracking-widest text-slate-400">
                  Your Order
                </p>
                <div className="max-h-[clamp(4.75rem,28dvh,13.5rem)] touch-pan-y space-y-1.5 overflow-y-auto overscroll-contain pr-1 [-webkit-overflow-scrolling:touch] [scrollbar-gutter:stable]">
                  {validCartItems.map((item) => {
                    const preparationTimeLabel = getPreparationTimeLabel(item);
                    return (
                      <div key={`review-${item.id}`} className="flex items-center gap-2.5 rounded-xl border border-border bg-secondary p-2">
                        <div className="h-10 w-10 shrink-0 overflow-hidden rounded-lg bg-background">
                          <OptimizedImage
                            src={item.image1}
                            alt={item.item_name}
                            width={40}
                            height={40}
                            className="w-full h-full object-cover"
                          />
                        </div>
                        <div className="flex-1 min-w-0">
                          <p className="truncate text-[13px] font-semibold text-foreground">{item.item_name}</p>
                          {preparationTimeLabel && (
                            <p className="mt-0.5 flex items-center gap-1 text-[10px] font-medium text-muted-foreground">
                              <Clock3 className="h-3 w-3" strokeWidth={1.8} />
                              {preparationTimeLabel}
                            </p>
                          )}
                          {itemTimings[String(item.id)] && (
                            <p className="text-[10px] text-primary font-medium mt-0.5">
                              {TIMING_LABEL[itemTimings[String(item.id)]!]}
                            </p>
                          )}
                        </div>
                        <div className="text-right shrink-0">
                          <p className="text-[13px] font-bold text-foreground">{currencyCode} {getLineTotal(item, item.quantity).toFixed(2)}</p>
                          {hasItemDiscount(item) && (
                            <p className="text-[10px] text-slate-400 line-through">
                              {currencyCode} {(getOriginalItemPrice(item) * item.quantity).toFixed(2)}
                            </p>
                          )}
                          <p className="text-[10px] text-slate-400">×{item.quantity}</p>
                        </div>
                      </div>
                    );
                  })}
                </div>

                <div className="mt-1.5 flex shrink-0 items-center justify-between border-t border-border px-1 pt-1.5">
                  <span className="text-sm font-bold text-foreground">Total</span>
                  <span className="text-base font-bold text-primary">
                    {currencyCode} {totalCost.toFixed(2)}
                  </span>
                </div>
              </div>

              {payBeforeOrder && (
                <div className="shrink-0 space-y-1.5">
                  <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Payment Method</p>
                  <div className="flex gap-2">
                    {([
                      ...(onlinePaymentAvailable ? ["card" as const] : []),
                      ...(mobileMoneyAvailable ? ["mobile_money" as const] : []),
                      "cash" as const,
                    ]).map((method) => (
                      <button
                        key={method}
                        onClick={() => setPaymentMethod(method)}
                        className={`flex-1 flex items-center justify-center gap-1.5 py-2 rounded-xl border text-sm font-bold transition-all ${
                          paymentMethod === method
                            ? "bg-primary text-primary-text border-primary shadow-sm"
                            : "bg-secondary text-secondary-foreground border-border hover:border-primary/40"
                        }`}
                      >
                        {method === "card" ? (
                          <>
                            <CreditCard className="w-4 h-4" strokeWidth={1.8} />
                            Card
                          </>
                        ) : method === "mobile_money" ? (
                          <>
                            <Smartphone className="w-4 h-4" strokeWidth={1.8} />
                            MoMo
                          </>
                        ) : (
                          <>
                            <Banknote className="w-4 h-4" strokeWidth={1.8} />
                            Cash
                          </>
                        )}
                      </button>
                    ))}
                  </div>
                  {!onlinePaymentLoading && !onlinePaymentAvailable && !mobileMoneyAvailable && (
                    <p className="rounded-lg bg-amber-50 px-2.5 py-1.5 text-[10px] font-medium text-amber-700">
                      Online payment is unavailable until this restaurant connects a payment provider.
                    </p>
                  )}
                </div>
              )}

              <div className="shrink-0 space-y-1.5">
                <div className="flex items-center gap-2 text-muted-foreground font-bold text-[10px] uppercase tracking-widest">
                  <AlertCircle className="w-3.5 h-3.5" strokeWidth={1.8} />
                  Allergies & Special Requests
                </div>
                <textarea
                  placeholder="e.g. Nut allergy, Gluten free, Extra spicy..."
                  value={specialRequest}
                  onChange={(e) => setSpecialRequest(e.target.value)}
                  className="brand-secondary-outline h-12 w-full resize-none rounded-xl border bg-secondary p-2.5 text-sm text-foreground placeholder:text-muted-foreground focus-visible:ring-primary/20"
                />
              </div>
            </div>

            <div className="flex shrink-0 flex-col gap-1.5 border-t border-border bg-card p-2.5 sm:p-3">
              <button
                type="button"
                onClick={handleOrderNow}
                disabled={isSubmittingOrder}
                className="h-11 w-full rounded-xl bg-primary text-sm font-bold text-primary-text shadow-lg shadow-primary/20 transition-colors hover:bg-primary/90 disabled:opacity-70 sm:h-12 sm:text-base"
              >
                {isSubmittingOrder
                  ? payBeforeOrder && paymentMethod !== "cash"
                    ? "Starting Secure Payment..."
                    : "Placing Order..."
                  : payBeforeOrder && paymentMethod !== "cash"
                  ? `Pay ${currencyCode} ${totalCost.toFixed(2)} · ${paymentMethod === "mobile_money" ? "Mobile Money" : "Card"}`
                  : `Place Order · ${currencyCode} ${totalCost.toFixed(2)}`}
              </button>
              <button
                type="button"
                onClick={() => setShowReviewModal(false)}
                disabled={isSubmittingOrder}
                className="h-7 rounded-xl text-xs text-muted-foreground transition-colors hover:bg-secondary sm:h-8 sm:text-sm"
              >
                Wait, I forgot something...
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default ScreenCart;
