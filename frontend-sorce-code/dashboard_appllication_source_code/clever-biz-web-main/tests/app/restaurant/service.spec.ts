import { expect, PASSCODE, PASSWORD, Restaurant, signIn, test } from "../fixtures";

test("kitchen and bar each prepare their part of a phone order", async ({ page, request, colleague }) => {
  const restaurant = await Restaurant.open(request);
  await signIn(page, request, "chef");
  await page.goto("/qr/chefadmindashboard/orders");
  await expect(page.getByText("Network online")).toBeVisible();

  // The order arrives while the kitchen screen is open.
  const table = await restaurant.addTable();
  const order = await restaurant.guestOrders(table, [{ name: "Truffle Pasta", quantity: 2 }, { name: "Mint Lemonade" }], { allergies: "Peanuts" });
  const ticket = page.locator("article", { hasText: table.name });
  await expect(ticket).toContainText("Truffle Pasta");
  await expect(ticket).toContainText("Peanuts");
  await expect(ticket).not.toContainText("Mint Lemonade");
  await ticket.getByRole("button", { name: "Start preparing" }).click();
  await ticket.getByRole("button", { name: /ready/i }).click();
  await expect(page.locator("#service-kds-lane-ready")).toContainText(table.name);

  const bar = await colleague();
  await signIn(bar, request, "bartender");
  await bar.goto("/qr/stationadmindashboard/orders");
  const drinks = bar.locator("article", { hasText: table.name });
  await expect(drinks).toContainText("Mint Lemonade");
  await expect(drinks).not.toContainText("Truffle Pasta");
  await drinks.getByRole("button", { name: "Start preparing" }).click();
  await drinks.getByRole("button", { name: /ready/i }).click();
  await expect.poll(async () => (await restaurant.order(order.id)).status).toBe("served");
});

test("a waiter takes an order at the table and the kitchen receives it", async ({ page, request, colleague }) => {
  const restaurant = await Restaurant.open(request);
  const table = await restaurant.addTable();
  await signIn(page, request, "staff");
  await page.goto("/ts/staffadmindashboard/floor");
  await page.getByLabel("Find a table").fill(table.name);
  await page.getByRole("button", { name: "Add order" }).click();
  const composer = page.getByLabel(`Compose order for ${table.name}`);
  await composer.getByRole("button", { name: /Grilled Salmon/ }).click();
  await composer.getByLabel("Guests").fill("3");
  await composer.getByLabel("Allergies").fill("Shellfish");
  await composer.getByRole("button", { name: "Send to Kitchen" }).click();
  await expect(composer).toHaveCount(0);
  await expect(page.getByLabel(`${table.name} Kitchen ticket`)).toContainText("Grilled Salmon");

  const kitchen = await colleague();
  await signIn(kitchen, request, "chef");
  await kitchen.goto("/ts/chefadmindashboard/orders");
  const ticket = kitchen.locator("article", { hasText: table.name });
  await expect(ticket).toContainText("Shellfish");
  await ticket.getByRole("button", { name: "Start preparing" }).click();
  await ticket.getByRole("button", { name: /ready/i }).click();
  await expect(page.getByText(/Ready/).first()).toBeVisible();
});

test("a waiter moves an order to delivered and records the cash", async ({ page, request }) => {
  const restaurant = await Restaurant.open(request);
  const table = await restaurant.addTable();
  const order = await restaurant.guestOrders(table, [{ name: "Truffle Pasta" }]);
  await signIn(page, request, "staff");
  await page.goto("/staffadmindashboard");
  const row = page.getByRole("row", { name: new RegExp(table.name) });
  await expect(row).toContainText("unpaid");
  await row.getByRole("combobox").selectOption("delivered");
  await expect.poll(async () => (await restaurant.order(order.id)).status).toBe("delivered");
  await restaurant.patch(`/owners/orders/confirm-cash/${order.id}/`);
  await page.reload();
  await expect(row).toContainText(/[^n]paid/i);
  await expect(row.getByRole("combobox")).toBeDisabled();
});

test("the cashier opens a shift, takes a payment and closes the shift", async ({ page, request }) => {
  const restaurant = await Restaurant.open(request);
  const table = await restaurant.addTable();
  const order = await restaurant.guestOrders(table, [{ name: "Truffle Pasta" }, { name: "Mint Lemonade" }]);
  await signIn(page, request, "cashier");
  await page.goto("/qr/qr-cashier");
  await page.getByLabel("Opening cash").fill("100");
  await page.getByLabel("Till passcode").fill(PASSCODE);
  await page.getByRole("button", { name: "Open shift" }).click();
  await expect(page.getByText("Shift opened.")).toBeVisible();

  const bill = page.locator("article", { hasText: table.name });
  await expect(bill).toContainText("AED 60.00 due");
  await bill.getByRole("button", { name: "Take payment" }).click();
  await page.getByLabel(/Amount/).first().fill("60");
  await page.getByLabel(/tendered|received/i).fill("100");
  await page.getByRole("button", { name: "Record payment" }).click();
  await expect(page.getByText("Payment recorded.")).toBeVisible();
  await expect(page.getByText("AED 160.00").first()).toBeVisible();
  await expect(bill).toHaveCount(0);
  expect((await restaurant.order(order.id)).payment_status).toBe("paid");
});

