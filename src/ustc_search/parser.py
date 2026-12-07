"""URL normalization, HTML link discovery, and multi-format document text extraction."""

from __future__ import annotations

import datetime as dt
import io
import os
import re
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit, urlunsplit

import pymupdf as fitz  # PyMuPDF
import xlrd
from bs4 import BeautifulSoup
from docx import Document as DocxDocument
from openpyxl import load_workbook
from pptx import Presentation

from ustc_search.schema import DiscoveredLink, DocType, DocumentRecord, make_doc_id, make_row_key

MAX_TEXT_CHARS = 50_000
SUMMARY_CHARS = 300

CREDENTIAL_PARAM_KEYS = {
    "token",
    "accesstoken",
    "auth",
    "authorization",
    "session",
    "sessionid",
    "jsessionid",
    "password",
    "credential",
    "apikey",
    "secret",
    "clientsecret",
    "sig",
    "signature",
    "jwt",
    "ticket",
}

SKIP_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".bmp",
    ".webp",
    ".svg",
    ".ico",
    ".css",
    ".js",
    ".mjs",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".mp3",
    ".mp4",
    ".avi",
    ".mov",
    ".wmv",
    ".flv",
    ".swf",
    ".xml",
    ".rss",
    ".exe",
    ".dmg",
    ".msi",
    ".jar",
    ".pkg",
    ".deb",
    ".rpm",
    ".apk",
    ".iso",
    ".img",
    ".ova",
    ".bin",
    ".xz",
    ".bz2",
    ".appimage",
}

DOC_EXTENSIONS: dict[str, DocType] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".doc": "doc",
    ".xlsx": "xlsx",
    ".xls": "xls",
    ".pptx": "pptx",
    ".ppt": "ppt",
    ".zip": "zip",
    ".rar": "zip",
    ".7z": "zip",
    ".tar": "zip",
    ".gz": "zip",
}

HIGH_VALUE_KEYWORDS = (
    "下载",
    "文档",
    "资料",
    "附件",
    "规章",
    "制度",
    "办法",
    "通知",
    "公告",
    "公示",
    "招生",
    "培养",
    "奖学金",
    "推免",
    "夏令营",
    "实习",
    "竞赛",
    "交流",
    "指南",
    "手册",
    "表格",
    "download",
    "notice",
    "document",
    "attachment",
    "guide",
)

_GENERIC_ATTACHMENT_TITLES = {
    "下载",
    "download",
    "点击下载",
    "附件",
    "pdf",
    "doc",
    "docx",
    "xls",
    "xlsx",
    "ppt",
    "pptx",
    "zip",
    "点击此处手动下载",
    "立即下载",
    "点此下载",
    "本地下载",
    "原文下载",
    "下载附件",
    "附件下载",
    "点击查看",
    "查看",
    "download pdf",
    "full text",
}
_GENERIC_DOWNLOAD_LABEL_RE = re.compile(r"^(?:点击|点此|立即).{0,6}下载$")
_GENERIC_HTML_TITLE_RE = re.compile(
    r"^(?:首页|主页|通知公告|新闻动态|文档下载|资料下载|下载中心|院内要闻|科研类通知|"
    r"学院新闻|综合新闻|媒体聚焦|学术动态|学术活动|个人简介|教务通知|新闻公告|"
    r"友情链接|联系我们|院长信箱|togglenavigation|english)$",
    re.IGNORECASE,
)
_BREADCRUMB_TITLE_RE = re.compile(
    r"当前位置\s*[:：]\s*(?:网站首页|首页|主页)\s*[/|>》]\s*([^\n/|>》]{2,30})"
    r"(?:\s*[/|>》]\s*([^\n/|>》]{4,80}))?"
)
_HTML_TITLE_META_TAIL_RE = re.compile(
    r"\s*(?:发布时间|发布日期|浏览次数|点击次数|点击数|阅读次数|来源|作者)\s*[:：].*$"
)
_UNIV_PREFIX_RE = re.compile(r"^(?:中国科学技术大学|中国科大|中科大|ustc)")
_ARTICLE_TITLE_SELECTORS = (
    "#articel-show-title, #article-show-title, .article-title, .arti_title, "
    ".wp_article_title, .notice_title, .News-detail-title, .news-title, "
    ".detail-title, .center_titlea, .content-title, .title-box h1, .title-box h2"
)


