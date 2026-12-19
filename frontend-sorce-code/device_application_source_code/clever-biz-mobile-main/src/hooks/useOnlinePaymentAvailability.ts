import { useEffect, useState } from "react";
import { cachedGet } from "@/lib/requestCache";
import {
  hasActiveOnlineProvider,
  hasMobileMoneyProvider,
  type ProviderAvailability,
} from "@/lib/paymentProviderAvailability";

export const useOnlinePaymentAvailability = (restaurantId: string | number | null | undefined) => {
  const [available, setAvailable] = useState(false);
  const [mobileMoneyAvailable, setMobileMoneyAvailable] = useState(false);
  const [loading, setLoading] = useState(Boolean(restaurantId));

  useEffect(() => {
    let cancelled = false;
    if (!restaurantId) {
      setAvailable(false);
      setMobileMoneyAvailable(false);
      setLoading(false);
      return () => {
        cancelled = true;
      };
    }

    setLoading(true);
    cachedGet<ProviderAvailability[]>(
      "/api/payment-providers",
      { params: { restaurantId } },
      { ttlMs: 30_000 },
    )
      .then((response) => {
        if (cancelled) return;
        const providers = Array.isArray(response.data) ? response.data : [];
        setAvailable(hasActiveOnlineProvider(providers));
        setMobileMoneyAvailable(hasMobileMoneyProvider(providers));
      })
      .catch(() => {
        if (!cancelled) {
          setAvailable(false);
          setMobileMoneyAvailable(false);
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [restaurantId]);

  return { available, mobileMoneyAvailable, loading };
};
