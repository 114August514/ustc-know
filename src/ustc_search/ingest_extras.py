"""Additional non-HTML corpus ingestors: public SPAs (catalog, rstar) and curated auth batches."""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from ustc_search.parser import canonicalize_url, clean_whitespace, make_summary, now_utc_iso
from ustc_search.schema import DocumentRecord, make_doc_id, make_row_key

REQUEST_TIMEOUT_SEC = 15.0
USER_AGENT = "USTC-Campus-Search-Bot/0.1 (Course Project; read-only)"

CURATED_PII_EXCLUDE_RE = re.compile(
    r"(名单|公示|表彰|授予.{0,20}等|获奖者|获评|拟推荐|入选|候选人|处分|免试推荐)"
)

XGYTH_ACCESS_NOTE = "来源为校内学工一体化平台（查看原件与下载附件需中科大统一身份认证登录）"
I_USTC_ACCESS_NOTE = "来源为中科大智慧门户（查看原文需中科大统一身份认证登录）"

EXTRA_SITE_META: dict[str, dict[str, Any]] = {
    "catalog": {
        "site_name": "中科大本科培养方案与课程目录",
        "dept_type": "admin",
        "opportunity_relevant": True,
        "seed_urls": ["https://catalog.ustc.edu.cn/plan"],
    },
    "rstar": {
        "site_name": "中科大本科科研实践平台",
        "dept_type": "admin",
        "opportunity_relevant": True,
        "seed_urls": ["https://rstar.ustc.edu.cn/front/information"],
    },
    "xgyth": {
        "site_name": "中科大学工一体化平台",
        "dept_type": "admin",
        "opportunity_relevant": True,
        "seed_urls": ["https://xgyth.ustc.edu.cn/usp/home/infoNoticeRead.aspx"],
    },
    "i_ustc": {
        "site_name": "中科大智慧门户通知公告",
        "dept_type": "admin",
        "opportunity_relevant": True,
        "seed_urls": ["https://i.ustc.edu.cn/page/site/noticeAnnouncement"],
    },
}


def _strip_html(raw_html: str | None) -> str:
    if not raw_html:
        return ""
    if "<" not in raw_html and ">" not in raw_html:
        return clean_whitespace(raw_html)
    soup = BeautifulSoup(raw_html, "lxml")
    for junk in soup(["script", "style", "noscript"]):
        junk.decompose()
    return clean_whitespace(soup.get_text("\n"))


def _flatten_module_tree(nodes: list[dict[str, Any]], lines: list[str], depth: int = 0) -> None:
    indent = "  " * depth
    for node in nodes or []:
        self_obj = node.get("self") or {}
        mod_type = (self_obj.get("type") or "").strip()
        req_credits = self_obj.get("requiredCredits")
        req_num = self_obj.get("requiredCourseNum")
        header_parts = [p for p in [mod_type] if p]
        meta_parts: list[str] = []
        if req_credits not in (None, 0, "0"):
            meta_parts.append(f"要求学分 {req_credits}")
        if req_num not in (None, 0, "0"):
            meta_parts.append(f"要求门数 {req_num}")
        if header_parts:
            suffix = f"（{'，'.join(meta_parts)}）" if meta_parts else ""
            lines.append(f"{indent}- {header_parts[0]}{suffix}")

        for course in self_obj.get("courses") or []:
            c_code = (course.get("code") or "").strip()
            c_name = (course.get("nameZh") or course.get("name") or "").strip()
            c_credits = course.get("credits")
            c_period = course.get("period")
            c_terms = course.get("suggestTerms") or course.get("term") or ""
            details = []
            if c_code:
                details.append(c_code)
            if c_credits not in (None, ""):
                details.append(f"{c_credits}学分")
            if c_period not in (None, ""):
                details.append(f"{c_period}学时")
            if c_terms:
                details.append(f"建议学期:{c_terms}")
            if c_name:
                d_str = f"（{'，'.join(details)}）" if details else ""
                lines.append(f"{indent}  · {c_name}{d_str}")

        _flatten_module_tree(node.get("children") or [], lines, depth + 1)


