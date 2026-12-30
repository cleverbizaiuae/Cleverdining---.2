export interface BillOrder {
  total: number;
  tip: number;
  remaining: number;
}

/**
 * One guest's share when the table splits its bill equally. Same rule as the
 * server's `even_share`: a share of the whole bill without tips, rounded up,
 * and never more than what is still owed.
 */
export const evenShare = (orders: BillOrder[], people: number): number => {
  const cents = (value: number) => Math.round(value * 100);
  const bill = orders.reduce((sum, order) => sum + cents(order.total) - cents(order.tip), 0);
  const remaining = orders.reduce((sum, order) => sum + cents(order.remaining), 0);
  return Math.min(Math.ceil(bill / Math.max(people, 1)), remaining) / 100;
};

/** The tip in money. A percentage is taken from what this guest is paying. */
export const tipFor = (choice: string, customAmount: string, paying: number): number => {
  if (choice === "none") return 0;
  const tip = choice === "custom" ? Number(customAmount) : (paying * Number(choice)) / 100;
  return Number.isFinite(tip) && tip > 0 ? Math.round(tip * 100) / 100 : 0;
};
