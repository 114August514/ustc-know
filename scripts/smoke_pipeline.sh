#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"
source "${ROOT_DIR}/config/versions.env"

RUNTIME_DIR="${ROOT_DIR}/.runtime"
HADOOP_HOME="${RUNTIME_DIR}/${HADOOP_DIR}"
HBASE_HOME="${RUNTIME_DIR}/${HBASE_DIR}"
SPARK_HOME="${RUNTIME_DIR}/${SPARK_DIR}"
HIVE_HOME="${RUNTIME_DIR}/${HIVE_DIR}"

export JAVA_HOME="${JAVA_HOME_17}"
export HADOOP_HOME
export HIVE_CONF_DIR="${HIVE_HOME}/conf"

API_PID=""
cleanup() {
  if [[ -n "${API_PID}" ]] && kill -0 "${API_PID}" >/dev/null 2>&1; then
    kill "${API_PID}" >/dev/null 2>&1 || true
  fi
  if [[ "${KEEP_STACK_UP:-0}" != "1" ]]; then
    "${ROOT_DIR}/scripts/stack.sh" stop all >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

echo "=== [1/8] Running unit tests ==="
uv run --no-sync pytest -v

echo "=== [2/8] Ensuring core stack (ZK + HDFS + HBase) & Kafka are running ==="
"${ROOT_DIR}/scripts/stack.sh" start core
"${ROOT_DIR}/scripts/stack.sh" start kafka

echo "--- Waiting for HBase REST /version/cluster HTTP 200 ---"
for i in $(seq 1 30); do
  if curl -sf "http://127.0.0.1:${HBASE_REST_PORT}/version/cluster" >/dev/null; then
    echo "[READY] HBase REST /version/cluster"
    break
  fi
  if [[ "${i}" == "30" ]]; then
    echo "[ERR] Timed out waiting for HBase REST /version/cluster" >&2
    exit 1
  fi
  sleep 1
done

echo "=== [3/8] Initializing HBase tables ==="
"${HBASE_HOME}/bin/hbase" shell "${ROOT_DIR}/scripts/init_hbase.hbase"

echo "=== [4/8] Crawling 4 representative USTC sites ==="
SMOKE_JSONL="${ROOT_DIR}/data/corpus/smoke.jsonl"
uv run --no-sync python -m ustc_search.crawler \
  --sites teach,cs,saids,stuhome \
  --max-pages 8 \
  --max-files 6 \
  --out "${SMOKE_JSONL}"

echo "=== [5/8] Kafka produce -> consume to HDFS ==="
uv run --no-sync python -m ustc_search.kafka_ingest produce \
  --input "${SMOKE_JSONL}" \
  --bootstrap "127.0.0.1:${KAFKA_BROKER_PORT}" \
  --topic ustc.docs.raw

uv run --no-sync python -m ustc_search.kafka_ingest consume-to-hdfs \
  --bootstrap "127.0.0.1:${KAFKA_BROKER_PORT}" \
  --topic ustc.docs.raw \
  --hdfs-bin "${HADOOP_HOME}/bin/hdfs" \
  --hdfs-target "/ustc/raw/smoke/docs.jsonl"

"${HADOOP_HOME}/bin/hdfs" dfs -ls -h /ustc/raw/smoke/docs.jsonl

echo "=== [6/8] Running Hadoop Streaming MapReduce stats ==="
"${HADOOP_HOME}/bin/hdfs" dfs -rm -r -f /ustc/mr_stats/smoke >/dev/null 2>&1 || true
STREAMING_JAR="$(ls "${HADOOP_HOME}"/share/hadoop/tools/lib/hadoop-streaming-*.jar | head -n 1)"
"${HADOOP_HOME}/bin/hadoop" jar "${STREAMING_JAR}" \
  -D mapreduce.framework.name=local \
  -files "${ROOT_DIR}/src/ustc_search/mr_stats_mapper.py,${ROOT_DIR}/src/ustc_search/mr_stats_reducer.py" \
  -mapper "python3 mr_stats_mapper.py" \
  -reducer "python3 mr_stats_reducer.py" \
  -input /ustc/raw/smoke/docs.jsonl \
  -output /ustc/mr_stats/smoke

echo "--- MapReduce Output ---"
"${HADOOP_HOME}/bin/hdfs" dfs -cat /ustc/mr_stats/smoke/part-*

# Free Kafka heap before Spark & Hive analytics
"${ROOT_DIR}/scripts/stack.sh" stop kafka

echo "=== [7/8] Running PySpark Parquet export + HBase BM25 indexer ==="
"${SPARK_HOME}/bin/spark-submit" \
  --master "local[2]" \
  --driver-memory 768m \
  "${ROOT_DIR}/src/ustc_search/spark_indexer.py" \
  --input "hdfs://127.0.0.1:${HDFS_NN_RPC_PORT}/ustc/raw/smoke/docs.jsonl" \
  --parquet-out "hdfs://127.0.0.1:${HDFS_NN_RPC_PORT}/ustc/warehouse/ustc_docs" \
  --hbase-rest "http://127.0.0.1:${HBASE_REST_PORT}" \
  --run-id smoke

echo "--- Verify HBase counts ---"
printf "count 'ustc_docs'\nget 'ustc_meta', 'corpus_stats'\nexit\n" | "${HBASE_HOME}/bin/hbase" shell -n

echo "=== [8/8] Running Hive analytics SQL, Search API check & offline SQLite export ==="
export JAVA_HOME="${JAVA_HOME_21}"
if [[ ! -d "${ROOT_DIR}/data/runtime/hive/metastore_db" ]]; then
  "${HIVE_HOME}/bin/schematool" -dbType derby -initSchema
fi
"${HIVE_HOME}/bin/beeline" -u "jdbc:hive2://" -e "$(cat "${ROOT_DIR}/hive/analytics.hql")"
export JAVA_HOME="${JAVA_HOME_17}"

uv run --no-sync uvicorn ustc_search.api:app --host 127.0.0.1 --port "${SEARCH_API_PORT}" > "${ROOT_DIR}/data/logs/search_api.log" 2>&1 &
API_PID=$!

for _ in $(seq 1 20); do
  if curl -sf "http://127.0.0.1:${SEARCH_API_PORT}/api/health" >/dev/null; then
    break
  fi
  sleep 0.5
done

echo "--- Search API /api/health & /api/stats ---"
curl -sf "http://127.0.0.1:${SEARCH_API_PORT}/api/health" && echo ""
curl -sf "http://127.0.0.1:${SEARCH_API_PORT}/api/stats" && echo ""
for q in "教学" "下载" "通知"; do
  echo "--- Query: ${q} ---"
  uv run --no-sync python -c "import httpx; r=httpx.get('http://127.0.0.1:${SEARCH_API_PORT}/api/search', params={'q':'${q}','limit':3}); d=r.json(); print('terms:', d['terms'], 'total:', d['total_candidates']); [print(' ', h['score'], h['doc_type'], h['site_id'], h['title'][:50]) for h in d['hits']]"
done

uv run --no-sync python -m ustc_search.export_sqlite --input "${SMOKE_JSONL}"
uv run --no-sync python -c "from pathlib import Path; from ustc_search.export_sqlite import search_sqlite_fts; print('Curated SQLite hits for 通知:', len(search_sqlite_fts(Path('data/exports/ustc_curated_index.sqlite'), '通知')))"

echo "[SUCCESS] End-to-end smoke pipeline passed!"
