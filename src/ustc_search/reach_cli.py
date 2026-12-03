"""Agent-first CLI for discovering, reading, fetching, and summarizing USTC public campus documents."""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from ustc_search.crawler import (
    MAX_FILE_BYTES,
    USER_AGENT,
    _fetch_with_tls_fallback,
    crawl_site,
    load_sites_config,
)
from ustc_search.enrichment import (
    DOC_KIND_LABELS,
    classify_doc_kind,
    extract_doc_year,
    resolve_local_file,
)
from ustc_search.export_sqlite import export_sqlite_artifacts
from ustc_search.parser import (
    canonicalize_url,
    detect_doc_type,
    parse_binary_document,
    parse_html,
)
from ustc_search.schema import make_doc_id
from ustc_search.search_engine import (
    DEFAULT_SITES_YAML,
    DEFAULT_SQLITE_PATH,
    PROJECT_ROOT,
    HybridSearchEngine,
)
from ustc_search.synthesizer import synthesize_answer

SCHEMA_VERSION = "1.0"
DEFAULT_CURATED_SQLITE_PATH = PROJECT_ROOT / "data" / "exports" / "ustc_curated_index.sqlite"
DEFAULT_EXPANDED_CORPUS_JSONL = PROJECT_ROOT / "data" / "corpus" / "expanded_20261124.jsonl"
DEFAULT_FULL_CORPUS_JSONL = PROJECT_ROOT / "data" / "corpus" / "full_20261124.jsonl"
DEFAULT_CORPUS_JSONL = (
    DEFAULT_EXPANDED_CORPUS_JSONL if DEFAULT_EXPANDED_CORPUS_JSONL.is_file() else DEFAULT_FULL_CORPUS_JSONL
)
DEFAULT_FILES_DIR = PROJECT_ROOT / "data" / "files"
DEFAULT_SUMMARY_JSON = PROJECT_ROOT / "data" / "exports" / "catalog_summary.json"
_LOGIN_BLOCKED_HOSTS = {"passport.ustc.edu.cn", "id.ustc.edu.cn", "cas.ustc.edu.cn"}


def _envelope(
    *,
    ok: bool,
    action: str,
    backend: str | None = None,
    items: list[Any] | None = None,
    meta: dict[str, Any] | None = None,
    error: dict[str, str] | None = None,
) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": ok,
        "source": "ustc",
        "action": action,
        "backend": backend,
        "items": items if items is not None else [],
        "meta": meta or {},
        "error": error,
    }


