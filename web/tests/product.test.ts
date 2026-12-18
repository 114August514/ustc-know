import { expect, test } from "bun:test"
import { validReply } from "../src/answers"
import {
  canSelect,
  pageSources,
  type Listing,
  bound,
  searchParams,
  verifySelection,
  type Context,
} from "../src/api"
import { filtered, parseView, remaining, toggleRow } from "../src/state"
import { bodySha256, citationRange, readerLinks, normalizeReading, type ReaderDocument } from "../src/readerUtils"

const ctx: Context = { demo: true, backend: "sqlite", snapshot_id: "f".repeat(64), asOf: "2026-12-18" }
const id = "c".repeat(16)
const doc: ReaderDocument = {
  backend: ctx.backend,
  snapshot_id: ctx.snapshot_id,
  document_id: id,
  body: "𠀋 A\u0301\r\n\r\n同一句\n同一句",
  source_id: "demo",
  source_name: "测试",
  title: "公告",
  format: "html",
  parent_url: null,
  department_type: "office",
  published_date: null,
  parse_status: "complete",
  collected_at: "2026-12-10T08:00:00Z",
  access_note: null,
  canonical_url: "https://teaching.example.invalid/notice",
}

test("typed filters survive navigation, but a change resets both paging and the reader", () => {
  const state = {
    q: "转专业",
    source: "demo",
    year: 2026,
    format: "pdf",
    attachments: true,
    sort: "newest",
    offset: 10,
    doc: id,
  }
  const view = parseView(state)
  expect(view).toEqual(state)
  const changed = filtered(view, { year: 2025 })
  expect(changed).toEqual({
    q: "转专业",
    source: "demo",
    year: 2025,
    format: "pdf",
    attachments: true,
    sort: "newest",
  })
  expect(searchParams(ctx, view)).toMatchObject({
    q: "转专业",
    attachments_only: true,
    source_id: "demo",
    year: 2026,
    offset: 10,
  })
  expect(searchParams(ctx, filtered(view, { dept: "admin" })).department_type).toBe("office")
  expect(parseView({ q: 2026, year: 100, source: "?x", doc: "bad", offset: -1, sort: "null" })).toEqual({
    q: "2026",
  })
})

test("date display uses the supplied snapshot reference date", () => {
  expect(remaining("2026-12-22", ctx.asOf)).toBe("距截止 4 天")
  expect(remaining("2026-12-16", ctx.asOf)).toBe("已截止")
  expect(remaining(ctx.asOf, ctx.asOf)).toBe("今日截止")
})

test("selections retain ordered source details from previous pages", () => {
  const a = { id: "d1", source: "teaching", deadline: "2026-12-22" }
  const b = { id: "d2", source: "aid", deadline: "2026-12-20" }
  const both = toggleRow(toggleRow([], a), b)
  expect(both).toEqual([a, b])
  expect(toggleRow(both, { ...a, source: "ignored" })).toEqual([b])
  expect(
    toggleRow(
      Array.from({ length: 12 }, (_, i) => ({ id: String(i) })),
      a,
    ),
  ).toHaveLength(12)
})

test("do not accept stale responses, guessed sources or a changed selection order", () => {
  expect(() => bound(ctx, { ...doc, backend: "hbase" })).toThrow()
  expect(() => bound(ctx, { ...doc, snapshot_id: "e".repeat(64) })).toThrow()
  expect(() => bound(ctx, doc, "a".repeat(16))).toThrow()
  const ids = ["a".repeat(16), "b".repeat(16)]
  const data = {
    backend: ctx.backend,
    snapshot_id: ctx.snapshot_id,
    selected_ids: ids,
    mode: "extractive" as const,
    items: ids.map((document_id) => ({ document_id, title: "测试", evidence: [] })),
  }
  expect(verifySelection(ids, data)).toHaveLength(2)
  const invalid = ["wrong"]
  expect(() =>
    verifySelection(invalid, {
      ...data,
      selected_ids: invalid,
      items: [{ ...data.items[0], document_id: invalid[0] }],
    }),
  ).toThrow()
  const quote = { document_id: ids[0], paragraph: 1, body_sha256: "f".repeat(64), start: 0, end: 2, quote: "𠀋文" }
  const selectionWith = (patch: Partial<typeof quote>) => ({
    ...data,
    items: [{ ...data.items[0], evidence: [{ ...quote, ...patch }] }, data.items[1]],
  })
  expect(verifySelection(ids, selectionWith({}))).toHaveLength(2)
  for (const patch of [
    { body_sha256: "x" },
    { paragraph: 0 },
    { start: -1 },
    { quote: "𠀋" },
    { document_id: ids[1] },
  ]) {
    expect(() => verifySelection(ids, selectionWith(patch))).toThrow()
  }
  expect(() => verifySelection(ids, { ...data, items: data.items.toReversed() })).toThrow()
  expect(() => verifySelection(["a"], data)).toThrow()
})

