"""Présentation du réexamen ; lectures seules, aucune réparation de l'historique."""

from decimal import Decimal

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from reconciliation_contract import money

from . import business

REASON_MESSAGES = (
    (
        ("Écriture Sage absente, modifiée, exclue ou ambiguë.",),
        "L’écriture Sage précédente est absente, modifiée "
        "ou ne peut pas être identifiée avec certitude.",
    ),
    (
        (
            "Écriture Sage déjà affectée dans la nouvelle campagne.",
            "Plusieurs décisions revendiquent la même écriture Sage.",
        ),
        "L’écriture Sage précédente est déjà utilisée ou demandée par un autre rapprochement.",
    ),
    (
        ("Capacité Sage insuffisante ou contrôle courant ambigu.",),
        "Les contrôles de cette campagne ne permettent pas de reconduire automatiquement "
        "le rapprochement. Vérifiez les écritures et les montants disponibles.",
    ),
    (
        (
            "Affectations historiques absentes ou non démontrées.",
            "Répartition historique incompatible avec le montant de la décision.",
            "Preuve Sage incompatible avec les contrôles courants.",
            "Répartition Sage modifiée entre plusieurs pièces.",
        ),
        "La correspondance Sage précédente ne peut pas être reconduite automatiquement. "
        "Recherchez une correspondance actuelle.",
    ),
    (
        (
            "Auteur de correction inactif ou hors portefeuille courant.",
            "Auteur de validation inactif ou hors portefeuille courant.",
            "Auteur du rapprochement inactif ou hors portefeuille courant.",
        ),
        "La décision précédente nécessite une nouvelle validation "
        "par une personne habilitée sur ce projet.",
    ),
)
FALLBACK = "Le rapprochement précédent doit être vérifié dans cette campagne avant d’être confirmé."


def resolution_error(error):
    """Traduit les refus techniques, tout en conservant les erreurs de saisie."""
    messages = []
    for message in error.messages:
        if "déjà affectée" in message.lower():
            message = "Cette écriture Sage est déjà utilisée. Choisissez une écriture disponible."
        elif any(term in message.lower() for term in ("capacité", "preuve", "démontrée")):
            message = (
                "Le rapprochement ne peut pas être confirmé avec ces écritures Sage. "
                "Vérifiez leur disponibilité et les montants à rapprocher."
            )
        messages.append(message)
    return ValidationError(messages)


def previous_preview(inventory, pending, user, form):
    """Même plan et diagnostics que la confirmation ; ne réserve aucune écriture."""
    from .multiple_review import diagnose_plan
    from .reexamination_resolution import _previous_plan

    unavailable = (
        "La validation précédente ne peut pas être reprise. "
        "Modifiez le rapprochement ou laissez la ligne non rapprochée."
    )
    if "PREVIOUS" not in dict(form.fields["review_action"].choices):
        return {"available": False, "message": unavailable}
    try:
        line, decision, plans, entries, amounts = _previous_plan(inventory, pending, user)
        if amounts is not None:
            summary = business.selection_summary(inventory, user, amounts, amounts=amounts)
            # L'écart Atlas est évalué sur le montant qui serait repris, ci-dessous.
            if any("contrôle" in alert for alert in summary["alerts"]):
                raise ValidationError(unavailable)
            business._assert_capacity(inventory.campaign, {e[0].key for e in plans if e[0]})
            from collections import defaultdict

            from django.db.models import Sum

            from .models import ControlContribution

            totals = defaultdict(Decimal)
            for control, amount, _ in plans:
                if control is None:
                    raise ValidationError(unavailable)
                totals[control.key] += amount
            own = dict(
                ControlContribution.objects.filter(control__campaign=inventory.campaign, line=line)
                .values("control__key")
                .annotate(total=Sum("amount"))
                .values_list("control__key", "total")
            )
            for control in inventory.campaign.global_controls.filter(key__in=totals):
                data = control.current_data or control.data
                a, sent, sage = (
                    money(data.get(k))
                    for k in ("accounted_total", "confirmed_sent_total", "sage_total")
                )
                if None in (a, sent, sage) or abs(
                    a + sent - own.get(control.key, Decimal(0)) + totals[control.key]
                ) > abs(sage) + money(inventory.campaign.metadata.get("tolerance", "0.01")):
                    raise ValidationError(unavailable)
        elif any(
            d["status"] not in ("BALANCED", "SHORTFALL") or d["shared_entries"]
            for d in diagnose_plan(line, plans, manual=True)
        ):
            raise ValidationError(unavailable)
        prior_adjustment = pending.after.get("adjustment") or {}
        retained = (
            Decimal(0)
            if prior_adjustment.get("reason") == "DUPLICATE"
            else money(prior_adjustment.get("amount"))
        )
        if retained is None:
            retained = business.source_amount(inventory)
        total = sum((p[1] for p in plans), Decimal(0))
        if prior_adjustment.get("reason") == "DUPLICATE" or (
            prior_adjustment and retained != money(decision.get("effective", {}).get("amount"))
        ):
            raise ValidationError(unavailable)
        if amounts is not None and (
            retained is None
            or abs(retained - total) > money(inventory.campaign.metadata.get("tolerance", "0.01"))
        ):
            raise ValidationError(unavailable)
        return {
            "available": True,
            "retained": retained,
            "sage_total": total,
            "gap": retained - total if retained is not None else None,
            "entries": entries,
        }
    except (ValidationError, PermissionDenied, ObjectDoesNotExist):
        return {"available": False, "message": unavailable}


