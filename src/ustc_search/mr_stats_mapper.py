#!/usr/bin/env python3
"""Hadoop Streaming Mapper: emit corpus stats keys from JSONL lines."""

import json
import sys


def main() -> None:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            doc = json.loads(line)
        except Exception:
            print("error:invalid_json\t1")
            continue

        site_id = doc.get("site_id") or "unknown"
        doc_type = doc.get("doc_type") or "other"
        status = doc.get("parse_status") or "unknown"
        pub = doc.get("published_at") or ""
        year = pub[:4] if len(pub) >= 4 and pub[:4].isdigit() else "unknown"
        opp = "true" if doc.get("opportunity_relevant") else "false"
        canonical = doc.get("canonical_url") or ""

        print(f"total:docs\t1")
        print(f"site:{site_id}\t1")
        print(f"doc_type:{doc_type}\t1")
        print(f"status:{status}\t1")
        print(f"year:{year}\t1")
        print(f"opp:{opp}\t1")
        if canonical:
            print(f"url:{canonical}\t1")


if __name__ == "__main__":
    main()
