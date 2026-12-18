"""Display the pinned local course data on this machine only."""
from __future__ import annotations

import argparse
from contextlib import closing
from pathlib import Path

import uvicorn
from fastapi import HTTPException
from fastapi.staticfiles import StaticFiles

from ustc_know.api.app import _application
from ustc_know.api.local import PrivateCampus

ROOT = Path(__file__).resolve().parents[1]


class _CampusWeb(StaticFiles):
    async def get_response(self, path, scope):
        if path not in {".", "index.html", "ustc-emblem.png"} and not path.startswith("assets/"):
            raise HTTPException(404)
        return await super().get_response(path, scope)


def main(argv=None):
    parser = argparse.ArgumentParser(description="本机私有阅览，仅加载固定课程快照，不使用外部模型。")
    parser.add_argument("--private", required=True, action="store_true", help="仅限本人在本机操作")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    if not 1024 <= args.port <= 65535:
        parser.error("请选择 1024 到 65535 之间的本机端口")
    dist = ROOT / "web" / "dist"
    if not (dist / "index.html").is_file():
        parser.error("先运行 (cd web && bun run build)")
    try:
        runtime = PrivateCampus(ROOT / "data", args.port)
    except (OSError, ValueError, KeyError):
        parser.error("找不到匹配的本机课程快照、索引或知识文件，请核对版本。")
    with closing(runtime):
        app = _application(runtime.engine, runtime.knowledge, None, private=runtime)
        app.mount("/", _CampusWeb(directory=dist, html=True))
        print(f"本机私有阅览 · {len(runtime.sources)} 个来源 · {runtime.stats['readable']} 份正文 "
              f"· http://127.0.0.1:{args.port}/", flush=True)
        uvicorn.run(app, host="127.0.0.1", port=args.port, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
