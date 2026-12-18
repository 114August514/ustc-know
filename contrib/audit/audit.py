"""Read-only audit of local USTC Know V2 snapshots. Standard library only."""
import argparse
from collections import Counter
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import urlsplit


PUA = re.compile(r"[\ue000-\uf8ff\U000f0000-\U000ffffd\U00100000-\U0010fffd]")
FORMATS = {"html", "pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "zip", "other"}
STATUSES = {"complete", "partial", "unreadable_scan", "metadata_only", "js_only", "failed"}
TYPES = {"public_website", "public_api", "restricted"}
LABEL = re.compile(r"^\s*\[(?:工作表|幻灯片|PDF 第\d+页 OCR|压缩包成员)\].*$")


def has_text(body):
    """Mirror the candidate text check at 442bb4b, without importing production code."""
    return any(any(ch.isalnum() for ch in line) for line in body.splitlines() if not LABEL.match(line))


def require(condition, explanation):
    if not condition:
        raise ValueError(explanation)


def canonical_id(payload):
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256((text + "\n").encode()).hexdigest()


def load_snapshot(path):
    manifest = json.loads((path / "manifest.json").read_bytes())
    sid = manifest.pop("snapshot_id")
    require(sid == path.name == canonical_id(manifest), "snapshot identity mismatch")
    require(manifest["schema_version"] == 2 and manifest["kind"] in ("full", "smoke"), "wrong schema")
    require(re.fullmatch(r"[0-9a-f]{64}", manifest["input_sha256"]), "invalid input fingerprint")
    digest = sha256()
    docs = []
    with (path / "documents.jsonl").open("rb") as stream:
        for line in stream:
            digest.update(line)
            doc = json.loads(line)
            require(sha256(doc["body"].encode()).hexdigest() == doc["body_sha256"], "bad body fingerprint")
            require(doc["source_type"] in TYPES and doc["format"] in FORMATS
                    and doc["parse_status"] in STATUSES, "unknown category")
            docs.append(doc)
    require(digest.hexdigest() == manifest["corpus_sha256"], "wrong corpus fingerprint")
    require(docs and len(docs) == manifest["document_count"], "wrong count")
    ids = [d["document_id"] for d in docs]
    require(ids == sorted(set(ids)) and len({d["canonical_url"] for d in docs}) == len(ids),
            "duplicate or unordered identities")
    for key, field in (("source", "source_id"), ("source_type", "source_type"),
                       ("format", "format"), ("parse_status", "parse_status")):
        require(Counter(d[field] for d in docs) == manifest[key + "_counts"], "wrong distribution")
    require(len(manifest["source_counts"]) == manifest["source_count"], "wrong source count")
    return docs


def reference_ids(config):
    # Narrow adapter for the reference file in bb79692. Fail if the list structure changes.
    lines = config.read_text(encoding="utf-8-sig").splitlines()
    require(lines.count("sites:") == 1, "unsupported config")
    ids = []
    for x in lines[lines.index("sites:") + 1:]:
        if not x.strip() or x.lstrip().startswith("#"):
            continue
        if not x[0].isspace():
            break
        if not re.match(r"^  -\s", x):
            continue
        match = re.fullmatch(r"  - id:\s+([a-zA-Z0-9_-]+)\s*(?:#.*)?", x)
        require(match, "unsupported site entry")
        ids.append(match[1])
    require(ids and len(ids) == len(set(ids)), "missing or repeated site entries")
    return set(ids)


def title_key(title):
    return " ".join(PUA.sub("", unicodedata.normalize("NFKC", title).casefold()).split())


def duplicates(keys):
    sizes = [n for n in Counter(keys).values() if n > 1]
    return {"groups": len(sizes), "members": sum(sizes), "extra": sum(sizes) - len(sizes)}


def relaxed(url):
    u = urlsplit(url)
    return u.netloc.lower(), u.path, u.query


def summarize(docs, configured=None):
    files = [r for r in docs if r["format"] != "html"]
    sites = Counter(r["source_id"] for r in docs)
    file_sites = {r["source_id"] for r in files}
    html = {r["canonical_url"] for r in docs if r["format"] == "html"}
    types = {r["source_id"]: r["source_type"] for r in docs}
    require(all(types[r["source_id"]] == r["source_type"] for r in docs), "mixed source types")
    coverage = {
        "actual": len(sites), "sources_by_type": Counter(types.values()),
        "records_by_type": Counter(r["source_type"] for r in docs),
        "sources_with_attachments": len(file_sites),
        "website_sources_without_attachments": sum(t == "public_website" and s not in file_sites
                                                    for s, t in types.items()),
        "sources_under_10_records": sum(n < 10 for n in sites.values()),
    }
    if configured is not None:
        coverage.update(configured=len(configured), covered=len(configured & sites.keys()),
                        absent=len(configured - sites.keys()), extra=len(sites.keys() - configured))

    parents = [r["parent_url"] for r in files if r["parent_url"]]
    missing = [p for p in parents if p not in html]
    relaxed_html = {relaxed(url) for url in html}
    nonempty = [r for r in docs if r["body"].strip()]
    empty = [r for r in docs if not r["body"].strip()]
    no_text = [r for r in files if not has_text(r["body"])]
    pua = [r for r in docs if PUA.search(r["body"]) or PUA.search(r["title"])]
    dates = Counter()
    for r in docs:
        if not r["published_date"]:
            dates["missing"] += 1
            dates["missing_html" if r["format"] == "html" else "missing_attachment"] += 1
        elif date.fromisoformat(r["published_date"]) > datetime.fromisoformat(r["collected_at"]).date():
            dates["after_collection_day"] += 1
    return {
        "documents": len(docs), "attachments": len(files), "coverage": coverage,
        "by_format": Counter(r["format"] for r in docs),
        "parse_status": Counter(r["parse_status"] for r in docs),
        "not_complete_by_format": Counter(r["format"] + "/" + r["parse_status"]
                                          for r in docs if r["parse_status"] != "complete"),
        "empty_body": {"total": len(empty), "by_status": Counter(r["parse_status"] for r in empty),
                       "by_format": Counter(r["format"] for r in empty)},
        "attachments_without_text": {
            "total": len(no_text),
            "nonblank_by_format": Counter(r["format"] for r in no_text if r["body"].strip()),
        },
        "signals": {"private_use": len(pua), "private_use_by_format": Counter(r["format"] for r in pua),
                    "replacement_char": sum("\ufffd" in r["body"] or "\ufffd" in r["title"] for r in docs)},
        "exact_nonempty_body": duplicates(r["body_sha256"] for r in nonempty),
        "same_source_title_nonempty_body": duplicates((r["source_id"], title_key(r["title"]), r["body_sha256"])
                                                       for r in nonempty),
        "same_source_title_empty_body": duplicates((r["source_id"], title_key(r["title"])) for r in empty),
        "attachment_parent": {"no_url": len(files) - len(parents), "indexed_html": len(parents) - len(missing),
                              "no_exact_html": len(missing), "distinct_unmatched_urls": len(set(missing)),
                              "recovered_relaxed": sum(relaxed(p) in relaxed_html for p in missing)},
        "dates": {"after_collection_day": 0, "missing": 0, **dates},
    }


def compare(old, new):
    previous = {r["document_id"]: r for r in old}
    current = {r["document_id"]: r for r in new}
    shared = current.keys() & previous.keys()
    return {"previous_documents": len(old), "added": len(current.keys() - previous.keys()),
            "removed": len(previous.keys() - current.keys()), "shared": len(shared),
            "changed_body": sum(current[i]["body_sha256"] != previous[i]["body_sha256"] for i in shared),
            "changed_status": sum(current[i]["parse_status"] != previous[i]["parse_status"] for i in shared)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--sites", type=Path, help="reference config/sites.yaml in bb79692 format")
    parser.add_argument("--previous", type=Path, help="optional earlier V2 snapshot")
    args = parser.parse_args()
    try:
        docs = load_snapshot(args.snapshot)
        report = summarize(docs, reference_ids(args.sites) if args.sites else None)
        if args.previous:
            report["comparison"] = compare(load_snapshot(args.previous), docs)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.exit(2, f"Audit stopped ({type(error).__name__}). Check paths, snapshot integrity and schema.\n")
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
