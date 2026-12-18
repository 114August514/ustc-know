"""One immutable input, one fresh run, one exact delivery receipt."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from ustc_know.corpus.snapshot import verify_snapshot


@dataclass(frozen=True)
class Run:
    snapshot_id: str
    kind: str
    attempt: str

    def __post_init__(self):
        if not re.fullmatch(r"[0-9a-f]{64}", self.snapshot_id) or self.kind not in {"full", "smoke"} or not re.fullmatch(r"[0-9a-f]{32}", self.attempt):
            raise ValueError("invalid run identity")

    @classmethod
    def new(cls, manifest):
        return cls(manifest["snapshot_id"], manifest["kind"], uuid.uuid4().hex)

    @property
    def topic(self):
        return f"ustc.v2.{self.kind}.{self.attempt}"

    @property
    def hdfs(self):
        return f"/ustc-v2/{self.kind}/{self.snapshot_id}/{self.attempt}"

    @property
    def table(self):
        return f"ustc_v2_{self.kind}_{self.attempt}"


@dataclass(frozen=True)
class Receipt:
    count: int
    sha256: str


def check_payload(payload: bytes, manifest: dict) -> Receipt:
    lines = payload.split(b"\n")
    if lines[-1] != b"":
        raise ValueError("missing final newline")
    count = len(lines)-1
    sha = hashlib.sha256(payload).hexdigest()
    if count != manifest["document_count"] or sha != manifest["corpus_sha256"]:
        raise ValueError("batch content/count mismatch")
    return Receipt(count, sha)


def send(producer, topic: str, payload: bytes, timeout: float = 120) -> int:
    """A fresh single partition preserves canonical line order; ack every offset."""
    acked = set()
    errors = []
    deadline = time.monotonic() + timeout
    lines = payload.splitlines(keepends=True)

    def callback(index):
        def delivered(error, msg):
            if error is not None or msg is None or msg.partition() != 0 or msg.offset() != index or index in acked:
                errors.append(index)
            else:
                acked.add(index)
        return delivered

    for index, line in enumerate(lines):
        while True:
            if time.monotonic() >= deadline:
                raise TimeoutError("Kafka enqueue deadline")
            try:
                producer.produce(topic, partition=0, key=str(index).encode(), value=line, on_delivery=callback(index))
                break
            except BufferError:
                producer.poll(0.1)
        producer.poll(0)
    if producer.flush(max(0, deadline-time.monotonic())) or errors or acked != set(range(len(lines))):
        raise RuntimeError("Kafka delivery not fully acknowledged at expected offsets")
    return len(acked)


def receive(consumer, topic: str, manifest: dict, timeout: float = 120) -> bytes:
    """Consumer must already be assigned partition 0 at offset 0."""
    lines = []
    deadline = time.monotonic() + timeout
    try:
        while len(lines) < manifest["document_count"]:
            if time.monotonic() >= deadline:
                raise TimeoutError("Kafka batch incomplete")
            msg = consumer.poll(min(0.5, max(0, deadline-time.monotonic())))
            if msg is None:
                continue
            if msg.error() or msg.topic() != topic or msg.partition() != 0 or msg.offset() != len(lines) or msg.key() != str(len(lines)).encode():
                raise RuntimeError("Kafka unexpected message/offset")
            lines.append(msg.value())
        payload = b"".join(lines)
        check_payload(payload, manifest)
        return payload
    finally:
        consumer.close()


def hdfs_publish(hdfs_bin: Path, run: Run, payload: bytes, manifest: dict):
    """Never overwrite; verify bytes read back before publishing manifest."""
    check_payload(payload, manifest)
    if (run.snapshot_id, run.kind) != (manifest["snapshot_id"], manifest["kind"]):
        raise ValueError("wrong run")
    def dfs(*args, **kwargs):
        return subprocess.run([str(hdfs_bin), "dfs", *args], check=True, **kwargs)
    dfs("-mkdir", "-p", run.hdfs.rsplit("/", 1)[0])
    dfs("-mkdir", run.hdfs)
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "documents.jsonl"
        raw.write_bytes(payload)
        dfs("-put", str(raw), run.hdfs + "/documents.jsonl")
        fetched = dfs("-cat", run.hdfs + "/documents.jsonl", stdout=subprocess.PIPE).stdout
        receipt = check_payload(fetched, manifest)
        meta = Path(tmp) / "manifest.json"
        meta.write_text(json.dumps(manifest, ensure_ascii=False, sort_keys=True))
        dfs("-put", str(meta), run.hdfs + "/manifest.json")
        if json.loads(dfs("-cat", run.hdfs + "/manifest.json", stdout=subprocess.PIPE).stdout) != manifest:
            raise ValueError("HDFS manifest mismatch")
    return receipt


def kafka_to_hdfs(snapshot: Path, bootstrap: str, hdfs_bin: Path, run: Run | None = None):
    from confluent_kafka import Consumer, Producer, TopicPartition
    from confluent_kafka.admin import AdminClient, NewTopic
    manifest = verify_snapshot(snapshot)
    run = run or Run.new(manifest)
    if (run.snapshot_id, run.kind) != (manifest["snapshot_id"], manifest["kind"]):
        raise ValueError("wrong run")
    payload = (snapshot / "documents.jsonl").read_bytes()
    check_payload(payload, manifest)
    admin = AdminClient({"bootstrap.servers": bootstrap})
    # Existing topics are an error, never reused.
    admin.create_topics([NewTopic(run.topic, num_partitions=1, replication_factor=1)], operation_timeout=30)[run.topic].result(timeout=40)
    producer = Producer({"bootstrap.servers": bootstrap, "enable.idempotence": True, "acks": "all", "message.timeout.ms": 120000, "message.max.bytes": 20*1024*1024})
    send(producer, run.topic, payload)
    consumer = Consumer({"bootstrap.servers": bootstrap, "group.id": run.topic,
                         "enable.auto.commit": False, "auto.offset.reset": "error",
                         "fetch.message.max.bytes": 20*1024*1024})
    try:
        low, high = consumer.get_watermark_offsets(TopicPartition(run.topic, 0), timeout=30)
        if (low, high) != (0, manifest["document_count"]):
            raise RuntimeError("Kafka watermark mismatch")
        consumer.assign([TopicPartition(run.topic, 0, 0)])
    except Exception:
        consumer.close()
        raise
    received = receive(consumer, run.topic, manifest)
    return run, hdfs_publish(hdfs_bin, run, received, manifest)
