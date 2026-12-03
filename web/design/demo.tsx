// 目标设计演示（静态）。构建：在 web/ 下运行 `bun design/build-demo.tsx`。
// - 每个 <DemoFrame> 是一屏，它的 files 属性写明对应哪个 src 文件。
// - DemoFrame / DemoNote 本身是演示外壳，不要照抄；外壳里面的 JSX 是可以照抄的目标写法。
// - 数据都来自 2026-11-24 全量采集的真实文档，摘要按 CHANGES.md 第 3 条的规则手工截取。
import type { ReactNode } from "react";
import {
  ArrowUpDown,
  Building2,
  ChevronDown,
  ChevronUp,
  Download,
  ExternalLink,
  FileArchive,
  FileSpreadsheet,
  FileText,
  FileType,
  Globe,
  Maximize2,
  Paperclip,
  Presentation,
  RotateCcw,
  ScanText,
  Search,
  Sparkles,
  Tag,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { cn } from "@/lib/utils";
import { normalizeReading, type ReadingBlock } from "./reading";

/* ------------------------------------------------------------------ */
/* 可复用的小件：实现时放进 src/lib 或对应组件文件                        */
/* ------------------------------------------------------------------ */

// 高亮：相邻命中合并成一个 <mark>，长词优先。替换三个组件里各自的 highlightTerms。
export function highlight(text: string, terms: string[]): ReactNode {
  const list = [...new Set(terms.map((t) => t.trim()).filter(Boolean))]
    .sort((a, b) => b.length - a.length)
    .map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (!text || list.length === 0) return text;
  const re = new RegExp(`((?:${list.join("|")})+)`, "gi");
  return text.split(re).map((part, i) => (i % 2 === 1 ? <mark key={i}>{part}</mark> : part));
}

// 类型：图标 + 统一中文名。替换 ResultList 的 formatTypeTag 和各处 uppercase Badge。
const DOC_TYPES: Record<string, { label: string; Icon: typeof Globe }> = {
  html: { label: "网页", Icon: Globe },
  pdf: { label: "PDF", Icon: FileText },
  doc: { label: "Word", Icon: FileType },
  docx: { label: "Word", Icon: FileType },
  xls: { label: "Excel", Icon: FileSpreadsheet },
  xlsx: { label: "Excel", Icon: FileSpreadsheet },
  ppt: { label: "PPT", Icon: Presentation },
  pptx: { label: "PPT", Icon: Presentation },
  zip: { label: "压缩包", Icon: FileArchive },
};

/* ------------------------------------------------------------------ */
/* 演示数据（真实文档）                                                 */
/* ------------------------------------------------------------------ */

interface DemoHit {
  id: string;
  type: string;
  title: string;
  site: string;
  trail: string | null; // section ?? parent_doc.title；附件写“附于《…》”
  kind: string;
  date: string | null;
  snippet: string;
  missing?: string[];
  newer?: string;
  parseWarn?: string;
  attachments?: { title: string; type: string }[];
}

const TERMS = ["奖学金", "奖学", "评选"];

const HITS: DemoHit[] = [
  {
    id: "01018e7f0b42afac",
    type: "html",
    title: "关于组织开展2026年度“交通银行残疾大学生励志奖”奖学金中国科学技术大学评选工作的通知",
    site: "中科大校团委青春科大",
    trail: "通知公告",
    kind: "通知公告",
    date: "2026-10-12",
    snippet:
      "…择优为2023-2025年入学的残疾大学生发放2026年度“交通银行残疾大学生励志奖奖学金”。现将我校评选工作有关事项通知如下。",
    attachments: [
      { title: "2026年度“交通银行残疾大学生励志奖学金”登记表.docx", type: "docx" },
      { title: "2026年度“交通银行残疾大学生励志奖学金”高校申报温馨提示.doc", type: "doc" },
    ],
  },
  {
    id: "b52b74d3addfe03a",
    type: "html",
    title: "2026年研究生专项奖学金申报通知",
    site: "中科大数学科学学院",
    trail: "通知公告",
    kind: "通知公告",
    date: "2026-09-30",
    snippet:
      "…各类专项奖学金仅限具有中华人民共和国国籍、具有中国科学技术大学学籍，基本学习年限内的全脱产全日制在校学生评选。交流生、交换生…",
    attachments: [{ title: "2026研究生专项奖（学院网站）.zip", type: "zip" }],
  },
  {
    id: "75ebfa0ebd4bd059",
    type: "html",
    title: "关于开展2026年度研究生国家奖学金评选工作的通知",
    site: "中科大数学科学学院",
    trail: "通知公告",
    kind: "通知公告",
    date: "2026-09-30",
    snippet: "…和《中国科学技术大学研究生国家奖学金评审实施办法》（研字〔…〕）…",
    attachments: [{ title: "2026年研究生国家奖学金表格.zip", type: "zip" }],
  },
  {
    id: "053d6645d60ac6cc",
    type: "html",
    title: "人工智能与数据科学学院2025-2026学年攀登之星奖学金评选结果公示",
    site: "人工智能与数据科学学院",
    trail: null,
    kind: "通知公告",
    date: "2026-07-16",
    snippet:
      "根据中国科学技术大学学字〔2026〕41号《关于评选2025-2026学年攀登之星奖学金的通知》，经符合评奖资格的同学个人申请，通过人工智能与数据科学学院奖学金评审委员会评审…",
  },
  {
    id: "73338022a137f681",
    type: "html",
    title: "关于2026年优秀学生奖学金、奋进奖学金和部分专项奖学金候选人的公示",
    site: "中科大少年班学院",
    trail: "通知公告",
    kind: "通知公告",
    date: "2026-10-19",
    snippet: "…经学生本人申请、班级审核推荐公示、少年班学院奖学金评审委员会评审，评出陈国良院士奖学金等…",
  },
  {
    id: "a313f0866285fc36",
    type: "html",
    title: "2026年奖学金通知",
    site: "中科大学工在线",
    trail: "通知公告",
    kind: "通知公告",
    date: "2026-03-27",
    snippet: "…学字〔2026〕18号文件《关于评选2024-2025学年Lam Research奖学金的通知》",
    newer: "2026",
  },
];

const SCAN_HIT: DemoHit = {
  id: "scan",
  type: "pdf",
  title: "中国科大APP使用指南.pdf",
  site: "中科大网络信息中心",
  trail: "附件资料",
  kind: "办事指南",
  date: "2024-09-26",
  snippet: "",
  parseWarn: "扫描件，没有可搜索的文字，请看原件",
};

const PARTIAL_HIT: DemoHit = {
  id: "partial",
  type: "html",
  title: "技术支持与联系方式",
  site: "中国科大超级计算中心",
  trail: null,
  kind: "校内网页",
  date: null,
  snippet: "…会民 电话：0551-63600316 邮件：hmli@ustc.edu.cn 办公室：东区新科研楼A座301室 东西区机房：…",
  missing: ["qwxzv", "zzkq"],
};

const READER_RAW = `关于组织开展2026年度“交通银行残疾大学生励志奖”奖学金中国科学技术大学评选工作的通知
校主页
ENGLISH
联系我们
网站旧址
网站首页
组织结构
部门介绍
机构设置
部门分工
院系一线
学研两会
校学生会
校研究生会
社团风采
办事指南
新闻动态
图片新闻
校园要闻
通知公告
通知公告
当前位置：
首页
新闻动态
通知公告
关于组织开展2026年度“交通银行残疾大学生励志奖”奖学金中国科学技术大学评选工作的通知
发布时间：2026-10-12
来源：
为深入贯彻落实习近平总书记关于青年工作的重要思想和关于残疾人事业的重要论述、重要指示批示精神
，大力宣传残疾青年自强励志的先进事迹和精神风貌，激发全社会向上向善的正能量，激励更多新时代残疾青年勇敢克服困难挑战，积极追求人生梦想，挺膺担当、矢志奋斗，中国残联将继续实施：通向明天——交通银行残疾青少年助学计划，择优为
2023-2025年入学
的残疾大学生发放2026年度“交通银行残疾大学生励志奖奖学金”。现将我校评选工作有关事项通知如下。
一、奖励范围与名额
1.我校在学的全日制中国籍残疾大学生（包括本科生、研究生）；
2.全国“励志奖学金”名额共63名，
安徽省名额共2名。
二、奖励条件
1.热爱社会主义祖国,拥护中国共产党领导,模范遵守国家法律、社会公德和大学生行为准则;
2.持有《中华人民共和国残疾人证》;
3.学习努力刻苦,成绩优秀,获得校级二等及以上奖学金;
4.在学业、科技创新、志愿者服务和社会实践等方面事迹突出,有一定社会影响,获得省级以上相关奖项者优先;
5.曾获得过交通银行残疾大学生“励志奖”及“提名奖”、交通银行残疾大学生励志奖学金的不再参加评选。
三、报名流程
1.有意向申报的同学请于
10月15日（周四）18:00前
将候选人登记表（附件1）发送至
qgcenter@ustc.edu.cn，
高校意见栏不用填写
。
2.校团委将申报材料汇总提交校级评委会进行评审，将推荐人选报送至省级评委会。全省拟评选产生2名“交通银行残疾大学生励志奖”候选人推报至中国残联教育就业部。
四、奖励办法
颁发荣誉证书和奖学金，每人奖励5000元。
五、信息通联
校团委沈老师，63603189，qgcenter@ustc.edu.cn。
附件1：
2026年度“交通银行残疾大学生励志奖学金”登记表.docx
附件2：
2026年度“交通银行残疾大学生励志奖学金”高校申报温馨提示.doc
校团委
2026年10月12日
Copyright@2013 中国科学技术大学团委
安徽省合肥市金寨路96号 邮编：230026`;

/* ------------------------------------------------------------------ */
/* 演示外壳（不要照抄）                                                 */
/* ------------------------------------------------------------------ */

function DemoFrame({
  id,
  title,
  files,
  children,
  fixedHeight = true,
}: {
  id: string;
  title: string;
  files: string;
  children: ReactNode;
  fixedHeight?: boolean;
}) {
  return (
    <section id={id} data-demo-frame={id} className="border-b-8 border-secondary">
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 bg-foreground px-4 py-2 text-xs text-background">
        <span className="font-semibold">{title}</span>
        <span className="font-mono opacity-75">{files}</span>
        <a href={`#${id}`} className="ml-auto opacity-75 hover:opacity-100">
          #{id}
        </a>
      </div>
      <div className={cn("flex flex-col overflow-hidden bg-background", fixedHeight && "h-[860px]")}>
        {children}
      </div>
    </section>
  );
}

function DemoNote({ children }: { children: ReactNode }) {
  return <p className="mb-2 font-mono text-[11px] text-muted-foreground">{children}</p>;
}

/* ------------------------------------------------------------------ */
/* Header.tsx（结果页）                                                 */
/* ------------------------------------------------------------------ */

function ResultsHeader({ query }: { query: string }) {
  return (
    <header className="z-20 flex min-h-14 shrink-0 items-center justify-between gap-2 border-b border-border/70 bg-background/95 px-3 py-2 backdrop-blur-sm sm:gap-3 sm:px-6">
      <button
        type="button"
        aria-label="返回校内文库首页"
        className="flex shrink-0 items-center gap-2 rounded-full py-1 pr-1.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <img src="../public/ustc-emblem.png" alt="中国科学技术大学" className="size-7 shrink-0 rounded-full object-contain" />
        <span className="hidden text-sm font-semibold text-foreground md:inline">中科大校内文库</span>
      </button>

      <form className="w-full min-w-0 max-w-2xl flex-1">
        <div className="flex min-w-0 flex-1 items-center gap-1.5 rounded-full border border-input bg-card px-3 py-1 focus-within:border-primary/50 focus-within:ring-2 focus-within:ring-ring/15">
          <Search className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          <label htmlFor="demo-q" className="sr-only">
            搜索校内文档
          </label>
          <input
            id="demo-q"
            type="search"
            defaultValue={query}
            className="min-h-8 min-w-0 flex-1 border-0 bg-transparent px-1 py-1 text-sm outline-none"
          />
          <button
            type="button"
            aria-label="清空搜索词"
            className="rounded-full p-1 text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
          >
            <X className="size-3.5" aria-hidden="true" />
          </button>
          <Button type="submit" size="xs" className="h-auto min-h-7 shrink-0 rounded-full px-3 py-1 text-xs">
            搜索
          </Button>
        </div>
      </form>

      <Button
        type="button"
        variant="ghost"
        size="sm"
        aria-label="查看收录站点"
        className="h-auto min-h-8 shrink-0 gap-1.5 rounded-full px-2.5 py-1 text-xs font-normal text-muted-foreground hover:text-foreground sm:px-3"
      >
        <Building2 className="size-3.5" aria-hidden="true" />
        <span className="hidden sm:inline">收录站点 26</span>
      </Button>
    </header>
  );
}

/* ------------------------------------------------------------------ */
/* FilterBar.tsx                                                       */
/* ------------------------------------------------------------------ */

function FilterPill({ icon, label, active = false }: { icon: ReactNode; label: string; active?: boolean }) {
  return (
    <Button
      type="button"
      variant="outline"
      size="xs"
      className={cn(
        "h-auto min-h-7 shrink-0 gap-1 rounded-full px-2.5 py-1 text-xs font-normal shadow-none",
        active ? "border-primary/40 bg-accent text-accent-foreground" : "text-muted-foreground hover:text-foreground",
      )}
    >
      {icon}
      <span>{label}</span>
      <ChevronDown className="size-3 opacity-60" aria-hidden="true" />
    </Button>
  );
}

function FilterBar({ activeFormat }: { activeFormat?: string }) {
  return (
    <div className="-mx-4 flex flex-nowrap items-center gap-1.5 overflow-x-auto px-4 [scrollbar-width:none] md:mx-0 md:flex-wrap md:px-0 [&::-webkit-scrollbar]:hidden">
      <FilterPill icon={<Tag className="size-3" aria-hidden="true" />} label="类型" />
      <FilterPill
        icon={<FileText className="size-3" aria-hidden="true" />}
        label={activeFormat ?? "格式"}
        active={Boolean(activeFormat)}
      />
      <FilterPill icon={<Building2 className="size-3" aria-hidden="true" />} label="院系" />
      <FilterPill icon={<ArrowUpDown className="size-3" aria-hidden="true" />} label="排序与年份" />
      <Button
        type="button"
        variant="outline"
        size="xs"
        aria-pressed="false"
        className="h-auto min-h-7 shrink-0 gap-1 rounded-full px-2.5 py-1 text-xs font-normal text-muted-foreground shadow-none hover:text-foreground"
      >
        <Paperclip className="size-3" aria-hidden="true" />
        <span>只看可下载文件</span>
      </Button>
      {activeFormat ? (
        <Button
          type="button"
          variant="ghost"
          size="xs"
          className="h-auto min-h-7 shrink-0 gap-1 rounded-full px-2.5 py-1 text-xs font-normal text-muted-foreground hover:text-foreground"
        >
          <RotateCcw className="size-3" aria-hidden="true" />
          <span>清除筛选</span>
        </Button>
      ) : null}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* ResultList.tsx                                                      */
/* ------------------------------------------------------------------ */

function ResultsToolbar({
  shown,
  total,
  filtered = false,
  hasSynthesis = false,
}: {
  shown: number;
  total: number;
  filtered?: boolean;
  hasSynthesis?: boolean;
}) {
  return (
    <div className="flex min-h-8 flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground tabular-nums">
      {filtered ? (
        <p>
          <span className="font-medium text-foreground">符合筛选的 {shown} 份</span>
          <span className="ml-2">关键词共命中约 {total.toLocaleString()} 份</span>
        </p>
      ) : (
        <p>
          找到约 {total.toLocaleString()} 份
          {total > shown ? <span className="ml-2">显示前 {shown} 份</span> : null}
        </p>
      )}
      <div className="flex shrink-0 items-center gap-1.5">
        <Button
          type="button"
          variant="ghost"
          size="xs"
          className="h-auto min-h-7 rounded-full px-2.5 py-1 text-xs font-normal text-muted-foreground hover:text-foreground"
        >
          多选汇总
        </Button>
        {hasSynthesis ? null : (
          <Button
            type="button"
            variant="outline"
            size="xs"
            className="h-auto min-h-7 gap-1 rounded-full border-primary/30 bg-accent/50 px-3 py-1 text-xs font-normal text-primary shadow-none hover:bg-accent"
          >
            <Sparkles className="size-3" aria-hidden="true" />
            <span>总结要点</span>
          </Button>
        )}
      </div>
    </div>
  );
}

function PartialMatchNote({ missing }: { missing: string[] }) {
  return (
    <p role="note" className="rounded-lg bg-muted px-3 py-2 text-xs leading-relaxed text-muted-foreground">
      以下结果都不包含：
      <span className="font-medium text-foreground">{missing.join("、")}</span>
      。可以检查拼写，或换一个说法再搜。
    </p>
  );
}

function ResultItem({
  hit,
  terms,
  selected = false,
  selectMode = false,
  checked = false,
}: {
  hit: DemoHit;
  terms: string[];
  selected?: boolean;
  selectMode?: boolean;
  checked?: boolean;
}) {
  const type = DOC_TYPES[hit.type] ?? { label: hit.type.toUpperCase(), Icon: FileText };
  const TypeIcon = type.Icon;
  const hasFile = hit.type !== "html";
  return (
    <li
      aria-current={selected ? "true" : undefined}
      className={cn(
        "cursor-pointer rounded-xl px-3 py-3 transition-colors",
        selected ? "bg-accent/55 ring-1 ring-primary/25" : "hover:bg-muted/50",
      )}
    >
      <div className="flex items-start gap-3">
        {selectMode ? (
          <Checkbox defaultChecked={checked} aria-label={`勾选《${hit.title}》`} className="mt-1 shrink-0" />
        ) : (
          <TypeIcon className="mt-[3px] size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        )}

        <div className="min-w-0 flex-1">
          <p className="truncate text-xs text-muted-foreground">
            <span className="font-medium text-foreground/80">{hit.site}</span>
            {hit.trail ? <span> › {hit.trail}</span> : null}
          </p>

          <button
            type="button"
            className="mt-0.5 line-clamp-2 rounded-sm text-left text-[15px] leading-snug font-medium text-foreground outline-none hover:text-primary focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
          >
            {highlight(hit.title, terms)}
          </button>

          {hit.snippet ? (
            <p className="mt-1 line-clamp-2 text-[13.5px] leading-relaxed text-pretty text-muted-foreground">
              {highlight(hit.snippet, terms)}
            </p>
          ) : null}

          <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground tabular-nums">
            <span>{type.label}</span>
            <span>{hit.kind}</span>
            <span>{hit.date ? `发布于 ${hit.date}` : "日期未注明"}</span>
            {hit.newer ? (
              <button type="button" className="font-medium text-primary hover:underline">
                有 {hit.newer} 年新版
              </button>
            ) : null}
            {hit.parseWarn ? (
              <span className="inline-flex items-center gap-1">
                <ScanText className="size-3" aria-hidden="true" />
                {hit.parseWarn}
              </span>
            ) : null}
            {hit.missing?.length ? (
              <span>
                缺少：<s className="decoration-muted-foreground/60">{hit.missing.join(" ")}</s>
              </span>
            ) : null}
          </div>

          {hit.attachments?.length ? (
            <ul aria-label="页面附带文件" className="mt-2 flex flex-wrap gap-1.5">
              {hit.attachments.map((att) => {
                const AttIcon = (DOC_TYPES[att.type] ?? DOC_TYPES.pdf).Icon;
                return (
                  <li
                    key={att.title}
                    className="inline-flex max-w-full items-center gap-1.5 rounded-md bg-muted/70 px-2 py-1 text-xs"
                  >
                    <AttIcon className="size-3 shrink-0 text-muted-foreground" aria-hidden="true" />
                    <button type="button" title={att.title} className="max-w-60 truncate text-left text-primary hover:underline">
                      {att.title}
                    </button>
                    <a
                      href="#"
                      aria-label={`下载 ${att.title}`}
                      className="shrink-0 rounded-sm text-muted-foreground hover:text-primary focus-visible:ring-2 focus-visible:ring-ring"
                    >
                      <Download className="size-3" aria-hidden="true" />
                    </a>
                  </li>
                );
              })}
            </ul>
          ) : null}
        </div>

        {hasFile ? (
          <Button
            asChild
            variant="outline"
            size="xs"
            className="h-auto min-h-7 shrink-0 rounded-full bg-background px-2.5 py-1 text-xs font-normal text-foreground shadow-none"
          >
            <a href="#" aria-label={`下载 ${hit.title}`}>
              <Download className="size-3" aria-hidden="true" />
              <span>下载</span>
            </a>
          </Button>
        ) : null}
      </div>
    </li>
  );
}

/* ------------------------------------------------------------------ */
/* SynthesisPanel.tsx                                                  */
/* ------------------------------------------------------------------ */

const SYNTH_ITEMS = [
  {
    title: "关于组织开展2026年度“交通银行残疾大学生励志奖”奖学金中国科学技术大学评选工作的通知",
    site: "中科大校团委青春科大",
    date: "2026-10-12",
    quote: "有意向申报的同学请于10月15日（周四）18:00前将候选人登记表（附件1）发送至qgcenter@ustc.edu.cn。",
  },
  {
    title: "2026年研究生专项奖学金申报通知",
    site: "中科大数学科学学院",
    date: "2026-09-30",
    quote: "各类专项奖学金仅限具有中华人民共和国国籍、具有中国科学技术大学学籍，基本学习年限内的全脱产全日制在校学生评选。",
  },
  {
    title: "关于开展2026年度研究生国家奖学金评选工作的通知",
    site: "中科大数学科学学院",
    date: "2026-09-30",
    quote: "依据《中国科学技术大学研究生国家奖学金评审实施办法》开展评审。",
  },
];

function SynthesisPanel({ expanded = false }: { expanded?: boolean }) {
  return (
    <section aria-label="要点整理" className="rounded-2xl border border-primary/15 bg-accent/25 px-4 py-3.5 sm:px-5 sm:py-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <Sparkles className="size-4 shrink-0 text-primary" aria-hidden="true" />
          <h2 className="text-sm font-semibold text-foreground">要点整理</h2>
          <span className="text-xs text-muted-foreground tabular-nums">摘自 5 份校内原文</span>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <Button
            type="button"
            variant="outline"
            size="xs"
            className="h-auto min-h-7 rounded-full bg-background px-3 py-1 text-xs font-normal shadow-none"
          >
            <Sparkles className="size-3 text-primary" aria-hidden="true" />
            AI 深度梳理
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="xs"
            className="h-auto min-h-7 gap-1 rounded-full px-2.5 py-1 text-xs text-muted-foreground hover:text-foreground"
          >
            <X className="size-3.5" aria-hidden="true" />
            收起
          </Button>
        </div>
      </div>

      <ol className="space-y-3">
        {SYNTH_ITEMS.map((item, idx) => (
          <li key={item.title} className="flex gap-2.5">
            <span className="mt-0.5 inline-flex size-5 shrink-0 items-center justify-center rounded-full bg-background text-[11px] font-medium text-muted-foreground tabular-nums ring-1 ring-border">
              {idx + 1}
            </span>
            <div className="min-w-0">
              <button type="button" className="line-clamp-1 text-left text-sm font-medium text-foreground hover:text-primary">
                {item.title}
              </button>
              <p className="text-xs text-muted-foreground tabular-nums">
                {item.site}
                <span className="ml-3">{item.date}</span>
              </p>
              <blockquote className="mt-1 border-l-2 border-primary/25 pl-3 font-serif text-[14.5px] leading-[1.8] text-pretty text-foreground">
                {highlight(item.quote, TERMS)}
              </blockquote>
            </div>
          </li>
        ))}
      </ol>

      <button
        type="button"
        aria-expanded={expanded}
        className="mt-3 inline-flex items-center gap-1 rounded-sm text-xs font-medium text-primary hover:underline focus-visible:ring-2 focus-visible:ring-ring"
      >
        <ChevronDown className="size-3.5" aria-hidden="true" />
        展开其余 2 条
      </button>
    </section>
  );
}

/* ------------------------------------------------------------------ */
/* DocInspector.tsx                                                    */
/* ------------------------------------------------------------------ */

function ReadingBody({ blocks, terms }: { blocks: ReadingBlock[]; terms: string[] }) {
  const firstFooter = blocks.findIndex((b) => b.kind === "footer");
  return (
    <article className="mx-auto max-w-[38em] font-serif text-base leading-[1.9] text-pretty break-words text-foreground [overflow-wrap:anywhere]">
      {blocks.map((b, idx) => {
        switch (b.kind) {
          case "nav":
            return (
              <details key={idx} className="group mb-3 font-sans text-xs text-muted-foreground">
                <summary className="inline-flex cursor-pointer list-none items-center gap-1 rounded-sm hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-details-marker]:hidden">
                  <ChevronDown className="size-3 transition-transform group-open:rotate-180" aria-hidden="true" />
                  网页导航（{b.items.length} 项）
                </summary>
                <p className="mt-1 leading-relaxed">{b.items.join("　")}</p>
              </details>
            );
          case "cells":
            return (
              <ul key={idx} className="my-2 flex flex-wrap gap-x-4 gap-y-1 font-sans text-sm text-muted-foreground">
                {b.items.map((c, j) => (
                  <li key={j}>{highlight(c, terms)}</li>
                ))}
              </ul>
            );
          case "meta":
            return (
              <p key={idx} className="mb-4 font-sans text-xs text-muted-foreground tabular-nums">
                {b.text}
              </p>
            );
          case "heading":
            return (
              <h3 key={idx} className="mt-6 mb-1.5 font-sans text-[15px] font-semibold text-foreground">
                {highlight(b.text, terms)}
              </h3>
            );
          case "para":
            return (
              <p key={idx} className="mb-2.5">
                {highlight(b.text, terms)}
              </p>
            );
          case "attachment":
            return (
              <p key={idx} className="my-1.5 flex items-start gap-2 font-sans text-sm">
                <span className="shrink-0 text-muted-foreground">{b.label}</span>
                <a href="#" className="inline-flex min-w-0 items-start gap-1 text-primary hover:underline">
                  <Paperclip className="mt-1 size-3.5 shrink-0" aria-hidden="true" />
                  <span>{b.title}</span>
                </a>
              </p>
            );
          case "sign":
            return (
              <p key={idx} className="mt-6 text-right leading-relaxed">
                {b.lines.map((l) => (
                  <span key={l} className="block">
                    {l}
                  </span>
                ))}
              </p>
            );
          case "footer":
            return (
              <p key={idx} className={cn("font-sans text-[11px] text-muted-foreground", idx === firstFooter ? "mt-8" : "mt-1")}>
                {b.text}
              </p>
            );
        }
      })}
    </article>
  );
}

function Reader({ focusMode = false }: { focusMode?: boolean }) {
  const title = "关于组织开展2026年度“交通银行残疾大学生励志奖”奖学金中国科学技术大学评选工作的通知";
  const blocks = normalizeReading(READER_RAW, title);
  return (
    <div className="flex h-full min-h-0 w-full flex-1 flex-col overflow-hidden bg-background md:bg-muted md:p-3">
      <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden bg-background md:rounded-xl md:border md:border-border md:shadow-xs">
        <div className="shrink-0 border-b border-border/70 px-4 py-3 md:px-5">
          <div className="flex items-start justify-between gap-3">
            <h2 className="font-serif text-lg leading-snug font-bold text-balance text-foreground">{title}</h2>
            <div className="flex shrink-0 items-center gap-1">
              <Button
                type="button"
                variant="ghost"
                size="xs"
                className="hidden h-auto min-h-7 rounded-full px-2.5 py-1 text-xs text-muted-foreground hover:text-foreground lg:inline-flex"
              >
                <Maximize2 className="size-3.5" aria-hidden="true" />
                {focusMode ? "还原" : "全宽"}
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="xs"
                className="h-auto min-h-7 rounded-full px-2.5 py-1 text-xs text-muted-foreground hover:text-foreground"
              >
                <X className="size-3.5" aria-hidden="true" />
                <span className="hidden lg:inline">关闭</span>
                <span className="lg:hidden">返回列表</span>
              </Button>
            </div>
          </div>
          <p className="mt-1 text-xs text-muted-foreground tabular-nums">
            中科大校团委青春科大 › 通知公告
            <span className="ml-3">发布于 2026-10-12</span>
            <span className="ml-3">20.4 KB</span>
          </p>

          <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
            <Tabs defaultValue="text">
              <TabsList className="h-auto min-h-8 rounded-full bg-muted p-0.5">
                <TabsTrigger value="text" className="h-auto min-h-7 rounded-full px-3 py-1 text-xs">
                  正文
                </TabsTrigger>
                <TabsTrigger value="relations" className="h-auto min-h-7 rounded-full px-3 py-1 text-xs tabular-nums">
                  附件与相关 (7)
                </TabsTrigger>
              </TabsList>
            </Tabs>

            <div className="flex items-center gap-1.5">
              <div
                role="group"
                aria-label="命中位置"
                className="inline-flex items-center gap-0.5 rounded-full bg-muted px-1 py-0.5 text-xs text-muted-foreground tabular-nums"
              >
                <span className="px-1.5">第 1 / 10 处命中</span>
                <Button type="button" variant="ghost" size="icon-xs" aria-label="上一处命中" className="rounded-full">
                  <ChevronUp aria-hidden="true" />
                </Button>
                <Button type="button" variant="ghost" size="icon-xs" aria-label="下一处命中" className="rounded-full">
                  <ChevronDown aria-hidden="true" />
                </Button>
              </div>
              <Button
                asChild
                variant="outline"
                size="xs"
                className="h-auto min-h-7 rounded-full px-3 py-1 text-xs shadow-none"
              >
                <a href="#">
                  <ExternalLink className="size-3" aria-hidden="true" />
                  查看官网
                </a>
              </Button>
            </div>
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-5 md:px-6">
          <ReadingBody blocks={blocks} terms={TERMS} />
        </div>

        <div className="flex shrink-0 items-center justify-between gap-2 border-t border-border/70 bg-muted/35 px-4 py-2 text-xs text-muted-foreground tabular-nums">
          <span className="truncate">来源：中科大校团委青春科大　收录于 2026-11-24</span>
          <button type="button" className="shrink-0 rounded-sm hover:text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring">
            查看原始文本
          </button>
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* 页面                                                                 */
/* ------------------------------------------------------------------ */

function ResultsPane({ withSynthesis = false }: { withSynthesis?: boolean }) {
  return (
    <div className="flex h-full min-h-0 flex-col bg-background">
      <div className="min-h-0 flex-1 overflow-y-auto px-4 pt-3 pb-8 md:px-6">
        <div className="mx-auto max-w-[760px] space-y-3">
          <div className="border-b border-border/70 pb-3">
            <FilterBar />
          </div>
          <ResultsToolbar shown={25} total={344} hasSynthesis={withSynthesis} />
          {withSynthesis ? <SynthesisPanel /> : null}
          <ul className="space-y-0.5">
            {HITS.map((hit, idx) => (
              <ResultItem key={hit.id} hit={hit} terms={TERMS} selected={idx === 0 && !withSynthesis} />
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}

function ScreenResultsReader() {
  return (
    <DemoFrame id="results-reader" title="2 结果页 + 阅读器（lg 以上左右分栏；手机只显示列表）" files="App.tsx · ResultList.tsx · DocInspector.tsx">
      <ResultsHeader query="奖学金 评选" />
      <main className="flex min-h-0 flex-1 overflow-hidden">
        <div className="h-full min-w-0 flex-1 lg:max-w-[54%]">
          <ResultsPane />
        </div>
        <div className="hidden h-full min-w-0 flex-1 border-l border-border/70 lg:flex">
          <Reader />
        </div>
      </main>
    </DemoFrame>
  );
}

function ScreenReaderFocus() {
  return (
    <DemoFrame id="reader" title="3 阅读器单独显示（手机，或桌面“全宽”）" files="DocInspector.tsx · design/reading.ts">
      <ResultsHeader query="奖学金 评选" />
      <main className="flex min-h-0 flex-1 overflow-hidden">
        <Reader focusMode />
      </main>
    </DemoFrame>
  );
}

function ScreenSynthesis() {
  return (
    <DemoFrame id="synthesis" title="4 要点整理（最多 3 条，结果列表留在首屏）" files="SynthesisPanel.tsx · App.tsx">
      <ResultsHeader query="奖学金 评选" />
      <main className="min-h-0 flex-1 overflow-hidden">
        <ResultsPane withSynthesis />
      </main>
    </DemoFrame>
  );
}

function ScreenStates() {
  return (
    <DemoFrame id="states" title="5 状态集" files="ResultList.tsx · FilterBar.tsx" fixedHeight={false}>
      <div className="mx-auto w-full max-w-[760px] space-y-8 px-4 py-6 md:px-6">
        <div>
          <DemoNote>筛选后的计数（P0-1）：格式 = PDF</DemoNote>
          <div className="space-y-3">
            <FilterBar activeFormat="PDF 文件" />
            <ResultsToolbar shown={14} total={1083} filtered />
          </div>
        </div>

        <div>
          <DemoNote>只命中一部分检索词（P0-2）：搜 “qwxzv 不存在的东西 zzkq”</DemoNote>
          <div className="space-y-3">
            <ResultsToolbar shown={25} total={177} />
            <PartialMatchNote missing={["qwxzv", "zzkq"]} />
            <ul>
              <ResultItem hit={PARTIAL_HIT} terms={["东西", "不存在"]} />
            </ul>
          </div>
        </div>

        <div>
          <DemoNote>扫描件 PDF：没有摘要，元信息行说明原因</DemoNote>
          <ul>
            <ResultItem hit={SCAN_HIT} terms={["指南"]} />
          </ul>
        </div>

        <div>
          <DemoNote>多选汇总模式：类型图标的位置换成复选框</DemoNote>
          <div className="space-y-3">
            <div className="flex min-h-8 flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground tabular-nums">
              <p>找到约 344 份<span className="ml-2">显示前 25 份</span></p>
              <div className="flex items-center gap-1.5">
                <span className="font-medium text-foreground">已选 2 篇</span>
                <Button type="button" size="xs" className="h-auto min-h-7 rounded-full px-3 py-1 text-xs">
                  <Sparkles className="size-3" aria-hidden="true" />
                  汇总所选
                </Button>
                <Button type="button" variant="ghost" size="xs" className="h-auto min-h-7 rounded-full px-2.5 py-1 text-xs">
                  取消
                </Button>
              </div>
            </div>
            <ul>
              <ResultItem hit={HITS[1]} terms={TERMS} selectMode checked />
              <ResultItem hit={HITS[2]} terms={TERMS} selectMode checked />
              <ResultItem hit={HITS[3]} terms={TERMS} selectMode />
            </ul>
          </div>
        </div>

        <div>
          <DemoNote>加载中</DemoNote>
          <div className="space-y-1" aria-busy="true">
            {[0, 1, 2].map((n) => (
              <div key={n} className="flex gap-3 px-3 py-3">
                <Skeleton className="mt-0.5 size-4 shrink-0 rounded-sm bg-secondary" />
                <div className="flex-1 space-y-2">
                  <Skeleton className="h-3 w-1/3 bg-secondary" />
                  <Skeleton className="h-4 w-3/4 bg-secondary" />
                  <Skeleton className="h-3.5 w-11/12 bg-secondary" />
                </div>
              </div>
            ))}
          </div>
        </div>

        <div>
          <DemoNote>没有结果（只在后端真的返回 0 条时出现）</DemoNote>
          <div className="rounded-2xl bg-muted/60 px-6 py-8 text-center">
            <h2 className="text-base font-semibold text-balance text-foreground">没有符合筛选的文档</h2>
            <p className="mt-1 mb-4 text-xs text-pretty text-muted-foreground">
              当前筛选：PDF 文件、中科大少年班学院。去掉一个条件，或换个更短的关键词。
            </p>
            <Button type="button" size="sm" className="h-auto min-h-8 gap-1.5 rounded-full px-4 py-1.5 text-xs">
              <RotateCcw className="size-3.5" aria-hidden="true" />
              清除筛选
            </Button>
          </div>
        </div>

        <div>
          <DemoNote>请求失败</DemoNote>
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
          >
            <div>
              <p className="font-medium">搜索服务没有响应</p>
              <p className="mt-0.5 text-xs opacity-90">Failed to fetch</p>
              <p className="mt-0.5 text-xs opacity-90">确认 18000 端口上的检索服务正在运行，然后重试。</p>
            </div>
            <Button
              type="button"
              variant="outline"
              size="xs"
              className="h-auto min-h-7 rounded-full px-3 py-1 text-xs text-foreground shadow-none"
            >
              重试
            </Button>
          </div>
        </div>
      </div>
    </DemoFrame>
  );
}

function ScreenHome() {
  return (
    <DemoFrame id="home" title="1 首页（保持现状，只统一站名）" files="App.tsx · Header.tsx · SearchComposer.tsx · ActionChips.tsx">
      <header className="flex min-h-14 shrink-0 items-center justify-between gap-3 px-4 py-2 md:px-6">
        <button type="button" className="flex items-center gap-2 rounded-full py-1 pr-2 outline-none focus-visible:ring-2 focus-visible:ring-ring">
          <img src="../public/ustc-emblem.png" alt="中国科学技术大学" className="size-6 rounded-full object-contain" />
          <span className="text-sm font-semibold text-foreground">中科大校内文库</span>
        </button>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-auto min-h-8 gap-1.5 rounded-full px-3 py-1 text-xs font-normal text-muted-foreground hover:text-foreground"
        >
          <Building2 className="size-3.5" aria-hidden="true" />
          收录站点 26
        </Button>
      </header>
      <main className="flex flex-1 flex-col items-center justify-center px-4 pb-16">
        <section className="w-full max-w-[720px] space-y-6">
          <div className="space-y-2 text-center">
            <h1 className="text-2xl font-bold text-balance text-foreground md:text-3xl">搜中科大通知、制度与申请表</h1>
            <p className="text-sm text-muted-foreground">覆盖教务、研究生院与各院系官网，支持在线阅读与附件直达</p>
          </div>
          <form>
            <div className="flex flex-col gap-2.5 rounded-2xl border border-input bg-card px-4 pt-3.5 pb-3 shadow-xs focus-within:border-primary/50 focus-within:ring-2 focus-within:ring-ring/15">
              <label htmlFor="demo-hero" className="sr-only">
                搜索校内文档
              </label>
              <textarea
                id="demo-hero"
                rows={2}
                placeholder="想找什么？比如：转专业申请表、奖学金评选、软件学院培养方案…"
                className="w-full resize-none border-0 bg-transparent text-[15.5px] leading-relaxed text-foreground outline-none placeholder:text-muted-foreground"
              />
              <div className="flex items-center justify-between gap-2">
                <Button
                  type="button"
                  variant="ghost"
                  size="xs"
                  aria-pressed="false"
                  className="h-auto min-h-7 gap-1.5 rounded-full px-3 py-1 text-xs font-normal text-muted-foreground hover:bg-muted hover:text-foreground"
                >
                  <Paperclip className="size-3.5" aria-hidden="true" />
                  只看可下载文件
                </Button>
                <Button type="submit" disabled className="h-auto min-h-8 gap-1.5 rounded-full px-4 py-1.5 text-xs font-medium">
                  <Search className="size-3.5" aria-hidden="true" />
                  搜索
                </Button>
              </div>
            </div>
          </form>
        </section>
      </main>
    </DemoFrame>
  );
}

export function Demo() {
  return (
    <div className="min-h-dvh bg-secondary">
      <div className="bg-foreground px-4 py-3 text-sm text-background">
        <p className="font-semibold">中科大校内文库 · 目标设计演示</p>
        <p className="mt-1 text-xs opacity-75">
          黑色条是演示说明，不要照抄。规范见 web/DESIGN.md，改动清单见 web/design/CHANGES.md，源码见 web/design/demo.tsx。
        </p>
        <nav className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
          <a href="#home" className="underline">1 首页</a>
          <a href="#results-reader" className="underline">2 结果页 + 阅读器</a>
          <a href="#reader" className="underline">3 阅读器</a>
          <a href="#synthesis" className="underline">4 要点整理</a>
          <a href="#states" className="underline">5 状态集</a>
        </nav>
      </div>
      <ScreenHome />
      <ScreenResultsReader />
      <ScreenReaderFocus />
      <ScreenSynthesis />
      <ScreenStates />
    </div>
  );
}