def format_catalog_program_text(
    dept_name: str,
    major_name: str,
    prog_meta: dict[str, Any],
    info: dict[str, Any],
) -> str:
    grade = str(info.get("grade") or prog_meta.get("grade") or "").strip()
    train_type = str(info.get("trainType") or prog_meta.get("trainType") or "").strip()
    name_zh = str(prog_meta.get("nameZh") or f"{major_name}培养方案").strip()
    req_credits = info.get("requiredCredits")
    begin_sem = (info.get("beginSemester") or "").strip()
    edu_name = ((info.get("education") or {}).get("nameZh") or "本科").strip()

    lines = [
        f"中国科学技术大学{edu_name}培养方案：{name_zh}",
        f"开课院系：{dept_name} | 专业：{major_name} | 年级：{grade}级 | 培养类型：{train_type}",
    ]
    if req_credits not in (None, ""):
        lines.append(f"毕业要求总学分：{req_credits} 学分 | 起始学期：{begin_sem or '未注明'}")
    lines.append("")
    lines.append("课程模块与修读要求：")
    _flatten_module_tree(info.get("moduleTree") or [], lines)
    text = clean_whitespace("\n".join(lines))
    return text[:50_000]


def select_catalog_programs(tree: dict[str, Any], min_recent_grade: int = 2022) -> list[tuple[str, str, dict[str, Any]]]:
    """Keep all programs from recent grades plus latest historical fallback per (dept, major, trainType)."""
    selected: list[tuple[str, str, dict[str, Any]]] = []
    seen_ids: set[int] = set()
    by_group: dict[tuple[str, str, str], list[tuple[int, str, str, dict[str, Any]]]] = {}

    for dept in tree.values():
        dept_name = (dept.get("nameZh") or "").strip()
        for maj in (dept.get("majors") or {}).values():
            maj_name = (maj.get("nameZh") or "").strip()
            for prog in maj.get("programs") or []:
                pid = int(prog["id"])
                grade_str = str(prog.get("grade") or "").strip()
                grade_num = int(grade_str) if grade_str.isdigit() else 0
                train_type = (prog.get("trainType") or "").strip()
                by_group.setdefault((dept_name, maj_name, train_type), []).append(
                    (grade_num, dept_name, maj_name, prog)
                )
                if grade_num >= min_recent_grade and pid not in seen_ids:
                    seen_ids.add(pid)
                    selected.append((dept_name, maj_name, prog))

    for items in by_group.values():
        if any(g >= min_recent_grade for g, *_ in items):
            continue
        best = max(items, key=lambda item: (item[0], int(item[3]["id"])))
        pid = int(best[3]["id"])
        if pid not in seen_ids:
            seen_ids.add(pid)
            selected.append((best[1], best[2], best[3]))
    return selected


