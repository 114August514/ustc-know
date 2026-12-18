export const topics = [
  ["deadlines", "近期截止", "近期报名与截止"],
  ["forms", "申请表", "常用申请表与模板"],
  ["policy", "制度办法", "奖助推免与制度"],
  ["curriculum", "培养方案", "培养方案与学籍"],
  ["guide", "办事指南", "办事指南与服务"],
  ["opportunity", "科研交流", "科研交流与机会"],
  ["all", "全部动态", "全校最新动态"],
] as const
export type Topic = typeof topics[number][0]
export const departments = [
  ["", "全部"], ["admin", "职能部门"], ["college", "学院 / 学系"],
  ["research_inst", "科研机构"], ["support", "公共平台"],
] as const
export function deptName(value?: string | null) {
  const id = value === "office" ? "admin" : value === "service" ? "support" : value
  return departments.find(t => t[0] === id)?.[1] || ""
}
export const QUICK_QUERY: Partial<Record<Topic, string>> = {
  policy: "办法 制度 奖学金 推免",
  curriculum: "培养方案 学籍 选课 学分",
  guide: "指南 办理 校车 图书馆",
  opportunity: "科研 交流 大研 竞赛",
}
export const PAGE = 10
// Keep the original row so a cross-page selection retains its source and date.
export function toggleRow<T extends {id:string}>(current:T[], row:T):T[] {
  return current.some(x=>x.id===row.id) ? current.filter(x=>x.id!==row.id) : [...current,row].slice(0,12)
}
export type View = {
  q?: string; topic?: Topic; dept?: string; source?: string; format?: string; year?: number
  attachments?: boolean; sort?: "newest" | "relevance"; offset?: number; doc?: string; undated?: boolean
  snapshot?: string; backend?: "sqlite" | "hbase"
}

export function isDocumentId(value: unknown): value is string {
  return typeof value === "string" && /^[a-f0-9]{16}$/.test(value)
}

export function parseView(input: Record<string, unknown>): View {
  const text = (v: unknown) => typeof v === "string" ? v : ""
  const out: View = {}
  const q = typeof input.q === "number" ? String(input.q) : text(input.q).trim()
  if (q) out.q = q.slice(0, 300)
  const topic = topics.find(([key]) => key === input.topic)?.[0]
  if (topic) out.topic = topic
  if (departments.some(([key]) => key && key === input.dept)) out.dept = text(input.dept)
  if (/^[a-z0-9_-]{1,128}$/i.test(text(input.source))) out.source = text(input.source)
  if (/^[a-z0-9]{1,16}$/.test(text(input.format))) out.format = text(input.format)
  const year = Number(input.year)
  if (Number.isInteger(year) && year >= 1900 && year <= 2100) out.year = year
  if (input.attachments === true || input.attachments === 1) out.attachments = true
  if (input.sort === "newest" || input.sort === "relevance") out.sort = input.sort
  if (input.undated === true && topic === "deadlines") out.undated = true
  const offset = Number(input.offset)
  if (Number.isSafeInteger(offset) && offset > 0) out.offset = offset
  if (isDocumentId(input.doc)) out.doc = input.doc
  if (/^[a-f0-9]{64}$/.test(text(input.snapshot))) out.snapshot = text(input.snapshot)
  if (input.backend === "sqlite" || input.backend === "hbase") out.backend = input.backend
  return out
}

export function filtered(view: View, patch: Partial<View>): View {
  return parseView({ ...view, ...patch, doc: undefined, offset: undefined })
}

export function remaining(day: string, asOf: string) {
  const delta = Math.round((Date.parse(day) - Date.parse(asOf)) / 86400000)
  if (!Number.isFinite(delta)) return "日期未注明"
  if (delta < 0) return "已截止"
  if (delta === 0) return "今日截止"
  if (delta === 1) return "明日截止"
  return "距截止 " + delta + " 天"
}

export function localHistory(key: string): string[] {
  try {
    const items = JSON.parse(localStorage.getItem(key) || "[]")
    return Array.isArray(items) ? items.filter(x => typeof x === "string" && x.length <= 300).slice(0, 6) : []
  } catch { return [] }
}
