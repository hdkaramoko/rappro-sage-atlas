"""Sources, décisions et projections séparées des inventaires importés."""
from uuid import uuid4
from django.conf import settings
from django.db import models
from django.db.models import Q
from .salary_fields import ExactEuroField
from .history_base import HistoricalEvent


class SalaryAssessment(models.Model):
    entry = models.OneToOneField('CampaignSageEntry', on_delete=models.CASCADE, related_name='salary_assessment')
    campaign = models.ForeignKey('Campaign', on_delete=models.CASCADE)
    project_code = models.CharField(max_length=100)
    state = models.CharField(max_length=16)
    reason = models.TextField()
    evidence = models.JSONField(default=dict)
    fingerprint = models.CharField(max_length=64)

    class Meta:
        indexes = [models.Index(fields=['campaign', 'project_code', 'state'], name='salary_assessment_scope')]


class GeneratedSalaryLine(models.Model):
    entry_ref = models.CharField(max_length=64)
    project_code = models.CharField(max_length=100)
    fiscal_year = models.PositiveSmallIntegerField()
    origin_campaign = models.ForeignKey('Campaign', on_delete=models.PROTECT)
    source = models.JSONField()
    amount = ExactEuroField()
    active = models.BooleanField(default=True)
    verified = models.BooleanField(default=False)
    review_fingerprint = models.CharField(max_length=64, blank=True)
    version = models.PositiveIntegerField(default=1)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['entry_ref'], condition=Q(active=True), name='one_active_salary_ref')]
        indexes = [models.Index(fields=['project_code', 'active'], name='salary_line_scope')]


class SalaryContribution(models.Model):
    campaign = models.ForeignKey('Campaign', on_delete=models.CASCADE)
    line = models.ForeignKey(GeneratedSalaryLine, on_delete=models.PROTECT, related_name='contributions')
    entry = models.ForeignKey('CampaignSageEntry', null=True, on_delete=models.PROTECT)
    project_code = models.CharField(max_length=100)
    amount = ExactEuroField()
    included = models.BooleanField(default=False)
    state = models.CharField(max_length=16)
    reason = models.TextField()
    fingerprint = models.CharField(max_length=64)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['campaign', 'line'], name='salary_contribution_campaign')]
        indexes = [models.Index(fields=['campaign', 'project_code', 'included'], name='salary_contribution_scope')]


class SalaryEvent(HistoricalEvent):
    line = models.ForeignKey(GeneratedSalaryLine, on_delete=models.PROTECT, related_name='events')
    campaign = models.ForeignKey('Campaign', on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=16)
    data = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)


class SalaryPreview(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    campaign = models.ForeignKey('Campaign', on_delete=models.CASCADE)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    selection = models.JSONField()
    scope = models.JSONField(default=dict)
    completed = models.BooleanField(default=False)
    result = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
