import { useState } from "react";
import { Building2, FileSpreadsheet, Globe, Search, Sparkles } from "lucide-react";
import {
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
  CommandShortcut,
} from "@/components/ui/command";
import { DOC_KIND_LABELS } from "../api";
import type { SourceItem } from "../types";

export interface PresetQuery {
  q: string;
  kind: string;
  note: string;
}

export interface CommandPaletteProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  sources: SourceItem[];
  presets: PresetQuery[];
  onRunSearch: (query: string, mode: "search" | "answer", kind?: string) => void;
  onSelectSite: (siteId: string) => void;
  onOpenSources: () => void;
}

export function CommandPalette({
  open,
  onOpenChange,
  sources,
  presets,
  onRunSearch,
  onSelectSite,
  onOpenSources,
}: CommandPaletteProps) {
  const [typedQuery, setTypedQuery] = useState("");
  const topSites = sources.toSorted((a, b) => b.total_docs - a.total_docs).slice(0, 8);
  const trimmed = typedQuery.trim();

  const closeAndReset = () => {
    onOpenChange(false);
    setTypedQuery("");
  };

  return (
    <CommandDialog
      open={open}
      onOpenChange={(next) => {
        onOpenChange(next);
        if (!next) setTypedQuery("");
      }}
      title="快速搜索"
      description="输入关键词直接搜索、浏览常用分类或筛选校内院系"
    >
      <CommandInput
        value={typedQuery}
        onValueChange={setTypedQuery}
        placeholder="输入关键词、文档类型（如表格模板/培养方案）或院系名称…"
      />
      <CommandList className="max-h-[360px]">
        <CommandEmpty>未找到快捷入口，可直接输入完整关键词按回车搜索。</CommandEmpty>

        {trimmed ? (
          <>
            <CommandGroup heading="立即搜索">
              <CommandItem
                value={`search-${trimmed}`}
                keywords={[trimmed]}
                onSelect={() => {
                  onRunSearch(trimmed, "search");
                  closeAndReset();
                }}
              >
                <Search className="size-4 text-primary" aria-hidden="true" />
                <span>搜索「{trimmed}」</span>
                <CommandShortcut>↵</CommandShortcut>
              </CommandItem>
              <CommandItem
                value={`answer-${trimmed}`}
                keywords={[trimmed]}
                onSelect={() => {
                  onRunSearch(trimmed, "answer");
                  closeAndReset();
                }}
              >
                <Sparkles className="size-4 text-primary" aria-hidden="true" />
                <span>搜索并整理要点「{trimmed}」</span>
              </CommandItem>
            </CommandGroup>
            <CommandSeparator />
          </>
        ) : null}

        <CommandGroup heading="常用查询">
          {presets.map((p) => (
            <CommandItem
              key={p.q}
              value={`${p.q} ${p.note} ${p.kind}`}
              onSelect={() => {
                onRunSearch(p.q, "search", p.kind || undefined);
                closeAndReset();
              }}
            >
              <Search className="size-4 text-muted-foreground" aria-hidden="true" />
              <span className="font-medium">{p.q}</span>
              <span className="ml-2 text-xs text-muted-foreground">{p.note}</span>
            </CommandItem>
          ))}
        </CommandGroup>

        <CommandSeparator />

        <CommandGroup heading="按类型浏览">
          {Object.entries(DOC_KIND_LABELS)
            .filter(([k]) => k !== "general")
            .map(([key, label]) => (
              <CommandItem
                key={key}
                value={`kind ${key} ${label}`}
                onSelect={() => {
                  const defaultQ =
                    key === "form"
                      ? "申请表"
                      : key === "policy"
                        ? "管理办法"
                        : key === "curriculum"
                          ? "培养方案"
                          : key === "guide"
                            ? "指南"
                            : "通知";
                  onRunSearch(defaultQ, "search", key);
                  closeAndReset();
                }}
              >
                <FileSpreadsheet className="size-4 text-muted-foreground" aria-hidden="true" />
                <span>{label}</span>
              </CommandItem>
            ))}
        </CommandGroup>

        <CommandSeparator />

        <CommandGroup heading="按院系浏览">
          {topSites.map((s) => (
            <CommandItem
              key={s.site_id}
              value={`site ${s.site_id} ${s.site_name}`}
              onSelect={() => {
                onSelectSite(s.site_id);
                closeAndReset();
              }}
            >
              <Building2 className="size-4 text-muted-foreground" aria-hidden="true" />
              <span>{s.site_name}</span>
              <CommandShortcut className="tabular-nums">{s.total_docs} 篇</CommandShortcut>
            </CommandItem>
          ))}
        </CommandGroup>

        <CommandSeparator />

        <CommandGroup heading="更多">
          <CommandItem
            value="sources sites directory"
            onSelect={() => {
              closeAndReset();
              onOpenSources();
            }}
          >
            <Globe className="size-4 text-muted-foreground" aria-hidden="true" />
            <span>查看已收录的校内站点</span>
          </CommandItem>
        </CommandGroup>
      </CommandList>
    </CommandDialog>
  );
}
