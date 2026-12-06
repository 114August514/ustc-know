export type BackendMode = "auto" | "hbase" | "sqlite";

export type FeedTopic =
  | "all"
  | "deadlines"
  | "forms"
  | "policy"
  | "curriculum"
  | "guide"
  | "opportunity";

export interface DocRefBrief {
  doc_id: string;
  row_key: string;
  title: string;
  url: string;
  site_id: string;
  doc_type: string;
  doc_kind: string;
  file_size: number;
  published_at: string | null;
  parse_status: string;
  has_local_file: boolean;
}

export interface RelatedDocRef {
  doc_id: string;
  row_key: string;
  title: string;
  url: string;
  site_id: string;
  site_name: string;
  doc_type: string;
  doc_kind: string;
  published_at: string | null;
  doc_year: number | null;
  similarity: number;
  is_newer: boolean;
}

export interface DocumentItem {
  row_key: string;
  doc_id: string;
  url: string;
  canonical_url: string;
  parent_page_url: string | null;
  site_id: string;
  site_name: string;
  dept_type: string;
  section: string | null;
  doc_type: string;
  doc_kind: string;
  doc_kind_label?: string;
  doc_year: number | null;
  title: string;
  published_at: string | null;
  collected_at: string;
  file_size: number;
  parse_status: string;
  parse_note: string | null;
  opportunity_relevant: boolean;
  access_note: string | null;
  has_local_file: boolean;
  file_preview_url: string | null;
  file_download_url: string | null;
  preview_mode?: "pdf" | null;
  keywords: string[];
  parent_doc: DocRefBrief | null;
  child_attachments: DocRefBrief[];
  sibling_attachments: DocRefBrief[];
  related_docs: RelatedDocRef[];
  newer_version: RelatedDocRef | null;
  summary: string;
  content_text?: string;
  score?: number;
  matched_terms?: string[];
  snippet?: string;
  deadlines?: string[];
  has_deadline?: boolean;
  has_form?: boolean;
}

export interface HealthStatus {
  ok: boolean;
  active_backend: string;
  hbase_online: boolean;
  sqlite_available: boolean;
  hbase_rest: string;
  sqlite_path: string;
  llm_configured: boolean;
}

export interface CorpusStats {
  backend: string;
  doc_count: number;
  avgdl: number;
  term_count: number;
  run_id: string;
  built_at: string;
  site_counts: Record<string, number>;
  doc_type_counts: Record<string, number>;
  doc_kind_counts?: Record<string, number>;
  region_buckets?: Record<string, number>;
}

export interface SourceItem {
  site_id: string;
  site_name: string;
  dept_type: string;
  opportunity_relevant: boolean;
  priority: number;
  seed_urls: string[];
  total_docs: number;
  attachment_docs: number | null;
  latest_collected_at: string;
}

export interface SourcesResponse {
  active_backend: string;
  sources: SourceItem[];
  doc_kind_labels: Record<string, string>;
}

export interface SearchResponse {
  backend: string;
  query: string;
  terms: string[];
  total_candidates: number;
  hits: DocumentItem[];
}

export interface SynthesisCitation {
  index: number;
  doc_id: string;
  row_key: string;
  title: string;
  site_id: string;
  site_name: string;
  doc_type: string;
  doc_kind: string;
  published_at: string | null;
  collected_at: string;
  url: string;
  parse_status: string;
  has_local_file: boolean;
  quote: string;
  paragraph_index: number;
  char_start: number;
  char_end: number;
  matched_terms: string[];
  relevance_score: number;
}

export interface SynthesisHighlightItem {
  text: string;
  kind?: string;
  doc_id: string;
  title: string;
}

export interface SynthesisRelatedForm {
  doc_id: string;
  row_key: string;
  title: string;
  url: string;
  doc_type: string;
  doc_kind: string;
  published_at: string | null;
  has_local_file: boolean;
}

export interface SynthesisResponse {
  backend: string;
  query: string;
  terms: string[];
  mode_requested: "extractive" | "llm";
  mode_used: string;
  model: string;
  fallback_reason: string | null;
  answer_markdown: string;
  citations: SynthesisCitation[];
  low_relevance_warning: string | null;
  newer_version_alerts: Array<{
    older_doc_id: string;
    older_title: string;
    older_published_at: string | null;
    newer_doc: RelatedDocRef;
  }>;
  related_forms: SynthesisRelatedForm[];
  highlights: {
    deadlines: SynthesisHighlightItem[];
    contacts: SynthesisHighlightItem[];
  };
  latency_ms: number;
}

export interface FeedResponse {
  backend: string;
  topic: FeedTopic;
  topic_label: string;
  total_candidates: number;
  hits: DocumentItem[];
  synthesis: SynthesisResponse | null;
}

export interface DocClauseItem {
  index: number;
  category: string;
  label: string;
  quote: string;
  paragraph_index: number;
  char_start: number;
  char_end: number;
}

export interface DocLocatedDeadline {
  text: string;
  quote: string;
  paragraph_index: number;
  char_start: number;
  char_end: number;
}

export interface DocLocatedContact {
  text: string;
  kind: "email" | "phone";
  paragraph_index: number;
  char_start: number;
  char_end: number;
}

export interface DocAnalyzeResponse {
  backend: string;
  doc_id: string;
  row_key: string;
  title: string;
  site_id: string;
  site_name: string;
  section: string | null;
  doc_type: string;
  doc_kind: string;
  doc_kind_label: string;
  published_at: string | null;
  collected_at: string;
  parse_status: string;
  parse_note: string | null;
  status_note: string | null;
  newer_version: RelatedDocRef | null;
  overview: string;
  deadlines: DocLocatedDeadline[];
  contacts: DocLocatedContact[];
  forms: SynthesisRelatedForm[];
  key_clauses: DocClauseItem[];
  suggested_questions: string[];
  latency_ms: number;
}

export interface DocAskResponse {
  backend: string;
  doc_id: string;
  row_key: string;
  title: string;
  question: string;
  terms: string[];
  mode_requested: "extractive" | "llm";
  mode_used: string;
  model: string;
  fallback_reason: string | null;
  answer_markdown: string;
  citations: SynthesisCitation[];
  low_relevance_warning: string | null;
  status_note: string | null;
  latency_ms: number;
}

export interface SearchFilters {
  site_id: string;
  dept_type: string;
  doc_type: string;
  doc_kind: string;
  year: string;
  opportunity_only: boolean;
  attachments_only: boolean;
  sort_by: "relevance" | "newest";
  backend: BackendMode;
}

export interface BodyHighlightTarget {
  label: string;
  quote: string;
  charStart: number;
  charEnd: number;
}