def now_utc_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def clean_whitespace(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\u3000", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    non_empty = [line for line in lines if line]
    return "\n".join(non_empty)


def make_summary(text: str, limit: int = SUMMARY_CHARS) -> str:
    compact = re.sub(r"\s+", " ", text).strip()
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1].rstrip() + "…"


def canonicalize_url(raw_url: str) -> str | None:
    """Normalize HTTP(S) URL and reject URLs carrying credentials or session tokens."""
    if not raw_url:
        return None
    raw_url = raw_url.strip()
    if raw_url.startswith(("#", "javascript:", "mailto:", "tel:", "data:")):
        return None
    try:
        parts = urlsplit(raw_url)
    except ValueError:
        return None
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
        return None
    if parts.username or parts.password:
        return None

    filtered_qs: list[tuple[str, str]] = []
    for k, v in parse_qsl(parts.query, keep_blank_values=True):
        norm_k = k.lower().replace("-", "").replace("_", "")
        if norm_k in CREDENTIAL_PARAM_KEYS:
            return None
        if norm_k.startswith("utm"):
            continue
        filtered_qs.append((k, v))

    if parts.fragment:
        for seg in parts.fragment.split("&"):
            key = seg.split("=", 1)[0].lower().replace("-", "").replace("_", "")
            if key in CREDENTIAL_PARAM_KEYS:
                return None

    scheme = parts.scheme.lower()
    netloc = parts.hostname.lower() if parts.hostname else ""
    try:
        port = parts.port
    except ValueError:
        return None
    if not netloc:
        return None
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{netloc}:{port}"
    path = parts.path or "/"
    query = urlencode(filtered_qs, doseq=True)
    return urlunsplit((scheme, netloc, path, query, ""))


def _maybe_unquote_pct(text: str) -> str:
    if not text:
        return ""
    cleaned = text.strip()
    if re.search(r"%[0-9a-fA-F]{2}", cleaned):
        try:
            decoded = unquote(cleaned)
            if decoded.strip():
                return decoded.strip()
        except Exception:
            pass
    return cleaned


def _extract_filename_from_cd(content_disposition: str | None) -> str:
    if not content_disposition:
        return ""
    m_star = re.search(r"filename\*\s*=\s*(?:UTF-8''|utf-8'')?([^;\r\n]+)", content_disposition)
    if m_star:
        return _maybe_unquote_pct(m_star.group(1).strip().strip('"'))
    m = re.search(r'filename\s*=\s*"?([^";\r\n]+)"?', content_disposition, re.I)
    if m:
        return _maybe_unquote_pct(m.group(1).strip())
    return ""


def detect_doc_type(
    url: str,
    content_type: str | None = None,
    content_disposition: str | None = None,
) -> DocType:
    """Determine document type from Content-Disposition, URL extension, and Content-Type."""
    cd_name = _extract_filename_from_cd(content_disposition).lower()
    path_lower = urlsplit(url).path.lower()

    for candidate in (cd_name, path_lower):
        for ext, dtype in DOC_EXTENSIONS.items():
            if candidate.endswith(ext):
                return dtype

    ct = (content_type or "").split(";", 1)[0].strip().lower()
    if ct == "application/pdf":
        return "pdf"
    if "wordprocessingml" in ct:
        return "docx"
    if ct == "application/msword":
        return "doc"
    if "spreadsheetml" in ct:
        return "xlsx"
    if ct == "application/vnd.ms-excel":
        return "xls"
    if "presentationml" in ct:
        return "pptx"
    if ct == "application/vnd.ms-powerpoint":
        return "ppt"
    if ct in {"application/zip", "application/x-zip-compressed", "application/x-rar-compressed", "application/x-7z-compressed"}:
        return "zip"
    if ct in {"text/html", "application/xhtml+xml", ""} or path_lower.endswith((".htm", ".html", ".psp", ".jsp", ".php", "/")):
        return "html"
    return "other"


