"""Contrôles après publication, uniquement en lecture sur la recette locale."""

import json

import recipe_global_controls_import as recipe
from django.db import connection, transaction
from django.db.models import Count
from imports_app.models import MatchingJob
from reconciliation.models import Campaign
from reconciliation_contract import digest, money


def main():
    reference = json.loads((recipe.ROOT / "docs/global_controls_recipe.json").read_text(encoding="utf-8"))
    job = MatchingJob.objects.get(pk=reference["job_id"])
    campaign = Campaign.all_objects.get(job=job)
    assert job.state == "SUCCESS" and campaign.published and campaign.is_current
    result = {"job_id": str(job.pk), "campaign_id": campaign.pk, "read_only": True, "checks": {}}
    checks = result["checks"]
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cursor.execute("SET LOCAL statement_timeout='5min'")
        checks["single_current_campaign"] = list(Campaign.objects.filter(is_current=True).values_list("pk", flat=True)) == [campaign.pk]
        checks["staging_reused"] = job.committed_batches == reference["resume_checkpoint"]["committed_batches"]
        result["volumes"] = {"atlas_present": campaign.inventory.filter(present=True).count(),
            "atlas_absent": campaign.inventory.filter(present=False).count(), "sage": campaign.sage_inventory.count(),
            "global_controls": campaign.global_controls.count(), "reviews": campaign.reviews.count()}
        checks["source_volumes"] = (result["volumes"]["atlas_present"] == reference["footer"]["inventory_count"]
            and result["volumes"]["sage"] == reference["footer"]["sage_inventory_count"])
        for label, relation, key in (
            ("atlas", "campaigninventory", "business_key"), ("sage", "campaignsageentry", "record_id"),
            ("global", "campaignglobalcontrol", "key"), ("reviews", "campaignreview", "line_id"),
        ):
            cursor.execute(f"SELECT count(*)-count(DISTINCT {key}) FROM reconciliation_{relation} WHERE campaign_id=%s", [campaign.pk])
            checks["unique_" + label] = cursor.fetchone()[0] == 0
        errors, signed = [], 0
        for key, initial, current, state in campaign.global_controls.values_list(
            "key", "data", "current_data", "current_state").iterator(chunk_size=100):
            for name, data in (("initial", initial), ("current", current)):
                if data is None:
                    continue
                signed += 1
                signature = data.get("signature")
                if not signature or signature != digest({k: v for k, v in data.items() if k != "signature"}):
                    errors.append({"key": key, "kind": name})
            if state != (current or initial).get("state"):
                errors.append({"key": key, "kind": "state_projection"})
        result["signatures_checked"] = signed
        result["signature_errors"] = errors[:20]
        checks["signatures_and_states"] = not errors
        cursor.execute("""SELECT count(*) FROM reconciliation_reviewevent e
            JOIN reconciliation_linereview l ON l.id=e.line_id
            WHERE e.campaign_id=%s AND e.snapshot->>'matching_decision'='INTERCAMPAIGN_CARRY'
            AND (e.snapshot->>'origin_actor')::bigint IS DISTINCT FROM l.updated_by_id""", [campaign.pk])
        result["carried_author_mismatches"] = cursor.fetchone()[0]
        checks["carried_authors"] = result["carried_author_mismatches"] == 0
        cursor.execute("""SELECT count(*) FROM reconciliation_campaignaction a
            JOIN reconciliation_campaigninventory i ON i.id=a.inventory_id
            JOIN reconciliation_reconciliationtransaction t ON t.business_key=i.business_key
            JOIN reconciliation_campaignreview r ON r.line_id=(SELECT l.id FROM reconciliation_linereview l WHERE l.transaction_id=t.id)
                AND r.campaign_id=i.campaign_id
            WHERE i.campaign_id=%s AND a.after->'validation_carried'='true'::jsonb
            AND nullif(a.before#>>'{decision,validated_at}','') IS NOT NULL
            AND (a.before#>>'{decision,validated_at}')::timestamptz IS DISTINCT FROM
                nullif(r.decision->>'validated_at','')::timestamptz""", [campaign.pk])
        checks["carried_validation_dates"] = cursor.fetchone()[0] == 0
        cursor.execute("""SELECT count(*) FROM reconciliation_manualallocation a
            JOIN reconciliation_manualreconciliation l ON l.id=a.link_id
            JOIN reconciliation_campaigninventory i ON i.id=l.inventory_id
            JOIN reconciliation_campaignsageentry s ON s.id=a.entry_id
            WHERE i.campaign_id=%s AND l.active AND a.active AND s.campaign_id<>i.campaign_id""", [campaign.pk])
        checks["allocation_campaigns"] = cursor.fetchone()[0] == 0
        cursor.execute("""SELECT count(*) FROM (
            SELECT l.id FROM reconciliation_manualreconciliation l
            JOIN reconciliation_campaigninventory i ON i.id=l.inventory_id
            LEFT JOIN reconciliation_manualallocation a ON a.link_id=l.id AND a.active
            WHERE i.campaign_id=%s AND l.active GROUP BY l.id,l.amount
            HAVING abs(coalesce(sum(a.amount),0)-l.amount)>%s) invalid""", [campaign.pk, money(campaign.metadata["tolerance"])])
        checks["manual_allocations_totals"] = cursor.fetchone()[0] == 0
        cursor.execute("""SELECT count(*) FROM reconciliation_campaignglobalcontrol g WHERE g.campaign_id=%s
            AND g.has_pending IS DISTINCT FROM EXISTS(SELECT 1 FROM reconciliation_reviewcontrolcontext c
            WHERE c.campaign_id=g.campaign_id AND c.project_code=g.project_code AND c.key=g.key AND c.pending)""", [campaign.pk])
        checks["pending_control_projection"] = cursor.fetchone()[0] == 0
        result["review_outcomes"] = list(campaign.reviews.values("comparison", "decision__state", "decision__validation_source").annotate(count=Count("pk")))
        result["control_states"] = list(campaign.global_controls.values("current_state", "has_pending").annotate(count=Count("pk")))
        from reconciliation.reexamination import unresolved_events
        pending = unresolved_events().filter(inventory__campaign=campaign)
        result["pending_reexaminations"] = pending.count()
        checks["pending_reexaminations_have_reasons"] = not pending.filter(after__reasons=[]).exists()
        cursor.execute("""SELECT count(*) FROM (
            SELECT c.line_id FROM reconciliation_controlcontribution c
            JOIN reconciliation_multiplecontrol m ON m.id=c.control_id
            JOIN reconciliation_campaignreview r ON r.line_id=c.line_id AND r.campaign_id=m.campaign_id
            WHERE m.campaign_id=%s AND r.decision->>'state'='VALIDATED' AND r.decision->'current'='true'::jsonb
            GROUP BY c.line_id,r.decision
            HAVING sum(c.amount) IS DISTINCT FROM (r.decision#>>'{effective,amount}')::numeric) invalid""", [campaign.pk])
        checks["validated_contributions_totals"] = cursor.fetchone()[0] == 0
    result["all_passed"] = all(checks.values())
    (recipe.ROOT / "docs/global_controls_recipe_invariants.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(json.dumps({"all_passed": result["all_passed"], "checks": checks, "volumes": result["volumes"]}))
    assert result["all_passed"], "Examiner les contrôles en échec avant toute nouvelle tentative"


if __name__ == "__main__":
    main()
