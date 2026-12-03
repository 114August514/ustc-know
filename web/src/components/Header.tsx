import type { ReactNode } from "react";
import { Building2 } from "lucide-react";
import { Button } from "@/components/ui/button";

export interface HeaderProps {
  inSearchMode: boolean;
  siteCount?: number;
  searchSlot?: ReactNode;
  onResetHome: () => void;
  onOpenSources: () => void;
}

export function Header({
  inSearchMode,
  siteCount,
  searchSlot,
  onResetHome,
  onOpenSources,
}: HeaderProps) {
  if (!inSearchMode) {
    return (
      <header className="z-20 flex min-h-14 shrink-0 items-center justify-between gap-3 px-4 py-2 md:px-6">
        <button
          type="button"
          className="flex shrink-0 items-center gap-2 rounded-full py-1 pr-2 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring"
          onClick={onResetHome}
          aria-label="返回校内文库首页"
        >
          <img
            src="/ustc-emblem.png"
            alt="中国科学技术大学"
            className="size-6 shrink-0 rounded-full object-contain"
          />
          <span className="text-sm font-semibold tracking-tight text-foreground">
            中科大校内文库
          </span>
        </button>

        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={onOpenSources}
          className="h-auto min-h-8 gap-1.5 rounded-full px-3 py-1 text-xs font-normal text-muted-foreground hover:text-foreground"
        >
          <Building2 className="size-3.5" aria-hidden="true" />
          <span>收录站点{siteCount ? ` · ${siteCount}` : ""}</span>
        </Button>
      </header>
    );
  }

  return (
    <header className="z-20 flex min-h-14 shrink-0 items-center justify-between gap-2 border-b border-border/70 bg-background/95 px-3 py-2 backdrop-blur-sm sm:gap-3 sm:px-6">
      <button
        type="button"
        className="flex shrink-0 items-center gap-2 rounded-full py-1 pr-1.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring"
        onClick={onResetHome}
        aria-label="返回校内文库首页"
        title="返回首页"
      >
        <img
          src="/ustc-emblem.png"
          alt="中国科学技术大学"
          className="size-7 shrink-0 rounded-full object-contain"
        />
        <span className="hidden text-sm font-semibold tracking-tight text-foreground md:inline">
          校内文库
        </span>
      </button>

      <div className="min-w-0 flex-1 max-w-2xl">{searchSlot}</div>

      <Button
        type="button"
        variant="ghost"
        size="sm"
        onClick={onOpenSources}
        aria-label="查看收录站点"
        title="查看已收录的校内站点"
        className="h-auto min-h-8 shrink-0 gap-1.5 rounded-full px-2.5 py-1 text-xs font-normal text-muted-foreground hover:text-foreground sm:px-3"
      >
        <Building2 className="size-3.5" aria-hidden="true" />
        <span className="hidden sm:inline">收录站点</span>
      </Button>
    </header>
  );
}
