import { useState } from "react";
import {
  BookOpen,
  CalendarClock,
  Compass,
  FileSpreadsheet,
  Flame,
  Globe,
  History,
  Scale,
  Sparkles,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { FEED_TOPIC_OPTIONS } from "../api";
import type { FeedTopic } from "../types";

interface PromptItem {
  q: string;
  kind: string;
  note: string;
}

interface ScenarioTab {
  key: string;
  label: string;
  icon: typeof Flame;
  prompts: PromptItem[];
}

const SCENARIO_TABS: ScenarioTab[] = [
  {
    key: "popular",
    label: "热门直达",
    icon: Flame,
    prompts: [
      { q: "转专业 申请表", kind: "form", note: "转专业审批与申请模板" },
      { q: "大研计划 申请表", kind: "form", note: "大学生研究计划立项表" },
      { q: "奖学金 评选 办法", kind: "policy", note: "评审条件与名额说明" },
      { q: "推荐免试 研究生", kind: "policy", note: "推免保研工作办法" },
      { q: "软件学院 培养", kind: "curriculum", note: "各届专业培养方案" },
      { q: "超算 账号", kind: "guide", note: "超算账号申请与使用" },
    ],
  },
  {
    key: "form",
    label: "常用表格",
    icon: FileSpreadsheet,
    prompts: [
      { q: "大研计划 申请表", kind: "form", note: "校级科研项目立项表" },
      { q: "转专业 辅修 申请", kind: "form", note: "本科生学籍变更表格" },
      { q: "奖学金 评选", kind: "form", note: "奖学金申报相关表格" },
      { q: "计算机学院 下载", kind: "form", note: "学院常用表格下载页" },
    ],
  },
  {
    key: "policy",
    label: "规章制度",
    icon: Scale,
    prompts: [
      { q: "奖学金 评选 办法", kind: "policy", note: "奖学金评定标准与细则" },
      { q: "推荐免试 研究生", kind: "policy", note: "推荐免试攻读研究生规定" },
      { q: "本科生 学籍 管理", kind: "policy", note: "修读、选课与毕业规定" },
      { q: "研究生 培养 规定", kind: "policy", note: "学位授予与培养要求" },
    ],
  },
  {
    key: "curriculum",
    label: "培养方案",
    icon: BookOpen,
    prompts: [
      { q: "软件学院 培养", kind: "curriculum", note: "课程体系与学分说明" },
      { q: "计算机学院 培养方案", kind: "curriculum", note: "专业必修与选修课表" },
      { q: "数学科学学院 培养", kind: "curriculum", note: "教学计划与毕业要求" },
      { q: "物理学院 教学 计划", kind: "curriculum", note: "主修与英才班方案" },
    ],
  },
  {
    key: "guide",
    label: "办事指南",
    icon: Compass,
    prompts: [
      { q: "超算 账号", kind: "guide", note: "申请流程与收费标准" },
      { q: "图书馆 电子资源", kind: "guide", note: "校外访问图书馆指南" },
      { q: "成绩 录入 操作手册", kind: "guide", note: "教务系统常见操作说明" },
      { q: "实验室 安全 准入", kind: "guide", note: "安全考试与准入流程" },
    ],
  },
  {
    key: "opportunity",
    label: "科研与交流",
    icon: Globe,
    prompts: [
      { q: "国际 交流 暑校", kind: "", note: "暑期学校与海外交流项目" },
      { q: "大学生 研究 计划", kind: "", note: "校内外科研训练立项" },
      { q: "创新 创业 竞赛", kind: "", note: "学科竞赛报名与资助通知" },
      { q: "专项 奖学金 申报", kind: "", note: "校级及院系专项资助通知" },
    ],
  },
];

export interface ActionChipsProps {
  recentQueries: string[];
  onSelectPrompt: (query: string, kind: string) => void;
  onSelectRecent: (query: string) => void;
  onClearRecent: () => void;
  onSelectTopic?: (topic: FeedTopic) => void;
}

const FEED_TOPIC_ICONS: Record<FeedTopic, typeof Flame> = {
  deadlines: CalendarClock,
  forms: FileSpreadsheet,
  policy: Scale,
  curriculum: BookOpen,
  guide: Compass,
  opportunity: Globe,
  all: Sparkles,
};

export function ActionChips({
  recentQueries,
  onSelectPrompt,
  onSelectRecent,
  onClearRecent,
  onSelectTopic,
}: ActionChipsProps) {
  const [activeKey, setActiveKey] = useState<string>("popular");
  const activeTab = SCENARIO_TABS.find((t) => t.key === activeKey) ?? SCENARIO_TABS[0];

  return (
    <div className="w-full space-y-4">
      {onSelectTopic ? (
        <div
          role="group"
          aria-label="免搜索直出专题结论"
          className="flex flex-wrap items-center justify-center gap-1.5"
        >
          <span className="pr-1 text-xs text-muted-foreground">免搜直达</span>
          {FEED_TOPIC_OPTIONS.map((opt) => {
            const Icon = FEED_TOPIC_ICONS[opt.key];
            return (
              <Button
                key={opt.key}
                type="button"
                variant="outline"
                size="xs"
                onClick={() => onSelectTopic(opt.key)}
                className="h-auto min-h-7 gap-1 rounded-full px-3 py-1 text-xs font-normal text-foreground shadow-none hover:border-primary/40 hover:bg-accent/50 hover:text-accent-foreground"
              >
                <Icon className="size-3 text-primary" aria-hidden="true" />
                <span>{opt.shortLabel}</span>
              </Button>
            );
          })}
        </div>
      ) : null}
      {recentQueries.length > 0 ? (
        <div className="flex flex-wrap items-center justify-center gap-1.5 text-xs">
          <span className="inline-flex items-center gap-1 pr-1 text-muted-foreground">
            <History className="size-3.5" aria-hidden="true" />
            <span>最近搜索</span>
          </span>
          {recentQueries.map((q) => (
            <Button
              key={q}
              type="button"
              variant="secondary"
              size="xs"
              onClick={() => onSelectRecent(q)}
              className="h-auto min-h-7 max-w-52 rounded-full px-3 py-1 text-xs font-normal text-foreground"
            >
              <span className="truncate">{q}</span>
            </Button>
          ))}
          <Button
            type="button"
            variant="ghost"
            size="xs"
            onClick={onClearRecent}
            className="h-auto min-h-7 rounded-full px-2 py-1 text-xs font-normal text-muted-foreground hover:text-foreground"
          >
            清除
          </Button>
        </div>
      ) : null}

      <div className="space-y-3">
        <div
          role="tablist"
          aria-label="常见查找场景"
          className="flex flex-wrap items-center justify-center gap-1.5"
        >
          {SCENARIO_TABS.map((tab) => {
            const Icon = tab.icon;
            const selected = tab.key === activeTab.key;
            return (
              <Button
                key={tab.key}
                type="button"
                role="tab"
                aria-selected={selected}
                variant={selected ? "secondary" : "ghost"}
                size="sm"
                onClick={() => setActiveKey(tab.key)}
                className={cn(
                  "h-auto min-h-8 gap-1.5 rounded-full px-3.5 py-1 text-xs transition-colors",
                  selected
                    ? "border border-primary/25 bg-accent font-medium text-accent-foreground hover:bg-accent"
                    : "font-normal text-muted-foreground hover:bg-muted hover:text-foreground",
                )}
              >
                <Icon className="size-3.5" aria-hidden="true" />
                <span>{tab.label}</span>
              </Button>
            );
          })}
        </div>

        <div
          role="tabpanel"
          aria-label={activeTab.label}
          className="grid grid-cols-1 gap-2 sm:grid-cols-2"
        >
          {activeTab.prompts.map((item) => (
            <button
              key={`${activeTab.key}-${item.q}`}
              type="button"
              onClick={() => onSelectPrompt(item.q, item.kind)}
              className="flex w-full items-center justify-between gap-3 rounded-xl border border-border/80 bg-card px-3.5 py-2.5 text-left transition-colors hover:border-primary/35 hover:bg-accent/35 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            >
              <span className="truncate text-sm font-medium text-foreground">{item.q}</span>
              <span className="shrink-0 text-xs text-muted-foreground">{item.note}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
