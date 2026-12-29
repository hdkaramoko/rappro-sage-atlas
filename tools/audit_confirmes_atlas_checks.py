"""Derniers contrôles de population et d'affectation, sans mutation."""
exec((__import__('pathlib').Path(__file__).with_name('audit_confirmes_atlas.py')).read_text(encoding='utf-8').split('with transaction.atomic():')[0])
with transaction.atomic():
    with connection.cursor() as c:c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
    sqls={
      'frozen_population':("SELECT g.data->>'rule' AS rule,count(*) FROM reconciliation_campaignreview r JOIN reconciliation_campaigngroup g ON g.id=r.group_id WHERE r.campaign_id=4 GROUP BY 1",[]),
      'confirmed_snapshots':("SELECT l.id,r.source,r.decision,r.reasons,g.data->'piece_coherence' AS diagnostic FROM reconciliation_linereview l JOIN reconciliation_campaignreview r ON r.line_id=l.id AND r.campaign_id=4 JOIN reconciliation_campaigngroup g ON g.id=r.group_id WHERE l.campaign_id=4 AND g.data->>'rule'='MATCH_CONFIRMED_ATLAS'",[]),
      'other_block_control':("SELECT data FROM reconciliation_multiplecontrol WHERE campaign_id=4 AND project_code='24EDI0C192' AND data::text LIKE %s",['%NDF0126020497%']),
      'all_contributions':("SELECT c.line_id,c.amount,c.entries,l.state,l.validation_source,l.automatic_assignment,l.manual_assignment,m.project_code,m.key FROM reconciliation_controlcontribution c JOIN reconciliation_multiplecontrol m ON m.id=c.control_id JOIN reconciliation_linereview l ON l.id=c.line_id WHERE m.campaign_id=4",[]),
      'all_manual_allocations':("SELECT a.amount,a.active,l.active AS link_active,l.inventory_id,s.entry_ref,s.amount AS capacity FROM reconciliation_manualallocation a JOIN reconciliation_manualreconciliation l ON l.id=a.link_id JOIN reconciliation_campaignsageentry s ON s.id=a.entry_id WHERE s.campaign_id=4",[]),
      'similar_validated':("SELECT l.id,l.state,l.validation_source,l.automatic_assignment,l.manual_assignment,r.reasons,g.data->'piece_coherence' AS diagnostic FROM reconciliation_linereview l JOIN reconciliation_campaignreview r ON r.line_id=l.id AND r.campaign_id=4 JOIN reconciliation_campaigngroup g ON g.id=r.group_id JOIN reconciliation_reviewgroup v ON v.id=l.group_id WHERE l.campaign_id=4 AND v.rule='MATCH_CONFIRMED_ATLAS' AND l.state='VALIDATED'",[]),
    }
    for name,(sql,params) in sqls.items():write(name,query(sql,params))
    write('checks_sql',{k:{'sql':v[0],'parameters':v[1]} for k,v in sqls.items()})
    print('checks completed')
