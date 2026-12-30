import { type Role, emailFor, expect, PASSWORD, signIn, test } from "../fixtures";

const managerScreens = [
  ["", "Dashboard"], ["/orders", "List of Orders"], ["/reservations", "Reservation Settings"],
  ["/management", "Team Management"], ["/devices", "Registered Table List"], ["/refunds", "Refund approvals"],
  ["/payments", "Payment Settings"], ["/reviews", "Review Settings"], ["/messages", "No Chat Selected"],
  ["/upsell", "AI Upsell"], ["/branding", "Restaurant Branding"], ["/crm", "Customer of bistro"], ["/leads", "Lead of bistro"],
];
const manager = managerScreens.map(([path, text]) => [`/restaurant${path}`, text]);

const screens: Record<Role, string[][]> = {
  owner: [...manager, ["/multilocation", "My locations"], ["/multilocation/reports", "Location performance"], ["/multilocation/locations", "Bistro House"]],
  manager: [...manager, ["/qr/admindashboard/inventory", "Inventory"], ["/qr/admindashboard/recipes", "Recipes"]],
  staff: [
    ["/staffadmindashboard", "List of Orders"], ["/staffadmindashboard/reservations", "New Reservation"],
    ["/staffadmindashboard/messages", "No Chat Selected"], ["/ts/staffadmindashboard/floor", "Find a table"],
    ["/ts/staffadmindashboard/orders", "Ready for delivery"],
  ],
  chef: [
    ["/qr/chefadmindashboard/orders", "Kitchen"], ["/ts/chefadmindashboard/orders", "Kitchen"],
    ["/qr/chefadmindashboard/inventory", "Inventory"], ["/qr/chefadmindashboard/recipes", "Recipes"],
    ["/chefadmindashboard", "List of Orders"], ["/chefadmindashboard/messages", "No Chat Selected"],
    ["/chef", "AED 40"], ["/chef/orders", "OrderList"], ["/chef/messages", "No Chat Selected"],
  ],
  bartender: [
    ["/qr/stationadmindashboard/orders", "Bar"], ["/ts/stationadmindashboard/orders", "Bar"],
    ["/qr/stationadmindashboard/inventory", "Inventory"], ["/qr/stationadmindashboard/recipes", "Recipes"],
  ],
  cashier: [["/qr/qr-cashier", "Cashier · QR"], ["/ts/cashieradmindashboard", "Cashier · Table Service"]],
};

for (const [role, pages] of Object.entries(screens) as [Role, string[][]][]) {
  test(`${role}: every screen opens without an error`, async ({ page, request, problems }) => {
    await signIn(page, request, role);
    for (const [path, text] of pages) {
      await test.step(path, async () => {
        await page.goto(path);
        await expect(page.getByText(text).filter({ visible: true }).first(), path).toBeVisible();
        // Let the screen finish loading, so its failed requests are seen too.
        await page.waitForLoadState("networkidle", { timeout: 3_000 }).catch(() => undefined);
        expect(problems, path).toEqual([]);
      });
    }
  });
}

const homes = {
  Manager: ["manager", /\/restaurant$/], Waiter: ["staff", /\/staffadmindashboard$/], Chef: ["chef", /\/qr\/chefadmindashboard\/orders$/],
  Bartender: ["bartender", /\/qr\/stationadmindashboard\/orders$/], Cashier: ["cashier", /\/qr\/qr-cashier$/],
} as const;

for (const [label, [role, home]] of Object.entries(homes)) {
  test(`${label} signs in and lands on the right screen`, async ({ page }) => {
    await page.goto("/login");
    await page.getByRole("button", { name: label, exact: true }).click();
    await page.getByPlaceholder("name@restaurant.com").fill(emailFor(role));
    await page.getByPlaceholder("Enter password").fill(PASSWORD);
    await page.locator("button[type=submit]").click();
    await expect(page).toHaveURL(home);
  });
}

test("a chef cannot open the manager's screens", async ({ page, request }) => {
  await signIn(page, request, "chef");
  await page.goto("/restaurant/payments");
  await expect(page).not.toHaveURL(/payments/);
  await expect(page.getByText("Payment Settings")).toHaveCount(0);
});

test("signed-out people are sent to sign in, and wrong addresses are explained", async ({ page }) => {
  await page.goto("/restaurant/orders");
  await expect(page).toHaveURL(/login/);
  await page.goto("/no-such-page");
  await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible();
});
