#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "${ROOT_DIR}/config/versions.env"

RUNTIME_DIR="${ROOT_DIR}/.runtime"
DOWNLOAD_DIR="${RUNTIME_DIR}/downloads"
DATA_RUNTIME="${ROOT_DIR}/data/runtime"
DATA_LOGS="${ROOT_DIR}/data/logs"
DATA_PIDS="${ROOT_DIR}/data/pids"

mkdir -p "${DOWNLOAD_DIR}" "${DATA_LOGS}"/{zookeeper,hadoop,hbase,kafka,hive} \
  "${DATA_PIDS}"/{zookeeper,hadoop,hbase,kafka,hive} \
  "${DATA_RUNTIME}"/{zookeeper,hadoop/tmp,hadoop/namenode,hadoop/datanode,hbase/tmp,kafka,hive/scratch,hive/resources}

download_and_extract() {
  local name="$1"
  local url="$2"
  local tar_name="$3"
  local target_dir="$4"

  local tar_path="${DOWNLOAD_DIR}/${tar_name}"
  local extract_path="${RUNTIME_DIR}/${target_dir}"

  if [[ -d "${extract_path}" ]]; then
    echo "[OK] ${name} already extracted at ${extract_path}"
    return 0
  fi

  echo "[DL] ${name}: ${url}"
  curl -fL --retry 3 --continue-at - -o "${tar_path}.part" "${url}"
  mv "${tar_path}.part" "${tar_path}"

  echo "[EXTRACT] ${tar_name} -> ${RUNTIME_DIR}"
  tar -xzf "${tar_path}" -C "${RUNTIME_DIR}"
  if [[ ! -d "${extract_path}" ]]; then
    echo "[ERR] Expected directory not found after extract: ${extract_path}" >&2
    exit 1
  fi
}

download_and_extract "ZooKeeper ${ZOOKEEPER_VERSION}" "${ZOOKEEPER_URL}" "${ZOOKEEPER_TAR}" "${ZOOKEEPER_DIR}"
download_and_extract "Hadoop ${HADOOP_VERSION}" "${HADOOP_URL}" "${HADOOP_TAR}" "${HADOOP_DIR}"
download_and_extract "HBase ${HBASE_VERSION}" "${HBASE_URL}" "${HBASE_TAR}" "${HBASE_DIR}"
download_and_extract "Spark ${SPARK_VERSION}" "${SPARK_URL}" "${SPARK_TAR}" "${SPARK_DIR}"
download_and_extract "Kafka ${KAFKA_VERSION}" "${KAFKA_URL}" "${KAFKA_TAR}" "${KAFKA_DIR}"
download_and_extract "Hive ${HIVE_VERSION}" "${HIVE_URL}" "${HIVE_TAR}" "${HIVE_DIR}"

ZK_HOME="${RUNTIME_DIR}/${ZOOKEEPER_DIR}"
HADOOP_HOME="${RUNTIME_DIR}/${HADOOP_DIR}"
HBASE_HOME="${RUNTIME_DIR}/${HBASE_DIR}"
SPARK_HOME="${RUNTIME_DIR}/${SPARK_DIR}"
KAFKA_HOME="${RUNTIME_DIR}/${KAFKA_DIR}"
HIVE_HOME="${RUNTIME_DIR}/${HIVE_DIR}"

echo "[CONF] Writing ZooKeeper config..."
cat > "${ZK_HOME}/conf/zoo.cfg" <<EOF
tickTime=2000
initLimit=10
syncLimit=5
dataDir=${DATA_RUNTIME}/zookeeper
clientPort=${ZK_PORT}
clientPortAddress=127.0.0.1
maxClientCnxns=60
admin.enableServer=false
4lw.commands.whitelist=stat,ruok,conf,isro
EOF

cat > "${ZK_HOME}/conf/java.env" <<EOF
export JAVA_HOME="${JAVA_HOME_17}"
export JVMFLAGS="-Xms64m -Xmx192m"
export ZOO_LOG_DIR="${DATA_LOGS}/zookeeper"
EOF

echo "[CONF] Writing Hadoop config..."
cat > "${HADOOP_HOME}/etc/hadoop/hadoop-env.sh" <<EOF
export JAVA_HOME="\${JAVA_HOME:-${JAVA_HOME_17}}"
export HADOOP_HEAPSIZE_MAX=384m
export HADOOP_NAMENODE_OPTS="-Xms128m -Xmx384m"
export HADOOP_DATANODE_OPTS="-Xms128m -Xmx384m"
export HADOOP_LOG_DIR="${DATA_LOGS}/hadoop"
export HADOOP_PID_DIR="${DATA_PIDS}/hadoop"
EOF

cat > "${HADOOP_HOME}/etc/hadoop/core-site.xml" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<configuration>
  <property>
    <name>fs.defaultFS</name>
    <value>hdfs://127.0.0.1:${HDFS_NN_RPC_PORT}</value>
  </property>
  <property>
    <name>hadoop.tmp.dir</name>
    <value>${DATA_RUNTIME}/hadoop/tmp</value>
  </property>
