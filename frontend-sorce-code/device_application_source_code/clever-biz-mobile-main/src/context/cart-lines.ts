/** What the guest wrote for one dish. The kitchen shows allergies in red and notes in grey. */
export type CartLineRequest = { notes?: string; allergies?: string; allergy?: boolean };

export const REQUEST_MAX_LENGTH = 1000;

export const toLineRequest = (text: string, isAllergy: boolean): CartLineRequest => {
  const value = text.trim();
  return isAllergy ? { allergies: value, allergy: true } : value ? { notes: value } : {};
};

/** The same dish with a different request is a separate line, so one guest's allergy never spreads to another plate. */
export const cartLineKey = (line: { id: number } & CartLineRequest): string =>
  JSON.stringify([line.id, Boolean(line.allergy), line.allergies || "", line.notes || ""]);

export const addCartLine = <T extends { id: number; quantity: number } & CartLineRequest>(cart: T[], added: T): T[] => {
  const key = cartLineKey(added);
  return cart.some((line) => cartLineKey(line) === key)
    ? cart.map((line) => (cartLineKey(line) === key ? { ...line, quantity: line.quantity + added.quantity } : line))
    : [...cart, added];
};
