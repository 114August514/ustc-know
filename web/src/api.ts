import createClient from "openapi-fetch"
import { validSpan } from "./readerUtils"
import type { components, paths } from "./api/schema"
import { isDocumentId, PAGE, QUICK_QUERY, type View } from "./state"

export const APP_NAME = "科大知道"
type Models = components["schemas"]
export type Context = {
  backend: "sqlite" | "hbase"
  snapshot_id: string
  demo: boolean
  privateView?: Models["PrivateViewInfo"]
  asOf: string
  model?: string
}
export function viewLabel(ctx: Context) {
  return ctx.privateView ? "本机阅览" : ctx.demo ? "虚构演示" : ""
}
export type Evidence = Models["EvidenceOut"]
export type Anchor = { evidence: Evidence; label: string; nonce: number }
export type Source = Models["SourceOut"]
export type Listing = {
  id: string
  title: string
  source: string
  name?: string | null
  department?: string | null
  format: string
  published: string | null
  snippet: string
  form: boolean
  deadline?: string | null
  time?: string | null
  evidence?: Evidence | null
  hint?: string | null
  newer?: string | null
  formId?: string | null
  restricted?: boolean
  loginRequired?: boolean
}

const client = createClient<paths>({ credentials: "omit", cache: "no-store", redirect: "error" })
type Bound = { backend: string; snapshot_id: string; document_id?: string }
class ApiError extends Error {
  constructor(readonly status: number) {
    super("Request unavailable")
  }
}
function unpack<T>(response: { data?: T; response: Response }): T {
  if (!response.response.ok || !response.data) throw new ApiError(response.response.status)
  return response.data
}
export function bound<T extends Bound>(ctx: Context, payload: T, id?: string) {
  if (
    ctx.backend !== payload.backend ||
    ctx.snapshot_id !== payload.snapshot_id ||
    (id !== undefined && payload.document_id !== id)
  )
    throw new ApiError(409)
  return payload
}
export function errorText(e: unknown) {
  if (e instanceof ApiError) {
    if (e.status === 409) return "资料版本已变更，请回到首页重新检索。"
    if (e.status === 404) return "当前资料中找不到这份文档。"
    if (e.status === 422) return "请检查检索词、成对引号和筛选条件。"
    if (e.status === 403) return "当前没有访问权限。"
  }
  return "无法读取资料，请检查服务连接后重试。"
}
const formats: Record<string, string> = {
  html: "网页",
  pdf: "PDF",
  doc: "Word",
  docx: "Word",
  xls: "Excel",
  xlsx: "Excel",
  ppt: "PPT",
  pptx: "PPT",
  zip: "压缩包",
  other: "其他文件",
}
export const formatLabel = (format: string) => formats[format] ?? format
const identity = ({ backend, snapshot_id }: Context) => ({ backend, snapshot_id })
const itemParams = (ctx: Context, id: string) => ({ path: { document_id: id }, query: identity(ctx) })

export async function health(signal: AbortSignal): Promise<Context> {
  const r = unpack(await client.GET("/healthz", { signal }))
  if (
    r.status !== "ok" ||
    !/^[a-f0-9]{64}$/.test(r.snapshot_id) ||
    !(r.backend === "sqlite" || r.backend === "hbase")
  )
    throw new ApiError(409)
  return {
    backend: r.backend,
    snapshot_id: r.snapshot_id,
    privateView: r.private_view ?? undefined,
    demo: !r.private_view && r.demo === true,
    model: !r.private_view && r.demo === true ? r.model || undefined : undefined,
    asOf: r.demo_date || new Date().toLocaleDateString("sv-SE", { timeZone: "Asia/Shanghai" }),
  }
}
export async function sources(ctx: Context, signal: AbortSignal) {
  return bound(ctx, unpack(await client.GET("/api/v2/sources", { params: { query: identity(ctx) }, signal })))
    .items
}
export async function readDocument(ctx: Context, id: string, signal: AbortSignal) {
  return bound(
    ctx,
    unpack(
      await client.GET("/api/v2/documents/{document_id}", {
        params: itemParams(ctx, id),
        signal,
      }),
    ),
    id,
  )
}
export async function analyzeDocument(ctx: Context, id: string, signal: AbortSignal) {
  return bound(
    ctx,
    unpack(
      await client.GET("/api/v2/documents/{document_id}/analysis", {
        params: itemParams(ctx, id),
        signal,
      }),
    ),
    id,
  )
}
function questionOptions(ctx: Context, useModel: boolean) {
  if (useModel && (!ctx.demo || !ctx.model)) throw new ApiError(403)
  return useModel ? { "X-Demo-Question": "confirmed" } : {}
}
export async function askDocument(
  ctx: Context,
  id: string,
  question: string,
  signal: AbortSignal,
  useModel = false,
) {
  const data = bound(
    ctx,
    unpack(
      await client.POST("/api/v2/documents/{document_id}/questions", {
        params: itemParams(ctx, id),
        body: { question, use_model: useModel },
        headers: questionOptions(ctx, useModel),
        signal,
      }),
    ),
    id,
  )
  if (data.evidence.some((e) => e.document_id !== id)) throw new ApiError(409)
  return data
}
export async function askSelection(
  ctx: Context,
  ids: string[],
  question: string,
  signal: AbortSignal,
  useModel: boolean,
) {
  const data = bound(
    ctx,
    unpack(
      await client.POST("/api/v2/selection/questions", {
        params: { query: identity(ctx) },
        body: { document_ids: ids, question, use_model: useModel },
        headers: questionOptions(ctx, useModel),
        signal,
      }),
    ),
  )
  if (
    data.selected_ids.length !== ids.length ||
    ids.some((id, i) => data.selected_ids[i] !== id) ||
    data.evidence.some((e) => !ids.includes(e.document_id))
  )
    throw new ApiError(409)
  return data
}
export async function readAttachments(ctx: Context, id: string, offset: number, signal: AbortSignal) {
  return bound(
    ctx,
    unpack(
      await client.GET("/api/v2/documents/{document_id}/attachments", {
        params: { path: { document_id: id }, query: { ...identity(ctx), offset, limit: 20 } },
        signal,
      }),
    ),
  )
}
export function verifySelection(ids: string[], data: Models["SelectionResponse"]) {
  if (
    ids.length !== data.selected_ids.length ||
    ids.length !== data.items.length ||
    ids.some(
      (id, i) =>
        !isDocumentId(id) ||
        data.selected_ids[i] !== id ||
        data.items[i]?.document_id !== id ||
        data.items[i].evidence.some((e) => !validSpan(id, e)),
    )
  )
    throw new ApiError(409)
  return data.items
}
// The automatic scope follows visible order, never an old version or a
// restricted record. Manual choices remain separate even for a single ID.
export function canSelect(row: Listing) {
  return !row.restricted && Boolean(row.snippet || row.form)
}
export function pageSources(rows: Listing[]) {
  const readable = rows.filter((row) => canSelect(row) && !row.newer)
  const notices = readable.filter((row) => !row.form)
  const source = notices.length ? notices : readable
  return source.filter((row, i) => source.findIndex((r) => r.id === row.id) === i).slice(0, 6)
}

