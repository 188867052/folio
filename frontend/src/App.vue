<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { api } from "./api";
import type { Attachment, AuthUser, DocumentDetail, DocumentSummary, EditorMode, Stats } from "./types";
import { formatBytes } from "./utils/format";
import AppSidebar from "./components/AppSidebar.vue";
import AttachmentDrawer from "./components/AttachmentDrawer.vue";
import DocumentEditor from "./components/DocumentEditor.vue";
import VersionDrawer from "./components/VersionDrawer.vue";

interface ToastItem {
  id: number;
  text: string;
  kind: "info" | "error";
}

const documents = ref<DocumentSummary[]>([]);
const stats = ref<Stats>({ documents: 0, versions: 0, attachments: 0, storageBytes: 0 });
const loadingDocs = ref(true);
const activeDoc = ref<DocumentDetail | null>(null);
const draftTitle = ref("");
const draftContent = ref("");
// FOLIO-8：进入页面默认查看态（预览），而不是编辑/分屏。
const mode = ref<EditorMode>("preview");
const saving = ref(false);
const creating = ref(false);
const versionOpen = ref(false);
const attachmentOpen = ref(false);
const editorRef = ref<InstanceType<typeof DocumentEditor> | null>(null);
const toasts = ref<ToastItem[]>([]);
let toastSeq = 0;

// FOLIO-4：统一身份认证（SSO）会话状态。
const authChecking = ref(true);
const authUser = ref<AuthUser | null>(null);
const ssoLoginUrl = ref("");
const ssoLogoutUrl = ref("");
let signingOut = false;

function ssoLoginTarget(loginUrl: string, nextPath: string): string {
  try {
    const url = new URL(loginUrl, window.location.origin);
    const next = nextPath.startsWith("/") && !nextPath.startsWith("//") ? nextPath : "/";
    url.searchParams.set("state", Math.random().toString(36).slice(2));
    url.searchParams.set("next", next);
    return url.toString();
  } catch {
    return loginUrl;
  }
}

async function ensureAuth(): Promise<boolean> {
  const session = await api.session();
  ssoLoginUrl.value = session.loginUrl || "";
  ssoLogoutUrl.value = session.logoutUrl || "";
  if (session.enabled && !session.authenticated) {
    if (ssoLoginUrl.value) {
      window.location.assign(ssoLoginTarget(ssoLoginUrl.value, window.location.pathname + window.location.search));
    }
    return false;
  }
  if (session.authenticated && session.email) {
    authUser.value = { email: session.email, displayName: session.displayName || session.email };
  }
  return true;
}

async function signOut() {
  if (signingOut) return;
  signingOut = true;
  const from = window.location.pathname + window.location.search;
  try {
    await api.logout();
  } catch {
    /* 本地 Cookie 清除失败也继续走 SSO 全局登出 */
  }
  authUser.value = null;
  const returnUrl = ssoLoginTarget(ssoLoginUrl.value || "/", from);
  if (ssoLogoutUrl.value) {
    window.location.assign(`${ssoLogoutUrl.value}?returnUrl=${encodeURIComponent(returnUrl)}`);
  } else {
    window.location.assign(returnUrl);
  }
}

function onUnauthorized() {
  if (signingOut) return;
  if (ssoLoginUrl.value) {
    window.location.assign(ssoLoginTarget(ssoLoginUrl.value, window.location.pathname + window.location.search));
  } else {
    window.location.reload();
  }
}

const dirty = computed(
  () =>
    activeDoc.value !== null &&
    (draftTitle.value !== activeDoc.value.title || draftContent.value !== activeDoc.value.content)
);

const activeId = computed(() => activeDoc.value?.id ?? null);

/** FOLIO-3：每篇文档对应独立可分享链接 /doc/{id}。 */
function docIdFromLocation(): number | null {
  const match = /^\/doc\/(\d+)\/?$/.exec(window.location.pathname);
  if (!match) return null;
  const id = Number(match[1]);
  return Number.isInteger(id) && id > 0 ? id : null;
}