def ingest_catalog_programs(
    out_path: Path,
    *,
    min_recent_grade: int = 2022,
    workers: int = 6,
    limit: int | None = None,
) -> list[DocumentRecord]:
    """Fetch public undergraduate training plans from catalog.ustc.edu.cn."""
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "zh-CN,zh;q=0.9"}
    with httpx.Client(verify=False, timeout=REQUEST_TIMEOUT_SEC, headers=headers) as client:
        tree_resp = client.get("https://catalog.ustc.edu.cn/api/teach/program/tree")
        tree_resp.raise_for_status()
        tree = tree_resp.json()

    targets = select_catalog_programs(tree, min_recent_grade=min_recent_grade)
    if limit is not None:
        targets = targets[:limit]

    site_id = "catalog"
    meta = EXTRA_SITE_META[site_id]
    site_name = meta["site_name"]
    records: list[DocumentRecord] = []

    def _fetch_one(item: tuple[str, str, dict[str, Any]]) -> DocumentRecord | None:
        dept_name, maj_name, prog = item
        pid = int(prog["id"])
        grade_str = str(prog.get("grade") or "").strip()
        train_type = str(prog.get("trainType") or "").strip()
        name_zh = str(prog.get("nameZh") or f"{maj_name}培养方案").strip()
        url = f"https://catalog.ustc.edu.cn/plan?id={pid}"
        canonical = canonicalize_url(url) or url
        time.sleep(0.03)
        try:
            with httpx.Client(verify=False, timeout=REQUEST_TIMEOUT_SEC, headers=headers) as c:
                r = c.get(f"https://catalog.ustc.edu.cn/api/teach/program/info/{pid}")
                if r.status_code >= 400:
                    return None
                info = r.json()
        except Exception:
            return None

        text = format_catalog_program_text(dept_name, maj_name, prog, info)
        title = f"{dept_name} {grade_str}级 {name_zh}" if grade_str and grade_str not in name_zh else f"{dept_name} {name_zh}"
        if train_type and train_type not in title:
            title = f"{title}（{train_type}）"
        pub_at = f"{grade_str}-09-01" if grade_str.isdigit() and 2005 <= int(grade_str) <= dt.date.today().year else None
        did = make_doc_id(canonical)
        return DocumentRecord(
            doc_id=did,
            row_key=make_row_key(site_id, did),
            url=url,
            canonical_url=canonical,
            parent_page_url=meta["seed_urls"][0],
            site_id=site_id,
            site_name=site_name,
            dept_type=meta["dept_type"],
            section="培养方案",
            doc_type="html",
            title=title[:300],
            published_at=pub_at,
            collected_at=now_utc_iso(),
            content_text=text,
            summary=make_summary(text),
            file_size=len(text.encode("utf-8")),
            parse_status="complete",
            parse_note=None,
            opportunity_relevant=bool(meta["opportunity_relevant"]),
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        for rec in ex.map(_fetch_one, targets):
            if rec is not None:
                records.append(rec)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fout:
        for rec in records:
            fout.write(rec.model_dump_json() + "\n")
    return records


def _norm_pub_date(raw: str | None) -> str | None:
    if not raw:
        return None
    m = re.search(r"(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})", str(raw))
    if not m:
        return None
    try:
        cand = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if cand <= dt.date.today() + dt.timedelta(days=1):
            return cand.isoformat()
    except ValueError:
        return None
    return None


def ingest_rstar_public(out_path: Path) -> list[DocumentRecord]:
    """Fetch public notices, resources, and research projects from rstar.ustc.edu.cn."""
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "zh-CN,zh;q=0.9"}
    site_id = "rstar"
    meta = EXTRA_SITE_META[site_id]
    site_name = meta["site_name"]
    records: list[DocumentRecord] = []
    seen_urls: set[str] = set()

    with httpx.Client(verify=False, timeout=REQUEST_TIMEOUT_SEC, headers=headers) as client:
        # 1. Public news / notices / lectures
        news_resp = client.get("https://rstar.ustc.edu.cn/rp/pub/news/latest/200")
        if news_resp.status_code == 200:
            for item in news_resp.json() or []:
                nid = str(item.get("id") or "").strip()
                title = (item.get("title") or "").strip()
                if not nid or not title:
                    continue
                url = f"https://rstar.ustc.edu.cn/front/informationDetail?id={nid}"
                canonical = canonicalize_url(url) or url
                if canonical in seen_urls:
                    continue
                seen_urls.add(canonical)
                sec_name = ((item.get("type") or {}).get("name") or "资讯公告").strip()
                body_parts = [title]
                if item.get("summary"):
                    body_parts.append(str(item["summary"]).strip())
                raw_content = item.get("content") or ""
                if not raw_content:
                    try:
                        det = client.get(f"https://rstar.ustc.edu.cn/rp/pub/news/{nid}")
                        if det.status_code == 200:
                            raw_content = (det.json() or {}).get("content") or ""
                    except Exception:
                        pass
                clean_body = _strip_html(raw_content)
                if clean_body:
                    body_parts.append(clean_body)
                if item.get("externalNews"):
                    body_parts.append(f"外部原文链接：{item['externalNews']}")
                content_text = clean_whitespace("\n".join(body_parts))[:50_000]
                did = make_doc_id(canonical)
                records.append(
                    DocumentRecord(
                        doc_id=did,
                        row_key=make_row_key(site_id, did),
                        url=url,
                        canonical_url=canonical,
                        parent_page_url=meta["seed_urls"][0],
                        site_id=site_id,
                        site_name=site_name,
                        dept_type=meta["dept_type"],
                        section=sec_name,
                        doc_type="html",
                        title=title[:300],
                        published_at=_norm_pub_date(item.get("publishedAt") or item.get("createdAt")),
                        collected_at=now_utc_iso(),
                        content_text=content_text,
                        summary=make_summary(content_text),
                        file_size=len(content_text.encode("utf-8")),
                        parse_status="complete",
                        parse_note=None,
                        opportunity_relevant=bool(meta["opportunity_relevant"]),
                    )
                )

        # 2. Public resources
        res_resp = client.get("https://rstar.ustc.edu.cn/rp/pub/resource/latest/200")
        if res_resp.status_code == 200:
            for item in res_resp.json() or []:
                rid = str(item.get("id") or "").strip()
                title = (item.get("title") or "").strip()
                if not rid or not title:
                    continue
                url = f"https://rstar.ustc.edu.cn/front/resourcesDetail?id={rid}"
                canonical = canonicalize_url(url) or url
                if canonical in seen_urls:
                    continue
                seen_urls.add(canonical)
                sec_name = ((item.get("type") or {}).get("name") or "资源中心").strip()
                labels = [str(lb.get("name") or lb).strip() for lb in (item.get("labels") or []) if lb]
                files = [str((f.get("fileName") or f.get("name") or "")).strip() for f in (item.get("files") or []) if isinstance(f, dict)]
                lines = [title, f"栏目：{sec_name}"]
                if labels:
                    lines.append("标签：" + " / ".join(labels))
                if files:
                    lines.append("配套资源文件：" + "；".join(f for f in files if f))
                content_text = clean_whitespace("\n".join(lines))[:50_000]
                did = make_doc_id(canonical)
                records.append(
                    DocumentRecord(
                        doc_id=did,
                        row_key=make_row_key(site_id, did),
                        url=url,
                        canonical_url=canonical,
                        parent_page_url="https://rstar.ustc.edu.cn/front/resources",
                        site_id=site_id,
                        site_name=site_name,
                        dept_type=meta["dept_type"],
                        section=sec_name,
                        doc_type="html",
                        title=title[:300],
                        published_at=_norm_pub_date(item.get("publishedAt") or item.get("createdAt")),
                        collected_at=now_utc_iso(),
                        content_text=content_text,
                        summary=make_summary(content_text),
                        file_size=len(content_text.encode("utf-8")),
                        parse_status="complete",
                        parse_note=None,
                        opportunity_relevant=bool(meta["opportunity_relevant"]),
                    )
                )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fout:
        for rec in records:
            fout.write(rec.model_dump_json() + "\n")
    return records


