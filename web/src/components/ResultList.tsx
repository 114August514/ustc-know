import type { MouseEvent, ReactNode } from "react";
import { Clock, Download, Paperclip, RotateCcw, Sparkles } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { DOC_KIND_LABELS } from "../api";
import type { DocumentItem, SearchFilters, SourceItem } from "../types";

export interface ResultListProps {
  query: string;
  topicLabel?: string | null;
  terms: string[];
  totalCandidates: number;
  hits: DocumentItem[];
  loading: boolean;
  error: string | null;
  hasSynthesis: boolean;
  hasActiveFilters: boolean;
  selectMode: boolean;
  selectedDocId: string | null;
  checkedIds: string[];
  filters: SearchFilters;
  sources: SourceItem[];
  onToggleSelectMode: () => void;
  onToggleChecked: (docId: string) => void;
  onSelectDoc: (doc: DocumentItem, preferredTab?: "text" | "pdf" | "relations") => void;
  onOpenDocId: (docId: string, preferredTab?: "text" | "pdf" | "relations") => void;
  onTriggerSynthesis: () => void;
  onSynthesizeChecked: () => void;
  onResetFilters: () => void;
  onRetrySearch?: () => void;
}

function highlightTerms(text: string, terms: string[]): ReactNode {
  if (!text || terms.length === 0) return text;
  const escaped = terms
    .filter((t) => t.trim().length > 0)
    .slice(0, 8)
    .map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (escaped.length === 0) return text;
  const re = new RegExp(`(${escaped.join("|")})`, "gi");
  const parts = text.split(re);
  return parts.map((part, idx) =>
    idx % 2 === 1 ? <mark key={idx}>{part}</mark> : <span key={idx}>{part}</span>,
  );
}

function formatTypeTag(docType: string): string {
  switch (docType.toLowerCase()) {
    case "pdf":
      return "PDF";
    case "docx":
    case "doc":
      return "Word";
    case "xlsx":
    case "xls":
      return "Excel";
    case "html":
      return "网页";
    default:
      return docType.toUpperCase();
  }
}

const PARSE_STATUS_TEXT: Record<string, string> = {
  unreadable_scan: "扫描版，建议直接查看原件",
  js_only: "需在官网页面查看",
  metadata_only: "仅收录标题与来源",
  failed: "暂无法显示正文",
};

