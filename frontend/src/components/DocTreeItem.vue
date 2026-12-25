<script setup lang="ts">
import { computed, ref } from "vue";
import type { DocTreeNode } from "../tree";
import { formatRelativeTime } from "../utils/format";

/**
 * FOLIO-7：侧栏文档树节点（递归组件）。
 * 每行 = 展开箭头（有子页时）+ 标题 + 悬停操作（新建子页 / 移动到父级下由外部处理），
 * 子节点缩进递归渲染。
 */
const props = defineProps<{
  node: DocTreeNode;
  activeId: number | null;
  depth: number;
}>();

const emit = defineEmits<{
  (e: "select", id: number): void;
  (e: "create-child", id: number): void;
}>();

const collapsed = ref(false);
const expanded = computed(() => props.node.children.length === 0 || !collapsed.value);

function toggle() {
  collapsed.value = !collapsed.value;
}
</script>

<template>
  <div class="tree-node" data-testid="doc-item" :data-node-id="node.id">
    <div
      class="doc-item tree-row"
      :class="{ active: node.id === props.activeId }"
      :data-testid="`doc-item-${node.id}`"
      :style="{ paddingLeft: `${11 + props.depth * 14}px` }"
      @click="emit('select', node.id)"
    >
      <div class="tree-row-main">
        <button
          v-if="node.children.length > 0"
          class="tree-toggle"
          :data-testid="`tree-toggle-${node.id}`"
          :aria-label="collapsed ? '展开子页面' : '收起子页面'"
          @click.stop="toggle"
        >
          <svg viewBox="0 0 16 16" width="12" height="12" :style="{ transform: collapsed ? 'rotate(0deg)' : 'rotate(90deg)' }" aria-hidden="true">
            <path d="M6 4l4 4-4 4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
        </button>
        <span v-else class="tree-toggle-spacer" aria-hidden="true"></span>
        <span class="doc-item-title tree-title">{{ node.title }}</span>
        <span class="tree-child-count" v-if="node.children.length > 0">{{ node.children.length }}</span>
        <button
          class="tree-add"
          :data-testid="`tree-add-${node.id}`"
          title="在该页面下新建子页面"
          @click.stop="emit('create-child', node.id)"
        >
          <svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true">
            <path d="M8 3.5v9M3.5 8h9" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
          </svg>
        </button>
      </div>
      <div class="doc-item-meta tree-meta">
        <span>{{ formatRelativeTime(node.updatedAt) }}</span>
        <span class="dot">·</span>
        <span>v{{ node.versionCount }}</span>
      </div>
    </div>
    <div v-if="expanded && node.children.length > 0" class="tree-children">
      <DocTreeItem
        v-for="child in node.children"
        :key="child.id"
        :node="child"
        :active-id="props.activeId"
        :depth="props.depth + 1"
        @select="(id: number) => emit('select', id)"
        @create-child="(id: number) => emit('create-child', id)"
      />
    </div>
  </div>
</template>
