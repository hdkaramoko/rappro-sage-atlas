"""One server predicate for campaign priorities, after portfolio authorization."""

from django.core.exceptions import ValidationError
from django.db.models import Exists, OuterRef, Value
from django.db.models.functions import Length, Replace, Trim, Upper
from reconciliation_contract.matrix import POLICY, load_header, validate_matrix

from .models import CampaignMatrixProject

UNAVAILABLE = "Liste des projets à matrice indisponible pour cette campagne"
CHOICES = (("", "Tous"), ("yes", "Oui"), ("no", "Non"))


def validate_header(header):
    try:
        return validate_matrix(header)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc


def parse_header(line):
    try:
        header = load_header(line)
        if not isinstance(header, dict):
            raise ValidationError("Objet JSON d'en-tête attendu")
        validate_header(header)
        return header
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc


def check_record(payload):
    if "matrix_policy" in payload or "matrix_projects" in payload:
        raise ValidationError("La liste Matrice doit être déclarée une seule fois dans l'en-tête")


def store_matrix(campaign, codes):
    if codes is not None:
        CampaignMatrixProject.objects.bulk_create(
            [CampaignMatrixProject(campaign=campaign, project_code=code) for code in codes],
            batch_size=500,
        )


def available(campaign):
    return bool(campaign and campaign.metadata.get("matrix_policy") == POLICY)


def apply_filter(rows, campaign, value, code_field="project_code"):
    """Indexed EXISTS membership; missing codes never satisfy Non. No row queries."""
    if not available(campaign) or value not in ("yes", "no"):
        return rows
    code = Upper(
        Trim(Replace(Replace(code_field, Value("\u00a0"), Value(" ")), Value("\u202f"), Value(" ")))
    )
    rows = rows.alias(_matrix_code=code, _matrix_length=Length(code))
    priorities = CampaignMatrixProject.objects.filter(
        campaign=campaign, project_code=OuterRef("_matrix_code")
    )
    return (
        rows.filter(_matrix_length__gt=0, _matrix_length__lte=100)
        .exclude(_matrix_code__regex=r"[\x01-\x1f]")
        .filter(Exists(priorities) if value == "yes" else ~Exists(priorities))
    )


def matrix_filter(rows, campaign, request, code_field="project_code"):
    enabled = available(campaign)
    value = request.GET.get("matrix", "") if enabled else ""
    if value not in ("yes", "no"):
        value = ""
    if hasattr(request, "session"):
        key = "matrix_scope:" + request.path
        current = [campaign.pk if campaign else None, value]
        previous = request.session.get(key)
        if previous is not None and previous != current:
            query = request.GET.copy()
            query.pop("page", None)
            request.GET = query
            request.META["QUERY_STRING"] = query.urlencode()
        request.session[key] = current
    menu = {
        "name": "matrix",
        "label": "Matrice",
        "single": True,
        "disabled": not enabled,
        "help": "" if enabled else UNAVAILABLE,
        "selected": [value] if value else [],
        "choices": [
            {"value": key, "label": label, "checked": key == value} for key, label in CHOICES
        ],
    }
    return apply_filter(rows, campaign, value, code_field), menu


def check_selection(rows, operation):
    """A frozen preview cannot mutate rows excluded by the current server scope."""
    ids = {row["id"] for row in operation.selection}
    visible = set(rows.filter(pk__in=ids).values_list("pk", flat=True))
    if ids - visible:
        raise ValidationError(
            "La sélection contient des lignes hors filtre. Actualisez la sélection."
        )
