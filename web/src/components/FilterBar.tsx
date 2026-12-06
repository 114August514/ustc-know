import { useState } from "react";
import { Building2, CalendarClock, ChevronDown, FileType2, Paperclip, RotateCcw, Tag } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { ScrollArea } from "@/components/ui/scroll-area";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { cn } from "@/lib/utils";
import { DOC_KIND_LABELS, FEED_TOPIC_OPTIONS } from "../api";
import type { CorpusStats, FeedTopic, SearchFilters, SourceItem } from "../types";

export interface FilterBarProps {
  filters: SearchFilters;
  stats: CorpusStats | null;
  sources: SourceItem[];
  activeCount: number;
  activeTopic?: FeedTopic | null;
  onSelectTopic?: (topic: FeedTopic) => void;
  onUpdateFilter: <K extends keyof SearchFilters>(key: K, value: SearchFilters[K]) => void;
  onClearAll: () => void;
}

export function FilterBar({
  filters,
  stats,
  sources,
  activeCount,
  activeTopic,
  onSelectTopic,
  onUpdateFilter,
  onClearAll,
}: FilterBarProps) {
  const [kindOpen, setKindOpen] = useState(false);
  const [typeOpen, setTypeOpen] = useState(false);
  const [siteOpen, setSiteOpen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [siteSearch, setSiteSearch] = useState("");

  const kindCounts = stats?.doc_kind_counts || {};
  const typeCounts = stats?.doc_type_counts || {};
  const sortedSites = sources.toSorted((a, b) => b.total_docs - a.total_docs);
  const filteredSites = siteSearch.trim()
    ? sortedSites.filter(
        (s) =>
          s.site_name.toLowerCase().includes(siteSearch.trim().toLowerCase()) ||
          s.site_id.toLowerCase().includes(siteSearch.trim().toLowerCase()),
      )
    : sortedSites;

  const activeSiteName = sortedSites.find((s) => s.site_id === filters.site_id)?.site_name;

  const formatOptions = [
    { key: "pdf", label: "PDF 文件", count: typeCounts.pdf || 0 },
    {
      key: "docx,doc",
      label: "Word 文档",
      count: (typeCounts.docx || 0) + (typeCounts.doc || 0),
    },
    {
      key: "xlsx,xls",
      label: "Excel 表格",
      count: (typeCounts.xlsx || 0) + (typeCounts.xls || 0),
    },
    { key: "html", label: "校内网页", count: typeCounts.html || 0 },
  ];

  const activeFormatLabel = formatOptions.find((f) => f.key === filters.doc_type)?.label;
  const hasMoreActive =
    Boolean(filters.year.trim()) || filters.sort_by === "newest" || filters.opportunity_only;

  return (
    <div className="space-y-2">
      {onSelectTopic ? (
        <div
          role="group"
          aria-label="专题场景切换"
          className="-mx-4 flex flex-nowrap items-center gap-1.5 overflow-x-auto px-4 pb-0.5 [scrollbar-width:none] md:mx-0 md:flex-wrap md:px-0 [&::-webkit-scrollbar]:hidden"
        >
          {FEED_TOPIC_OPTIONS.map((opt) => {
            const active = activeTopic === opt.key;
            return (
              <Button
                key={opt.key}
                type="button"
                variant="outline"
                size="xs"
                aria-pressed={active}
                onClick={(e) => {
                  e.currentTarget.scrollIntoView({ block: "nearest", inline: "nearest" });
                  onSelectTopic(opt.key);
                }}
                className={cn(
                  "h-auto min-h-7 shrink-0 rounded-full px-2.5 py-1 text-xs shadow-none",
                  active
                    ? "border-primary/40 bg-accent font-medium text-accent-foreground hover:bg-accent"
                    : "font-normal text-muted-foreground hover:text-foreground",
                )}
              >
                {opt.shortLabel}
              </Button>
            );
          })}
        </div>
      ) : null}

      <div
        role="group"
        className="-mx-4 flex flex-nowrap items-center gap-1.5 overflow-x-auto px-4 [scrollbar-width:none] md:mx-0 md:flex-wrap md:px-0 [&::-webkit-scrollbar]:hidden"
        aria-label="筛选与排序"
      >
      <Popover open={kindOpen} onOpenChange={setKindOpen}>
        <PopoverTrigger asChild>
          <Button
            type="button"
            variant="outline"
            size="xs"
            className={cn(
              "h-auto min-h-7 shrink-0 gap-1 rounded-full px-2.5 py-1 text-xs font-normal shadow-none",
              filters.doc_kind
                ? "border-primary/40 bg-accent text-accent-foreground hover:bg-accent"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            <Tag className="size-3" aria-hidden="true" />
            <span>{filters.doc_kind ? DOC_KIND_LABELS[filters.doc_kind] || filters.doc_kind : "类型"}</span>
            <ChevronDown className="size-3 opacity-60" aria-hidden="true" />
          </Button>
        </PopoverTrigger>
        <PopoverContent align="start" className="w-56 p-1.5">
          <button
            type="button"
            onClick={() => {
              onUpdateFilter("doc_kind", "");
              setKindOpen(false);
            }}
            className={cn(
              "flex w-full items-center justify-between rounded-md px-2.5 py-1.5 text-left text-xs transition-colors hover:bg-muted",
              !filters.doc_kind ? "bg-accent font-medium text-accent-foreground" : "text-foreground",
            )}
          >
            <span>全部类型</span>
          </button>
          {Object.entries(DOC_KIND_LABELS)
            .filter(([k]) => k !== "general")
            .map(([key, label]) => {
              const active = filters.doc_kind === key;
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => {
                    onUpdateFilter("doc_kind", active ? "" : key);
                    setKindOpen(false);
                  }}
                  className={cn(
                    "flex w-full items-center justify-between rounded-md px-2.5 py-1.5 text-left text-xs transition-colors hover:bg-muted",
                    active ? "bg-accent font-medium text-accent-foreground" : "text-foreground",
                  )}
                >
                  <span>{label}</span>
                  <span className="text-muted-foreground tabular-nums">{kindCounts[key] ?? "-"}</span>
                </button>
              );
            })}
        </PopoverContent>
      </Popover>

      <Popover open={typeOpen} onOpenChange={setTypeOpen}>
        <PopoverTrigger asChild>
          <Button
            type="button"
            variant="outline"
            size="xs"
            className={cn(
              "h-auto min-h-7 shrink-0 gap-1 rounded-full px-2.5 py-1 text-xs font-normal shadow-none",
              filters.doc_type
                ? "border-primary/40 bg-accent text-accent-foreground hover:bg-accent"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            <FileType2 className="size-3" aria-hidden="true" />
            <span>{activeFormatLabel || "格式"}</span>
            <ChevronDown className="size-3 opacity-60" aria-hidden="true" />
          </Button>
        </PopoverTrigger>
        <PopoverContent align="start" className="w-56 p-1.5">
          <button
            type="button"
            onClick={() => {
              onUpdateFilter("doc_type", "");
              setTypeOpen(false);
            }}
            className={cn(
              "flex w-full items-center justify-between rounded-md px-2.5 py-1.5 text-left text-xs transition-colors hover:bg-muted",
              !filters.doc_type ? "bg-accent font-medium text-accent-foreground" : "text-foreground",
            )}
          >
            <span>全部格式</span>
          </button>
          {formatOptions.map((opt) => {
            const active = filters.doc_type === opt.key;
            return (
              <button
                key={opt.key}
                type="button"
                onClick={() => {
                  onUpdateFilter("doc_type", active ? "" : opt.key);
                  setTypeOpen(false);
                }}
                className={cn(
                  "flex w-full items-center justify-between rounded-md px-2.5 py-1.5 text-left text-xs transition-colors hover:bg-muted",
                  active ? "bg-accent font-medium text-accent-foreground" : "text-foreground",
                )}
              >
                <span>{opt.label}</span>
                <span className="text-muted-foreground tabular-nums">{opt.count}</span>
              </button>
            );
          })}
        </PopoverContent>
      </Popover>

      <Popover open={siteOpen} onOpenChange={setSiteOpen}>
        <PopoverTrigger asChild>
          <Button
            type="button"
            variant="outline"
            size="xs"
            className={cn(
              "h-auto min-h-7 max-w-44 shrink-0 gap-1 rounded-full px-2.5 py-1 text-xs font-normal shadow-none",
              filters.site_id
                ? "border-primary/40 bg-accent text-accent-foreground hover:bg-accent"
                : "text-muted-foreground hover:text-foreground",
            )}
            title={activeSiteName || "按校内学院或部门筛选"}
          >
            <Building2 className="size-3 shrink-0" aria-hidden="true" />
            <span className="truncate">{activeSiteName || "院系"}</span>
            <ChevronDown className="size-3 shrink-0 opacity-60" aria-hidden="true" />
          </Button>
        </PopoverTrigger>
        <PopoverContent align="start" className="w-72 p-2">
          <Input
            type="text"
            value={siteSearch}
            onChange={(e) => setSiteSearch(e.target.value)}
            placeholder="搜索学院或部门…"
            aria-label="搜索学院或部门"
            className="mb-2 h-8 text-xs"
          />
          <ScrollArea className="h-60 overflow-hidden">
            <div className="space-y-0.5 pr-2">
              <button
                type="button"
                onClick={() => {
                  onUpdateFilter("site_id", "");
                  setSiteOpen(false);
                }}
                className={cn(
                  "flex w-full items-center justify-between rounded-md px-2 py-1.5 text-left text-xs transition-colors hover:bg-muted",
                  !filters.site_id ? "bg-accent font-medium text-accent-foreground" : "text-foreground",
                )}
              >
                <span>全部院系与部门</span>
              </button>
              {filteredSites.map((s) => {
                const active = filters.site_id === s.site_id;
                return (
                  <button
                    key={s.site_id}
                    type="button"
                    onClick={() => {
                      onUpdateFilter("site_id", active ? "" : s.site_id);
                      setSiteOpen(false);
                    }}
                    className={cn(
                      "flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-xs transition-colors hover:bg-muted",
                      active ? "bg-accent font-medium text-accent-foreground" : "text-foreground",
                    )}
                  >
                    <span className="truncate">{s.site_name}</span>
                    <span className="shrink-0 text-muted-foreground tabular-nums">{s.total_docs}</span>
                  </button>
                );
              })}
            </div>
          </ScrollArea>
        </PopoverContent>
      </Popover>

      <Popover open={moreOpen} onOpenChange={setMoreOpen}>
        <PopoverTrigger asChild>
          <Button
            type="button"
            variant="outline"
            size="xs"
            className={cn(
              "h-auto min-h-7 shrink-0 gap-1 rounded-full px-2.5 py-1 text-xs font-normal shadow-none",
              hasMoreActive
                ? "border-primary/40 bg-accent text-accent-foreground hover:bg-accent"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            <CalendarClock className="size-3" aria-hidden="true" />
            <span>
              {filters.year.trim()
                ? `${filters.year}年`
                : filters.sort_by === "newest"
                  ? "最新发布"
                  : "排序与年份"}
            </span>
            <ChevronDown className="size-3 opacity-60" aria-hidden="true" />
          </Button>
        </PopoverTrigger>
        <PopoverContent align="start" className="w-64 space-y-3 p-3">
          <div className="space-y-1">
            <label htmlFor="filter-year" className="text-xs font-medium text-muted-foreground">
              发布年份
            </label>
            <Input
              id="filter-year"
              type="number"
              min={2000}
              max={2030}
              inputMode="numeric"
              placeholder="全部年份，如 2026"
              value={filters.year}
              onChange={(e) => onUpdateFilter("year", e.target.value)}
              className="h-8 text-xs tabular-nums"
            />
          </div>

          <div className="space-y-1">
            <label htmlFor="filter-sort" className="text-xs font-medium text-muted-foreground">
              排序方式
            </label>
            <Select
              value={filters.sort_by}
              onValueChange={(v) => onUpdateFilter("sort_by", v as SearchFilters["sort_by"])}
            >
              <SelectTrigger id="filter-sort" size="sm" className="w-full text-xs">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="relevance">最相关</SelectItem>
                <SelectItem value="newest">最新发布</SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div className="border-t border-border pt-2.5">
            <label className="flex cursor-pointer items-center gap-2 text-xs text-foreground">
              <Checkbox
                checked={filters.opportunity_only}
                onCheckedChange={(c) => onUpdateFilter("opportunity_only", c === true)}
              />
              <span>聚焦学习与科研相关</span>
            </label>
          </div>
        </PopoverContent>
      </Popover>

      <Button
        type="button"
        variant="outline"
        size="xs"
        aria-pressed={filters.attachments_only}
        onClick={() => onUpdateFilter("attachments_only", !filters.attachments_only)}
        className={cn(
          "h-auto min-h-7 shrink-0 gap-1 rounded-full px-2.5 py-1 text-xs font-normal shadow-none",
          filters.attachments_only
            ? "border-primary/40 bg-accent text-accent-foreground hover:bg-accent"
            : "text-muted-foreground hover:text-foreground",
        )}
      >
        <Paperclip className="size-3" aria-hidden="true" />
        <span>只看可下载文件</span>
      </Button>

      {activeCount > 0 ? (
        <Button
          type="button"
          variant="ghost"
          size="xs"
          onClick={onClearAll}
          className="h-auto min-h-7 shrink-0 gap-1 rounded-full px-2 py-1 text-xs font-normal text-muted-foreground hover:text-foreground"
        >
          <RotateCcw className="size-3" aria-hidden="true" />
          <span>清除筛选</span>
          <Badge variant="secondary" className="h-4 px-1.5 text-[10px] tabular-nums">
            {activeCount}
          </Badge>
        </Button>
      ) : null}
      </div>
    </div>
  );
}
