<script setup lang="ts">
import { ref, watch } from "vue";
import { api } from "../api";
import type { Attachment } from "../types";
import { formatBytes, formatDateTime } from "../utils/format";

const props = defineProps<{
  open: boolean;
  documentId: number | null;
}>();

const emit = defineEmits<{
  (e: "close"): void;
  (e: "insert", attachment: Attachment): void;
  (e: "changed"): void;
  (e: "toast", text: string, kind?: "info" | "error"): void;
}>();

const items = ref<Attachment[]>([]);
const loading = ref(false);
const error = ref("");
const uploading = ref(false);
const uploadingName = ref("");
const uploadError = ref("");
const dragActive = ref(false);
const fileInput = ref<HTMLInputElement | null>(null);
// 打开抽屉时的列表加载与上传并发时，只允许最新一次结果落地，避免旧列表覆盖新上传项。
let itemsSeq = 0;

async function loadAttachments() {
  if (!props.documentId) return;
  const seq = ++itemsSeq;
  loading.value = true;
  error.value = "";
  uploadError.value = "";
  try {
    const list = await api.listAttachments(props.documentId);
    if (seq === itemsSeq) items.value = list;
  } catch (err) {
    if (seq === itemsSeq) error.value = err instanceof Error ? err.message : "加载附件失败";
  } finally {
    if (seq === itemsSeq) loading.value = false;
  }
}

async function uploadFiles(files: File[]) {
  if (!props.documentId || files.length === 0 || uploading.value) return;
  itemsSeq += 1;
  uploadError.value = "";
  uploading.value = true;
  let uploaded = 0;
  try {
    for (const file of files) {
      if (file.size > 20 * 1024 * 1024) {
        uploadError.value = `「${file.name}」超过 20MB 上限`;
        continue;
      }
      uploadingName.value = file.name;
      try {
        const att = await api.uploadAttachment(props.documentId, file);
        items.value = [att, ...items.value];
        uploaded += 1;
      } catch (err) {
        uploadError.value = `${file.name}：${err instanceof Error ? err.message : "上传失败"}`;
      }
    }
  } finally {
    uploading.value = false;
    uploadingName.value = "";
    if (uploaded > 0) {
      loading.value = false;
      emit("toast", `已上传 ${uploaded} 个附件`);
      emit("changed");
    }
  }
}

function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement;
  const files = input.files ? Array.from(input.files) : [];
  void uploadFiles(files).then(() => {
    if (input) input.value = "";
  });
}

function onDrop(event: DragEvent) {
  dragActive.value = false;
  const files = event.dataTransfer?.files ? Array.from(event.dataTransfer.files) : [];
  void uploadFiles(files);
}

function openPicker() {
  fileInput.value?.click();
}

function removeAttachment(att: Attachment) {
  if (!window.confirm(`确定删除附件「${att.fileName}」吗？`)) return;
  api
    .deleteAttachment(att.id)
    .then(() => {
      items.value = items.value.filter((item) => item.id !== att.id);
      emit("toast", `已删除附件 ${att.fileName}`);
      emit("changed");
    })
    .catch((err) => emit("toast", err instanceof Error ? err.message : "删除附件失败", "error"));
}

function isImage(att: Attachment) {
  return att.contentType.startsWith("image/");
}

watch(
  () => [props.open, props.documentId] as const,
  ([open]) => {
    if (open) void loadAttachments();
  },
  { immediate: true }
);
</script>

<template>
  <Transition name="fade">
    <div v-if="props.open" class="drawer-overlay" @click.self="emit('close')">
      <aside class="drawer" data-testid="attachment-drawer" role="dialog" aria-label="附件">
        <header class="drawer-head">
          <div>
            <h2>附件</h2>
            <p>上传文档相关资料，可一键插入正文</p>
          </div>
          <button class="drawer-close" data-testid="close-attachments" aria-label="关闭附件面板" @click="emit('close')">×</button>
        </header>

        <div class="attachment-body">
          <div
            class="drop-zone"
            :class="{ active: dragActive }"
            data-testid="drop-zone"
            @dragover.prevent="dragActive = true"
            @dragleave.prevent="dragActive = false"
            @drop.prevent="onDrop"
            @click="openPicker"
          >
            <svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true">
              <path
                d="M12 16V4m0 0L7.5 8.5M12 4l4.5 4.5M4 16v2.5A1.5 1.5 0 005.5 20h13a1.5 1.5 0 001.5-1.5V16"
                fill="none"
                stroke="currentColor"
                stroke-width="1.7"
                stroke-linecap="round"
                stroke-linejoin="round"
              />
            </svg>
            <div class="drop-title">{{ uploading ? `正在上传 ${uploadingName}…` : "点击选择文件，或将文件拖拽到此处" }}</div>
            <div class="drop-hint">支持图片、PDF、Markdown、Office 文档等，单个文件不超过 20MB</div>
            <input
              ref="fileInput"
              class="visually-hidden"
              data-testid="attachment-input"
              type="file"
              multiple
              @change="onFileChange"
            />
          </div>
          <p v-if="uploadError" class="upload-error" data-testid="upload-error">{{ uploadError }}</p>

          <div v-if="loading" class="drawer-hint">正在加载附件…</div>
          <div v-else-if="error" class="drawer-hint error">{{ error }}</div>
          <div v-else-if="items.length === 0" class="attachment-empty" data-testid="attachment-empty">
            还没有附件，上传第一个文件吧。
          </div>
          <ul v-else class="attachment-list">
            <li v-for="att in items" :key="att.id" class="attachment-item" data-testid="attachment-item">
              <div class="attachment-thumb">
                <img v-if="isImage(att)" :src="`${att.url}?inline=1`" :alt="att.fileName" loading="lazy" />
                <span v-else class="attachment-ext">{{ (att.fileName.split(".").pop() || "FILE").slice(0, 4).toUpperCase() }}</span>
              </div>
              <div class="attachment-info">
                <div class="attachment-name" :title="att.fileName">{{ att.fileName }}</div>
                <div class="attachment-meta">{{ formatBytes(att.sizeBytes) }} · {{ formatDateTime(att.createdAt) }}</div>
              </div>
              <div class="attachment-actions">
                <button class="mini-btn primary" data-testid="insert-attachment" @click="emit('insert', att)">插入正文</button>
                <a class="mini-btn" :href="att.url" target="_blank" rel="noopener" data-testid="download-attachment">下载</a>
                <button class="mini-btn danger" data-testid="delete-attachment" @click="removeAttachment(att)">删除</button>
              </div>
            </li>
          </ul>
        </div>
      </aside>
    </div>
  </Transition>
</template>