def presentation(inventory, pending, user, form, history_visible, confirmed, line):
    if not pending:
        return {}
    result = {"message": FALLBACK, "rows": [], "previous": {"available": False}}
    if not history_visible:
        result["previous"]["message"] = (
            "La décision précédente appartient à un projet auquel vous n’avez pas accès."
        )
        return result
    old = pending.after.get("source", {})
    current = inventory.data
    from .carry_compatibility import IDENTITY, REVIEW_FIELDS

    amount_fields = {"total_project_charges", "total_sage_charges"}

    def equal(field):
        a, b = old.get(field), current.get(field)
        return money(a) == money(b) if field in amount_fields else (a or "") == (b or "")

    unchanged = all(equal(f) for f in (*IDENTITY, *REVIEW_FIELDS))
    result["source_message"] = (
        "Données Atlas inchangées — Les informations sources sont identiques "
        "à celles de la précédente campagne."
        if unchanged
        else "Données Atlas modifiées — Vérifiez les changements de la source "
        "depuis la précédente campagne."
    )
    reasons = set(pending.after.get("reasons", []))
    result["message"] = next(
        (message for codes, message in REASON_MESSAGES if reasons.intersection(codes)), FALLBACK
    )
    for label, field in (
        ("Statut Atlas", "bap_status"),
        ("Charges projet", "total_project_charges"),
        ("Charges Sage dans Atlas", "total_sage_charges"),
    ):
        result["rows"].append(
            {
                "label": label,
                "before": old.get(field),
                "after": current.get(field),
                "money": field in amount_fields,
                "changed": not equal(field),
            }
        )
    prior_adjustment = pending.after.get("adjustment") or {}
    before = (
        Decimal(0)
        if prior_adjustment.get("reason") == "DUPLICATE"
        else money(prior_adjustment.get("amount"))
    )
    adjustment = getattr(inventory, "adjustment", None)
    after = (
        (Decimal(0) if adjustment.reason == "DUPLICATE" else adjustment.amount)
        if adjustment and adjustment.active
        else None
    )
    # Une correction égale à la source reste un montant retenu, pas une variation financière.
    from .models import CampaignInventory

    origin = (
        CampaignInventory.objects.select_related("campaign")
        .filter(pk=pending.after.get("origin_inventory"))
        .first()
    )
    prior_source = business.source_amount(origin) if origin else None
    current_source = business.source_amount(inventory)
    before_correction = (
        before if before != prior_source or prior_adjustment.get("reason") == "DUPLICATE" else None
    )
    after_correction = (
        after
        if after != current_source
        or adjustment
        and adjustment.active
        and adjustment.reason == "DUPLICATE"
        else None
    )
    result["correction"] = {
        "before": before_correction,
        "after": after_correction,
        "changed": before_correction != after_correction,
    }
    result["retained"] = {
        "before": before if before is not None else prior_source,
        "after": business.retained_amount(inventory),
    }
    decision = pending.after.get("decision") or {}
    result["sage_before"] = money(decision.get("effective", {}).get("amount"))
    from .review import effective

    result["sage_after"] = money(effective(line).get("amount")) if confirmed and line else None
    link = getattr(inventory, "inventory_match", None)
    if confirmed and not line and link and link.active:
        result["sage_after"] = link.amount
    result["sage_changed"] = result["sage_before"] != result["sage_after"]
    result["actor"] = decision.get("actor") or (
        "Validation automatique par l’application"
        if decision.get("validation_source") == "AUTO"
        else "Auteur non renseigné"
    )
    value = decision.get("validated_at") or decision.get("updated_at")
    try:
        parsed = parse_datetime(value) if value else None
    except (ValueError, TypeError):
        parsed = None
    result["validated_at"] = (
        timezone.localtime(parsed) if parsed and timezone.is_aware(parsed) else parsed
    )
    result["previous"] = previous_preview(inventory, pending, user, form)
    return result
