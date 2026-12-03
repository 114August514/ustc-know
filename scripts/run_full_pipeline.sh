#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"
source "${ROOT_DIR}/config/versions.env"

INPUT_JSONL="${ROOT_DIR}/data/corpus/full_20261124.jsonl"
RUN_ID="full_20261124"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --input)
      INPUT_JSONL="$(realpath "$2")"
      shift 2
      ;;
    --run-id)
      RUN_ID="$2"
      shift 2
      ;;
    *)
      echo "Unknown arg: $1" >&2
      exit 1
      ;;
  esac
done

if [[ ! -f "${INPUT_JSONL}" ]]; then
  echo "[ERR] Input JSONL not found: ${INPUT_JSONL}" >&2
  exit 1
fi

RUNTIME_DIR="${ROOT_DIR}/.runtime"
HADOOP_HOME="${RUNTIME_DIR}/${HADOOP_DIR}"
HBASE_HOME="${RUNTIME_DIR}/${HBASE_DIR}"
SPARK_HOME="${RUNTIME_DIR}/${SPARK_DIR}"
HIVE_HOME="${RUNTIME_DIR}/${HIVE_DIR}"

export JAVA_HOME="${JAVA_HOME_17}"
export HADOOP_HOME
export HIVE_CONF_DIR="${HIVE_HOME}/conf"

mkdir -p "${ROOT_DIR}/report/artifacts" "${ROOT_DIR}/report/figures"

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

echo "=== [1/8] Starting Big Data Core Stack & Kafka ==="
"${ROOT_DIR}/scripts/stack.sh" start core
"${ROOT_DIR}/scripts/stack.sh" start kafka

for i in $(seq 1 30); do
  if curl -sf "http://127.0.0.1:${HBASE_REST_PORT}/version/cluster" >/dev/null; then
    break
  fi
  if [[ "${i}" == "30" ]]; then
    echo "[ERR] Timed out waiting for HBase REST /version/cluster" >&2
    exit 1
  fi
  sleep 1
done

echo "=== [2/8] Initializing 4-Region Pre-Split HBase Tables (RESET_HBASE=${RESET_HBASE:-0}) ==="
RESET_HBASE="${RESET_HBASE:-0}" "${HBASE_HOME}/bin/hbase" shell "${ROOT_DIR}/scripts/init_hbase_presplit.hbase"

echo "=== [3/8] Kafka produce -> consume to HDFS ==="
TOPIC_NAME="ustc.docs.${RUN_ID}"
HDFS_RAW="/ustc/raw/${RUN_ID}/docs.jsonl"
"${RUNTIME_DIR}/${KAFKA_DIR}/bin/kafka-topics.sh" \
  --bootstrap-server "127.0.0.1:${KAFKA_BROKER_PORT}" \
  --create --if-not-exists \
  --topic "${TOPIC_NAME}" \
  --partitions 3 \
  --replication-factor 1 >/dev/null

uv run --no-sync python -m ustc_search.kafka_ingest produce \
  --input "${INPUT_JSONL}" \
  --bootstrap "127.0.0.1:${KAFKA_BROKER_PORT}" \
  --topic "${TOPIC_NAME}"

uv run --no-sync python -m ustc_search.kafka_ingest consume-to-hdfs \
  --bootstrap "127.0.0.1:${KAFKA_BROKER_PORT}" \
  --topic "${TOPIC_NAME}" \
  --hdfs-bin "${HADOOP_HOME}/bin/hdfs" \
  --hdfs-target "${HDFS_RAW}"

"${HADOOP_HOME}/bin/hdfs" dfs -ls -h "${HDFS_RAW}"

echo "=== [4/8] Hadoop Streaming MapReduce Full Stats ==="
HDFS_MR_OUT="/ustc/mr_stats/${RUN_ID}"
"${HADOOP_HOME}/bin/hdfs" dfs -rm -r -f "${HDFS_MR_OUT}" >/dev/null 2>&1 || true
STREAMING_JAR="$(ls "${HADOOP_HOME}"/share/hadoop/tools/lib/hadoop-streaming-*.jar | head -n 1)"
"${HADOOP_HOME}/bin/hadoop" jar "${STREAMING_JAR}" \
  -D mapreduce.framework.name=local \
  -files "${ROOT_DIR}/src/ustc_search/mr_stats_mapper.py,${ROOT_DIR}/src/ustc_search/mr_stats_reducer.py" \
  -mapper "python3 mr_stats_mapper.py" \
  -reducer "python3 mr_stats_reducer.py" \
  -input "${HDFS_RAW}" \
  -output "${HDFS_MR_OUT}"

