"""Polite priority crawler for USTC official websites and download centers."""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import heapq
import json
import shutil
import subprocess
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import yaml

from ustc_search.parser import (
    canonicalize_url,
    detect_doc_type,
    is_attachment_url,
    parse_binary_document,
    parse_html,
)
from ustc_search.schema import DocumentRecord

MAX_FILE_BYTES = 20 * 1024 * 1024  # 20 MB per file
REQUEST_TIMEOUT_SEC = 12.0
USER_AGENT = "USTC-Campus-Search-Bot/0.1 (Course Project; read-only)"
_CAS_LOGIN_MARKERS = (
    "统一身份认证",
    "passport.ustc.edu.cn",
    "appointmentclientcaslogin",
    "usernamepassword",
)


def _find_chromium_binary() -> str | None:
    for name in ("chromium", "google-chrome", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _fetch_rendered_html(
    url: str,
    *,
    budget_ms: int = 6000,
    timeout_sec: int = 25,
) -> tuple[bytes, str | None] | None:
    """Render a public JS-heavy SPA page with system Chromium without cookies or auth."""
    bin_path = _find_chromium_binary()
    if not bin_path:
        return None
    try:
        proc = subprocess.run(
            [
                bin_path,
                "--headless=new",
                "--no-sandbox",
                "--disable-gpu",
                "--disable-dev-shm-usage",
                f"--virtual-time-budget={max(1000, int(budget_ms))}",
                "--dump-dom",
                url,
            ],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
    except (subprocess.SubprocessError, OSError):
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    lower = proc.stdout.lower()
    if "统一身份认证" in proc.stdout and any(marker in lower for marker in _CAS_LOGIN_MARKERS[1:]):
        return b"", "CAS_AUTH_REQUIRED"
    return proc.stdout.encode("utf-8"), "通过无头浏览器只读渲染静态页面内容"


def load_sites_config(config_path: Path) -> tuple[dict, list[dict]]:
    data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    return data.get("defaults", {}), data.get("sites", [])


def _host_allowed(url: str, allowed_hosts: set[str]) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return host in allowed_hosts


def _path_allowed(url: str, allowed_prefixes: list[str]) -> bool:
    if not allowed_prefixes:
        return True
    path = urlsplit(url).path or "/"
    return any(path.startswith(prefix) for prefix in allowed_prefixes)


def _normalize_site_scheme(url: str, prefer_https: bool) -> str:
    if prefer_https and url.startswith("http://"):
        return "https://" + url[7:]
    return url


class _OversizedResponse(Exception):
    """Raised immediately while streaming when a response exceeds MAX_FILE_BYTES or time budget."""


def _read_bounded_response(
    client: httpx.Client,
    url: str,
    *,
    max_bytes: int = MAX_FILE_BYTES,
    max_elapsed_sec: float = 30.0,
) -> httpx.Response:
    if not hasattr(client, "stream"):
        return client.get(url)
    started = time.monotonic()
    with client.stream("GET", url) as resp:
        cl_header = resp.headers.get("content-length")
        if cl_header and cl_header.isdigit() and int(cl_header) > max_bytes:
            raise _OversizedResponse(f"Content-Length {cl_header} exceeds {max_bytes}")
        chunks: list[bytes] = []
        total = 0
        for chunk in resp.iter_bytes(chunk_size=65536):
            total += len(chunk)
            if total > max_bytes or (time.monotonic() - started) > max_elapsed_sec:
                raise _OversizedResponse(f"Streamed response exceeded {max_bytes} bytes or {max_elapsed_sec}s")
            chunks.append(chunk)
        clean_headers = [
            (k, v)
            for k, v in resp.headers.raw
            if k.lower() not in (b"content-encoding", b"content-length", b"transfer-encoding")
        ]
        return httpx.Response(
            status_code=resp.status_code,
            headers=clean_headers,
            content=b"".join(chunks),
            request=resp.request,
        )


def _fetch_with_tls_fallback(
    strict_client: httpx.Client,
    insecure_client: httpx.Client,
    url: str,
    allow_http_downgrade: bool = False,
) -> tuple[httpx.Response, str | None]:
    """Try strict TLS first; fallback to insecure TLS or HTTP only when needed."""
    try:
        resp = _read_bounded_response(strict_client, url)
        return resp, None
    except _OversizedResponse:
        raise
    except httpx.HTTPError as exc:
        if "CERTIFICATE_VERIFY_FAILED" in str(exc) or "SSL" in str(exc).upper():
            try:
                resp = _read_bounded_response(insecure_client, url)
                return resp, "目标站点 TLS 证书链校验未通过，已仅以只读方式完成抓取"
            except _OversizedResponse:
                raise
            except httpx.HTTPError:
                if not (allow_http_downgrade and url.startswith("https://")):
                    raise
        elif not (allow_http_downgrade and url.startswith("https://")):
            raise
        resp = _read_bounded_response(strict_client, "http://" + url[8:])
        return resp, "HTTPS 访问失败，已回退只读 HTTP"


def crawl_site(
    site_cfg: dict,
    defaults: dict,
    files_dir: Path,
    max_pages_override: int | None = None,
    max_files_override: int | None = None,
    external_hosts_out: Counter[str] | None = None,
) -> list[DocumentRecord]:
    """Crawl one USTC site using a priority queue favoring download centers and attachments."""
    site_id = site_cfg["id"]
    allowed_hosts = {h.lower() for h in site_cfg.get("allowed_hosts", [])}
    allowed_path_prefixes = [str(p).strip() for p in site_cfg.get("allowed_path_prefixes", []) if str(p).strip()]
    max_pages = max_pages_override if max_pages_override is not None else int(site_cfg.get("max_pages", defaults.get("max_pages", 40)))
    max_files = max_files_override if max_files_override is not None else int(site_cfg.get("max_files", defaults.get("max_files", 40)))
    delay_sec = float(site_cfg.get("delay_sec", defaults.get("delay_sec", 0.35)))
    render_js = bool(site_cfg.get("render_js", False))
    render_budget_ms = int(site_cfg.get("render_js_budget_ms", 6000))
    prefer_https = any(s.startswith("https://") for s in site_cfg.get("seed_urls", []))

    # Heap items: (-priority, seq, url, parent_url, link_text, section_hint, is_file_hint, downgraded_from_http)
    heap: list[tuple[int, int, str, str | None, str, str | None, bool, bool]] = []
    seq = 0
    seen_urls: set[str] = set()
    seed_urls_norm: set[str] = set()

    for seed in site_cfg.get("seed_urls", []):
        c_seed = canonicalize_url(seed)
        if c_seed and c_seed not in seen_urls:
            seen_urls.add(c_seed)
            seed_urls_norm.add(c_seed)
            heapq.heappush(heap, (-100, seq, c_seed, None, site_cfg["name"], None, is_attachment_url(c_seed), False))
            seq += 1

    records: list[DocumentRecord] = []
    pages_done = 0
    files_done = 0

    site_files_dir = files_dir / site_id
    site_files_dir.mkdir(parents=True, exist_ok=True)

    headers = {"User-Agent": USER_AGENT, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"}
    with (
        httpx.Client(follow_redirects=True, verify=True, timeout=REQUEST_TIMEOUT_SEC, headers=headers) as strict_client,
        httpx.Client(follow_redirects=True, verify=False, timeout=REQUEST_TIMEOUT_SEC, headers=headers) as insecure_client,
    ):
        while heap and (pages_done < max_pages or files_done < max_files):
            neg_prio, _, target_url, parent_url, link_text, section_hint, is_file_hint, can_downgrade = heapq.heappop(heap)

            if is_file_hint and files_done >= max_files:
                continue
            if not is_file_hint and pages_done >= max_pages and files_done >= max_files:
                break

            if delay_sec > 0 and (pages_done + files_done) > 0:
                time.sleep(delay_sec)

            try:
                resp, tls_note = _fetch_with_tls_fallback(
                    strict_client, insecure_client, target_url, allow_http_downgrade=can_downgrade
                )
            except Exception as exc:  # noqa: BLE001
                print(f"  [WARN] {site_id} fetch failed: {target_url} ({type(exc).__name__})")
                continue

            final_url = canonicalize_url(str(resp.url))
            if not final_url or not _host_allowed(final_url, allowed_hosts):
                # Redirected outside allowed domain (e.g. passport.ustc.edu.cn login) -> skip cleanly
                continue

            if resp.status_code >= 400:
                continue

            ctype = resp.headers.get("content-type")
            ctype_lower = (ctype or "").lower()
            if any(x in ctype_lower for x in ("application/rss+xml", "application/atom+xml", "text/xml", "application/xml")) and "html" not in ctype_lower:
                continue

            cl_header = resp.headers.get("content-length")
            if cl_header and cl_header.isdigit() and int(cl_header) > MAX_FILE_BYTES:
                continue

            raw_bytes = resp.content
            if len(raw_bytes) > MAX_FILE_BYTES:
                continue

            cdisp = resp.headers.get("content-disposition")
            doc_type = detect_doc_type(final_url, content_type=ctype, content_disposition=cdisp)

            if doc_type == "html":
                if (
                    allowed_path_prefixes
                    and final_url not in seed_urls_norm
                    and not _path_allowed(final_url, allowed_path_prefixes)
                ):
                    continue
                render_note: str | None = None
                if render_js and pages_done < max_pages:
                    rendered = _fetch_rendered_html(final_url, budget_ms=render_budget_ms)
                    if rendered is not None:
                        rendered_bytes, r_note = rendered
                        if r_note == "CAS_AUTH_REQUIRED":
                            continue
                        if rendered_bytes:
                            raw_bytes = rendered_bytes
                            render_note = r_note
                if pages_done >= max_pages:
                    # Only inspect links when we still need files, without bloating HTML budget
                    _, discovered = parse_html(
                        final_url,
                        raw_bytes,
                        site_cfg,
                        content_type=ctype,
                        parent_page_url=parent_url,
                        section_hint=section_hint,
                    )
                    for link in discovered:
                        if external_hosts_out is not None:
                            ext_host = (urlsplit(link.url).hostname or "").lower()
                            if ext_host.endswith(".ustc.edu.cn") and ext_host not in allowed_hosts:
                                external_hosts_out[ext_host] += 1
                        norm_url = _normalize_site_scheme(link.url, prefer_https)
                        if link.is_file_hint and files_done < max_files and norm_url not in seen_urls and _host_allowed(norm_url, allowed_hosts):
                            seen_urls.add(norm_url)
                            heapq.heappush(
                                heap,
                                (-link.priority, seq, norm_url, final_url, link.text, link.section_hint, True, norm_url != link.url),
                            )
                            seq += 1
                    continue

                pages_done += 1
                rec, discovered = parse_html(
                    final_url,
                    raw_bytes,
                    site_cfg,
                    content_type=ctype,
                    parent_page_url=parent_url,
                    section_hint=section_hint,
                )
                if tls_note or render_note:
                    rec.access_note = "；".join(part for part in (tls_note, render_note) if part)
                records.append(rec)

                for link in discovered:
                    if external_hosts_out is not None:
                        ext_host = (urlsplit(link.url).hostname or "").lower()
                        if ext_host.endswith(".ustc.edu.cn") and ext_host not in allowed_hosts:
                            external_hosts_out[ext_host] += 1
                    norm_url = _normalize_site_scheme(link.url, prefer_https)
                    if norm_url in seen_urls or not _host_allowed(norm_url, allowed_hosts):
                        continue
                    if not link.is_file_hint and allowed_path_prefixes and not _path_allowed(norm_url, allowed_path_prefixes):
                        continue
                    seen_urls.add(norm_url)
                    heapq.heappush(
                        heap,
                        (-link.priority, seq, norm_url, final_url, link.text, link.section_hint, link.is_file_hint, norm_url != link.url),
                    )
                    seq += 1
            else:
                if files_done >= max_files:
                    continue
                files_done += 1
                rec = parse_binary_document(
                    url=final_url,
                    data=raw_bytes,
                    doc_type=doc_type,
                    site_cfg=site_cfg,
                    parent_page_url=parent_url,
                    link_text=link_text,
                    content_disposition=cdisp,
                    section_hint=section_hint,
                )
                if tls_note:
                    rec.access_note = tls_note
                ext = doc_type if doc_type != "other" else "bin"
                (site_files_dir / f"{rec.doc_id}.{ext}").write_bytes(raw_bytes)
                records.append(rec)

    return records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Crawl USTC official websites and extract documents to JSONL.")
    parser.add_argument("--config", type=Path, default=Path("config/sites.yaml"))
    parser.add_argument("--sites", type=str, default="", help="Comma-separated site IDs (default: all).")
    parser.add_argument("--priority", type=int, default=0, help="Max priority number to include (e.g. 1 or 2).")
    parser.add_argument("--max-pages", type=int, default=None)
    parser.add_argument("--max-files", type=int, default=None)
    parser.add_argument("--files-dir", type=Path, default=Path("data/files"))
    parser.add_argument("--out", type=Path, default=Path("data/corpus/crawl.jsonl"))
    parser.add_argument("--report-out", type=Path, default=None, help="JSON crawl report path (defaults alongside --out).")
    parser.add_argument("--workers", type=int, default=4, help="Concurrent site workers (each site stays rate-limited).")
    parser.add_argument("--kafka-bootstrap", type=str, default="", help="Optional Kafka bootstrap server to stream records.")
    parser.add_argument("--kafka-topic", type=str, default="ustc.docs.raw")
    args = parser.parse_args(argv)

    defaults, all_sites = load_sites_config(args.config)
    wanted_ids = {s.strip() for s in args.sites.split(",") if s.strip()} if args.sites else None

    selected = []
    for s in all_sites:
        if wanted_ids is not None and s["id"] not in wanted_ids:
            continue
        if args.priority and int(s.get("priority", 3)) > args.priority:
            continue
        selected.append(s)

    if not selected:
        raise SystemExit("No matching sites selected.")

    producer = None
    if args.kafka_bootstrap:
        from confluent_kafka import Producer

        producer = Producer({"bootstrap.servers": args.kafka_bootstrap})

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.files_dir.mkdir(parents=True, exist_ok=True)
    report_path = args.report_out or args.out.with_name(f"{args.out.stem}_report.json")
    report_path.parent.mkdir(parents=True, exist_ok=True)

    t0 = time.monotonic()

    external_hosts_total: Counter[str] = Counter()

    def _run_one(site_cfg: dict) -> tuple[dict, list[DocumentRecord], float, Counter[str]]:
        s_start = time.monotonic()
        ext_counter: Counter[str] = Counter()
        recs = crawl_site(
            site_cfg,
            defaults,
            files_dir=args.files_dir,
            max_pages_override=args.max_pages,
            max_files_override=args.max_files,
            external_hosts_out=ext_counter,
        )
        return site_cfg, recs, round(time.monotonic() - s_start, 2), ext_counter

    workers = max(1, min(args.workers, len(selected)))
    print(f"[CRAWL] Starting {len(selected)} sites with workers={workers} ...")
    if workers > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            site_results = list(ex.map(_run_one, selected))
    else:
        site_results = [_run_one(s) for s in selected]

    type_counts: Counter[str] = Counter()
    status_counts: Counter[str] = Counter()
    site_summaries: list[dict] = []
    total = 0

    with args.out.open("w", encoding="utf-8") as fout:
        for site_cfg, recs, elapsed_sec, ext_counter in site_results:
            external_hosts_total.update(ext_counter)
            s_types = Counter(r.doc_type for r in recs)
            s_status = Counter(r.parse_status for r in recs)
            html_cnt = s_types.get("html", 0)
            att_cnt = len(recs) - html_cnt
            print(f"  [{site_cfg['id']:8s}] {site_cfg['name']}: total={len(recs)} (html={html_cnt}, files={att_cnt}) in {elapsed_sec}s")
            for rec in recs:
                line = rec.model_dump_json()
                fout.write(line + "\n")
                type_counts[rec.doc_type] += 1
                status_counts[rec.parse_status] += 1
                total += 1
                if producer is not None:
                    producer.produce(args.kafka_topic, key=rec.site_id.encode("utf-8"), value=line.encode("utf-8"))
            site_summaries.append(
                {
                    "id": site_cfg["id"],
                    "name": site_cfg["name"],
                    "dept_type": site_cfg["dept_type"],
                    "opportunity_relevant": bool(site_cfg.get("opportunity_relevant", True)),
                    "total": len(recs),
                    "html_count": html_cnt,
                    "attachment_count": att_cnt,
                    "doc_types": dict(s_types),
                    "parse_status": dict(s_status),
                    "elapsed_sec": elapsed_sec,
                }
            )
    if producer is not None:
        producer.flush(10.0)

    configured_hosts = {h.lower() for s in all_sites for h in s.get("allowed_hosts", [])}
    unindexed_external_hosts = {
        h: cnt for h, cnt in external_hosts_total.most_common(60) if h not in configured_hosts
    }
    total_elapsed = round(time.monotonic() - t0, 2)
    report_data = {
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "total_docs": total,
        "total_elapsed_sec": total_elapsed,
        "site_count": len(site_summaries),
        "active_sites": sum(1 for s in site_summaries if s["total"] > 0),
        "doc_types": dict(type_counts),
        "parse_status": dict(status_counts),
        "discovered_external_ustc_hosts": unindexed_external_hosts,
        "sites": site_summaries,
    }
    report_path.write_text(json.dumps(report_data, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[DONE] Total={total} in {total_elapsed}s -> {args.out}")
    print(f"  report: {report_path}")
    print(f"  doc_types: {dict(type_counts)}")
    print(f"  parse_status: {dict(status_counts)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
