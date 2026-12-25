import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { resolve } from "node:path";

const EVIDENCE_DIR = process.env.E2E_EVIDENCE_DIR || resolve(process.cwd(), "artifacts/ui-evidence/FOLIO-7");
const SSO_EMAIL = process.env.E2E_SSO_EMAIL || "agent@sso.com";
const SSO_PASSWORD = process.env.E2E_SSO_PASSWORD || "123";

const STAMP = Date.now();
const PARENT_TITLE = `FOLIO-7 需求父页面 ${STAMP}`;
const CHILD_TITLE = `FOLIO-7 子页面 ${STAMP}`;

test.beforeAll(() => {
  mkdirSync(EVIDENCE_DIR, { recursive: true });
});

test("FOLIO-7 页面层级树与面包屑：新建子页面 / 树形导航 / 展开收起 / 面包屑跳转", async ({ page }) => {
  const badResponses: string[] = [];
  page.on("response", (response) => {
    if (response.status() >= 400) badResponses.push(`${response.status()} ${response.url()}`);
  });
  page.on("dialog", (dialog) => dialog.accept());

  await page.goto("/");
  await Promise.race([
    page.waitForURL(/117\.62\.207\.234:8083\/login/, { timeout: 15000 }).catch(() => undefined),
    page.getByTestId("new-doc-btn").waitFor({ state: "visible", timeout: 15000 }).catch(() => undefined)
  ]);
  if (/117\.62\.207\.234:8083\/login/.test(page.url())) {
    await page.getByPlaceholder("name@example.com").fill(SSO_EMAIL);
    await page.getByPlaceholder("输入密码").fill(SSO_PASSWORD);
    await page.getByRole("button", { name: /登录|进入/ }).first().click();
    await page.waitForURL(/117\.62\.207\.234:8085\/(?!api\/)/, { timeout: 20000 });
  }
  await expect(page.getByTestId("new-doc-btn")).toBeVisible({ timeout: 20000 });

  // 1. 新建父页面并保存内容
  const beforeParentUrl = page.url();
  await page.getByTestId("new-doc-btn").click();
  await page.waitForURL((url) => url.toString() !== beforeParentUrl, { timeout: 15000 });
  await expect(page.getByTestId("doc-title")).toHaveValue("未命名文档");
  const parentId = Number(page.url().split("/doc/")[1]);
  expect(Number.isFinite(parentId)).toBeTruthy();
  await page.getByTestId("doc-title").fill(PARENT_TITLE);
  await page.getByTestId("doc-content").fill("# 需求父页面\n\n用于组织下属子页面的需求总览。\n");
  await page.getByTestId("save-btn").click();
  await expect(page.getByTestId("dirty-badge")).toHaveCount(0);

  // 2. 在父页面悬停「+」新建子页面
  const parentRow = page.getByTestId(`doc-item-${parentId}`);
  await parentRow.hover();
  await page.getByTestId(`tree-add-${parentId}`).click();
  await page.waitForURL((url) => !url.toString().endsWith(`/doc/${parentId}`), { timeout: 15000 });
  const childId = Number(page.url().split("/doc/")[1]);
  expect(childId).not.toBe(parentId);
  await page.getByTestId("doc-title").fill(CHILD_TITLE);
  await page.getByTestId("doc-content").fill("# 子页面正文\n\n这里是挂在父页面下的需求明细。\n");
  await page.getByTestId("save-btn").click();
  await expect(page.getByTestId("dirty-badge")).toHaveCount(0);

  // 3. 侧栏树形结构：子节点嵌套在父节点容器内，且缩进层级更深
  const childRow = page.getByTestId(`doc-item-${childId}`);
  await expect(childRow).toBeVisible();
  await expect(page.locator(`[data-node-id="${parentId}"] [data-node-id="${childId}"]`)).toHaveCount(1);
  const parentPadding = await parentRow.evaluate((el) => Number.parseFloat(getComputedStyle(el).paddingLeft));
  const childPadding = await childRow.evaluate((el) => Number.parseFloat(getComputedStyle(el).paddingLeft));
  expect(childPadding).toBeGreaterThan(parentPadding);
  await expect(page.getByTestId(`tree-toggle-${parentId}`)).toBeVisible();
  await expect(page.locator(`[data-node-id="${parentId}"]`).getByText("1", { exact: true }).first()).toBeVisible();

  // 4. 面包屑：子页面头部显示 父页面 / 当前子页面
  const breadcrumb = page.getByTestId("doc-breadcrumb");
  await expect(breadcrumb).toBeVisible();
  await expect(breadcrumb.getByTestId(`crumb-${parentId}`)).toHaveText(PARENT_TITLE);
  await expect(breadcrumb).toContainText(CHILD_TITLE);
  await page.screenshot({ path: resolve(EVIDENCE_DIR, "01-tree-and-breadcrumb.png"), fullPage: false });

  // 5. 折叠 / 展开子树
  await page.getByTestId(`tree-toggle-${parentId}`).click();
  await expect(page.getByTestId(`doc-item-${childId}`)).toHaveCount(0);
  await page.screenshot({ path: resolve(EVIDENCE_DIR, "02-tree-collapsed.png"), fullPage: false });
  await page.getByTestId(`tree-toggle-${parentId}`).click();
  await expect(page.getByTestId(`doc-item-${childId}`)).toBeVisible();

  // 6. 点击面包屑父级回到父页面：面包屑隐藏（根页面无祖先链），侧栏高亮父页面
  await breadcrumb.getByTestId(`crumb-${parentId}`).click();
  await expect(page).toHaveURL(new RegExp(`/doc/${parentId}$`));
  await expect(page.getByTestId("doc-title")).toHaveValue(PARENT_TITLE);
  await expect(page.getByTestId("doc-breadcrumb")).toHaveCount(0);
  await expect(parentRow).toHaveClass(/active/);
  await page.screenshot({ path: resolve(EVIDENCE_DIR, "03-parent-active.png"), fullPage: false });

  // 7. 刷新后树结构仍保持（SQL Server 持久化）
  await page.reload();
  await expect(page.locator(`[data-node-id="${parentId}"] [data-node-id="${childId}"]`)).toHaveCount(1);
  await expect(page.getByTestId(`doc-item-${childId}`)).toBeVisible();

  // 8. 清理：先删子页面再删父页面
  await page.getByTestId(`doc-item-${childId}`).click();
  await expect(page).toHaveURL(new RegExp(`/doc/${childId}$`));
  await page.getByTestId("delete-doc-btn").click();
  await expect(page.getByTestId(`doc-item-${childId}`)).toHaveCount(0);
  await page.getByTestId(`doc-item-${parentId}`).click();
  await expect(page).toHaveURL(new RegExp(`/doc/${parentId}$`));
  await page.getByTestId("delete-doc-btn").click();
  await expect(page.getByTestId(`doc-item-${parentId}`)).toHaveCount(0);

  expect(badResponses).toEqual([]);
});
