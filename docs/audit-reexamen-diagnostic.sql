-- Copies PostgreSQL exclusivement. Chaque résultat est lu dans un instantané cohérent.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '120s';

-- diagnostic: decisions
SELECT c.id campaign_id, l.validation_source, l.state,
       r.decision->>'current' frozen_current, l.source_signature='' signature_empty, count(*) n
FROM reconciliation_campaign c
JOIN reconciliation_linereview l ON l.campaign_id=c.id
LEFT JOIN reconciliation_campaignreview r ON r.campaign_id=c.id AND r.line_id=l.id
WHERE c.is_current AND c.published
GROUP BY 1,2,3,4,5 ORDER BY 1,2,3,4,5;

-- diagnostic: queue
WITH pending AS (
 SELECT a.inventory_id FROM reconciliation_campaignaction a
 WHERE a.kind='CARRY_PENDING' AND NOT EXISTS (
  SELECT 1 FROM reconciliation_campaignaction b
  WHERE b.inventory_id=a.inventory_id AND b.kind='CARRY_RESOLVED' AND b.id>a.id)
), flagged AS (
 SELECT i.id, EXISTS(SELECT 1 FROM pending p WHERE p.inventory_id=i.id) carry,
 EXISTS(SELECT 1 FROM reconciliation_campaignreview r
  JOIN reconciliation_linereview l ON l.id=r.line_id
  JOIN reconciliation_reconciliationtransaction t ON t.id=l.transaction_id
  WHERE r.campaign_id=i.campaign_id AND t.business_key=i.business_key
  AND r.decision->>'current'='false' AND (r.decision->>'version')::integer>0
  AND r.decision->>'state' IN ('VALIDATED','REJECTED')) stale
 FROM reconciliation_campaigninventory i
 JOIN reconciliation_campaign c ON c.id=i.campaign_id WHERE c.is_current AND c.published
)
SELECT count(*) FILTER(WHERE carry OR stale) total_reexamens,
 count(*) FILTER(WHERE carry) pending_carry,
 count(*) FILTER(WHERE stale) stale_decisions,
 count(*) FILTER(WHERE carry AND stale) overlap FROM flagged;

-- diagnostic: stale_cases
SELECT t.business_key,l.id line_id,l.validation_source,l.state,l.version,
       r.comparison,r.reasons,r.decision->>'current' frozen_current,l.source_signature
FROM reconciliation_campaign c
JOIN reconciliation_campaignreview r ON r.campaign_id=c.id
JOIN reconciliation_linereview l ON l.id=r.line_id
JOIN reconciliation_reconciliationtransaction t ON t.id=l.transaction_id
WHERE c.is_current AND c.published AND r.decision->>'current'='false'
 AND r.decision->>'state' IN ('VALIDATED','REJECTED') AND (r.decision->>'version')::integer>0
ORDER BY t.business_key;

-- diagnostic: contributions
-- Une contribution d'une campagne close n'est pas une réservation de la campagne courante.
SELECT c.id campaign_id,c.is_current,c.published,count(*) contributions,
 count(*) FILTER(WHERE r.decision->>'current' IS DISTINCT FROM 'true'
   OR r.decision->>'state'<>'VALIDATED') frozen_inactive
FROM reconciliation_controlcontribution x
JOIN reconciliation_multiplecontrol mc ON mc.id=x.control_id
JOIN reconciliation_campaign c ON c.id=mc.campaign_id
LEFT JOIN reconciliation_campaignreview r ON r.line_id=x.line_id AND r.campaign_id=c.id
GROUP BY 1,2,3 ORDER BY 1;

-- diagnostic: manual_allocations
SELECT c.id campaign_id,c.is_current,a.active allocation_active,m.active link_active,
 count(*) n,count(*) FILTER(WHERE COALESCE(adj.version,0)<>m.adjustment_version) version_diff
FROM reconciliation_manualallocation a
JOIN reconciliation_manualreconciliation m ON m.id=a.link_id
JOIN reconciliation_campaigninventory i ON i.id=m.inventory_id
LEFT JOIN reconciliation_atlasadjustment adj ON adj.inventory_id=i.id
JOIN reconciliation_campaign c ON c.id=i.campaign_id
GROUP BY 1,2,3,4 ORDER BY 1,2,3,4;

-- diagnostic: stale_ref_owners
-- Recherche de vrais propriétaires courants des références utilisées par les décisions obsolètes.
WITH stale_refs AS (
 SELECT c.id campaign_id,t.business_key,r.line_id,e.raw->>'entry_ref' ref
 FROM reconciliation_campaign c JOIN reconciliation_campaignreview r ON r.campaign_id=c.id
 JOIN reconciliation_linereview l ON l.id=r.line_id
 JOIN reconciliation_reconciliationtransaction t ON t.id=l.transaction_id
 JOIN reconciliation_campaigngroup g ON g.id=r.group_id
 CROSS JOIN LATERAL jsonb_array_elements(g.data->'evidence') candidate
 CROSS JOIN LATERAL jsonb_array_elements(candidate->'rows') e(raw)
 WHERE c.is_current AND c.published AND r.decision->>'state'='VALIDATED'
 AND r.decision->>'current'='false'
)
SELECT s.business_key,s.ref,
 (SELECT count(*) FROM reconciliation_controlcontribution x
  JOIN reconciliation_multiplecontrol mc ON mc.id=x.control_id
  WHERE mc.campaign_id=s.campaign_id AND x.line_id<>s.line_id AND x.entries ? s.ref) other_contributions,
 (SELECT count(*) FROM reconciliation_manualallocation a
  JOIN reconciliation_campaignsageentry e ON e.id=a.entry_id
  WHERE e.campaign_id=s.campaign_id AND e.entry_ref=s.ref AND a.active) manual_owners
FROM stale_refs s ORDER BY 1,2;

-- diagnostic: pending_reasons
SELECT a.after->'reasons' reasons,count(DISTINCT a.inventory_id) n
FROM reconciliation_campaignaction a
JOIN reconciliation_campaigninventory i ON i.id=a.inventory_id
JOIN reconciliation_campaign c ON c.id=i.campaign_id
WHERE c.is_current AND c.published AND a.kind='CARRY_PENDING'
AND NOT EXISTS(SELECT 1 FROM reconciliation_campaignaction b
 WHERE b.inventory_id=a.inventory_id AND b.kind='CARRY_RESOLVED' AND b.id>a.id)
GROUP BY 1 ORDER BY 2 DESC;

-- diagnostic: competitor
SELECT c.id campaign_id,i.business_key,i.present,i.data
FROM reconciliation_campaigninventory i JOIN reconciliation_campaign c ON c.id=i.campaign_id
WHERE i.business_key IN ('20GDH0C171::2026::1892991','20GDH0C171::2026::1484392')
ORDER BY c.id,i.business_key;

ROLLBACK;
