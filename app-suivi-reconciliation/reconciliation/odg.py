"""Application des groupes initiaux et rejeu ODG ciblé, sous verrou campagne.

Seules les clés techniques d'indexation changent ; les JSON sources et décisions
humaines restent immuables. Les groupes n'impliquent aucune ventilation par ligne.
"""

from collections import defaultdict

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from reconciliation_contract import control_identity, digest
from reconciliation_contract.odg import POLICY, atlas_id, identifier, group_result, match_odg
from reconciliation_contract.ods_party import party_context
from reconciliation_contract.sage_inventory import CAPABILITY, consolidate

from .models import (Campaign, CampaignAction, CampaignGlobalControl, CampaignInventory,
                     CampaignSageEntry, ControlContribution, LineReview, ManualAllocation)


@party_context()
@transaction.atomic
def apply_odg_cascade(campaign, *, progress=None):
    """Applique une fois aux sources encore intactes, après les reprises manuelles.

    Travail borné à un projet ; indexation exacte sans fuzzy. La liste globale
    des codes Atlas (quelques milliers) définit les alias, comme l'expérimentation.
    Les campagnes closes et les calculs déjà activés ne sont jamais rejoués.
    Pour le contrat requis, réutilise le plan exporté si les entrées pertinentes
    sont identiques ; sinon rejoue la cascade entière du projet.
    """
    locked = Campaign.all_objects.select_for_update().get(pk=campaign.pk)
    campaign.metadata, campaign.is_current, campaign.published = locked.metadata, locked.is_current, locked.published
    if not campaign.is_current or not campaign.published:
        raise ValidationError("La cascade ODG exige une campagne courante publiée.")
    if CAPABILITY not in campaign.metadata.get("capabilities", []):
        return {"matched": 0, "reason": "Inventaire Sage indisponible"}
    if campaign.metadata.get("amount_field") != "total_sage_charges":
        return {"matched": 0, "reason": "La cascade ODG exige les charges Sage Atlas en euros"}
    if campaign.metadata.get("odg_policy") == POLICY:
        return campaign.metadata.get("odg_summary", {})
    population = campaign.inventory.filter(present=True, data__bap_status="Comptabilisé",
                                           data__sage_document_number__startswith="ODG")
    if not population.exists():
        return {"matched": 0, "reason": "Aucune ODG comptabilisée"}
    codes = {identifier(p) for p in population.values_list("data__sage_third_party_code", flat=True).distinct()}
    codes.discard("")
    projects = population.order_by("project_code").values_list("project_code", flat=True).distinct()
    from reconciliation_contract.odg_plan import CAPABILITY as PLAN_CAPABILITY, canonical_inputs
    planned = PLAN_CAPABILITY in campaign.metadata.get("capabilities", [])
    totals = {"matched": 0, "unmatched": 0, "protected": 0, "groups": 0,
              "exported_projects": 0, "replayed_projects": [],
              "rules": {f"ODG_R{r}": 0 for r in (1, 2, 3)}}
    campaign.metadata = {**campaign.metadata, "odg_policy": POLICY}
    campaign.save(update_fields=["metadata"])
    from .global_control import campaign_controls
    for number, project in enumerate(projects.iterator(chunk_size=100), 1):
        inventories = list(population.filter(project_code=project).select_related("adjustment", "inventory_match"))
        entries = list(campaign.sage_inventory.filter(project_code=project).filter(
            Q(document__startswith="ODG") | Q(data__entry__journal="ODG")).exclude(document__startswith="ODS"))
        if not inventories:
            continue
        # Même clé composite qu'une ODS/autre source : ne jamais modifier son contrôle.
        shared = set(campaign.inventory.filter(project_code=project, present=True).exclude(
            data__bap_status="Comptabilisé", data__sage_document_number__startswith="ODG").values_list("control_key", flat=True))
        shared.update(campaign.sage_inventory.filter(project_code=project).exclude(
            Q(document__startswith="ODG") | Q(data__entry__journal="ODG") & ~Q(document__startswith="ODS")
        ).values_list("control_key", flat=True))
        human = set(LineReview.objects.filter(campaign=campaign, validation_source="MANUAL", version__gt=0,
                    transaction__project__code=project).values_list("transaction__business_key", flat=True))
        human.update(CampaignAction.objects.filter(inventory__campaign=campaign,
                     inventory__project_code=project).values_list("inventory__business_key", flat=True))
        protected = {atlas_id(a.data) for a in inventories if a.business_version or a.business_key in human
                     or getattr(a, "adjustment", None) is not None or getattr(a, "inventory_match", None) is not None
                     or a.control_key in shared}
        reserved = set(ManualAllocation.objects.filter(link__inventory__campaign=campaign,
                       entry__project_code=project, active=True).values_list("entry__entry_ref", flat=True))
        for refs in ControlContribution.objects.filter(control__campaign=campaign,
                line__transaction__project__code=project).values_list("entries", flat=True):
            reserved.update(refs)
        reserved.update(e.entry_ref for e in entries if e.control_key in shared)
        protected_keys = {a.control_key for a in inventories if atlas_id(a.data) in protected}
        reserved.update(e.entry_ref for e in entries if e.control_key in protected_keys)
        if planned:
            plan = campaign.odg_plans.get(project_code=project).data
            inputs = canonical_inputs([a.data for a in inventories], [e.data for e in entries], codes, protected, reserved)
            if digest(inputs) == plan["inputs_sha256"]:
                result = plan["result"]
                totals["exported_projects"] += 1
            else:
                result = match_odg(inputs["atlas"], inputs["sage"], atlas_codes=codes,
                                   reserved_refs=reserved, protected_ids=protected)
                totals["replayed_projects"].append(project)
        else:
            result = match_odg([a.data for a in inventories], [e.data for e in entries],
                               atlas_codes=codes, reserved_refs=reserved, protected_ids=protected)
        by_a = {atlas_id(a.data): a for a in inventories}
        by_s = {e.entry_ref: e for e in entries}
        changed_a, changed_s, controls, old_keys = [], [], [], set()
        for group in result["matches"]:
            ai = [by_a[tuple(v)] for v in group["atlas_ids"]]
            sj = [by_s[ref] for ref in group["sage_refs"]]
            old_keys.update(a.control_key for a in ai)
            old_keys.update(e.control_key for e in sj)
            for a in ai:
                a.control_key = group["key"]
            for e in sj:
                e.control_key = group["key"]
            changed_a.extend(ai)
            changed_s.extend(sj)
            data = group_result(group, [a.data for a in ai], [e.data for e in sj])
            if not data["auto_validated"]:
                raise ValidationError("Groupe ODG non admissible : " + "; ".join(data["reasons"]))
            controls.append(CampaignGlobalControl(campaign=campaign, key=group["key"], project_code=project,
                            state=data["state"], current_state=data["state"], has_pending=False, data=data,
                            odg_rule=group["rule"], odg_retired=False))
            totals["rules"][group["rule"]] += len(ai)
        CampaignInventory.objects.bulk_update(changed_a, ["control_key"], batch_size=500)
        CampaignSageEntry.objects.bulk_update(changed_s, ["control_key"], batch_size=500)
        CampaignGlobalControl.objects.bulk_create(controls, batch_size=500)
        old_controls = {c.key: c for c in campaign.global_controls.filter(key__in=old_keys)}
        updates = []
        for data in campaign_controls(campaign, keys=sorted(old_keys)):
            control = old_controls.get(data["key"])
            if control is None:
                continue
            control.current_data, control.current_state = data, data["state"]
            control.odg_retired = data.get("odg_retired", False)
            control.odg_rule = data.get("odg", {}).get("rule") if data.get("auto_validated") else None
            if control.odg_retired:
                control.has_pending = False
                control.sage_incomplete_count = 0
            control.current_version += 1
            control.current_updated_at = timezone.now()
            updates.append(control)
        CampaignGlobalControl.objects.bulk_update(updates,
            ["current_data", "current_state", "current_version", "current_updated_at", "odg_retired",
             "odg_rule", "has_pending", "sage_incomplete_count"], batch_size=500)
        totals["matched"] += sum(s["matched"] for s in result["stages"])
        totals["unmatched"] += len(result["unmatched"])
        totals["protected"] += len(result["protected"])
        totals["groups"] += len(controls)
        # Le nouveau parcours ne crée que les contrôles effectifs. Les contrôles
        # sources nécessaires aux décisions reprises sont créés par recalculate.
        if planned:
            from .business import recalculate
            consumed_a, consumed_s = {a.pk for a in changed_a}, {e.pk for e in changed_s}
            residual_keys = {a.control_key for a in inventories if a.pk not in consumed_a}
            residual_keys.update(e.control_key for e in entries if e.pk not in consumed_s)
            recalculate(campaign, residual_keys)
        # Les traces résiduelles restent consultables dans les contrôles sources.
        remaining = defaultdict(list)
        unmatched = {tuple(v) for v in result["unmatched"]}
        for item in result["trace"]:
            a = by_a[tuple(item["atlas_id"])]
            if atlas_id(a.data) in unmatched:
                remaining[a.control_key].append(item)
        for key, trace in remaining.items():
            control = old_controls.get(key) or campaign.global_controls.filter(key=key).first()
            if control:
                data = dict(control.current_data or control.data)
                data.pop("signature", None)
                data["odg_trace"] = trace
                data["auto_validated"] = False
                data["signature"] = digest(data)
                control.current_data = data
                control.save(update_fields=["current_data"])
        if progress and number % 25 == 0:
            progress("Cascade ODG préparée", totals["matched"])
    campaign.metadata = {**campaign.metadata, "odg_summary": totals}
    campaign.save(update_fields=["metadata"])
    return totals


