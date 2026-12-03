import { useState } from "react";
import { Check, Copy, Database, HardDrive, Terminal, X } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { ScrollArea } from "@/components/ui/scroll-area";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { DEPT_TYPE_LABELS } from "../api";
import type { BackendMode, CorpusStats, HealthStatus, SourceItem } from "../types";

export interface SourcesDialogProps {
  open: boolean;
  health: HealthStatus | null;
  stats: CorpusStats | null;
  sources: SourceItem[];
  backendMode: BackendMode;
  onChangeBackend: (mode: BackendMode) => void;
  onSelectSite: (siteId: string) => void;
  onClose: () => void;
}

const CLI_EXAMPLE = `ustc-reach search "奖学金" --kind form --text
ustc-reach read 7e6b7cf26398ab76 --text
ustc-reach answer "超算账号收费标准" --mode extractive --text`;

export function SourcesDialog({
  open,
  health,
  stats,
  sources,
  backendMode,
  onChangeBackend,
  onSelectSite,
  onClose,
}: SourcesDialogProps) {
  const [tab, setTab] = useState<"sources" | "advanced">("sources");
  const [siteFilter, setSiteFilter] = useState("");
  const [copiedCli, setCopiedCli] = useState(false);

  const sortedSources = sources.toSorted((a, b) => b.total_docs - a.total_docs);
  const query = siteFilter.trim().toLowerCase();
  const visibleSources = query
    ? sortedSources.filter(
        (s) =>
          s.site_name.toLowerCase().includes(query) ||
          s.site_id.toLowerCase().includes(query) ||
          (DEPT_TYPE_LABELS[s.dept_type] || "").toLowerCase().includes(query),
      )
    : sortedSources;

  const hbaseOnline = Boolean(health?.hbase_online);
  const sqliteAvailable = Boolean(health?.sqlite_available);
  const attachmentCount = stats
    ? Object.entries(stats.doc_type_counts || {})
        .filter(([k]) => k !== "html")
        .reduce((acc, [, v]) => acc + v, 0)
    : "-";

  const handleCopyCli = async () => {
    try {
      await navigator.clipboard.writeText(CLI_EXAMPLE);
      setCopiedCli(true);
      window.setTimeout(() => setCopiedCli(false), 1800);
    } catch {
      // ignore clipboard errors
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
    >
      <DialogContent
        showCloseButton={false}
        className="flex h-[min(82vh,44rem)] max-w-4xl flex-col gap-0 overflow-hidden rounded-2xl p-0 sm:max-w-4xl"
      >
        <DialogHeader className="flex-row items-start justify-between gap-3 border-b border-border px-5 py-3.5">
          <div className="min-w-0 space-y-1">
            <DialogTitle className="text-base text-balance">
              已收录的校内站点（{sources.length} 个）
            </DialogTitle>
            <DialogDescription className="text-xs tabular-nums">
              共收录 {stats?.doc_count?.toLocaleString() ?? "-"} 篇文档（含 {attachmentCount}{" "}
              份附件）· 最近更新 {stats?.built_at ? stats.built_at.slice(0, 10) : "-"}
            </DialogDescription>
          </div>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            onClick={onClose}
            aria-label="关闭弹窗"
            className="rounded-full"
          >
            <X aria-hidden="true" />
          </Button>
        </DialogHeader>

        <Tabs
          value={tab}
          onValueChange={(v) => setTab(v as "sources" | "advanced")}
          className="flex min-h-0 flex-1 flex-col gap-0"
        >
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border bg-muted/40 px-5 py-2.5">
            <TabsList className="h-auto min-h-8 rounded-full border border-border bg-background p-0.5">
              <TabsTrigger value="sources" className="h-auto min-h-7 rounded-full px-3 py-1 text-xs">
                已收录站点
              </TabsTrigger>
              <TabsTrigger value="advanced" className="h-auto min-h-7 rounded-full px-3 py-1 text-xs">
                高级与开发者
              </TabsTrigger>
            </TabsList>

            {tab === "sources" ? (
              <Input
                type="search"
                value={siteFilter}
                onChange={(e) => setSiteFilter(e.target.value)}
                placeholder="搜索学院或部门名称…"
                aria-label="搜索已收录站点"
                className="h-8 w-full max-w-64 rounded-full bg-background text-xs"
              />
            ) : null}
          </div>

          <TabsContent value="sources" className="mt-0 flex min-h-0 flex-1 flex-col overflow-hidden">
            <ScrollArea className="min-h-0 flex-1 overflow-hidden">
              <table className="w-full border-collapse text-xs">
                <caption className="sr-only">中国科学技术大学已收录校内站点列表</caption>
                <thead className="sticky top-0 z-10 bg-card">
                  <tr className="border-b border-border text-left text-[11px] text-muted-foreground">
                    <th scope="col" className="px-5 py-2.5 font-medium text-balance">
                      站点名称
                    </th>
                    <th scope="col" className="px-2 py-2.5 font-medium text-balance">
                      类别
                    </th>
                    <th scope="col" className="px-2 py-2.5 text-right font-medium text-balance">
                      文档数
                    </th>
                    <th scope="col" className="px-2 py-2.5 text-right font-medium text-balance">
                      附件数
                    </th>
                    <th scope="col" className="px-5 py-2.5 text-right font-medium text-balance">
                      操作
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {visibleSources.map((src) => (
                    <tr key={src.site_id} className="border-b border-border/70 last:border-b-0 hover:bg-muted/35">
                      <td className="px-5 py-2.5 align-middle font-medium text-foreground">
                        {src.site_name}
                      </td>
                      <td className="px-2 py-2.5 align-middle text-muted-foreground">
                        {DEPT_TYPE_LABELS[src.dept_type] || src.dept_type}
                      </td>
                      <td className="px-2 py-2.5 text-right align-middle tabular-nums">
                        {src.total_docs}
                      </td>
                      <td className="px-2 py-2.5 text-right align-middle text-muted-foreground tabular-nums">
                        {src.attachment_docs ?? "-"}
                      </td>
                      <td className="px-5 py-2.5 text-right align-middle">
                        <Button
                          type="button"
                          variant="outline"
                          size="xs"
                          className="h-auto min-h-7 rounded-full px-3 py-1 text-xs font-normal"
                          onClick={() => {
                            onSelectSite(src.site_id);
                            onClose();
                          }}
                        >
                          查看文档
                        </Button>
                      </td>
                    </tr>
                  ))}
                  {visibleSources.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="px-5 py-8 text-center text-xs text-muted-foreground">
                        没有匹配的学院或部门名称
                      </td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </ScrollArea>
          </TabsContent>

          <TabsContent value="advanced" className="mt-0 flex-1 space-y-6 overflow-y-auto p-5">
            <section className="space-y-3" aria-label="查询后端切换">
              <div className="space-y-1">
                <h3 className="text-sm font-semibold text-foreground">查询后端切换</h3>
                <p className="text-xs text-muted-foreground">
                  默认自动选择在线后端；仅供研发调试与对照不同索引后端的输出差异。
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                <Badge variant="secondary" className="gap-1.5 rounded-full px-3 py-1 font-normal">
                  {health?.active_backend === "hbase" ? (
                    <Database className="size-3.5" aria-hidden="true" />
                  ) : (
                    <HardDrive className="size-3.5" aria-hidden="true" />
                  )}
                  <span>
                    当前引擎：
                    {health?.active_backend === "hbase"
                      ? "HBase REST + Spark BM25"
                      : "SQLite FTS5 离线快照"}
                  </span>
                </Badge>

                <Select
                  value={backendMode}
                  onValueChange={(value) => onChangeBackend(value as BackendMode)}
                >
                  <SelectTrigger
                    size="sm"
                    className="h-8 w-auto min-w-[18.5rem] max-w-full rounded-full bg-background text-xs"
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="auto">自动（优先 HBase，离线降级 SQLite）</SelectItem>
                    <SelectItem value="hbase" disabled={!hbaseOnline}>
                      强制 HBase REST
                    </SelectItem>
                    <SelectItem value="sqlite" disabled={!sqliteAvailable}>
                      强制 SQLite FTS5
                    </SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </section>

            <section className="space-y-3 border-t border-border pt-5" aria-label="命令行工具">
              <div className="flex items-start justify-between gap-3">
                <div className="space-y-1">
                  <h3 className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
                    <Terminal className="size-4 text-primary" aria-hidden="true" />
                    <span>命令行工具 ustc-reach</span>
                  </h3>
                  <p className="text-xs leading-relaxed text-muted-foreground">
                    与本界面共享同一份 26 站语料与原文抽取管道，可直接用于终端检索或 Agent 调用。
                  </p>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="xs"
                  onClick={() => void handleCopyCli()}
                  className="h-auto min-h-7 shrink-0 rounded-full px-3 py-1 text-xs"
                >
                  {copiedCli ? (
                    <Check className="size-3" aria-hidden="true" />
                  ) : (
                    <Copy className="size-3" aria-hidden="true" />
                  )}
                  <span>{copiedCli ? "已复制" : "复制示例"}</span>
                </Button>
              </div>

              <pre className="overflow-x-auto rounded-xl border border-border bg-muted/60 p-4 font-mono text-xs leading-relaxed text-foreground">
                {CLI_EXAMPLE}
              </pre>
            </section>
          </TabsContent>
        </Tabs>
      </DialogContent>
    </Dialog>
  );
}
