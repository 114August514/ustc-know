"""Evaluate HBase search quality and latency across 18 realistic USTC queries."""

from __future__ import annotations

import argparse
import statistics
import time
from pathlib import Path

import httpx

DEFAULT_QUERIES = [
    ("奖学金 评选", "学生奖励与资助"),
    ("教学 管理办法", "教务处制度"),
    ("研究生 招生 简章", "研招信息"),
    ("就业 招聘 实习", "就业与实习"),
    ("国际 交流 暑校", "国合部项目"),
    ("计算机学院 下载", "计算机学院文档"),
    ("软件学院 培养", "软件学院文档"),
    ("数学科学学院 通知", "数院文档"),
    ("信息科学技术学院 附件", "信院附件"),
    ("超算 账号 申请", "超算资源支持"),
    ("图书馆 电子资源 访问", "图书馆资源"),
    ("财务 报销 规定", "行政财务噪音对比"),
    ("团委 志愿 社会实践", "团委学生活动"),
    ("本科 助教 申请表", "课程助教"),
    ("成绩 录入 操作手册", "教学系统附件"),
    ("学科 竞赛 认定", "竞赛规则与认定"),
    ("校园 安全 防范", "行政保卫噪音对比"),
    ("网络中心 校园网", "网络服务支持"),
]


def evaluate_search(api_base: str, out_md: Path) -> dict:
    base = api_base.rstrip("/")
    stats = httpx.get(f"{base}/api/stats", timeout=10.0).json()

    rows_md: list[str] = []
    latencies_ms: list[float] = []
    attachment_hits_total = 0
    total_top5_hits = 0
    opp_filtered_diff = 0

    for idx, (query, category) in enumerate(DEFAULT_QUERIES, start=1):
        t0 = time.perf_counter()
        resp = httpx.get(f"{base}/api/search", params={"q": query, "limit": 5}, timeout=15.0)
        resp.raise_for_status()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(elapsed_ms)
        data = resp.json()

        resp_opp = httpx.get(
            f"{base}/api/search",
            params={"q": query, "opportunity_only": "true", "limit": 5},
            timeout=15.0,
        )
        opp_data = resp_opp.json()

        hits = data.get("hits", [])
        opp_hits = opp_data.get("hits", [])
        if [h["doc_id"] for h in hits] != [h["doc_id"] for h in opp_hits]:
            opp_filtered_diff += 1

        att_cnt = sum(1 for h in hits if h["doc_type"] != "html")
        attachment_hits_total += att_cnt
        total_top5_hits += len(hits)

        top3_str = " / ".join(
            f"`[{h['doc_type']}]` {h['title'][:26]} ({h['site_id']}, {h['score']})" for h in hits[:3]
        ) or "(无命中)"
        rows_md.append(
            f"| {idx} | {query} | {category} | {data['total_candidates']} | {len(opp_hits)} | {elapsed_ms:.1f} | {att_cnt}/{len(hits)} | {top3_str} |"
        )

    avg_ms = statistics.mean(latencies_ms)
    sorted_lat = sorted(latencies_ms)
    p95_ms = sorted_lat[min(len(sorted_lat) - 1, int(len(sorted_lat) * 0.95))]
    att_ratio = (attachment_hits_total / total_top5_hits * 100.0) if total_top5_hits else 0.0

    md_lines = [
        "# 校内文件搜索引擎评测报告（18 条真实 Query）",
        "",
        f"- 语料规模：**{stats.get('doc_count', 0)}** 篇文档，**{stats.get('term_count', 0)}** 个倒排词项，平均词长 `{stats.get('avgdl', 0)}`",
        f"- 批次：`{stats.get('run_id', '-')}`（构建时间 `{stats.get('built_at', '-')}`）",
        f"- 平均查询耗时：**{avg_ms:.1f} ms**，P95 耗时：**{p95_ms:.1f} ms**",
        f"- Top-5 中附件（PDF/Office）占比：**{attachment_hits_total}/{total_top5_hits} ({att_ratio:.1f}%)**",
        f"- `opportunity_only=true` 对 Top-5 产生去噪差异的查询数：**{opp_filtered_diff}/{len(DEFAULT_QUERIES)}**",
        "",
        "| # | Query | 场景 | 候选召回 | 机会过滤后Top5 | 耗时(ms) | Top5附件 | Top-3 命中结果（格式/站点/BM25分） |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | --- |",
        *rows_md,
        "",
    ]
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(md_lines), encoding="utf-8")
    return {
        "queries": len(DEFAULT_QUERIES),
        "avg_ms": round(avg_ms, 1),
        "p95_ms": round(p95_ms, 1),
        "attachment_hits_top5": attachment_hits_total,
        "total_top5_hits": total_top5_hits,
        "opp_filtered_diff": opp_filtered_diff,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate search API across 18 USTC queries.")
    parser.add_argument("--api", default="http://127.0.0.1:18000")
    parser.add_argument("--out", type=Path, default=Path("report/artifacts/search_eval.md"))
    args = parser.parse_args(argv)

    res = evaluate_search(args.api, args.out)
    print(f"[EVAL] {res} -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
