-- À exécuter en lecture seule sur chaque cible séparément (Clever Cloud, Onyxia).
-- Aucun résultat individuel : uniquement tailles, versions et compteurs agrégés.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '15s';
SET LOCAL lock_timeout = '2s';
SELECT version(), pg_database_size(current_database()) AS database_bytes;
SHOW block_size;
SHOW default_toast_compression;

SELECT c.published, count(*) AS campaigns,
       min(c.created_at) AS first_created, max(c.created_at) AS last_created
FROM reconciliation_campaign c GROUP BY c.published;

SELECT i.campaign_id, c.published, c.is_current,
       count(*) AS atlas_stored, count(*) FILTER (WHERE i.present) AS atlas_present,
       count(*) FILTER (WHERE NOT i.present) AS atlas_historical_absent
FROM reconciliation_campaigninventory i
JOIN reconciliation_campaign c ON c.id = i.campaign_id
GROUP BY i.campaign_id,c.published,c.is_current ORDER BY i.campaign_id;

SELECT relname,pg_total_relation_size(oid) AS total_bytes,
       pg_table_size(oid) AS table_including_toast_bytes,
       pg_indexes_size(oid) AS indexes_bytes,
       CASE WHEN reltoastrelid=0 THEN 0
            ELSE pg_total_relation_size(reltoastrelid) END AS toast_already_included_bytes
FROM pg_class WHERE relnamespace='public'::regnamespace AND relkind='r'
ORDER BY pg_total_relation_size(oid) DESC;

SELECT indexname,indexdef FROM pg_indexes
WHERE tablename='reconciliation_campaigninventory' ORDER BY indexname;

SELECT attname,attstorage,attcompression
FROM pg_attribute WHERE attrelid='reconciliation_campaigninventory'::regclass
  AND attnum>0 AND NOT attisdropped;

-- Sous-échantillon de pages : distribution indicative, pas un volume physique.
SELECT count(*) AS sampled_rows,
       min(pg_column_size(data)) AS jsonb_min,
       avg(pg_column_size(data)) AS jsonb_mean,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY pg_column_size(data)) AS jsonb_p50,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY pg_column_size(data)) AS jsonb_p95
FROM reconciliation_campaigninventory TABLESAMPLE SYSTEM (1) REPEATABLE (20261213);
ROLLBACK;
