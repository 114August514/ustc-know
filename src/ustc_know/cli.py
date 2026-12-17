"""Explicit snapshot operations; no implicit active-index selection."""
import argparse
import json
from pathlib import Path

from ustc_know.corpus.snapshot import build_snapshot, verify_snapshot


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ustc-know")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("snapshot-build")
    build.add_argument("--input", type=Path, required=True)
    build.add_argument("--root", type=Path, required=True)
    build.add_argument("--kind", choices=["smoke", "full"], required=True)
    verify = sub.add_parser("snapshot-verify")
    verify.add_argument("path", type=Path)
    args = parser.parse_args(argv)
    if args.command == "snapshot-build":
        path = build_snapshot(args.input, args.root, args.kind)
    else:
        path = args.path
    manifest = verify_snapshot(path)
    print(json.dumps({"path": str(path), **manifest}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
