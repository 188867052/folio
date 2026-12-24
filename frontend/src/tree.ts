import type { DocumentSummary } from "./types";

/** FOLIO-7：侧栏文档树节点。 */
export interface DocTreeNode extends DocumentSummary {
  children: DocTreeNode[];
}

/**
 * 把扁平文档列表组装成父子树。
 * - parentId 为空、父不存在（孤儿）或父会形成环的文档，都作为根节点展示，保证列表不丢文档。
 * - 同级按 updatedAt 倒序（与列表接口一致），保证最近更新靠前。
 */
export function buildDocTree(docs: DocumentSummary[]): DocTreeNode[] {
  const nodes = new Map<number, DocTreeNode>();
  for (const doc of docs) {
    nodes.set(doc.id, { ...doc, children: [] });
  }
  const roots: DocTreeNode[] = [];
  for (const node of nodes.values()) {
    const parent = node.parentId != null ? nodes.get(node.parentId) : undefined;
    if (parent && !isDescendantOf(parent, node.id, nodes)) {
      parent.children.push(node);
    } else {
      roots.push(node);
    }
  }
  const sortRec = (list: DocTreeNode[]) => {
    list.sort((a, b) => (a.updatedAt === b.updatedAt ? b.id - a.id : a.updatedAt < b.updatedAt ? 1 : -1));
    for (const item of list) sortRec(item.children);
  };
  sortRec(roots);
  return roots;
}

/** candidate 是否是 id 的后代（含自身），用于防止脏数据成环导致节点从树中消失。 */
function isDescendantOf(candidate: DocTreeNode, id: number, nodes: Map<number, DocTreeNode>): boolean {
  let cursor: DocTreeNode | undefined = candidate;
  let steps = 0;
  while (cursor && steps <= nodes.size) {
    if (cursor.id === id) return true;
    cursor = cursor.parentId != null ? nodes.get(cursor.parentId) : undefined;
    steps += 1;
  }
  return false;
}

/** 收集树上从根到 targetId 的祖先链（含自身），用于面包屑缺失时前端兜底。 */
export function findTrail(roots: DocTreeNode[], targetId: number): DocTreeNode[] {
  const path: DocTreeNode[] = [];
  const walk = (list: DocTreeNode[]): boolean => {
    for (const item of list) {
      path.push(item);
      if (item.id === targetId) return true;
      if (walk(item.children)) return true;
      path.pop();
    }
    return false;
  };
  return walk(roots) ? path.slice() : [];
}
