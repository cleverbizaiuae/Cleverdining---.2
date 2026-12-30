import React, { createContext, useContext, useState, useEffect } from "react";
import axiosInstance from "../lib/axios";
import {
  clearPendingUpsellAcceptances,
  trackUpsellCategoryRemoved,
} from "../lib/upsellSession";
import { getTableIdentity, TABLE_NAME, TABLE_NUMBER } from "../lib/tableIdentity";
import { getDiscountPercent, toSafeNumber } from "../utils/pricing";
import type { PreparationTimeSource } from "../utils/preparationTime";
import { addCartLine, cartLineKey, type CartLineRequest } from "./cart-lines";

export { TABLE_NAME, TABLE_NUMBER };

export type CartItem = PreparationTimeSource & CartLineRequest & {
  id: number;
  item_name: string;
  price: string;
  discount_percentage?: number;
  final_price?: string | number;
  description: string;
  slug: string;
  category: number;
  restaurant: number;
  category_name: string;
  image1: string;
  availability: boolean;
  video: string;
  restaurant_name: string;
  quantity: number;
};

type CartContextType = {
  cart: CartItem[];
  addToCart: (item: Omit<CartItem, "quantity">, quantity?: number) => Promise<boolean>;
  reconcileCartWithMenu: (items: Omit<CartItem, "quantity">[], restaurantId?: number | null) => void;
  removeFromCart: (line: CartItem) => void;
  incrementQuantity: (line: CartItem) => void;
  decrementQuantity: (line: CartItem) => void;
  clearCart: () => void;
};

const CartContext = createContext<CartContextType | undefined>(undefined);

const sanitizeCartItems = (raw: unknown): CartItem[] => {
  if (!Array.isArray(raw)) return [];

  return raw
    .filter((entry: any) => entry && typeof entry === "object")
    .map((entry: any) => {
      const price = toSafeNumber(entry.price);
      const quantity = Number(entry.quantity);
      if (
        !Number.isInteger(entry.id) ||
        entry.id <= 0 ||
        typeof entry.item_name !== "string" ||
        !entry.item_name.trim() ||
        !Number.isFinite(price) ||
        price < 0
      ) {
        return null;
      }

      return {
        id: entry.id,
        item_name: entry.item_name.trim(),
        price: String(price),
        discount_percentage: getDiscountPercent(entry),
        final_price: entry.final_price,
        description: String(entry.description || ""),
        slug: String(entry.slug || ""),
        category: Number(entry.category || 0),
        restaurant: Number(entry.restaurant || 0),
        category_name: String(entry.category_name || ""),
        image1: String(entry.image1 || ""),
        availability: Boolean(entry.availability),
        video: String(entry.video || ""),
        restaurant_name: String(entry.restaurant_name || ""),
        preparation_time_minutes: entry.preparation_time_minutes,
        preparation_time_min: entry.preparation_time_min,
        preparation_time_max: entry.preparation_time_max,
        preparation_time: entry.preparation_time,
        estimated_preparation_time: entry.estimated_preparation_time,
        notes: String(entry.notes || ""),
        allergies: String(entry.allergies || ""),
        allergy: Boolean(entry.allergy),
        quantity: Number.isInteger(quantity) && quantity > 0 ? quantity : 1,
      } as CartItem;
    })
    .filter((entry): entry is CartItem => !!entry);
};

const getCartStorageKeys = (sessionToken?: string | null): string[] => {
  const keys: string[] = [];
  if (sessionToken) return [`cb:cart:${sessionToken}`];

  try {
    const tableInfo = getTableIdentity();
    if (tableInfo.guestSessionId) {
      keys.push(`cb:cart:session:${tableInfo.guestSessionId}`);
    }
  } catch {
    // No guest session means there is no cart to persist.
  }

  return keys;
};

const readStoredCart = (sessionToken?: string | null): CartItem[] => {
  for (const key of getCartStorageKeys(sessionToken)) {
    try {
      const raw = localStorage.getItem(key);
      const parsed = raw ? sanitizeCartItems(JSON.parse(raw)) : [];
      if (parsed.length) return parsed;
    } catch {
      // Try the next key.
    }
  }
  return [];
};

const persistCart = (cart: CartItem[], sessionToken?: string | null) => {
  const keys = getCartStorageKeys(sessionToken);
  keys.forEach((key) => {
    try {
      if (cart.length) {
        localStorage.setItem(key, JSON.stringify(cart));
      } else {
        localStorage.removeItem(key);
      }
    } catch {
      // Non-blocking.
    }
  });
};

export const useCart = () => {
  const ctx = useContext(CartContext);
  if (!ctx) throw new Error("useCart must be used within CartProvider");
  return ctx;
};

