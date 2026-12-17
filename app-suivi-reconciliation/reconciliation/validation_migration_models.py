"""Durable provenance for the explicit, opt-in inter-database recovery command."""

from django.core.exceptions import ValidationError
from django.db import models


class ArchiveQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Une archive de reprise ne peut pas être modifiée.")

    def delete(self):
        raise ValidationError("Une archive de reprise ne peut pas être supprimée.")

    def bulk_update(self, *args, **kwargs):
        raise ValidationError("Une archive de reprise ne peut pas être modifiée.")


class ValidationMigrationRun(models.Model):
    target = models.ForeignKey(
        "Campaign", on_delete=models.PROTECT, related_name="validation_migrations"
    )
    origin = models.ForeignKey(
        "Campaign", on_delete=models.PROTECT, related_name="migrated_origins"
    )
    source_digest = models.CharField(max_length=64)
    plan_digest = models.CharField(max_length=64)
    result_digest = models.CharField(max_length=64, blank=True)
    manifest = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("target", "source_digest"), name="validation_migration_source"
            )
        ]


class ValidationMigrationRecord(models.Model):
    run = models.ForeignKey(
        ValidationMigrationRun, on_delete=models.PROTECT, related_name="records"
    )
    business_key = models.CharField(max_length=255)
    outcome = models.CharField(max_length=32)
    payload = models.JSONField()
    objects = ArchiveQuerySet.as_manager()

    def save(self, *args, **kwargs):
        if self.pk is not None and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Une archive de reprise ne peut pas être remplacée.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Une archive de reprise ne peut pas être supprimée.")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("run", "business_key"), name="validation_migration_record"
            )
        ]
