"""Formulaires métier Lot 2, sans exposition des clés techniques de rapprochement."""

from uuid import uuid4

from django import forms

from .models import AtlasAdjustment


class BusinessActionForm(forms.Form):
    """Version et UUID cachés pour une action autorisée ; pas d'écriture en clean.

    Les services vérifient de nouveau droits, fraîcheur et capacité en transaction.
    Un commentaire est facultatif ici mais obligatoire pour confirmer un lien.
    """
    version = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    request_id = forms.UUIDField(initial=uuid4, widget=forms.HiddenInput)
    comment = forms.CharField(label="Commentaire", required=False, max_length=2000,
                              widget=forms.Textarea(attrs={"rows": 2}))
    replace_existing = forms.BooleanField(label="Remplacer explicitement la décision ou l'affectation actuelle", required=False)


class AdjustmentForm(BusinessActionForm):
    """Saisie EUR à deux décimales ; un doublon ne demande pas de montant fictif.

    La correction est indépendante d'une validation. Les sources et leurs signes
    sont contrôlés par le service, pas réécrits par ce formulaire.
    """
    reason = forms.ChoiceField(label="Motif", choices=AtlasAdjustment.Reason.choices)
    amount = forms.DecimalField(label="Montant corrigé (€)", max_digits=18, decimal_places=2,
                                localize=True, required=False)

    def __init__(self, *args, inventory=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.sign_preview = None
        self.sign_error_message = ""
        if inventory is not None:
            from django.core.exceptions import ValidationError
            from .sign_error import sign_error_preview
            try:
                self.sign_preview = sign_error_preview(inventory)
            except ValidationError as exc:
                self.sign_error_message = " ".join(exc.messages)
        if self.sign_preview is None:
            self.fields["reason"].choices = [choice for choice in AtlasAdjustment.Reason.choices
                                             if choice[0] != AtlasAdjustment.Reason.SIGN_ERROR]
        elif self.is_bound and self.data.get("reason") == AtlasAdjustment.Reason.SIGN_ERROR:
            self.fields["amount"].widget.attrs["readonly"] = True
            self.fields["comment"].required = True

    def clean(self):
        """Retourne les valeurs nettoyées ; exige un montant pour Montant erroné.

        Lève l'erreur de champ Django si absent. Zéro reste une valeur explicite,
        distincte de l'exclusion Doublon. Aucun effet de bord.
        """
        values = super().clean()
        if values.get("reason") == AtlasAdjustment.Reason.AMOUNT and values.get("amount") is None:
            self.add_error("amount", "Renseignez le montant corrigé.")
        if values.get("reason") == AtlasAdjustment.Reason.SIGN_ERROR:
            if not values.get("comment", "").strip():
                self.add_error("comment", "Justifiez l'erreur de signe.")
            # Le champ reste soumis : le serveur rejette aussi une cible falsifiée.
            if self.sign_preview and values.get("amount") != self.sign_preview["target"]:
                self.add_error("amount", "Le montant doit être l'opposé exact du montant source Atlas.")
        return values


class CancelLinkForm(BusinessActionForm):
    """Exige un motif, soumis par bouton explicite, pour retirer une association.

    Le service Lot 2 revérifie les droits et versions avant libération et audit.
    Aucun effet de bord au nettoyage du formulaire.
    """
    replace_existing = None
    comment = forms.CharField(label="Motif de l'annulation", max_length=2000,
                              widget=forms.Textarea(attrs={"rows": 2}))


class IncompleteWorkflowForm(BusinessActionForm):
    """Correction envisagée uniquement : sa validation ne persiste aucune donnée."""
    comment = forms.CharField(label="Commentaire", required=False, max_length=2000,
        widget=forms.Textarea(attrs={"rows": 2, "aria-describedby": "workflow-comment-help"}))
    apply_correction = forms.BooleanField(label="Corriger le montant pour ce rapprochement", required=False)
    corrected_amount = forms.DecimalField(label="Montant corrigé (€)", max_digits=18,
        decimal_places=2, localize=True, required=False)
    correction_comment = forms.CharField(label="Justification de la correction", max_length=2000,
        required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def clean(self):
        values = super().clean()
        if values.get("apply_correction"):
            if values.get("corrected_amount") is None:
                self.add_error("corrected_amount", "Renseignez le montant corrigé.")
            if not values.get("correction_comment", "").strip():
                self.add_error("correction_comment", "Justifiez distinctement la correction.")
        return values


class SageSearchForm(forms.Form):
    """Quatre filtres facultatifs sur l'inventaire du périmètre déjà autorisé.

    Le montant recherché est en EUR ; nettoyer ne lance aucun recalcul.
    """
    document = forms.CharField(label="Pièce", required=False, max_length=100)
    third_party = forms.CharField(label="Tiers", required=False, max_length=100)
    amount = forms.DecimalField(label="Montant (€)", max_digits=18, decimal_places=2, localize=True, required=False)
    label = forms.CharField(label="Libellé", required=False, max_length=200)


class ManualWorkflowForm(IncompleteWorkflowForm):
    """Même correction atomique, justifiée par le commentaire du rapprochement."""

    corrected_amount = forms.DecimalField(max_digits=18, decimal_places=2, localize=True,
                                         required=False, widget=forms.HiddenInput)
    correction_comment = forms.CharField(required=False, widget=forms.HiddenInput)

    def clean(self):
        if self.cleaned_data.get("apply_correction"):
            self.cleaned_data["correction_comment"] = self.cleaned_data.get("comment", "")
        values = super().clean()
        if values.get("apply_correction") and not values.get("comment", "").strip():
            self.add_error("comment", "Justifiez la correction et le rapprochement.")
        return values


class AllocationAmountField(forms.DecimalField):
    """Saisie française exacte, sans arrondir les neuf décimales métier."""

    def __init__(self):
        super().__init__(max_digits=25, decimal_places=9, localize=True)

    def to_python(self, value):
        if isinstance(value, str):
            value = value.replace("\u202f", "").replace("\u00a0", "").replace(" ", "")
        return super().to_python(value)
