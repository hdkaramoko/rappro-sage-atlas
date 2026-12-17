"""Read-only original provenance, limited to the caller's current portfolio."""

from django.contrib.auth.decorators import login_required
from django.db.models.fields.json import KeyTextTransform
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET

from .campaign_views import projects_for
from .models import ValidationMigrationRecord


@login_required
@require_GET
def archived_validation(request, pk):
    record = get_object_or_404(
        ValidationMigrationRecord.objects.select_related("run__origin")
        .annotate(source_project=KeyTextTransform.from_lookup("payload__inventory__project_code"))
        .filter(
            run__target__published=True,
            source_project__in=projects_for(request.user).values("code"),
        ),
        pk=pk,
    )
    payload = record.payload
    decision = payload.get("decision") or {}
    return render(
        request,
        "reconciliation/migration_history.html",
        {
            "record": record,
            "source": payload["inventory"],
            "decision": decision,
            "sage": payload.get("sage", []),
            "events": payload.get("events", []),
            "actions": payload.get("actions", []),
        },
    )
