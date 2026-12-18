"""Conservative, snapshot-bound local reparse promotion (never release automatically)."""
from __future__ import annotations

import re
import hashlib
import os
import tempfile
from pathlib import Path
from ustc_know.corpus.snapshot import import_record
from ustc_know.retrieval.analyzer import normalize

_LABEL = re.compile(r"^\s*\[(?:工作表|幻灯片|PDF 第\d+页 OCR|压缩包成员)\].*$")

def has_text(text: str) -> bool:
    return any(any(ch.isalnum() for ch in line) for line in text.splitlines() if not _LABEL.match(line))

def choose(record: dict, parsed: dict) -> tuple[dict, str]:
    """Prefer preservation: never replace nonempty prior text with a non-superset."""
    if parsed["status"] not in {"complete", "partial"} or not has_text(parsed["body"]):
        return record, "retain_unavailable_or_empty"
    old, new = normalize(record["body"]), normalize(parsed["body"])
    if not has_text(record["body"]):
        action = "recover_empty"
    elif old == new:
        if record["parse_status"] == "complete" or parsed["status"] != "complete":
            return record, "retain_equivalent"
        action = "upgrade_equivalent"
    elif old and old in new and len(new) > len(old):
        action = "expand_preserved"
    else:
        return record, "retain_non_superset"
    # Retain the observed file format and collection metadata. The output
    # note records parser limitations rather than claiming full extraction.
    reasons = sorted(set(parsed["reasons"]))
    note = "candidate_reparse:" + action + (":" + ",".join(reasons) if reasons else "")
    raw = to_raw(record)
    raw.update(content_text=parsed["body"], parse_status=parsed["status"], parse_note=note)
    return import_record(raw), action

def to_raw(r: dict) -> dict:
    """Serialize the existing V2 fields through the validated import adapter."""
    return dict(doc_id=r["document_id"], canonical_url=r["canonical_url"],
        parent_page_url=r["parent_url"], site_id=r["source_id"], site_name=r["source_name"],
        dept_type=r["department_type"], section=r["section"], doc_type=r["format"],
        title=r["title"], published_at=r["published_date"], collected_at=r["collected_at"],
        content_text=r["body"], file_size=r["file_size"], parse_status=r["parse_status"],
        parse_note=r["parse_note"], access_note=r["access_note"])


def parser_fingerprint() -> str:
    root = Path(__file__).resolve().parents[1]
    h = hashlib.sha256()
    for name in ("knowledge/parsing.py", "knowledge/parse_worker.py", "knowledge/evidence.py", "knowledge/files.py", "knowledge/sandbox.py", "knowledge/preview.py"):
        h.update(name.encode("utf-8") + b"\0")
        h.update((root / name).read_bytes())
    return h.hexdigest()

def atomic_once(path: Path, raw: bytes) -> None:
    """Write once, with interrupted staging cleaned up and concurrent verification."""
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError("refuse to overwrite different candidate evidence")
        return
    fd, name = tempfile.mkstemp(prefix=".candidate-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(name, path)
        except FileExistsError:
            if path.read_bytes() != raw:
                raise ValueError("concurrent candidate evidence differs")
        if hasattr(os, "O_DIRECTORY"):
            dirfd = os.open(path.parent, os.O_DIRECTORY)
            try:
                os.fsync(dirfd)
            finally:
                os.close(dirfd)
    finally:
        Path(name).unlink(missing_ok=True)


def selected_for_reparse(record: dict, selection: str) -> bool:
    if record["format"] == "html":
        return False
    if selection == "all":
        return True
    if selection != "recovery":
        raise ValueError("unknown reparse selection")
    # Prioritize non-complete records plus office formats that historically
    # had silent sheet/table coverage limits. Complete PDF and DOC records
    # with existing text remain byte-for-byte unchanged in this candidate.
    return (record["parse_status"] != "complete" or not has_text(record["body"])
            or record["format"] in {"docx","xlsx","xls","pptx","zip"})
