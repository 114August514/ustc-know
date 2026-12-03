import { useEffect, useRef } from "react";
import type { ReactNode, RefObject } from "react";
import { ArrowLeft, Download, ExternalLink, FileWarning, Maximize2, Minimize2, X } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { DOC_KIND_LABELS, formatBytes } from "../api";
import type { DocumentItem, SynthesisCitation } from "../types";

export interface DocInspectorProps {
  doc: DocumentItem | null;
  loading: boolean;
  activeTab: "text" | "pdf" | "relations";
  focusMode: boolean;
  modalOverlayOpen?: boolean;
  canGoBack?: boolean;
  previousTitle?: string;
  activeCitation: SynthesisCitation | null;
  searchTerms: string[];
  onTabChange: (tab: "text" | "pdf" | "relations") => void;
  onToggleFocus: () => void;
  onGoBack?: () => void;
  onOpenDocId: (docId: string, preferredTab?: "text" | "pdf" | "relations") => void;
  onClose: () => void;
}

function renderBodyWithCitationAndTerms(
  rawBody: string,
  citation: SynthesisCitation | null,
  docId: string,
  terms: string[],
  citRef: RefObject<HTMLSpanElement>,
): ReactNode {
  const normBody = rawBody.replace(/\r\n/g, "\n");
  if (!normBody.trim()) {
    return null;
  }

  if (citation && citation.doc_id === docId && citation.quote) {
    let start = citation.char_start;
    let end = citation.char_end;
    const sliced = normBody.slice(start, end);
    if (!sliced || !sliced.includes(citation.quote.slice(0, 12))) {
      const idx = normBody.indexOf(citation.quote);
      if (idx >= 0) {
        start = idx;
        end = idx + citation.quote.length;
      } else {
        start = -1;
      }
    }
    if (start >= 0 && end > start) {
      return (
        <>
          <span>{normBody.slice(0, start)}</span>
          <span
            ref={citRef}
            className="my-1.5 inline-block rounded-lg bg-accent px-3 py-1.5 text-foreground ring-1 ring-primary/30"
            data-active-citation="true"
          >
            <span className="mr-1.5 inline-flex items-center rounded-full bg-primary px-2 py-0.5 font-sans text-[11px] font-medium text-primary-foreground">
              引用 [{citation.index}]
            </span>
            {normBody.slice(start, end)}
          </span>
          <span>{normBody.slice(end)}</span>
        </>
      );
    }
  }

  const cleanTerms = terms.filter((t) => t.trim().length > 0).slice(0, 8);
  if (cleanTerms.length === 0) return normBody;
  const escaped = cleanTerms.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const re = new RegExp(`(${escaped.join("|")})`, "gi");
  return normBody.split(re).map((part, idx) =>
    idx % 2 === 1 ? <mark key={idx}>{part}</mark> : <span key={idx}>{part}</span>,
  );
}

