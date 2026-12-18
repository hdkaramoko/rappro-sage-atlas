"""État technique temporaire des extractions, indépendant des imports."""

import uuid

from django.conf import settings
from django.db import models


class ExportRequest(models.Model):
    class State(models.TextChoices):
        WAITING = "WAITING", "En attente"
        RUNNING = "RUNNING", "En cours"
        READY = "READY", "Disponible"
        FAILED = "FAILED", "Échec"
        CANCELLED = "CANCELLED", "Annulé"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    campaign = models.ForeignKey("reconciliation.Campaign", on_delete=models.SET_NULL, null=True)
    projects = models.JSONField()
    state = models.CharField(max_length=9, choices=State.choices, default=State.WAITING)
    # La contrainte protège aussi l'admission avant le démarrage du worker.
    active_slot = models.PositiveSmallIntegerField(null=True, unique=True, default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    heartbeat_at = models.DateTimeField(null=True)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    cancel_requested_at = models.DateTimeField(null=True)
    total_rows = models.PositiveIntegerField(null=True)
    processed_rows = models.PositiveIntegerField(default=0)
    phase = models.CharField(max_length=16, default="PREPARING")
    expires_at = models.DateTimeField(null=True)
    backend = models.CharField(max_length=10)
    location = models.TextField()
    filename = models.CharField(max_length=255, blank=True)
    size = models.PositiveBigIntegerField(default=0)
    reserved_bytes = models.PositiveBigIntegerField(default=0)
    error = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(
                        state__in=["WAITING", "RUNNING"],
                        active_slot=1,
                        active_slot__isnull=False,
                    )
                    | models.Q(state__in=["READY", "FAILED", "CANCELLED"], active_slot__isnull=True)
                ),
                name="export_state_matches_slot",
            )
        ]


class ExportDownload(models.Model):
    """Bail borné ; les verrous PG protègent aussi un transfert encore vivant."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    export = models.ForeignKey(ExportRequest, on_delete=models.CASCADE, related_name="downloads")
    expires_at = models.DateTimeField()
