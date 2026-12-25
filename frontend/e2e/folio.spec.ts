import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { resolve } from "node:path";

const EVIDENCE_DIR = process.env.E2E_EVIDENCE_DIR || resolve(process.cwd(), "artifacts/ui-evidence/FOLIO-1");
const SSO_EMAIL = process.env.E2E_SSO_EMAIL || "agent@sso.com";
const SSO_PASSWORD = process.env.E2E_SSO_PASSWORD || "123";

const TITLE = `产品设计文档 · ${Date.now()}`;

const INITIAL_CONTENT = [
  "# 产品设计文档",
  "",
  "> 本文档用于演示 Folio 的 Markdown 编辑、自动目录、版本历史、全文搜索与附件管理能力。",
  "",
  "## 背景与目标",
  "",
  "团队希望把分散在聊天记录与本地文件中的知识统一沉淀下来，形成可检索、可追溯的文档库。",
  "Folio 以「写作—整理—回看—检索」为主线，提供轻量而完整的个人文档管理体验。",
  "",
  "## 核心功能",
  "",
  "| 模块 | 说明 |",
  "| --- | --- |",
  "| Markdown 编辑 | 左侧编写，右侧实时预览 |",
  "| 自动目录 | 根据标题层级生成大纲并可点击跳转 |",
  "| 版本历史 | 每次保存生成快照，可随时恢复 |",
  "| 全文搜索 | 同时检索标题与正文 |",
  "| 附件管理 | 上传文件并一键插入正文 |",
  "",
  "### Markdown 编辑",
  "",
  "支持标题、列表、表格、引用、代码块与图片。下面是一段示例代码：",
  "",
  "```python",
  "def greet(name: str) -> str:",
  "    return f\"Hello, {name}!\"",
  "```",
  "",
  "### 目录与版本",
  "",
  "目录会随着标题变化实时更新。每次点击「保存」都会生成新的版本快照，",
  "在版本面板里可以选择任意历史版本预览并恢复。",
  "",
  "## 结论",
  "",
  "Folio 的第一版聚焦核心写作与整理流程，后续将在此基础上继续演进。",
  ""
].join("\n");

test.beforeAll(() => {
  mkdirSync(EVIDENCE_DIR, { recursive: true });
});

