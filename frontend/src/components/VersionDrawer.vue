<script setup lang="ts">
import { ref, watch } from "vue";
import { api } from "../api";
import type { DocumentDetail, VersionDetail, VersionSummary } from "../types";
import { formatBytes, formatDateTime, formatRelativeTime } from "../utils/format";
import { renderMarkdown } from "../utils/markdown";

const props = defineProps<{
  open: boolean;
  documentId: number | null;
}>();

const emit = defineEmits<{
  (e: "close"): void;
  (e: "restored", detail: DocumentDetail, versionNo: number): void;
  (e: "toast", text: string, kind?: "info" | "error"): void;
}>();

const versions = ref<VersionSummary[]>([]);
const loading = ref(false);
const error = ref("");
const selectedId = ref<number | null>(null);
const selected = ref<VersionDetail | null>(null);
const loadingVersion = ref(false);
const restoring = ref(false);

async function loadVersions() {
  if (!props.documentId) return;
  loading.value = true;
  error.value = "";
  selectedId.value = null;
  selected.value = null;
  try {
    versions.value = await api.listVersions(props.documentId);
    if (versions.value.length > 0) {
      await selectVersion(versions.value[0].id);
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : "加载版本失败";
  } finally {
    loading.value = false;
  }
}

async function selectVersion(versionId: number) {
  if (!props.documentId) return;
  selectedId.value = versionId;
  loadingVersion.value = true;
  try {
    selected.value = await api.getVersion(props.documentId, versionId);
  } catch (err) {
    emit("toast", err instanceof Error ? err.message : "加载版本内容失败", "error");
  } finally {
    loadingVersion.value = false;
  }
}

async function restore() {
  if (!props.documentId || !selected.value || restoring.value) return;
  const target = selected.value;
  if (!window.confirm(`确定将文档恢复到 v${target.versionNo} 吗？当前内容会保留在版本历史中，可随时恢复。`)) return;
  restoring.value = true;
  try {
    const detail = await api.restoreVersion(props.documentId, target.id);
    emit("restored", detail, target.versionNo);
    emit("toast", `已恢复到 v${target.versionNo} 的内容，生成新版本 v${detail.versionCount}`);
    await loadVersions();
  } catch (err) {
    emit("toast", err instanceof Error ? err.message : "恢复版本失败", "error");
  } finally {
    restoring.value = false;
  }
}

watch(
  () => [props.open, props.documentId] as const,
  ([open]) => {
    if (open) void loadVersions();
  },
  { immediate: true }
);
</script>

<template>
  <Transition name="fade">
    <div v-if="props.open" class="drawer-overlay" @click.self="emit('close')">
      <aside class="drawer" data-testid="version-drawer" role="dialog" aria-label="版本历史">
        <header class="drawer-head">
          <div>
            <h2>版本历史</h2>
            <p>每次保存都会生成一个可追溯的版本</p>
          </div>
          <button class="drawer-close" data-testid="close-versions" aria-label="关闭版本历史" @click="emit('close')">
            ×
          </button>
        </header>

        <div class="version-body">
          <div v-if="loading" class="drawer-hint">正在加载版本…</div>
          <div v-else-if="error" class="drawer-hint error">{{ error }}</div>
          <template v-else>
            <div class="version-list" data-testid="version-list">
              <button
                v-for="v in versions"
                :key="v.id"
                class="version-item"
                :class="{ active: v.id === selectedId }"
                data-testid="version-item"
                @click="selectVersion(v.id)"
              >
                <span class="version-badge">v{{ v.versionNo }}</span>
                <span class="version-main">
                  <span class="version-note">{{ v.note || "保存" }} · {{ v.title }}</span>
                  <span class="version-time">{{ formatDateTime(v.createdAt) }} · {{ formatBytes(v.size) }}</span>
                </span>
                <span v-if="v.id === versions[0].id" class="version-latest">当前</span>
              </button>
            </div>

            <div class="version-preview">
              <div class="version-preview-head">
                <div v-if="selected">
                  <strong>v{{ selected.versionNo }}</strong>
                  <span class="version-preview-time">{{ formatRelativeTime(selected.createdAt) }} · {{ selected.note }}</span>
                </div>
                <div v-else class="version-preview-time">选择一个版本查看内容</div>
                <button
                  class="btn primary small"
                  data-testid="restore-btn"
                  :disabled="!selected || loadingVersion || restoring"
                  @click="restore"
                >
                  {{ restoring ? "恢复中…" : "恢复此版本" }}
                </button>
              </div>
              <div v-if="loadingVersion" class="drawer-hint">正在读取版本内容…</div>
              <div v-else-if="selected" class="version-content markdown-body" data-testid="version-content" v-html="renderMarkdown(selected.content)"></div>
              <div v-else class="drawer-hint">暂无版本内容</div>
            </div>
          </template>
        </div>
      </aside>
    </div>
  </Transition>
</template>
