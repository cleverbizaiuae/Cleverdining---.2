import type { Page } from "@playwright/test";
import { CUSTOMER_URL, expect, Restaurant, type Table, test } from "../fixtures";

/** Scan the table's QR code and wait for the menu. */
const scan = async (page: Page, table: Table) => {
  await page.goto(table.link);
  await page.getByRole("button", { name: "View Menu", exact: true }).click({ timeout: 30_000 });
  await expect(page.getByPlaceholder("Search for food...")).toBeVisible();
  await expect(dish(page, "Truffle Pasta")).toBeVisible();
};
const dish = (page: Page, name: string) => page.getByRole("heading", { name, exact: true });
/** The bottom bar. The cart's name starts with its count, such as "1 Cart". */
const tab = (page: Page, name: string) => page.locator("div.fixed.bottom-0").getByRole("button", { name: new RegExp(`${name}$`) });

const addDish = async (page: Page, name: string, request?: string) => {
  await dish(page, name).click();
  const sheet = page.getByRole("dialog");
  if (request) {
    await sheet.getByLabel("Allergies or special requests").fill(request);
    await sheet.getByLabel("This is an allergy").check();
  }
  await sheet.getByRole("button", { name: /^Add/ }).click();
  await expect(sheet).toBeHidden();
};

/** Every order at the table, as the restaurant sees them. */
const ordersAt = async (restaurant: Restaurant, table: Table) => {
  const orders = await restaurant.get("/owners/orders/?page_size=200");
  const rows = orders.results?.orders ?? orders.results ?? orders;
  return rows.filter((order: { device_name: string }) => order.device_name === table.name);
};

const openBill = async (page: Page, amount: string) => {
  await tab(page, "Orders").click();
  await page.getByRole("button", { name: "Pay Now", exact: false }).click();
  const bill = page.getByRole("dialog");
  await expect(bill.getByText("Checkout", { exact: true })).toBeVisible();
  await expect(bill.getByText("Balance left").locator("..")).toContainText(amount);
  return bill;
};

test("a guest scans the table, orders with an allergy and follows the order", async ({ page, request }) => {
  const restaurant = await Restaurant.open(request);
  const table = await restaurant.addTable();
  await scan(page, table);
  await addDish(page, "Truffle Pasta", "No nuts please");
  await tab(page, "Cart").click();
  await expect(page.getByText("No nuts please")).toBeVisible();
  await page.getByRole("button", { name: "Increase Truffle Pasta quantity" }).click();
  await page.getByRole("button", { name: /^Place Order/ }).click();
  await page.getByRole("button", { name: "Place Order · AED 80.00" }).click();

  await expect(page).toHaveURL(/\/dashboard\/orders/);
  await expect(page.getByText("Truffle Pasta").first()).toBeVisible();
  await expect(page.getByText("Pending").first()).toBeVisible();
  const [placed] = await ordersAt(restaurant, table);
  const order = await restaurant.order(placed.id);
  expect(Number(order.total_price)).toBe(80);
  expect(order.order_items[0]).toMatchObject({ quantity: 2, allergy: true, allergies: "No nuts please" });

  await restaurant.patch(`/owners/orders/status/${placed.id}/`, { status: "preparing" });
  await expect(page.getByText(/Preparing/).first()).toBeVisible({ timeout: 30_000 });
});

test("a dish that sells out leaves the open menu straight away", async ({ page, request }) => {
  const restaurant = await Restaurant.open(request);
  const table = await restaurant.addTable();
  const name = `Soup ${table.name}`;
  const soup = await restaurant.addDish(name);
  await scan(page, table);
  await expect(dish(page, name)).toBeVisible();
  await restaurant.patch(`/owners/items/${soup.id}/`, { availability: false });
  await expect(dish(page, name)).toBeHidden();
});

test("a guest is told to ask for service when the restaurant stops QR orders", async ({ page, request, problems }) => {
  const table = await (await Restaurant.open(request)).addTable();
  await scan(page, table);
  await page.route("**/api/customer/qr/context/", (route) => route.fulfill({ status: 403, json: {}, headers: { "Access-Control-Allow-Origin": "*" } }));
  await page.reload();
  const message = page.getByText("Please ask your server to place your order.");
  await expect(message).toBeVisible();
  // Nothing may cover the message, such as the coloured cover shown while the app starts.
  await message.click();
  problems.splice(0, problems.length, ...problems.filter((problem) => !problem.startsWith("403 GET /api/customer/qr/context/")));
});

test("searching the menu and clearing the search keeps the cart", async ({ page, request }) => {
  const table = await (await Restaurant.open(request)).addTable();
  await scan(page, table);
  await addDish(page, "Truffle Pasta");
  await expect(tab(page, "Cart")).toContainText("1");
  const search = page.getByPlaceholder("Search for food...");
  await search.fill("salmon");
  await expect(dish(page, "Truffle Pasta")).toBeHidden();
  await expect(dish(page, "Grilled Salmon")).toBeVisible();
  await search.fill("");
  await expect(dish(page, "Truffle Pasta")).toBeVisible();
  await tab(page, "Cart").click();
  await expect(page.getByRole("button", { name: "Remove Truffle Pasta" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: "Remove Truffle Pasta" })).toBeVisible();
  await page.getByRole("button", { name: "Remove Truffle Pasta" }).click();
  await expect(page.getByRole("button", { name: /^Place Order/ })).toBeHidden();
});

