"""Run the fixed 星桥大学 practice corpus on loopback. No release receipt is used."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import uvicorn
from fastapi import HTTPException, Query, Response
from fastapi.staticfiles import StaticFiles

from ustc_know.api.app import _application
from ustc_know.corpus.publication import AUTH_REQUIRED
from ustc_know.corpus.snapshot import build_snapshot, encoded, verify_snapshot
from ustc_know.knowledge.index import Knowledge, build_knowledge
from ustc_know.retrieval.sqlite import SQLiteRetrieval, build_index

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "demo" / "campus.json"
FIXTURE_SHA256 = "505764174dcb42fb61d52669c2289362e882db9b4ba5316265f9d8c229756dfa"
DIST = ROOT / "web" / "dist"
DEMO_DATE = date(2026, 12, 18)
FORM = "teaching/transfer-form.docx"
DOWNLOAD = "/api/v2/demo/transfer-form.csv"


class _WebFiles(StaticFiles):
    async def get_response(self, path, scope):
        # Reserve API paths even if the build includes a matching file or 404.html.
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404)
        return await super().get_response(path, scope)


def _url(path: str) -> str:
    site, slug = path.split("/", 1)
    return f"https://{site}.example.invalid/{slug}"


def _document_id(path: str) -> str:
    # The existing snapshot contract derives stable document IDs from URLs.
    return hashlib.sha1(_url(path).encode()).hexdigest()[:16]


def _record(document, sources):
    path = document["path"]
    site = path.split("/", 1)[0]
    name, department = sources[site]
    status = document.get("status", "complete")
    body = "\n".join(document["paragraphs"])
    if site == "xgyth" and (status != "metadata_only" or body):
        raise ValueError("the restricted demo entry must contain metadata only")
    return dict(
        doc_id=_document_id(path), canonical_url=_url(path),
        parent_page_url=_url(document["parent"]) if document.get("parent") else None,
        site_id=site, site_name=name, dept_type=department,
        title=document["title"], doc_type=Path(path).suffix[1:] or "html",
        published_at=document["date"], collected_at=f"{DEMO_DATE}T12:00:00+08:00",
        content_text=body, parse_status=status, file_size=0,
        access_note=AUTH_REQUIRED if status == "metadata_only" else None,
    )


def _install_form_export(app):
    """Export only the fixed blank template from its verified text, never a file path."""
    form_id = _document_id(FORM)
    record, row = app.state.knowledge.document(form_id)
    if not row["is_form"] or record["canonical_url"] != _url(FORM):
        raise ValueError("synthetic form mismatch")
    output = io.StringIO(newline="")
    csv.writer(output).writerows(line.split("\t") for line in record["body"].splitlines())
    data = output.getvalue().encode("utf-8-sig")
    app.state.demo_downloads[form_id] = {
        "demo_download_url": f"{DOWNLOAD}?backend=sqlite&snapshot_id={app.state.snapshot_id}"
    }

    @app.get(DOWNLOAD, include_in_schema=False)
    def download(backend: Literal["sqlite", "hbase"],
                 snapshot_id: str = Query(..., pattern=r"^[0-9a-f]{64}$")):
        if backend != "sqlite" or snapshot_id != app.state.snapshot_id:
            raise HTTPException(409)
        return Response(data, media_type="text/csv", headers={
            "Content-Disposition": 'attachment; filename="transfer-form.csv"',
            "X-Content-Type-Options": "nosniff",
        })


@contextmanager
def demo_app(*, qoder=False):
    if FIXTURE.resolve() != FIXTURE or not FIXTURE.is_file():
        raise ValueError("missing built-in synthetic fixture")
    raw_fixture = FIXTURE.read_bytes()
    if hashlib.sha256(raw_fixture).hexdigest() != FIXTURE_SHA256:
        raise ValueError("unexpected synthetic fixture fingerprint")
    fixture = json.loads(raw_fixture)
    sources = fixture["sources"]
    with TemporaryDirectory(prefix="ustc-know-demo-") as temp:
        root = Path(temp)
        raw = root / "synthetic.jsonl"
        raw.write_bytes(b"".join(encoded(_record(doc, sources)) for doc in fixture["documents"]))
        snapshot = build_snapshot(raw, root / "snapshots", "smoke")
        manifest = verify_snapshot(snapshot)
        engine = SQLiteRetrieval(build_index(snapshot, root / "indexes"), snapshot.name)
        knowledge = Knowledge(build_knowledge(snapshot, root / "knowledge"), manifest, engine)
        app = _application(engine, knowledge, None, demo_date=DEMO_DATE)
        if qoder and os.environ.get("QODER_API_KEY"):
            from ustc_know.knowledge.demo_qa import DemoReader
            records = (json.loads(line) for line in (snapshot / "documents.jsonl").read_bytes().splitlines())
            app.state.demo_provider = DemoReader({
                doc["document_id"]: hashlib.sha256(encoded(doc)).hexdigest()
                for doc in records if doc["parse_status"] == "complete" and not doc["access_note"]
            })
        app.state.demo_sources = {
            key: {"source_name": name, "department_type": department}
            for key, (name, department) in sources.items()
        }
        _install_form_export(app)
        if (DIST / "index.html").is_file():
            app.mount("/", _WebFiles(directory=DIST, html=True), name="web")
        yield app


def main(argv=None):
    parser = argparse.ArgumentParser(description="仅本机运行星桥大学虚构案例，不读取已发布语料。")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--qoder", action="store_true", help="仅对主动确认的虚构演示问题启用 DeepSeek-Flash")
    parser.add_argument("--openapi", type=Path, metavar="PATH", help="导出共享接口契约后退出")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    with demo_app(qoder=args.qoder and not args.openapi) as app:
        if args.openapi:
            args.openapi.write_bytes(encoded(app.openapi()))
            return
        print(f"星桥大学虚构演示 · {DEMO_DATE} · http://127.0.0.1:{args.port}/", flush=True)
        if not (DIST / "index.html").is_file():
            print("未找到 web/dist，当前仅启动接口。可单独启动前端开发服务器。", flush=True)
        uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False, proxy_headers=False)


if __name__ == "__main__":
    main()
