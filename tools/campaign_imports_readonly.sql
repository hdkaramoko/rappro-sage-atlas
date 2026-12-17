-- Diagnostic à lancer sur chaque PostgreSQL cible séparément, sans DDL/DML.
-- Aucun contenu de décision, nom d'utilisateur ou référence financière n'est retourné.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '15s';
SET LOCAL lock_timeout = '2s';
SELECT version(), pg_database_size(current_database()) AS database_bytes;
SELECT stats_reset,temp_files,temp_bytes FROM pg_stat_database WHERE datname=current_database();
SHOW block_size;
SHOW default_toast_compression;

SELECT c.published,c.is_current,count(*) AS campaigns
FROM reconciliation_campaign c GROUP BY c.published,c.is_current;
SELECT i.campaign_id,count(*) AS stored,count(*) FILTER(WHERE present) AS present,
       count(*) FILTER(WHERE NOT present) AS absent
FROM reconciliation_campaigninventory i GROUP BY i.campaign_id ORDER BY i.campaign_id;

SELECT state,active,count(*) AS jobs,sum(source_size) AS source_file_bytes
FROM imports_app_matchingjob GROUP BY state,active;
SELECT campaign_id,count(*) AS frozen_reviews FROM reconciliation_campaignreview GROUP BY campaign_id;
SELECT campaign_id,count(*) AS events FROM reconciliation_reviewevent GROUP BY campaign_id;
SELECT kind,count(*) AS business_events FROM reconciliation_campaignaction GROUP BY kind;
SELECT campaign_id,included,state,count(*) AS salary_contributions
FROM reconciliation_salarycontribution GROUP BY campaign_id,included,state;

SELECT relname,n_live_tup,n_dead_tup,last_analyze,last_autoanalyze,last_vacuum,last_autovacuum,
       pg_total_relation_size(relid) AS total_bytes,pg_table_size(relid) AS table_including_toast_bytes,
       pg_indexes_size(relid) AS indexes_bytes
FROM pg_stat_user_tables ORDER BY pg_total_relation_size(relid) DESC;
SELECT relname,indexrelname,idx_scan,idx_tup_read,idx_tup_fetch,pg_relation_size(indexrelid) AS bytes,
       pg_get_indexdef(indexrelid) AS definition
FROM pg_stat_user_indexes ORDER BY relname,indexrelname;
SELECT conrelid::regclass AS source,confrelid::regclass AS target,conname,
       pg_get_constraintdef(oid) AS definition,confdeltype,condeferrable,condeferred
FROM pg_constraint WHERE contype IN ('f','u','p')
  AND connamespace='public'::regnamespace ORDER BY conrelid::regclass::text,conname;

-- Vérifier l'expression JSONB exacte : Django emploie -> et une valeur JSONB,
-- et pas nécessairement ->> et un texte. Aucun EXPLAIN ANALYZE sur la cible.
EXPLAIN (FORMAT JSON,SETTINGS)
SELECT 1 FROM reconciliation_campaigninventory i
WHERE i.campaign_id=(SELECT id FROM reconciliation_campaign WHERE is_current AND published)
  AND i.present AND (i.data -> 'bap_status')='"Comptabilisé"'::jsonb
  AND NOT EXISTS (
    SELECT 1 FROM reconciliation_multiplecontrol c
    WHERE c.campaign_id=i.campaign_id AND c.key=i.control_key
  ) LIMIT 1;

EXPLAIN (FORMAT JSON,SETTINGS)
SELECT i.business_key,i.project_code,i.source_id,i.fiscal_year,i.data
FROM reconciliation_campaigninventory i
WHERE i.campaign_id=(SELECT previous_id FROM reconciliation_campaign WHERE is_current AND published)
  AND NOT EXISTS (
    SELECT 1 FROM reconciliation_campaigninventory n
    WHERE n.campaign_id=(SELECT id FROM reconciliation_campaign WHERE is_current AND published)
      AND n.present AND n.business_key=i.business_key
  );

-- Distribution de la seule colonne JSONB, ne remplace jamais les tailles de relation.
SELECT count(*) AS sampled,min(pg_column_size(data)),avg(pg_column_size(data)),max(pg_column_size(data))
FROM reconciliation_campaigninventory TABLESAMPLE SYSTEM(1) REPEATABLE(20261213);
-- pg_stat_* contient des estimations/cumuls depuis stats_reset, pas un profil d'import.
-- Réutilisation des pages après DELETE != restitution de fichiers au système.
ROLLBACK;
