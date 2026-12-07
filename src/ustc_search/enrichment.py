"""Document classification, temporal version matching, parent-attachment bundling, and safe local file lookup."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import unquote, urlsplit

from ustc_search.tokenizer import compute_idf, tokenize_text

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_FILES_ROOT = PROJECT_ROOT / "data" / "files"

DOC_KIND_LABELS: dict[str, str] = {
    "form": "申请表/模板",
    "policy": "管理办法/制度",
    "curriculum": "培养方案/大纲",
    "guide": "指南/操作手册",
    "notice": "通知/公示/简章",
    "general": "综合页面",
}

_VALID_SITE_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
_VALID_DOC_ID_RE = re.compile(r"^[a-f0-9]{16}$")
_VALID_DOC_TYPE_RE = re.compile(r"^[a-z0-9]{1,12}$")

_FORM_RE = re.compile(
    r"(申请表|登记表|汇总表|推荐表|审批表|承诺书|协议书|申报表|考核表|确认表|备案表|信息表|回执|"
    r"委托书|模板|样表|请假条|清单|application[\s_-]*form)",
    re.IGNORECASE,
)
_LIST_PUBLICITY_RE = re.compile(
    r"(名单公示|候选人名单|获奖名单|获奖者名单|获得者名单|拟录取名单|名单总表|公示名单)",
    re.IGNORECASE,
)
_NEWS_STORY_RE = re.compile(
    r"(举办|圆满落幕|座谈会|交流会|研讨会|支部工作|专题讲座|宣讲会|沙龙|分享会|"
    r"大赛|亮相|荣获|获奖|喜报|讲座|报告会|成果|开幕|闭幕|顺利举行|一等奖|二等奖|三等奖|特等奖)",
    re.IGNORECASE,
)
_CURRICULUM_RE = re.compile(
    r"(培养方案|培养计划|教学计划|课程大纲|教学大纲|选课手册|课程简介|课程设置|curriculum)",
    re.IGNORECASE,
)
_POLICY_RE = re.compile(
    r"(管理办法|实施细则|暂行办法|管理规定|评选办法|评审办法|工作办法|工作规定|"
    r"管理条例|工作条例|细则|章程|守则|职责|规定|办法)",
    re.IGNORECASE,
)
_GUIDE_RE = re.compile(
    r"(操作手册|使用手册|用户手册|办事指南|入门指南|使用说明|执行说明|流程说明|"
    r"指导意见|操作流程|常见问题|指南|手册|faq|download/all|资料下载|文档下载|下载中心)",
    re.IGNORECASE,
)
_NOTICE_RE = re.compile(
    r"(通知|公示|公告|简章|招生|招聘|报名|申报|评选|征集|选拔|关于|获奖|推免)",
    re.IGNORECASE,
)

_PUB_YEAR_RE = re.compile(r"^(20(?:0\d|1\d|2\d|30))\b")
_TITLE_YEAR_RE = re.compile(r"(20(?:0\d|1\d|2\d|30))(?=\s*[年届级度\-/]|$|\D)")
_URL_YEAR_RE = re.compile(r"/(20(?:0\d|1\d|2\d|30))(?:/|-|\d{2})")


def normalize_link_url(url: str | None) -> str:
    """Normalize HTTP/HTTPS differences and trailing slashes when matching parent links."""
    if not url:
        return ""
    u = url.strip()
    if u.startswith("http://"):
        u = "https://" + u[len("http://") :]
    if u.count("/") > 2 and u.endswith("/"):
        u = u.rstrip("/")
    return u


def classify_doc_kind(
    title: str,
    url: str = "",
    doc_type: str = "html",
    content_text: str = "",
    section: str | None = None,
) -> str:
    """Classify a document into one of the six practical campus archive categories."""
    t = (title or "").strip()
    u = (url or "").strip()
    sec = (section or "").strip()

    # Download index pages themselves are navigation/guides rather than fillable forms.
    is_list_page = doc_type == "html" and (
        u.endswith("/list.htm") or u.endswith("/download/all") or u.rstrip("/").endswith("/download")
    )

    if _LIST_PUBLICITY_RE.search(t):
        return "notice"

    if not is_list_page and _FORM_RE.search(t):
        # Names/lists combined with explicit policy words stay policy unless xls/xlsx spreadsheet.
        if doc_type in ("xls", "xlsx") or not _POLICY_RE.search(t):
            return "form"

    if (_CURRICULUM_RE.search(t) and not (_NEWS_STORY_RE.search(t) and "培养方案" not in t)) or (
        doc_type == "html"
        and _CURRICULUM_RE.search(sec)
        and not _NEWS_STORY_RE.search(t)
        and not _NOTICE_RE.search(t)
    ):
        return "curriculum"

    if _POLICY_RE.search(t):
        return "policy"

    if _GUIDE_RE.search(t) or (is_list_page and ("下载" in t or "指南" in t)):
        return "guide"

    if _NOTICE_RE.search(t) or "/notice/" in u.lower():
        return "notice"

    if doc_type in ("doc", "docx", "xls", "xlsx") and any(k in t for k in ("表", "附件")):
        return "form"

    # Light fallback using opening content lines when titles are generic; exclude HTML nav menus.
    head = (content_text or "")[:180]
    if doc_type != "html" and not _NEWS_STORY_RE.search(t) and _CURRICULUM_RE.search(head):
        return "curriculum"
    if _POLICY_RE.search(head) and doc_type != "html":
        return "policy"
    return "general"


def extract_doc_year(published_at: str | None, title: str = "", url: str = "") -> int | None:
    """Extract the most reliable 4-digit year in 2000..2030 from date, title, or URL."""
    if published_at:
        m = _PUB_YEAR_RE.match(published_at.strip())
        if m:
            return int(m.group(1))

    title_years = [int(y) for y in _TITLE_YEAR_RE.findall(title or "") if 2000 <= int(y) <= 2030]
    if title_years:
        return max(title_years)

    url_years = [int(y) for y in _URL_YEAR_RE.findall(url or "") if 2000 <= int(y) <= 2030]
    if url_years:
        return max(url_years)
    return None


def resolve_local_file(
    site_id: str,
    doc_id: str,
    doc_type: str,
    files_root: Path | None = None,
) -> Path | None:
    """Safely resolve a cached binary attachment under data/files/<site_id>/<doc_id>.<ext>."""
    if not site_id or not doc_id or not doc_type or doc_type == "html":
        return None
    if not (_VALID_SITE_RE.match(site_id) and _VALID_DOC_ID_RE.match(doc_id) and _VALID_DOC_TYPE_RE.match(doc_type)):
        return None

    root = (files_root or DEFAULT_FILES_ROOT).resolve()
    candidate = (root / site_id / f"{doc_id}.{doc_type}").resolve()
    if not candidate.is_relative_to(root):
        return None
    return candidate if candidate.is_file() else None


def _brief_doc_ref(doc: dict, has_local_file: bool) -> dict:
    return {
        "doc_id": doc["doc_id"],
        "row_key": doc["row_key"],
        "title": doc["title"],
        "url": doc["url"],
        "site_id": doc["site_id"],
        "doc_type": doc["doc_type"],
        "doc_kind": doc.get("doc_kind") or classify_doc_kind(
            doc["title"], doc["url"], doc["doc_type"], doc.get("content_text", ""), doc.get("section")
        ),
        "file_size": int(doc.get("file_size") or 0),
        "published_at": doc.get("published_at") or None,
        "parse_status": doc.get("parse_status", "complete"),
        "has_local_file": has_local_file,
    }


def build_parent_attachment_graph(
    docs: list[dict],
    files_root: Path | None = None,
) -> dict[str, dict]:
    """Bundle each page with its attached files and each attachment with its parent/siblings."""
    url_to_doc: dict[str, dict] = {}
    local_flags: dict[str, bool] = {}

    for doc in docs:
        did = doc["doc_id"]
        local_flags[did] = resolve_local_file(
            doc["site_id"], did, doc["doc_type"], files_root=files_root
        ) is not None
        for raw_u in (doc.get("canonical_url"), doc.get("url")):
            norm = normalize_link_url(raw_u)
            if norm and norm not in url_to_doc:
                url_to_doc[norm] = doc

    attachments_by_parent: dict[str, list[dict]] = defaultdict(list)
    for doc in docs:
        if doc.get("doc_type") == "html":
            continue
        p_norm = normalize_link_url(doc.get("parent_page_url"))
        if p_norm:
            attachments_by_parent[p_norm].append(doc)

    for p_norm in attachments_by_parent:
        attachments_by_parent[p_norm].sort(key=lambda d: (d.get("title") or "", d["doc_id"]))

    graph: dict[str, dict] = {}
    for doc in docs:
        did = doc["doc_id"]
        p_norm = normalize_link_url(doc.get("parent_page_url"))
        self_urls = {normalize_link_url(doc.get("canonical_url")), normalize_link_url(doc.get("url"))}

        parent_doc_ref: dict | None = None
        if p_norm and p_norm not in self_urls and p_norm in url_to_doc:
            p_doc = url_to_doc[p_norm]
            if p_doc["doc_id"] != did:
                parent_doc_ref = _brief_doc_ref(p_doc, local_flags[p_doc["doc_id"]])

        child_attachments: list[dict] = []
        seen_children: set[str] = set()
        for self_u in self_urls:
            if not self_u:
                continue
            for child in attachments_by_parent.get(self_u, ()):
                if child["doc_id"] != did and child["doc_id"] not in seen_children:
                    seen_children.add(child["doc_id"])
                    child_attachments.append(_brief_doc_ref(child, local_flags[child["doc_id"]]))

        sibling_attachments: list[dict] = []
        if doc.get("doc_type") != "html" and p_norm:
            for sib in attachments_by_parent.get(p_norm, ()):
                if sib["doc_id"] != did:
                    sibling_attachments.append(_brief_doc_ref(sib, local_flags[sib["doc_id"]]))
                if len(sibling_attachments) >= 15:
                    break

        graph[did] = {
            "has_local_file": local_flags[did],
            "parent_doc": parent_doc_ref,
            "child_attachments": child_attachments[:20],
            "sibling_attachments": sibling_attachments,
        }
    return graph


def build_term_weights_from_docs(docs: list[dict], top_terms: int = 40) -> dict[str, dict[str, float]]:
    """Compute TF-IDF term weights per doc_id without requiring Spark (used by SQLite export/tests)."""
    doc_tokens: list[tuple[str, Counter[str]]] = []
    df_counts: Counter[str] = Counter()
    for doc in docs:
        text = f"{doc.get('title') or ''}\n{doc.get('title') or ''}\n{doc.get('content_text') or ''}"
        counts = Counter(tokenize_text(text))
        doc_tokens.append((doc["doc_id"], counts))
        for term in counts:
            df_counts[term] += 1

    n_docs = max(len(docs), 1)
    weights_map: dict[str, dict[str, float]] = {}
    for did, counts in doc_tokens:
        scored = [
            (term, (1.0 + math.log(tf)) * compute_idf(n_docs, df_counts[term]))
            for term, tf in counts.items()
        ]
        scored.sort(key=lambda item: item[1], reverse=True)
        weights_map[did] = dict(scored[:top_terms])
    return weights_map


_NAVIGATION_PATH_RE = re.compile(
    r"(?:^|/)(?:main|index|default|home|list\d*|list[_-]\d+)"
    r"(?:\.(?:html?|aspx?|php|psp))?$|"
    r"(?:^|/)(?:downloads?(?:/all)?|notices?|news|archives?|categories|faculty|column/\d+|category/[^/]+(?:/[^/]+)?)/?$",
    re.IGNORECASE,
)
_GENERIC_TITLES = {
    "首页", "主页", "通知公告", "新闻动态", "文档下载", "资料下载", "下载中心",
    "规章制度", "办事指南", "招生信息", "招生工作", "本科生", "研究生", "教授",
    "副教授", "学院简介", "学院动态", "部门介绍", "联系我们", "点击此处手动下载",
    "立即下载", "下载", "提示信息", "馆务公开", "服务指南", "图书馆志愿者",
    "资源导航", "机构设置", "网站地图", "栏目列表",
    "科研类通知", "综合新闻", "媒体聚焦", "学术动态", "院内要闻", "学院新闻",
    "教务通知", "新闻公告",
}
_TITLE_SITE_SPLIT_RE = re.compile(r"\s*(?:\||—|–|-|:|：)\s*(?:中国科学技术大学|中国科大|中科大|ustc).*$", re.IGNORECASE)
_WEBPLUS_DATE_RE = re.compile(r"/(\d{4})/(\d{2})(\d{2})/[^/]+/page\.html?$", re.IGNORECASE)


def _version_family_title(title: str) -> str:
    """Keep document identity while removing only explicit year/edition decorations."""
    text = unicodedata.normalize("NFKC", title or "").casefold().strip()
    text = re.sub(r"\.(?:pdf|docx?|xlsx?|pptx?|zip)\s*$", "", text)
    text = re.sub(r"^附件\s*[\d一二三四五六七八九十]+\s*[:、.\-]?\s*", "", text)
    text = re.sub(r"(?:19|20)\d{2}\s*[-/—至]\s*(?:19|20)\d{2}\s*学年", "", text)
    text = re.sub(r"(?:19|20)\d{2}\s*(?:年度|学年|年|届|级)?\s*(?:修订|修正|更新)?\s*版?", "", text)
    text = re.sub(r"\bv(?:ersion)?\s*\d+(?:\.\d+)*\b", "", text)
    text = re.sub(r"第\s*[\d一二三四五六七八九十]+\s*版", "", text)
    text = re.sub(r"(?:修订|修正|更新)(?:版|本)?", "", text)
    return re.sub(r"[\W_]+", "", text)


def is_navigation_doc(doc: dict) -> bool:
    if doc.get("doc_type") != "html":
        return False
    try:
        # Query strings/fragments must not hide main.htm or list.htm endpoints.
        path = unquote(urlsplit(doc.get("url") or "").path).rstrip("/")
    except ValueError:
        return True
    if not path or _NAVIGATION_PATH_RE.search(path):
        return True
    raw_title = doc.get("title") or ""
    title = _version_family_title(raw_title)
    title_main = _version_family_title(_TITLE_SITE_SPLIT_RE.sub("", raw_title))
    site_title = _version_family_title(doc.get("site_name") or "")
    # The corpus alternates between the university's full name and abbreviations.
    university_prefix = r"^(?:中国科学技术大学|中国科大|中科大|ustc)"
    if title in _GENERIC_TITLES or title_main in _GENERIC_TITLES:
        return True
    norm_site = re.sub(university_prefix, "", site_title)
    return bool(norm_site) and re.sub(university_prefix, "", title) == norm_site


_is_navigation_doc = is_navigation_doc


def _version_publication_date(doc: dict) -> date | None:
    """Validate explicit publication metadata; never infer a date from content/doc_year."""
    raw = doc.get("published_at")
    if not isinstance(raw, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        return None
    try:
        published = date.fromisoformat(raw)
        collected = doc.get("collected_at")
        if collected and published > date.fromisoformat(str(collected)[:10]):
            return None
    except ValueError:
        return None

    # WebPlus dates in an article URL are stronger evidence than a date found
    # in attachment text (which may be a deadline or an agreement's end date).
    source_url = doc.get("url") if doc.get("doc_type") == "html" else doc.get("parent_page_url")
    try:
        match = _WEBPLUS_DATE_RE.search(unquote(urlsplit(source_url or "").path))
        if match and published != date(*(int(part) for part in match.groups())):
            return None
    except ValueError:
        return None
    return published


def valid_newer_version(base: dict, cand: dict) -> bool:
    """Return whether metadata supports a later edition of the same document family.

    This also accepts cached document references, allowing readers to suppress
    stale, overly broad version hints without rebuilding an existing index.
    Missing or uncertain dates cannot be replaced by title/body years. Similar
    content alone is insufficient evidence of a replacement edition.
    """
    if not base.get("site_id") or base.get("site_id") != cand.get("site_id"):
        return False
    if not base.get("doc_type") or base.get("doc_type") != cand.get("doc_type"):
        return False
    if base.get("doc_id") and base.get("doc_id") == cand.get("doc_id"):
        return False
    if _is_navigation_doc(base) or _is_navigation_doc(cand):
        return False

    families = [_version_family_title(doc.get("title") or "") for doc in (base, cand)]
    if len(families[0]) < 6 or families[0] != families[1]:
        return False
    # Generic attachment link text is no more useful than a generic page title.
    if families[0] in _GENERIC_TITLES or any("<" in (doc.get("title") or "") for doc in (base, cand)):
        return False
    kinds = [doc.get("doc_kind") or classify_doc_kind(
        doc.get("title") or "", doc.get("url") or "", doc.get("doc_type") or ""
    ) for doc in (base, cand)]
    if kinds[0] != kinds[1]:
        return False

    base_date = _version_publication_date(base)
    candidate_date = _version_publication_date(cand)
    return base_date is not None and candidate_date is not None and candidate_date > base_date


def _is_candidate_newer(base: dict, cand: dict, sim: float) -> bool:
    return sim >= 0.26 and valid_newer_version(base, cand)


def compute_related_and_newer_docs(
    docs: list[dict],
    doc_term_weights: dict[str, dict[str, float]],
    *,
    top_k: int = 5,
    min_sim: float = 0.18,
) -> dict[str, dict]:
    """Compute top similar docs and detect strictly newer candidate versions per doc_id."""
    doc_by_id: dict[str, dict] = {doc["doc_id"]: doc for doc in docs}
    norm_vecs: dict[str, dict[str, float]] = {}
    inverted: dict[str, list[tuple[str, float]]] = defaultdict(list)

    for doc in docs:
        did = doc["doc_id"]
        raw_weights = doc_term_weights.get(did) or {}
        if not raw_weights:
            continue
        top_items = sorted(raw_weights.items(), key=lambda kv: kv[1], reverse=True)[:40]
        norm = math.sqrt(sum(w * w for _, w in top_items))
        if norm <= 0.0:
            continue
        vec = {term: w / norm for term, w in top_items}
        norm_vecs[did] = vec
        for term, nw in vec.items():
            inverted[term].append((did, nw))

    results: dict[str, dict] = {}
    for doc in docs:
        did = doc["doc_id"]
        vec = norm_vecs.get(did)
        if not vec:
            results[did] = {"related_docs": [], "newer_version": None}
            continue

        accum: dict[str, float] = defaultdict(float)
        for term, w_a in vec.items():
            for other_id, w_b in inverted.get(term, ()):
                if other_id != did:
                    accum[other_id] += w_a * w_b

        self_url = normalize_link_url(doc.get("canonical_url"))
        candidates: list[dict] = []
        newer_pool: list[dict] = []

        for other_id, sim in accum.items():
            if sim < min_sim:
                continue
            other = doc_by_id.get(other_id)
            if not other:
                continue
            if self_url and normalize_link_url(other.get("canonical_url")) == self_url:
                continue

            is_newer = _is_candidate_newer(doc, other, sim)
            entry = {
                "doc_id": other["doc_id"],
                "row_key": other["row_key"],
                "title": other["title"],
                "url": other["url"],
                "site_id": other["site_id"],
                "site_name": other["site_name"],
                "doc_type": other["doc_type"],
                "doc_kind": other.get("doc_kind") or "general",
                "published_at": other.get("published_at") or None,
                "collected_at": other.get("collected_at") or None,
                "parent_page_url": other.get("parent_page_url") or None,
                "doc_year": other.get("doc_year"),
                "similarity": round(float(sim), 4),
                "is_newer": is_newer,
            }
            candidates.append(entry)
            if is_newer:
                newer_pool.append(entry)

        candidates.sort(key=lambda item: (item["similarity"], item["doc_year"] or 0), reverse=True)
        newer_version: dict | None = None
        if newer_pool:
            newer_version = max(
                newer_pool,
                key=lambda item: (
                    item["published_at"] or "",
                    item["similarity"],
                ),
            )

        results[did] = {
            "related_docs": candidates[:top_k],
            "newer_version": newer_version,
        }
    return results
