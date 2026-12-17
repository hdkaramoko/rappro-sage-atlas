"""Contexte append-only dans l'événement existant, y compris les inserts en masse."""

from django.core.exceptions import ValidationError
from django.db import models, transaction


class EventQuerySet(models.QuerySet):
    def update(self, **kwargs):
        if "historical_context" in kwargs:
            raise ValidationError("Le contexte historique figé ne peut pas être remplacé.")
        if set(kwargs) & {
            "snapshot",
            "before",
            "after",
            "data",
            "actor",
            "actor_id",
            "created_at",
            "kind",
            "action",
            "line_id",
            "inventory_id",
        }:
            if self.exclude(historical_context={}).exists():
                raise ValidationError("Une preuve historique ne peut pas être réécrite en masse.")
        if set(kwargs) & {"campaign", "campaign_id", "line", "inventory"}:
            if self.filter(historical_context__complete=True).exists():
                raise ValidationError("L’origine d’une preuve figée ne peut pas être réaffectée.")
        return super().update(**kwargs)

    def bulk_create(self, objs, **kwargs):
        from .history import attach_contexts, historical_batch

        if kwargs.get("ignore_conflicts") or kwargs.get("update_conflicts"):
            raise ValidationError("Les conflits d’événements doivent être traités explicitement.")
        with transaction.atomic(using=self.db), historical_batch():
            result = super().bulk_create(objs, **kwargs)
            attach_contexts(result, using=self.db)
            return result


class HistoricalEvent(models.Model):
    historical_context = models.JSONField(default=dict, editable=False)
    objects = EventQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        from .history import attach_contexts, event_body, valid_context

        using = kwargs.get("using") or self._state.db or "default"
        with transaction.atomic(using=using):
            if self.pk is not None:
                previous = type(self).objects.using(using).filter(pk=self.pk).first()
                if previous is not None and self._state.adding:
                    raise ValidationError("Cette identité d’événement existe déjà.")
                if previous is not None and previous.historical_context:
                    if (
                        self.historical_context != previous.historical_context
                        or not valid_context(previous, event_body(self))
                        or self.created_at != previous.created_at
                        or self.actor_id != previous.actor_id
                        or any(
                            getattr(self, field, None) != getattr(previous, field, None)
                            for field in ("campaign_id", "line_id", "inventory_id")
                        )
                    ):
                        raise ValidationError("Conflit avec la première preuve historique.")
            adding = self._state.adding
            super().save(*args, **kwargs)
            if adding:
                attach_contexts([self], using=using)