@party_context()
def release_groups(campaign, keys):
    """Une action humaine libère le groupe entier ; aucune réactivation implicite."""
    expanded = set(keys)
    for control in campaign.global_controls.select_for_update().filter(key__in=keys, data__odg__policy=POLICY):
        if (control.current_data or {}).get("odg_released"):
            continue
        inventories = list(campaign.inventory.filter(control_key=control.key))
        entries = list(campaign.sage_inventory.filter(control_key=control.key))
        for inventory in inventories:
            inventory.control_key = digest(control_identity(inventory.data))
            expanded.add(inventory.control_key)
        for entry in entries:
            entry.control_key = entry.data["control_key"]
            expanded.add(entry.control_key)
        CampaignInventory.objects.bulk_update(inventories, ["control_key"], batch_size=500)
        CampaignSageEntry.objects.bulk_update(entries, ["control_key"], batch_size=500)
        data = consolidate(control.data["identity"], [], [], [], amount_field="total_sage_charges", tolerance="0.01")
        data.pop("signature")
        data.update(odg_released=True, odg_retired=True, auto_validated=False)
        data["signature"] = digest(data)
        control.current_data = data
        control.current_version += 1
        control.current_updated_at = timezone.now()
        control.save(update_fields=["current_data", "current_version", "current_updated_at"])
    return expanded
