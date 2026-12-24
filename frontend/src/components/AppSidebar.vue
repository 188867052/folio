<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { api } from "../api";
import type { AuthUser, DocumentSummary, SearchResult, Stats } from "../types";
import { formatBytes, formatRelativeTime, splitHighlight } from "../utils/format";

const props = defineProps<{
  documents: DocumentSummary[];
  activeId: number | null;
  stats: Stats;
  loading: boolean;
  user: AuthUser | null;
}>();

const emit = defineEmits<{
  (e: "select", id: number): void;
  (e: "create"): void;
  (e: "logout"): void;
}>();

const userInitials = computed(() => {
  const name = (props.user?.displayName || props.user?.email || "U").trim();
  return name.slice(0, 2).toUpperCase();
});

const query = ref("");
const results = ref<SearchResult[]>([]);
const searching = ref(false);
const searchError = ref("");
let timer: ReturnType<typeof setTimeout> | null = null;
let requestSeq = 0;

watch(query, (value) => {
  if (timer) clearTimeout(timer);
  const q = value.trim();
  if (!q) {
    requestSeq += 1;
    results.value = [];
    searching.value = false;
    searchError.value = "";
    return;
  }
  searching.value = true;
  searchError.value = "";
  const seq = ++requestSeq;
  timer = setTimeout(async () => {
    try {
      const data = await api.search(q);
      if (seq !== requestSeq) return;
      results.value = data.results;
    } catch (err) {
      if (seq !== requestSeq) return;
      searchError.value = err instanceof Error ? err.message : "搜索失败";
      results.value = [];
    } finally {
      if (seq === requestSeq) searching.value = false;
    }
  }, 200);
});

onBeforeUnmount(() => {
  if (timer) clearTimeout(timer);
});

function openResult(id: number) {
  emit("select", id);
  query.value = "";
}

function clearQuery() {
  query.value = "";
}

function highlight(text: string, q: string) {
  return splitHighlight(text, q);
}
</script>

<template>
  <aside class="sidebar">
    <div class="brand">
      <div class="brand-mark" aria-hidden="true">
        <svg viewBox="0 0 32 32" width="28" height="28">
          <rect width="32" height="32" rx="8" fill="#0f766e" />
          <path d="M10 7h9l5 5v13a1 1 0 0 1-1 1H10a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1z" fill="#f8fafc" />
          <path d="M19 7v5h5" fill="#99f6e4" />
          <path d="M13 17h7M13 21h7M13 25h4" stroke="#0f766e" stroke-width="1.8" stroke-linecap="round" />
        </svg>
      </div>
      <div class="brand-text">
        <span class="brand-name">Folio</span>
        <span class="brand-sub">个人文档与知识管理</span>
      </div>
    </div>

    <button class="new-doc-btn" data-testid="new-doc-btn" @click="emit('create')">
      <svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true">
        <path d="M10 4v12M4 10h12" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
      </svg>
      新建文档
    </button>

    <div class="search-box">
      <svg class="search-icon" viewBox="0 0 20 20" width="15" height="15" aria-hidden="true">
        <circle cx="8.5" cy="8.5" r="5.5" fill="none" stroke="currentColor" stroke-width="1.8" />
        <path d="M13 13l4 4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
      </svg>
      <input
        v-model="query"
        class="search-input"
        data-testid="search-input"
        type="text"
        placeholder="搜索标题与正文…"
        autocomplete="off"
      />
      <button v-if="query" class="search-clear" data-testid="search-clear" title="清空搜索" @click="clearQuery">×</button>
    </div>

    <div class="list-heading">
      <span v-if="query.trim()">搜索结果</span>
      <span v-else>全部文档</span>
      <span class="list-count">{{ query.trim() ? results.length : props.documents.length }}</span>
    </div>

    <div class="doc-list" data-testid="doc-list">
      <template v-if="query.trim()">
        <div v-if="searching" class="list-hint">正在搜索…</div>
        <div v-else-if="searchError" class="list-hint error">{{ searchError }}</div>
        <div v-else-if="results.length === 0" class="list-hint" data-testid="search-empty">
          没有找到包含「{{ query.trim() }}」的文档
        </div>
        <button
          v-for="item in results"
          :key="item.id"
          class="search-result"
          data-testid="search-result"
          @click="openResult(item.id)"
        >
          <div class="search-result-title">
            <template v-for="(part, idx) in highlight(item.title, query)" :key="idx">
              <mark v-if="part.hit">{{ part.text }}</mark>
              <template v-else>{{ part.text }}</template>
            </template>
          </div>
          <p class="search-result-snippet">
            <template v-for="(part, idx) in highlight(item.snippet, query)" :key="idx">
              <mark v-if="part.hit">{{ part.text }}</mark>
              <template v-else>{{ part.text }}</template>
            </template>
          </p>
          <span class="search-result-meta">更新于 {{ formatRelativeTime(item.updatedAt) }}</span>
        </button>
      </template>
      <template v-else>
        <div v-if="props.loading && props.documents.length === 0" class="list-hint">正在加载文档…</div>
        <div v-else-if="props.documents.length === 0" class="list-hint" data-testid="doc-list-empty">
          还没有文档，点击上方「新建文档」开始记录吧。
        </div>
        <button
          v-for="doc in props.documents"
          :key="doc.id"
          class="doc-item"
          :class="{ active: doc.id === props.activeId }"
          :data-testid="`doc-item-${doc.id}`"
          @click="emit('select', doc.id)"
        >
          <div class="doc-item-title">{{ doc.title }}</div>
          <p class="doc-item-excerpt">{{ doc.excerpt || "暂无正文内容" }}</p>
          <div class="doc-item-meta">
            <span>{{ formatRelativeTime(doc.updatedAt) }}</span>
            <span class="dot">·</span>
            <span>v{{ doc.versionCount }}</span>
            <template v-if="doc.attachmentCount > 0">
              <span class="dot">·</span>
              <span>{{ doc.attachmentCount }} 个附件</span>
            </template>
          </div>
        </button>
      </template>
    </div>

    <div v-if="props.user" class="sidebar-user" data-testid="sidebar-user">
      <span class="sidebar-user-avatar" aria-hidden="true">{{ userInitials }}</span>
      <span class="sidebar-user-meta">
        <strong class="sidebar-user-name" data-testid="user-display-name">{{ props.user.displayName }}</strong>
        <span class="sidebar-user-email" data-testid="user-email">{{ props.user.email }}</span>
      </span>
      <button class="sidebar-logout" type="button" data-testid="logout-btn" @click="emit('logout')">退出登录</button>
    </div>

    <footer class="sidebar-footer">
      <div class="stat-chip"><strong data-testid="stat-docs">{{ props.stats.documents }}</strong><span>文档</span></div>
      <div class="stat-chip"><strong data-testid="stat-versions">{{ props.stats.versions }}</strong><span>版本</span></div>
      <div class="stat-chip"><strong data-testid="stat-attachments">{{ props.stats.attachments }}</strong><span>附件</span></div>
      <div class="stat-chip"><strong>{{ formatBytes(props.stats.storageBytes) }}</strong><span>占用</span></div>
    </footer>
  </aside>
</template>
