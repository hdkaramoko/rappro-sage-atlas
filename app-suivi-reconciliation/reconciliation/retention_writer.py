"""Réduction partielle bornée, sans détachement et sans cascade."""

from time import monotonic

from django.apps import apps
from django.db import connection, transaction
from django.utils import timezone

from .retention_candidates import inventory_models, preconditions, safe_rows, sql_blockers
from .retention_gate import assert_exclusion, exclusive
from .retention_plan import DOMAIN_APPS, code_revision, domain_revision, target_identity
from .retention_receipt import verify_receipt
from .retention_service import read_report


def lock_tables():
    assert_exclusion()
    tables = sorted(
        {m._meta.db_table for m in apps.get_models() if m._meta.app_label in DOMAIN_APPS}
    )
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout='2s'")
        cursor.execute("SET LOCAL statement_timeout='20s'")
        cursor.execute(
            "LOCK TABLE "
            + ", ".join(connection.ops.quote_name(t) for t in tables)
            + " IN SHARE ROW EXCLUSIVE MODE"
        )
    if sql_blockers():
        raise ValueError("Relation SQL ou trigger d'inventaire non maîtrisé")


def revision(**kwargs):
    return domain_revision(deadline=monotonic() + 60, **kwargs)


def run(
    *,
    campaign_id,
    expected_plan,
    receipt,
    operator_id,
    resume=False,
    batch_size=100,
    max_batches=None,
):
    from accounts.models import User

    from .models import Campaign, CampaignReduction, ReductionBatch

    if not 1 <= batch_size <= 500 or (max_batches is not None and max_batches < 1):
        raise ValueError("Bornes de lots invalides")
    with exclusive():
        if not User.objects.filter(pk=operator_id, is_active=True, is_superuser=True).exists():
            raise ValueError("Opérateur actif habilité requis")
        operation = CampaignReduction.objects.filter(campaign_id=campaign_id).first()
        if operation:
            plan = operation.plan
            if expected_plan != plan["plan_sha256"] or operation.operator_id != operator_id:
                raise ValueError("Plan initial ou opérateur différent")
            if verify_receipt(receipt, plan) != operation.receipt_sha256:
                raise ValueError("Attestation différente de l'opération initiale")
            if operation.state == "DONE":
                return {"state": "DONE", "removed": operation.completed, "already_completed": True}
            if not resume:
                raise ValueError("Opération interrompue : --resume et plan initial requis")
        else:
            if resume:
                raise ValueError("Aucune opération à reprendre")
            plan = read_report(selected=campaign_id)["plan"]
            if plan["plan_sha256"] != expected_plan:
                raise ValueError("Plan périmé ; nouvelle simulation requise")
            if not plan["writer_ready"] or not plan["exact_deletion_scope"]:
                raise ValueError("Aucun périmètre sûr : " + ", ".join(plan["write_blockers"]))
            receipt_hash = verify_receipt(receipt, plan)
            with transaction.atomic():
                lock_tables()
                if revision() != plan["data_revision_sha256"]:
                    raise ValueError("Modification externe après sauvegarde")
                campaign = Campaign.all_objects.get(pk=campaign_id)
                if preconditions(campaign):
                    raise ValueError("Publication, maintenance ou consommateurs non conformes")
                campaign.inventory_state = "REDUCING"
                campaign.save(update_fields=["inventory_state"])
                operation = CampaignReduction.objects.create(
                    campaign=campaign,
                    operator_id=operator_id,
                    plan=plan,
                    expected_revision=revision(),
                    receipt_sha256=receipt_hash,
                )
                from projects.models import Project

                operation.projects.set(Project.objects.filter(code__in=plan["project_codes"]))
                if revision(protected_campaign=campaign_id) != plan["protected_revision_sha256"]:
                    raise ValueError("Initialisation incohérente : aucun retrait effectué")
        models = {model._meta.db_table: model for model in inventory_models()}
        batches = 0
        for scope in plan["exact_deletion_scope"]:
            table = scope["table"]
            if table not in models or scope["campaign_id"] != campaign_id:
                raise ValueError("Table ou périmètre hors liste positive")
            model = models[table]
            done = set(operation.completed.get(table, []))
            remaining = [row["pk"] for row in scope["identities"] if row["pk"] not in done]
            for offset in range(0, len(remaining), batch_size):
                with transaction.atomic():
                    lock_tables()
                    operation.refresh_from_db()
                    campaign = Campaign.all_objects.get(pk=campaign_id)
                    if preconditions(campaign) or revision() != operation.expected_revision:
                        raise ValueError(
                            "Révision externe ou précondition modifiée : arrêt sans nouveau retrait"
                        )
                    if (
                        code_revision() != plan["code_revision_sha256"]
                        or target_identity()["identity_sha256"] != plan["target"]["identity_sha256"]
                    ):
                        raise ValueError("Code ou cible modifié")
                    ids = remaining[offset : offset + batch_size]
                    eligible = set(
                        safe_rows(campaign, model, deadline=monotonic() + 60)
                        .filter(pk__in=ids)
                        .values_list("pk", flat=True)
                    )
                    if eligible != set(ids):
                        raise ValueError("Dépendance nouvelle ou ligne manquante")
                    # SQL ciblé : aucun Collector ORM ni signal/cascade collatérale.
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "DELETE FROM "
                            + connection.ops.quote_name(table)
                            + " WHERE campaign_id=%s AND id=ANY(%s)",
                            [campaign_id, ids],
                        )
                        if cursor.rowcount != len(ids):
                            raise ValueError("Effectif retiré différent du plan")
                        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
                    if (
                        revision(protected_campaign=campaign_id)
                        != plan["protected_revision_sha256"]
                    ):
                        raise ValueError("Altération d'un fait protégé : lot annulé")
                    done.update(ids)
                    operation.completed = {**operation.completed, table: sorted(done)}
                    operation.expected_revision = revision()
                    operation.save(update_fields=["completed", "expected_revision"])
                    ReductionBatch.objects.create(
                        operation=operation,
                        sequence=operation.batches.count() + 1,
                        table=table,
                        identities=ids,
                        revision_after=operation.expected_revision,
                    )
                batches += 1
                if max_batches is not None and batches >= max_batches:
                    return {"state": "RUNNING", "removed": operation.completed}
        with transaction.atomic():
            lock_tables()
            if (
                revision() != operation.expected_revision
                or revision(protected_campaign=campaign_id) != plan["protected_revision_sha256"]
            ):
                raise ValueError("Contrôle final incohérent")
            Campaign.all_objects.filter(pk=campaign_id).update(inventory_state="REDUCED")
            operation.state, operation.finished_at = "DONE", timezone.now()
            operation.expected_revision = revision()
            operation.save(update_fields=["state", "finished_at", "expected_revision"])
        return {"state": "DONE", "removed": operation.completed, "already_completed": False}
