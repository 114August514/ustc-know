"""Explicit snapshot operations; no implicit active-index selection."""
import argparse
import json
from dataclasses import asdict
from datetime import date
from pathlib import Path

from ustc_know.corpus.snapshot import build_snapshot, verify_snapshot


from ustc_know.retrieval.contract import Query
from ustc_know.retrieval.sqlite import build_index, SQLiteRetrieval


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ustc-know")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("snapshot-build")
    build.add_argument("--input", type=Path, required=True)
    build.add_argument("--root", type=Path, required=True)
    build.add_argument("--kind", choices=["smoke", "full"], required=True)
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
    args = parser.parse_args(argv)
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