function syncDocUrl(id: number | null, replace = false) {
  const target = id ? `/doc/${id}` : "/";
  if (window.location.pathname === target) return;
  const state = { docId: id };
  if (replace) window.history.replaceState(state, "", target);
  else window.history.pushState(state, "", target);
}

async function copyShareLink() {
  const doc = activeDoc.value;
  if (!doc) return;
  const url = `${window.location.origin}/doc/${doc.id}`;
  let copied = false;
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(url);
      copied = true;
    }
  } catch {
    copied = false;
  }
  if (!copied) {
    try {
      const helper = document.createElement("textarea");
      helper.value = url;
      helper.setAttribute("readonly", "true");
      helper.style.position = "fixed";
      helper.style.top = "-1000px";
      helper.style.opacity = "0";
      document.body.appendChild(helper);
      helper.select();
      copied = document.execCommand("copy");
      document.body.removeChild(helper);
    } catch {
      copied = false;
    }
  }
  if (copied) toast(`文档链接已复制：${url}`);
  else toast(`复制失败，请手动复制地址栏链接：${url}`, "error");
}

function toast(text: string, kind: "info" | "error" = "info") {
  const id = (toastSeq += 1);
  toasts.value.push({ id, text, kind });
  window.setTimeout(() => {
    toasts.value = toasts.value.filter((item) => item.id !== id);
  }, 3200);
}

async function refreshLists() {
  const [docs, st] = await Promise.all([api.listDocuments(), api.stats()]);
  documents.value = docs;
  stats.value = st;
}

async function save(options: { silent?: boolean } = {}): Promise<boolean> {
  const doc = activeDoc.value;
  if (!doc) return false;
  if (!dirty.value) {
    if (!options.silent) toast("当前没有需要保存的修改");
    return true;
  }
  const title = draftTitle.value.trim() || "未命名文档";
  saving.value = true;
  try {
    const before = doc.versionCount;
    const updated = await api.updateDocument(doc.id, { title, content: draftContent.value });
    activeDoc.value = updated;
    draftTitle.value = updated.title;
    draftContent.value = updated.content;
    void refreshLists().catch(() => undefined);
    if (!options.silent) {
      toast(updated.versionCount > before ? `已保存，生成版本 v${updated.versionCount}` : "已保存");
    }
    return true;
  } catch (err) {
    toast(err instanceof Error ? err.message : "保存失败", "error");
    return false;
  } finally {
    saving.value = false;
  }
}

async function openDoc(
  id: number,
  options: { skipSave?: boolean; replaceUrl?: boolean; updateUrl?: boolean } = {}
): Promise<boolean> {
  if (activeDoc.value?.id === id) {
    if (options.updateUrl !== false) syncDocUrl(id, options.replaceUrl === true);
    return true;
  }
  if (dirty.value && !options.skipSave) {
    const ok = await save({ silent: true });
    if (!ok) return false;
  }
  try {
    const detail = await api.getDocument(id);
    activeDoc.value = detail;
    draftTitle.value = detail.title;
    draftContent.value = detail.content;
    // FOLIO-8：打开已有文档默认进入查看态，用户可手动切到编辑/分屏。
    mode.value = "preview";
    if (options.updateUrl !== false) syncDocUrl(id, options.replaceUrl === true);
    return true;
  } catch (err) {
    toast(err instanceof Error ? err.message : "打开文档失败", "error");
    void refreshLists().catch(() => undefined);
    return false;
  }
}

async function createDoc(parentId: number | null = null) {
  if (creating.value) return;
  if (dirty.value) {
    const ok = await save({ silent: true });
    if (!ok) return;
  }
  creating.value = true;
  try {
    const detail = await api.createDocument("未命名文档", "", parentId);
    activeDoc.value = detail;
    draftTitle.value = detail.title;
    draftContent.value = detail.content;
    mode.value = "split";
    syncDocUrl(detail.id);
    await refreshLists();
    editorRef.value?.focusTitle();
    toast(parentId ? "已新建子页面，输入标题开始写作" : "已新建文档，输入标题开始写作");
  } catch (err) {
    toast(err instanceof Error ? err.message : "新建文档失败", "error");
  } finally {
    creating.value = false;
  }
}

