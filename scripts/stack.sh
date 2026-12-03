#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "${ROOT_DIR}/config/versions.env"

RUNTIME_DIR="${ROOT_DIR}/.runtime"
DATA_RUNTIME="${ROOT_DIR}/data/runtime"
DATA_LOGS="${ROOT_DIR}/data/logs"
DATA_PIDS="${ROOT_DIR}/data/pids"

ZK_HOME="${RUNTIME_DIR}/${ZOOKEEPER_DIR}"
HADOOP_HOME="${RUNTIME_DIR}/${HADOOP_DIR}"
HBASE_HOME="${RUNTIME_DIR}/${HBASE_DIR}"
KAFKA_HOME="${RUNTIME_DIR}/${KAFKA_DIR}"

export JAVA_HOME="${JAVA_HOME_17}"

wait_port() {
  local host="$1"
  local port="$2"
  local name="$3"
  local timeout_sec="${4:-45}"
  local elapsed=0
  while (( elapsed < timeout_sec )); do
    if python3 -c "import socket; s=socket.create_connection(('${host}', ${port}), 1); s.close()" >/dev/null 2>&1; then
      echo "[READY] ${name} (${host}:${port})"
      return 0
    fi
    sleep 1
    elapsed=$((elapsed + 1))
  done
  echo "[ERR] Timed out waiting for ${name} on ${host}:${port}" >&2
  return 1
}

port_open() {
  local port="$1"
  python3 -c "import socket; s=socket.create_connection(('127.0.0.1', ${port}), 0.5); s.close()" >/dev/null 2>&1
}

start_core() {
  echo "=== Starting ZooKeeper ==="
  export ZOO_LOG_DIR="${DATA_LOGS}/zookeeper"
  "${ZK_HOME}/bin/zkServer.sh" start || true
  wait_port 127.0.0.1 "${ZK_PORT}" "ZooKeeper" 30

  echo "=== Starting HDFS ==="
  if [[ ! -d "${DATA_RUNTIME}/hadoop/namenode/current" ]]; then
    echo "[INIT] Formatting HDFS NameNode..."
    "${HADOOP_HOME}/bin/hdfs" namenode -format -force -nonInteractive
  fi
  if ! port_open "${HDFS_NN_RPC_PORT}"; then
    "${HADOOP_HOME}/bin/hdfs" --daemon start namenode
  fi
  if ! port_open 9866; then
    "${HADOOP_HOME}/bin/hdfs" --daemon start datanode
  fi
  wait_port 127.0.0.1 "${HDFS_NN_RPC_PORT}" "HDFS NameNode" 45
  "${HADOOP_HOME}/bin/hdfs" dfsadmin -safemode wait >/dev/null 2>&1 || true

  echo "[INIT] Ensuring HDFS base directories..."
  "${HADOOP_HOME}/bin/hdfs" dfs -mkdir -p /hbase /ustc/raw /ustc/warehouse /user/hive/warehouse

  echo "=== Starting HBase (Master + RegionServer + REST) ==="
  if ! port_open "${HBASE_MASTER_INFO_PORT}"; then
    "${HBASE_HOME}/bin/hbase-daemon.sh" start master
  fi
  if ! port_open "${HBASE_RS_INFO_PORT}"; then
    "${HBASE_HOME}/bin/hbase-daemon.sh" start regionserver
  fi
  if ! port_open "${HBASE_REST_PORT}"; then
    "${HBASE_HOME}/bin/hbase-daemon.sh" start rest -p "${HBASE_REST_PORT}" --infoport "${HBASE_REST_INFO_PORT}"
  fi
  wait_port 127.0.0.1 "${HBASE_MASTER_INFO_PORT}" "HBase Master UI" 60
  wait_port 127.0.0.1 "${HBASE_RS_INFO_PORT}" "HBase RegionServer UI" 60
  wait_port 127.0.0.1 "${HBASE_REST_PORT}" "HBase REST Gateway" 45
}

stop_core() {
  echo "=== Stopping HBase ==="
  "${HBASE_HOME}/bin/hbase-daemon.sh" stop rest >/dev/null 2>&1 || true
  "${HBASE_HOME}/bin/hbase-daemon.sh" stop regionserver >/dev/null 2>&1 || true
  "${HBASE_HOME}/bin/hbase-daemon.sh" stop master >/dev/null 2>&1 || true

  echo "=== Stopping HDFS ==="
  "${HADOOP_HOME}/bin/hdfs" --daemon stop datanode >/dev/null 2>&1 || true
  "${HADOOP_HOME}/bin/hdfs" --daemon stop namenode >/dev/null 2>&1 || true

  echo "=== Stopping ZooKeeper ==="
  export ZOO_LOG_DIR="${DATA_LOGS}/zookeeper"
  "${ZK_HOME}/bin/zkServer.sh" stop >/dev/null 2>&1 || true
}