export async function summary(ctx: Context, ids: string[], signal: AbortSignal) {
  return verifySelection(
    ids,
    bound(
      ctx,
      unpack(
        await client.POST("/api/v2/selection/summary", {
          params: { query: identity(ctx) },
          signal,
          body: { document_ids: ids },
        }),
      ),
    ),
  )
}
export function searchParams(ctx: Context, v: View) {
  let department = v.dept
  if (ctx.demo && v.dept === "admin") department = "office"
  if (ctx.demo && v.dept === "support") department = "service"
  return {
    ...identity(ctx),
    as_of: ctx.asOf,
    offset: v.offset ?? 0,
    limit: PAGE,
    q: v.q || (v.topic && QUICK_QUERY[v.topic]) || "",
    department_type: department,
    source_id: v.source,
    format: v.format,
    year: v.year,
    attachments_only: v.attachments,
  }
}
export async function list(ctx: Context, v: View, signal: AbortSignal) {
  const query = searchParams(ctx, v)
  if (v.topic === "deadlines" || v.topic === "forms") {
    const kind = v.topic === "forms" ? "form" : v.undated ? "undated_deadline" : "deadline"
    const data = bound(
      ctx,
      unpack(await client.GET("/api/v2/feed", { params: { query: { ...query, kind } }, signal })),
    )
    if (
      data.items.some(
        (d) => !isDocumentId(d.document_id) || (d.evidence != null && !validSpan(d.document_id, d.evidence)),
      )
    )
      throw new ApiError(409)
    const items: Listing[] = data.items.map((d) => ({
      id: d.document_id,
      title: d.title,
      source: d.source_id,
      published: d.published_date ?? null,
      format: d.format,
      form: kind === "form",
      deadline: kind === "form" ? null : d.date,
      time: d.time,
      evidence: d.evidence,
      snippet: d.evidence?.quote ?? "",
      hint: v.undated ? "年份未注明" : d.certainty?.startsWith("inferred") ? "年份推定" : undefined,
    }))
    return { items, total: data.total, next: data.next_offset }
  }
  const sort = v.sort || (v.q ? "relevance" : "newest")
  const data = bound(
    ctx,
    unpack(await client.GET("/api/v2/search", { params: { query: { ...query, sort } }, signal })),
  )
  if (
    data.items.some(
      (d) =>
        !isDocumentId(d.document_id) ||
        (d.form_id != null && !isDocumentId(d.form_id)) ||
        (d.newer_version_id != null && !isDocumentId(d.newer_version_id)),
    )
  )
    throw new ApiError(409)
  const items: Listing[] = data.items.map((d) => ({
    id: d.document_id,
    title: d.title,
    source: d.source_id,
    name: d.source_name,
    department: d.department_type,
    published: d.published_date,
    format: d.format,
    form: d.is_form,
    formId: d.form_id,
    deadline: d.deadline,
    snippet: d.snippet,
    newer: d.newer_version_id,
    loginRequired: d.access_note === "requires_authentication",
    restricted: d.access_note === "requires_authentication" || d.access_note === "public_metadata_only",
  }))
  return { items, total: data.total, next: data.next_offset }
}
