import { useEffect, useState, type ReactNode } from "react";
import { AlertCircle, Clock, Download, FileText, Sparkles, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { HoverCard, HoverCardContent, HoverCardTrigger } from "@/components/ui/hover-card";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import type { SynthesisCitation, SynthesisResponse } from "../types";

export interface SynthesisPanelProps {
  data: SynthesisResponse | null;
  loading: boolean;
  error: string | null;
  heading?: string;
  llmConfigured: boolean;
  activeCitationIndex: number | null;
  onSelectCitation: (citation: SynthesisCitation) => void;
  onOpenDocId: (docId: string, preferredTab?: "text" | "pdf" | "relations") => void;
  onRetryWithLlm: () => void;
  onClose: () => void;
}

function renderInlineCitations(
  text: string,
  citationByIndex: Map<number, SynthesisCitation>,
  activeCitationIndex: number | null,
  onSelectCitation: (cit: SynthesisCitation) => void,
): ReactNode[] {
  const cleaned = text.replace(/\*\*\s*(\[\d+\])\s*\*\*/g, "$1");
  const parts = cleaned.split(/(\[\d+\])/g);
  return parts.map((part, idx) => {
    const match = part.match(/^\[(\d+)\]$/);
    if (match) {
      const citIdx = Number(match[1]);
      const cit = citationByIndex.get(citIdx);
      if (cit) {
        const isActive = activeCitationIndex === citIdx;
        return (
          <HoverCard key={`${idx}-${citIdx}`} openDelay={120} closeDelay={60}>
            <HoverCardTrigger asChild>
              <Button
                type="button"
                size="xs"
                variant={isActive ? "default" : "secondary"}
                onClick={() => onSelectCitation(cit)}
                className={cn(
                  "mx-0.5 h-auto min-h-6 min-w-6 rounded-full px-2 py-0.5 align-baseline text-[11px] font-normal tabular-nums transition-colors",
                  isActive
                    ? "bg-primary text-primary-foreground"
                    : "bg-background text-muted-foreground hover:bg-primary hover:text-primary-foreground",
                )}
                aria-label={`查看引用 [${citIdx}]：${cit.title}`}
              >
                {citIdx}
              </Button>
            </HoverCardTrigger>
            <HoverCardContent
              side="bottom"
              align="start"
              sideOffset={6}
              className="w-80 space-y-1.5 rounded-xl p-3.5 text-left"
            >
              <p className="text-xs font-semibold leading-snug text-foreground">{cit.title}</p>
              <p className="text-[11px] text-muted-foreground">
                {cit.site_name} ·{" "}
                <span className="tabular-nums">{cit.published_at || "日期未注明"}</span>
              </p>
              <p className="rounded-lg bg-muted/60 px-2.5 py-2 text-xs leading-relaxed text-pretty text-foreground">
                {cit.quote}
              </p>
            </HoverCardContent>
          </HoverCard>
        );
      }
    }
    const boldSplit = part.split(/\*\*([^*]+)\*\*/g);
    return boldSplit.map((seg, bIdx) =>
      bIdx % 2 === 1 ? (
        <strong key={`${idx}-b-${bIdx}`} className="font-semibold text-foreground">
          {seg}
        </strong>
      ) : (
        <span key={`${idx}-t-${bIdx}`}>{seg}</span>
      ),
    );
  });
}

function renderLlmMarkdown(
  markdown: string,
  citationByIndex: Map<number, SynthesisCitation>,
  activeCitationIndex: number | null,
  onSelectCitation: (cit: SynthesisCitation) => void,
): ReactNode[] {
  const lines = markdown
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l !== "" && !l.startsWith("### "));

  const blocks: ReactNode[] = [];
  let bullets: string[] = [];

  const flushBullets = () => {
    if (bullets.length === 0) return;
    blocks.push(
      <ul key={`ul-${blocks.length}`} className="list-disc space-y-1.5 pl-5 text-[14.5px] leading-[1.75]">
        {bullets.map((item, idx) => (
          <li key={idx} className="text-pretty">
            {renderInlineCitations(item, citationByIndex, activeCitationIndex, onSelectCitation)}
          </li>
        ))}
      </ul>,
    );
    bullets = [];
  };

  for (const line of lines) {
    if (line.startsWith("- ")) {
      bullets.push(line.slice(2));
      continue;
    }
    flushBullets();
    if (line.startsWith("> ")) {
      blocks.push(
        <p
          key={`q-${blocks.length}`}
          className="rounded-lg bg-background/80 px-3 py-2 text-xs leading-relaxed text-muted-foreground"
        >
          {line.slice(2)}
        </p>,
      );
      continue;
    }
    blocks.push(
      <p key={`p-${blocks.length}`} className="text-pretty text-[14.5px] leading-[1.75] text-foreground">
        {renderInlineCitations(line, citationByIndex, activeCitationIndex, onSelectCitation)}
      </p>,
    );
  }
  flushBullets();
  return blocks;
}