export function DocInspector({
  doc,
  loading,
  activeTab,
  focusMode,
  modalOverlayOpen = false,
  canGoBack = false,
  previousTitle,
  activeCitation,
  searchTerms,
  onTabChange,
  onToggleFocus,
  onGoBack,
  onOpenDocId,
  onClose,
}: DocInspectorProps) {
  const bodyScrollRef = useRef<HTMLDivElement | null>(null);
  const citRef = useRef<HTMLSpanElement | null>(null);

  const canPreviewPdf = Boolean(doc && doc.doc_type === "pdf" && doc.file_preview_url);
  const relCount =
    (doc?.parent_doc ? 1 : 0) +
    (doc?.child_attachments?.length || 0) +
    (doc?.sibling_attachments?.length || 0) +
    (doc?.related_docs?.length || 0);

  const effectiveTab: "text" | "pdf" | "relations" =
    activeTab === "pdf" && !canPreviewPdf
      ? "text"
      : activeTab === "relations" && relCount === 0
        ? "text"
        : activeTab;

  useEffect(() => {
    if (
      loading ||
      effectiveTab !== "text" ||
      !activeCitation ||
      !doc ||
      activeCitation.doc_id !== doc.doc_id
    ) {
      return;
    }
    let raf2 = 0;
    const raf1 = window.requestAnimationFrame(() => {
      raf2 = window.requestAnimationFrame(() => {
        const container = bodyScrollRef.current;
        const target = citRef.current;
        if (container && target) {
          const containerRect = container.getBoundingClientRect();
          const targetRect = target.getBoundingClientRect();
          const topOffset = Math.min(96, containerRect.height * 0.25);
          const nextTop = container.scrollTop + (targetRect.top - containerRect.top) - topOffset;
          container.scrollTo({
            top: Math.max(0, nextTop),
            behavior: "auto",
          });
        }
      });
    });
    return () => {
      window.cancelAnimationFrame(raf1);
      if (raf2) window.cancelAnimationFrame(raf2);
    };
  }, [loading, effectiveTab, activeCitation, doc]);

  if (!doc && !loading) {
    return null;
  }

  const showTabs = canPreviewPdf || relCount > 0;

  return (
    <aside
      className="flex h-full min-h-0 w-full flex-1 flex-col overflow-hidden bg-background md:bg-muted md:p-3"
      aria-label="文档阅读器"
    >
      <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden bg-background md:rounded-xl md:border md:border-border md:shadow-xs">
        {loading && !doc ? (
          <div className="flex-1 space-y-3 p-5" aria-busy="true">
            <Skeleton className="h-6 w-4/5" />
            <Skeleton className="h-4 w-1/2" />
            <Skeleton className="mt-4 h-56 w-full" />
          </div>
        ) : doc ? (
          <>
            <div className="shrink-0 border-b border-border/70 px-4 py-3">
              {canGoBack && onGoBack ? (
                <div className="mb-1.5">
                  <Button
                    type="button"
                    variant="ghost"
                    size="xs"
                    onClick={onGoBack}
                    title={previousTitle ? `返回：${previousTitle}` : "返回上一篇"}
                    className="h-auto min-h-6 gap-1 rounded-full px-2 py-0.5 text-xs text-muted-foreground hover:text-foreground"
                  >
                    <ArrowLeft className="size-3.5" aria-hidden="true" />
                    <span>返回上一篇</span>
                  </Button>
                </div>
              ) : null}

              <div className="flex items-start justify-between gap-3">
                <h2 className="text-base leading-snug font-semibold text-balance text-foreground">
                  {doc.title}
                </h2>
                <div className="flex shrink-0 items-center gap-1">
                  <Button
                    type="button"
                    variant="ghost"
                    size="xs"
                    className="hidden h-auto min-h-7 rounded-full px-2.5 py-1 text-xs text-muted-foreground hover:text-foreground lg:inline-flex"
                    onClick={onToggleFocus}
                    title={focusMode ? "恢复分栏视图" : "展开全宽专注阅读"}
                  >
                    {focusMode ? (
                      <Minimize2 className="size-3.5" aria-hidden="true" />
                    ) : (
                      <Maximize2 className="size-3.5" aria-hidden="true" />
                    )}
                    <span>{focusMode ? "分栏" : "全宽"}</span>
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="xs"
                    onClick={onClose}
                    title="关闭阅读"
                    className="h-auto min-h-7 rounded-full px-2.5 py-1 text-xs text-muted-foreground hover:text-foreground"
                  >
                    <X className="size-3.5" aria-hidden="true" />
                    <span className="hidden lg:inline">关闭</span>
                    <span className="lg:hidden">返回列表</span>
                  </Button>
                </div>
              </div>

              <p className="mt-1 text-xs text-muted-foreground tabular-nums">
                {doc.site_name} · {DOC_KIND_LABELS[doc.doc_kind] || doc.doc_kind} · 发布于{" "}
                {doc.published_at || "未注明"}
                {doc.file_size > 0 ? ` · ${formatBytes(doc.file_size)}` : ""}
              </p>

              <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
                {showTabs ? (
                  <Tabs
                    value={effectiveTab}
                    onValueChange={(v) => onTabChange(v as "text" | "pdf" | "relations")}
                  >
                    <TabsList className="h-auto min-h-8 flex-wrap rounded-full bg-muted p-0.5">
                      {canPreviewPdf ? (
                        <>
                          <TabsTrigger value="pdf" className="h-auto min-h-7 rounded-full px-3 py-1 text-xs">
                            PDF 原件
                          </TabsTrigger>
                          <TabsTrigger value="text" className="h-auto min-h-7 rounded-full px-3 py-1 text-xs">
                            纯文本
                          </TabsTrigger>
                        </>
                      ) : (
                        <TabsTrigger value="text" className="h-auto min-h-7 rounded-full px-3 py-1 text-xs">
                          正文
                        </TabsTrigger>
                      )}
                      {relCount > 0 ? (
                        <TabsTrigger
                          value="relations"
                          className="h-auto min-h-7 rounded-full px-3 py-1 text-xs tabular-nums"
                        >
                          附件与相关 ({relCount})
                        </TabsTrigger>
                      ) : null}
                    </TabsList>
                  </Tabs>
                ) : (
                  <div />
                )}

                <div className="flex items-center gap-1.5">
                  {doc.file_download_url ? (
                    <Button
                      asChild
                      variant="outline"
                      size="xs"
                      className="h-auto min-h-7 rounded-full border-primary/35 bg-accent/60 px-3 py-1 text-xs text-accent-foreground hover:bg-accent"
                    >
                      <a href={doc.file_download_url}>
                        <Download className="size-3" aria-hidden="true" />
                        <span>下载原件</span>
                      </a>
                    </Button>
                  ) : null}
                  <Button
                    asChild
                    variant="outline"
                    size="xs"
                    className="h-auto min-h-7 rounded-full px-3 py-1 text-xs"
                  >
                    <a href={doc.url} target="_blank" rel="noreferrer">
                      <ExternalLink className="size-3" aria-hidden="true" />
                      <span>查看官网</span>
                    </a>
                  </Button>
                </div>
              </div>
            </div>

            <div
              ref={bodyScrollRef}
              className={`min-h-0 flex-1 ${
                effectiveTab === "pdf" && canPreviewPdf
                  ? "flex flex-col overflow-hidden p-0"
                  : "overflow-y-auto overflow-x-hidden px-4 py-4 sm:px-5"
              }`}
            >
              {doc.newer_version ? (
                <div
                  className={`rounded-xl border border-primary/25 bg-accent/45 px-3.5 py-2 text-xs text-foreground ${
                    effectiveTab === "pdf" && canPreviewPdf ? "mx-4 my-2 shrink-0" : "mb-3"
                  }`}
                >
                  这份文档有更新版本：<strong>{doc.newer_version.title}</strong>（
                  <span className="tabular-nums">
                    {doc.newer_version.published_at || doc.newer_version.doc_year}
                  </span>
                  ）{" "}
                  <button
                    type="button"
                    className="font-medium text-primary hover:underline"
                    onClick={() => onOpenDocId(doc.newer_version!.doc_id, "text")}
                  >
                    查看新版 →
                  </button>
                </div>
              ) : null}

              {effectiveTab === "text" ? (
                <>
                  {doc.parse_note ? (
                    <div
                      className={`mb-3 flex items-start gap-2 rounded-xl border px-3 py-2 text-xs ${
                        doc.parse_status !== "partial"
                          ? "border-border bg-muted/50 text-foreground"
                          : "border-primary/25 bg-accent/40 text-foreground"
                      }`}
                    >
                      <FileWarning className="mt-0.5 size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
                      <span>{doc.parse_note}</span>
                    </div>
                  ) : null}

                  {doc.content_text?.trim() ? (
                    <div className="mx-auto max-w-[42em] break-words [overflow-wrap:anywhere] font-sans text-[15px] leading-[1.85] text-pretty whitespace-pre-wrap text-foreground">
                      {renderBodyWithCitationAndTerms(
                        doc.content_text,
                        activeCitation,
                        doc.doc_id,
                        searchTerms,
                        citRef,
                      )}
                    </div>
                  ) : (
                    <div className="space-y-3 rounded-xl bg-muted/45 p-4 text-sm text-muted-foreground">
                      <p>这份文件暂不支持文本阅读，可以直接查看原件或前往官网打开。</p>
                      <div className="flex flex-wrap gap-2">
                        {canPreviewPdf ? (
                          <Button
                            type="button"
                            size="xs"
                            onClick={() => onTabChange("pdf")}
                            className="h-auto min-h-7 rounded-full px-3 py-1 text-xs"
                          >
                            查看 PDF 原件
                          </Button>
                        ) : null}
                        {doc.file_download_url ? (
                          <Button
                            asChild
                            variant="outline"
                            size="xs"
                            className="h-auto min-h-7 rounded-full px-3 py-1 text-xs"
                          >
                            <a href={doc.file_download_url}>
                              <Download className="size-3" aria-hidden="true" />
                              <span>下载原件</span>
                            </a>
                          </Button>
                        ) : null}
                        <Button
                          asChild
                          variant="outline"
                          size="xs"
                          className="h-auto min-h-7 rounded-full px-3 py-1 text-xs"
                        >
                          <a href={doc.url} target="_blank" rel="noreferrer">
                            <ExternalLink className="size-3" aria-hidden="true" />
                            <span>前往官网</span>
                          </a>
                        </Button>
                      </div>
                    </div>
                  )}
                </>
              ) : null}

              {effectiveTab === "pdf" && canPreviewPdf && doc.file_preview_url ? (
                modalOverlayOpen ? (
                  <div className="flex flex-1 items-center justify-center bg-muted/35 p-6 text-xs text-muted-foreground">
                    弹窗打开中，PDF 预览已暂停显示，关闭弹窗后自动恢复。
                  </div>
                ) : (
                  <iframe
                    src={`${doc.file_preview_url}#navpanes=0&view=FitH`}
                    title={`PDF 预览：${doc.title}`}
                    className="h-full w-full flex-1 border-0"
                  />
                )
              ) : null}

              {effectiveTab === "relations" ? (
                <div className="space-y-4">
                  {doc.parent_doc ? (
                    <section className="space-y-1.5">
                      <h4 className="text-xs font-semibold text-muted-foreground">所属通知</h4>
                      <div className="rounded-xl border border-border bg-muted/30 px-3 py-2">
                        <div className="flex items-center justify-between gap-2 text-xs">
                          <button
                            type="button"
                            className="text-left font-medium text-primary hover:underline"
                            onClick={() => onOpenDocId(doc.parent_doc!.doc_id, "text")}
                          >
                            {doc.parent_doc.title}
                          </button>
                          <span className="shrink-0 text-muted-foreground tabular-nums">
                            {doc.parent_doc.published_at || "日期未注明"}
                          </span>
                        </div>
                      </div>
                    </section>
                  ) : null}

                  {doc.child_attachments.length > 0 ? (
                    <section className="space-y-1.5">
                      <h4 className="text-xs font-semibold text-muted-foreground">
                        附带文件 ({doc.child_attachments.length})
                      </h4>
                      <ul className="divide-y divide-border rounded-xl border border-border">
                        {doc.child_attachments.map((att) => (
                          <li key={att.doc_id} className="flex items-center justify-between gap-2 px-3 py-2 text-xs">
                            <button
                              type="button"
                              className="text-left font-medium text-primary hover:underline"
                              onClick={() => onOpenDocId(att.doc_id, att.doc_type === "pdf" ? "pdf" : "text")}
                            >
                              <Badge variant="outline" className="mr-1.5 px-1.5 py-0 font-mono text-[10px] uppercase">
                                {att.doc_type}
                              </Badge>
                              {att.title}
                            </button>
                            {att.has_local_file ? (
                              <a
                                href={`/api/files/${att.doc_id}?download=1`}
                                className="shrink-0 text-muted-foreground hover:text-primary"
                              >
                                下载
                              </a>
                            ) : null}
                          </li>
                        ))}
                      </ul>
                    </section>
                  ) : null}

                  {doc.sibling_attachments.length > 0 ? (
                    <section className="space-y-1.5">
                      <h4 className="text-xs font-semibold text-muted-foreground">
                        同份通知的其他文件 ({doc.sibling_attachments.length})
                      </h4>
                      <ul className="divide-y divide-border rounded-xl border border-border">
                        {doc.sibling_attachments.map((att) => (
                          <li key={att.doc_id} className="flex items-center justify-between gap-2 px-3 py-2 text-xs">
                            <button
                              type="button"
                              className="text-left font-medium text-primary hover:underline"
                              onClick={() => onOpenDocId(att.doc_id, att.doc_type === "pdf" ? "pdf" : "text")}
                            >
                              <Badge variant="outline" className="mr-1.5 px-1.5 py-0 font-mono text-[10px] uppercase">
                                {att.doc_type}
                              </Badge>
                              {att.title}
                            </button>
                            {att.has_local_file ? (
                              <a
                                href={`/api/files/${att.doc_id}?download=1`}
                                className="shrink-0 text-muted-foreground hover:text-primary"
                              >
                                下载
                              </a>
                            ) : null}
                          </li>
                        ))}
                      </ul>
                    </section>
                  ) : null}

                  {doc.related_docs.length > 0 ? (
                    <section className="space-y-1.5">
                      <Separator />
                      <h4 className="pt-1 text-xs font-semibold text-muted-foreground">相关文档</h4>
                      <ul className="divide-y divide-border rounded-xl border border-border">
                        {doc.related_docs.map((rel) => (
                          <li key={rel.doc_id} className="flex items-center justify-between gap-2 px-3 py-2 text-xs">
                            <button
                              type="button"
                              className="min-w-0 text-left font-medium text-primary hover:underline"
                              onClick={() => onOpenDocId(rel.doc_id, "text")}
                            >
                              {rel.title}
                            </button>
                            <div className="flex shrink-0 items-center gap-1.5 whitespace-nowrap text-muted-foreground tabular-nums">
                              <span>
                                {rel.site_name} · {rel.published_at || rel.doc_year || "日期未注明"}
                              </span>
                              {rel.is_newer ? (
                                <Badge variant="secondary" className="px-1.5 py-0 text-[10px] font-normal">
                                  较新
                                </Badge>
                              ) : null}
                            </div>
                          </li>
                        ))}
                      </ul>
                    </section>
                  ) : null}
                </div>
              ) : null}
            </div>

            <footer
              className="flex shrink-0 items-center justify-between gap-2 border-t border-border/70 bg-muted/35 px-4 py-2 text-xs text-muted-foreground tabular-nums"
              aria-label="文档来源信息"
            >
              <span className="truncate">
                来源：{doc.site_name} · 收录于 {doc.collected_at.slice(0, 10)}
              </span>
            </footer>
          </>
        ) : null}
      </div>
    </aside>
  );
}
