import type {
  BackendMode,
  CorpusStats,
  DocumentItem,
  HealthStatus,
  SearchFilters,
  SearchResponse,
  SourcesResponse,
  SynthesisResponse,
} from "./types";

async function fetchJson<T>(
  url: string,
  init?: RequestInit,
  timeoutMs = 15_000,
): Promise<T> {
  const timeoutSignal = AbortSignal.timeout(timeoutMs);
  const signal = init?.signal
    ? AbortSignal.any([init.signal, timeoutSignal])
    : timeoutSignal;

  let resp: Response;
  try {
    resp = await fetch(url, { ...init, signal });
  } catch (err) {
    if (err instanceof DOMException && err.name === "TimeoutError") {
      throw new Error("请求超时，请稍后重试", { cause: err });
    }
    throw err;
  }

  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const payload = (await resp.json()) as { detail?: string };
      if (payload?.detail) detail = payload.detail;
    } catch {
      // ignore non-JSON error body
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

export function getHealth(): Promise<HealthStatus> {
  return fetchJson<HealthStatus>("/api/health");
}

export function getStats(backend: BackendMode): Promise<CorpusStats> {
  return fetchJson<CorpusStats>(`/api/stats?backend=${encodeURIComponent(backend)}`);
}

export function getSources(backend: BackendMode): Promise<SourcesResponse> {
  return fetchJson<SourcesResponse>(`/api/sources?backend=${encodeURIComponent(backend)}`);
}

export function searchDocs(
  query: string,
  filters: SearchFilters,
  limit = 25,
  signal?: AbortSignal,
): Promise<SearchResponse> {
  const params = new URLSearchParams();
  params.set("q", query);
  params.set("backend", filters.backend);
  params.set("sort_by", filters.sort_by);
  params.set("limit", String(limit));
  if (filters.site_id) params.set("site_id", filters.site_id);
  if (filters.dept_type) params.set("dept_type", filters.dept_type);
  if (filters.doc_type) params.set("doc_type", filters.doc_type);
  if (filters.doc_kind) params.set("doc_kind", filters.doc_kind);
  if (filters.year.trim()) params.set("year", filters.year.trim());
  if (filters.opportunity_only) params.set("opportunity_only", "true");
  if (filters.attachments_only) params.set("attachments_only", "true");
  return fetchJson<SearchResponse>(`/api/search?${params.toString()}`, { signal });
}

export function getDocument(
  key: string,
  backend: BackendMode,
  signal?: AbortSignal,
): Promise<DocumentItem> {
  return fetchJson<DocumentItem>(
    `/api/doc/${encodeURIComponent(key)}?backend=${encodeURIComponent(backend)}`,
    { signal },
  );
}

export function synthesizeDocs(
  payload: {
    query: string;
    mode: "extractive" | "llm";
    doc_ids?: string[];
    filters: SearchFilters;
    top_k?: number;
  },
  signal?: AbortSignal,
): Promise<SynthesisResponse> {
  const body = {
    query: payload.query,
    mode: payload.mode,
    doc_ids: payload.doc_ids && payload.doc_ids.length > 0 ? payload.doc_ids : undefined,
    site_id: payload.filters.site_id || undefined,
    dept_type: payload.filters.dept_type || undefined,
    doc_type: payload.filters.doc_type || undefined,
    doc_kind: payload.filters.doc_kind || undefined,
    year: payload.filters.year.trim() ? Number(payload.filters.year.trim()) : undefined,
    opportunity_only: payload.filters.opportunity_only,
    attachments_only: payload.filters.attachments_only,
    top_k: payload.top_k ?? 6,
    backend: payload.filters.backend,
  };
  return fetchJson<SynthesisResponse>(
    "/api/synthesize",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    },
    30_000,
  );
}

export const DOC_KIND_LABELS: Record<string, string> = {
  form: "表格模板",
  policy: "规章制度",
  curriculum: "培养方案",
  guide: "办事指南",
  notice: "通知公告",
  general: "校内网页",
};

export const DEPT_TYPE_LABELS: Record<string, string> = {
  college: "学院 / 学系",
  admin: "职能部门",
  research_inst: "科研机构",
  support: "公共平台",
};

export function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}
