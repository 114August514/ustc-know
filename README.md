# 科大知道 · USTC Know V2

Clean-slate rewrite on `rewrite/v2`. V1 remains at `main` (baseline 0096e5e). No backward-compatible API, index or runtime layer. Course delivery #7 remains independent until V2 passes all gates.

**Current scope:** immutable corpus snapshots, SQLite reference retrieval and isolated pipeline contracts. Single-host real Kafka/HDFS/Spark/MR/Hive/HBase pipeline and snapshot-bound knowledge/document services verified; multi-host cluster testing and React UI are not yet complete. A FastAPI/Pydantic v2 adapter is implemented behind an explicit snapshot-bound release-receipt gate; public serving is not enabled.

**Accepted roadmap:** [V2 优化共识蓝图](docs/V2_BLUEPRINT.md) · [17 architecture decisions](docs/adr/README.md). Historical measurements remain valid for their original configurations.

**Offline local model pilot:** [Phase 2 acceptance and limits](docs/phase2/README.md) · [synthetic experiment](docs/V2_LOCAL_PILOT.md) · [review evidence](docs/phase2/engineering.md). No real-material pilot, human calibration, production model integration or launch approval.

## Local validation (Python 3.12)

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
PYTHONPATH=src python -m ustc_know.cli snapshot-build \
  --input /home/august/Projects/ustc-know/data/corpus/full_20261207.jsonl \
  --root data/snapshots --kind full
```

Use the printed path with `snapshot-verify`. Snapshots are local-only pending privacy review; do not upload or serve them. `data/` is ignored. Smoke/full outputs are isolated. V1 source and runtime remain untouched.

See [architecture](docs/V2_ARCHITECTURE.md) and [issue acceptance matrix](docs/V2_ACCEPTANCE.md).

## Local reference retrieval (Phase 02)

```bash
# SNAPSHOT is the path printed by snapshot-build.
PYTHONPATH=src python -m ustc_know.cli index-build "$SNAPSHOT" --root data/indexes
# INDEX is the path printed by index-build; ID is the snapshot directory name.
PYTHONPATH=src python -m ustc_know.cli search --index "$INDEX" --snapshot "$ID" '转专业' --limit 10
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
