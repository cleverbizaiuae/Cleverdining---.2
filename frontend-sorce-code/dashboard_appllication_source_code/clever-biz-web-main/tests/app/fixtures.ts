import { type APIRequestContext, type Page, expect, test as base } from "@playwright/test";

export const API_URL = "http://127.0.0.1:8000";
export const DASHBOARD_URL = "http://127.0.0.1:5175";
export const CUSTOMER_URL = "http://127.0.0.1:5176";

/** The made-up accounts from core/demo_restaurant.py. */
export const PASSWORD = "synthetic-pass-4821";
export const PASSCODE = "815902";
export type Role = "owner" | "manager" | "staff" | "chef" | "bartender" | "cashier";
export const emailFor = (role: Role) => `${role}@bistro.test`;

/** Refuse every address except the local test servers, so no test can reach the live system. */
const stayLocal = async (page: Page) => {
  await page.context().route(
    (url) => url.hostname !== "127.0.0.1",
    (route) => route.abort("blockedbyclient"),
  );
};

/** Problems a person would notice: crashed screens and failed requests to our own server. */
const watchForProblems = (page: Page, problems: string[] = []) => {
  page.on("pageerror", (error) => problems.push(`Screen error: ${error.message}`));
  page.on("response", (response) => {
    // "Gone" is how a phone learns that its visit ended, such as after the bill is paid.
    if (response.status() === 410 && response.url().endsWith("/session/heartbeat/")) return;
    if (response.url().startsWith(API_URL) && response.status() >= 400) {
      problems.push(`${response.status()} ${response.request().method()} ${response.url().replace(API_URL, "")}`);
    }
  });
  page.on("console", (message) => {
    if (message.type() === "error" && /Maximum update depth|Each child in a list|not valid|Uncaught/.test(message.text())) {
      problems.push(`Console: ${message.text().slice(0, 300)}`);
    }
  });
  return problems;
};

export const test = base.extend<{ problems: string[]; colleague: () => Promise<Page> }>({
  problems: [async ({ page }, use) => {
    await stayLocal(page);
    const problems = watchForProblems(page);
    await use(problems);
    expect(problems, "The screens showed errors").toEqual([]);
  }, { auto: true }],
  /** Another person on their own device, held to the same rules. */
  colleague: async ({ browser, problems, baseURL }, provide) => {
    const opened: Page[] = [];
    await provide(async () => {
      const page = await (await browser.newContext({ baseURL, timezoneId: "Asia/Dubai" })).newPage();
      await stayLocal(page);
      watchForProblems(page, problems);
      opened.push(page);
      return page;
    });
    for (const page of opened) await page.context().close();
  },
});

/** Sign in through the server and open the dashboard as this person. */
export const signIn = async (page: Page, request: APIRequestContext, role: Role) => {
  const response = await request.post(`${API_URL}/login/`, { data: { email: emailFor(role), password: PASSWORD } });
  expect(response.ok(), await response.text()).toBeTruthy();
  const { access, refresh, user } = await response.json();
  await page.addInitScript(([accessToken, refreshToken, person]) => {
    if (localStorage.getItem("accessToken")) return;
    localStorage.setItem("accessToken", accessToken);
    localStorage.setItem("refreshToken", refreshToken);
    localStorage.setItem("userInfo", person);
    localStorage.setItem("role", JSON.parse(person).role);
    localStorage.setItem("adminRole", JSON.parse(person).role.replace("owner", "manager"));
    localStorage.setItem("restaurantId", String(JSON.parse(person).restaurants[0].id));
  }, [access, refresh, JSON.stringify(user)]);
  return access as string;
};

export { expect };

export type Table = { id: number; name: string; link: string };
type Dish = { name: string; quantity?: number };

const ok = async (response: Awaited<ReturnType<APIRequestContext["get"]>>) => {
  expect(response.ok(), `${response.url()} answered ${response.status()}: ${await response.text()}`).toBeTruthy();
  return response.json();
};

/** Talk to the server directly, to prepare what a test needs or to check what was saved. */
export class Restaurant {
  private constructor(private request: APIRequestContext, private headers: Record<string, string>) {}

  static async open(request: APIRequestContext, role: Role = "owner") {
    const { access } = await ok(await request.post(`${API_URL}/login/`, { data: { email: emailFor(role), password: PASSWORD } }));
    return new Restaurant(request, { Authorization: `Bearer ${access}` });
  }

  get = async (path: string) => ok(await this.request.get(API_URL + path, { headers: this.headers }));
  patch = async (path: string, data: object = {}) => ok(await this.request.patch(API_URL + path, { headers: this.headers, data }));

  /** A fresh table, so tests that run side by side never share a bill. */
  async addTable(): Promise<Table> {
    const name = `T${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
    const table = await ok(await this.request.post(`${API_URL}/owners/devices/`, {
      headers: this.headers, data: { table_name: name, region: "Main" },
    }));
    return { id: table.id, name, link: `${CUSTOMER_URL}/?id=${table.id}&table=${name}&restaurant_id=1` };
  }

  /** A dish of its own, so a test can hide it without disturbing the others. */
  async addDish(name: string): Promise<{ id: number }> {
    const { category } = (await this.menu()).find((item) => item.item_name === "Truffle Pasta")!;
    return ok(await this.request.post(`${API_URL}/owners/items/`, {
      headers: this.headers,
      multipart: { item_name: name, price: "15", description: name, category: String(category), availability: "true" },
    }));
  }

  private async menu() {
    const menu = await ok(await this.request.get(`${API_URL}/api/customer/items/?restaurant_id=1&page_size=500`));
    return (menu.results ?? menu) as { id: number; item_name: string; category: number }[];
  }

  /** A guest who scanned the table and ordered on their phone. */
  async guestOrders(table: Table, dishes: Dish[], extra: object = {}) {
    const visit = await ok(await this.request.post(`${API_URL}/api/customer/qr/resolve-table/`, {
      data: { device_id: table.id, restaurant_id: 1 }, headers: { "X-Guest-Session-Token": "" },
    }));
    const guest = { "X-Guest-Session-Token": visit.session_token };
    const menu = await this.menu();
    const order = await ok(await this.request.post(`${API_URL}/api/customer/orders/`, {
      headers: guest,
      data: {
        order_items: dishes.map(({ name, quantity = 1 }) => ({
          item: menu.find((item) => item.item_name === name)!.id, quantity,
        })),
        ...extra,
      },
    }));
    return { id: order.id as number, token: visit.session_token as string };
  }

  order = (id: number) => this.get(`/owners/orders/${id}/`);
}
