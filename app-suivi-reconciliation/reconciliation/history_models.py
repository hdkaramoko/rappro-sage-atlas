"""Preuves mutualisées et projection des seules dépendances de continuité."""

from django.core.exceptions import ValidationError
from django.db import models


class ImmutableProofQuerySet(models.QuerySet):
    def bulk_create(self, objs, **kwargs):
        from reconciliation_contract import digest

        if kwargs.get("ignore_conflicts") or kwargs.get("update_conflicts"):
            raise ValidationError("Conflit de preuve : aucune réécriture en masse autorisée.")
        if any(digest(obj.payload) != obj.key for obj in objs):
            raise ValidationError("Identité de preuve incohérente.")
        return super().bulk_create(objs, **kwargs)

    def delete(self):
        raise ValidationError("Suppression des preuves historiques hors périmètre.")

    def update(self, **kwargs):
        raise ValidationError("Une preuve figée ne peut pas être modifiée.")

    def bulk_update(self, *args, **kwargs):
        raise ValidationError("Une preuve figée ne peut pas être modifiée.")


class HistoryEvidence(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    payload = models.JSONField()
    objects = ImmutableProofQuerySet.as_manager()

    def delete(self, *args, **kwargs):
        raise ValidationError("Suppression des preuves historiques hors périmètre.")

    def save(self, *args, **kwargs):
        from reconciliation_contract import digest

        if digest(self.payload) != self.key:
            raise ValidationError("Identité de preuve incohérente.")
        previous = type(self).objects.filter(pk=self.pk).first()
        if previous and previous.payload != self.payload:
            raise ValidationError("Conflit de preuve historique.")
        return super().save(*args, **kwargs)


class HistorySource(models.Model):
    """Projection actualisable ; les événements figés restent le journal d'origine."""

    inventory = models.OneToOneField("CampaignInventory", on_delete=models.PROTECT)
    campaign = models.ForeignKey("Campaign", on_delete=models.PROTECT)
    business_key = models.CharField(max_length=255)
    source_id = models.CharField(max_length=120)
    project_code = models.CharField(max_length=100)
    payload = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("campaign", "business_key"), name="history_source_key")
        ]


class HistoryCoverage(models.Model):
    campaign = models.OneToOneField("Campaign", on_delete=models.PROTECT, primary_key=True)
    source_counts = models.JSONField(default=dict)
    complete = models.BooleanField(default=False)
    inventory_count = models.PositiveIntegerField(default=0)
    observation_manifest = models.JSONField(default=dict, editable=False)