"${HADOOP_HOME}/bin/hdfs" dfs -cat "${HDFS_MR_OUT}/part-*" | tee "${ROOT_DIR}/report/artifacts/mr_stats_full.txt"

# Free Kafka heap before Spark & Hive
"${ROOT_DIR}/scripts/stack.sh" stop kafka

echo "=== [5/8] PySpark Parquet Export & HBase BM25 Indexing ==="
"${SPARK_HOME}/bin/spark-submit" \
  --master "local[2]" \
  --driver-memory 1536m \
  "${ROOT_DIR}/src/ustc_search/spark_indexer.py" \
  --input "hdfs://127.0.0.1:${HDFS_NN_RPC_PORT}${HDFS_RAW}" \
  --parquet-out "hdfs://127.0.0.1:${HDFS_NN_RPC_PORT}/ustc/warehouse/ustc_docs" \
  --hbase-rest "http://127.0.0.1:${HBASE_REST_PORT}" \
  --run-id "${RUN_ID}"

echo "--- Verifying HBase Tables, Corpus Stats & 4-Region Layout ---"
printf "count 'ustc_docs'\nget 'ustc_meta', 'corpus_stats'\nscan 'hbase:meta', {FILTER => \"PrefixFilter('ustc_docs,')\", COLUMNS => ['info:regioninfo']}\nexit\n" \
  | "${HBASE_HOME}/bin/hbase" shell -n \
  | tee "${ROOT_DIR}/report/artifacts/hbase_verify_full.txt"

echo "=== [6/8] Hive 4.2.0 Data Warehouse Analytics ==="
export JAVA_HOME="${JAVA_HOME_21}"
if [[ ! -d "${ROOT_DIR}/data/runtime/hive/metastore_db" ]]; then
  "${HIVE_HOME}/bin/schematool" -dbType derby -initSchema
fi
"${HIVE_HOME}/bin/beeline" -u "jdbc:hive2://" -e "$(cat "${ROOT_DIR}/hive/analytics.hql")" \
  | tee "${ROOT_DIR}/report/artifacts/hive_analytics_full.txt"
export JAVA_HOME="${JAVA_HOME_17}"

echo "=== [7/8] Search API Evaluation (18 Queries) ==="
uv run --no-sync uvicorn ustc_search.api:app --host 127.0.0.1 --port "${SEARCH_API_PORT}" > "${ROOT_DIR}/data/logs/search_api.log" 2>&1 &
API_PID=$!

for i in $(seq 1 25); do
  if curl -sf "http://127.0.0.1:${SEARCH_API_PORT}/api/health" >/dev/null; then
    break
  fi
  if [[ "${i}" == "25" ]]; then
    echo "[ERR] Search API failed to start" >&2
    exit 1
  fi
  sleep 0.5
done

uv run --no-sync python -m ustc_search.eval_search \
  --api "http://127.0.0.1:${SEARCH_API_PORT}" \
  --out "${ROOT_DIR}/report/artifacts/search_eval.md"

echo "=== [8/8] Offline SQLite FTS5 Export & Visualization Charts ==="
uv run --no-sync python -m ustc_search.export_sqlite \
  --input "${INPUT_JSONL}" \
  --sqlite-out "${ROOT_DIR}/data/exports/ustc_curated_index.sqlite" \
  --summary-out "${ROOT_DIR}/data/exports/catalog_summary.json" \
  --full-sqlite-out "${ROOT_DIR}/data/exports/ustc_full_index.sqlite"
uv run --no-sync python -m ustc_search.make_charts --input "${INPUT_JSONL}" --figures-dir "${ROOT_DIR}/report/figures"

echo "[SUCCESS] Full pipeline (${RUN_ID}) completed!"
