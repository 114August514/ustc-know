import { useId, type FormEvent, type RefObject } from "react";
import { Paperclip, Search, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

export interface SearchComposerProps {
  variant: "hero" | "topbar";
  value: string;
  attachmentsOnly?: boolean;
  searching?: boolean;
  inputRef?: RefObject<HTMLInputElement>;
  textareaRef?: RefObject<HTMLTextAreaElement>;
  onChange: (value: string) => void;
  onToggleAttachmentsOnly?: () => void;
  onSubmit: () => void;
}

export function SearchComposer({
  variant,
  value,
  attachmentsOnly = false,
  searching = false,
  inputRef,
  textareaRef,
  onChange,
  onToggleAttachmentsOnly,
  onSubmit,
}: SearchComposerProps) {
  const fieldId = useId();

  const handleFormSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!value.trim() || searching) return;
    onSubmit();
  };

  if (variant === "hero") {
    return (
      <form onSubmit={handleFormSubmit} className="w-full">
        <div className="relative flex w-full flex-col gap-2.5 rounded-2xl border border-input bg-card px-4 pt-3.5 pb-3 shadow-xs transition-[box-shadow,border-color] duration-150 focus-within:border-primary/50 focus-within:ring-2 focus-within:ring-ring/15">
          <div className="relative flex items-start">
            <label htmlFor={fieldId} className="sr-only">
              搜索校内文档
            </label>
            <textarea
              id={fieldId}
              ref={textareaRef}
              rows={2}
              value={value}
              onChange={(e) => onChange(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  if (e.nativeEvent.isComposing || e.nativeEvent.keyCode === 229) {
                    return;
                  }
                  e.currentTarget.form?.requestSubmit();
                }
              }}
              placeholder="想找什么？比如：转专业申请表、奖学金评选、软件学院培养方案…"
              className="field-sizing-content h-auto min-h-[2.75lh] max-h-[8lh] w-full resize-none border-0 bg-transparent pr-8 text-[15.5px] leading-relaxed text-foreground placeholder:text-muted-foreground focus:outline-none"
            />
            {value ? (
              <button
                type="button"
                onClick={() => onChange("")}
                aria-label="清空输入"
                className="mt-0.5 rounded-full p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
              >
                <X className="size-4" aria-hidden="true" />
              </button>
            ) : null}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
            <div>
              {onToggleAttachmentsOnly ? (
                <Button
                  type="button"
                  variant={attachmentsOnly ? "secondary" : "ghost"}
                  size="xs"
                  aria-pressed={attachmentsOnly}
                  onClick={onToggleAttachmentsOnly}
                  className={cn(
                    "h-auto min-h-7 gap-1.5 rounded-full px-3 py-1 text-xs font-normal",
                    attachmentsOnly
                      ? "border border-primary/35 bg-accent text-accent-foreground hover:bg-accent"
                      : "text-muted-foreground hover:bg-muted hover:text-foreground",
                  )}
                >
                  <Paperclip className="size-3.5" aria-hidden="true" />
                  <span>只看可下载文件</span>
                </Button>
              ) : null}
            </div>

            <Button
              type="submit"
              disabled={!value.trim() || searching}
              className="h-auto min-h-8 gap-1.5 rounded-full px-4 py-1.5 text-xs font-medium"
            >
              <Search className="size-3.5" aria-hidden="true" />
              <span>{searching ? "搜索中…" : "搜索"}</span>
            </Button>
          </div>
        </div>
      </form>
    );
  }

  return (
    <form onSubmit={handleFormSubmit} className="w-full min-w-0">
      <div className="flex min-w-0 flex-1 items-center gap-1.5 rounded-full border border-input bg-card px-3 py-1 transition-[box-shadow,border-color] duration-150 focus-within:border-primary/50 focus-within:ring-2 focus-within:ring-ring/15">
        <Search className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        <div className="relative flex min-w-0 flex-1 items-center">
          <label htmlFor={fieldId} className="sr-only">
            搜索校内文档
          </label>
          <Input
            id={fieldId}
            ref={inputRef}
            type="search"
            value={value}
            onChange={(e) => onChange(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.nativeEvent.isComposing || e.nativeEvent.keyCode === 229)) {
                e.preventDefault();
              }
            }}
            placeholder="搜索校内通知、制度或申请表…"
            className="h-auto min-h-8 border-0 bg-transparent px-1 py-1 pr-7 text-sm shadow-none focus-visible:ring-0"
          />
          {value ? (
            <button
              type="button"
              onClick={() => onChange("")}
              aria-label="清空搜索词"
              className="absolute right-0.5 rounded-full p-1 text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
            >
              <X className="size-3.5" aria-hidden="true" />
            </button>
          ) : (
            <kbd
              aria-hidden="true"
              className="pointer-events-none absolute right-1 hidden rounded border border-border bg-muted px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground sm:inline-block"
            >
              /
            </kbd>
          )}
        </div>

        <Button
          type="submit"
          size="xs"
          disabled={!value.trim() || searching}
          className="h-auto min-h-7 shrink-0 rounded-full px-3 py-1 text-xs"
        >
          {searching ? "搜索中" : "搜索"}
        </Button>
      </div>
    </form>
  );
}