</configuration>
EOF

cat > "${HADOOP_HOME}/etc/hadoop/hdfs-site.xml" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<configuration>
  <property>
    <name>dfs.replication</name>
    <value>1</value>
  </property>
  <property>
    <name>dfs.namenode.name.dir</name>
    <value>file://${DATA_RUNTIME}/hadoop/namenode</value>
  </property>
  <property>
    <name>dfs.datanode.data.dir</name>
    <value>file://${DATA_RUNTIME}/hadoop/datanode</value>
  </property>
  <property>
    <name>dfs.namenode.http-address</name>
    <value>127.0.0.1:${HDFS_NN_HTTP_PORT}</value>
  </property>
  <property>
    <name>dfs.datanode.address</name>
    <value>127.0.0.1:9866</value>
  </property>
  <property>
    <name>dfs.datanode.http.address</name>
    <value>127.0.0.1:9864</value>
  </property>
  <property>
    <name>dfs.datanode.ipc.address</name>
    <value>127.0.0.1:9867</value>
  </property>
  <property>
    <name>dfs.permissions.enabled</name>
    <value>false</value>
  </property>
</configuration>
EOF

cat > "${HADOOP_HOME}/etc/hadoop/mapred-site.xml" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<configuration>
  <property>
    <name>mapreduce.framework.name</name>
    <value>local</value>
  </property>
</configuration>
EOF

echo "[CONF] Writing HBase config..."
JDK17_OPENS="--add-opens=java.base/java.lang=ALL-UNNAMED --add-opens=java.base/java.lang.reflect=ALL-UNNAMED --add-opens=java.base/java.io=ALL-UNNAMED --add-opens=java.base/java.nio=ALL-UNNAMED --add-opens=java.base/java.util=ALL-UNNAMED --add-opens=java.base/java.util.concurrent=ALL-UNNAMED --add-opens=java.base/sun.nio.ch=ALL-UNNAMED"
cat > "${HBASE_HOME}/conf/hbase-env.sh" <<EOF
export JAVA_HOME="${JAVA_HOME_17}"
export HBASE_MANAGES_ZK=false
export HBASE_DISABLE_HADOOP_CLASSPATH_LOOKUP=true
export HBASE_HEAPSIZE=384M
export HBASE_OPTS="\${HBASE_OPTS:-} ${JDK17_OPENS}"
export HBASE_MASTER_OPTS="-Xms128m -Xmx384m ${JDK17_OPENS}"
export HBASE_REGIONSERVER_OPTS="-Xms128m -Xmx512m ${JDK17_OPENS}"
export HBASE_REST_OPTS="-Xms64m -Xmx256m ${JDK17_OPENS}"
export HBASE_LOG_DIR="${DATA_LOGS}/hbase"
export HBASE_PID_DIR="${DATA_PIDS}/hbase"
EOF

cat > "${HBASE_HOME}/conf/hbase-site.xml" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<configuration>
  <property>
    <name>hbase.cluster.distributed</name>
    <value>true</value>
  </property>
  <property>
    <name>hbase.rootdir</name>
    <value>hdfs://127.0.0.1:${HDFS_NN_RPC_PORT}/hbase</value>
  </property>
  <property>
    <name>hbase.zookeeper.quorum</name>
    <value>127.0.0.1</value>
  </property>
  <property>
    <name>hbase.zookeeper.property.clientPort</name>
    <value>${ZK_PORT}</value>
  </property>
  <property>
    <name>hbase.master.hostname</name>
    <value>127.0.0.1</value>
  </property>
  <property>
    <name>hbase.master.port</name>
    <value>${HBASE_MASTER_PORT}</value>
  </property>
  <property>
    <name>hbase.master.info.bindAddress</name>
    <value>127.0.0.1</value>
  </property>
  <property>
    <name>hbase.master.info.port</name>
    <value>${HBASE_MASTER_INFO_PORT}</value>
  </property>
  <property>
    <name>hbase.regionserver.hostname</name>
    <value>127.0.0.1</value>
  </property>
  <property>
    <name>hbase.regionserver.port</name>
    <value>${HBASE_RS_PORT}</value>
  </property>
  <property>
    <name>hbase.regionserver.info.bindAddress</name>
    <value>127.0.0.1</value>
  </property>
  <property>
    <name>hbase.regionserver.info.port</name>
    <value>${HBASE_RS_INFO_PORT}</value>
  </property>
  <property>
    <name>hbase.unsafe.stream.capability.enforce</name>
    <value>false</value>
  </property>
  <property>
    <name>hbase.rest.port</name>
    <value>${HBASE_REST_PORT}</value>
  </property>
  <property>
    <name>hbase.rest.info.port</name>
    <value>${HBASE_REST_INFO_PORT}</value>
  </property>
  <property>
    <name>hbase.tmp.dir</name>
    <value>${DATA_RUNTIME}/hbase/tmp</value>
  </property>
</configuration>
EOF

echo "127.0.0.1" > "${HBASE_HOME}/conf/regionservers"

