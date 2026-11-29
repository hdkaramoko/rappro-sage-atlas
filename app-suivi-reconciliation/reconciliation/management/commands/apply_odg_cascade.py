"""Activation explicite sur une campagne courante existante."""

import json

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from reconciliation.accounting import prepare_campaign
from reconciliation.models import Campaign
from reconciliation.odg import apply_odg_cascade


class Command(BaseCommand):
    help = "Active la cascade ODG sur la campagne courante et actualise le cadrage (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument("--campaign", type=int, required=True)

    @transaction.atomic
    def handle(self, *args, **options):
        campaign = Campaign.objects.select_for_update().filter(pk=options["campaign"], is_current=True).first()
        if campaign is None:
            raise CommandError("Campagne courante publiée introuvable.")
        try:
            result = apply_odg_cascade(campaign)
            prepare_campaign(campaign)
        except ValidationError as exc:
            raise CommandError("; ".join(exc.messages)) from exc
        self.stdout.write(json.dumps(result, ensure_ascii=False))
