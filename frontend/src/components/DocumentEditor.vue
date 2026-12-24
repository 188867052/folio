<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import type { DocumentDetail, EditorMode } from "../types";
import { formatDateTime, formatRelativeTime } from "../utils/format";
import { extractHeadings, renderMarkdown } from "../utils/markdown";

const props = defineProps<{
  doc: DocumentDetail;
  dirty: boolean;
  saving: boolean;
  mode: EditorMode;
}>();

const emit = defineEmits<{
  (e: "update:mode", mode: EditorMode): void;
  (e: "save"): void;
  (e: "open-versions"): void;
  (e: "open-attachments"): void;
  (e: "copy-link"): void;
  (e: "delete"): void;
  (e: "open-doc", id: number): void;
}>();

const title = defineModel<string>("title", { required: true });
const content = defineModel<string>("content", { required: true });

const previewEl = ref<HTMLElement | null>(null);
const titleInput = ref<HTMLInputElement | null>(null);
const activeHeading = ref<string>("");

const headings = computed(() => extractHeadings(content.value));
const rendered = computed(() => renderMarkdown(content.value));
const charCount = computed(() => content.value.replace(/\s/g, "").length);
const lineCount = computed(() => (content.value ? content.value.split("\n").length : 0));

watch(
  () => props.doc.id,
  () => {
    activeHeading.value = "";
    if (previewEl.value) previewEl.value.scrollTop = 0;
  }
);

function setMode(mode: EditorMode) {
  emit("update:mode", mode);
}

function scrollToHeading(id: string) {
  activeHeading.value = id;
  if (props.mode === "edit") emit("update:mode", "split");
  nextTick(() => {
    requestAnimationFrame(() => {
      const container = previewEl.value;
      if (!container) return;
      const target = container.querySelector<HTMLElement>(`#${id}`);
      if (!target) return;
      const top = target.getBoundingClientRect().top - container.getBoundingClientRect().top + container.scrollTop - 12;
      container.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
    });
  });
}

let scrollTicking = false;
function onPreviewScroll() {
  if (scrollTicking) return;
  scrollTicking = true;
  requestAnimationFrame(() => {
    scrollTicking = false;
    const container = previewEl.value;
    if (!container) return;
    const containerTop = container.getBoundingClientRect().top;
    let current = "";
    for (const h of headings.value) {
      const el = container.querySelector<HTMLElement>(`#${h.id}`);
      if (!el) continue;
      if (el.getBoundingClientRect().top - containerTop <= 96) current = h.id;
      else break;
    }
    activeHeading.value = current;
  });
}

function focusTitle() {
  nextTick(() => {
    titleInput.value?.focus();
    titleInput.value?.select();
  });
}

defineExpose({ focusTitle });
</script>