export function SynthesisPanel({
  data,
  loading,
  error,
  heading = "要点整理",
  llmConfigured,
  activeCitationIndex,
  onSelectCitation,
  onOpenDocId,
  onRetryWithLlm,
  onClose,
}: SynthesisPanelProps) {
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    setExpanded(false);
  }, [data]);

  if (!loading && !error && !data) {
    return null;
  }

  const citationByIndex = new Map<number, SynthesisCitation>();
  if (data) {
    for (const cit of data.citations) {
      citationByIndex.set(cit.index, cit);
    }
  }
  const visibleCitations = data ? (expanded ? data.citations : data.citations.slice(0, 3)) : [];

  const structured =
    data &&
    (data.highlights.deadlines.length > 0 ||
      data.highlights.contacts.length > 0 ||
      data.related_forms.length > 0 ||
      data.newer_version_alerts.length > 0);

  return (
    <section
      aria-label={heading}
      className="rounded-2xl border border-primary/15 bg-accent/25 px-4 py-3.5 sm:px-5 sm:py-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <Sparkles className="size-4 shrink-0 text-primary" aria-hidden="true" />
          <h3 className="text-sm font-semibold text-foreground">{heading}</h3>
          {data ? (
            <span className="text-xs text-muted-foreground tabular-nums">
              {data.mode_used === "ustc_llm"
                ? `AI 整理 · 基于 ${data.citations.length} 份原文`
                : `摘自 ${data.citations.length} 份校内原文`}
            </span>
          ) : null}
        </div>

        <div className="flex shrink-0 items-center gap-1">
          {data && llmConfigured && data.mode_used !== "ustc_llm" && data.citations.length > 0 ? (
            <Button
              type="button"
              variant="outline"
              size="xs"
              onClick={onRetryWithLlm}
              disabled={loading}
              className="h-auto min-h-7 rounded-full bg-background px-3 py-1 text-xs font-normal"
              title="仅将下方摘录的原文片段发送至中科大词元计划接口重整"
            >
              <Sparkles className="size-3 text-primary" aria-hidden="true" />
              <span>AI 深度梳理</span>
            </Button>
          ) : null}
          <Button
            type="button"
            variant="ghost"
            size="xs"
            onClick={onClose}
            aria-label="收起要点整理"
            className="h-auto min-h-7 gap-1 rounded-full px-2.5 py-1 text-xs text-muted-foreground hover:text-foreground"
          >
            <X className="size-3.5" aria-hidden="true" />
            <span>收起</span>
          </Button>
        </div>
      </div>

      <div className="space-y-3">
        {loading ? (
          <div className="space-y-2" aria-busy="true">
            <Skeleton className="h-3.5 w-[86%]" />
            <Skeleton className="h-3.5 w-[74%]" />
            <Skeleton className="h-3.5 w-[62%]" />
          </div>
        ) : null}

        {error ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-xl border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive"
          >
            <AlertCircle className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
            <span>要点整理失败：{error}</span>
          </div>
        ) : null}

        {!loading && data ? (
          <>
            {data.fallback_reason ? (
              <div className="rounded-xl bg-background/75 px-3 py-2 text-xs text-muted-foreground">
                {data.fallback_reason}
              </div>
            ) : null}

            {data.low_relevance_warning ? (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-xl border border-destructive/25 bg-destructive/5 px-3 py-2 text-xs text-destructive"
              >
                <AlertCircle className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                <span>{data.low_relevance_warning}</span>
              </div>
            ) : null}

            {data.mode_used === "ustc_llm" ? (
              <div className="space-y-2">
                {renderLlmMarkdown(
                  data.answer_markdown,
                  citationByIndex,
                  activeCitationIndex,
                  onSelectCitation,
                )}
              </div>
            ) : data.citations.length > 0 ? (
              <div className="space-y-2.5">
                <ol className="space-y-2.5">
                  {visibleCitations.map((cit) => {
                    const isActive = activeCitationIndex === cit.index;
                    return (
                      <li key={`${cit.index}-${cit.doc_id}`} className="space-y-1">
                        <div className="flex items-start gap-2">
                          <Button
                            type="button"
                            size="xs"
                            variant={isActive ? "default" : "secondary"}
                            onClick={() => onSelectCitation(cit)}
                            className={cn(
                              "mt-0.5 h-auto min-h-6 min-w-6 shrink-0 rounded-full px-2 py-0.5 text-[11px] font-normal tabular-nums",
                              isActive
                                ? "bg-primary text-primary-foreground"
                                : "bg-background text-muted-foreground hover:bg-primary hover:text-primary-foreground",
                            )}
                            aria-label={`查看引用 [${cit.index}]：${cit.title}`}
                          >
                            {cit.index}
                          </Button>
                          <div className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-2 gap-y-0.5">
                            <button
                              type="button"
                              onClick={() => onSelectCitation(cit)}
                              className="min-w-0 text-left text-sm font-medium text-balance text-foreground hover:text-primary hover:underline"
                            >
                              {cit.title}
                            </button>
                            <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
                              {cit.site_name} · {cit.published_at || "日期未注明"}
                            </span>
                          </div>
                        </div>
                        <p className="ml-8 border-l-2 border-primary/25 pl-3 font-serif text-[14px] leading-[1.75] text-pretty text-foreground/90">
                          {cit.quote}
                        </p>
                      </li>
                    );
                  })}
                </ol>
                {data.citations.length > 3 ? (
                  <Button
                    type="button"
                    variant="ghost"
                    size="xs"
                    aria-expanded={expanded}
                    onClick={() => setExpanded((v) => !v)}
                    className="h-auto min-h-7 rounded-full px-2.5 py-1 text-xs font-normal text-primary hover:bg-accent"
                  >
                    {expanded ? "收起部分引用" : `展开其余 ${data.citations.length - 3} 条`}
                  </Button>
                ) : null}
              </div>
            ) : (
              <p className="text-xs text-muted-foreground">
                当前结果中暂未找到可直接摘录的正文片段，请直接浏览下方文档列表。
              </p>
            )}

            {structured ? (
              <div className="space-y-2.5 border-t border-border/60 pt-3 text-xs">
                {data.highlights.deadlines.length > 0 || data.highlights.contacts.length > 0 ? (
                  <div className="space-y-1">
                    <h4 className="flex items-center gap-1.5 font-medium text-foreground">
                      <Clock className="size-3.5 text-muted-foreground" aria-hidden="true" />
                      <span>时间与联系方式</span>
                    </h4>
                    <ul className="space-y-1 pl-5 text-muted-foreground">
                      {data.highlights.deadlines.map((deadline, idx) => (
                        <li key={`dl-${idx}`}>
                          <span className="text-foreground">{deadline.text}</span>
                          <button
                            type="button"
                            onClick={() => onOpenDocId(deadline.doc_id, "text")}
                            className="ml-2 font-medium text-primary hover:underline"
                          >
                            查看出处
                          </button>
                        </li>
                      ))}
                      {data.highlights.contacts.map((contact, idx) => (
                        <li key={`ct-${idx}`}>
                          <span className="font-mono text-foreground">{contact.text}</span>
                          <span className="ml-1.5 text-muted-foreground">
                            （{contact.title.slice(0, 20)}）
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}

                {data.related_forms.length > 0 ? (
                  <div className="space-y-1.5">
                    <h4 className="flex items-center gap-1.5 font-medium text-foreground">
                      <FileText className="size-3.5 text-muted-foreground" aria-hidden="true" />
                      <span>相关表格与附件</span>
                    </h4>
                    <div className="flex flex-wrap gap-1.5 pl-5">
                      {data.related_forms.slice(0, 5).map((form) => (
                        <div
                          key={form.doc_id}
                          className="inline-flex max-w-full items-center gap-1.5 rounded-lg border border-border/80 bg-background px-2.5 py-1"
                        >
                          <button
                            type="button"
                            onClick={() =>
                              onOpenDocId(form.doc_id, form.doc_type === "pdf" ? "pdf" : "text")
                            }
                            className="max-w-60 truncate text-left text-primary hover:underline"
                            title={form.title}
                          >
                            {form.title}
                          </button>
                          <span className="shrink-0 text-[10px] uppercase text-muted-foreground">
                            {form.doc_type}
                          </span>
                          {form.has_local_file ? (
                            <a
                              href={`/api/files/${form.doc_id}?download=1`}
                              title={`下载 ${form.title}`}
                              aria-label={`下载 ${form.title}`}
                              className="shrink-0 text-muted-foreground hover:text-primary"
                            >
                              <Download className="size-3" aria-hidden="true" />
                            </a>
                          ) : null}
                        </div>
                      ))}
                    </div>
                  </div>
                ) : null}

                {data.newer_version_alerts.length > 0 ? (
                  <div className="space-y-1">
                    <h4 className="font-medium text-foreground">版本提醒</h4>
                    <ul className="space-y-1 pl-5 text-muted-foreground">
                      {data.newer_version_alerts.map((alert) => (
                        <li key={alert.newer_doc.doc_id}>
                          <span>《{alert.older_title.slice(0, 24)}》已有更新版本：</span>
                          <button
                            type="button"
                            onClick={() => onOpenDocId(alert.newer_doc.doc_id, "text")}
                            className="font-medium text-primary hover:underline"
                          >
                            {alert.newer_doc.title}（
                            <span className="tabular-nums">
                              {alert.newer_doc.published_at || alert.newer_doc.doc_year}
                            </span>
                            ）
                          </button>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </div>
            ) : null}
          </>
        ) : null}
      </div>
    </section>
  );
}