def _err(action: str, code: str, message: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    return _envelope(
        ok=False,
        action=action,
        backend=None,
        items=[],
        meta=meta or {},
        error={"code": code, "message": message},
    )


def _is_ustc_url(url: str) -> tuple[bool, str | None, str | None]:
    """Validate that url is a public http(s) USTC URL without credentials or login-gate host."""
    canonical = canonicalize_url(url)
    if not canonical:
        return False, None, "链接格式无效或包含禁止的凭据/会话参数"
    parts = urlsplit(canonical)
    host = (parts.hostname or "").lower()
    if not (host == "ustc.edu.cn" or host.endswith(".ustc.edu.cn")):
        return False, canonical, f"仅支持访问 ustc.edu.cn 校内公开域名，已拒绝：{host or url}"
    if host in _LOGIN_BLOCKED_HOSTS:
        return False, canonical, f"目标页面指向校内统一身份认证（{host}），ustc-reach 仅做只读公开访问"
    return True, canonical, None


def _resolve_site_cfg(url: str, sites_yaml: Path = DEFAULT_SITES_YAML) -> dict:
    host = (urlsplit(url).hostname or "").lower()
    _, sites = load_sites_config(sites_yaml) if sites_yaml.is_file() else ({}, [])
    for site in sites:
        allowed = {h.lower() for h in site.get("allowed_hosts") or []}
        if host in allowed:
            return site
    prefix = host.split(".", 1)[0] or "ustc"
    return {
        "id": re.sub(r"[^a-z0-9_-]", "_", prefix)[:24] or "ustc",
        "name": host,
        "dept_type": "support",
        "opportunity_relevant": True,
    }


def _safe_filename(title: str, doc_id: str, ext: str) -> str:
    clean = re.sub(r'[\\/:*?"<>|\r\n]+', "_", (title or "").strip()).strip(". ")
    if not clean:
        clean = doc_id
    if len(clean) > 120:
        clean = clean[:120].rstrip(". ")
    ext_clean = (ext or "bin").lstrip(".")
    if not clean.lower().endswith(f".{ext_clean.lower()}"):
        clean = f"{clean}.{ext_clean}"
    return Path(clean).name


def _fetch_live_url(
    url: str,
    *,
    timeout_sec: float = 20.0,
    sites_yaml: Path = DEFAULT_SITES_YAML,
) -> tuple[httpx.Response, str, str | None, dict]:
    """Read-only HTTP fetch restricted strictly to public *.ustc.edu.cn URLs."""
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"}
    with (
        httpx.Client(follow_redirects=True, verify=True, timeout=timeout_sec, headers=headers) as strict_client,
        httpx.Client(follow_redirects=True, verify=False, timeout=timeout_sec, headers=headers) as insecure_client,
    ):
        resp, tls_note = _fetch_with_tls_fallback(
            strict_client,
            insecure_client,
            url,
            allow_http_downgrade=url.startswith("https://"),
        )
    final_raw = str(resp.url)
    allowed, final_canonical, err_msg = _is_ustc_url(final_raw)
    if not allowed or not final_canonical:
        raise ValueError(f"UNSUPPORTED_HOST:{err_msg or final_raw}")
    if resp.status_code >= 400:
        raise RuntimeError(f"HTTP_{resp.status_code}")

    cl = resp.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > MAX_FILE_BYTES:
        raise MemoryError(f"FILE_TOO_LARGE:{cl}")
    if len(resp.content) > MAX_FILE_BYTES:
        raise MemoryError(f"FILE_TOO_LARGE:{len(resp.content)}")

    site_cfg = _resolve_site_cfg(final_canonical, sites_yaml=sites_yaml)
    return resp, final_canonical, tls_note, site_cfg


def _enrich_doc_payload(doc: dict, max_chars: int | None = None, engine: HybridSearchEngine | None = None) -> dict:
    item = dict(doc)
    local_path = resolve_local_file(
        item.get("site_id", ""),
        item.get("doc_id", ""),
        item.get("doc_type", "html"),
        files_root=engine.hbase_engine.files_root if engine else DEFAULT_FILES_DIR,
    )
    item["local_file_path"] = str(local_path) if local_path else None
    item["doc_kind_label"] = DOC_KIND_LABELS.get(item.get("doc_kind", "general"), item.get("doc_kind", ""))

    if max_chars is not None and "content_text" in item:
        full_text = item.get("content_text") or ""
        item["total_chars"] = len(full_text)
        if max_chars > 0 and len(full_text) > max_chars:
            item["content_text"] = full_text[:max_chars]
            item["truncated"] = True
        else:
            item["truncated"] = False
    return item


def _cmd_search(args: argparse.Namespace, engine: HybridSearchEngine) -> dict[str, Any]:
    try:
        res = engine.search(
            args.query,
            site_id=args.site or None,
            dept_type=args.dept or None,
            doc_type=args.doc_type or None,
            doc_kind=args.doc_kind or None,
            year=args.year,
            opportunity_only=args.opp_only,
            attachments_only=args.attachments,
            sort_by=args.sort,
            backend=args.backend,
            limit=args.limit,
        )
    except RuntimeError as exc:
        return _err("search", "BACKEND_UNAVAILABLE", str(exc))

    items = []
    for h in res.get("hits", []):
        entry = _enrich_doc_payload(h, engine=engine)
        items.append(entry)
    return _envelope(
        ok=True,
        action="search",
        backend=res.get("backend"),
        items=items,
        meta={
            "query": res.get("query"),
            "terms": res.get("terms"),
            "total_candidates": res.get("total_candidates", 0),
            "returned": len(items),
        },
    )


def _cmd_read(args: argparse.Namespace, engine: HybridSearchEngine) -> dict[str, Any]:
    target = args.target.strip()
    if not target:
        return _err("read", "BAD_INPUT", "请提供 doc_id、row_key 或 *.ustc.edu.cn 链接")

    is_url = target.startswith(("http://", "https://"))
    if is_url:
        allowed, canonical, reason = _is_ustc_url(target)
        if not allowed or not canonical:
            return _err("read", "UNSUPPORTED_HOST", reason or "不支持的链接")

        if not args.live:
            did = make_doc_id(canonical)
            try:
                cached = engine.get_document(did, backend=args.backend)
            except RuntimeError:
                cached = None
            if cached and cached.get("parse_status") == "complete":
                payload = _enrich_doc_payload(cached, max_chars=args.max_chars, engine=engine)
                return _envelope(
                    ok=True,
                    action="read",
                    backend=engine.resolve_backend(args.backend),
                    items=[payload],
                    meta={"resolved_from": "index_cache", "canonical_url": canonical},
                )

        try:
            resp, final_canonical, tls_note, site_cfg = _fetch_live_url(canonical)
        except ValueError as exc:
            msg = str(exc)
            if msg.startswith("UNSUPPORTED_HOST:"):
                return _err("read", "UNSUPPORTED_HOST", msg.split(":", 1)[1])
            return _err("read", "FETCH_FAILED", msg)
        except MemoryError as exc:
            return _err("read", "FILE_TOO_LARGE", f"目标文件超过 20 MB 限制：{exc}")
        except Exception as exc:  # noqa: BLE001
            return _err("read", "FETCH_FAILED", f"抓取失败 ({type(exc).__name__}): {exc}")

        ctype = resp.headers.get("content-type")
        cdisp = resp.headers.get("content-disposition")
        doc_type = detect_doc_type(final_canonical, content_type=ctype, content_disposition=cdisp)

        discovered_attachments: list[dict[str, Any]] = []
        if doc_type == "html":
            rec, discovered = parse_html(final_canonical, resp.content, site_cfg, content_type=ctype)
            discovered_attachments = [
                {
                    "url": link.url,
                    "text": link.text,
                    "section": link.section_hint,
                    "priority": link.priority,
                }
                for link in discovered
                if link.is_file_hint
            ][:15]
        else:
            rec = parse_binary_document(
                url=final_canonical,
                data=resp.content,
                doc_type=doc_type,
                site_cfg=site_cfg,
                content_disposition=cdisp,
            )

        if tls_note and not rec.access_note:
            rec.access_note = tls_note

        doc_dict = rec.model_dump()
        doc_dict["doc_kind"] = classify_doc_kind(
            doc_dict["title"], doc_dict["url"], doc_dict["doc_type"], doc_dict["content_text"], doc_dict.get("section")
        )
        doc_dict["doc_year"] = extract_doc_year(doc_dict.get("published_at"), doc_dict["title"], doc_dict["url"])
        doc_dict["discovered_attachments"] = discovered_attachments
        payload = _enrich_doc_payload(doc_dict, max_chars=args.max_chars, engine=engine)
        return _envelope(
            ok=True,
            action="read",
            backend="live_http",
            items=[payload],
            meta={"resolved_from": "live_http", "http_status": resp.status_code, "canonical_url": final_canonical},
        )

    # Indexed doc lookup by doc_id or row_key
    try:
        used_backend = engine.resolve_backend(args.backend)
        doc = engine.get_document(target, backend=used_backend)
    except RuntimeError as exc:
        return _err("read", "BACKEND_UNAVAILABLE", str(exc))

    if not doc:
        return _err("read", "NOT_FOUND", f"未在索引中找到文档：{target}")

    payload = _enrich_doc_payload(doc, max_chars=args.max_chars, engine=engine)
    return _envelope(
        ok=True,
        action="read",
        backend=used_backend,
        items=[payload],
        meta={"resolved_from": "index"},
    )


def _cmd_fetch(args: argparse.Namespace, engine: HybridSearchEngine) -> dict[str, Any]:
    target = args.target.strip()
    if not target:
        return _err("fetch", "BAD_INPUT", "请提供 doc_id、row_key 或 *.ustc.edu.cn 文件链接")

    out_arg = Path(args.out).expanduser()
    doc: dict | None = None
    source_url: str | None = None
    title = ""
    doc_id = ""
    ext = "bin"
    from_cache = False
    raw_bytes: bytes | None = None

    if target.startswith(("http://", "https://")):
        allowed, canonical, reason = _is_ustc_url(target)
        if not allowed or not canonical:
            return _err("fetch", "UNSUPPORTED_HOST", reason or "不支持的链接")
        source_url = canonical
        doc_id = make_doc_id(canonical)
        try:
            doc = engine.get_document(doc_id, backend=args.backend)
        except RuntimeError:
            doc = None
    else:
        try:
            doc = engine.get_document(target, backend=args.backend)
        except RuntimeError as exc:
            return _err("fetch", "BACKEND_UNAVAILABLE", str(exc))
        if not doc:
            return _err("fetch", "NOT_FOUND", f"未在索引中找到文档：{target}")
        source_url = doc.get("url")
        doc_id = doc["doc_id"]

    if doc:
        title = doc.get("title") or doc_id
        ext = doc.get("doc_type") or "bin"
        if ext == "other":
            ext = "bin"
        local_path = resolve_local_file(
            doc.get("site_id", ""),
            doc["doc_id"],
            doc.get("doc_type", "html"),
            files_root=engine.hbase_engine.files_root,
        )
        if local_path is not None:
            raw_bytes = local_path.read_bytes()
            from_cache = True

    backend_used = "local_cache"
    if raw_bytes is None:
        if not source_url:
            return _err("fetch", "NOT_FOUND", "文档无本地缓存且缺少可下载 URL")
        allowed, canonical, reason = _is_ustc_url(source_url)
        if not allowed or not canonical:
            return _err("fetch", "UNSUPPORTED_HOST", reason or "不支持的下载来源")
        try:
            resp, final_canonical, _, _ = _fetch_live_url(canonical)
        except ValueError as exc:
            msg = str(exc)
            code = "UNSUPPORTED_HOST" if msg.startswith("UNSUPPORTED_HOST:") else "FETCH_FAILED"
            return _err("fetch", code, msg.split(":", 1)[-1])
        except MemoryError as exc:
            return _err("fetch", "FILE_TOO_LARGE", str(exc))
        except Exception as exc:  # noqa: BLE001
            return _err("fetch", "FETCH_FAILED", f"下载失败 ({type(exc).__name__}): {exc}")

        raw_bytes = resp.content
        source_url = final_canonical
        if not title:
            title = urlsplit(final_canonical).path.rsplit("/", 1)[-1] or doc_id
        ext = detect_doc_type(
            final_canonical,
            content_type=resp.headers.get("content-type"),
            content_disposition=resp.headers.get("content-disposition"),
        )
        if ext == "other":
            ext = "bin"
        backend_used = "live_http"

    filename = _safe_filename(title, doc_id, ext)
    if out_arg.exists() and out_arg.is_dir():
        dest = out_arg / filename
    elif str(args.out).endswith(("/", os.sep)) or not out_arg.suffix:
        out_arg.mkdir(parents=True, exist_ok=True)
        dest = out_arg / filename
    else:
        out_arg.parent.mkdir(parents=True, exist_ok=True)
        dest = out_arg

    dest.write_bytes(raw_bytes)
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    item = {
        "doc_id": doc_id,
        "title": title,
        "doc_type": ext,
        "saved_path": str(dest.resolve()),
        "bytes": len(raw_bytes),
        "sha256": sha256,
        "source_url": source_url,
        "from_cache": from_cache,
    }
    return _envelope(ok=True, action="fetch", backend=backend_used, items=[item])


def _cmd_answer(args: argparse.Namespace, engine: HybridSearchEngine) -> dict[str, Any]:
    explicit = [x.strip() for x in (args.doc_ids or "").split(",") if x.strip()]
    try:
        if explicit:
            used_backend = engine.resolve_backend(args.backend)
            docs = engine.get_documents(explicit[:12], include_body=True, backend=used_backend)
        else:
            search_res = engine.search(
                args.query,
                site_id=args.site or None,
                dept_type=args.dept or None,
                doc_type=args.doc_type or None,
                doc_kind=args.doc_kind or None,
                year=args.year,
                opportunity_only=args.opp_only,
                backend=args.backend,
                limit=args.top_k,
            )
            used_backend = search_res.get("backend", "auto")
            hits = search_res.get("hits", [])
            if not hits:
                docs = []
            else:
                score_map = {h["doc_id"]: h.get("score", 0.0) for h in hits}
                docs = engine.get_documents([h["row_key"] for h in hits], include_body=True, backend=used_backend)
                for d in docs:
                    d["score"] = score_map.get(d["doc_id"], 0.0)
    except RuntimeError as exc:
        return _err("answer", "BACKEND_UNAVAILABLE", str(exc))

    enriched_docs = [_enrich_doc_payload(d, engine=engine) for d in docs]
    syn = synthesize_answer(args.query, enriched_docs, mode=args.mode, max_citations=args.top_k)
    return _envelope(
        ok=True,
        action="answer",
        backend=used_backend,
        items=[syn],
        meta={"candidate_docs": len(enriched_docs), "mode_used": syn.get("mode_used")},
    )


def _cmd_sources(args: argparse.Namespace, engine: HybridSearchEngine) -> dict[str, Any]:
    try:
        used_backend = engine.resolve_backend(args.backend)
        items = engine.list_sources(backend=used_backend)
    except RuntimeError as exc:
        return _err("sources", "BACKEND_UNAVAILABLE", str(exc))

    if args.site:
        allowed = {s.strip() for s in args.site.split(",") if s.strip()}
        items = [x for x in items if x["site_id"] in allowed]
    if args.dept:
        allowed = {d.strip() for d in args.dept.split(",") if d.strip()}
        items = [x for x in items if x["dept_type"] in allowed]
    if args.opp_only:
        items = [x for x in items if x.get("opportunity_relevant")]

    return _envelope(
        ok=True,
        action="sources",
        backend=used_backend,
        items=items,
        meta={"site_count": len(items), "total_docs": sum(int(x.get("total_docs") or 0) for x in items)},
    )


def _inspect_sqlite(db_path: Path) -> dict[str, Any]:
    if not db_path.is_file():
        return {"exists": False, "path": str(db_path)}
    size_mb = round(db_path.stat().st_size / (1024 * 1024), 2)
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        total = conn.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
        statuses = dict(conn.execute("SELECT parse_status, COUNT(*) FROM docs GROUP BY parse_status").fetchall())
        meta = dict(conn.execute("SELECT key, value FROM corpus_meta").fetchall())
        return {
            "exists": True,
            "path": str(db_path),
            "size_mb": size_mb,
            "doc_count": int(total),
            "built_at": meta.get("built_at", ""),
            "parse_statuses": statuses,
        }
    finally:
        conn.close()


def _cmd_doctor(args: argparse.Namespace, engine: HybridSearchEngine) -> dict[str, Any]:
    status = engine.get_status()
    full_info = _inspect_sqlite(engine.sqlite_engine.db_path)
    curated_info = _inspect_sqlite(DEFAULT_CURATED_SQLITE_PATH)

    files_dir = engine.hbase_engine.files_root or DEFAULT_FILES_DIR
    cached_files = sum(1 for p in files_dir.rglob("*") if p.is_file()) if files_dir.is_dir() else 0

    tools = {
        "libreoffice": bool(shutil.which("soffice") or shutil.which("libreoffice")),
        "pdftotext": bool(shutil.which("pdftotext")),
        "uv": bool(shutil.which("uv")),
    }

    network_probes: list[dict[str, Any]] = []
    if args.check_network:
        probe_urls = [
            ("teach", "https://www.teach.ustc.edu.cn/"),
            ("cs", "https://cs.ustc.edu.cn/main.htm"),
            ("scc", "https://scc.ustc.edu.cn/"),
        ]
        headers = {"User-Agent": USER_AGENT}
        for sid, url in probe_urls:
            t0 = time.perf_counter()
            try:
                with httpx.Client(follow_redirects=True, verify=True, timeout=6.0, headers=headers) as c:
                    resp = c.get(url)
                network_probes.append(
                    {
                        "site_id": sid,
                        "url": url,
                        "ok": resp.status_code < 400,
                        "status": resp.status_code,
                        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                    }
                )
            except Exception as exc:  # noqa: BLE001
                network_probes.append(
                    {
                        "site_id": sid,
                        "url": url,
                        "ok": False,
                        "error": type(exc).__name__,
                        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                    }
                )

    report = {
        "backend_status": status,
        "full_sqlite": full_info,
        "curated_sqlite": curated_info,
        "cached_files_count": cached_files,
        "tools": tools,
        "network_probes": network_probes,
    }
    return _envelope(
        ok=bool(status.get("ok")),
        action="doctor",
        backend=status.get("active_backend"),
        items=[report],
        meta={"corpus_jsonl_exists": DEFAULT_CORPUS_JSONL.is_file()},
    )


def _cmd_refresh(args: argparse.Namespace) -> dict[str, Any]:
    sites_yaml = Path(args.config)
    if not sites_yaml.is_file():
        return _err("refresh", "BAD_INPUT", f"配置文件不存在：{sites_yaml}")
    defaults, all_sites = load_sites_config(sites_yaml)

    req_sites = (args.sites or "all").strip()
    if req_sites.lower() == "all":
        selected_sites = all_sites
    else:
        wanted = {s.strip() for s in req_sites.split(",") if s.strip()}
        selected_sites = [s for s in all_sites if s["id"] in wanted]
        unknown = wanted - {s["id"] for s in selected_sites}
        if unknown:
            return _err("refresh", "BAD_INPUT", f"未知站点 ID：{', '.join(sorted(unknown))}")

    files_dir = Path(args.files_dir)
    corpus_path = Path(args.corpus)
    files_dir.mkdir(parents=True, exist_ok=True)
    corpus_path.parent.mkdir(parents=True, exist_ok=True)

    site_stats: list[dict[str, Any]] = []
    new_records = []
    t_crawl0 = time.monotonic()

    def _run_one(site_cfg: dict) -> tuple[dict, list, float, str | None]:
        s_t0 = time.monotonic()
        try:
            with contextlib.redirect_stdout(sys.stderr):
                recs = crawl_site(
                    site_cfg=site_cfg,
                    defaults=defaults,
                    files_dir=files_dir,
                    max_pages_override=args.max_pages,
                    max_files_override=args.max_files,
                )
            return site_cfg, recs, round(time.monotonic() - s_t0, 2), None
        except Exception as exc:  # noqa: BLE001
            return site_cfg, [], round(time.monotonic() - s_t0, 2), f"{type(exc).__name__}: {exc}"

    workers = max(1, min(args.workers, len(selected_sites)))
    print(f"[REFRESH] Crawling {len(selected_sites)} site(s) with workers={workers}...", file=sys.stderr, flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_run_one, sc) for sc in selected_sites]
        for fut in concurrent.futures.as_completed(futures):
            site_cfg, recs, elapsed_s, err_note = fut.result()
            sid = site_cfg["id"]
            if err_note:
                print(f"  [WARN] {sid} failed in {elapsed_s}s: {err_note}", file=sys.stderr, flush=True)
            else:
                att_cnt = sum(1 for r in recs if r.doc_type != "html")
                print(
                    f"  [{sid:8s}] total={len(recs)} (html={len(recs) - att_cnt}, files={att_cnt}) in {elapsed_s}s",
                    file=sys.stderr,
                    flush=True,
                )
            new_records.extend(recs)
            s_types = Counter(r.doc_type for r in recs)
            s_status = Counter(r.parse_status for r in recs)
            site_stats.append(
                {
                    "id": sid,
                    "site_id": sid,
                    "name": site_cfg["name"],
                    "dept_type": site_cfg["dept_type"],
                    "opportunity_relevant": bool(site_cfg.get("opportunity_relevant", True)),
                    "total": len(recs),
                    "fetched_docs": len(recs),
                    "html_count": s_types.get("html", 0),
                    "attachments": sum(1 for r in recs if r.doc_type != "html"),
                    "attachment_count": sum(1 for r in recs if r.doc_type != "html"),
                    "doc_types": dict(s_types),
                    "parse_status": dict(s_status),
                    "elapsed_sec": elapsed_s,
                    "error": err_note,
                }
            )

    merged_by_url: dict[str, dict] = {}
    if corpus_path.is_file():
        for line in corpus_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            merged_by_url[obj.get("canonical_url") or obj["doc_id"]] = obj

    added = 0
    updated = 0
    for rec in new_records:
        d = rec.model_dump()
        key = d.get("canonical_url") or d["doc_id"]
        if key in merged_by_url:
            updated += 1
        else:
            added += 1
        merged_by_url[key] = d

    tmp_corpus = corpus_path.with_suffix(".jsonl.tmp")
    with tmp_corpus.open("w", encoding="utf-8") as fout:
        for obj in merged_by_url.values():
            fout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    tmp_corpus.replace(corpus_path)

    all_docs = list(merged_by_url.values())
    if getattr(args, "report_out", None):
        r_path = Path(args.report_out)
        r_path.parent.mkdir(parents=True, exist_ok=True)
        by_site: dict[str, list[dict]] = {}
        for d in all_docs:
            by_site.setdefault(d["site_id"], []).append(d)
        report_payload = {
            "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "total_docs": len(all_docs),
            "total_elapsed_sec": round(time.monotonic() - t_crawl0, 2),
            "site_count": len(by_site),
            "active_sites": sum(1 for v in by_site.values() if v),
            "doc_types": dict(Counter(d["doc_type"] for d in all_docs)),
            "parse_status": dict(Counter(d["parse_status"] for d in all_docs)),
            "refreshed_run": sorted(site_stats, key=lambda x: x["site_id"]),
            "sites": [
                {
                    "id": sid,
                    "name": docs[0]["site_name"],
                    "dept_type": docs[0]["dept_type"],
                    "opportunity_relevant": bool(docs[0].get("opportunity_relevant", True)),
                    "total": len(docs),
                    "html_count": sum(1 for d in docs if d["doc_type"] == "html"),
                    "attachment_count": sum(1 for d in docs if d["doc_type"] != "html"),
                    "doc_types": dict(Counter(d["doc_type"] for d in docs)),
                    "parse_status": dict(Counter(d["parse_status"] for d in docs)),
                }
                for sid, docs in sorted(by_site.items())
            ],
        }
        r_path.write_text(json.dumps(report_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    export_res = export_sqlite_artifacts(
        corpus_path,
        DEFAULT_CURATED_SQLITE_PATH,
        DEFAULT_SUMMARY_JSON,
        full_sqlite_out=DEFAULT_SQLITE_PATH,
        files_root=files_dir,
    )
    summary = {
        "refreshed_sites": sorted(site_stats, key=lambda x: x["site_id"]),
        "new_docs_added": added,
        "existing_docs_updated": updated,
        "total_corpus_docs": len(merged_by_url),
        "elapsed_sec": round(time.monotonic() - t_crawl0, 2),
        "sqlite_export": export_res,
    }
    return _envelope(ok=True, action="refresh", backend="sqlite", items=[summary])


def _format_text(res: dict[str, Any]) -> str:
    if not res.get("ok"):
        err = res.get("error") or {}
        return f"[ERR:{err.get('code', 'ERROR')}] {err.get('message', '未知错误')}"

    action = res["action"]
    backend = res.get("backend") or "-"
    items = res.get("items") or []

    if action == "search":
        meta = res.get("meta") or {}
        lines = [
            f"检索: {meta.get('query')} | 后端: {backend} | 召回 {meta.get('total_candidates', 0)} 篇，展示 {len(items)} 篇"
        ]
        for idx, h in enumerate(items, start=1):
            pub = h.get("published_at") or "日期未知"
            kind_lbl = DOC_KIND_LABELS.get(h.get("doc_kind", "general"), h.get("doc_kind", ""))
            lines.append(
                f"{idx}. [{h['doc_type']}/{kind_lbl}] {h['title']} ({h['site_name']} · {pub} · score={h.get('score')})"
            )
            lines.append(f"   id={h['doc_id']} | url={h['url']}")
            if h.get("newer_version"):
                nv = h["newer_version"]
                lines.append(f"   -> 发现更新版本: {nv['title']} ({nv.get('published_at') or nv.get('doc_year')})")
            if h.get("snippet"):
                lines.append(f"   摘要: {h['snippet']}")
        return "\n".join(lines)

    if action == "read" and items:
        d = items[0]
        lines = [
            f"标题: {d.get('title')}",
            f"来源: {d.get('site_name')} | 格式: {d.get('doc_type')} | 分类: {d.get('doc_kind_label')} | 后端: {backend}",
            f"URL: {d.get('url')}",
            f"发布时间: {d.get('published_at') or '未知'} | 采集时间: {d.get('collected_at')} | 解析状态: {d.get('parse_status')}",
        ]
        if d.get("parse_note"):
            lines.append(f"解析说明: {d['parse_note']}")
        if d.get("local_file_path"):
            lines.append(f"本地缓存原件: {d['local_file_path']}")
        if d.get("newer_version"):
            nv = d["newer_version"]
            lines.append(f"更新版本提醒: {nv['title']} ({nv.get('published_at') or nv.get('doc_year')}) [id={nv['doc_id']}]")
        lines.append("---")
        lines.append(d.get("content_text") or "(无可读取正文)")
        return "\n".join(lines)

    if action == "fetch" and items:
        f = items[0]
        src_mode = "本地缓存拷贝" if f.get("from_cache") else "在线只读下载"
        return (
            f"已保存 ({src_mode}): {f['saved_path']}\n"
            f"标题: {f['title']} | 大小: {f['bytes']} B | SHA256: {f['sha256'][:16]}..."
        )

    if action == "answer" and items:
        s = items[0]
        lines = [
            f"后端: {backend} | 模式: {s.get('mode_used')} ({s.get('model')})",
        ]
        if s.get("fallback_reason"):
            lines.append(f"降级说明: {s['fallback_reason']}")
        lines.append("")
        lines.append(s.get("answer_markdown") or "")
        return "\n".join(lines)

    if action == "sources":
        lines = [f"共 {len(items)} 个配置站点（后端: {backend}）："]
        for s in items:
            opp = "机会相关" if s.get("opportunity_relevant") else "常规行政"
            lines.append(
                f"- {s['site_id']:10s} | {s['site_name']} | 文档 {s['total_docs']} | 附件 {s.get('attachment_docs')} | {opp}"
            )
        return "\n".join(lines)

    if action == "doctor" and items:
        r = items[0]
        bs = r["backend_status"]
        fs = r["full_sqlite"]
        ls = r["curated_sqlite"]
        lines = [
            f"当前活跃后端: {bs.get('active_backend')} (HBase REST 在线={bs.get('hbase_online')}, SQLite 可用={bs.get('sqlite_available')})",
            f"全量离线库: {'可用' if fs.get('exists') else '缺失'} ({fs.get('doc_count', 0)} 篇, {fs.get('size_mb', 0)} MB, 构建于 {fs.get('built_at', '-')})",
            f"精选子库: {'可用' if ls.get('exists') else '缺失'} ({ls.get('doc_count', 0)} 篇, {ls.get('size_mb', 0)} MB)",
            f"本地原件缓存: {r['cached_files_count']} 个文件",
            f"解析状态分布: {fs.get('parse_statuses', {})}",
            f"外部工具: {r['tools']} | 词元计划 Key 已配置: {bs.get('llm_configured')}",
        ]
        if r.get("network_probes"):
            lines.append("在线可达探测:")
            for p in r["network_probes"]:
                lines.append(f"  - {p['site_id']}: ok={p['ok']} status={p.get('status', p.get('error'))} ({p['latency_ms']} ms)")
        return "\n".join(lines)

    if action == "refresh" and items:
        r = items[0]
        return (
            f"刷新完成：涉及 {len(r['refreshed_sites'])} 个站点，新增 {r['new_docs_added']} 篇、更新 {r['existing_docs_updated']} 篇，"
            f"总语料 {r['total_corpus_docs']} 篇，已重导出 SQLite FTS5。"
        )

    return json.dumps(res, ensure_ascii=False, indent=2)


def _build_parser() -> argparse.ArgumentParser:
    fmt = argparse.ArgumentParser(add_help=False)
    fmt.add_argument("--pretty", action="store_true", help="Pretty-print JSON output.")
    fmt.add_argument("--text", action="store_true", help="Format output as human-readable text.")

    root = argparse.ArgumentParser(
        prog="ustc-reach",
        description="Read-only USTC public website & attachment search/read CLI for humans and AI agents.",
    )
    sub = root.add_subparsers(dest="command", required=True)

    p_search = sub.add_parser("search", parents=[fmt], help="Search indexed USTC pages & attachments.")
    p_search.add_argument("query", help="Search keywords.")
    p_search.add_argument("--site", default="", help="Comma-separated site IDs (e.g. teach,cs).")
    p_search.add_argument("--dept", default="", help="Department type filter (college|admin|research_inst|support).")
    p_search.add_argument("--type", dest="doc_type", default="", help="Format filter (html|pdf|docx|doc|xlsx|xls|zip).")
    p_search.add_argument("--kind", dest="doc_kind", default="", help="Purpose filter (form|policy|curriculum|guide|notice|general).")
    p_search.add_argument("--year", type=int, default=None, help="4-digit document year filter.")
    p_search.add_argument("--opp-only", action="store_true", help="Only include opportunity-relevant sites.")
    p_search.add_argument("--attachments", action="store_true", help="Only include binary attachments (non-HTML).")
    p_search.add_argument("--sort", choices=("relevance", "newest"), default="relevance")
    p_search.add_argument("--backend", choices=("auto", "hbase", "sqlite"), default="auto")
    p_search.add_argument("--limit", type=int, default=10)

    p_read = sub.add_parser("read", parents=[fmt], help="Read a document by doc_id/row_key or any public *.ustc.edu.cn URL.")
    p_read.add_argument("target", help="doc_id, row_key, or *.ustc.edu.cn URL.")
    p_read.add_argument("--max-chars", type=int, default=12000, help="Truncate body text at N characters (0 = unlimited).")
    p_read.add_argument("--backend", choices=("auto", "hbase", "sqlite"), default="auto")
    p_read.add_argument("--live", action="store_true", help="Force live HTTP fetch when target is a URL.")

    p_fetch = sub.add_parser("fetch", parents=[fmt], help="Copy cached or download original USTC attachment to disk.")
    p_fetch.add_argument("target", help="doc_id, row_key, or *.ustc.edu.cn URL.")
    p_fetch.add_argument("-o", "--out", default=".", help="Target directory or file path (default: current directory).")
    p_fetch.add_argument("--backend", choices=("auto", "hbase", "sqlite"), default="auto")

    p_answer = sub.add_parser("answer", parents=[fmt], help="Synthesize cited answer directly from USTC corpus.")
    p_answer.add_argument("query", help="Question or topic to answer with verbatim citations.")
    p_answer.add_argument("--mode", choices=("extractive", "llm"), default="extractive")
    p_answer.add_argument("--doc-ids", default="", help="Comma-separated explicit doc_ids/row_keys to synthesize.")
    p_answer.add_argument("--site", default="")
    p_answer.add_argument("--dept", default="")
    p_answer.add_argument("--type", dest="doc_type", default="")
    p_answer.add_argument("--kind", dest="doc_kind", default="")
    p_answer.add_argument("--year", type=int, default=None)
    p_answer.add_argument("--opp-only", action="store_true")
    p_answer.add_argument("--top-k", type=int, default=6)
    p_answer.add_argument("--backend", choices=("auto", "hbase", "sqlite"), default="auto")

    p_sources = sub.add_parser("sources", parents=[fmt], help="List configured USTC websites and document coverage.")
    p_sources.add_argument("--site", default="")
    p_sources.add_argument("--dept", default="")
    p_sources.add_argument("--opp-only", action="store_true")
    p_sources.add_argument("--backend", choices=("auto", "hbase", "sqlite"), default="auto")

    p_doctor = sub.add_parser("doctor", parents=[fmt], help="Check HBase/SQLite backends, parse stats, and tools.")
    p_doctor.add_argument("--check-network", action="store_true", help="Run read-only live checks against USTC campus hosts.")

    p_refresh = sub.add_parser("refresh", parents=[fmt], help="Crawl selected USTC sites and update local SQLite FTS5 indexes.")
    p_refresh.add_argument("--sites", default="all", help="Comma-separated site IDs or 'all' (default: all).")
    p_refresh.add_argument("--max-pages", type=int, default=None, help="Override max HTML pages per site.")
    p_refresh.add_argument("--max-files", type=int, default=None, help="Override max binary files per site.")
    p_refresh.add_argument("--workers", type=int, default=4)
    p_refresh.add_argument("--config", default=str(DEFAULT_SITES_YAML))
    p_refresh.add_argument("--files-dir", default=str(DEFAULT_FILES_DIR))
    p_refresh.add_argument("--corpus", default=str(DEFAULT_CORPUS_JSONL))
    p_refresh.add_argument("--report-out", default="", help="Optional JSON crawl report output path.")

    sub.add_parser("mcp", parents=[fmt], help="Start line-delimited JSON-RPC 2.0 MCP server over stdio.")

    return root


def main(argv: list[str] | None = None, engine: HybridSearchEngine | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    eng = engine or HybridSearchEngine()

    if args.command == "mcp":
        from ustc_search.mcp_server import serve_stdio

        return serve_stdio(engine=eng)

    if args.command == "search":
        res = _cmd_search(args, eng)
    elif args.command == "read":
        res = _cmd_read(args, eng)
    elif args.command == "fetch":
        res = _cmd_fetch(args, eng)
    elif args.command == "answer":
        res = _cmd_answer(args, eng)
    elif args.command == "sources":
        res = _cmd_sources(args, eng)
    elif args.command == "doctor":
        res = _cmd_doctor(args, eng)
    elif args.command == "refresh":
        res = _cmd_refresh(args)
    else:
        res = _err(args.command or "unknown", "BAD_INPUT", f"未知命令：{args.command}")

    if args.text:
        print(_format_text(res))
    elif args.pretty:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(res, ensure_ascii=False, separators=(",", ":")))

    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
