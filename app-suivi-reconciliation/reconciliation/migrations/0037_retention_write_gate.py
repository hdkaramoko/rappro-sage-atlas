"""Garde des producteurs, y compris les commandes sans middleware, entre commits."""

from django.db import migrations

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

APPS = ("accounts", "projects", "reconciliation", "imports_app", "maintenance")


def tables(apps):
    return sorted(
        {
            model._meta.db_table
            for model in apps.get_models(include_auto_created=True)
            if model._meta.app_label in APPS
        }
    )


def install(apps, editor):
    if editor.connection.vendor != "postgresql":
        return
    editor.execute(
        "CREATE FUNCTION public.reconciliation_retention_gate() RETURNS trigger "
        "LANGUAGE plpgsql AS %s",
        [GATE_BODY],
    )
    for table in tables(apps):
        editor.execute(
            "CREATE TRIGGER retention_write_gate BEFORE INSERT OR UPDATE OR DELETE ON "
            + editor.quote_name(table)
            + " FOR EACH STATEMENT "
            "EXECUTE FUNCTION public.reconciliation_retention_gate()"
        )


def uninstall(apps, editor):
    if editor.connection.vendor != "postgresql":
        return
    for table in tables(apps):
        editor.execute("DROP TRIGGER retention_write_gate ON " + editor.quote_name(table))
    editor.execute("DROP FUNCTION public.reconciliation_retention_gate()")


class Migration(migrations.Migration):
    dependencies = [
        ("reconciliation", "0036_campaign_inventory_reduction"),
        ("imports_app", "0007_matchingjob_storage_retry"),
        ("maintenance", "0001_initial"),
    ]
    operations = [migrations.RunPython(install, uninstall)]
