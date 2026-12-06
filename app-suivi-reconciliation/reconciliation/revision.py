"""Réouverture explicitement motivée d'une décision, via les services existants."""

from django import forms
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from imports_app.resumable import publication_lock

from .models import Campaign, LineReview, ReconciliationTransaction, ReviewGroup
from .review import decide


def revision_correction(line):
    """Correction AMOUNT révisable dans le seul nouveau périmètre Envoyé standard."""
    from reconciliation_contract import STANDARD, control_identity, is_ods

    from .models import CampaignInventory
    from .multiple_review import candidates_for
    if line.transaction.bap_status != "Envoyé SAGE" or not line.campaign_id:
        return None
    inventory = CampaignInventory.objects.filter(campaign_id=line.campaign_id, present=True,
        business_key=line.transaction.business_key, adjustment__active=True,
        adjustment__reason="AMOUNT").select_related("campaign", "adjustment").first()
    if (inventory is None or is_ods(inventory.data.get("sage_document_number", ""))
            or any(control_identity(entry, sage=True)["strategy"] != STANDARD
                   for entry in candidates_for(line).values())):
        return None
    return inventory


class RevisionForm(forms.Form):
    """Confirmation de révision : motif requis, versions et signature cachées.

    La saisie seule ne modifie rien ; reopen_review revérifie droits, campagne,
    état et fraîcheur. Le bouton explicite soumet le motif obligatoire ; aucune
    case supplémentaire n'est exigée. Aucun effet de bord à la validation du formulaire.
    """
    version = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    group_version = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    source = forms.CharField(widget=forms.HiddenInput)
    comment = forms.CharField(label="Pourquoi réviser ce rapprochement ?", max_length=2000,
                              widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, corrected=False, **kwargs):
        super().__init__(*args, **kwargs)
        if corrected:
            self.fields["correction_action"] = forms.ChoiceField(
                label="Montant Atlas après révision", required=False,
                choices=[("KEEP", "Conserver le montant corrigé"),
                         ("SOURCE", "Revenir au montant Atlas source")],
                initial="KEEP", widget=forms.RadioSelect)


@transaction.atomic
@publication_lock(business_write=True)
def reopen_review(pk, user, *, version, group_version, source, comment, correction_action="KEEP"):
    """Annule une validation AUTO ou MANUAL sans toucher aux sources ni à l'historique.

    Verrous campagne/groupe/ligne et versions recontrôlés avant decide(DRAFT).
    Les hooks Lot 2 libèrent les allocations, auditent et recalculent les seules
    cibles affectées. L'ancien état et son origine sont conservés dans ReviewEvent.
    PermissionDenied hors portefeuille ; ValidationError si close, périmée ou
    déjà rouverte. Retourne la LineReview réouverte, dans la même transaction.
    """
    entry = LineReview.objects.get(pk=pk)
    if entry.campaign_id:
        campaign = Campaign.objects.select_for_update().get(pk=entry.campaign_id)
        if not campaign.is_current:
            raise ValidationError("La campagne est close : révision impossible.")
    ReviewGroup.objects.select_for_update().get(pk=entry.group_id)
    # Garder les verrous groupe/source sans joindre le lien nullable : PostgreSQL
    # interdit FOR UPDATE sur ce côté d'une jointure externe. decide recharge le lien.
    line = LineReview.objects.select_for_update().select_related("group", "transaction").get(pk=pk)
    if not user.is_active or not ReconciliationTransaction.objects.visible_for(user).filter(pk=line.transaction_id).exists():
        raise PermissionDenied
    if line.state != "VALIDATED" or not comment.strip():
        raise ValidationError("La révision exige une validation existante et un motif.")
    if correction_action not in ("KEEP", "SOURCE"):
        raise ValidationError("Choix de révision du montant inconnu.")
    correction = revision_correction(line) if correction_action == "SOURCE" else None
    if correction_action == "SOURCE" and correction is None:
        raise ValidationError("Ce retour au montant source est réservé aux Envoyé SAGE avec correction active de montant.")
    values = {name: line.values.get(name, {"mode": "KEEP"}) for name in ("status", "amount", "document", "date")}
    decision = dict(state="DRAFT", values=values, comment=comment.strip(),
                  expected_version=version, expected_group_version=group_version, expected_source=source,
                  # La révision motivée confirme la sélection existante pour sa
                  # réouverture uniquement ; toute nouvelle validation reste contrôlée.
                  manual_confirm=True)
    if correction is None:
        return decide(pk, user, **decision)
    from .business import collective_review_changes, correct_inventory
    with collective_review_changes():
        decide(pk, user, **decision)
        correction.refresh_from_db(fields=["business_version"])
        correct_inventory(correction.pk, user, cancel=True, comment=comment.strip(),
                          expected_version=correction.business_version)
    return LineReview.objects.select_related("group", "transaction__project", "campaign").get(pk=pk)
