"""Shared V2 routes. Each entry point checks its own immutable data boundary."""
from __future__ import annotations

import logging
import uuid
import ipaddress
from dataclasses import asdict
from datetime import date
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Path, Query as HttpQuery, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.concurrency import run_in_threadpool

from ustc_know.knowledge.answer import analyze, ask, summarize_selected
from ustc_know.knowledge.evidence import clean, is_noise
from ustc_know.knowledge.index import Knowledge
from ustc_know.corpus.publication import verify_publication_receipt
from ustc_know.retrieval.analyzer import plan_query
from ustc_know.retrieval.contract import Query as RetrievalQuery

log=logging.getLogger(__name__)

class StrictModel(BaseModel):
    model_config=ConfigDict(extra="forbid",from_attributes=True)

class ErrorBody(StrictModel):
    code:str
    message:str

class ErrorResponse(StrictModel):
    error:ErrorBody
    request_id:str

class SourceOut(StrictModel):
    source_id:str
    document_count:int
    attachment_count:int
    source_name:str|None=None
    department_type:str|None=None

class SourcesResponse(StrictModel):
    snapshot_id:str
    backend:str
    items:list[SourceOut]

class HitOut(StrictModel):
    document_id:str
    source_id:str
    title:str
    format:str
    published_date:date|None
    score:float
    matched_clauses:int
    source_name:str|None=None
    snippet:str=""
    deadline:date|None=None
    is_form:bool=False
    access_note:str|None=None
    department_type:str|None=None
    newer_version_id:str|None=None
    form_id:str|None=None

class SearchResponse(StrictModel):
    snapshot_id:str
    backend:str
    total:int
    items:list[HitOut]
    next_offset:int|None

class DocumentResponse(StrictModel):
    snapshot_id:str
    backend:str
    document_id:str
    source_id:str
    source_name:str
    department_type:str
    format:str
    title:str
    canonical_url:str
    parent_url:str|None
    published_date:date|None
    collected_at:str
    body:str
    parse_status:str
    access_note:str|None
    demo_download_url:str|None=None

class AttachmentOut(StrictModel):
    document_id:str
    title:str
    format:str
    parent_url:str|None

class AttachmentsResponse(StrictModel):
    snapshot_id:str
    backend:str
    total:int
    items:list[AttachmentOut]
    next_offset:int|None

class EvidenceOut(StrictModel):
    document_id:str
    body_sha256:str
    paragraph:int
    start:int
    end:int
    quote:str

class DetailedEvidenceOut(StrictModel):
    document_id:str
    body_sha256:str
    paragraph:int
    start:int
    end:int
    quote:str

class AnalysisResponse(StrictModel):
    snapshot_id:str
    backend:str
    document_id:str
    knowledge:dict
    questions:list[str]
    key_excerpts:list[DetailedEvidenceOut]

class QuestionRequest(StrictModel):
    question:str=Field(min_length=1,max_length=300)
    use_model:bool=Field(default=False,strict=True)

class AnswerClaim(StrictModel):
    text:str
    refs:list[int]

class AnswerResponse(StrictModel):
    snapshot_id:str
    backend:str
    status:Literal["evidence_found","insufficient_evidence"]
    mode:str
    evidence:list[EvidenceOut]
    claims:list[AnswerClaim]
    model:str|None=None
    retrieval:str|None=None
    fallback_reason:str|None=None

class QuestionResponse(AnswerResponse):
    document_id:str

class SelectionRequest(StrictModel):
    document_ids:list[str]=Field(min_length=1,max_length=12)

    @field_validator("document_ids")
    @classmethod
    def validate_ids(cls,value):
        if any(not isinstance(x,str) or len(x)!=16 or any(c not in "0123456789abcdef" for c in x) for x in value):
            raise ValueError("document IDs must be 16 lowercase hexadecimal characters")
        if len(set(value))!=len(value):
            raise ValueError("document IDs must be distinct")
        return value

class SelectionEvidenceOut(StrictModel):
    document_id:str
    body_sha256:str
    paragraph:int
    start:int
    end:int
    quote:str

