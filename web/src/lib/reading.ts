export type ReadingBlock =
  | { kind: "nav"; items: string[] }
  | { kind: "cells"; items: string[] }
  | { kind: "table"; rows: string[][] }
  | { kind: "meta"; text: string }
  | { kind: "heading"; text: string }
  | { kind: "para"; text: string }
  | { kind: "attachment"; label: string; title: string }
  | { kind: "sign"; lines: string[] }
  | { kind: "footer"; text: string };

const SENTENCE_PUNCT = /[。；！？，、,;!?]/;
const TERMINAL_END = /[。；！？：:…”」）)!?;]$/;
const LIST_MARKER = /^(\d+[.、．]|（\d+）|\(\d+\)|[①-⑩])/;
const HEADING = /^([一二三四五六七八九十]+、|第[一二三四五六七八九十百]+[章节条])/;
const META = /^(发布时间|发布日期|发布者|来源|作者|点击|浏览次数|阅读次数)[:：]/;
const ATTACHMENT = /^(附件\s*\d*)\s*[:：]\s*(.*)$/;
const DATE_LINE = /^\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日$/;
const FOOTER = /(Copyright|©|版权所有|邮编[:：]?\s*\d{6})/i;
const ICON_GLYPHS = /[\uE000-\uF8FF]/g;
const BARE_NUMBER = /^\d{1,4}$/;
const PDF_PAGE_NO = /^(?:[-—–\s]*\d{1,3}[\s—–-]*|第\s*\d+\s*页(?:\s*[/／共]\s*\d+\s*页?)?)$/;
const OFFICE_TYPES = new Set(["doc", "docx", "xls", "xlsx", "ppt", "pptx"]);

const SHORT_MAX_CHARS = 8;
const SHORT_MIN_RUN = 4;
const BODY_START_CHARS = 20;

function isShortLine(line: string): boolean {
  return (
    line.length <= SHORT_MAX_CHARS &&
    !SENTENCE_PUNCT.test(line) &&
    !DATE_LINE.test(line) &&
    !BARE_NUMBER.test(line)
  );
}

function parsePipeRow(line: string): string[] | null {
  if (!line.includes("|")) return null;
  const cells = line
    .split("|")
    .map((c) => c.trim())
    .filter((c) => c.length > 0);
  if (cells.length < 2) return null;
  const deduped: string[] = [];
  for (const cell of cells) {
    if (deduped.length === 0 || deduped[deduped.length - 1] !== cell) {
      deduped.push(cell);
    }
  }
  return deduped.length >= 2 ? deduped : null;
}

export function normalizeReading(raw: string, title: string, docType?: string): ReadingBlock[] {
  const isPdf = docType === "pdf";
  const isOffice = Boolean(docType && OFFICE_TYPES.has(docType));
  const lines = raw
    .replace(/\r\n/g, "\n")
    .split("\n")
    .map((l) => l.replace(ICON_GLYPHS, "").trim())
    .filter((l) => l.length > 0 && l !== title.trim() && !(isPdf && PDF_PAGE_NO.test(l)));

  const blocks: ReadingBlock[] = [];
  let bodyStarted = false;
  let footerSeen = false;
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    const firstRow = parsePipeRow(line);
    if (firstRow) {
      const rows: string[][] = [firstRow];
      let j = i + 1;
      while (j < lines.length) {
        const nextRow = parsePipeRow(lines[j]);
        if (!nextRow) break;
        rows.push(nextRow);
        j += 1;
      }
      blocks.push({ kind: "table", rows });
      bodyStarted = true;
      i = j;
      continue;
    }

    if (isShortLine(line)) {
      let j = i;
      while (j < lines.length && isShortLine(lines[j]) && !parsePipeRow(lines[j])) j += 1;
      if (j - i >= SHORT_MIN_RUN) {
        const items = lines.slice(i, j);
        blocks.push(bodyStarted && !footerSeen ? { kind: "cells", items } : { kind: "nav", items });
        i = j;
        continue;
      }
    }

    if (FOOTER.test(line)) {
      footerSeen = true;
      blocks.push({ kind: "footer", text: line });
      i += 1;
      continue;
    }

    if (META.test(line)) {
      if (line.replace(META, "").trim()) blocks.push({ kind: "meta", text: line });
      i += 1;
      continue;
    }

    if (HEADING.test(line)) {
      blocks.push({ kind: "heading", text: line });
      i += 1;
      continue;
    }

    const att = ATTACHMENT.exec(line);
    if (att) {
      const inlineTitle = att[2].trim();
      blocks.push({ kind: "attachment", label: att[1], title: inlineTitle || (lines[i + 1] ?? "") });
      i += inlineTitle ? 1 : 2;
      continue;
    }

    if (DATE_LINE.test(line)) {
      const prev = blocks[blocks.length - 1];
      if (prev && prev.kind === "para" && prev.text.length <= 12) {
        blocks[blocks.length - 1] = { kind: "sign", lines: [prev.text, line] };
      } else {
        blocks.push({ kind: "sign", lines: [line] });
      }
      i += 1;
      continue;
    }

    const prev = blocks[blocks.length - 1];
    const startsWithPunct = /^[，。；：、）)”」]/.test(line);
    const keepOfficeFieldSeparate = isOffice && line.length <= 16 && !SENTENCE_PUNCT.test(line);
    if (
      prev &&
      prev.kind === "para" &&
      !keepOfficeFieldSeparate &&
      (startsWithPunct || (!TERMINAL_END.test(prev.text) && !LIST_MARKER.test(line)))
    ) {
      prev.text += line;
    } else {
      blocks.push({ kind: "para", text: line });
    }
    const last = blocks[blocks.length - 1];
    if (last.kind === "para" && last.text.length >= BODY_START_CHARS) bodyStarted = true;
    i += 1;
  }

  return blocks;
}
