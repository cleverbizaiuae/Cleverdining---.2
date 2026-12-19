export type ProviderAvailability = {
  code?: string;
  isAllowed?: boolean;
  isConfigured?: boolean;
  isActive?: boolean;
  gateway?: { connectionStatus?: string } | null;
};

/** Providers that add a method next to the main card processor (they need not be the active gateway). */
export const MOBILE_MONEY_PROVIDERS = new Set(["paystack"]);

export const hasActiveOnlineProvider = (providers: ProviderAvailability[]): boolean =>
  providers.some((provider) => provider.isAllowed && provider.isConfigured && provider.isActive);

export const hasMobileMoneyProvider = (providers: ProviderAvailability[]): boolean =>
  providers.some(
    (provider) =>
      MOBILE_MONEY_PROVIDERS.has(String(provider.code || "").toLowerCase()) &&
      provider.isAllowed &&
      provider.isConfigured &&
      provider.gateway?.connectionStatus !== "disabled",
  );
