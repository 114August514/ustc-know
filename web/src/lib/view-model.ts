import { DEPT_TYPE_LABELS, DOC_KIND_LABELS } from "../api";
import type { FeedTopic, SearchFilters, SourceItem } from "../types";

/** First page size. The search and feed APIs reject limits above 50. */
export const RESULT_PAGE_SIZE = 25;
export const RESULT_LIMIT_MAX = 50;

export const DEPT_TYPE_ORDER = ["admin", "college", "research_inst", "support"] as const;
const DEPT_TYPES = new Set<string>(DEPT_TYPE_ORDER);

const FEED_TOPICS = new Set<FeedTopic>([
  "all",
  "deadlines",
  "forms",
  "policy",
  "curriculum",
  "guide",
  "opportunity",
]);

export interface CampusSystemLink {
  name: string;
  detail: string;
  url: string;
  keywords?: string[];
}

export interface CampusSystemGroup {
  id: string;
  label: string;
  links: CampusSystemLink[];
}

/**
 * Static shortcuts to campus systems. These are outbound links only:
 * the app does not sign in or collect data from them.
 */
export const CAMPUS_SYSTEM_GROUPS: CampusSystemGroup[] = [
  {
    id: "study",
    label: "教务与学习",
    links: [
      { name: "综合教务", detail: "选课与成绩", url: "https://jw.ustc.edu.cn", keywords: ["教务", "选课", "查成绩", "课表", "jw"] },
      { name: "本科培养方案", detail: "课程目录", url: "https://catalog.ustc.edu.cn", keywords: ["培养方案", "课程目录", "catalog"] },
      { name: "Blackboard", detail: "课程平台", url: "https://bb.ustc.edu.cn", keywords: ["bb", "黑板", "网课", "作业"] },
      { name: "研究生信息平台", detail: "培养与学籍", url: "https://yjs1.ustc.edu.cn", keywords: ["研究生", "yjs", "学籍"] },
      { name: "本科科研实践", detail: "大研计划", url: "https://rstar.ustc.edu.cn", keywords: ["大研", "rstar", "大学生研究计划"] },
    ],
  },
  {
    id: "research",
    label: "实践与科研工具",
    links: [
      { name: "创新实践基地", detail: "3D 打印预约", url: "https://booking.ipb.ustc.edu.cn", keywords: ["3d打印", "3d", "创新基地", "ipb"] },
      { name: "工程实践中心", detail: "设备预约", url: "https://booking.epc-ietc.ustc.edu.cn", keywords: ["金工", "工程实践", "epc"] },
      { name: "虚拟实验平台", detail: "Vlab", url: "https://vlab.ustc.edu.cn", keywords: ["vlab", "虚拟机", "虚拟实验"] },
      { name: "开源镜像站", detail: "软件源", url: "https://mirrors.ustc.edu.cn", keywords: ["镜像", "mirrors", "软件源"] },
      { name: "LUG 文档", detail: "Linux 用户协会", url: "https://lug.ustc.edu.cn/wiki/", keywords: ["lug", "linux", "wiki"] },
      { name: "超算中心", detail: "计算资源", url: "https://scc.ustc.edu.cn", keywords: ["超算", "scc", "集群"] },
    ],
  },
  {
    id: "life",
    label: "门户、学工与生活",
    links: [
      { name: "智慧门户", detail: "统一入口", url: "https://i.ustc.edu.cn", keywords: ["门户", "信息门户", "一网通办"] },
      { name: "学工一体化", detail: "事务办理", url: "https://xgyth.ustc.edu.cn", keywords: ["学工", "xgyth", "请假", "资助"] },
      { name: "双创基金", detail: "项目预约", url: "https://cxcy.ustc.edu.cn", keywords: ["双创", "大创", "cxcy"] },
      { name: "科大邮箱", detail: "邮件", url: "https://email.ustc.edu.cn", keywords: ["邮箱", "邮件", "mail", "email"] },
      { name: "科大网盘", detail: "云存储", url: "https://pan.ustc.edu.cn", keywords: ["网盘", "云盘", "pan"] },
      { name: "图书馆", detail: "馆藏与座位", url: "https://lib.ustc.edu.cn", keywords: ["图书", "借书", "座位", "lib"] },
      { name: "就业信息网", detail: "招聘与实习", url: "https://job.ustc.edu.cn", keywords: ["就业", "招聘", "实习", "job"] },
      { name: "青春科大", detail: "校团委", url: "https://young.ustc.edu.cn", keywords: ["团委", "青春科大", "young"] },
      { name: "校医院", detail: "就诊服务", url: "https://hospital.ustc.edu.cn", keywords: ["医院", "挂号", "体检", "hospital"] },
      { name: "心理健康中心", detail: "咨询预约", url: "https://smile.ustc.edu.cn", keywords: ["心理", "咨询", "smile"] },
    ],
  },
];

