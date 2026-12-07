import { describe, expect, test } from "bun:test";
import {
  CAMPUS_SYSTEM_GROUPS,
  cleanSnippet,
  dedupeRelations,
  describeDeadline,
  formatSnapshotDate,
  formatUserError,
  nextResultLimit,
  readViewLocation,
  RESULT_LIMIT_MAX,
  writeViewLocation,
} from "./view-model";

const TODAY = new Date(2026, 11, 7);

describe("view location", () => {
  test("round-trips the shareable search fields and drops unknown topics", () => {
    const parsed = readViewLocation("?q=%E5%9F%B9%E5%85%BB%E6%96%B9%E6%A1%88&topic=forms&site=gradschool&doc_kind=policy&year=2026&doc=abc123&ignored=1");
    expect(parsed).toEqual({
      q: "培养方案",
      topic: "forms",
      site: "gradschool",
      docKind: "policy",
      year: "2026",
      doc: "abc123",
    });
    expect(writeViewLocation(parsed)).toBe("?q=%E5%9F%B9%E5%85%BB%E6%96%B9%E6%A1%88&topic=forms&site=gradschool&doc_kind=policy&year=2026&doc=abc123");
  });

  test("rejects an unknown topic and a partial year instead of inventing state", () => {
    const parsed = readViewLocation("?topic=nope&year=26");
    expect(parsed.topic).toBeNull();
    expect(parsed.year).toBe("");
    expect(writeViewLocation(parsed)).toBe("");
  });

  test("preserves site-only filter links without search terms", () => {
    const parsed = readViewLocation("?site=physics&year=2026");
    expect(parsed.site).toBe("physics");
    expect(parsed.year).toBe("2026");
    expect(writeViewLocation(parsed)).toBe("?site=physics&year=2026");
  });
});

describe("snippet and error copy", () => {
  test("strips PUA glyphs and repeated navigation prefixes from snippets", () => {
    expect(cleanSnippet("关于奖学金评选的通知 通知公告 通知公告 首页 通知公告 \uE660 2026年奖学金评选通知\uE675")).toBe(
      "关于奖学金评选的通知 2026年奖学金评选通知",
    );
  });

  test("translates backend unavailable errors into student-friendly Chinese guidance", () => {
    expect(formatUserError("Neither HBase REST nor SQLite FTS5 index is available")).toContain("常用系统");
  });
});

describe("deadlines", () => {
  test("distinguishes past, today and upcoming full dates", () => {
    expect(describeDeadline("请于2026年12月1日前提交", TODAY)).toEqual({
      kind: "past",
      label: "已截止（2026-12-01）",
    });
    expect(describeDeadline("2026年12月7日24:00前完成报名", TODAY).kind).toBe("today");
    expect(describeDeadline("截止时间：2026年12月20日", TODAY)).toEqual({
      kind: "upcoming",
      label: "距截止 13 天（2026-12-20）",
    });
  });

  test("does not treat a month-day or a month-only phrase as a confirmed countdown", () => {
    expect(describeDeadline("3月1日前报名", TODAY)).toEqual({
      kind: "undated",
      label: "截止 3月1日（未注明年份）",
    });
    expect(describeDeadline("有效期至2026年12月", TODAY).kind).toBe("incomplete");
    expect(describeDeadline("2026年13月40日截止", TODAY).kind).toBe("incomplete");
  });

  test("keeps a phrase that has no calendar date", () => {
    expect(describeDeadline("请尽快提交材料", TODAY)).toEqual({
      kind: "plain",
      label: "请尽快提交材料",
    });
  });
});

describe("snapshot and paging", () => {
  test("reads the calendar date from the index timestamp", () => {
    expect(formatSnapshotDate("2026-12-07T03:11:39Z")).toBe("2026-12-07");
    expect(formatSnapshotDate("")).toBe("");
    expect(formatSnapshotDate("not-a-date")).toBe("");
  });

  test("stops at the API limit and when the server already returned a short page", () => {
    expect(nextResultLimit(25, 25)).toBe(50);
    expect(nextResultLimit(25, 24)).toBeNull();
    expect(nextResultLimit(RESULT_LIMIT_MAX, RESULT_LIMIT_MAX)).toBeNull();
  });
});

describe("relation dedupe", () => {
  test("keeps an attachment once and drops the same id from related documents", () => {
    const result = dedupeRelations({
      selfId: "self",
      parent: { doc_id: "parent" },
      attachments: [
        { doc_id: "child" },
        { doc_id: "child" },
        { doc_id: "sib" },
      ],
      related: [
        { doc_id: "sib" },
        { doc_id: "parent" },
        { doc_id: "other" },
        { doc_id: "self" },
      ],
    });
    expect(result.parent?.doc_id).toBe("parent");
    expect(result.attachments.map((item) => item.doc_id)).toEqual(["child", "sib"]);
    expect(result.related.map((item) => item.doc_id)).toEqual(["other"]);
  });
});

describe("campus systems", () => {
  test("keeps the three static groups as outbound https links", () => {
    expect(CAMPUS_SYSTEM_GROUPS.map((group) => group.links.length)).toEqual([5, 6, 10]);
    const urls = CAMPUS_SYSTEM_GROUPS.flatMap((group) => group.links.map((link) => link.url));
    expect(new Set(urls).size).toBe(urls.length);
    expect(urls.every((url) => url.startsWith("https://"))).toBe(true);
  });
});
