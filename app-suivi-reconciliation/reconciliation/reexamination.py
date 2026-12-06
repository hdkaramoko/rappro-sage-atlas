"""Une seule file de réexamen, fondée sur l'audit existant et le périmètre courant."""

from contextlib import contextmanager
from contextvars import ContextVar

from django.core.exceptions import ValidationError
from django.db.models import Exists, OuterRef, Q

from .models import CampaignAction, CampaignReview

resolving = ContextVar("resolving_reexamination", default=False)


@contextmanager
def resolution_context():
    token = resolving.set(True)
    try:
        yield
    finally:
        resolving.reset(token)


def unresolved_events():
    resolved = CampaignAction.objects.filter(
        inventory_id=OuterRef("inventory_id"), kind="CARRY_RESOLVED", pk__gt=OuterRef("pk")
    )
    return (
        CampaignAction.objects.filter(kind="CARRY_PENDING")
        .annotate(resolved=Exists(resolved))
        .filter(resolved=False)
    )


def pending_inventory(rows):
    stale = CampaignReview.objects.filter(
        campaign__is_current=True,
        campaign__published=True,
        decision__current=False,
        decision__version__gt=0,
        decision__state__in=["VALIDATED", "REJECTED"],
    )
    pending = unresolved_events().filter(inventory__campaign__is_current=True)
    return rows.filter(
        Q(pk__in=pending.values("inventory_id"))
        | Q(business_key__in=stale.values("line__transaction__business_key"))
    )


def pending_event(inventory):
    return unresolved_events().filter(inventory=inventory).order_by("-pk").first()


def assert_resolved(inventory):
    if (
        not resolving.get()
        and getattr(inventory, "has_unresolved_carry", None) is not False
        and pending_event(inventory)
    ):
        raise ValidationError(
            "Cette décision est à réexaminer. Ouvrez sa fiche Atlas pour confirmer "
            "une résolution justifiée."
        )


def with_pending_flag(rows):
    return rows.annotate(
        has_unresolved_carry=Exists(unresolved_events().filter(inventory_id=OuterRef("pk")))
    )
