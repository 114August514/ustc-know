-- Substitute only validated run-specific identifier and HDFS location.
-- Beeline --hivevar table=ustc_v2_full_<attempt> --hivevar location=hdfs:///ustc-v2/.../spark/documents
CREATE EXTERNAL TABLE ${hivevar:table} (
 document_id STRING, source_id STRING, format STRING, parse_status STRING,
 snapshot_id STRING
) STORED AS PARQUET LOCATION '${hivevar:location}';
SELECT snapshot_id, COUNT(*), COUNT(DISTINCT document_id), COUNT(DISTINCT source_id)
FROM ${hivevar:table} GROUP BY snapshot_id;
SELECT source_id, format, parse_status, COUNT(*) FROM ${hivevar:table}
GROUP BY source_id, format, parse_status ORDER BY source_id, format, parse_status;