test("FOLIO 核心流程：新建 / 编辑 / 目录 / 搜索 / 版本 / 附件", async ({ page, context }) => {
  const badResponses: string[] = [];
  page.on("response", (response) => {
    if (response.status() >= 400) badResponses.push(`${response.status()} ${response.url()}`);
  });
  page.on("dialog", (dialog) => dialog.accept());

  // FOLIO-4：未登录会先跳转统一身份认证（SSO），登录后自动回到文档首页。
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
  await expect(page.getByText("Folio").first()).toBeVisible();
  await expect(page.getByTestId("new-doc-btn")).toBeVisible({ timeout: 20000 });

  // 全新环境先截一张欢迎页
  if (await page.getByTestId("welcome").isVisible().catch(() => false)) {
    await page.screenshot({ path: resolve(EVIDENCE_DIR, "01-welcome.png"), fullPage: false });
  }

  const beforeCreateUrl = page.url();
  await page.getByTestId("new-doc-btn").click();
  const titleInput = page.getByTestId("doc-title");
  // 新建完成后地址栏会切到新文档的 /doc/{id}，避免在旧文档上抢先输入
  await page.waitForURL((url) => url.toString() !== beforeCreateUrl, { timeout: 15000 });
  await expect(titleInput).toHaveValue("未命名文档");
  await expect(page).toHaveURL(/\/doc\/\d+$/);
  await titleInput.fill(TITLE);
  await page.getByTestId("doc-content").fill(INITIAL_CONTENT);

  // 目录：6 个标题，层级缩进
  const tocItems = page.locator(".toc-item");
  await expect(tocItems).toHaveCount(6);
  await expect(tocItems.nth(0)).toHaveText("产品设计文档");
  await expect(tocItems.nth(1)).toHaveText("背景与目标");
  await expect(tocItems.nth(3)).toHaveText("Markdown 编辑");
  await expect(tocItems.nth(4)).toHaveText("目录与版本");
  await expect(tocItems.nth(5)).toHaveText("结论");

  // 预览渲染
  const preview = page.getByTestId("doc-preview");
  await expect(preview.locator("h1")).toHaveText("产品设计文档");
  await expect(preview.locator("table")).toBeVisible();
  await expect(preview.locator("pre code")).toContainText("def greet");

  // 目录点击跳转并高亮
  await tocItems.nth(4).click();
  await expect(tocItems.nth(4)).toHaveClass(/active/);
  await expect(preview.locator("#heading-4")).toBeInViewport();

  await page.screenshot({ path: resolve(EVIDENCE_DIR, "02-editor-toc.png"), fullPage: false });

  // 编辑 / 预览模式切换
  await page.getByTestId("mode-edit").click();
  await expect(page.getByTestId("doc-content")).toBeVisible();
  await expect(page.getByTestId("doc-preview")).toHaveCount(0);
  await page.getByTestId("mode-preview").click();
  await expect(page.getByTestId("doc-content")).toHaveCount(0);
  await expect(page.getByTestId("doc-preview")).toBeVisible();
  await page.getByTestId("mode-split").click();
  await expect(page.getByTestId("doc-content")).toBeVisible();
  await expect(page.getByTestId("doc-preview")).toBeVisible();

  // 首次保存：v2（v1 为创建时的初始快照）
  await expect(page.getByTestId("dirty-badge")).toBeVisible();
  await page.getByTestId("save-btn").click();
  await expect(page.getByTestId("dirty-badge")).toHaveCount(0);
  await expect(page.getByTestId("doc-version-count")).toContainText("共 2 个版本");

  // 再次编辑并保存：v3
  const contentBox = page.getByTestId("doc-content");
  await contentBox.fill(`${INITIAL_CONTENT}\n## 后续计划\n\n- 支持多人协作\n- 支持导出 PDF\n`);
  await page.getByTestId("save-btn").click();
  await expect(page.getByTestId("doc-version-count")).toContainText("共 3 个版本");
  await expect(page.getByTestId("toast").last()).toContainText("v3");

  // 版本历史：查看 v2、对比内容、恢复
  await page.getByTestId("open-versions").click();
  const drawer = page.getByTestId("version-drawer");
  await expect(drawer).toBeVisible();
  await expect(page.getByTestId("version-item")).toHaveCount(3);
  await page.screenshot({ path: resolve(EVIDENCE_DIR, "03-versions.png"), fullPage: false });

  const v1Item = page.getByTestId("version-item").nth(1);
  await expect(v1Item).toContainText("v2");
  await v1Item.click();
  await expect(page.getByTestId("version-content")).toContainText("产品设计文档");
  await expect(page.getByTestId("version-content")).not.toContainText("后续计划");

  await page.getByTestId("restore-btn").click();
  await expect(drawer).toHaveCount(0);
  await expect(page.getByTestId("doc-version-count")).toContainText("共 4 个版本");
  await expect(contentBox).not.toHaveValue(/后续计划/);
  await expect(contentBox).toHaveValue(/产品设计文档/);

  // 附件：上传 Markdown 与 PNG，插入图片引用并保存
  await page.getByTestId("open-attachments").click();
  await expect(page.getByTestId("attachment-drawer")).toBeVisible();
  const pngBase64 =
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==";
  await page.getByTestId("attachment-input").setInputFiles([
    {
      name: "folio-readme.md",
      mimeType: "text/markdown",
      buffer: Buffer.from("# 附件说明\n\n这是通过附件上传的说明文档。\n", "utf-8")
    },
    {
      name: "folio-cover.png",
      mimeType: "image/png",
      buffer: Buffer.from(pngBase64, "base64")
    }
  ]);
  await expect(page.getByTestId("attachment-item")).toHaveCount(2);
  await expect(page.getByTestId("attachment-drawer")).toContainText("folio-readme.md");
  await expect(page.getByTestId("attachment-drawer")).toContainText("folio-cover.png");
  await page.screenshot({ path: resolve(EVIDENCE_DIR, "04-attachments.png"), fullPage: false });

  // 插入第一项（最新上传的 PNG）
  await page.getByTestId("insert-attachment").first().click();
  await expect(page.getByTestId("attachment-drawer")).toHaveCount(0);
  await expect(contentBox).toHaveValue(/!\[folio-cover\.png\]\(\/api\/attachments\//);
  await page.getByTestId("save-btn").click();
  await expect(page.getByTestId("doc-version-count")).toContainText("共 5 个版本");
  await expect(preview.locator("img")).toBeVisible();

  // 附件下载与删除
  await page.getByTestId("open-attachments").click();
  await expect(page.getByTestId("attachment-item")).toHaveCount(2);
  const downloadHref = await page.getByTestId("download-attachment").first().getAttribute("href");
  expect(downloadHref).toMatch(/^\/api\/attachments\/\d+\/download$/);
  const resp = await page.request.get(downloadHref!);
  expect(resp.status()).toBe(200);
  // 删除最后一项（Markdown 附件）
  await page.getByTestId("delete-attachment").last().click();
  await expect(page.getByTestId("attachment-item")).toHaveCount(1);
  await page.getByTestId("close-attachments").click();
  await expect(page.getByTestId("attachment-drawer")).toHaveCount(0);

  // 全文搜索：标题命中优先 + 高亮
  const search = page.getByTestId("search-input");
  await search.fill("产品设计");
  await expect(page.getByTestId("search-result").first()).toBeVisible();
  await expect(page.getByTestId("search-result").first()).toContainText(TITLE);
  await page.screenshot({ path: resolve(EVIDENCE_DIR, "05-search.png"), fullPage: false });

  // 正文命中
  await search.fill("核心功能");
  await expect(page.getByTestId("search-result").first()).toContainText("核心功能");
  await expect(page.getByTestId("search-result").first().locator("mark")).toContainText("核心功能");

  // 点击搜索结果打开文档
  await page.getByTestId("search-result").first().click();
  await expect(search).toHaveValue("");
  await expect(titleInput).toHaveValue(TITLE);

  // 刷新后数据仍在（SQL Server 持久化）
  await page.reload();
  await expect(page.getByTestId("doc-title")).toHaveValue(TITLE);
  await expect(page.getByTestId("doc-version-count")).toContainText("共 5 个版本");
  // FOLIO-8：刷新重进后默认是查看态，不出现编辑输入框
  await expect(page.getByTestId("doc-content")).toHaveCount(0);
  await expect(page.getByTestId("doc-preview")).toBeVisible();
  await page.getByTestId("mode-split").click();

  // FOLIO-3：每篇文档对应独立可分享链接 /doc/{id}
  const docUrl = page.url();
  expect(docUrl).toMatch(/\/doc\/\d+$/);
  const docId = Number(docUrl.split("/doc/")[1]);
  await page.getByTestId("copy-link-btn").click();
  await expect(page.getByTestId("toast").last()).toContainText("文档链接已复制");
  await expect(page.getByTestId("toast").last()).toContainText(docUrl);
  await page.screenshot({ path: resolve(EVIDENCE_DIR, "06-share-link.png"), fullPage: false });

  // 新标签页直接打开分享链接：定位到同一文档
  const shared = await context.newPage();
  await shared.goto(docUrl);
  await expect(shared.getByTestId("doc-title")).toHaveValue(TITLE);
  await expect(shared.getByTestId("doc-version-count")).toContainText("共 5 个版本");
  // FOLIO-8：直接打开分享链接同样默认查看态，需手动切到编辑
  await expect(shared.getByTestId("doc-content")).toHaveCount(0);
  await expect(shared.getByTestId("doc-preview")).toBeVisible();
  await shared.getByTestId("mode-split").click();
  await expect(shared.getByTestId("doc-content")).toHaveValue(/产品设计文档/);
  await shared.getByTestId("doc-content").fill(`${INITIAL_CONTENT}\n## 分享链接\n\n从 /doc/${docId} 直接打开。\n`);
  await shared.getByTestId("save-btn").click();
  await expect(shared.getByTestId("doc-version-count")).toContainText("共 6 个版本");
  await shared.close();

  // 原页面刷新后仍在同一文档链接下，并读取到新版本
  await page.reload();
  await expect(page).toHaveURL(new RegExp(`/doc/${docId}$`));
  await expect(page.getByTestId("doc-title")).toHaveValue(TITLE);
  await expect(page.getByTestId("doc-version-count")).toContainText("共 6 个版本");

  // 清理测试文档
  await page.getByTestId("delete-doc-btn").click();
  await expect(page.getByTestId("doc-item").filter({ hasText: TITLE })).toHaveCount(0);
  await expect(page.getByTestId("toast").last()).toContainText("已删除文档");

  expect(badResponses).toEqual([]);
});
