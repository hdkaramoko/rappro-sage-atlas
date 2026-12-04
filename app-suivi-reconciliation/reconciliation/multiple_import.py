"""Validation du contrat v3 et report collectif des décisions, dans l'import atomique."""

from collections import defaultdict

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef
from reconciliation_contract import ODS, control_identity, digest, money, snapshot
from reconciliation_contract.ods_party import party_context

from .models import CampaignInventory, ControlContribution, MultipleControl


def validate_header(header):
    """Valide les unités et seuils d'un en-tête v3, sans écriture.

    Le seuil de contrôle reste indépendant du matching. La politique résiduelle
    optionnelle est strictement limitée aux deux règles reconnues ; son absence
    garde le repli historique. ValidationError si unité, règle ou seuil invalide.
    """
    from reconciliation_contract.matching_policy import rule_tolerance
    try:
        rule_tolerance("MATCH_BAP", header.get("matching_tolerances"))
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    if header.get("controls_available") is not True:
        raise ValidationError("Le contrat v3 exige les contrôles de multiples")
    if header.get("sage_amount_currency") != "EUR":
        raise ValidationError("Le contrat exige Charges (Dépenses) en euros")
    if header.get("amount_field") not in (None, "total_project_charges", "total_sage_charges"):
        raise ValidationError("Champ de comparaison Atlas inconnu")
    tolerance = money(header.get("tolerance"))
    if tolerance is None or tolerance < 0:
        raise ValidationError("Tolérance de contrôle invalide")


@party_context()
def import_control(campaign, data, *, inventory=None, previous_by_key=None, persist=True):
    """Vérifie les preuves/totaux contre l'inventaire et retourne le contrôle importé.

    Le BAP optionnel de présentation n'altère pas la comparaison financière.
    Les signatures restent celles du contenu réellement transmis. Les autres
    champs sont vérifiés intégralement ; ValidationError annule l'import parent.
    """
    if not isinstance(data, dict):
        raise ValidationError("Contrôle absent ou mal formé")
    try:
        identity, key = data["identity"], data["key"]
        if key != digest(identity) or identity["strategy"] not in ("STANDARD_BY_DOCUMENT", ODS):
            raise ValueError("Clé de contrôle invalide")
        if not isinstance(identity["parts"][0], str):
            raise ValueError("Projet invalide")
        if campaign.fiscal_year is not None and identity["parts"][1] != campaign.fiscal_year:
            raise ValueError("Contrôle hors exercice")
        expected = (
            inventory.get(key, [])
            if inventory is not None
            else list(
                campaign.inventory.filter(
                    control_key=key, present=True, data__bap_status="Comptabilisé"
                ).values_list("data", flat=True)
            )
        )
        # Les informations de validation ne modifient pas le contrat des preuves multiples.
        from reconciliation_contract.atlas_context import ATLAS_CONTEXT

        expected = [
            {k: v for k, v in row.items() if k not in (*ATLAS_CONTEXT.values(), "display_bap")} for row in expected
        ]
        comparable = [{k: v for k, v in row.items() if k != "display_bap"} for row in data["atlas"]]
        if sorted(expected, key=digest) != sorted(comparable, key=digest):
            raise ValueError("Composition Atlas du contrôle différente de l’inventaire")
        for entry in data["entries"]:
            if control_identity(entry, sage=True) != identity:
                raise ValueError("Écriture SAGE hors du contrôle")
            entry_identity = [
                entry[k]
                for k in (
                    "project_code",
                    "fiscal_year",
                    "document",
                    "journal",
                    "line",
                    "analytic_line",
                )
            ]
            if entry["ref"] != digest(entry_identity):
                raise ValueError("Référence SAGE non stable")
            if entry["identity_complete"] != all(v not in (None, "") for v in entry_identity):
                raise ValueError("Complétude de référence SAGE incohérente")
        computed = snapshot(
            identity,
            data["atlas"],
            data["entries"],
            amount_field=campaign.metadata.get("amount_field"),
            tolerance=campaign.metadata["tolerance"],
            reasons=data["reasons"],
        )
        if data != computed:
            raise ValueError("Signature, montants ou diagnostic du contrôle incohérents")
        if persist and campaign.controls.filter(key=key).exists():
            raise ValueError("Contrôle répété")
    except (KeyError, ValueError, TypeError, IndexError) as exc:
        raise ValidationError(f"Contrôle invalide : {exc}") from exc
    previous = (
        previous_by_key.get(key)
        if previous_by_key is not None
        else MultipleControl.objects.filter(campaign_id=campaign.previous_id, key=key).first()
    )
    control = MultipleControl(
        campaign=campaign,
        key=key,
        project_code=identity["parts"][0],
        strategy=identity["strategy"],
        status=data["status"],
        data=data,
    )
    if previous and previous.data["signature"] == data["signature"]:
        for field in ("state", "comment", "actor_id", "reviewed_at", "origin_id", "version"):
            setattr(control, field, getattr(previous, field))
    if persist:
        control.save()
    return control


