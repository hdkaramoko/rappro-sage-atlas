"""Prépare les seules projections du focus, sans import ni recalcul historique."""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from reconciliation.models import Campaign, GeneratedSalaryLine
from reconciliation.salary_assessment import refresh_assessments, salary_entries, supported


class Command(BaseCommand):
    help = 'Prépare le focus ODS de la campagne courante ; aucun import historique.'

    def handle(self, *args, **options):
        campaign = Campaign.objects.filter(is_current=True).first()
        if not supported(campaign):
            raise CommandError('Campagne courante sans inventaire complet utilisable.')
        codes = list(salary_entries(campaign).order_by('project_code').values_list('project_code', flat=True).distinct())
        count = 0
        for project in codes:
            with transaction.atomic():
                locked = Campaign.all_objects.select_for_update().get(pk=campaign.pk)
                if not locked.is_current:
                    raise CommandError('La campagne a changé ; relancer la préparation.')
                if GeneratedSalaryLine.objects.filter(project_code=project, active=True).exists():
                    from reconciliation.accounting import refresh_project
                    refresh_project(locked, project)
                    count += salary_entries(locked, project).count()
                else:
                    count += len(refresh_assessments(locked, project))
        self.stdout.write(self.style.SUCCESS(f'{count} écritures ODS préparées, {len(codes)} projets.'))
