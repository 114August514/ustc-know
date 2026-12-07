"""FastAPI search, file preview/download, source coverage, and evidence synthesis API."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ustc_search.doc_analyzer import analyze_document, ask_document
from ustc_search.enrichment import DOC_KIND_LABELS, resolve_local_file
from ustc_search.previews import (
    PREVIEWABLE_OFFICE_TYPES,
    ensure_preview_pdf,
    resolve_preview_pdf,
    soffice_binary,
)
from ustc_search.search_engine import FEED_TOPICS, PROJECT_ROOT, HybridSearchEngine
from ustc_search.synthesizer import synthesize_answer, synthesize_feed

app = FastAPI(title="科大知道（USTC Know）信息发现引擎", version="0.2.0")

_MEDIA_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "doc": "application/msword",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xls": "application/vnd.ms-excel",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "ppt": "application/vnd.ms-powerpoint",
    "zip": "application/zip",
}

_WEB_DIST_DIR = PROJECT_ROOT / "web" / "dist"
if (_WEB_DIST_DIR / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(_WEB_DIST_DIR / "assets")), name="web_assets")


@app.get("/ustc-logo-side.svg", include_in_schema=False)
def serve_logo_side() -> FileResponse:
    for candidate in (_WEB_DIST_DIR / "ustc-logo-side.svg", PROJECT_ROOT / "web" / "public" / "ustc-logo-side.svg"):
        if candidate.is_file():
            return FileResponse(str(candidate), media_type="image/svg+xml")
    raise HTTPException(status_code=404, detail="USTC logo asset not found")


@app.get("/ustc-emblem.png", include_in_schema=False)
def serve_emblem() -> FileResponse:
    for candidate in (_WEB_DIST_DIR / "ustc-emblem.png", PROJECT_ROOT / "web" / "public" / "ustc-emblem.png"):
        if candidate.is_file():
            return FileResponse(str(candidate), media_type="image/png")
    raise HTTPException(status_code=404, detail="USTC emblem asset not found")


class SynthesizeRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=300)
    mode: Literal["extractive", "llm"] = "extractive"
    doc_ids: list[str] | None = None
    row_keys: list[str] | None = None
    site_id: str | None = None
    dept_type: str | None = None
    doc_type: str | None = None
    doc_kind: str | None = None
    year: int | None = None
    opportunity_only: bool = False
    attachments_only: bool = False
    top_k: int = Field(6, ge=1, le=12)
    backend: Literal["auto", "hbase", "sqlite"] = "auto"


class DocAskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=300)
    mode: Literal["extractive", "llm"] = "extractive"
    backend: Literal["auto", "hbase", "sqlite"] = "auto"
    top_k: int = Field(4, ge=1, le=8)


@lru_cache(maxsize=1)
def get_engine() -> HybridSearchEngine:
    return HybridSearchEngine()


def _attach_file_urls(doc: dict, engine: HybridSearchEngine) -> dict:
    doc_id = doc.get("doc_id") or ""
    site_id = doc.get("site_id") or ""
    doc_type = doc.get("doc_type") or "html"
    files_root = engine.hbase_engine.files_root
    local_path = resolve_local_file(site_id, doc_id, doc_type, files_root=files_root)
    doc["has_local_file"] = local_path is not None
    if local_path is not None:
        doc["file_download_url"] = f"/api/files/{doc_id}?download=1"
        if doc_type == "pdf":
            doc["file_preview_url"] = f"/api/files/{doc_id}"
            doc["preview_mode"] = "pdf"
        elif doc_type in PREVIEWABLE_OFFICE_TYPES and (
            resolve_preview_pdf(site_id, doc_id, files_root=files_root) is not None
            or soffice_binary() is not None
        ):
            doc["file_preview_url"] = f"/api/files/{doc_id}?preview=pdf"
            doc["preview_mode"] = "pdf"
        else:
            doc["file_preview_url"] = f"/api/files/{doc_id}"
            doc["preview_mode"] = None
    else:
        doc["file_preview_url"] = None
        doc["file_download_url"] = None
        doc["preview_mode"] = None
    doc["doc_kind_label"] = DOC_KIND_LABELS.get(doc.get("doc_kind", "general"), doc.get("doc_kind", ""))
    return doc


@app.get("/api/health")
def health() -> dict:
    return get_engine().get_status()


@app.get("/api/stats")
def stats(backend: Literal["auto", "hbase", "sqlite"] = Query("auto")) -> dict:
    try:
        return get_engine().get_stats(backend=backend)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/sources")
def sources(backend: Literal["auto", "hbase", "sqlite"] = Query("auto")) -> dict:
    try:
        items = get_engine().list_sources(backend=backend)
        status = get_engine().get_status()
        return {
            "active_backend": status["active_backend"] if backend == "auto" else backend,
            "sources": items,
            "doc_kind_labels": DOC_KIND_LABELS,
        }
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/search")
def search(
    q: str = Query(..., min_length=1, description="检索关键词"),
    site_id: str | None = Query(None),
    dept_type: str | None = Query(None),
    doc_type: str | None = Query(None),
    doc_kind: str | None = Query(None),
    year: int | None = Query(None),
    opportunity_only: bool = Query(False),
    attachments_only: bool = Query(False),
    sort_by: Literal["relevance", "newest"] = Query("relevance"),
    backend: Literal["auto", "hbase", "sqlite"] = Query("auto"),
    limit: int = Query(20, ge=1, le=50),
) -> dict:
    engine = get_engine()
    try:
        res = engine.search(
            q,
            site_id=site_id or None,
            dept_type=dept_type or None,
            doc_type=doc_type or None,
            doc_kind=doc_kind or None,
            year=year,
            opportunity_only=opportunity_only,
            attachments_only=attachments_only,
            sort_by=sort_by,
            backend=backend,
            limit=limit,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    res["hits"] = [_attach_file_urls(hit, engine) for hit in res.get("hits", [])]
    return res


@app.get("/api/feed")
def feed(
    topic: Literal["all", "deadlines", "forms", "policy", "curriculum", "guide", "opportunity"] = Query("all"),
    site_id: str | None = Query(None),
    dept_type: str | None = Query(None),
    doc_type: str | None = Query(None),
    doc_kind: str | None = Query(None),
    year: int | None = Query(None),
    opportunity_only: bool = Query(False),
    attachments_only: bool = Query(False),
    sort_by: Literal["newest", "relevance"] = Query("newest"),
    limit: int = Query(20, ge=1, le=50),
    include_synthesis: bool = Query(True),
    synthesis_mode: Literal["extractive", "llm"] = Query("extractive"),
    backend: Literal["auto", "hbase", "sqlite"] = Query("auto"),
) -> dict:
    engine = get_engine()
    try:
        res = engine.feed(
            topic,
            site_id=site_id or None,
            dept_type=dept_type or None,
            doc_type=doc_type or None,
            doc_kind=doc_kind or None,
            year=year,
            opportunity_only=opportunity_only,
            attachments_only=attachments_only,
            sort_by=sort_by,
            backend=backend,
            limit=limit,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    used_backend = res.get("backend", "auto")
    hits = [_attach_file_urls(hit, engine) for hit in res.get("hits", [])]

    synthesis: dict | None = None
    if include_synthesis:
        top_keys = [h["row_key"] for h in hits[:12] if h.get("row_key")]
        top_docs = engine.get_documents(top_keys, include_body=True, backend=used_backend) if top_keys else []
        top_docs = [_attach_file_urls(d, engine) for d in top_docs]
        topic_cfg = FEED_TOPICS[topic]
        synthesis = synthesize_feed(
            res["topic_label"],
            topic_cfg["query"],
            top_docs,
            mode=synthesis_mode,
            max_citations=6,
        )
        synthesis["backend"] = used_backend

    return {
        "backend": used_backend,
        "topic": topic,
        "topic_label": res["topic_label"],
        "total_candidates": res["total_candidates"],
        "hits": hits,
        "synthesis": synthesis,
    }


@app.get("/api/doc/{key}")
def get_doc(
    key: str,
    backend: Literal["auto", "hbase", "sqlite"] = Query("auto"),
) -> dict:
    engine = get_engine()
    try:
        doc = engine.get_document(key, backend=backend)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return _attach_file_urls(doc, engine)


@app.get("/api/doc/{key}/analyze")
def analyze_doc(
    key: str,
    backend: Literal["auto", "hbase", "sqlite"] = Query("auto"),
) -> dict:
    engine = get_engine()
    try:
        used_backend = engine.resolve_backend(backend)
        doc = engine.get_document(key, backend=used_backend)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    doc = _attach_file_urls(doc, engine)
    return {**analyze_document(doc), "backend": used_backend}


@app.post("/api/doc/{key}/ask")
def ask_doc(key: str, req: DocAskRequest) -> dict:
    if not req.question.strip():
        raise HTTPException(status_code=422, detail="Question must not be blank")
    engine = get_engine()
    try:
        used_backend = engine.resolve_backend(req.backend)
        doc = engine.get_document(key, backend=used_backend)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    doc = _attach_file_urls(doc, engine)
    return {
        **ask_document(doc, req.question, mode=req.mode, max_citations=req.top_k),
        "backend": used_backend,
    }


@app.get("/api/files/{doc_id}")
def get_local_file(
    doc_id: str,
    download: bool = Query(False),
    preview: Literal["pdf"] | None = Query(None),
    backend: Literal["auto", "hbase", "sqlite"] = Query("auto"),
) -> FileResponse:
    engine = get_engine()
    try:
        doc = engine.get_document(doc_id, backend=backend)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    files_root = engine.hbase_engine.files_root
    local_path = resolve_local_file(
        doc["site_id"],
        doc["doc_id"],
        doc["doc_type"],
        files_root=files_root,
    )
    if local_path is None:
        raise HTTPException(status_code=404, detail="Local cached attachment file not found")

    title_clean = "".join(ch if ch not in '\\/:*?"<>|\r\n' else "_" for ch in (doc.get("title") or doc["doc_id"])).strip()
    if not title_clean:
        title_clean = doc["doc_id"]

    if preview == "pdf" and not download:
        pdf_path = ensure_preview_pdf(
            local_path,
            doc["site_id"],
            doc["doc_id"],
            doc["doc_type"],
            files_root=files_root,
        )
        if pdf_path is None:
            raise HTTPException(status_code=404, detail="PDF preview unavailable for this document")
        stem = title_clean[: -len(doc["doc_type"]) - 1] if title_clean.lower().endswith(f".{doc['doc_type']}") else title_clean
        pdf_filename = f"{stem}.pdf"
        content_disposition = f"inline; filename=\"{doc['doc_id']}.pdf\"; filename*=UTF-8''{quote(pdf_filename)}"
        return FileResponse(
            path=str(pdf_path),
            media_type="application/pdf",
            headers={"Content-Disposition": content_disposition},
        )

    ext = doc["doc_type"]
    filename = title_clean if title_clean.lower().endswith(f".{ext}") else f"{title_clean}.{ext}"
    disposition_type = "attachment" if download else "inline"
    ascii_fallback = f"{doc['doc_id']}.{ext}"
    content_disposition = f"{disposition_type}; filename=\"{ascii_fallback}\"; filename*=UTF-8''{quote(filename)}"

    return FileResponse(
        path=str(local_path),
        media_type=_MEDIA_TYPES.get(ext, "application/octet-stream"),
        headers={"Content-Disposition": content_disposition},
    )


@app.post("/api/synthesize")
def synthesize(req: SynthesizeRequest) -> dict:
    engine = get_engine()
    explicit_keys = list(dict.fromkeys([*(req.row_keys or []), *(req.doc_ids or [])]))
    try:
        if explicit_keys:
            used_backend = engine.resolve_backend(req.backend)
            docs = engine.get_documents(explicit_keys[:12], include_body=True, backend=used_backend)
        else:
            search_res = engine.search(
                req.query,
                site_id=req.site_id,
                dept_type=req.dept_type,
                doc_type=req.doc_type,
                doc_kind=req.doc_kind,
                year=req.year,
                opportunity_only=req.opportunity_only,
                attachments_only=req.attachments_only,
                backend=req.backend,
                limit=req.top_k,
            )
            used_backend = search_res.get("backend", "auto")
            hits = search_res.get("hits", [])
            if not hits:
                docs = []
            else:
                score_by_id = {h["doc_id"]: h.get("score", 0.0) for h in hits}
                docs = engine.get_documents([h["row_key"] for h in hits], include_body=True, backend=used_backend)
                for d in docs:
                    d["score"] = score_by_id.get(d["doc_id"], 0.0)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    docs = [_attach_file_urls(d, engine) for d in docs]
    result = synthesize_answer(req.query, docs, mode=req.mode, max_citations=req.top_k)
    result["backend"] = used_backend
    return result


_FALLBACK_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>科大知道 · USTC Know 信息发现引擎</title>
  <style>
    :root { --blue: #014da1; --ink: #231f20; --muted: #5e5b5c; --rule: #bcbdbf; }
    body { margin: 0; font-family: Arial, "PingFang SC", "Noto Sans CJK SC", sans-serif; color: var(--ink); background: #fff; }
    header { border-bottom: 2px solid var(--blue); padding: 14px 24px; }
    main { max-width: 960px; margin: 24px auto; padding: 0 16px; line-height: 1.7; }
    .meta { color: var(--muted); font-size: 14px; }
  </style>
</head>
<body>
  <header><strong>中国科学技术大学 · 科大知道（USTC Know）API</strong></header>
  <main>
    <p>后端 API 已就绪：<code>/api/health</code> · <code>/api/stats</code> · <code>/api/sources</code> · <code>/api/search</code> · <code>/api/feed</code> · <code>/api/doc/{key}</code> · <code>/api/doc/{key}/analyze</code> · <code>/api/doc/{key}/ask</code> · <code>/api/files/{doc_id}</code> · <code>/api/synthesize</code></p>
    <p class="meta">新版 USTC VIS Web 前端将在 B4 阶段构建至 <code>web/dist/</code> 并由本服务直接托管。</p>
  </main>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    dist_index = _WEB_DIST_DIR / "index.html"
    if dist_index.is_file():
        return HTMLResponse(content=dist_index.read_text(encoding="utf-8"))
    return HTMLResponse(content=_FALLBACK_HTML)