export const CartProvider: React.FC<{ children: React.ReactNode }> = ({
  children,
}) => {
  // Each phone keeps its own basket. The table shares one session on the server,
  // so loading the server cart would add another guest's unordered dishes here.
  const [cart, setCart] = useState<CartItem[]>(() =>
    readStoredCart(localStorage.getItem("guest_session_token")),
  );

  useEffect(() => {
    persistCart(cart, localStorage.getItem("guest_session_token"));
  }, [cart]);

  const addToCart = React.useCallback(async (item: Omit<CartItem, "quantity">, quantity: number = 1) => {
    const parsedPrice = toSafeNumber(item?.price);
    if (
      !item ||
      !Number.isInteger(item.id) ||
      item.id <= 0 ||
      typeof item.item_name !== "string" ||
      !item.item_name.trim() ||
      !Number.isFinite(parsedPrice) ||
      parsedPrice < 0
    ) {
      console.warn("Invalid cart item rejected:", item);
      return false;
    }

    const safeQuantity = Number.isInteger(quantity) && quantity > 0 ? quantity : 1;
    const normalizedItem = {
      ...item,
      item_name: item.item_name.trim(),
      price: String(parsedPrice),
      discount_percentage: getDiscountPercent(item),
    };

    // Optimistic update
    setCart((prev) => addCartLine(prev, { ...normalizedItem, quantity: safeQuantity }));

    // Server sync
    const sessionToken = localStorage.getItem("guest_session_token");
    if (sessionToken) {
      void axiosInstance.post("/api/customer/cart/add_item/", {
          item_id: normalizedItem.id,
          quantity: safeQuantity
        }).catch((error) => {
          console.warn("Server cart sync failed after local add", error);
        });
    }
    return true;
  }, []);

  const reconcileCartWithMenu = React.useCallback((menuItems: Omit<CartItem, "quantity">[], restaurantId?: number | null) => {
    const availableById = new Map(
      menuItems
        .filter((item) => item && Number.isInteger(item.id) && item.id > 0 && item.availability !== false)
        .map((item) => [item.id, item])
    );
    if (!availableById.size) return;

    setCart((current) => {
      const next = current.flatMap((cartItem) => {
        const liveItem = availableById.get(cartItem.id);
        if (liveItem) {
          const { quantity, notes, allergies, allergy } = cartItem;
          return [{ ...liveItem, quantity, notes, allergies, allergy } as CartItem];
        }

        const belongsToCurrentRestaurant =
          !restaurantId || !cartItem.restaurant || Number(cartItem.restaurant) === Number(restaurantId);
        return belongsToCurrentRestaurant ? [] : [cartItem];
      });

      const unchanged =
        next.length === current.length &&
        next.every((item, index) =>
          item.id === current[index]?.id &&
          item.quantity === current[index]?.quantity &&
          item.item_name === current[index]?.item_name &&
          item.price === current[index]?.price &&
          item.availability === current[index]?.availability
        );
      return unchanged ? current : next;
    });
  }, []);

  const removeFromCart = React.useCallback(async (line: CartItem) => {
    const key = cartLineKey(line);
    // The dish can still be in the cart on another line with a different request.
    if (!cart.some((i) => i.id === line.id && cartLineKey(i) !== key)) {
      clearPendingUpsellAcceptances([line.id]);
      if (line.category) trackUpsellCategoryRemoved(line.category);
    }
    setCart((prev) => prev.filter((i) => cartLineKey(i) !== key));
    // Note: Backend doesn't have remove item endpoint yet.
  }, [cart]);

  const incrementQuantity = React.useCallback(async (line: CartItem) => {
    setCart((prev) =>
      prev.map((i) =>
        cartLineKey(i) === cartLineKey(line) ? { ...i, quantity: i.quantity + 1 } : i
      )
    );

    const sessionToken = localStorage.getItem("guest_session_token");
    if (sessionToken) {
      void axiosInstance.post("/api/customer/cart/add_item/", {
          item_id: line.id,
          quantity: 1
        }).catch((error) => {
          console.warn("Server cart sync failed after local increment", error);
        });
    }
  }, []);

  const decrementQuantity = React.useCallback(async (line: CartItem) => {
    setCart((prev) =>
      prev.map((i) =>
        cartLineKey(i) === cartLineKey(line) && i.quantity > 1
          ? { ...i, quantity: i.quantity - 1 }
          : i
      )
    );
    // Server sync skipped until backend supports robust decrement/delete
  }, []);

  const clearCart = React.useCallback(async () => {
    setCart([]);
    // Clearing one order must not reset the table guest's upsell allowance.
    // The allowance is reset only when the complete guest session ends.
    const sessionToken = localStorage.getItem("guest_session_token");
    persistCart([], sessionToken);
    if (sessionToken) {
      try {
        await axiosInstance.post("/api/customer/cart/clear/");
      } catch (error) {
        console.error("Failed to clear server cart", error);
      }
    }
  }, []);

  const value = React.useMemo(() => ({
    cart,
    addToCart,
    reconcileCartWithMenu,
    removeFromCart,
    incrementQuantity,
    decrementQuantity,
    clearCart
  }), [cart, addToCart, reconcileCartWithMenu, removeFromCart, incrementQuantity, decrementQuantity, clearCart]);

  return (
    <CartContext.Provider value={value}>
      {children}
    </CartContext.Provider>
  );
};
