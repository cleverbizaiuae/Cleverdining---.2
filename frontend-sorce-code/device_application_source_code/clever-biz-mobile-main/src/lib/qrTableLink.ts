export function readQrTableLink(query: URLSearchParams, routeRestaurant?: string, tableToken?: string) {
  const handoff = query.has("restaurantId");
  const restaurant = routeRestaurant || query.get("restaurant_id") || query.get("restaurantId");
  const device = query.get("id") || query.get("table_id") || (handoff ? query.get("table") : null);
  const tableNumber = query.get("tableNumber") || query.get("table_number");
  const tableName = query.get("tableName") || query.get("table_name") || (!handoff ? query.get("table") : null);
  if (!tableToken && !device && !(restaurant && (tableNumber || tableName))) return null;
  return {
    ...(restaurant && { restaurant_id: restaurant }),
    ...(tableToken && { table_token: tableToken }),
    ...(device && { device_id: device }),
    ...(tableNumber && { table_number: tableNumber }),
    ...(tableName && { table_name: tableName }),
  };
}
