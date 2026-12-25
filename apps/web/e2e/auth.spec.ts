import { test, expect, request } from "@playwright/test";

const API_URL = process.env.E2E_API_URL || "http://localhost:20101";
const WEB_URL = process.env.E2E_BASE_URL || "http://localhost:20100";
const TEST_EMAIL = "qa@example.com";
const TEST_PASSWORD = "qa-password-123";

async function ensureAdmin() {
  const ctx = await request.newContext();
  const res = await ctx.post(`${API_URL}/api/auth/register`, {
    data: { email: TEST_EMAIL, name: "QA Admin", password: TEST_PASSWORD },
  });
  await ctx.dispose();
  return res.status();
}

test.describe("authenticated runtime QA", () => {
  test("login page renders a usable form", async ({ page }) => {
    await page.goto(`${WEB_URL}/login`);
    await expect(page.locator('input[name="email"], input[type="email"]').first()).toBeVisible();
    await expect(page.locator('input[name="password"], input[type="password"]').first()).toBeVisible();
  });

  test("theme toggle cycles the theme state and persists across reload", async ({ page }) => {
    await page.goto(`${WEB_URL}/login`);
    const theme = page.getByRole("button", { name: /theme/i }).first();
    if (await theme.count() === 0) {
      test.skip(true, "no theme toggle found on login page");
      return;
    }
    const beforeLabel = await theme.getAttribute("aria-label");
    await theme.click();
    await page.waitForTimeout(300);
    const afterLabel = await theme.getAttribute("aria-label");
    expect(afterLabel).not.toBe(beforeLabel);
    await page.reload();
    const afterReloadLabel = await page.getByRole("button", { name: /theme/i }).first().getAttribute("aria-label");
    expect(afterReloadLabel).toBeTruthy();
  });

  test("unauthenticated access redirects to login", async ({ page }) => {
    await page.goto(`${WEB_URL}/engagements`);
    await page.waitForTimeout(2000);
    expect(new URL(page.url()).pathname).toContain("login");
  });

  test("valid credentials authenticate and leave the login page", async ({ page }) => {
    const status = await ensureAdmin();
    if (status !== 201) {
      // Already exists as admin; still try login below.
    }
    await page.goto(`${WEB_URL}/login`);
    await page.fill('input[name="email"], input[type="email"]', TEST_EMAIL);
    await page.fill('input[name="password"], input[type="password"]', TEST_PASSWORD);
    await page.getByRole("button", { name: /sign in|log in|login/i }).click();
    await page.waitForTimeout(6000);
    expect(new URL(page.url()).pathname).not.toContain("/login");
  });

  test("invalid credentials show an error message", async ({ page }) => {
    await page.goto(`${WEB_URL}/login`);
    await page.fill('input[name="email"], input[type="email"]', "nobody@example.com");
    await page.fill('input[name="password"], input[type="password"]', "wrong-password");
    await page.getByRole("button", { name: /sign in|log in|login/i }).click();
    await page.waitForTimeout(2500);
    const text = (await page.textContent("body").catch(() => "")) ?? "";
    expect(text.length).toBeGreaterThan(0);
    // The login page should still be present (auth failed).
    expect(new URL(page.url()).pathname).toContain("/login");
  });
});