test("exact offsets remain associated with the second repeated line after an astral character", async () => {
  const sha = await bodySha256(doc.body)
  const start = Array.from(doc.body.slice(0, doc.body.lastIndexOf("同一句"))).length
  const e = { document_id: id, body_sha256: sha, paragraph: 4, start, end: start + 3, quote: "同一句" }
  const range = citationRange(doc, sha, e)!
  expect(doc.body.slice(range.start, range.end)).toBe(e.quote)
  expect(range.start).toBe(doc.body.lastIndexOf("同一句"))
  for (const wrong of [
    { document_id: "other" },
    { quote: "另一句" },
    { paragraph: 3 },
    { start: 0 },
    { body_sha256: "0".repeat(64) },
  ])
    expect(citationRange(doc, sha, { ...e, ...wrong })).toBeNull()
})

test("PDF, official origin and blank-form links are not interchangeable", () => {
  expect(readerLinks(ctx, doc)).toEqual({})
  expect(readerLinks(ctx, { ...doc, format: "pdf", document_id: "4bf25fa902914288" }).pdf).toBe(
    "/transfer-guide.pdf",
  )
  const form = { ...doc, document_id: "9a0964c2f0b9d0c8", demo_download_url: "https://example.invalid/override" }
  expect(readerLinks(ctx, form).csv).toBeUndefined()
  expect(
    readerLinks({ ...ctx, demo: false }, { ...doc, canonical_url: "javascript:alert(1)" }).official,
  ).toBeUndefined()
  expect(readerLinks(ctx, { ...form, access_note: "requires_authentication" })).toEqual({})
  expect(
    normalizeReading({ ...doc, body: "一、办理期限。学生须在窗口关闭前上传本人签字的申请表。" }).at(0)?.kind,
  ).toBe("para")
})

test("page scope preserves order but skips duplicates, older editions and restrictions", () => {
  const row: Listing = {
    id,
    title: "通知",
    source: "a",
    format: "html",
    published: null,
    snippet: "原文",
    form: false,
  }
  const other = { ...row, id: "another" }
  const template = { ...row, id: "form", snippet: "", form: true }
  const closed = { ...row, id: "hidden", restricted: true }
  const old = { ...row, id: "old", newer: id }
  expect(canSelect(closed)).toBe(false)
  expect(canSelect({ ...row, snippet: "" })).toBe(false)
  expect(pageSources([closed, old, template, other, row, other])).toEqual([other, row])
  expect(pageSources([closed, old, template])).toEqual([template])
  expect(pageSources([closed, old])).toEqual([])
  expect(pageSources(Array.from({ length: 9 }, (_, i) => ({ ...row, id: String(i) })))).toHaveLength(6)
})

test("a reply cannot change the requested mode, model or evidence numbering", () => {
  const reply = {
    backend: ctx.backend,
    snapshot_id: ctx.snapshot_id,
    document_id: id,
    mode: "model",
    model: "demo",
    status: "evidence_found" as const,
    claims: [{ text: "答复", refs: [1] }],
    evidence: [{ document_id: id, body_sha256: "0".repeat(64), start: 0, end: 1, paragraph: 1, quote: "示" }],
  }
  expect(validReply(reply, "demo")).toBe(true)
  expect(validReply(reply)).toBe(false)
  expect(validReply({ ...reply, model: "other" }, "demo")).toBe(false)
  expect(validReply({ ...reply, status: "insufficient_evidence" }, "demo")).toBe(false)
  expect(validReply({ ...reply, mode: "extractive_fallback" }, "demo")).toBe(false)
  expect(validReply({ ...reply, mode: "extractive", claims: [] })).toBe(true)
  for (const refs of [[], [0], [2], [1.5]]) {
    expect(validReply({ ...reply, claims: [{ text: "无有效出处", refs }] }, "demo")).toBe(false)
  }
})
