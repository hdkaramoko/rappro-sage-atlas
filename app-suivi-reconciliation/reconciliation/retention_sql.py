"""Corps vérifiable du garde d'écriture PostgreSQL, sans modification des FK."""

GATE_BODY = """
BEGIN
  IF NOT pg_try_advisory_xact_lock_shared(734129828) THEN
    RAISE EXCEPTION 'Maintenance de conservation en cours' USING ERRCODE='55P03';
  END IF;
  IF EXISTS (SELECT 1 FROM public.reconciliation_campaignreduction WHERE state='RUNNING')
     AND (SELECT count(DISTINCT objid) FROM pg_locks WHERE locktype='advisory'
          AND pid=pg_backend_pid() AND classid=0 AND granted AND mode='ExclusiveLock'
          AND objid IN (734129826,734129827,734129828)) <> 3 THEN
    RAISE EXCEPTION 'Reduction interrompue, reprise operateur requise' USING ERRCODE='55P03';
  END IF;
  RETURN NULL;
END;
"""
