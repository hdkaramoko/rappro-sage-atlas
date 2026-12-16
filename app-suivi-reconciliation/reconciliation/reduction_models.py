"""Journal technique de réduction ; aucune donnée source n'y est recopiée."""

from django.conf import settings
from django.db import models


class CampaignReduction(models.Model):
    campaign = models.OneToOneField("Campaign", on_delete=models.PROTECT)
    operator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    projects = models.ManyToManyField("projects.Project")
    state = models.CharField(max_length=16, default="RUNNING")
    plan = models.JSONField()
    expected_revision = models.CharField(max_length=64)
    receipt_sha256 = models.CharField(max_length=64)
    completed = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True)


class ReductionBatch(models.Model):
    operation = models.ForeignKey(
        CampaignReduction, on_delete=models.PROTECT, related_name="batches"
    )
    sequence = models.PositiveIntegerField()
    table = models.CharField(max_length=100)
    identities = models.JSONField()
    revision_after = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("operation", "sequence"), name="reduction_batch_sequence"
            )
        ]