<template>
  <section class="editor-shell">
    <header class="doc-header">
      <div class="doc-heading">
        <nav v-if="props.doc.breadcrumb && props.doc.breadcrumb.length > 1" class="doc-breadcrumb" data-testid="doc-breadcrumb" aria-label="页面路径">
          <template v-for="(item, idx) in props.doc.breadcrumb" :key="item.id">
            <span v-if="idx > 0" class="crumb-sep" aria-hidden="true">/</span>
            <button
              v-if="item.id !== props.doc.id"
              class="crumb-link"
              :data-testid="`crumb-${item.id}`"
              :title="item.title"
              @click="emit('open-doc', item.id)"
            >
              {{ item.title }}
            </button>
            <span v-else class="crumb-current" :title="item.title">{{ item.title }}</span>
          </template>
        </nav>
        <input
          ref="titleInput"
          v-model="title"
          class="title-input"
          data-testid="doc-title"
          type="text"
          placeholder="未命名文档"
          maxlength="200"
          aria-label="文档标题"
        />
        <div class="doc-meta">
          <span :title="formatDateTime(props.doc.updatedAt)" data-testid="doc-updated">
            更新于 {{ formatRelativeTime(props.doc.updatedAt) }}
          </span>
          <span class="sep">·</span>
          <span data-testid="doc-version-count">共 {{ props.doc.versionCount }} 个版本</span>
          <span class="sep">·</span>
          <span data-testid="doc-char-count">{{ charCount }} 字 / {{ lineCount }} 行</span>
          <span v-if="props.dirty" class="dirty-badge" data-testid="dirty-badge">● 有未保存修改</span>
        </div>
      </div>

      <div class="doc-actions">
        <div class="mode-switch" role="group" aria-label="编辑模式">
          <button
            class="mode-btn"
            :class="{ active: props.mode === 'edit' }"
            data-testid="mode-edit"
            @click="setMode('edit')"
          >
            编辑
          </button>
          <button
            class="mode-btn"
            :class="{ active: props.mode === 'split' }"
            data-testid="mode-split"
            @click="setMode('split')"
          >
            分屏
          </button>
          <button
            class="mode-btn"
            :class="{ active: props.mode === 'preview' }"
            data-testid="mode-preview"
            @click="setMode('preview')"
          >
            预览
          </button>
        </div>

        <button
          class="btn ghost"
          data-testid="copy-link-btn"
          title="复制当前文档的分享链接"
          @click="emit('copy-link')"
        >
          <svg viewBox="0 0 20 20" width="15" height="15" aria-hidden="true">
            <path
              d="M8.5 11.5l3-3M7 9.5l-1.6 1.6a3 3 0 104.2 4.2L11.2 14M13 10.5l1.6-1.6a3 3 0 10-4.2-4.2L8.8 6"
              fill="none"
              stroke="currentColor"
              stroke-width="1.6"
              stroke-linecap="round"
            />
          </svg>
          链接
        </button>
        <button class="btn ghost" data-testid="open-versions" @click="emit('open-versions')">
          <svg viewBox="0 0 20 20" width="15" height="15" aria-hidden="true">
            <path d="M10 5v5l3 2" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" />
            <circle cx="10" cy="10" r="7" fill="none" stroke="currentColor" stroke-width="1.7" />
          </svg>
          版本
          <span class="pill-count">{{ props.doc.versionCount }}</span>
        </button>
        <button class="btn ghost" data-testid="open-attachments" @click="emit('open-attachments')">
          <svg viewBox="0 0 20 20" width="15" height="15" aria-hidden="true">
            <path
              d="M13.5 6.5l-5.8 5.8a2 2 0 102.8 2.8l6-6a3.2 3.2 0 10-4.5-4.5L5.4 11.2a4.4 4.4 0 006.2 6.2"
              fill="none"
              stroke="currentColor"
              stroke-width="1.6"
              stroke-linecap="round"
            />
          </svg>
          附件
          <span class="pill-count">{{ props.doc.attachmentCount }}</span>
        </button>
        <button
          class="btn primary"
          data-testid="save-btn"
          :disabled="props.saving"
          @click="emit('save')"
        >
          {{ props.saving ? "保存中…" : "保存" }}
        </button>
        <button class="btn icon-only danger" data-testid="delete-doc-btn" title="删除文档" @click="emit('delete')">
          <svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true">
            <path
              d="M4 6h12M8 6V4h4v2M6 6l.8 10h6.4L14 6M8.5 9v4.5M11.5 9v4.5"
              fill="none"
              stroke="currentColor"
              stroke-width="1.6"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
          </svg>
        </button>
      </div>
    </header>

    <div class="editor-body" :class="`mode-${props.mode}`">
      <div v-if="props.mode !== 'preview'" class="editor-pane">
        <div class="pane-bar">
          <span class="pane-label">MARKDOWN</span>
          <span class="pane-hint">支持标题、列表、表格、代码块与图片</span>
        </div>
        <textarea
          v-model="content"
          class="md-input"
          data-testid="doc-content"
          spellcheck="false"
          placeholder="# 开始书写…&#10;&#10;在这里用 Markdown 记录你的想法。使用 # 创建标题，右侧会自动生成目录。"
        ></textarea>
      </div>

      <div v-if="props.mode !== 'edit'" class="preview-wrap">
        <div class="pane-bar">
          <span class="pane-label">预览</span>
          <span class="pane-hint">实时渲染</span>
        </div>
        <div ref="previewEl" class="preview-scroll" data-testid="doc-preview" @scroll="onPreviewScroll">
          <div v-if="!content.trim()" class="preview-empty">
            <div class="preview-empty-icon">¶</div>
            <p>预览区域</p>
            <span>在左侧输入 Markdown，这里会实时呈现排版效果。</span>
          </div>
          <!-- eslint-disable-next-line vue/no-v-html -->
          <article v-else class="markdown-body" v-html="rendered"></article>
        </div>
      </div>

      <aside class="toc-pane" data-testid="toc-pane">
        <div class="toc-head">
          <span class="toc-title">目录</span>
          <span class="toc-count">{{ headings.length }}</span>
        </div>
        <div v-if="headings.length === 0" class="toc-empty">
          暂无标题
          <br />
          使用 <code>#</code> 添加标题后自动生成目录
        </div>
        <nav v-else class="toc-list">
          <button
            v-for="h in headings"
            :key="h.id"
            class="toc-item"
            :class="[`level-${h.level}`, { active: activeHeading === h.id }]"
            :style="{ paddingLeft: `${(h.level - 1) * 12 + 10}px` }"
            :data-heading-id="h.id"
            :title="h.text"
            @click="scrollToHeading(h.id)"
          >
            {{ h.text }}
          </button>
        </nav>
      </aside>
    </div>
  </section>
</template>