def extract_publish_date(text: str, url: str) -> str | None:
    """Extract YYYY-MM-DD publish date from WebPlus URLs or page header metadata."""
    max_date = dt.date.today() + dt.timedelta(days=1)

    # Pattern 1: WebPlus URL like /2026/0409/c15436a726133/page.htm
    m_url = re.search(r"/(20\d{2})/(\d{2})(\d{2})/", url)
    if m_url:
        y, m, d = int(m_url.group(1)), int(m_url.group(2)), int(m_url.group(3))
        try:
            cand = dt.date(y, m, d)
            if cand <= max_date:
                return cand.isoformat()
        except ValueError:
            pass

    # Pattern 2: WordPress/news URL /2026/09/16/ or /2026-09-16/
    m_url2 = re.search(r"/(20\d{2})[-/](\d{1,2})[-/](\d{1,2})/", url)
    if m_url2:
        y, m, d = int(m_url2.group(1)), int(m_url2.group(2)), int(m_url2.group(3))
        try:
            cand = dt.date(y, m, d)
            if cand <= max_date:
                return cand.isoformat()
        except ValueError:
            pass

    head = text[:2000]
    for pat in (
        r"(?:发布时间|发布日期|发表时间|更新时间|日期|时间)\s*[:：]?\s*(20\d{2})\s*[-./年]\s*(\d{1,2})\s*[-./月]\s*(\d{1,2})",
        r"\b(20\d{2})[-./](\d{1,2})[-./](\d{1,2})\b",
        r"(20\d{2})年(\d{1,2})月(\d{1,2})日",
    ):
        for match in re.finditer(pat, head):
            y, m, d = int(match.group(1)), int(match.group(2)), int(match.group(3))
            if 2005 <= y <= max_date.year:
                try:
                    cand = dt.date(y, m, d)
                    if cand <= max_date:
                        return cand.isoformat()
                except ValueError:
                    continue
    return None


