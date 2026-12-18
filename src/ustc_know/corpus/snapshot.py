"""Build and verify immutable, local-only corpus snapshots.

The import adapter consumes the V1 raw JSONL once; V2 services must consume
the V2 snapshot contract, never the legacy search index.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit

SCHEMA_VERSION = 2
KINDS = {"smoke", "full"}
FORMATS = {"html", "pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "zip", "other"}
STATUSES = {"complete", "partial", "unreadable_scan", "metadata_only", "js_only", "failed"}
PRIVATE_SOURCES = {"xgyth", "i_ustc"}
API_SOURCES = {"catalog", "rstar"}


class SnapshotError(ValueError):
    """Invalid corpus or snapshot; must not publish."""


def encoded(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def required_text(record: dict, field: str) -> str:
    value = record.get(field)
    if not isinstance(value, str) or not value.strip():
        raise SnapshotError(f"invalid {field}")
    return value


def optional_text(record: dict, field: str) -> str | None:
    value = record.get(field)
    if value is not None and not isinstance(value, str):
        raise SnapshotError(f"invalid {field}")
    return value


def web_url(value: str) -> str:
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None or parts.password is not None:
        raise SnapshotError("invalid web URL")
    return value


def import_record(raw: dict) -> dict:
    """One-way migration from raw V1 source; no legacy runtime dependency."""
    url = web_url(required_text(raw, "canonical_url"))
    doc_id = required_text(raw, "doc_id")
    expected = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    if doc_id != expected:
        raise SnapshotError("document identity mismatch")
    site = required_text(raw, "site_id")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", site):
        raise SnapshotError("invalid source identity")
    fmt = required_text(raw, "doc_type")
    status = required_text(raw, "parse_status")
    if fmt not in FORMATS or status not in STATUSES:
        raise SnapshotError("unsupported format or parse status")
    collected = required_text(raw, "collected_at")
    ts = datetime.fromisoformat(collected.replace("Z", "+00:00"))
    if ts.tzinfo is None:
        raise SnapshotError("collection time must contain timezone")
    published = optional_text(raw, "published_at")
    if published is not None:
        date.fromisoformat(published)
    body = raw.get("content_text")
    size = raw.get("file_size")
    if not isinstance(body, str) or type(size) is not int or size < 0:
        raise SnapshotError("invalid body or file size")
    parent = optional_text(raw, "parent_page_url")
    if parent:
        web_url(parent)
    return {
        "document_id": doc_id,
        "canonical_url": url,
        "parent_url": parent,
        "source_id": site,
        "source_name": required_text(raw, "site_name"),
        "source_type": "restricted" if site in PRIVATE_SOURCES else "public_api" if site in API_SOURCES else "public_website",
        "department_type": required_text(raw, "dept_type"),
        "section": optional_text(raw, "section"),
        "format": fmt,
        "title": required_text(raw, "title"),
        "published_date": published,
        "collected_at": collected,
        "body": body,
        "body_sha256": digest(body.encode("utf-8")),
        "file_size": size,
        "parse_status": status,
        "parse_note": optional_text(raw, "parse_note"),
        "access_note": optional_text(raw, "access_note"),
    }


def read_records(source: Path) -> tuple[list[dict], str]:
    input_hash = hashlib.sha256()
    records = []
    ids, urls = set(), set()
    with source.open("rb") as stream:
        for lineno, line in enumerate(stream, 1):
            input_hash.update(line)
            if not line.strip():
                continue
            try:
                rec = import_record(json.loads(line))
                if rec["document_id"] in ids or rec["canonical_url"] in urls:
                    raise SnapshotError("duplicate identity; resolve explicitly upstream")
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                raise SnapshotError(f"input line {lineno}: {type(exc).__name__}; snapshot not published") from exc
            ids.add(rec["document_id"])
            urls.add(rec["canonical_url"])
            records.append(rec)
    if not records:
        raise SnapshotError("empty corpus")
    return sorted(records, key=lambda r: r["document_id"]), input_hash.hexdigest()


def manifest_payload(records: list[dict], source_sha256: str, corpus_sha256: str, kind: str) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": kind,
        "input_sha256": source_sha256,
        "corpus_sha256": corpus_sha256,
        "document_count": len(records),
        "source_count": len({r["source_id"] for r in records}),
        "source_counts": dict(Counter(r["source_id"] for r in records)),
        "format_counts": dict(Counter(r["format"] for r in records)),
        "parse_status_counts": dict(Counter(r["parse_status"] for r in records)),
        "source_type_counts": dict(Counter(r["source_type"] for r in records)),
        # No snapshot is approved for external distribution at import time.
        "distribution": "local_only_pending_privacy_review",
    }


def read_manifest(path: Path) -> dict:
    """Check the manifest identity only, for a previously verified read-only snapshot.

    This is not a corpus verification or an authorization to publish/serve data.
    """
    manifest = json.loads((path / "manifest.json").read_bytes())
    _check_manifest(manifest, path.name)
    if not (path / "documents.jsonl").is_file():
        raise SnapshotError("snapshot corpus missing")
    return manifest


def _check_manifest(manifest, snapshot_id):
    if not isinstance(manifest, dict):
        raise SnapshotError("invalid snapshot manifest")
    if manifest.get("schema_version") != SCHEMA_VERSION or manifest.get("kind") not in KINDS:
        raise SnapshotError("unsupported snapshot contract")
    for key in ("input_sha256", "corpus_sha256", "snapshot_id"):
        value = manifest.get(key)
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
            raise SnapshotError("invalid snapshot fingerprint")
    required = {"schema_version", "kind", "input_sha256", "corpus_sha256",
                "document_count", "source_count", "source_counts", "format_counts",
                "parse_status_counts", "source_type_counts", "distribution", "snapshot_id"}
    if set(manifest) != required:
        raise SnapshotError("invalid snapshot manifest fields")
    count = manifest["document_count"]
    if type(count) is not int or count < 1 or manifest["distribution"] != "local_only_pending_privacy_review":
        raise SnapshotError("invalid snapshot count or distribution")
    for key in ("source_counts", "format_counts", "parse_status_counts", "source_type_counts"):
        group = manifest[key]
        if not isinstance(group, dict) or any(type(v) is not int or v < 1 for v in group.values()) or sum(group.values()) != count:
            raise SnapshotError("invalid snapshot group counts")
    if type(manifest["source_count"]) is not int or manifest["source_count"] != len(manifest["source_counts"]):
        raise SnapshotError("invalid source count")
    payload = {k: v for k, v in manifest.items() if k != "snapshot_id"}
    if digest(encoded(payload)) != manifest["snapshot_id"] or snapshot_id != manifest["snapshot_id"]:
        raise SnapshotError("snapshot manifest mismatch")


def verify_snapshot(path: Path) -> dict:
    manifest = read_manifest(path)
    _check_records(manifest, (path / "documents.jsonl").read_bytes())
    return manifest


def _check_records(manifest, corpus):
    records = [json.loads(line) for line in corpus.splitlines()]
    ids = [r["document_id"] for r in records]
    urls = [r["canonical_url"] for r in records]
    if not records or ids != sorted(ids) or len(set(ids)) != len(ids) or len(set(urls)) != len(urls):
        raise SnapshotError("invalid corpus identities")
    for rec in records:
        if digest(rec["body"].encode("utf-8")) != rec["body_sha256"]:
            raise SnapshotError("body fingerprint mismatch")
    expected = manifest_payload(records, manifest["input_sha256"], digest(corpus), manifest["kind"])
    snapshot_id = digest(encoded(expected))
    if manifest != {**expected, "snapshot_id": snapshot_id}:
        raise SnapshotError("snapshot manifest mismatch")
    return records


def verify_snapshot_bytes(snapshot_id: str, manifest: bytes, corpus: bytes):
    """Verify previously bounded bytes without reopening private source files."""
    value = json.loads(manifest)
    _check_manifest(value, snapshot_id)
    return value, _check_records(value, corpus)


def build_snapshot(source: Path, root: Path, kind: str) -> Path:
    if kind not in KINDS:
        raise SnapshotError("kind must be smoke or full")
    records, input_hash = read_records(source)
    corpus = b"".join(encoded(rec) for rec in records)
    manifest = manifest_payload(records, input_hash, digest(corpus), kind)
    snapshot_id = digest(encoded(manifest))
    manifest["snapshot_id"] = snapshot_id
    base = root / kind
    base.mkdir(parents=True, exist_ok=True)
    target = base / snapshot_id
    if target.exists():
        verify_snapshot(target)
        return target
    # Stage on the same filesystem. Never overwrite an existing snapshot.
    with tempfile.TemporaryDirectory(prefix=".staging-", dir=base) as tmp:
        staging = Path(tmp) / snapshot_id
        staging.mkdir(mode=0o700)
        for name, data in (("documents.jsonl", corpus), ("manifest.json", encoded(manifest))):
            with (staging / name).open("xb") as out:
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
        verify_snapshot(staging)
        try:
            staging.rename(target)
        except OSError:
            if not target.is_dir():
                raise
            verify_snapshot(target)
    return target
