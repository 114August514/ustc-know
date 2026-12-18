import { isDocumentId } from "./state";
import type { Context, Evidence } from "./api";
import type { components } from "./api/schema";

export type ReaderDocument = components["schemas"]["DocumentResponse"];
export type ReaderAnalysis = components["schemas"]["AnalysisResponse"];

export async function bodySha256(body: string) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(body));
  return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("");
}

// The results view has no full document. Reject impossible references here,
// then check the source body before highlighting or displaying an answer.
export function validSpan(id: string, e: Evidence) {
  return isDocumentId(id) && !!e && e.document_id === id &&
    typeof e.body_sha256 === "string" && /^[a-f0-9]{64}$/.test(e.body_sha256) &&
    Number.isSafeInteger(e.paragraph) && e.paragraph > 0 &&
    Number.isSafeInteger(e.start) && Number.isSafeInteger(e.end) &&
    e.start >= 0 && e.end > e.start && typeof e.quote === "string" &&
    e.quote.trim().length > 0 && !/[\r\n]/.test(e.quote) && Array.from(e.quote).length === e.end - e.start;
}

// Server spans count Unicode code points in the original, unnormalised body.
// Convert just the verified range to JS string indices. Never search by quote:
// the same sentence may occur in several paragraphs, including other years.
export function citationRange(doc: ReaderDocument, sha: string, e: Evidence) {
  if (!validSpan(doc.document_id, e) || sha !== e.body_sha256 || e.end > doc.body.length) return null;

  let index = 0;
  let start = 0;
  let paragraph = 1;
  for (let offset = 0; offset < e.end; offset++) {
    if (offset === e.start) start = index;
    const cp = doc.body.codePointAt(index);
    if (cp === undefined) return null;
    if (cp === 13 || (cp === 10 && doc.body[index - 1] !== "\r")) paragraph++;
    index += cp > 0xffff ? 2 : 1;
  }
  return paragraph === e.paragraph && doc.body.slice(start, index) === e.quote
    ? { start, end: index }
    : null;
}

export function readerLinks(context: Context, doc: ReaderDocument) {
  const links: { official?: string; pdf?: string; csv?: string } = {};
  if (context.backend !== doc.backend || context.snapshot_id !== doc.snapshot_id) return links;
  if (context.demo) {
    if (context.backend !== "sqlite" || !/^[a-f0-9]{64}$/.test(context.snapshot_id) ||
        doc.access_note === "requires_authentication" || doc.access_note === "public_metadata_only" ||
        doc.parse_status === "metadata_only") return links;
    if (doc.document_id === "4bf25fa902914288" && doc.format === "pdf") links.pdf = "/transfer-guide.pdf";
    const csv = "/api/v2/demo/transfer-form.csv?backend=sqlite&snapshot_id=" + context.snapshot_id;
    if (doc.document_id === "9a0964c2f0b9d0c8" && doc.demo_download_url === csv) links.csv = csv;
    return links;
  }
  try {
    const url = new URL(doc.canonical_url);
    const host = url.hostname.replace(/\.+$/, "");
    if ((url.protocol === "http:" || url.protocol === "https:") && !url.username && !url.password &&
        host && host !== "invalid" && !host.endsWith(".invalid")) links.official = url.href;
  } catch {
    // Missing or malformed source URLs do not create clickable actions.
  }
  return links;
}

export function documentIds(values: unknown, self: string): string[] {
  if (!Array.isArray(values)) return [];
  return [...new Set(values.filter((id): id is string =>
    isDocumentId(id) && id !== self))];
}

export function canReadText(doc: ReaderDocument) {
  return (doc.parse_status === "complete" || doc.parse_status === "partial") &&
    doc.access_note !== "requires_authentication" && doc.access_note !== "public_metadata_only" &&
    Boolean(doc.body.trim());
}

export function textNotice(doc: ReaderDocument, demo: boolean) {
  if (doc.access_note === "requires_authentication") {
    return demo ? "这是受限条目的演示样例，仅收录基本信息。" : "仅收录基本信息，查看正文需要登录来源系统。";
  }
  if (doc.parse_status === "metadata_only" || doc.access_note === "public_metadata_only") {
    return "仅收录基本信息，没有可供阅读的正文。";
  }
  if (doc.parse_status === "unreadable_scan") return "扫描件未识别出可读文字。";
  if (doc.parse_status === "js_only") return "此页面需要动态加载，暂未收录可读文字。";
  if (!canReadText(doc)) return "暂未提取到正文。";
  if (doc.parse_status === "partial") return "只提取了部分正文，速读和提问仅覆盖已提取的文字。";
  return doc.access_note;
}

// Derived from V1's normalizeReading. Clean only the reading view. Keep all
// source cells in order, including repeated values and empty form fields.
type Block =
  | { kind: "table"; rows: string[][] }
  | { kind: "fields"; items: string[] }
  | { kind: "para" | "heading" | "meta" | "sign"; text: string };

export function normalizeReading(doc: ReaderDocument) {
  const blocks: Block[] = [];
  const file = /^(pdf|docx?|xlsx?|pptx?)$/.test(doc.format);
  const title = doc.title.replace(/\.(pdf|docx?|xlsx?|pptx?|zip)$/i, "").trim();
  for (const row of doc.body.split(/\r\n?|\n/)) {
    const source = row.replace(/[\uFEFF\uE000-\uF8FF]/g, "");
    const line = source.trim();
    if (!line || line === doc.title || line === title || /^窗体(顶端|底端)$/.test(line)) continue;
    if (doc.format === "pdf" && /^第\s*\d+\s*页(\s*[/／共]\s*\d+\s*页?)?$/.test(line)) continue;
    const prev = blocks[blocks.length - 1];
    if (source.includes("\t") || line.includes("|")) {
      const cells = source.includes("\t") ? source.split("\t") : line.replace(/^\||\|$/g, "").split("|");
      const values = cells.map(cell => cell.trim());
      if (prev?.kind === "table") prev.rows.push(values);
      else blocks.push({ kind: "table", rows: [values] });
    } else if (/^(发布时间|发布日期|发布者|来源|作者|点击|浏览次数|阅读次数)[:：]|Copyright|©|版权所有/i.test(line)) {
      blocks.push({ kind: "meta", text: line });
    } else if (line.length <= 32 && !line.includes("。") &&
               /^([一二三四五六七八九十]+、|第[一二三四五六七八九十百]+[章节条])/.test(line)) {
      blocks.push({ kind: "heading", text: line });
    } else if (/^\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日$/.test(line)) {
      blocks.push({ kind: "sign", text: line });
    } else if (file && line.length <= 44 && /[\u4e00-\u9fff]/.test(line) &&
               /\s/.test(line) && !/[。；！？，、,;!?]/.test(line)) {
      blocks.push({ kind: "fields", items: line.split(/\s+/) });
    } else if (prev?.kind === "para" && file && !/[。；！？：:…”」）)!?;]$/.test(prev.text) &&
               !/^(\d+[.、．]|（\d+）|\(\d+\)|[①-⑩])/.test(line) && line.length > 16) {
      prev.text += line;
    } else {
      blocks.push({ kind: "para", text: line });
    }
  }
  return blocks;
}