class SelectionQuestion(SelectionRequest,QuestionRequest):
    pass

class SelectionAnswer(AnswerResponse):
    selected_ids:list[str]

class SelectionItem(StrictModel):
    document_id:str
    title:str
    evidence:list[SelectionEvidenceOut]

class SelectionResponse(StrictModel):
    snapshot_id:str
    backend:str
    selected_ids:list[str]
    items:list[SelectionItem]
    mode:Literal["extractive"]

class FeedItem(StrictModel):
    document_id:str
    title:str
    source_id:str
    date:str|None
    published_date:str|None=None
    format:str
    document_title:str|None=None
    parent_url:str|None=None
    audience:str|None=None
    month_day:str|None=None
    time:str|None=None
    certainty:str|None=None
    evidence:EvidenceOut|None=None
    year_evidence:dict|None=None

class FeedResponse(StrictModel):
    snapshot_id:str
    backend:str
    total:int
    items:list[FeedItem]
    next_offset:int|None

class PrivateViewInfo(StrictModel):
    readable: int
    login_required: int


class HealthResponse(StrictModel):
    status:Literal["ok"]
    snapshot_id:str
    backend:str
    demo:bool|None=None
    demo_date:date|None=None
    model:str|None=None
    private_view:PrivateViewInfo|None=None


def _snippet(body: str, query: str) -> str:
    """Limit text processing independently of document length and hit count."""
    lines = clean(body[:2048]).splitlines()
    text = " ".join(" ".join(line.split()) for line in lines if not is_noise(line))
    term = query.strip().strip('"')
    start = max(0, text.find(term) - 32)
    end = start + 120
    return ("…" if start else "") + text[start:end] + ("…" if len(text) > end else "")


def _page_items(knowledge: Knowledge, hits, query: str, as_of: date) -> list[HitOut]:
    """One ordered batch for this page only. Never reparse bodies for features."""
    ids = [hit.document_id for hit in hits]
    if not ids:
        return []
    records = knowledge.engine.documents(ids)
    if [record["document_id"] for record in records] != ids:
        raise ValueError("search page / document mismatch")
    items = []
    for hit, record in zip(hits, records):
        row = knowledge.rows[hit.document_id]
        if row["body_sha256"] != record["body_sha256"]:
            raise ValueError("search page / knowledge mismatch")
        item = HitOut.model_validate(hit)
        item.source_name = record["source_name"]
        item.department_type = record["department_type"]
        item.access_note = record["access_note"]
        if record["parse_status"] in {"complete", "partial"} and not item.access_note:
            item.snippet = _snippet(record["body"], query)
            item.is_form = row["is_form"]
            if row["newer_versions"]:
                item.newer_version_id = row["newer_versions"][-1]
            item.form_id = next((a for a in row["attachments"] if knowledge.rows[a]["is_form"]), None)
            deadlines = sorted(date.fromisoformat(event["date"]) for event in row["deadlines"]
                               if event["date"] and event.get("audience") != "institutional"
                               and event["certainty"].startswith("explicit"))
            if deadlines:
                item.deadline = next((d for d in deadlines if d >= as_of), deadlines[-1])
        items.append(item)
    return items


def _matching_document_ids(engine, text, source_id, as_of, **filters):
    """Intersect before the feed's own ordering, deduplication and pagination."""
    if not text.strip() and all(v is None or v is False for v in filters.values()):
        return None
    result = set()
    start = 0
    while True:
        page = engine.search(RetrievalQuery(text=text, source_id=source_id, as_of=as_of,
                                            offset=start, limit=100, **filters))
        result.update(hit.document_id for hit in page.hits)
        if page.next_offset is None:
            return result
        if page.next_offset <= start:
            raise ValueError("search pagination did not advance")
        start = page.next_offset


def _validate_query(text: str) -> None:
    try:
        plan_query(text)
    except ValueError as exc:
        raise HTTPException(422, "Invalid search query") from exc

def _error(status:int,code:str,message:str,request_id:str):
    return JSONResponse(status_code=status,content={
        "error":{"code":code,"message":message},"request_id":request_id
    })