/** Match direct campus system shortcuts for a search query (Google OneBox style). */
export function matchCampusSystems(query: string, limit = 3): CampusSystemLink[] {
  const q = query.trim().toLowerCase();
  if (q.length < 2) return [];
  const scored: Array<{ link: CampusSystemLink; score: number }> = [];
  for (const group of CAMPUS_SYSTEM_GROUPS) {
    for (const link of group.links) {
      const name = link.name.toLowerCase();
      const detail = link.detail.toLowerCase();
      const kws = (link.keywords || []).map((k) => k.toLowerCase());
      let score = 0;
      if (name === q || kws.includes(q)) score = 100;
      else if (name.includes(q) || q.includes(name)) score = 80;
      else if (kws.some((k) => k.length >= 2 && (k.includes(q) || q.includes(k)))) score = 60;
      else if (detail.includes(q)) score = 40;
      if (score > 0) scored.push({ link, score });
    }
  }
  scored.sort((a, b) => b.score - a.score);
  const seen = new Set<string>();
  const out: CampusSystemLink[] = [];
  for (const item of scored) {
    if (seen.has(item.link.url)) continue;
    seen.add(item.link.url);
    out.push(item.link);
    if (out.length >= limit) break;
  }
  return out;
}

export interface ActiveFilterChip {
  key: "site_id" | "dept_type" | "doc_kind" | "doc_type" | "year" | "attachments_only" | "opportunity_only" | "sort_by";
  label: string;
}

const DOC_TYPE_FILTER_LABELS: Record<string, string> = {
  pdf: "PDF 文件",
  "docx,doc": "Word 文档",
  "xlsx,xls": "Excel 表格",
  html: "校内网页",
};

/** Summarize active search filters as removable chips shown above the result list. */
export function buildActiveFilterChips(
  filters: SearchFilters,
  sources: SourceItem[],
  activeTopic: FeedTopic | null,
): ActiveFilterChip[] {
  const chips: ActiveFilterChip[] = [];
  if (filters.site_id) {
    const siteName = sources.find((s) => s.site_id === filters.site_id)?.site_name || filters.site_id;
    chips.push({ key: "site_id", label: siteName });
  }
  if (filters.dept_type && activeTopic !== null) {
    chips.push({ key: "dept_type", label: DEPT_TYPE_LABELS[filters.dept_type] || filters.dept_type });
  }
  if (filters.doc_kind) {
    chips.push({ key: "doc_kind", label: DOC_KIND_LABELS[filters.doc_kind] || filters.doc_kind });
  }
  if (filters.doc_type) {
    chips.push({ key: "doc_type", label: DOC_TYPE_FILTER_LABELS[filters.doc_type] || filters.doc_type });
  }
  if (filters.year.trim()) {
    chips.push({ key: "year", label: `${filters.year.trim()} 年` });
  }
  if (filters.attachments_only) {
    chips.push({ key: "attachments_only", label: "只看可下载文件" });
  }
  if (filters.opportunity_only) {
    chips.push({ key: "opportunity_only", label: "聚焦学习科研" });
  }
  return chips;
}

export interface ViewLocation {
  q: string;
  topic: FeedTopic | null;
  site: string;
  deptType: string;
  docKind: string;
  year: string;
  doc: string;
}

export function emptyViewLocation(): ViewLocation {
  return { q: "", topic: null, site: "", deptType: "", docKind: "", year: "", doc: "" };
}

export function readViewLocation(search: string): ViewLocation {
  const raw = search.startsWith("?") ? search.slice(1) : search;
  const params = new URLSearchParams(raw);
  const topicRaw = (params.get("topic") || "").trim();
  const deptTypeRaw = (params.get("dept_type") || "").trim();
  const year = (params.get("year") || "").trim();
  return {
    q: (params.get("q") || "").trim(),
    topic: FEED_TOPICS.has(topicRaw as FeedTopic) ? (topicRaw as FeedTopic) : null,
    site: (params.get("site") || "").trim(),
    deptType: DEPT_TYPES.has(deptTypeRaw) ? deptTypeRaw : "",
    docKind: (params.get("doc_kind") || "").trim(),
    year: /^\d{4}$/.test(year) ? year : "",
    doc: (params.get("doc") || "").trim(),
  };
}

export function writeViewLocation(loc: ViewLocation): string {
  const params = new URLSearchParams();
  if (loc.q) params.set("q", loc.q);
  if (loc.topic && FEED_TOPICS.has(loc.topic)) params.set("topic", loc.topic);
  if (loc.site) params.set("site", loc.site);
  if (loc.deptType && DEPT_TYPES.has(loc.deptType)) params.set("dept_type", loc.deptType);
  if (loc.docKind) params.set("doc_kind", loc.docKind);
  if (loc.year) params.set("year", loc.year);
  if (loc.doc) params.set("doc", loc.doc);
  const serialized = params.toString();
  return serialized ? `?${serialized}` : "";
}

export type DeadlineKind = "past" | "today" | "upcoming" | "undated" | "incomplete" | "plain";

export interface DeadlinePresentation {
  kind: DeadlineKind;
  label: string;
}

function pad(value: number): string {
  return String(value).padStart(2, "0");
}

function daysBetween(today: Date, target: Date): number {
  const start = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate());
  const end = Date.UTC(target.getFullYear(), target.getMonth(), target.getDate());
  return Math.round((end - start) / 86_400_000);
}