for (const [role, path] of [["manager", "/restaurant/messages"], ["chef", "/chef/messages"]] as const) {
  test(`the ${role} answers a guest, who sees the reply on their phone`, async ({ page, request, colleague }) => {
    const restaurant = await Restaurant.open(request);
    const table = await restaurant.addTable();
    const guest = await colleague();
    await guest.goto(table.link);
    await guest.getByRole("button", { name: "View Menu", exact: true }).click({ timeout: 30_000 });
    await guest.getByRole("button", { name: "Message", exact: true }).click();
    await guest.getByPlaceholder("Type a message...").fill("Is our table ready?");
    await guest.keyboard.press("Enter");

    await signIn(page, request, role);
    await page.goto(path);
    const openChat = async () => {
      await page.getByPlaceholder("Search tables...").fill(table.name);
      await page.getByText(table.name).first().click();
    };
    const visible = (text: string) => page.getByText(text).filter({ visible: true }).first();
    await openChat();
    await expect(visible("Is our table ready?")).toBeVisible();
    await page.getByPlaceholder("Type your message...").fill("Yes, please come in");
    await page.keyboard.press("Enter");
    await expect(visible("Yes, please come in")).toBeVisible();
    await expect(guest.getByText("Yes, please come in").first()).toBeVisible();
    await page.reload();
    await openChat();
    await expect(visible("Yes, please come in")).toBeVisible();
  });
}

test("the manager adds a table and a team member, who can then sign in", async ({ page, request }) => {
  const stamp = Date.now().toString(36);
  await signIn(page, request, "manager");
  await page.goto("/restaurant/devices");
  await page.getByRole("button", { name: "Add Table" }).click();
  await page.getByPlaceholder("e.g. Table 1").fill(`Terrace ${stamp}`);
  await page.getByPlaceholder("e.g. Patio").fill("Terrace");
  await page.getByRole("button", { name: "Create Table" }).click();
  await expect(page.getByText(`Terrace ${stamp}`).filter({ visible: true }).first()).toBeVisible();

  await page.goto("/restaurant/management");
  await page.getByRole("button", { name: "Add Member" }).click();
  await page.getByPlaceholder("Full Name").fill(`Noor ${stamp}`);
  await page.getByPlaceholder("user@restaurant.com").fill(`noor-${stamp}@bistro.test`);
  await page.getByPlaceholder("••••••••").fill(PASSWORD);
  await page.getByRole("button", { name: "Create Member" }).click();
  await expect(page.getByText(`Noor ${stamp}`).filter({ visible: true }).first()).toBeVisible();
  const login = await request.post("http://127.0.0.1:8000/login/", { data: { email: `noor-${stamp}@bistro.test`, password: PASSWORD } });
  expect(login.ok()).toBeTruthy();
});

test("the manager books a table for a guest", async ({ page, request }) => {
  const restaurant = await Restaurant.open(request);
  const table = await restaurant.addTable();
  await signIn(page, request, "manager");
  await page.goto("/restaurant/reservations");
  await page.getByRole("button", { name: "New Reservation" }).click();
  const form = page.locator("div.fixed").last();
  const tomorrow = new Date(Date.now() + 86_400_000).toISOString().slice(0, 10);
  const name = `Guest ${table.name}`;
  await form.locator("label", { hasText: "Name" }).locator("input").first().fill(name);
  await form.locator("label", { hasText: /Phone/ }).locator("input").fill("+971501234567");
  await form.getByRole("combobox").first().selectOption({ label: await form.locator("option", { hasText: table.name }).first().innerText() });
  await form.locator("input[type=date]").fill(tomorrow);
  await form.locator("input[type=time]").fill("19:00");
  await form.getByRole("button", { name: /Create|Save/ }).last().click();
  await expect.poll(async () => JSON.stringify(await restaurant.get("/owners/reservations/"))).toContain(name);
});

test("Super Admin signs in and sees every restaurant", async ({ page, problems }) => {
  await page.goto("/superadmin/login");
  await page.locator("input[type=email]").fill("superadmin@platform.test");
  await page.locator("input[type=password]").fill(PASSWORD);
  await page.locator("button[type=submit]").click();
  await expect(page).toHaveURL(/\/superadmin$/);
  for (const [path, text] of [
    ["/superadmin/management", "Rival House"], ["/superadmin/crm", "CRM"], ["/superadmin/multi-location", "Multi"],
    ["/superadmin/packages", "Growth"], ["/superadmin/licences", "Bistro House"], ["/superadmin/inventory-health", "Inventory"],
    ["/superadmin/settings", "Settings"], ["/superadmin/integrations", "Integrations"], 
  ]) {
    await page.goto(path);
    await expect(page.getByText(text).filter({ visible: true }).first(), path).toBeVisible();
    await page.waitForLoadState("networkidle", { timeout: 3_000 }).catch(() => undefined);
    expect(problems, path).toEqual([]);
  }

  const stamp = Date.now().toString(36);
  await page.goto("/superadmin/register-restaurant");
  await page.locator("[name=customerName]").fill("Lina Owner");
  await page.locator("[name=restaurantName]").fill(`Harbour ${stamp}`);
  await page.locator("[name=location]").fill("Dubai, UAE");
  await page.locator("[name=phoneNumber]").fill(`5${Date.now().toString().slice(-8)}`);
  await page.locator("[name=paymentProcessor]").selectOption("stripe");
  await page.locator("[name=email]").fill(`lina-${stamp}@harbour.test`);
  await page.locator("[name=password]").fill(PASSWORD);
  await page.getByTestId("submit-btn").click();
  await expect(page).toHaveURL(/\/superadmin\/management$/);
  await expect(page.getByText(`Harbour ${stamp}`).filter({ visible: true }).first()).toBeVisible();
});
