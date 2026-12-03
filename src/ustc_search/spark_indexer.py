"""PySpark distributed deduplication, Parquet warehouse export, document enrichment, and HBase BM25 indexer."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections import Counter
from pathlib import Path

# Ensure local src/ is importable when submitted via spark-submit
_SRC_DIR = str(Path(__file__).resolve().parents[1])
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from pyspark.sql import Row, SparkSession
from pyspark.sql.types import BooleanType, IntegerType, LongType, StringType, StructField, StructType

from ustc_search.enrichment import (
    build_parent_attachment_graph,
    classify_doc_kind,
    compute_related_and_newer_docs,
    extract_doc_year,
)
from ustc_search.hbase_client import DEFAULT_HBASE_REST_URL, HBaseRestClient
from ustc_search.tokenizer import bm25_doc_term_score, compute_idf, tokenize_text

PARQUET_SCHEMA = StructType(
    [
        StructField("doc_id", StringType(), False),
        StructField("row_key", StringType(), False),
        StructField("url", StringType(), False),
        StructField("canonical_url", StringType(), False),
        StructField("parent_page_url", StringType(), True),
        StructField("site_id", StringType(), False),
        StructField("site_name", StringType(), False),
        StructField("dept_type", StringType(), False),
        StructField("section", StringType(), True),
        StructField("doc_type", StringType(), False),
        StructField("title", StringType(), False),
        StructField("published_at", StringType(), True),
        StructField("collected_at", StringType(), False),
        StructField("file_size", LongType(), False),
        StructField("parse_status", StringType(), False),
        StructField("opportunity_relevant", BooleanType(), False),
        StructField("token_count", IntegerType(), False),
        StructField("summary", StringType(), False),
        StructField("doc_kind", StringType(), False),
        StructField("doc_year", IntegerType(), True),
    ]
)


def _tokenize_partition(records):
    for raw_rec in records:
        rec = dict(raw_rec)
        title = rec.get("title") or ""
        url = rec.get("url") or ""
        doc_type = rec.get("doc_type") or "html"
        body = rec.get("content_text") or ""
        published_at = rec.get("published_at")
        section = rec.get("section")

        rec["doc_kind"] = classify_doc_kind(title, url, doc_type, body, section)
        rec["doc_year"] = extract_doc_year(published_at, title, url)

        title_tokens = tokenize_text(title)
        body_tokens = tokenize_text(f"{title}\n{body}")
        yield {
            "rec": rec,
            "title_counts": dict(Counter(title_tokens)),
            "body_counts": dict(Counter(body_tokens)),
            "title_dl": max(len(title_tokens), 1),
            "dl": max(len(body_tokens), 1),
        }


def run_pipeline(
    input_hdfs: str,
    parquet_out: str,
    hbase_rest_url: str,
    run_id: str,
) -> dict:
    spark = (
        SparkSession.builder.appName(f"ustc-search-indexer-{run_id}")
        .config("spark.sql.parquet.compression.codec", "snappy")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("WARN")

    raw_rdd = spark.sparkContext.textFile(input_hdfs)

    def parse_json_line(line: str):
        line = line.strip()
        if not line:
            return []
        try:
            obj = json.loads(line)
            if not obj.get("canonical_url") or not obj.get("row_key"):
                return []
            return [(obj["canonical_url"], obj)]
        except Exception:
            return []

    # Deduplicate by canonical_url, keeping the latest collected_at record
    dedup_rdd = (
        raw_rdd.flatMap(parse_json_line)
        .reduceByKey(lambda a, b: a if (a.get("collected_at", "") >= b.get("collected_at", "")) else b)
        .map(lambda kv: kv[1])
        .cache()
    )

    analyzed_rdd = dedup_rdd.mapPartitions(_tokenize_partition).cache()

    doc_count = analyzed_rdd.count()
    if doc_count == 0:
        spark.stop()
        raise RuntimeError(f"No valid documents read from {input_hdfs}")

    total_dl = analyzed_rdd.map(lambda d: d["dl"]).sum()
    total_title_dl = analyzed_rdd.map(lambda d: d["title_dl"]).sum()
    avgdl = float(total_dl) / doc_count
    avg_title_dl = float(total_title_dl) / doc_count

    # 1. Export clean warehouse Parquet to HDFS for Hive analytics
    warehouse_rows = analyzed_rdd.map(
        lambda d: Row(
            doc_id=str(d["rec"]["doc_id"]),
            row_key=str(d["rec"]["row_key"]),
            url=str(d["rec"]["url"]),
            canonical_url=str(d["rec"]["canonical_url"]),
            parent_page_url=d["rec"].get("parent_page_url"),
            site_id=str(d["rec"]["site_id"]),
            site_name=str(d["rec"]["site_name"]),
            dept_type=str(d["rec"]["dept_type"]),
            section=d["rec"].get("section"),
            doc_type=str(d["rec"]["doc_type"]),
            title=str(d["rec"]["title"]),
            published_at=d["rec"].get("published_at"),
            collected_at=str(d["rec"]["collected_at"]),
            file_size=int(d["rec"].get("file_size") or 0),
            parse_status=str(d["rec"]["parse_status"]),
            opportunity_relevant=bool(d["rec"].get("opportunity_relevant", True)),
            token_count=int(d["dl"]),
            summary=str(d["rec"].get("summary") or ""),
            doc_kind=str(d["rec"]["doc_kind"]),
            doc_year=int(d["rec"]["doc_year"]) if d["rec"].get("doc_year") is not None else None,
        )
    )
    df_warehouse = spark.createDataFrame(warehouse_rows, schema=PARQUET_SCHEMA)
    df_warehouse.write.mode("overwrite").parquet(parquet_out)
    print(f"[SPARK] Wrote {doc_count} records to Parquet: {parquet_out}")

    # 2. Build distributed inverted index across Spark workers
    def emit_postings(d):
        rk = d["rec"]["row_key"]
        dl = d["dl"]
        tdl = d["title_dl"]
        title_counts = d["title_counts"]
        body_counts = d["body_counts"]
        for term, b_tf in body_counts.items():
            t_tf = title_counts.get(term, 0)
            yield (term, (rk, b_tf, t_tf, dl, tdl))

    term_groups = analyzed_rdd.flatMap(emit_postings).groupByKey()

    def build_term_entry(kv):
        term, postings_iter = kv
        postings = list(postings_iter)
        df = len(postings)
        idf = compute_idf(doc_count, df)
        cols = {
            "df:count": str(df),
            "df:idf": f"{idf:.6f}",
        }
        doc_top_contributions = []
        scored_postings = []
        for rk, b_tf, t_tf, dl, tdl in postings:
            score = bm25_doc_term_score(
                idf=idf,
                body_tf=b_tf,
                title_tf=t_tf,
                dl=dl,
                avgdl=avgdl,
                title_dl=tdl,
                avg_title_dl=avg_title_dl,
            )
            scored_postings.append((score, rk, b_tf, t_tf, dl))
        scored_postings.sort(reverse=True)
        for score, rk, b_tf, t_tf, dl in scored_postings[:2000]:
            cols[f"p:{rk}"] = json.dumps(
                {"tf": b_tf, "ttf": t_tf, "dl": dl, "s": round(score, 4)},
                separators=(",", ":"),
            )
            doc_top_contributions.append((rk, (term, score)))
        return (term, cols, doc_top_contributions)

    index_entries = term_groups.map(build_term_entry).cache()
    term_rows = index_entries.map(lambda item: (item[0], item[1])).collect()

    # Collect top-40 BM25 term weights per document for both keyword tags and cosine similarity clustering
    doc_term_weights_rk = dict(
        index_entries.flatMap(lambda item: item[2])
        .groupByKey()
        .mapValues(lambda pairs: dict(sorted(pairs, key=lambda x: x[1], reverse=True)[:40]))
        .collect()
    )
    doc_keywords_map = {rk: list(weights.keys())[:8] for rk, weights in doc_term_weights_rk.items()}

    analyzed_docs = analyzed_rdd.map(lambda d: d["rec"]).collect()
    spark.stop()

    rk_to_doc_id = {r["row_key"]: r["doc_id"] for r in analyzed_docs}
    doc_term_weights_by_id = {
        rk_to_doc_id[rk]: weights for rk, weights in doc_term_weights_rk.items() if rk in rk_to_doc_id
    }

    bundle_map = build_parent_attachment_graph(analyzed_docs)
    rel_map = compute_related_and_newer_docs(analyzed_docs, doc_term_weights_by_id)

    site_counts = dict(Counter(r["site_id"] for r in analyzed_docs))
    doc_type_counts = dict(Counter(r["doc_type"] for r in analyzed_docs))
    doc_kind_counts = dict(Counter(r["doc_kind"] for r in analyzed_docs))
    region_buckets = {"00-3f": 0, "40-7f": 0, "80-bf": 0, "c0-ff": 0}
    for rec in analyzed_docs:
        prefix = rec["row_key"].split("_", 1)[0].lower()
        val = int(prefix, 16)
        if val < 0x40:
            region_buckets["00-3f"] += 1
        elif val < 0x80:
            region_buckets["40-7f"] += 1
        elif val < 0xC0:
            region_buckets["80-bf"] += 1
        else:
            region_buckets["c0-ff"] += 1

    # 3. Persist enriched documents, inverted index, and corpus stats into HBase via REST API
    hbase = HBaseRestClient(base_url=hbase_rest_url, timeout=30.0)
    if not hbase.health_check():
        raise RuntimeError(f"HBase REST gateway unreachable at {hbase_rest_url}")

    doc_rows = []
    for rec in analyzed_docs:
        rk = rec["row_key"]
        did = rec["doc_id"]
        kws = doc_keywords_map.get(rk, [])
        bundle = bundle_map.get(did, {})
        rel = rel_map.get(did, {})
        cols = {
            "meta:doc_id": did,
            "meta:url": rec["url"],
            "meta:canonical_url": rec["canonical_url"],
            "meta:parent_page_url": rec.get("parent_page_url") or "",
            "meta:site_id": rec["site_id"],
            "meta:site_name": rec["site_name"],
            "meta:dept_type": rec["dept_type"],
            "meta:section": rec.get("section") or "",
            "meta:doc_type": rec["doc_type"],
            "meta:doc_kind": rec["doc_kind"],
            "meta:doc_year": str(rec["doc_year"]) if rec.get("doc_year") is not None else "",
            "meta:title": rec["title"],
            "meta:published_at": rec.get("published_at") or "",
            "meta:collected_at": rec["collected_at"],
            "meta:file_size": str(rec.get("file_size") or 0),
            "meta:parse_status": rec["parse_status"],
            "meta:parse_note": rec.get("parse_note") or "",
            "meta:opportunity_relevant": "true" if rec.get("opportunity_relevant", True) else "false",
            "meta:access_note": rec.get("access_note") or "",
            "meta:has_local_file": "true" if bundle.get("has_local_file") else "false",
            "meta:keywords": json.dumps(kws, ensure_ascii=False),
            "meta:parent_doc": json.dumps(bundle.get("parent_doc"), ensure_ascii=False)
            if bundle.get("parent_doc")
            else "",
            "meta:child_attachments": json.dumps(bundle.get("child_attachments") or [], ensure_ascii=False),
            "meta:sibling_attachments": json.dumps(bundle.get("sibling_attachments") or [], ensure_ascii=False),
            "meta:related_docs": json.dumps(rel.get("related_docs") or [], ensure_ascii=False),
            "meta:newer_version": json.dumps(rel.get("newer_version"), ensure_ascii=False)
            if rel.get("newer_version")
            else "",
            "content:summary": rec.get("summary") or "",
            "content:body": rec.get("content_text") or "",
        }
        doc_rows.append((rk, cols))

    written_docs = hbase.put_rows("ustc_docs", doc_rows, batch_size=50)
    written_terms = hbase.put_rows("ustc_inverted_index", term_rows, batch_size=100)

    built_at = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    meta_cols = {
        "s:doc_count": str(doc_count),
        "s:avgdl": f"{avgdl:.4f}",
        "s:avg_title_dl": f"{avg_title_dl:.4f}",
        "s:term_count": str(len(term_rows)),
        "s:run_id": run_id,
        "s:built_at": built_at,
        "s:site_counts": json.dumps(site_counts, ensure_ascii=False),
        "s:doc_type_counts": json.dumps(doc_type_counts, ensure_ascii=False),
        "s:doc_kind_counts": json.dumps(doc_kind_counts, ensure_ascii=False),
        "s:region_buckets": json.dumps(region_buckets, ensure_ascii=False),
    }
    hbase.put_rows("ustc_meta", [("corpus_stats", meta_cols)], batch_size=1)

    summary = {
        "doc_count": written_docs,
        "term_count": written_terms,
        "avgdl": round(avgdl, 2),
        "site_counts": site_counts,
        "doc_type_counts": doc_type_counts,
        "doc_kind_counts": doc_kind_counts,
        "region_buckets": region_buckets,
    }
    print(f"[HBASE] Indexed successfully: {json.dumps(summary, ensure_ascii=False)}")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PySpark Parquet export + HBase BM25 indexer.")
    parser.add_argument("--input", required=True, help="HDFS input JSONL path.")
    parser.add_argument("--parquet-out", default="hdfs://127.0.0.1:9000/ustc/warehouse/ustc_docs")
    parser.add_argument("--hbase-rest", default=DEFAULT_HBASE_REST_URL)
    parser.add_argument("--run-id", default="manual")
    args = parser.parse_args(argv)

    run_pipeline(
        input_hdfs=args.input,
        parquet_out=args.parquet_out,
        hbase_rest_url=args.hbase_rest,
        run_id=args.run_id,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
