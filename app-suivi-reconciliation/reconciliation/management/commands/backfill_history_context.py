"""Reprise explicite des faits anciens prouvables ; simulation par défaut."""

from django.core.management.base import BaseCommand
from django.db import models, transaction
from reconciliation_contract import digest

from reconciliation.history import event_body, plain, valid_context
from reconciliation.models import CampaignAction, ReviewEvent, SalaryEvent


class Command(BaseCommand):
    help = (
        "Recense/reprend les contextes anciens par campagne, sans inventer une attribution passée."
    )

    def add_arguments(self, parser):
        parser.add_argument("--campaign", type=int, required=True)
        parser.add_argument("--kind", choices=("action", "review", "salary"), required=True)
        parser.add_argument("--after", type=int, default=0)
        parser.add_argument("--limit", type=int, default=500)
        parser.add_argument("--batch-size", type=int, default=100)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        model = {"action": CampaignAction, "review": ReviewEvent, "salary": SalaryEvent}[
            options["kind"]
        ]
        field = "inventory__campaign_id" if options["kind"] == "action" else "campaign_id"
        query = model.objects.filter(
            **{field: options["campaign"]}, pk__gt=options["after"]
        ).order_by("pk")
        counts = {
            "complete": 0,
            "incomplete": 0,
            "ambiguous": 0,
            "already_present": 0,
            "last_id": options["after"],
        }
        ids = list(query.values_list("pk", flat=True)[: max(1, min(options["limit"], 5000))])
        size = max(1, min(options["batch_size"], 500))
        for offset in range(0, len(ids), size):
            with transaction.atomic():
                rows = model.objects.filter(pk__in=ids[offset : offset + size]).order_by("pk")
                if options["apply"]:
                    rows = rows.select_for_update()
                for event in rows:
                    counts["last_id"] = event.pk
                    if event.historical_context:
                        if not valid_context(event):
                            counts["ambiguous"] += 1
                        else:
                            counts["already_present"] += 1
                        continue
                    counts["incomplete"] += 1
                    # Les noms actuels, reliquats actuels et politiques courantes
                    # ne sont jamais présentés comme des faits de l'action ancienne.
                    payload = plain(
                        {
                            "version": 1,
                            "complete": False,
                            "event_sha256": digest(plain(event_body(event))),
                            "identity": {
                                "type": event._meta.label,
                                "id": event.pk,
                                "at": event.created_at,
                            },
                            "campaign": {"id": options["campaign"]},
                            "actor": {
                                "id": event.actor_id,
                                "label": "Attribution historique indisponible",
                            },
                            "source": event_body(event).get("source", {}).get("atlas", {}),
                            "evidence": None,
                            "policies": {},
                            "unavailable": [
                                "Attribution et dépendances complètes à la date "
                                "de l’action non prouvées"
                            ],
                        }
                    )
                    if options["apply"]:
                        context = {**payload, "sha256": digest(payload)}
                        models.QuerySet(model=model).filter(
                            pk=event.pk, historical_context={}
                        ).update(historical_context=context)
        self.stdout.write(str({"mode": "apply" if options["apply"] else "dry-run", **counts}))