test("a guest pays the whole bill in cash with a tip", async ({ page, request }) => {
  const restaurant = await Restaurant.open(request);
  const table = await restaurant.addTable();
  const order = await restaurant.guestOrders(table, [{ name: "Truffle Pasta" }]);
  await scan(page, table);
  const bill = await openBill(page, "AED 40.00");
  await bill.getByRole("button", { name: /^10%/ }).click();
  await bill.getByRole("button", { name: "Pay Now · AED 44.00" }).click();
  await expect(page.getByText("Staff is on their way to collect your cash")).toBeVisible();
  await restaurant.patch(`/owners/orders/confirm-cash/${order.id}/`);
  await expect(page.getByText("Staff is on their way to collect your cash")).toBeHidden({ timeout: 30_000 });
  const paid = await restaurant.order(order.id);
  expect(paid.payment_status).toBe("paid");
  expect(Number(paid.tip_amount)).toBe(4);
});

test("two guests split the bill evenly and each pays a share", async ({ page, colleague, request }) => {
  const restaurant = await Restaurant.open(request);
  const table = await restaurant.addTable();
  const order = await restaurant.guestOrders(table, [{ name: "Truffle Pasta" }, { name: "Grilled Salmon" }]);
  const friend = await colleague();
  await scan(page, table);
  await scan(friend, table);

  const first = await openBill(page, "AED 100.00");
  await first.getByRole("button", { name: "Evenly" }).click();
  await first.getByRole("button", { name: "÷2" }).click();
  await first.getByRole("button", { name: "Pay My Share · AED 50.00" }).click();
  await expect(page.getByText("Staff is on their way to collect your cash")).toBeVisible();
  await restaurant.patch(`/owners/orders/confirm-cash/${order.id}/`);
  expect((await restaurant.order(order.id)).payment_status).not.toBe("paid");

  const second = await openBill(friend, "AED 50.00");
  await second.getByRole("button", { name: "Evenly" }).click();
  await second.getByRole("button", { name: "÷2" }).click();
  await second.getByRole("button", { name: "Pay My Share · AED 50.00" }).click();
  await expect(friend.getByText("Staff is on their way to collect your cash")).toBeVisible();
  await restaurant.patch(`/owners/orders/confirm-cash/${order.id}/`);
  expect((await restaurant.order(order.id)).payment_status).toBe("paid");
});

test("a guest pays only for their own dish", async ({ page, request }) => {
  const restaurant = await Restaurant.open(request);
  const table = await restaurant.addTable();
  const order = await restaurant.guestOrders(table, [{ name: "Truffle Pasta" }, { name: "Grilled Salmon" }]);
  await scan(page, table);
  const bill = await openBill(page, "AED 100.00");
  await bill.getByRole("button", { name: "My Items" }).click();
  await expect(bill.getByText("Balance left").locator("..")).toContainText("AED 100.00");
  await bill.getByRole("button", { name: /Truffle Pasta/ }).click();
  await bill.getByRole("button", { name: "Pay Now · AED 40.00" }).click();
  await expect(page.getByText("Staff is on their way to collect your cash")).toBeVisible();
  await restaurant.patch(`/owners/orders/confirm-cash/${order.id}/`);
  expect((await restaurant.order(order.id)).payment_status).not.toBe("paid");
  await expect(page.getByText("AED 40.00 already paid · AED 60.00 left")).toBeVisible({ timeout: 30_000 });
});

test("a guest calls a waiter and chats with the restaurant", async ({ page, request }) => {
  const restaurant = await Restaurant.open(request);
  const table = await restaurant.addTable();
  await scan(page, table);
  await tab(page, "Call").click();
  await page.getByRole("dialog").getByRole("button", { name: "Call Waiter" }).click();
  await expect(page.getByRole("dialog")).toBeHidden();
  await tab(page, "Message").click();
  await page.getByPlaceholder("Type a message...").fill("Could we have some water?");
  await page.keyboard.press("Enter");
  await expect(page.getByText("Could we have some water?")).toBeVisible();
  const said = async () => JSON.stringify(await restaurant.get(`/message/chat/?device_id=${table.id}`));
  await expect.poll(said).toContain("Could we have some water?");
  expect(JSON.stringify(await restaurant.get("/api/table-messages/"))).toContain(`${table.name} is requesting assistance.`);
  await page.reload();
  await expect(page.getByText("Could we have some water?")).toBeVisible();
});

test("someone who has not scanned a table is asked to scan", async ({ page }) => {
  await page.goto(`${CUSTOMER_URL}/dashboard/cart`);
  await expect(page.getByText(/scan the QR code/i).first()).toBeVisible();
});
