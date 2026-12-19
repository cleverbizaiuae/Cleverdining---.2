export type OrderPaymentMethod = "cash" | "card" | "mobile_money";

/** Online methods (card, mobile money) hand off to the gateway after a pay-before order is saved. */
export const shouldStartCheckoutAfterOrder = (
  orderStatus: unknown,
  paymentMethod: OrderPaymentMethod,
): boolean =>
  paymentMethod !== "cash" &&
  String(orderStatus ?? "").trim().toLowerCase() === "awaiting_payment";

/** Provider sent to create-checkout-session for an online method. */
export const checkoutProviderFor = (paymentMethod: OrderPaymentMethod): string =>
  paymentMethod === "mobile_money" ? "paystack" : "card";
