-- A executer separement sur chaque cible ; aucune maintenance ni contenu metier.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '15s';
SET LOCAL lock_timeout = '2s';
SELECT version(), current_setting('server_version_num') AS server_version_num;
SELECT stats_reset FROM pg_stat_database WHERE datname = current_database();
SELECT s.schemaname, s.relname, s.n_live_tup, s.n_dead_tup,
       s.last_analyze, s.last_autoanalyze,
       pg_has_role(c.relowner, 'USAGE') AS owner_role_available,
       pg_table_is_visible(c.oid) AS visible_in_search_path
FROM pg_stat_user_tables s JOIN pg_class c ON c.oid = s.relid
WHERE s.relname IN ('reconciliation_campaigninventory', 'reconciliation_multiplecontrol');
-- Droits MAINTAIN selon version : verifier avec l'exploitant, sans ANALYZE ici.
EXPLAIN (FORMAT JSON, SETTINGS)
SELECT 1 FROM reconciliation_campaigninventory i
WHERE i.campaign_id = (SELECT id FROM reconciliation_campaign WHERE is_current AND published)
  AND i.present AND (i.data -> 'bap_status') = '"Comptabilisé"'::jsonb
  AND NOT EXISTS (
    SELECT 1 FROM reconciliation_multiplecontrol c
    WHERE c.campaign_id = i.campaign_id AND c.key = i.control_key
  ) LIMIT 1;
ROLLBACK;
