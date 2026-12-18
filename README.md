# 科大知道 · USTC Know V2

科大的校园知识搜索工具。V2 使用 `main` 作为唯一开发主线。从 [课程演示](web/README.md) 开始，可搜索通知、阅读文件、对照所选资料并逐条核对问答出处。

V1 源码保留在 [`v1-final`](https://github.com/114August514/ustc-know/tree/v1-final)（`0096e5e`）。`rewrite/v2` 保留迁移历史。旧索引、运行环境与数据请分开保管。切换代码不会自动迁移它们。参见 [主线决策与恢复方法](docs/adr/020-v2-main.md) 和 [课程验收与交付边界](docs/COURSE_DELIVERY.md)。

**Current scope.** The React client uses the FastAPI contract for search, deadline and form browsing, the document reader, source-linked answers and selected-document summaries. The [course demo](web/README.md) runs on loopback with a fixed fictional snapshot. The operator API still requires a reviewed snapshot-bound receipt. Public serving and multi-host validation remain out of scope for the demo.

## Run the course demo

Use Python 3.12, uv, Node.js 24 or newer and Bun 1.4.5. A fresh checkout needs one web build. No model key or campus corpus is needed.

```sh
uv sync --locked --extra api
(cd web && bun install --frozen-lockfile --ignore-scripts && bun run build)
PYTHONPATH=src uv run --offline --no-sync python scripts/serve_demo.py
```

Open [the local app](http://127.0.0.1:8000/). It does not read your corpus, require a database server, use model credits or need a running cluster. See [setup and optional AI](web/README.md) for the separate, explicitly authorized demonstration mode.

**Accepted roadmap:** [V2 优化共识蓝图](docs/V2_BLUEPRINT.md) · [architecture decisions](docs/adr/README.md). Historical measurements remain valid for their original configurations.

**Paused research — offline local model pilot.** [Phase 2 acceptance and limits](docs/phase2/README.md) · [synthetic experiment](docs/V2_LOCAL_PILOT.md) · [review evidence](docs/phase2/engineering.md). No real-material pilot, human calibration, production model integration or launch approval.

## Local validation (Python 3.12)

```bash
uv sync --locked --extra api --extra parsing --extra eval --extra llm
uv run --offline --no-sync python -m unittest discover -s tests -q
(cd web && bun run check)
# With the local demo running on the default port and Chromium installed
(cd web && bun run browser:check)
```

Use the fixed demo above for presentation. For local reference retrieval, use only data you are authorized to process. The CLI accepts an explicitly supplied source path. Keep private material and its derived artifacts out of Git. See the [publication policy](docs/V2_PUBLICATION.md).

See [architecture](docs/V2_ARCHITECTURE.md) and [issue acceptance matrix](docs/V2_ACCEPTANCE.md).

## Local reference retrieval (Phase 02)

```bash
# Run separately with an authorized, operator-supplied JSONL file.
PYTHONPATH=src uv run --offline --no-sync python -m ustc_know.cli snapshot-build \
  --input "${APPROVED_INPUT:?set APPROVED_INPUT}" --root data/snapshots --kind full
# SNAPSHOT is the path printed by snapshot-build.
PYTHONPATH=src uv run --offline --no-sync python -m ustc_know.cli index-build "$SNAPSHOT" --root data/indexes
# INDEX is the path printed by index-build; ID is the snapshot directory name.
PYTHONPATH=src uv run --offline --no-sync python -m ustc_know.cli search --index "$INDEX" --snapshot "$ID" '转专业' --limit 10
```

The reference engine is local-only; no public serving or restricted data release is enabled.
See [retrieval semantics](docs/V2_RETRIEVAL.md).

See [pipeline contracts and validation](docs/V2_PIPELINE.md) for Phase 03.

See [HBase physical layout and performance measurements](docs/V2_HBASE_PERFORMANCE.md) for the optimized Phase 03 design.

See [single-host pipeline integration](docs/V2_PIPELINE_INTEGRATION.md) for actual end-to-end smoke/full acceptance and concurrency measurements.

See [knowledge and document service contracts](docs/V2_KNOWLEDGE.md) for Phase 04, including bounded document parsing, evidence, local files and acceptance.

See [FastAPI and Pydantic contract](docs/V2_API.md) for the loopback-only operator API and OpenAPI schema.

## V2 engineering references

- [V2 API contract](docs/V2_API.md) — snapshot-bound FastAPI/Pydantic API and serving gate.
- [V2 IR evaluation](docs/V2_IR_EVALUATION.md) — TREC/ir_measures, Silver/Gold separation, and SQLite/HBase baseline results.
- [AI Judgment Pipeline v1](docs/AI_JUDGMENT_PIPELINE.md) — offline permission gate, append-only judgment events, evidence replay, and trust boundaries.