export function ResultList({
  topicLabel,
  terms,
  totalCandidates,
  hits,
  loading,
  error,
  hasSynthesis,
  hasActiveFilters,
  selectMode,
  selectedDocId,
  checkedIds,
  onToggleSelectMode,
  onToggleChecked,
  onSelectDoc,
  onOpenDocId,
  onTriggerSynthesis,
  onSynthesizeChecked,
  onResetFilters,
  onRetrySearch,
}: ResultListProps) {
  const openHit = (hit: DocumentItem) => {
    const preferredTab =
      hit.doc_type === "pdf" && hit.parse_status === "unreadable_scan" && hit.file_preview_url
        ? "pdf"
        : "text";
    onSelectDoc(hit, preferredTab);
  };

  const handleRowClick = (e: MouseEvent<HTMLLIElement>, hit: DocumentItem) => {
    const target = e.target as HTMLElement | null;
    if (target?.closest("a, button, input, [role='checkbox']")) {
      return;
    }
    openHit(hit);
  };

  return (
    <div className="space-y-3">
      <div className="flex min-h-8 flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
        <div className="tabular-nums">
          {!loading && !error && totalCandidates > 0 ? (
            hasActiveFilters ? (
              <span>
                <span className="font-medium text-foreground">符合筛选的 {hits.length} 份</span>
                <span className="ml-2">
                  {topicLabel
                    ? `${topicLabel}共约 ${totalCandidates.toLocaleString()} 份`
                    : `共约 ${totalCandidates.toLocaleString()} 份候选`}
                </span>
              </span>
            ) : (
              <span>
                {topicLabel ? `${topicLabel}：共约 ` : "找到约 "}
                {totalCandidates.toLocaleString()} 份
                {totalCandidates > hits.length ? ` · 显示前 ${hits.length} 份` : ""}
              </span>
            )
          ) : loading ? (
            <span>{topicLabel ? `正在整理${topicLabel}…` : "正在查找校内文档…"}</span>
          ) : null}
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-1.5">
          {selectMode ? (
            <>
              <span className="font-medium text-foreground tabular-nums">
                已选 {checkedIds.length} 篇
              </span>
              <Button
                type="button"
                size="xs"
                disabled={checkedIds.length === 0}
                onClick={onSynthesizeChecked}
                className="h-auto min-h-7 rounded-full px-3 py-1 text-xs"
              >
                <Sparkles className="size-3" aria-hidden="true" />
                <span>汇总所选</span>
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="xs"
                onClick={onToggleSelectMode}
                className="h-auto min-h-7 rounded-full px-2.5 py-1 text-xs"
              >
                取消
              </Button>
            </>
          ) : !loading && !error && hits.length > 0 ? (
            <>
              <Button
                type="button"
                variant="ghost"
                size="xs"
                onClick={onToggleSelectMode}
                className="h-auto min-h-7 rounded-full px-2.5 py-1 text-xs font-normal text-muted-foreground hover:text-foreground"
              >
                多选汇总
              </Button>
              {!hasSynthesis ? (
                <Button
                  type="button"
                  variant="outline"
                  size="xs"
                  onClick={onTriggerSynthesis}
                  className="h-auto min-h-7 gap-1 rounded-full border-primary/30 bg-accent/50 px-3 py-1 text-xs font-normal text-primary hover:bg-accent"
                >
                  <Sparkles className="size-3" aria-hidden="true" />
                  <span>总结要点</span>
                </Button>
              ) : null}
            </>
          ) : null}
        </div>
      </div>

      {loading ? (
        <div className="divide-y divide-border/70" aria-busy="true">
          {[1, 2, 3, 4].map((n) => (
            <div key={n} className="space-y-2 py-4">
              <Skeleton className="h-4 w-2/3 bg-secondary" />
              <Skeleton className="h-3 w-5/12 bg-secondary" />
              <Skeleton className="h-3.5 w-11/12 bg-secondary" />
            </div>
          ))}
        </div>
      ) : null}

      {!loading && error ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
        >
          <div>
            <p className="font-medium">暂时无法获取搜索结果</p>
            <p className="mt-0.5 text-xs opacity-90">{error}</p>
          </div>
          {onRetrySearch ? (
            <Button
              type="button"
              variant="outline"
              size="xs"
              onClick={onRetrySearch}
              className="h-auto min-h-7 rounded-full px-3 py-1 text-xs text-foreground"
            >
              重试
            </Button>
          ) : null}
        </div>
      ) : null}

      {!loading && !error && hits.length === 0 ? (
        <div className="rounded-2xl border border-border bg-card p-6 text-center">
          <h2 className="text-base font-semibold text-balance text-foreground">没有找到符合条件的文档</h2>
          <p className="mt-1 mb-4 text-xs text-pretty text-muted-foreground">
            可以减少筛选条件，或换一个更简短的关键词试试。
          </p>
          {hasActiveFilters ? (
            <Button
              type="button"
              size="sm"
              onClick={onResetFilters}
              className="h-auto min-h-8 gap-1.5 rounded-full px-4 py-1.5 text-xs"
            >
              <RotateCcw className="size-3.5" aria-hidden="true" />
              <span>清除筛选</span>
            </Button>
          ) : null}
        </div>
      ) : null}

      {!loading && !error && hits.length > 0 ? (
        <ul className="divide-y divide-border/70">
          {hits.map((hit) => {
            const isSelected = selectedDocId === hit.doc_id;
            const isChecked = checkedIds.includes(hit.doc_id);
            const parseWarn = PARSE_STATUS_TEXT[hit.parse_status];
            const kindLabel = DOC_KIND_LABELS[hit.doc_kind] || hit.doc_kind;
            const children = hit.child_attachments || [];

            return (
              <li
                key={hit.row_key}
                onClick={(e) => handleRowClick(e, hit)}
                className={cn(
                  "cursor-pointer rounded-xl px-3.5 py-3.5 transition-colors",
                  isSelected ? "bg-accent/55 ring-1 ring-primary/25" : "hover:bg-muted/50",
                )}
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="flex min-w-0 flex-1 items-start gap-2">
                    {selectMode ? (
                      <Checkbox
                        checked={isChecked}
                        onCheckedChange={() => onToggleChecked(hit.doc_id)}
                        aria-label={`勾选《${hit.title}》`}
                        className="mt-1 shrink-0"
                      />
                    ) : null}
                    <Badge
                      variant="secondary"
                      className="mt-0.5 shrink-0 rounded-md px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground"
                    >
                      {formatTypeTag(hit.doc_type)}
                    </Badge>
                    {hit.has_deadline ? (
                      <Badge
                        variant="outline"
                        className="mt-0.5 shrink-0 rounded-md border-primary/35 bg-accent px-1.5 py-0.5 text-[10px] font-medium text-accent-foreground"
                        title="正文中包含明确报名或截止时间"
                      >
                        报
                      </Badge>
                    ) : null}
                    {hit.has_form ? (
                      <Badge
                        variant="secondary"
                        className="mt-0.5 shrink-0 rounded-md px-1.5 py-0.5 text-[10px] font-medium text-foreground"
                        title="包含或本身为可下载申请表或模板"
                      >
                        表
                      </Badge>
                    ) : null}
                    <button
                      type="button"
                      className="rounded-sm text-left text-[15px] leading-snug font-medium text-balance text-foreground outline-none hover:text-primary focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
                      aria-label={hit.title}
                      onClick={() => openHit(hit)}
                    >
                      {highlightTerms(hit.title, terms)}
                    </button>
                  </div>

                  {hit.file_download_url ? (
                    <Button
                      asChild
                      variant="outline"
                      size="xs"
                      className="h-auto min-h-7 shrink-0 rounded-full bg-background px-2.5 py-1 text-xs font-normal text-foreground"
                    >
                      <a
                        href={hit.file_download_url}
                        onClick={(e) => e.stopPropagation()}
                        title={`下载 ${hit.title}`}
                      >
                        <Download className="size-3" aria-hidden="true" />
                        <span>下载</span>
                      </a>
                    </Button>
                  ) : null}
                </div>

                <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground tabular-nums">
                  <span className="font-medium text-foreground/80">{hit.site_name}</span>
                  <span>·</span>
                  <span>{kindLabel}</span>
                  <span>·</span>
                  <span>{hit.published_at || "日期未注明"}</span>
                  {parseWarn ? <span>· {parseWarn}</span> : null}
                  {hit.newer_version ? (
                    <button
                      type="button"
                      onClick={() => onOpenDocId(hit.newer_version!.doc_id, "text")}
                      className="font-medium text-primary hover:underline"
                    >
                      有 {hit.newer_version.doc_year || "更新"} 新版
                    </button>
                  ) : null}
                </div>

                {hit.deadlines && hit.deadlines.length > 0 ? (
                  <p className="mt-1.5 flex items-center gap-1.5 text-xs font-medium text-foreground/90 tabular-nums">
                    <Clock className="size-3 shrink-0 text-primary" aria-hidden="true" />
                    <span className="truncate">{hit.deadlines[0]}</span>
                  </p>
                ) : null}

                {hit.snippet ? (
                  <p className="mt-1.5 line-clamp-2 text-pretty text-[13.5px] leading-relaxed text-muted-foreground">
                    {highlightTerms(hit.snippet, terms)}
                  </p>
                ) : null}

                {children.length > 0 ? (
                  <div
                    role="group"
                    className="mt-2 flex flex-wrap gap-1.5"
                    aria-label="页面附带文件"
                  >
                    {children.slice(0, 4).map((att) => (
                      <div
                        key={att.doc_id}
                        className="inline-flex max-w-full items-center gap-1.5 rounded-lg border border-border/80 bg-background px-2.5 py-1 text-xs"
                      >
                        <Paperclip className="size-3 shrink-0 text-muted-foreground" aria-hidden="true" />
                        <button
                          type="button"
                          onClick={() => onOpenDocId(att.doc_id, att.doc_type === "pdf" ? "pdf" : "text")}
                          title={att.title}
                          className="max-w-52 truncate text-left text-primary hover:underline"
                        >
                          {att.title}
                        </button>
                        <span className="shrink-0 text-[10px] uppercase text-muted-foreground">
                          {att.doc_type}
                        </span>
                        {att.has_local_file ? (
                          <a
                            href={`/api/files/${att.doc_id}?download=1`}
                            title={`下载 ${att.title}`}
                            aria-label={`下载 ${att.title}`}
                            className="shrink-0 text-muted-foreground hover:text-primary"
                          >
                            <Download className="size-3" aria-hidden="true" />
                          </a>
                        ) : null}
                      </div>
                    ))}
                    {children.length > 4 ? (
                      <button
                        type="button"
                        onClick={() => onSelectDoc(hit, "relations")}
                        className="inline-flex items-center gap-1 rounded-lg border border-border/80 bg-muted/60 px-2.5 py-1 text-xs text-muted-foreground hover:text-foreground"
                      >
                        <span>+{children.length - 4} 份文件</span>
                      </button>
                    ) : null}
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : null}
    </div>
  );
}