def _convert_curated_entries(
    items: list[dict[str, Any]],
    *,
    site_id: str,
    site_name: str,
    access_note: str,
    default_parent_url: str,
) -> list[DocumentRecord]:
    records: list[DocumentRecord] = []
    seen_urls: set[str] = set()
    for item in items:
        title = clean_whitespace(str(item.get("title") or "")).replace("\n", " ").strip()
        if not title or CURATED_PII_EXCLUDE_RE.search(title):
            continue
        raw_url = str(item.get("url") or "").strip() or default_parent_url
        canonical = canonicalize_url(raw_url) or raw_url
        if canonical in seen_urls:
            continue
        seen_urls.add(canonical)

        body = _strip_html(str(item.get("content_text") or ""))
        source_org = str(item.get("source_org") or "").strip()
        lines: list[str] = [title]
        if source_org:
            lines.append(f"发布来源：{source_org}")
        if body and body != title:
            lines.append(body)

        atts = item.get("attachments") or []
        if atts:
            att_lines = []
            for att in atts:
                if not isinstance(att, dict):
                    continue
                att_name = str(att.get("name") or att.get("url") or "").strip()
                att_url = urljoin(canonical, str(att.get("url") or "").strip()) if att.get("url") else ""
                if att_name:
                    att_lines.append(f"- {att_name}" + (f" ({att_url})" if att_url else ""))
            if att_lines:
                lines.append("配套附件清单：\n" + "\n".join(att_lines))

        content_text = clean_whitespace("\n".join(lines))[:50_000]
        did = make_doc_id(canonical)
        records.append(
            DocumentRecord(
                doc_id=did,
                row_key=make_row_key(site_id, did),
                url=raw_url,
                canonical_url=canonical,
                parent_page_url=default_parent_url,
                site_id=site_id,
                site_name=site_name,
                dept_type="admin",
                section=str(item.get("section") or "通知公告").strip()[:80],
                doc_type="html",
                title=title[:300],
                published_at=_norm_pub_date(item.get("published_at")),
                collected_at=now_utc_iso(),
                content_text=content_text,
                summary=make_summary(content_text),
                file_size=len(content_text.encode("utf-8")),
                parse_status="complete" if len(content_text) >= 25 else "partial",
                parse_note=None,
                access_note=access_note,
                opportunity_relevant=True,
            )
        )
    return records