start_kafka() {
  echo "=== Starting Kafka (KRaft) ==="
  local conf="${KAFKA_HOME}/config/kraft-local.properties"
  local pid_file="${DATA_PIDS}/kafka/kafka.pid"
  export LOG_DIR="${DATA_LOGS}/kafka"
  export KAFKA_HEAP_OPTS="-Xmx384m -Xms128m"

  if [[ ! -f "${DATA_RUNTIME}/kafka/meta.properties" ]]; then
    local uuid
    uuid="$("${KAFKA_HOME}/bin/kafka-storage.sh" random-uuid)"
    echo "[INIT] Formatting Kafka KRaft storage (UUID=${uuid})..."
    "${KAFKA_HOME}/bin/kafka-storage.sh" format -t "${uuid}" -c "${conf}"
  fi

  if ! port_open "${KAFKA_BROKER_PORT}"; then
    nohup "${KAFKA_HOME}/bin/kafka-server-start.sh" "${conf}" > "${DATA_LOGS}/kafka/kafka-stdout.log" 2>&1 &
    echo $! > "${pid_file}"
  fi
  wait_port 127.0.0.1 "${KAFKA_BROKER_PORT}" "Kafka Broker" 45

  "${KAFKA_HOME}/bin/kafka-topics.sh" \
    --bootstrap-server "127.0.0.1:${KAFKA_BROKER_PORT}" \
    --create --if-not-exists \
    --topic ustc.docs.raw \
    --partitions 3 \
    --replication-factor 1 >/dev/null
  echo "[READY] Kafka topic ustc.docs.raw"
}

stop_kafka() {
  echo "=== Stopping Kafka ==="
  local pid_file="${DATA_PIDS}/kafka/kafka.pid"
  "${KAFKA_HOME}/bin/kafka-server-stop.sh" >/dev/null 2>&1 || true
  if [[ -f "${pid_file}" ]]; then
    local pid
    pid="$(cat "${pid_file}" 2>/dev/null || true)"
    if [[ -n "${pid}" ]] && kill -0 "${pid}" >/dev/null 2>&1; then
      sleep 2
      kill -TERM "${pid}" >/dev/null 2>&1 || true
    fi
    rm -f "${pid_file}"
  fi
}

status_all() {
  local items=(
    "ZooKeeper:${ZK_PORT}"
    "HDFS NameNode RPC:${HDFS_NN_RPC_PORT}"
    "HDFS NameNode UI:${HDFS_NN_HTTP_PORT}"
    "HDFS DataNode:${9866:-9866}"
    "HBase Master UI:${HBASE_MASTER_INFO_PORT}"
    "HBase RegionServer UI:${HBASE_RS_INFO_PORT}"
    "HBase REST:${HBASE_REST_PORT}"
    "Kafka Broker:${KAFKA_BROKER_PORT}"
    "Search API:${SEARCH_API_PORT}"
  )
  for entry in "${items[@]}"; do
    local name="${entry%%:*}"
    local port="${entry##*:}"
    if port_open "${port}"; then
      printf "  [UP]   %-24s :%s\n" "${name}" "${port}"
    else
      printf "  [DOWN] %-24s :%s\n" "${name}" "${port}"
    fi
  done
  echo "--- Memory ---"
  free -h
}

cmd="${1:-status}"
target="${2:-all}"

case "${cmd}" in
  start)
    case "${target}" in
      core) start_core ;;
      kafka) start_kafka ;;
      all) start_core; start_kafka ;;
      *) echo "Usage: $0 start {core|kafka|all}" >&2; exit 1 ;;
    esac
    ;;
  stop)
    case "${target}" in
      core) stop_core ;;
      kafka) stop_kafka ;;
      all) stop_kafka; stop_core ;;
      *) echo "Usage: $0 stop {core|kafka|all}" >&2; exit 1 ;;
    esac
    ;;
  status)
    status_all
    ;;
  *)
    echo "Usage: $0 {start|stop|status} [core|kafka|all]" >&2
    exit 1
    ;;
esac
