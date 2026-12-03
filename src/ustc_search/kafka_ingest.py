"""Kafka producer and HDFS sink consumer for USTC crawled JSONL records."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import uuid
from pathlib import Path

from confluent_kafka import Consumer, KafkaError, Producer


def produce_jsonl(input_path: Path, bootstrap: str, topic: str) -> int:
    producer = Producer({"bootstrap.servers": bootstrap})
    sent = 0
    with input_path.open("r", encoding="utf-8") as fin:
        for line in fin:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            key = str(rec.get("site_id", "unknown")).encode("utf-8")
            producer.produce(topic, key=key, value=line.encode("utf-8"))
            sent += 1
            if sent % 100 == 0:
                producer.poll(0)
    producer.flush(15.0)
    print(f"[KAFKA-PRODUCE] Sent {sent} records from {input_path} -> topic={topic}")
    return sent


def consume_to_hdfs(
    bootstrap: str,
    topic: str,
    hdfs_bin: Path,
    hdfs_target: str,
    group_id: str | None = None,
    idle_timeout_sec: float = 4.0,
) -> int:
    gid = group_id or f"ustc-hdfs-sink-{uuid.uuid4().hex[:8]}"
    consumer = Consumer(
        {
            "bootstrap.servers": bootstrap,
            "group.id": gid,
            "auto.offset.reset": "earliest",
            "enable.auto.commit": False,
        }
    )
    consumer.subscribe([topic])

    records_by_url: dict[str, str] = {}
    empty_polls = 0
    max_empty_polls = max(2, int(idle_timeout_sec))

    try:
        while True:
            msg = consumer.poll(1.0)
            if msg is None:
                empty_polls += 1
                if records_by_url and empty_polls >= max_empty_polls:
                    break
                if empty_polls >= max_empty_polls * 2:
                    break
                continue
            if msg.error():
                if msg.error().code() == KafkaError._PARTITION_EOF:
                    empty_polls += 1
                    if records_by_url and empty_polls >= max_empty_polls:
                        break
                    continue
                raise RuntimeError(f"Kafka consume error: {msg.error()}")

            empty_polls = 0
            raw = msg.value().decode("utf-8")
            obj = json.loads(raw)
            key = obj.get("canonical_url") or obj.get("doc_id") or str(len(records_by_url))
            records_by_url[key] = raw
    finally:
        consumer.close()

    if not records_by_url:
        raise RuntimeError(f"No messages consumed from Kafka topic {topic}")

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".jsonl", delete=False) as tmp:
        tmp_path = Path(tmp.name)
        for line in records_by_url.values():
            tmp.write(line + "\n")

    try:
        parent_dir = hdfs_target.rsplit("/", 1)[0]
        subprocess.run([str(hdfs_bin), "dfs", "-mkdir", "-p", parent_dir], check=True)
        subprocess.run([str(hdfs_bin), "dfs", "-put", "-f", str(tmp_path), hdfs_target], check=True)
    finally:
        tmp_path.unlink(missing_ok=True)

    print(f"[KAFKA-CONSUME] Wrote {len(records_by_url)} unique records -> {hdfs_target}")
    return len(records_by_url)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Kafka producer and HDFS sink for USTC corpus.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_prod = sub.add_parser("produce", help="Produce local JSONL into Kafka.")
    p_prod.add_argument("--input", type=Path, required=True)
    p_prod.add_argument("--bootstrap", default="127.0.0.1:9092")
    p_prod.add_argument("--topic", default="ustc.docs.raw")

    p_cons = sub.add_parser("consume-to-hdfs", help="Consume Kafka topic to HDFS JSONL.")
    p_cons.add_argument("--bootstrap", default="127.0.0.1:9092")
    p_cons.add_argument("--topic", default="ustc.docs.raw")
    p_cons.add_argument("--hdfs-bin", type=Path, required=True)
    p_cons.add_argument("--hdfs-target", required=True)
    p_cons.add_argument("--group-id", default="")
    p_cons.add_argument("--idle-timeout", type=float, default=4.0)

    args = parser.parse_args(argv)
    if args.cmd == "produce":
        produce_jsonl(args.input, args.bootstrap, args.topic)
    else:
        consume_to_hdfs(
            args.bootstrap,
            args.topic,
            args.hdfs_bin,
            args.hdfs_target,
            group_id=args.group_id or None,
            idle_timeout_sec=args.idle_timeout,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
