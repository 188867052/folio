export interface DocumentSummary {
  id: number;
  title: string;
  excerpt: string;
  createdAt: string;
  updatedAt: string;
  versionCount: number;
  attachmentCount: number;
  parentId: number | null;
}

export interface BreadcrumbItem {
  id: number;
  title: string;
}

export interface Attachment {
  id: number;
  documentId: number;
  fileName: string;
  contentType: string;
  sizeBytes: number;
  createdAt: string;
  url: string;
}

export interface DocumentDetail extends DocumentSummary {
  content: string;
  attachments: Attachment[];
  breadcrumb: BreadcrumbItem[];
}

export interface VersionSummary {
  id: number;
  versionNo: number;
  title: string;
  note: string;
  createdAt: string;
  size: number;
}

export interface VersionDetail extends VersionSummary {
  documentId: number;
  content: string;
}

export interface SearchResult {
  id: number;
  title: string;
  snippet: string;
  matchedIn: "title" | "content" | "both";
  updatedAt: string;
}

export interface SearchResponse {
  query: string;
  count: number;
  results: SearchResult[];
}

export interface Stats {
  documents: number;
  versions: number;
  attachments: number;
  storageBytes: number;
}

export type EditorMode = "edit" | "split" | "preview";

export interface SessionInfo {
  authenticated: boolean;
  email: string | null;
  displayName: string | null;
  enabled: boolean;
  clientId: string;
  loginUrl: string;
  logoutUrl: string;
}

export interface AuthUser {
  email: string;
  displayName: string;
}