def create_app(engine,knowledge:Knowledge,publication_receipt:dict)->FastAPI:
    """Create an app only for a reviewed, snapshot-bound publication receipt.

    Receipt digest is an integrity check, not a digital signature. The operator
    and deployment boundary remain responsible for approval-file custody.
    """
    return _application(engine,knowledge,publication_receipt)


# One immutable, wholly fictitious snapshot built by scripts/serve_demo.py.
# No CLI argument or environment value can supply a different fingerprint.
_DEMO_SNAPSHOT = "7abe14f5873c3e4e512f1370c38e65397623c989f1e3ab6c1f7ef327abadba08"


def _application(engine,knowledge:Knowledge,publication_receipt:dict|None,*,
                 demo_date:date|None=None,private=None)->FastAPI:
    if not isinstance(knowledge,Knowledge) or knowledge.engine is not engine:
        raise ValueError("knowledge and retrieval engine must share one runtime")
    if engine.context.snapshot_id!=knowledge.context.snapshot_id or engine.context.backend not in {"sqlite","hbase"}:
        raise ValueError("runtime context mismatch")
    if private is not None:
        from .local import PrivateCampus, SNAPSHOT
        if (type(private) is not PrivateCampus or private.engine is not engine
                or private.knowledge is not knowledge or engine.context.snapshot_id != SNAPSHOT
                or publication_receipt is not None or demo_date is not None):
            raise ValueError("invalid private view")
    elif demo_date is None:
        verify_publication_receipt(publication_receipt,knowledge.manifest)
    else:
        from ustc_know.corpus.snapshot import digest, encoded
        from ustc_know.retrieval.sqlite import SQLiteRetrieval, verify_index
        payload = {k:v for k,v in knowledge.manifest.items() if k != "snapshot_id"}
        if (publication_receipt is not None or type(engine) is not SQLiteRetrieval
                or engine.context.snapshot_id != _DEMO_SNAPSHOT
                or knowledge.manifest["snapshot_id"] != _DEMO_SNAPSHOT
                or digest(encoded(payload)) != _DEMO_SNAPSHOT):
            raise ValueError("offline demo requires the built-in synthetic snapshot")
        verify_index(engine.path,knowledge.manifest)
    app=FastAPI(title="USTC Know API",version="2.0.0",docs_url=None if private else "/docs",
                redoc_url=None if private else "/redoc",openapi_url=None if private else "/openapi.json")
    app.state.engine=engine
    app.state.knowledge=knowledge
    app.state.snapshot_id=engine.context.snapshot_id
    app.state.backend=engine.context.backend
    app.state.demo_sources={}
    app.state.demo_downloads={}
    app.state.demo_provider=None

    @app.middleware("http")
    async def request_id(request:Request,call_next):
        request.state.request_id=uuid.uuid4().hex
        host=request.client.host if request.client else ""
        try:
            loopback=ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback=False
        if not loopback:
            response=_error(403,"loopback_only","The operator API accepts loopback clients only.",request.state.request_id)
        if private and loopback:
            allowed = f"127.0.0.1:{private.port}"
            if (request.headers.getlist("host") != [allowed] or
                    request.headers.get("origin", "http://" + allowed) != "http://" + allowed or
                    request.headers.get("sec-fetch-site", "none") not in {"none", "same-origin"}):
                return _error(403, "local_only", "Private local view.", request.state.request_id)
        if loopback:
            response=await call_next(request)
        if private:
            response.headers.update({
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Cross-Origin-Resource-Policy": "same-origin",
                "Content-Security-Policy": "default-src 'self'; connect-src 'self'; img-src 'self' data: blob:; "
                    "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; "
                    "object-src 'none'",
            })
        response.headers["X-Request-ID"]=request.state.request_id
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request:Request,exc:RequestValidationError):
        return _error(422,"validation_error","Request parameters are invalid.",request.state.request_id)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request:Request,exc:StarletteHTTPException):
        code=("not_found" if exc.status_code==404 else
              "context_mismatch" if exc.status_code==409 else "http_error")
        message=("Resource not found." if exc.status_code==404 else
                 "Requested backend/snapshot context mismatch." if exc.status_code==409 else str(exc.detail))
        return _error(exc.status_code,code,message,request.state.request_id)

    def backend_failure(request:Request,exc:Exception):
        if not private:
            log.exception("V2 API backend operation failed",exc_info=exc)
        return _error(503,"backend_unavailable","The selected retrieval backend is unavailable.",request.state.request_id)

    def require_context(backend, snapshot_id):
        if backend != app.state.backend or snapshot_id != app.state.snapshot_id:
            raise HTTPException(409,"Requested backend/snapshot context mismatch")

    @app.get("/healthz",response_model=HealthResponse,response_model_exclude_none=True)
    def health():
        return HealthResponse(status="ok",snapshot_id=app.state.snapshot_id,backend=app.state.backend,
            demo=True if demo_date else None,demo_date=demo_date,
            private_view=private.stats if private else None,
            model=app.state.demo_provider.model if app.state.demo_provider and not private else None)

    @app.get("/api/v2/sources",response_model=SourcesResponse,response_model_exclude_none=True)
    def sources(request:Request,backend:Literal["sqlite","hbase"],snapshot_id:Annotated[str,HttpQuery(pattern=r"^[0-9a-f]{64}$")]):
        require_context(backend,snapshot_id)
        try:items=engine.sources()
        except Exception as exc:return backend_failure(request,exc)
        if demo_date or private:
            details = private.sources if private else app.state.demo_sources
            items=[{**item,**details[item["source_id"]]} for item in items]
        return SourcesResponse(snapshot_id=app.state.snapshot_id,backend=app.state.backend,items=items)

    @app.get("/api/v2/search",response_model=SearchResponse)
    def search(request:Request,q:Annotated[str,HttpQuery(max_length=300)]="",
               source_id:Annotated[str|None,HttpQuery(max_length=128)]=None,
               department_type:Annotated[str|None,HttpQuery(max_length=64)]=None,
               format:Annotated[str|None,HttpQuery(max_length=16)]=None,
               year:Annotated[int|None,HttpQuery(ge=1900,le=2100)]=None,
               as_of:date|None=None,
               attachments_only:bool=False,
               sort:Literal["relevance","newest"]="relevance",
               offset:Annotated[int,HttpQuery(ge=0)]=0,
               limit:Annotated[int,HttpQuery(ge=1,le=100)]=20,
               backend:Literal["sqlite","hbase"]=HttpQuery(...),
               snapshot_id:str=HttpQuery(...,pattern=r"^[0-9a-f]{64}$")):
        require_context(backend,snapshot_id)
        _validate_query(q)
        try:
            query=RetrievalQuery(text=q,source_id=source_id,department_type=department_type,
                format=format,year=year,as_of=as_of or demo_date,attachments_only=attachments_only,sort=sort,
                offset=offset,limit=limit)
        except ValueError:
            raise HTTPException(422,"Invalid search query")
        try:
            result=engine.search(query)
            items=_page_items(knowledge,result.hits,q,query.as_of or date.today())
        except Exception as exc:return backend_failure(request,exc)
        return SearchResponse(snapshot_id=result.context.snapshot_id,backend=result.context.backend,
            total=result.total,items=items,
            next_offset=result.next_offset)

    @app.get("/api/v2/documents/{document_id}",response_model=DocumentResponse,response_model_exclude_unset=True)
    def document(document_id:Annotated[str,Path(pattern=r"^[0-9a-f]{16}$")],request:Request,
                 backend:Literal["sqlite","hbase"]=HttpQuery(...),
                 snapshot_id:str=HttpQuery(...,pattern=r"^[0-9a-f]{64}$")):
        require_context(backend,snapshot_id)
        try:pair=knowledge.document(document_id)
        except Exception as exc:return backend_failure(request,exc)
        if pair is None:raise HTTPException(404,"Document not found")
        rec,_=pair
        return DocumentResponse(snapshot_id=app.state.snapshot_id,backend=app.state.backend,
            document_id=rec["document_id"],source_id=rec["source_id"],source_name=rec["source_name"],
            department_type=rec["department_type"],format=rec["format"],title=rec["title"],
            canonical_url=rec["canonical_url"],parent_url=rec["parent_url"],
            published_date=rec["published_date"],collected_at=rec["collected_at"],body=rec["body"],
            parse_status=rec["parse_status"],access_note=rec["access_note"],
            **app.state.demo_downloads.get(document_id,{}))

    @app.get("/api/v2/documents/{document_id}/attachments",response_model=AttachmentsResponse)
    def attachments(document_id:Annotated[str,Path(pattern=r"^[0-9a-f]{16}$")],request:Request,
                    backend:Literal["sqlite","hbase"]=HttpQuery(...),
                    snapshot_id:str=HttpQuery(...,pattern=r"^[0-9a-f]{64}$"),
                    offset:Annotated[int,HttpQuery(ge=0)]=0,
                    limit:Annotated[int,HttpQuery(ge=1,le=100)]=20):
        require_context(backend,snapshot_id)
        try:result=knowledge.attachments(document_id,offset,limit)
        except Exception as exc:return backend_failure(request,exc)
        if result is None:raise HTTPException(404,"Document not found")
        return AttachmentsResponse(snapshot_id=app.state.snapshot_id,backend=app.state.backend,
            total=result["total"],items=result["items"],next_offset=result["next_offset"])

    @app.get("/api/v2/documents/{document_id}/analysis",response_model=AnalysisResponse)
    def document_analysis(document_id:Annotated[str,Path(pattern=r"^[0-9a-f]{16}$")],request:Request,
                          backend:Literal["sqlite","hbase"]=HttpQuery(...),
                          snapshot_id:str=HttpQuery(...,pattern=r"^[0-9a-f]{64}$")):
        require_context(backend,snapshot_id)
        try:result=analyze(knowledge,document_id)
        except Exception as exc:return backend_failure(request,exc)
        if result is None:raise HTTPException(404,"Document not found")
        return AnalysisResponse(snapshot_id=app.state.snapshot_id,backend=app.state.backend,
            document_id=result["document_id"],knowledge=result["knowledge"],
            questions=result["questions"],key_excerpts=result["key_excerpts"])

    async def answer_request(request,ids,payload):
        from ustc_know.knowledge.context import retrieve
        question=payload.question.strip()
        if not question:
            raise HTTPException(422,"Invalid question")
        remote=payload.use_model
        if remote:
            # A loopback browser alone is not permission to use the gateway.
            if (demo_date is None or app.state.snapshot_id != _DEMO_SNAPSHOT
                    or request.url.hostname not in {"localhost","127.0.0.1","::1"}
                    or request.headers.get("X-Demo-Question") != "confirmed"
                    or request.headers.get("sec-fetch-site","same-origin") not in {"same-origin","none"}
                    or request.headers.get("origin",str(request.base_url).rstrip("/")) != str(request.base_url).rstrip("/")):
                raise HTTPException(403,"Remote reading is restricted to the confirmed demo")
        try:
            records=await run_in_threadpool(engine.documents,ids)
        except Exception:
            raise HTTPException(503,"Selected source unavailable") from None
        if [doc["document_id"] for doc in records]!=ids:
            raise HTTPException(404,"Document not found")
        failed=None
        if remote:
            provider=app.state.demo_provider
            if provider is None:
                failed="not_configured"
            else:
                try:
                    result=await provider.answer(records,question)
                except PermissionError:
                    raise HTTPException(403,"This selection cannot be sent") from None
                except Exception:
                    # No request text, credentials or raw upstream errors in logs.
                    failed="provider_unavailable"
                else:
                    result["status"]="evidence_found" if result["evidence"] else "insufficient_evidence"
                    return result
        try:
            if len(ids)==1:
                result=await run_in_threadpool(ask,knowledge,ids[0],question)
                if result is None:
                    raise HTTPException(404,"Document not found")
                evidence=result["evidence"]
            else:
                _,passages=await run_in_threadpool(retrieve,records,question)
                evidence=[asdict(p) for p in passages[:6]]
        except ValueError:
            evidence=[]
        return dict(status="evidence_found" if evidence else "insufficient_evidence",
                    evidence=evidence,claims=[],mode="extractive_fallback" if failed else "extractive",
                    fallback_reason=failed)

    @app.post("/api/v2/documents/{document_id}/questions",response_model=QuestionResponse)
    async def document_question(document_id:Annotated[str,Path(pattern=r"^[0-9a-f]{16}$")],payload:QuestionRequest,request:Request,
                           backend:Literal["sqlite","hbase"]=HttpQuery(...),
                           snapshot_id:str=HttpQuery(...,pattern=r"^[0-9a-f]{64}$")):
        require_context(backend,snapshot_id)
        result=await answer_request(request,[document_id],payload)
        return QuestionResponse(snapshot_id=app.state.snapshot_id,backend=app.state.backend,
                                document_id=document_id,**result)

    @app.post("/api/v2/selection/questions",response_model=SelectionAnswer)
    async def selection_question(payload:SelectionQuestion,request:Request,
                                 backend:Literal["sqlite","hbase"]=HttpQuery(...),
                                 snapshot_id:str=HttpQuery(...,pattern=r"^[0-9a-f]{64}$")):
        require_context(backend,snapshot_id)
        result=await answer_request(request,payload.document_ids,payload)
        return SelectionAnswer(snapshot_id=app.state.snapshot_id,backend=app.state.backend,
                               selected_ids=payload.document_ids,**result)

    @app.post("/api/v2/selection/summary",response_model=SelectionResponse)
    def selected_summary(payload:SelectionRequest,request:Request,
                         backend:Literal["sqlite","hbase"]=HttpQuery(...),
                         snapshot_id:str=HttpQuery(...,pattern=r"^[0-9a-f]{64}$")):
        require_context(backend,snapshot_id)
        try:result=summarize_selected(knowledge,payload.document_ids)
        except ValueError as exc:
            if "missing" in str(exc):raise HTTPException(404,"Selected document not found")
            raise HTTPException(422,"Invalid selection")
        except Exception as exc:return backend_failure(request,exc)
        return SelectionResponse(snapshot_id=app.state.snapshot_id,backend=app.state.backend,
            selected_ids=result["selected_ids"],items=result["items"],mode=result["mode"])

    @app.get("/api/v2/feed",response_model=FeedResponse)
    def feed(request:Request,backend:Literal["sqlite","hbase"]=HttpQuery(...),
             snapshot_id:str=HttpQuery(...,pattern=r"^[0-9a-f]{64}$"),
             as_of:date=HttpQuery(...),kind:Literal["deadline","undated_deadline","form"]="deadline",
             q:Annotated[str,HttpQuery(max_length=300)]="",
             source_id:Annotated[str|None,HttpQuery(max_length=128)]=None,
             department_type:Annotated[str|None,HttpQuery(max_length=64)]=None,
             format:Annotated[str|None,HttpQuery(max_length=16)]=None,
             year:Annotated[int|None,HttpQuery(ge=1900,le=2100)]=None,
             attachments_only:bool=False,
             offset:Annotated[int,HttpQuery(ge=0)]=0,limit:Annotated[int,HttpQuery(ge=1,le=100)]=20):
        require_context(backend,snapshot_id)
        _validate_query(q)
        try:
            document_ids = _matching_document_ids(engine,q,source_id,as_of,
                department_type=department_type,format=format,year=year,attachments_only=attachments_only)
            result=knowledge.feed(as_of,kind,source_id,offset,limit,include_internal=False,
                                  document_ids=document_ids)
            for item in result["items"]:
                row=knowledge.rows[item["document_id"]]
                item.update(format=row["format"],published_date=row["published"])
        except Exception as exc:return backend_failure(request,exc)
        return FeedResponse(snapshot_id=app.state.snapshot_id,backend=app.state.backend,
            total=result["total"],items=result["items"],next_offset=result["next_offset"])

    return app
