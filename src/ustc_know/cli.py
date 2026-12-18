"""Explicit snapshot operations; no implicit active-index selection."""
import argparse
import json
from dataclasses import asdict
from datetime import date
from pathlib import Path

from ustc_know.corpus.snapshot import build_snapshot, read_manifest, verify_snapshot
from ustc_know.corpus.publication import build_publication_candidate


from ustc_know.retrieval.contract import Query
from ustc_know.retrieval.sqlite import build_index, SQLiteRetrieval, verify_index, verify_index_identity
from ustc_know.knowledge.index import build_knowledge, Knowledge
from ustc_know.knowledge.answer import analyze, ask, summarize_selected
from ustc_know.knowledge.files import build_inventory, load_inventory, Files
from ustc_know.knowledge.evidence import clean_view
from ustc_know.knowledge.parsing import parse_file


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ustc-know")
    sub = parser.add_subparsers(dest="command", required=True)
    api = sub.add_parser("api-serve", help="Start the loopback-only FastAPI operator API")
    api.add_argument("--snapshot",type=Path,required=True)
    api.add_argument("--knowledge",type=Path,required=True)
    api.add_argument("--publication-receipt",type=Path,required=True)
    api.add_argument("--backend",choices=["sqlite","hbase"],required=True)
    api.add_argument("--index",type=Path)
    api.add_argument("--endpoint")
    api.add_argument("--table")
    api.add_argument("--host",choices=["127.0.0.1","::1"],default="127.0.0.1")
    api.add_argument("--port",type=int,default=8000)
    api.add_argument("--verify-deep",action="store_true",help="Rescan the full snapshot and SQLite index before startup")
    build = sub.add_parser("snapshot-build")
    build.add_argument("--input", type=Path, required=True)
    build.add_argument("--root", type=Path, required=True)
    build.add_argument("--kind", choices=["smoke", "full"], required=True)
    pub = sub.add_parser("publication-candidate-build", help="Build local-only explicitly approved projection; never activates a release")
    pub.add_argument("--snapshot",type=Path,required=True)
    pub.add_argument("--approvals",type=Path,required=True)
    pub.add_argument("--root",type=Path,required=True)
    verify = sub.add_parser("snapshot-verify")
    verify.add_argument("path", type=Path)
    index = sub.add_parser("index-build")
    index.add_argument("snapshot", type=Path)
    index.add_argument("--root", type=Path, required=True)
    search = sub.add_parser("search")
    search.add_argument("--index", type=Path, required=True)
    search.add_argument("--snapshot", required=True)
    search.add_argument("query", nargs="?", default="")
    search.add_argument("--source")
    search.add_argument("--department")
    search.add_argument("--format")
    search.add_argument("--year", type=int)
    search.add_argument("--attachments-only", action="store_true")
    search.add_argument("--sort", choices=["relevance","newest"], default="relevance")
    search.add_argument("--offset", type=int, default=0)
    search.add_argument("--limit", type=int, default=20)
    search.add_argument("--as-of", type=date.fromisoformat)
    know = sub.add_parser("knowledge-build")
    know.add_argument("snapshot", type=Path)
    know.add_argument("--root", type=Path, required=True)
    inv = sub.add_parser("file-inventory-build")
    inv.add_argument("snapshot", type=Path)
    inv.add_argument("--files-root", type=Path, required=True)
    inv.add_argument("--root", type=Path, required=True)
    def knowledge_command(name):
        command=sub.add_parser(name)
        command.add_argument("--snapshot",type=Path,required=True)
        command.add_argument("--index",type=Path,required=True)
        command.add_argument("--knowledge",type=Path,required=True)
        command.add_argument("--verify-deep",action="store_true",help="Rescan full corpus and index; default checks identity of previously verified immutable local artifacts")
        return command
    feed=knowledge_command("knowledge-feed")
    feed.add_argument("--as-of",type=date.fromisoformat,required=True)
    feed.add_argument("--kind",choices=["deadline","undated_deadline","form"],default="deadline")
    feed.add_argument("--source")
    feed.add_argument("--limit",type=int,default=20)
    feed.add_argument("--offset",type=int,default=0)
    feed.add_argument("--include-internal",action="store_true")
    for name in ("document-analyze","document-ask","document-text","attachments","file-locate","file-preview"):
        command=knowledge_command(name)
        command.add_argument("document_id")
        if name=="document-ask":command.add_argument("question")
        if name=="attachments":
            command.add_argument("--offset",type=int,default=0)
            command.add_argument("--limit",type=int,default=20)
        if name in {"file-locate","file-preview"}:
            command.add_argument("--files-root",type=Path,required=True)
            command.add_argument("--inventory",type=Path,required=True)
        if name=="file-preview":
            command.add_argument("--cache",type=Path,required=True)
            command.add_argument("--timeout",type=int,default=45)
    select=knowledge_command("selected-summary")
    select.add_argument("ids",nargs="+")
    parse=sub.add_parser("parse-local")
    parse.add_argument("path",type=Path)
    parse.add_argument("--format",required=True)
    parse.add_argument("--trusted-local",action="store_true")
    args = parser.parse_args(argv)
    if args.command == "api-serve":
        if not 1 <= args.port <= 65535:
            parser.error("--port must be between 1 and 65535")
        manifest = verify_snapshot(args.snapshot) if args.verify_deep else read_manifest(args.snapshot)
        if args.backend == "sqlite":
            if args.index is None or args.endpoint is not None or args.table is not None:
                parser.error("SQLite requires --index and does not accept --endpoint/--table")
            if args.verify_deep:
                verify_index(args.index,manifest)
            else:
                verify_index_identity(args.index,manifest)
            engine = SQLiteRetrieval(args.index,manifest["snapshot_id"])
        else:
            if args.endpoint is None or args.table is None or args.index is not None:
                parser.error("HBase requires --endpoint and --table and does not accept --index")
            from ustc_know.pipeline.hbase import RestStore
            from ustc_know.retrieval.hbase import HBaseRetrieval
            store = RestStore(args.endpoint,args.table)
            try:
                engine = HBaseRetrieval(store,manifest["snapshot_id"])
            except Exception:
                store.close()
                raise
        knowledge = Knowledge(args.knowledge,manifest,engine)
        receipt = json.loads(args.publication_receipt.read_bytes())
        from ustc_know.api.app import create_app
        import uvicorn
        application = create_app(engine,knowledge,receipt)
        if args.backend == "hbase":
            application.add_event_handler("shutdown",store.close)
        uvicorn.run(application,host=args.host,port=args.port,log_level="info",access_log=False)
        return 0
    if args.command == "publication-candidate-build":
        print(json.dumps(build_publication_candidate(args.snapshot,args.approvals,args.root),ensure_ascii=False,indent=2))
        return 0
    if args.command == "knowledge-build":
        print(build_knowledge(args.snapshot,args.root))
        return 0
    if args.command == "file-inventory-build":
        print(build_inventory(args.snapshot,args.files_root,args.root))
        return 0
    if args.command == "parse-local":
        result=parse_file(args.path,args.format,trusted_local=args.trusted_local)
        print(json.dumps(asdict(result),ensure_ascii=False,indent=2))
        return 0 if result.status!="failed" else 1
    if args.command in {"knowledge-feed","document-analyze","document-ask","document-text","attachments","selected-summary","file-locate","file-preview"}:
        manifest = verify_snapshot(args.snapshot) if args.verify_deep else read_manifest(args.snapshot)
        if args.verify_deep:
            verify_index(args.index,manifest)
        else:
            verify_index_identity(args.index,manifest)
        service=Knowledge(args.knowledge,manifest,SQLiteRetrieval(args.index,manifest["snapshot_id"]))
        if args.command=="knowledge-feed":result=service.feed(args.as_of,args.kind,args.source,args.offset,args.limit,args.include_internal)
        elif args.command=="document-analyze":result=analyze(service,args.document_id)
        elif args.command=="document-ask":result=ask(service,args.document_id,args.question)
        elif args.command=="attachments":result=service.attachments(args.document_id,args.offset,args.limit)
        elif args.command=="selected-summary":result=summarize_selected(service,args.ids)
        elif args.command in {"file-locate","file-preview"}:
            files=Files(service,args.files_root,load_inventory(args.inventory,manifest))
            if args.command=="file-locate":
                path=files.locate(args.document_id)
                result={"context":service.context.__dict__,"path":str(path) if path else None}
            else:
                path=files.preview(args.document_id,args.cache,timeout=args.timeout)
                result={"context":service.context.__dict__,"path":str(path) if path else None,
                        "status":"available" if path else "preview_unavailable"}
        else:
            pair=service.document(args.document_id)
            result=None if pair is None else {"context":service.context.__dict__,"paragraphs":clean_view(pair[0])}
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 0 if result is not None else 1
    if args.command == "index-build":
        print(build_index(args.snapshot, args.root))
        return 0
    if args.command == "search":
        engine = SQLiteRetrieval(args.index, args.snapshot)
        result = engine.search(Query(text=args.query, source_id=args.source,
            department_type=args.department, format=args.format, year=args.year,
            attachments_only=args.attachments_only, sort=args.sort, offset=args.offset,
            limit=args.limit, as_of=args.as_of))
        print(json.dumps(asdict(result), ensure_ascii=False, indent=2))
        return 0
    if args.command == "snapshot-build":
        path = build_snapshot(args.input, args.root, args.kind)
    else:
        path = args.path
    manifest = verify_snapshot(path)
    print(json.dumps({"path": str(path), **manifest}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