def decode_html_bytes(raw: bytes, content_type: str | None = None) -> str:
    if content_type:
        m = re.search(r"charset=([a-zA-Z0-9._-]+)", content_type, re.I)
        if m:
            try:
                return raw.decode(m.group(1).strip("'\""), errors="replace")
            except LookupError:
                pass
    head_ascii = raw[:2048].decode("ascii", errors="ignore")
    m_meta = re.search(r"charset\s*=\s*['\"]?\s*([a-zA-Z0-9._-]+)", head_ascii, re.I)
    if m_meta:
        try:
            return raw.decode(m_meta.group(1).strip(), errors="replace")
        except LookupError:
            pass
    for enc in ("utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def is_attachment_url(url: str) -> bool:
    lower = url.lower()
    parts = urlsplit(lower)
    path = parts.path
    if any(path.endswith(ext) for ext in DOC_EXTENSIONS):
        return True
    if path.endswith((".htm", ".html", ".psp", ".jsp", ".php", "/")):
        return False
    if "attachment_id=" in parts.query or "filedownload" in lower:
        return True
    if "_upload/article/files/" in lower or "wp-content/uploads/" in lower:
        return True
    return False


def _should_skip_url(url: str) -> bool:
    path = urlsplit(url.lower()).path.rstrip("/")
    if path.endswith("/feed"):
        return True
    return any(path.endswith(ext) for ext in SKIP_EXTENSIONS)


def classify_link(url: str, anchor_text: str) -> tuple[int, bool, str | None]:
    """Score a link so download centers, attachments, and notices are visited first."""
    lower_url = url.lower()
    text = anchor_text.strip()
    is_file = is_attachment_url(url)

    section_hint: str | None = None
    if any(k in text or k in lower_url for k in ("下载", "download", "附件", "表格")):
        section_hint = "下载中心"
    elif any(k in text or k in lower_url for k in ("规章", "制度", "办法", "规定", "document")):
        section_hint = "规章制度"
    elif any(k in text or k in lower_url for k in ("通知", "公告", "公示", "notice")):
        section_hint = "通知公告"
    elif any(k in text or k in lower_url for k in ("师资", "导师", "教师", "faculty", "people")):
        section_hint = "师资与导师"

    if is_file:
        return 120, True, section_hint or "附件资料"

    score = 40
    if any(k in text.lower() or k in lower_url for k in HIGH_VALUE_KEYWORDS):
        score += 45
    if any(seg in lower_url for seg in ("/list.", "/category/", "/column/", "/download", "/notice", "/document")):
        score += 15
    if len(text) >= 6:
        score += 5
    return score, False, section_hint


def is_generic_attachment_title(text: str | None) -> bool:
    """Return True when an attachment anchor text is only a generic download/format label."""
    raw = re.sub(r"^[\[\(（\s]+|[\]\)）\s]+$", "", (text or "").strip())
    if not raw:
        return True
    folded = re.sub(r"\s+", " ", raw).casefold()
    if folded in _GENERIC_ATTACHMENT_TITLES:
        return True
    return bool(_GENERIC_DOWNLOAD_LABEL_RE.match(folded))


def _norm_title_token(text: str) -> str:
    cleaned = re.sub(r"\s+", "", (text or "").strip()).casefold()
    cleaned = re.sub(r"^[\-|—–:：/]+|[\-|—–:：/]+$", "", cleaned)
    return _UNIV_PREFIX_RE.sub("", cleaned)


def _is_generic_or_site_title(candidate: str, site_name: str) -> bool:
    norm = _norm_title_token(candidate)
    if not norm or _GENERIC_HTML_TITLE_RE.match(norm):
        return True
    norm_site = _norm_title_token(site_name)
    return bool(norm_site) and norm == norm_site


def _clean_article_heading(raw: str) -> str:
    text = re.sub(r"\s+", " ", (raw or "").strip())
    text = _HTML_TITLE_META_TAIL_RE.sub("", text).strip()
    return text


def _extract_best_html_title(
    soup: BeautifulSoup,
    title_tag: str,
    site_name: str,
    canonical: str,
    content_text: str = "",
) -> str:
    """Prefer specific in-page article headings when <title> only names the site or section."""
    clean_tag = re.sub(r"\s+", " ", (title_tag or "").strip())
    if clean_tag and not _is_generic_or_site_title(clean_tag, site_name):
        return clean_tag

    def _accept(cand: str) -> str | None:
        c = _clean_article_heading(cand)
        if not (4 <= len(c) <= 140):
            return None
        if re.match(r"^[一二三四五六七八九十]+、", c):
            return None
        if _is_generic_or_site_title(c, site_name):
            return None
        return c

    candidate_tags = [
        *soup.select(_ARTICLE_TITLE_SELECTORS),
        *soup.find_all("h1"),
        *soup.find_all(["h2", "h3", "h4"]),
    ]
    for tag in candidate_tags:
        if tag.find_parent(["nav", "footer", "script", "style"]):
            continue
        picked = _accept(tag.get_text(" ", strip=True))
        if picked:
            return picked

    if content_text:
        m_crumb = _BREADCRUMB_TITLE_RE.search(content_text[:600])
        if m_crumb:
            seg1 = _clean_article_heading(m_crumb.group(1) or "")
            seg2 = _clean_article_heading(m_crumb.group(2) or "")
            if seg2 and len(seg2) >= 6 and not _is_generic_or_site_title(seg2, site_name):
                return seg2[:140]
            if seg1 and clean_tag and not _is_generic_or_site_title(seg1, site_name) or (seg1 and clean_tag):
                return f"{seg1} - {clean_tag}"[:140]

    return clean_tag or canonical


def parse_html(
    url: str,
    html_bytes: bytes,
    site_cfg: dict,
    content_type: str | None = None,
    parent_page_url: str | None = None,
    section_hint: str | None = None,
) -> tuple[DocumentRecord, list[DiscoveredLink]]:
    """Parse an HTML page into a DocumentRecord and prioritized child links."""
    canonical = canonicalize_url(url) or url
    doc_id = make_doc_id(canonical)
    site_id = site_cfg["id"]
    row_key = make_row_key(site_id, doc_id)

    html_text = decode_html_bytes(html_bytes, content_type=content_type)
    soup = BeautifulSoup(html_text, "lxml")

    title_tag = soup.title.get_text(" ", strip=True) if soup.title else ""
    link_hint_title = re.sub(r"\s+", " ", title_tag.strip()) or canonical

    discovered: list[DiscoveredLink] = []
    seen_links: set[str] = set()

    # Handle meta-refresh redirects explicitly as high-priority links
    for meta in soup.find_all("meta"):
        if str(meta.get("http-equiv", "")).lower() == "refresh":
            content_val = str(meta.get("content", ""))
            m_ref = re.search(r"url\s*=\s*['\"]?([^'\";\s]+)", content_val, re.I)
            if m_ref:
                target = canonicalize_url(urljoin(canonical, m_ref.group(1)))
                if target and target not in seen_links:
                    seen_links.add(target)
                    discovered.append(
                        DiscoveredLink(url=target, text=link_hint_title, priority=110, is_file_hint=is_attachment_url(target), section_hint=section_hint)
                    )

    # Collect <a href> and Sudy/WebPlus file attachment attributes before stripping nav
    for tag in soup.find_all(["a", "span", "div"]):
        candidates: list[tuple[str, str]] = []
        if tag.name == "a" and tag.get("href"):
            candidates.append((str(tag.get("href")), tag.get_text(" ", strip=True)))
        for attr in ("sudyfile-attr", "data-file-url"):
            val = tag.get(attr)
            if val:
                m_file = re.search(r"['\"]?url['\"]?\s*[:=]\s*['\"]([^'\"]+)['\"]", str(val))
                if m_file:
                    candidates.append((m_file.group(1), tag.get_text(" ", strip=True)))
                elif str(val).startswith(("http", "/")):
                    candidates.append((str(val), tag.get_text(" ", strip=True)))

        for href, anchor_text in candidates:
            try:
                joined_url = urljoin(canonical, href)
            except ValueError:
                continue
            abs_url = canonicalize_url(joined_url)
            if not abs_url or abs_url == canonical or abs_url in seen_links or _should_skip_url(abs_url):
                continue
            seen_links.add(abs_url)
            prio, is_file, sec = classify_link(abs_url, anchor_text)
            discovered.append(
                DiscoveredLink(
                    url=abs_url,
                    text=anchor_text[:160],
                    priority=prio,
                    is_file_hint=is_file,
                    section_hint=sec or section_hint,
                )
            )

    # Extract clean main text without scripts/nav/footer chrome
    for junk in soup(["script", "style", "noscript", "iframe", "svg"]):
        junk.decompose()
    for chrome in list(soup.find_all(["nav", "footer"])):
        if chrome.attrs is not None:
            chrome.decompose()
    body_text_len = len(soup.get_text(" ", strip=True))
    wide_aside_tokens = {
        "col-md-8",
        "col-md-9",
        "col-md-10",
        "col-lg-8",
        "col-lg-9",
        "col-lg-10",
        "main",
        "content",
    }
    for aside in list(soup.find_all("aside")):
        if aside.attrs is None:
            continue
        cls_tokens = {str(c).lower() for c in (aside.get("class") or [])}
        aside_len = len(aside.get_text(" ", strip=True))
        if cls_tokens & wide_aside_tokens:
            continue
        if body_text_len > 0 and (aside_len / body_text_len) >= 0.45:
            continue
        aside.decompose()

    raw_text = soup.get_text("\n")
    content_text = clean_whitespace(raw_text)
    title = _extract_best_html_title(
        soup,
        title_tag,
        site_cfg.get("name", ""),
        canonical,
        content_text=content_text,
    )
    if len(content_text) > MAX_TEXT_CHARS:
        content_text = content_text[:MAX_TEXT_CHARS]
        truncated = True
    else:
        truncated = False

    published_at = extract_publish_date(content_text + "\n" + html_text[:3000], canonical)

    parse_status = "complete"
    parse_note: str | None = None
    lower_html = html_text.lower()
    if (len(content_text) < 25 and "<script" in lower_html) or (
        len(content_text) < 80
        and (
            'id="app"' in lower_html
            or 'id="root"' in lower_html
            or "window.location" in lower_html
            or 'http-equiv="refresh"' in lower_html
        )
    ):
        parse_status = "js_only"
        parse_note = "页面正文过短，疑似前端 JavaScript 渲染或跳转壳页，未执行浏览器脚本"
    elif truncated:
        parse_status = "partial"
        parse_note = f"HTML 正文超过 {MAX_TEXT_CHARS} 字符，已截断保存前 {MAX_TEXT_CHARS} 字符"

    record = DocumentRecord(
        doc_id=doc_id,
        row_key=row_key,
        url=url,
        canonical_url=canonical,
        parent_page_url=parent_page_url,
        site_id=site_id,
        site_name=site_cfg["name"],
        dept_type=site_cfg["dept_type"],
        section=section_hint,
        doc_type="html",
        title=title[:300],
        published_at=published_at,
        collected_at=now_utc_iso(),
        content_text=content_text,
        summary=make_summary(content_text or title),
        file_size=len(html_bytes),
        parse_status=parse_status,
        parse_note=parse_note,
        opportunity_relevant=bool(site_cfg.get("opportunity_relevant", True)),
    )
    return record, discovered


def _guess_attachment_title(url: str, link_text: str, content_disposition: str | None) -> str:
    cd_name = _extract_filename_from_cd(content_disposition)
    clean_link = _maybe_unquote_pct(link_text)
    if clean_link and len(clean_link) >= 3 and not is_generic_attachment_title(clean_link):
        return clean_link[:250]
    if cd_name:
        return cd_name[:250]
    seg = _maybe_unquote_pct(urlsplit(url).path.rsplit("/", 1)[-1])
    return (seg or clean_link or url)[:250]


def parse_binary_document(
    url: str,
    data: bytes,
    doc_type: DocType,
    site_cfg: dict,
    parent_page_url: str | None = None,
    link_text: str = "",
    content_disposition: str | None = None,
    section_hint: str | None = None,
) -> DocumentRecord:
    """Extract text from PDF/DOCX/XLSX/PPTX or keep honest metadata for legacy/archive formats."""
    canonical = canonicalize_url(url) or url
    doc_id = make_doc_id(canonical)
    site_id = site_cfg["id"]
    row_key = make_row_key(site_id, doc_id)

    title = _guess_attachment_title(canonical, link_text, content_disposition)
    content_text = ""
    parse_status = "complete"
    parse_note: str | None = None

    try:
        if doc_type == "pdf":
            with fitz.open(stream=data, filetype="pdf") as pdf_doc:
                page_count = pdf_doc.page_count
                meta_title = (pdf_doc.metadata or {}).get("title") or ""
                if meta_title.strip() and title == canonical:
                    title = meta_title.strip()[:250]
                max_pages = min(page_count, 80)
                chunks: list[str] = []
                for idx in range(max_pages):
                    chunks.append(pdf_doc[idx].get_text("text"))
                content_text = clean_whitespace("\n".join(chunks))
                if page_count > 0 and len(re.sub(r"\s+", "", content_text)) < 20:
                    parse_status = "unreadable_scan"
                    parse_note = f"PDF 共 {page_count} 页，未提取到有效文本（疑似扫描件或纯图片 PDF）"
                elif page_count > max_pages:
                    parse_status = "partial"
                    parse_note = f"PDF 共 {page_count} 页，仅抽取前 {max_pages} 页"

        elif doc_type == "docx":
            doc = DocxDocument(io.BytesIO(data))
            parts: list[str] = [p.text for p in doc.paragraphs if p.text.strip()]
            for table in doc.tables:
                for row in table.rows:
                    cells = [c.text.strip() for c in row.cells if c.text.strip()]
                    if cells:
                        parts.append(" | ".join(cells))
            content_text = clean_whitespace("\n".join(parts))
            if not content_text:
                parse_status = "partial"
                parse_note = "DOCX 正文与表格未提取到可读文本"

        elif doc_type == "xlsx":
            wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            lines: list[str] = []
            truncated_rows = False
            try:
                for sheet_name in wb.sheetnames[:10]:
                    ws = wb[sheet_name]
                    lines.append(f"[工作表] {sheet_name}")
                    for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                        if r_idx >= 1500:
                            truncated_rows = True
                            break
                        vals = [str(v).strip() for v in row if v is not None and str(v).strip()]
                        if vals:
                            lines.append(" | ".join(vals))
            finally:
                wb.close()
            content_text = clean_whitespace("\n".join(lines))
            if truncated_rows:
                parse_status = "partial"
                parse_note = "XLSX 行数较多，每个工作表仅抽取前 1500 行"

        elif doc_type == "pptx":
            prs = Presentation(io.BytesIO(data))
            slides_text: list[str] = []
            for s_idx, slide in enumerate(prs.slides, start=1):
                items: list[str] = []
                for shape in slide.shapes:
                    if getattr(shape, "has_text_frame", False):
                        txt = shape.text_frame.text.strip()
                        if txt:
                            items.append(txt)
                    if getattr(shape, "has_table", False):
                        for row in shape.table.rows:
                            cells = [c.text.strip() for c in row.cells if c.text.strip()]
                            if cells:
                                items.append(" | ".join(cells))
                if items:
                    slides_text.append(f"[第{s_idx}页] " + "\n".join(items))
            content_text = clean_whitespace("\n".join(slides_text))

        elif doc_type == "xls":
            try:
                wb = xlrd.open_workbook(file_contents=data)
                lines: list[str] = []
                truncated_rows = False
                for sheet in wb.sheets()[:10]:
                    lines.append(f"[工作表] {sheet.name}")
                    for r_idx in range(min(sheet.nrows, 1500)):
                        vals = [str(sheet.cell_value(r_idx, c_idx)).strip() for c_idx in range(sheet.ncols)]
                        non_empty = [v for v in vals if v]
                        if non_empty:
                            lines.append(" | ".join(non_empty))
                    if sheet.nrows > 1500:
                        truncated_rows = True
                content_text = clean_whitespace("\n".join(lines))
                if truncated_rows:
                    parse_status = "partial"
                    parse_note = "XLS 行数较多，每个工作表仅抽取前 1500 行"
                elif not content_text:
                    parse_status = "partial"
                    parse_note = "XLS 工作表未提取到可读文本"
            except xlrd.XLRDError:
                head_snip = data.lstrip()[:200].lower()
                if b"<html" in head_snip or b"<table" in head_snip or b"<?xml" in head_snip:
                    soup_xls = BeautifulSoup(decode_html_bytes(data), "lxml")
                    content_text = clean_whitespace(soup_xls.get_text("\n"))
                    parse_note = "文件扩展名为 .xls 但内容为 HTML/XML 表格，已抽取文本"
                else:
                    raise

        elif doc_type in ("doc", "ppt"):
            is_ole2 = data.startswith(b"\xd0\xcf\x11\xe0")
            is_text_like = len(data) > 0 and (
                data.lstrip().startswith((b"{\\rtf", b"<", b"MIME-Version")) or b"\x00" not in data[:512]
            )
            soffice_bin = (shutil.which("soffice") or shutil.which("libreoffice")) if (is_ole2 or is_text_like) else None
            extracted = ""
            conv_note = ""
            if soffice_bin:
                with tempfile.TemporaryDirectory(prefix="ustc_soffice_") as tmpdir:
                    tmp_path = Path(tmpdir)
                    in_file = tmp_path / f"input.{doc_type}"
                    profile_dir = tmp_path / "profile"
                    in_file.write_bytes(data)
                    proc = subprocess.Popen(
                        [
                            soffice_bin,
                            "--headless",
                            "--norestore",
                            f"-env:UserInstallation=file://{profile_dir}",
                            "--convert-to",
                            "txt:Text",
                            "--outdir",
                            str(tmp_path),
                            str(in_file),
                        ],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        start_new_session=True,
                    )
                    try:
                        proc.communicate(timeout=15)
                        out_txt = tmp_path / "input.txt"
                        if proc.returncode == 0 and out_txt.exists():
                            extracted = clean_whitespace(out_txt.read_text(encoding="utf-8", errors="replace"))
                        else:
                            conv_note = "soffice 转换未生成文本"
                    except subprocess.TimeoutExpired:
                        try:
                            os.killpg(proc.pid, signal.SIGKILL)
                        except OSError:
                            proc.kill()
                        proc.wait()
                        conv_note = "soffice 转换超时"
            else:
                conv_note = "非有效二进制文档或未安装 LibreOffice"

            if extracted:
                content_text = extracted
            else:
                parse_status = "metadata_only"
                parse_note = f"格式 {doc_type} 未能抽取正文（{conv_note or '疑似无文本内容'}），仅保留文件名与来源页面"

        else:
            parse_status = "metadata_only"
            parse_note = f"格式 {doc_type} 仅保留文件名、大小与来源页面信息，未解析内部二进制正文"

    except Exception as exc:  # noqa: BLE001
        parse_status = "failed"
        parse_note = f"解析 {doc_type} 失败: {type(exc).__name__}: {str(exc)[:160]}"

    if len(content_text) > MAX_TEXT_CHARS:
        content_text = content_text[:MAX_TEXT_CHARS]
        if parse_status == "complete":
            parse_status = "partial"
            parse_note = f"文档正文超过 {MAX_TEXT_CHARS} 字符，已截断"

    published_at = extract_publish_date(content_text + "\n" + title, canonical)
    if not published_at and parent_page_url:
        published_at = extract_publish_date("", parent_page_url)

    return DocumentRecord(
        doc_id=doc_id,
        row_key=row_key,
        url=url,
        canonical_url=canonical,
        parent_page_url=parent_page_url,
        site_id=site_id,
        site_name=site_cfg["name"],
        dept_type=site_cfg["dept_type"],
        section=section_hint or "下载中心/附件",
        doc_type=doc_type,
        title=title,
        published_at=published_at,
        collected_at=now_utc_iso(),
        content_text=content_text,
        summary=make_summary(content_text or f"{title}（{doc_type}，来源页：{parent_page_url or canonical}）"),
        file_size=len(data),
        parse_status=parse_status,
        parse_note=parse_note,
        opportunity_relevant=bool(site_cfg.get("opportunity_relevant", True)),
    )
