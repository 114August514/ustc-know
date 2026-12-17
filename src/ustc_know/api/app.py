"""FastAPI v2 surface. It accepts only a verified, explicitly approved projection."""
from __future__ import annotations

import logging
import uuid
import ipaddress
from datetime import date
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Path, Query as HttpQuery, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.exceptions import HTTPException as StarletteHTTPException

from ustc_know.knowledge.answer import analyze, ask, summarize_selected
from ustc_know.knowledge.index import Knowledge
from ustc_know.corpus.publication import verify_publication_receipt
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

class QuestionResponse(StrictModel):
    snapshot_id:str
    backend:str
    document_id:str
    status:Literal["evidence_found","insufficient_evidence"]
    mode:str
    evidence:list[EvidenceOut]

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

class FeedResponse(StrictModel):
    snapshot_id:str
    backend:str
    total:int
    items:list[dict]
    next_offset:int|None

class HealthResponse(StrictModel):
    status:Literal["ok"]
    snapshot_id:str
    backend:str

def _error(status:int,code:str,message:str,request_id:str):
    return JSONResponse(status_code=status,content={
        "error":{"code":code,"message":message},"request_id":request_id
    })

def create_app(engine,knowledge:Knowledge,publication_receipt:dict)->FastAPI:
    """Create an app only for a reviewed, snapshot-bound publication receipt.

    Receipt digest is an integrity check, not a digital signature. The operator
    and deployment boundary remain responsible for approval-file custody.
    """
    if not isinstance(knowledge,Knowledge) or knowledge.engine is not engine:
        raise ValueError("knowledge and retrieval engine must share one runtime")
    if engine.context.snapshot_id!=knowledge.context.snapshot_id or engine.context.backend not in {"sqlite","hbase"}:
        raise ValueError("runtime context mismatch")
    verify_publication_receipt(publication_receipt,knowledge.manifest)
    app=FastAPI(title="USTC Know API",version="2.0.0",docs_url="/docs",
                redoc_url="/redoc",openapi_url="/openapi.json")
    app.state.engine=engine
    app.state.knowledge=knowledge
    app.state.snapshot_id=engine.context.snapshot_id
    app.state.backend=engine.context.backend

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
        else:
            response=await call_next(request)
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
        log.exception("V2 API backend operation failed",exc_info=exc)
        return _error(503,"backend_unavailable","The selected retrieval backend is unavailable.",request.state.request_id)

    def require_context(backend, snapshot_id):
        if backend != app.state.backend or snapshot_id != app.state.snapshot_id:
            raise HTTPException(409,"Requested backend/snapshot context mismatch")

    @app.get("/healthz",response_model=HealthResponse)
    def health():
        return HealthResponse(status="ok",snapshot_id=app.state.snapshot_id,backend=app.state.backend)

    @app.get("/api/v2/sources",response_model=SourcesResponse)
    def sources(request:Request,backend:Literal["sqlite","hbase"],snapshot_id:Annotated[str,HttpQuery(pattern=r"^[0-9a-f]{64}$")]):
        require_context(backend,snapshot_id)
        try:items=engine.sources()
        except Exception as exc:return backend_failure(request,exc)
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
        try:
            query=RetrievalQuery(text=q,source_id=source_id,department_type=department_type,
                format=format,year=year,as_of=as_of,attachments_only=attachments_only,sort=sort,
                offset=offset,limit=limit)
        except ValueError:
            raise HTTPException(422,"Invalid search query")
        try:result=engine.search(query)
        except Exception as exc:return backend_failure(request,exc)
        return SearchResponse(snapshot_id=result.context.snapshot_id,backend=result.context.backend,
            total=result.total,items=[HitOut.model_validate(hit) for hit in result.hits],
            next_offset=result.next_offset)

    @app.get("/api/v2/documents/{document_id}",response_model=DocumentResponse)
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
            parse_status=rec["parse_status"],access_note=rec["access_note"])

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

    @app.post("/api/v2/documents/{document_id}/questions",response_model=QuestionResponse)
    def document_question(document_id:Annotated[str,Path(pattern=r"^[0-9a-f]{16}$")],payload:QuestionRequest,request:Request,
                           backend:Literal["sqlite","hbase"]=HttpQuery(...),
                           snapshot_id:str=HttpQuery(...,pattern=r"^[0-9a-f]{64}$")):
        require_context(backend,snapshot_id)
        try:result=ask(knowledge,document_id,payload.question)
        except ValueError:raise HTTPException(422,"Invalid question")
        except Exception as exc:return backend_failure(request,exc)
        if result is None:raise HTTPException(404,"Document not found")
        return QuestionResponse(snapshot_id=app.state.snapshot_id,backend=app.state.backend,
            document_id=result["document_id"],status=result["status"],mode=result["mode"],
            evidence=result["evidence"])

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
             source_id:Annotated[str|None,HttpQuery(max_length=128)]=None,
             offset:Annotated[int,HttpQuery(ge=0)]=0,limit:Annotated[int,HttpQuery(ge=1,le=100)]=20):
        require_context(backend,snapshot_id)
        try:result=knowledge.feed(as_of,kind,source_id,offset,limit,include_internal=False)
        except Exception as exc:return backend_failure(request,exc)
        return FeedResponse(snapshot_id=app.state.snapshot_id,backend=app.state.backend,
            total=result["total"],items=result["items"],next_offset=result["next_offset"])

    return app