def import_control_batch(campaign, payloads):
    """Valide et insère `payloads`, liste d'au plus 500 contrôles, pour la campagne.

    Charge Atlas et arbitrages par lot. Avec sage_inventory_v1, une lecture
    supplémentaire vérifie l'exhaustivité des preuves Sage contre la photographie.
    Lève ValidationError si composition, signature ou unicité incohérentes ;
    toutes les écritures appartiennent à la transaction d'import parente.
    """
    if any(not isinstance(data, dict) or not isinstance(data.get("key"), str) for data in payloads):
        raise ValidationError("Contrôle absent ou clé invalide")
    keys = [data["key"] for data in payloads]
    if len(keys) != len(set(keys)):
        raise ValidationError("Contrôle répété dans le lot")
    from reconciliation_contract.sage_inventory import CAPABILITY
    if CAPABILITY in campaign.metadata.get("capabilities", []):
        sage = defaultdict(list)
        excluded_keys = set()
        for key, raw in campaign.sage_inventory.filter(control_key__in=keys).values_list("control_key", "data").iterator(chunk_size=500):
            sage[key].append(raw["entry"])
            if not raw["eligible"]:
                excluded_keys.add(key)
        for data in payloads:
            if sorted(sage[data["key"]], key=digest) != sorted(data.get("entries", []), key=digest):
                raise ValidationError("Preuves du contrôle contradictoires avec l'inventaire Sage")
            if data["key"] in excluded_keys and "Type de pièce exclu des contrôles selon la politique de campagne" not in data.get("reasons", []):
                raise ValidationError("Contrôle Sage ne respectant pas la politique d'exclusion")
    inventory = defaultdict(list)
    for key, data in campaign.inventory.filter(
        control_key__in=keys, present=True, data__bap_status="Comptabilisé"
    ).values_list("control_key", "data"):
        inventory[key].append(data)
    previous = (
        {
            row.key: row
            for row in MultipleControl.objects.filter(
                campaign_id=campaign.previous_id, key__in=keys
            )
        }
        if campaign.previous_id
        else {}
    )
    records = [
        import_control(campaign, data, inventory=inventory, previous_by_key=previous, persist=False)
        for data in payloads
    ]
    try:
        with transaction.atomic():
            MultipleControl.objects.bulk_create(records, batch_size=500)
    except IntegrityError as exc:
        raise ValidationError("Contrôle répété dans la campagne") from exc


def finalize_controls(campaign, *, progress=None):
    """Reporte les validations par ensemble, sans priorité liée à l'ordre d'import.

    Une modification des preuves invalide d'abord les lignes concernées. Puis
    toutes les reprises candidates sont projetées ensemble : en cas de risque,
    toutes les revendications de la pièce sont à revoir, jamais « la dernière ».
    """
    from .campaigns import decision_record
    from .multiple_review import allocation_plan, context_for, diagnose_plan, stable_contributions
    from .review import effective, signature

    uncovered = CampaignInventory.objects.filter(
        campaign=campaign, present=True, data__bap_status="Comptabilisé"
    ).filter(~Exists(campaign.controls.filter(key=OuterRef("control_key"))))
    if uncovered.exists():
        raise ValidationError("Inventaire Comptabilisé non couvert par les contrôles")
    candidates = []
    rows = campaign.reviews.select_related(
        "line__transaction__project",
        "line__group",
        "line__updated_by",
        "line__validation_origin",
    ).defer("line__validation_origin__metadata").iterator(chunk_size=500)
    try:
        for number, frozen in enumerate(rows, 1):
            if progress and number % 500 == 0:
                progress("Report des validations examiné", number)
            line = frozen.line
            # The imported header is immutable. Reuse it instead of decoding
            # the same (potentially large) JSON once per carried candidate.
            if line.campaign_id == campaign.pk:
                line.campaign = campaign
            prior_context = line.multiple_context
            line.multiple_context = context_for(line)
            was_carried = frozen.comparison == "CARRIED"
            line.source_signature = (
                signature(line)
                if frozen.decision.get("current") and prior_context == line.multiple_context
                else ""
            )
            if was_carried and not line.source_signature:
                frozen.comparison = "CHANGED"
                frozen.reasons.append(
                    "Contrôle multiple ou références SAGE modifiés / nouvellement disponibles"
                )
            if line.source_signature and line.state == "VALIDATED":
                try:
                    plan = allocation_plan(line, effective(line), line.manual_assignment)
                    candidates.append((line, frozen, plan))
                    for control, amount, refs in plan:
                        ControlContribution.objects.create(
                            control=control, line=line, amount=amount, entries=refs
                        )
                except ValidationError as exc:
                    line.source_signature = ""
                    frozen.comparison = "CHANGED"
                    frozen.reasons.extend(exc.messages)
            line.save(update_fields=["multiple_context", "source_signature"])
            frozen.fingerprint = signature(line)
            frozen.decision = decision_record(line)
            frozen.save(update_fields=["fingerprint", "decision", "comparison", "reasons"])
    finally:
        # Fermer avant le rollback : CLOSE après rollback viserait un curseur disparu.
        rows.close()
    risky_keys = set()
    with stable_contributions():
        for line, _frozen, plan in candidates:
            diagnostic = diagnose_plan(line, plan, manual=bool(line.manual_assignment))
            previous = line.multiple_diagnostic
            accepted = (
                {d["key"]: set(d.get("shared_entries", [])) for d in previous.get("controls", [])}
                if previous.get("derogation")
                else {}
            )
            for d in diagnostic:
                if d["status"] in ("EXCESS", "UNKNOWN") or not set(
                    d.get("shared_entries", [])
                ).issubset(accepted.get(d["key"], set())):
                    risky_keys.add(d["key"])
    invalid = [
        (line, frozen)
        for line, frozen, plan in candidates
        if any(control.key in risky_keys for control, _, _ in plan)
    ]
    # Évaluer avant de retirer : sinon le premier refus rendrait le suivant acceptable.
    for line, frozen in invalid:
        ControlContribution.objects.filter(control__campaign=campaign, line=line).delete()
        line.source_signature = ""
        line.save(update_fields=["source_signature"])
        frozen.comparison = "CHANGED"
        frozen.reasons.append(
            "Reprise collective impossible : dépassement, preuve insuffisante ou écriture partagée"
        )
        frozen.decision = decision_record(line)
        frozen.save(update_fields=["comparison", "reasons", "decision"])
