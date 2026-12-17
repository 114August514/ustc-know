# 科大知道 · USTC Know V2

Clean-slate rewrite on `rewrite/v2`. V1 remains at `main` (baseline 0096e5e). No backward-compatible API, index or runtime layer. Course delivery #7 remains independent until V2 passes all gates.

**Current scope:** immutable local corpus snapshot foundation only. Search, cluster pipeline, API and UI are not yet implemented in V2.

## Local validation (Python 3.12)

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
PYTHONPATH=src python -m ustc_know.cli snapshot-build \
  --input /home/august/Projects/ustc-know/data/corpus/full_20261207.jsonl \
  --root data/snapshots --kind full
```

Use the printed path with `snapshot-verify`. Snapshots are local-only pending privacy review; do not upload or serve them. `data/` is ignored. Smoke/full outputs are isolated. V1 source and runtime remain untouched.

See [architecture](docs/V2_ARCHITECTURE.md) and [issue acceptance matrix](docs/V2_ACCEPTANCE.md).