echo "[CONF] Writing Kafka KRaft config..."
cat > "${KAFKA_HOME}/config/kraft-local.properties" <<EOF
process.roles=broker,controller
node.id=1
controller.quorum.voters=1@127.0.0.1:${KAFKA_CONTROLLER_PORT}
listeners=PLAINTEXT://127.0.0.1:${KAFKA_BROKER_PORT},CONTROLLER://127.0.0.1:${KAFKA_CONTROLLER_PORT}
inter.broker.listener.name=PLAINTEXT
advertised.listeners=PLAINTEXT://127.0.0.1:${KAFKA_BROKER_PORT}
controller.listener.names=CONTROLLER
listener.security.protocol.map=CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT
num.network.threads=2
num.io.threads=4
log.dirs=${DATA_RUNTIME}/kafka
num.partitions=3
offsets.topic.replication.factor=1
transaction.state.log.replication.factor=1
transaction.state.log.min.isr=1
auto.create.topics.enable=true
EOF

echo "[CONF] Writing Spark config..."
cat > "${SPARK_HOME}/conf/spark-env.sh" <<EOF
export JAVA_HOME="${JAVA_HOME_17}"
export HADOOP_CONF_DIR="${HADOOP_HOME}/etc/hadoop"
export SPARK_LOCAL_IP="127.0.0.1"
export PYSPARK_PYTHON="${ROOT_DIR}/.venv/bin/python"
export PYSPARK_DRIVER_PYTHON="${ROOT_DIR}/.venv/bin/python"
EOF
chmod +x "${SPARK_HOME}/conf/spark-env.sh"

cat > "${SPARK_HOME}/conf/spark-defaults.conf" <<EOF
spark.master local[2]
spark.driver.host 127.0.0.1
spark.driver.bindAddress 127.0.0.1
spark.task.maxDirectResultSize 67108864
spark.hadoop.fs.defaultFS hdfs://127.0.0.1:${HDFS_NN_RPC_PORT}
spark.sql.parquet.compression.codec snappy
spark.driver.extraJavaOptions --add-opens=java.base/java.lang=ALL-UNNAMED --add-opens=java.base/java.lang.invoke=ALL-UNNAMED --add-opens=java.base/java.lang.reflect=ALL-UNNAMED --add-opens=java.base/java.io=ALL-UNNAMED --add-opens=java.base/java.net=ALL-UNNAMED --add-opens=java.base/java.nio=ALL-UNNAMED --add-opens=java.base/java.util=ALL-UNNAMED --add-opens=java.base/java.util.concurrent=ALL-UNNAMED --add-opens=java.base/java.util.concurrent.atomic=ALL-UNNAMED --add-opens=java.base/sun.nio.ch=ALL-UNNAMED --add-opens=java.base/sun.nio.cs=ALL-UNNAMED --add-opens=java.base/sun.security.action=ALL-UNNAMED --add-opens=java.base/sun.util.calendar=ALL-UNNAMED
EOF

echo "[CONF] Writing Hive config..."
cat > "${HIVE_HOME}/conf/hive-env.sh" <<EOF
export JAVA_HOME="${JAVA_HOME_21}"
export HADOOP_HOME="${HADOOP_HOME}"
export HADOOP_HEAPSIZE=384
export HIVE_CONF_DIR="${HIVE_HOME}/conf"
EOF

cat > "${HIVE_HOME}/conf/hive-site.xml" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<configuration>
  <property>
    <name>javax.jdo.option.ConnectionURL</name>
    <value>jdbc:derby:;databaseName=${DATA_RUNTIME}/hive/metastore_db;create=true</value>
  </property>
  <property>
    <name>javax.jdo.option.ConnectionDriverName</name>
    <value>org.apache.derby.iapi.jdbc.AutoloadedDriver</value>
  </property>
  <property>
    <name>hive.metastore.warehouse.dir</name>
    <value>hdfs://127.0.0.1:${HDFS_NN_RPC_PORT}/user/hive/warehouse</value>
  </property>
  <property>
    <name>hive.exec.local.scratchdir</name>
    <value>${DATA_RUNTIME}/hive/scratch</value>
  </property>
  <property>
    <name>hive.downloaded.resources.dir</name>
    <value>${DATA_RUNTIME}/hive/resources</value>
  </property>
  <property>
    <name>hive.server2.thrift.port</name>
    <value>${HIVE_PORT}</value>
  </property>
  <property>
    <name>hive.server2.webui.port</name>
    <value>${HIVE_UI_PORT}</value>
  </property>
  <property>
    <name>hive.metastore.schema.verification</name>
    <value>false</value>
  </property>
  <property>
    <name>datanucleus.schema.autoCreateAll</name>
    <value>true</value>
  </property>
  <property>
    <name>hive.execution.engine</name>
    <value>mr</value>
  </property>
  <property>
    <name>hive.exec.mode.local.auto</name>
    <value>true</value>
  </property>
  <property>
    <name>hive.fetch.task.conversion</name>
    <value>more</value>
  </property>
</configuration>
EOF

echo "[DONE] Runtime bootstrap and config generation complete."
