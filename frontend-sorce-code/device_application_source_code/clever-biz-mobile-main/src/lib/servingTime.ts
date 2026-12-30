export type ServedCourse = "drink" | "coffee" | "dessert";

/** Which "when would you like it?" question a dish gets, from its category's name. */
export const servedCourse = (categoryName?: string | null): ServedCourse | null => {
  const name = String(categoryName ?? "").toLowerCase();
  if (/coffee|espresso|latte|cappuccino/.test(name)) return "coffee";
  if (/drink|beverage|juice|soda/.test(name)) return "drink";
  if (/dessert|sweet|cake|ice\s?cream/.test(name)) return "dessert";
  return null;
};