def ingest_curated_auth_batches(curated_dir: Path, out_path: Path) -> list[DocumentRecord]:
    """Convert local browser-mined JSON batches (xgyth, i.ustc.edu.cn) into DocumentRecord JSONL."""
    records: list[DocumentRecord] = []
    xgyth_file = curated_dir / "xgyth_curated.json"
    if xgyth_file.is_file():
        xgyth_meta = EXTRA_SITE_META["xgyth"]
        items = json.loads(xgyth_file.read_text(encoding="utf-8"))
        records.extend(
            _convert_curated_entries(
                items,
                site_id="xgyth",
                site_name=xgyth_meta["site_name"],
                access_note=XGYTH_ACCESS_NOTE,
                default_parent_url=xgyth_meta["seed_urls"][0],
            )
        )

    i_ustc_file = curated_dir / "i_ustc_curated.json"
    if i_ustc_file.is_file():
        i_ustc_meta = EXTRA_SITE_META["i_ustc"]
        items = json.loads(i_ustc_file.read_text(encoding="utf-8"))
        records.extend(
            _convert_curated_entries(
                items,
                site_id="i_ustc",
                site_name=i_ustc_meta["site_name"],
                access_note=I_USTC_ACCESS_NOTE,
                default_parent_url=i_ustc_meta["seed_urls"][0],
            )
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fout:
        for rec in records:
            fout.write(rec.model_dump_json() + "\n")
    return records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingest public USTC SPAs (catalog, rstar) and curated auth batches.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_cat = sub.add_parser("catalog", help="Ingest catalog.ustc.edu.cn training programs.")
    p_cat.add_argument("--out", type=Path, default=Path("data/corpus/batch_catalog.jsonl"))
    p_cat.add_argument("--min-grade", type=int, default=2022)
    p_cat.add_argument("--workers", type=int, default=6)
    p_cat.add_argument("--limit", type=int, default=None)

    p_rs = sub.add_parser("rstar", help="Ingest public rstar.ustc.edu.cn notices and resources.")
    p_rs.add_argument("--out", type=Path, default=Path("data/corpus/batch_rstar.jsonl"))

    p_cur = sub.add_parser("curated", help="Convert data/curated JSON batches into DocumentRecord JSONL.")
    p_cur.add_argument("--curated-dir", type=Path, default=Path("data/curated"))
    p_cur.add_argument("--out", type=Path, default=Path("data/corpus/batch_curated_auth.jsonl"))

    args = parser.parse_args(argv)
    if args.cmd == "catalog":
        recs = ingest_catalog_programs(
            args.out, min_recent_grade=args.min_grade, workers=args.workers, limit=args.limit
        )
    elif args.cmd == "rstar":
        recs = ingest_rstar_public(args.out)
    else:
        recs = ingest_curated_auth_batches(args.curated_dir, args.out)

    print(f"[INGEST:{args.cmd}] wrote {len(recs)} records -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