function validDate(year: number, month: number, day: number): Date | null {
  if (month < 1 || month > 12 || day < 1 || day > 31) return null;
  const target = new Date(year, month - 1, day);
  if (target.getFullYear() !== year || target.getMonth() !== month - 1 || target.getDate() !== day) return null;
  return target;
}

const FULL_DATE = /(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日|(\d{4})[./-](\d{1,2})[./-](\d{1,2})/;
const MONTH_DAY = /(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*日/;
const YEAR_MONTH = /(\d{4})\s*年\s*(\d{1,2})\s*月(?!\s*\d)/;

/**
 * Interpret a deadline phrase extracted from the document body.
 * Publication dates are intentionally not an input: a publish date is not a deadline.
 */
export function describeDeadline(text: string, today = new Date()): DeadlinePresentation {
  const raw = text.replace(/\s+/g, " ").trim();
  if (!raw) return { kind: "plain", label: "" };

  const full = FULL_DATE.exec(raw);
  if (full) {
    const year = Number(full[1] || full[4]);
    const month = Number(full[2] || full[5]);
    const day = Number(full[3] || full[6]);
    const target = validDate(year, month, day);
    if (!target) return { kind: "incomplete", label: "截止日期不完整，无法判断是否已截止" };
    const shown = `${year}-${pad(month)}-${pad(day)}`;
    const delta = daysBetween(today, target);
    if (delta < 0) return { kind: "past", label: `已截止（${shown}）` };
    if (delta === 0) return { kind: "today", label: `今日截止（${shown}）` };
    return { kind: "upcoming", label: `距截止 ${delta} 天（${shown}）` };
  }

  const monthDay = MONTH_DAY.exec(raw);
  if (monthDay) {
    const month = Number(monthDay[1]);
    const day = Number(monthDay[2]);
    if (!validDate(2024, month, day)) return { kind: "incomplete", label: "截止日期不完整，无法判断是否已截止" };
    return { kind: "undated", label: `截止 ${month}月${day}日（未注明年份）` };
  }

  if (YEAR_MONTH.test(raw)) {
    return { kind: "incomplete", label: "只写到月份，无法判断是否已截止" };
  }

  return { kind: "plain", label: raw };
}

export function formatSnapshotDate(builtAt: string | null | undefined): string {
  if (!builtAt) return "";
  const match = /^(\d{4}-\d{2}-\d{2})/.exec(builtAt.trim());
  return match ? match[1] : "";
}

/** Strip private-use icon glyphs and repeated navigation breadcrumb runs from snippets. */
export function cleanSnippet(text: string | null | undefined): string {
  if (!text) return "";
  let cleaned = text.replace(/[\uE000-\uF8FF]/g, " ").replace(/\s+/g, " ").trim();
  cleaned = cleaned.replace(
    /(?:(?:当前位置|您当前的位置|首页|新闻中心|通知公告|新闻动态|学院新闻|公告通知|最新动态|学术动态|设为首页|加入收藏)\s*[:：>》|/·-]?\s*){2,}/g,
    " ",
  );
  return cleaned.replace(/\s+/g, " ").trim();
}

/** Map raw backend/transport errors into calm, actionable user copy without stack jargon. */
export function formatUserError(msg: string | null | undefined): string {
  const raw = (msg || "").trim();
  if (!raw) return "服务暂时没有响应，请稍后重试。";
  if (/Neither HBase REST nor SQLite FTS5|503|Service Unavailable|Failed to fetch/i.test(raw)) {
    return "检索索引暂未就绪，请稍后重试，或点击右上角「校内系统」直达校内官网。";
  }
  return raw;
}

/** Return the next limit to request, or null when the current page is already complete or capped. */
export function nextResultLimit(currentLimit: number, received: number): number | null {
  if (received < currentLimit || currentLimit >= RESULT_LIMIT_MAX) return null;
  return Math.min(RESULT_LIMIT_MAX, currentLimit + RESULT_PAGE_SIZE);
}

export interface RelationBuckets<A, R> {
  parent: A | null;
  attachments: A[];
  related: R[];
}

/** Keep the more specific role when one document is both an attachment and a related hit. */
export function dedupeRelations<A extends { doc_id: string }, R extends { doc_id: string }>(input: {
  selfId?: string | null;
  parent: A | null;
  attachments: A[];
  related: R[];
}): RelationBuckets<A, R> {
  const seen = new Set<string>();
  if (input.selfId) seen.add(input.selfId);

  let parent: A | null = null;
  if (input.parent?.doc_id && !seen.has(input.parent.doc_id)) {
    seen.add(input.parent.doc_id);
    parent = input.parent;
  }

  const attachments: A[] = [];
  for (const item of input.attachments) {
    if (!item.doc_id || seen.has(item.doc_id)) continue;
    seen.add(item.doc_id);
    attachments.push(item);
  }

  const related: R[] = [];
  for (const item of input.related) {
    if (!item.doc_id || seen.has(item.doc_id)) continue;
    seen.add(item.doc_id);
    related.push(item);
  }

  return { parent, attachments, related };
}