async function removeDoc() {
  const doc = activeDoc.value;
  if (!doc) return;
  if (!window.confirm(`确定删除「${doc.title}」吗？\n删除后该文档的所有版本与附件都会被一并移除，且无法恢复。`)) return;
  try {
    await api.deleteDocument(doc.id);
    activeDoc.value = null;
    draftTitle.value = "";
    draftContent.value = "";
    toast(`已删除文档「${doc.title}」`);
    await refreshLists();
    if (documents.value.length > 0) {
      await openDoc(documents.value[0].id, { skipSave: true, replaceUrl: true });
    } else {
      syncDocUrl(null, true);
    }
  } catch (err) {
    toast(err instanceof Error ? err.message : "删除文档失败", "error");
  }
}

function onRestored(detail: DocumentDetail, versionNo: number) {
  activeDoc.value = detail;
  draftTitle.value = detail.title;
  draftContent.value = detail.content;
  versionOpen.value = false;
  void refreshLists().catch(() => undefined);
  toast(`已恢复到 v${versionNo} 的内容，当前为 v${detail.versionCount}`);
}

function onAttachmentChanged() {
  void refreshLists().catch(() => undefined);
}

function insertAttachment(att: Attachment) {
  const isImage = att.contentType.startsWith("image/");
  const safeName = att.fileName.replace(/[[\]]/g, "\\$&");
  const markdown = isImage
    ? `![${safeName}](${att.url}?inline=1)`
    : `[${safeName}](${att.url})`;
  const base = draftContent.value.replace(/\s+$/, "");
  draftContent.value = base ? `${base}\n\n${markdown}\n` : `${markdown}\n`;
  mode.value = "split";
  attachmentOpen.value = false;
  toast("已插入附件引用，保存后写入文档");
}

function onKeydown(event: KeyboardEvent) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
    event.preventDefault();
    if (activeDoc.value) void save();
  }
  if (event.key === "Escape") {
    versionOpen.value = false;
    attachmentOpen.value = false;
  }
}

async function onPopState() {
  const wanted = docIdFromLocation();
  if (wanted !== null) {
    if (wanted !== activeDoc.value?.id) await openDoc(wanted, { updateUrl: false });
    return;
  }
  if (documents.value.length > 0) {
    if (documents.value[0].id !== activeDoc.value?.id) {
      await openDoc(documents.value[0].id, { skipSave: true, replaceUrl: true });
    } else {
      syncDocUrl(documents.value[0].id, true);
    }
  } else if (activeDoc.value) {
    activeDoc.value = null;
    syncDocUrl(null, true);
  }
}

onMounted(async () => {
  window.addEventListener("keydown", onKeydown);
  window.addEventListener("popstate", onPopState);
  window.addEventListener("folio:unauthorized", onUnauthorized);
  try {
    const allowed = await ensureAuth();
    if (!allowed) return;
    await refreshLists();
    const wanted = docIdFromLocation();
    if (wanted !== null) {
      const opened = await openDoc(wanted, { skipSave: true, replaceUrl: true });
      if (!opened) {
        if (documents.value.length > 0) {
          toast(`未找到链接中的文档 #${wanted}，已打开最近的文档`, "error");
          await openDoc(documents.value[0].id, { skipSave: true, replaceUrl: true });
        } else {
          syncDocUrl(null, true);
        }
      }
    } else if (documents.value.length > 0) {
      await openDoc(documents.value[0].id, { skipSave: true, replaceUrl: true });
    }
    // 首屏数据与默认文档加载完成后再放行交互，避免自动打开与用户新建/切换竞态。
    authChecking.value = false;
  } catch (err) {
    authChecking.value = false;
    toast(err instanceof Error ? err.message : "加载数据失败", "error");
  } finally {
    loadingDocs.value = false;
  }
});

onBeforeUnmount(() => {
  window.removeEventListener("keydown", onKeydown);
  window.removeEventListener("popstate", onPopState);
  window.removeEventListener("folio:unauthorized", onUnauthorized);
});

