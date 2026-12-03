// 阅读器的“正文整理”参考实现（规则说明见 DESIGN.md 第 6 节）。
// 这是纯函数：只决定正文怎么显示，不修改 content_text。
// 实现时可以复制到 src/lib/reading.ts 再使用。

export type ReadingBlock =
  | { kind: "nav"; items: string[] } // 页头/页尾导航：默认折叠
  | { kind: "cells"; items: string[] } // 正文里的短行（表格单元、名单）：紧凑排列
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
const ICON_GLYPHS = /[\uE000-\uF8FF]/g; // 网页图标字体留下的私用区字符
const BARE_NUMBER = /^\d{1,4}$/; // “2026”这类被行内元素拆出来的数字，接回句子

const SHORT_MAX_CHARS = 8;
const SHORT_MIN_RUN = 4;
const BODY_START_CHARS = 20; // 出现第一段 ≥20 字的段落后，算作进入正文

// 短行：≤8 字、不含句中标点、不是落款日期、不是裸数字
function isShortLine(line: string): boolean {
  return (
    line.length <= SHORT_MAX_CHARS &&
    !SENTENCE_PUNCT.test(line) &&
    !DATE_LINE.test(line) &&
    !BARE_NUMBER.test(line)
  );
}

export function normalizeReading(raw: string, title: string): ReadingBlock[] {
  const lines = raw
    .split("\n")
    .map((l) => l.replace(ICON_GLYPHS, "").trim())
    .filter((l) => l.length > 0 && l !== title.trim());

  const blocks: ReadingBlock[] = [];
  let bodyStarted = false;
  let footerSeen = false;
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];

    // 连续 ≥4 行短行：正文开始前或页脚之后是导航，正文中间是表格/名单
    if (isShortLine(line)) {
      let j = i;
      while (j < lines.length && isShortLine(lines[j])) j += 1;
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
      // “来源：”后面没有内容时整行丢弃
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

    // 句子在行内元素处被拆开：上一段没以句末标点结束、本行也不是新列表项 → 接上
    const prev = blocks[blocks.length - 1];
    const startsWithPunct = /^[，。；：、）)”」]/.test(line);
    if (
      prev &&
      prev.kind === "para" &&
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
