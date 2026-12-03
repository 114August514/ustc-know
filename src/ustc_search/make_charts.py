"""Generate 300-DPI analytics figures from the crawled USTC corpus and HBase stats."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.font_manager as fm
import matplotlib.pyplot as plt


def _configure_cjk_font() -> str:
    available = {f.name for f in fm.fontManager.ttflist}
    for candidate in (
        "Noto Sans CJK SC",
        "Noto Sans CJK JP",
        "Sarasa Gothic SC",
        "Sarasa UI SC",
        "WenQuanYi Micro Hei",
        "DejaVu Sans",
    ):
        if candidate in available:
            plt.rcParams["font.sans-serif"] = [candidate, "DejaVu Sans"]
            plt.rcParams["axes.unicode_minus"] = False
            return candidate
    # Fallback: match any CJK font dynamically
    for f in fm.fontManager.ttflist:
        if any(k in f.name for k in ("Noto Sans CJK", "Sarasa", "CJK")):
            plt.rcParams["font.sans-serif"] = [f.name, "DejaVu Sans"]
            plt.rcParams["axes.unicode_minus"] = False
            return f.name
    plt.rcParams["axes.unicode_minus"] = False
    return "DejaVu Sans"


def generate_figures(input_jsonl: Path, figures_dir: Path) -> list[Path]:
    font_used = _configure_cjk_font()
    figures_dir.mkdir(parents=True, exist_ok=True)

    records_by_url: dict[str, dict] = {}
    with input_jsonl.open("r", encoding="utf-8") as fin:
        for line in fin:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            records_by_url[rec["canonical_url"]] = rec
    docs = list(records_by_url.values())
    if not docs:
        raise RuntimeError(f"No documents in {input_jsonl}")

    # Figure 1: Site coverage (HTML vs Binary Attachments, colored/labeled with opportunity relevance)
    site_stats: dict[str, dict] = defaultdict(lambda: {"name": "", "html": 0, "att": 0, "opp": True})
    for r in docs:
        sid = r["site_id"]
        site_stats[sid]["name"] = r["site_name"]
        site_stats[sid]["opp"] = bool(r.get("opportunity_relevant", True))
        if r["doc_type"] == "html":
            site_stats[sid]["html"] += 1
        else:
            site_stats[sid]["att"] += 1

    ordered_sites = sorted(site_stats.items(), key=lambda kv: (kv[1]["html"] + kv[1]["att"], kv[1]["att"]))
    labels = [f"{v['name']} ({k}){'' if v['opp'] else ' [行政]'}" for k, v in ordered_sites]
    html_vals = [v["html"] for _, v in ordered_sites]
    att_vals = [v["att"] for _, v in ordered_sites]

    fig1_path = figures_dir / "fig1_site_coverage.png"
    fig, ax = plt.subplots(figsize=(11, max(7, len(labels) * 0.36)))
    y = range(len(labels))
    ax.barh(y, html_vals, label="HTML 网页", color="#2f81f7", alpha=0.9)
    ax.barh(y, att_vals, left=html_vals, label="下载中心/附件 (PDF/Office)", color="#f0883e", alpha=0.92)
    ax.set_yticks(list(y))
    ax.set_yticklabels(labels, fontsize=9)
    ax.set_xlabel("文档数量 (篇)")
    ax.set_title(f"中国科大 {len(labels)} 个站群网页与下载附件覆盖统计 (总计 {len(docs)} 篇)")
    ax.legend(loc="lower right")
    ax.grid(axis="x", linestyle="--", alpha=0.35)
    for idx, (h, a) in enumerate(zip(html_vals, att_vals)):
        ax.text(h + a + 0.4, idx, f"{h + a}", va="center", fontsize=8, color="#333333")
    fig.tight_layout()
    fig.savefig(fig1_path, dpi=300)
    plt.close(fig)

    # Figure 2: File Format Distribution & Parse Status Breakdown
    type_cnt = Counter(r["doc_type"] for r in docs)
    status_cnt = Counter(r["parse_status"] for r in docs)

    fig2_path = figures_dir / "fig2_format_and_parse_status.png"
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))

    t_items = type_cnt.most_common()
    ax1.bar([k.upper() for k, _ in t_items], [v for _, v in t_items], color="#1f883d", alpha=0.88)
    ax1.set_title("文档格式分布")
    ax1.set_ylabel("文档数 (篇)")
    ax1.grid(axis="y", linestyle="--", alpha=0.35)
    for i, (_, v) in enumerate(t_items):
        ax1.text(i, v + max(1, max(type_cnt.values()) * 0.015), str(v), ha="center", fontsize=9)

    status_labels_zh = {
        "complete": "完整解析",
        "partial": "部分截断",
        "unreadable_scan": "扫描件不可读",
        "metadata_only": "仅元数据",
        "js_only": "JS 壳页",
        "failed": "解析失败",
    }
    s_items = status_cnt.most_common()
    ax2.bar([status_labels_zh.get(k, k) for k, _ in s_items], [v for _, v in s_items], color="#8250df", alpha=0.88)
    ax2.set_title("解析状态分布")
    ax2.set_ylabel("文档数 (篇)")
    ax2.tick_params(axis="x", rotation=18)
    ax2.grid(axis="y", linestyle="--", alpha=0.35)
    for i, (_, v) in enumerate(s_items):
        ax2.text(i, v + max(1, max(status_cnt.values()) * 0.015), str(v), ha="center", fontsize=9)

    fig.suptitle(f"多格式文档抽取质量概览 (字体: {font_used})", fontsize=12)
    fig.tight_layout()
    fig.savefig(fig2_path, dpi=300)
    plt.close(fig)

    # Figure 3: Publish Year Trend & HBase 4-Region Salting Distribution
    year_cnt = Counter((r.get("published_at") or "未知")[:4] for r in docs)
    years_sorted = sorted((k, v) for k, v in year_cnt.items() if k != "未知")
    if "未知" in year_cnt:
        years_sorted.append(("未知", year_cnt["未知"]))

    buckets = {"00-3f\n(Region 1)": 0, "40-7f\n(Region 2)": 0, "80-bf\n(Region 3)": 0, "c0-ff\n(Region 4)": 0}
    for r in docs:
        val = int(r["row_key"].split("_", 1)[0], 16)
        if val < 0x40:
            buckets["00-3f\n(Region 1)"] += 1
        elif val < 0x80:
            buckets["40-7f\n(Region 2)"] += 1
        elif val < 0xC0:
            buckets["80-bf\n(Region 3)"] += 1
        else:
            buckets["c0-ff\n(Region 4)"] += 1

    fig3_path = figures_dir / "fig3_year_trend_and_hbase_salting.png"
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))

    ax1.bar([k for k, _ in years_sorted], [v for _, v in years_sorted], color="#0969da", alpha=0.88)
    ax1.set_title("文档发布年份分布")
    ax1.set_ylabel("文档数 (篇)")
    ax1.tick_params(axis="x", rotation=30)
    ax1.grid(axis="y", linestyle="--", alpha=0.35)
    for i, (_, v) in enumerate(years_sorted):
        ax1.text(i, v + max(1, max(year_cnt.values()) * 0.015), str(v), ha="center", fontsize=8)

    b_keys = list(buckets.keys())
    b_vals = list(buckets.values())
    ax2.bar(b_keys, b_vals, color="#bf8700", alpha=0.9)
    ax2.axhline(len(docs) / 4.0, color="#cf222e", linestyle="--", linewidth=1.2, label=f"理想均值 ({len(docs)/4.0:.1f})")
    ax2.set_title("HBase 4-Region 加盐防热点分布")
    ax2.set_ylabel("落入文档数 (行)")
    ax2.legend()
    ax2.grid(axis="y", linestyle="--", alpha=0.35)
    for i, v in enumerate(b_vals):
        ax2.text(i, v + max(1, max(b_vals) * 0.02), str(v), ha="center", fontsize=9)

    fig.tight_layout()
    fig.savefig(fig3_path, dpi=300)
    plt.close(fig)

    return [fig1_path, fig2_path, fig3_path]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate analytics charts for USTC corpus.")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--figures-dir", type=Path, default=Path("report/figures"))
    args = parser.parse_args(argv)

    paths = generate_figures(args.input, args.figures_dir)
    for p in paths:
        print(f"[CHART] Generated {p} ({p.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
