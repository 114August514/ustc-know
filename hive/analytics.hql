-- Hive 4.2.0 Data Warehouse External Table & Analytics Queries for USTC Corpus

CREATE DATABASE IF NOT EXISTS ustc_search;
USE ustc_search;

DROP TABLE IF EXISTS ustc_docs_dw;

CREATE EXTERNAL TABLE ustc_docs_dw (
  doc_id STRING,
  row_key STRING,
  url STRING,
  canonical_url STRING,
  parent_page_url STRING,
  site_id STRING,
  site_name STRING,
  dept_type STRING,
  section STRING,
  doc_type STRING,
  title STRING,
  published_at STRING,
  collected_at STRING,
  file_size BIGINT,
  parse_status STRING,
  opportunity_relevant BOOLEAN,
  token_count INT,
  summary STRING,
  doc_kind STRING,
  doc_year INT
)
STORED AS PARQUET
LOCATION 'hdfs://127.0.0.1:9000/ustc/warehouse/ustc_docs';

-- Q1: Document counts and attachment counts by site
SELECT
  site_id,
  site_name,
  COUNT(*) AS total_docs,
  SUM(CASE WHEN doc_type <> 'html' THEN 1 ELSE 0 END) AS attachment_docs,
  ROUND(AVG(token_count), 1) AS avg_tokens
FROM ustc_docs_dw
GROUP BY site_id, site_name
ORDER BY total_docs DESC;

-- Q2: Document format distribution
SELECT
  doc_type,
  COUNT(*) AS cnt,
  ROUND(SUM(file_size) / 1024.0 / 1024.0, 2) AS total_mb
FROM ustc_docs_dw
GROUP BY doc_type
ORDER BY cnt DESC;

-- Q3: Parse status distribution
SELECT
  parse_status,
  COUNT(*) AS cnt
FROM ustc_docs_dw
GROUP BY parse_status
ORDER BY cnt DESC;

-- Q4: Opportunity relevance and publish year distribution
SELECT
  opportunity_relevant,
  COALESCE(SUBSTR(published_at, 1, 4), 'unknown') AS pub_year,
  COUNT(*) AS cnt
FROM ustc_docs_dw
GROUP BY opportunity_relevant, COALESCE(SUBSTR(published_at, 1, 4), 'unknown')
ORDER BY opportunity_relevant DESC, pub_year DESC;

-- Q5: Coverage by department category
SELECT
  dept_type,
  COUNT(DISTINCT site_id) AS site_count,
  COUNT(*) AS total_docs,
  SUM(CASE WHEN doc_type <> 'html' THEN 1 ELSE 0 END) AS attachment_docs,
  ROUND(AVG(token_count), 1) AS avg_tokens
FROM ustc_docs_dw
GROUP BY dept_type
ORDER BY total_docs DESC;

-- Q6: Document purpose category breakdown by department category
SELECT
  doc_kind,
  dept_type,
  COUNT(*) AS cnt,
  SUM(CASE WHEN doc_type <> 'html' THEN 1 ELSE 0 END) AS attachment_docs
FROM ustc_docs_dw
GROUP BY doc_kind, dept_type
ORDER BY cnt DESC, doc_kind ASC;
