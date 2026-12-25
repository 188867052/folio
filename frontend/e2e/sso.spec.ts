import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { resolve } from "node:path";

const EVIDENCE_DIR = process.env.E2E_EVIDENCE_DIR || resolve(process.cwd(), "artifacts/ui-evidence/FOLIO-4");
const SSO_EMAIL = process.env.E2E_SSO_EMAIL || "admin@sso.com";
const SSO_PASSWORD = process.env.E2E_SSO_PASSWORD || "123";

test.beforeAll(() => {
  mkdirSync(EVIDENCE_DIR, { recursive: true });
});

test("FOLIO-4 仅 SSO 登录：未登录跳转统一身份认证、登录后进入文档、退出后全局登出", async ({ page, request }) => {
  // 1. 未登录访问受保护接口返回 401（服务端强制鉴权）
  const anonymous = await request.get("/api/documents");
  expect(anonymous.status()).toBe(401);

  // 2. 未登录访问站点自动跳转 SSO 登录页，且带上 folio 客户端与回调地址
  await page.goto("/");
  await expect(page).toHaveURL(/117\.62\.207\.234:8083\/login\?.*clientId=folio/);
  await expect(page).toHaveURL(/redirectUri=http%3A%2F%2F117\.62\.207\.234%3A8085%2Fapi%2Fauth%2Fsso%2Fcallback/);
  await expect(page.locator('input[type="password"]')).toBeVisible();
  await page.screenshot({ path: resolve(EVIDENCE_DIR, "01-sso-login.png"), fullPage: true });

  // 3. 在统一身份认证登录后自动回跳 Folio，侧栏显示当前登录用户
  await page.getByPlaceholder("name@example.com").fill(SSO_EMAIL);
  await page.getByPlaceholder("输入密码").fill(SSO_PASSWORD);
  await page.getByRole("button", { name: /登录|进入/ }).first().click();
  await expect(page).toHaveURL(/117\.62\.207\.234:8085\//, { timeout: 20000 });
  await expect(page.getByTestId("sidebar-user")).toBeVisible();
  await expect(page.getByTestId("user-email")).toHaveText(SSO_EMAIL);
  await expect(page.getByTestId("user-display-name")).toHaveText("Admin");
  await expect(page.getByTestId("new-doc-btn")).toBeVisible();
  const cookies = await page.context().cookies();
  expect(cookies.some((item) => item.name === "folio_token")).toBeTruthy();
  await page.screenshot({ path: resolve(EVIDENCE_DIR, "02-logged-in.png"), fullPage: false });

  // 4. 已登录会话可正常读取受保护接口与直接打开文档链接
  const authed = await page.request.get("/api/documents");
  expect(authed.status()).toBe(200);
  const deepLink = await page.request.get("/api/stats");
  expect(deepLink.status()).toBe(200);

  // 5. 退出登录：清除本站 Cookie 并跳转 SSO 全局登出
  await page.getByTestId("logout-btn").click();
  await expect(page).toHaveURL(/117\.62\.207\.234:8083\/login/, { timeout: 20000 });
  expect((await page.context().cookies()).some((item) => item.name === "folio_token")).toBeFalsy();
  await page.screenshot({ path: resolve(EVIDENCE_DIR, "03-after-logout.png"), fullPage: true });

  // 6. 退出后再次访问站点仍需 SSO 登录
  await page.goto("/");
  await expect(page).toHaveURL(/117\.62\.207\.234:8083\/login\?.*clientId=folio/);
});
