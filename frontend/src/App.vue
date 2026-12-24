<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { api } from "./api";
import type { Attachment, DocumentDetail, DocumentSummary, EditorMode, Stats } from "./types";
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
const mode = ref<EditorMode>("split");
const saving = ref(false);
const creating = ref(false);
const versionOpen = ref(false);
const attachmentOpen = ref(false);
const editorRef = ref<InstanceType<typeof DocumentEditor> | null>(null);
const toasts = ref<ToastItem[]>([]);
let toastSeq = 0;

const dirty = computed(
  () =>
    activeDoc.value !== null &&
    (draftTitle.value !== activeDoc.value.title || draftContent.value !== activeDoc.value.content)
);

const activeId = computed(() => activeDoc.value?.id ?? null);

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

async function openDoc(id: number, options: { skipSave?: boolean } = {}) {
  if (activeDoc.value?.id === id) return;
  if (dirty.value && !options.skipSave) {
    const ok = await save({ silent: true });
    if (!ok) return;
  }
  try {
    const detail = await api.getDocument(id);
    activeDoc.value = detail;
    draftTitle.value = detail.title;
    draftContent.value = detail.content;
    mode.value = "split";
  } catch (err) {
    toast(err instanceof Error ? err.message : "打开文档失败", "error");
    void refreshLists().catch(() => undefined);
  }
}

async function createDoc() {
  if (creating.value) return;
  if (dirty.value) {
    const ok = await save({ silent: true });
    if (!ok) return;
  }
  creating.value = true;
  try {
    const detail = await api.createDocument("未命名文档", "");
    activeDoc.value = detail;
    draftTitle.value = detail.title;
    draftContent.value = detail.content;
    mode.value = "split";
    await refreshLists();
    editorRef.value?.focusTitle();
    toast("已新建文档，输入标题开始写作");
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
      await openDoc(documents.value[0].id, { skipSave: true });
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

onMounted(async () => {
  window.addEventListener("keydown", onKeydown);
  try {
    await refreshLists();
    if (documents.value.length > 0) {
      await openDoc(documents.value[0].id, { skipSave: true });
    }
  } catch (err) {
    toast(err instanceof Error ? err.message : "加载数据失败", "error");
  } finally {
    loadingDocs.value = false;
  }
});

onBeforeUnmount(() => {
  window.removeEventListener("keydown", onKeydown);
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
    title: "SQLite 存储",
    desc: "单文件数据库零配置，文档、版本与附件索引统一持久化。"
  }
];
</script>

<template>
  <div class="app-shell">
    <AppSidebar
      :documents="documents"
      :active-id="activeId"
      :stats="stats"
      :loading="loadingDocs"
      @select="openDoc"
      @create="createDoc"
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
        @delete="removeDoc"
      />

      <section v-else class="welcome" data-testid="welcome">
        <div class="welcome-hero">
          <span class="welcome-eyebrow">FOLIO · 个人文档与知识管理平台</span>
          <h1>把零散的想法，<br />沉淀成可检索的知识。</h1>
          <p>
            Markdown 写作、自动目录、版本历史、全文搜索与附件管理，全部收在一个安静的工作台里。
          </p>
          <button class="welcome-cta" data-testid="welcome-new-btn" :disabled="creating" @click="createDoc">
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