const featureCards = [
  {
    title: "Markdown 编辑",
    desc: "实时分屏预览，支持标题、列表、表格、引用、代码块与图片。"
  },
  {
    title: "自动目录",
    desc: "根据标题层级动态生成大纲，点击即可定位到对应章节。"
  },
  {
    title: "版本历史",
    desc: "每次保存自动留存快照，可对比内容并一键恢复任意版本。"
  },
  {
    title: "全文搜索",
    desc: "同时检索标题与正文，命中标题的文档优先展示并高亮片段。"
  },
  {
    title: "附件管理",
    desc: "上传图片与文档到当前文档，一键插入正文或下载分享。"
  },
  {
    title: "SQL Server 存储",
    desc: "SQL Server 数据库统一保存文档、版本与附件索引，附件原文件持久化到服务端。"
  }
];
</script>

<template>
  <div v-if="authChecking" class="auth-gate" data-testid="auth-gate">
    <p class="auth-gate-text" data-testid="auth-gate-text">正在验证登录状态，即将跳转统一身份认证…</p>
  </div>
  <div v-else class="app-shell">
    <AppSidebar
      :documents="documents"
      :active-id="activeId"
      :stats="stats"
      :loading="loadingDocs"
      :user="authUser"
      @select="openDoc"
      @create="createDoc()"
      @create-child="createDoc"
      @logout="signOut"
    />

    <main class="workspace">
      <DocumentEditor
        v-if="activeDoc"
        ref="editorRef"
        v-model:title="draftTitle"
        v-model:content="draftContent"
        v-model:mode="mode"
        :doc="activeDoc"
        :dirty="dirty"
        :saving="saving"
        @save="save()"
        @open-versions="versionOpen = true"
        @open-attachments="attachmentOpen = true"
        @copy-link="copyShareLink"
        @delete="removeDoc"
        @open-doc="openDoc"
      />

      <section v-else class="welcome" data-testid="welcome">
        <div class="welcome-hero">
          <span class="welcome-eyebrow">FOLIO · 个人文档与知识管理平台</span>
          <h1>把零散的想法，<br />沉淀成可检索的知识。</h1>
          <p>
            Markdown 写作、自动目录、版本历史、全文搜索与附件管理，全部收在一个安静的工作台里。
          </p>
          <button class="welcome-cta" data-testid="welcome-new-btn" :disabled="creating" @click="createDoc()">
            <svg viewBox="0 0 20 20" width="17" height="17" aria-hidden="true">
              <path d="M10 4v12M4 10h12" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
            </svg>
            新建第一篇文档
          </button>
        </div>

        <div class="welcome-stats">
          <div class="welcome-stat">
            <span class="welcome-stat-value" data-testid="welcome-docs">{{ stats.documents }}</span>
            <span class="welcome-stat-label">文档</span>
          </div>
          <div class="welcome-stat">
            <span class="welcome-stat-value">{{ stats.versions }}</span>
            <span class="welcome-stat-label">历史版本</span>
          </div>
          <div class="welcome-stat">
            <span class="welcome-stat-value">{{ stats.attachments }}</span>
            <span class="welcome-stat-label">附件</span>
          </div>
          <div class="welcome-stat">
            <span class="welcome-stat-value">{{ formatBytes(stats.storageBytes) }}</span>
            <span class="welcome-stat-label">附件占用</span>
          </div>
        </div>

        <div class="feature-grid">
          <article v-for="(item, idx) in featureCards" :key="item.title" class="feature-card">
            <span class="feature-index">0{{ idx + 1 }}</span>
            <h3>{{ item.title }}</h3>
            <p>{{ item.desc }}</p>
          </article>
        </div>
      </section>
    </main>

    <VersionDrawer
      :open="versionOpen"
      :document-id="activeId"
      @close="versionOpen = false"
      @restored="onRestored"
      @toast="toast"
    />
    <AttachmentDrawer
      :open="attachmentOpen"
      :document-id="activeId"
      @close="attachmentOpen = false"
      @insert="insertAttachment"
      @changed="onAttachmentChanged"
      @toast="toast"
    />

    <div class="toast-host">
      <TransitionGroup name="toast">
        <div v-for="item in toasts" :key="item.id" class="toast" :class="item.kind" data-testid="toast">
          {{ item.text }}
        </div>
      </TransitionGroup>
    </div>
  </div>
</template>
