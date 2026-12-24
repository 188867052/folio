import type {
  Attachment,
  AuthUser,
  DocumentDetail,
  DocumentSummary,
  SearchResponse,
  SessionInfo,
  Stats,
  VersionDetail,
  VersionSummary
} from "./types";

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  let res: Response;
  try {
    res = await fetch(path, { ...options, headers });
  } catch {
    throw new ApiError("网络请求失败，请检查服务是否可用", 0);
  }
  if (res.status === 401) {
    window.dispatchEvent(new CustomEvent("folio:unauthorized"));
  }
  if (!res.ok) {
    let message = `请求失败（${res.status}）`;
    try {
      const data = await res.json();
      if (typeof data?.detail === "string") message = data.detail;
      else if (Array.isArray(data?.detail)) {
        message = data.detail.map((d: { msg?: string }) => d.msg || "参数不合法").join("；");
      }
    } catch {
      /* ignore parse error */
    }
    throw new ApiError(message, res.status);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const api = {
  session: () => request<SessionInfo>("/api/auth/session"),
  me: () => request<AuthUser>("/api/auth/me"),
  logout: () => request<{ ok: boolean }>("/api/auth/logout", { method: "POST" }),
  listDocuments: () => request<DocumentSummary[]>("/api/documents"),
  getDocument: (id: number) => request<DocumentDetail>(`/api/documents/${id}`),
  createDocument: (title: string, content: string, parentId?: number | null) =>
    request<DocumentDetail>("/api/documents", {
      method: "POST",
      body: JSON.stringify({ title, content, parent_id: parentId ?? null })
    }),
  moveDocument: (id: number, parentId: number | null) =>
    request<DocumentDetail>(`/api/documents/${id}/move`, {
      method: "POST",
      body: JSON.stringify({ parent_id: parentId })
    }),
  updateDocument: (id: number, payload: { title: string; content: string; note?: string }) =>
    request<DocumentDetail>(`/api/documents/${id}`, {
      method: "PUT",
      body: JSON.stringify(payload)
    }),
  deleteDocument: (id: number) => request<void>(`/api/documents/${id}`, { method: "DELETE" }),
  stats: () => request<Stats>("/api/stats"),
  search: (q: string) => request<SearchResponse>(`/api/search?q=${encodeURIComponent(q)}`),
  listVersions: (docId: number) => request<VersionSummary[]>(`/api/documents/${docId}/versions`),
  getVersion: (docId: number, versionId: number) =>
    request<VersionDetail>(`/api/documents/${docId}/versions/${versionId}`),
  restoreVersion: (docId: number, versionId: number) =>
    request<DocumentDetail>(`/api/documents/${docId}/versions/${versionId}/restore`, {
      method: "POST"
    }),
  listAttachments: (docId: number) => request<Attachment[]>(`/api/documents/${docId}/attachments`),
  uploadAttachment: (docId: number, file: File) => {
    const form = new FormData();
    form.append("file", file, file.name);
    return request<Attachment>(`/api/documents/${docId}/attachments`, { method: "POST", body: form });
  },
  deleteAttachment: (attachmentId: number) =>
    request<void>(`/api/attachments/${attachmentId}`, { method: "DELETE" })
};
