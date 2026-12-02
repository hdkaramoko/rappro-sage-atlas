"""Validated, read-only column filters, applied in SQL before pagination."""

from dataclasses import dataclass
from datetime import date

from django import forms
from django.db.models import DecimalField, F, Q, Value
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast, NullIf


NUMBER_OPERATORS = (
    ("gt", "Supérieur à"), ("gte", "Supérieur ou égal à"),
    ("lt", "Inférieur à"), ("lte", "Inférieur ou égal à"),
    ("eq", "Égal à"), ("between", "Compris entre"),
    ("abs_gt", "Valeur absolue supérieure à"),
)
DATE_OPERATORS = (("eq", "À la date du"), ("lt", "Avant le"),
                  ("gt", "Après le"), ("between", "Entre deux dates"))


@dataclass(frozen=True)
class Column:
    name: str
    label: str
    field: str
    kind: str = "number"
    json: bool = False


REVIEW_COLUMNS = (
    Column("atlas_amount", "Montant Atlas", "transaction__total_project_charges"),
    Column("atlas_sage_amount", "Charges SAGE dans Atlas", "transaction__total_sage_charges"),
    Column("bap_created", "Date de création du BAP", "filter_bap_created", "date"),
)
SOURCE_COLUMNS = (
    Column("source_atlas_amount", "Charges Sage dans Atlas", "data__total_sage_charges", json=True),
    Column("source_sage_amount", "Montant des charges Sage", "amount"),
)


class Criterion(forms.Form):
    op = forms.ChoiceField()
    value = forms.CharField()
    end = forms.CharField(required=False)

    def __init__(self, data, kind):
        super().__init__(data)
        self.kind = kind
        self.fields["op"].choices = DATE_OPERATORS if kind == "date" else NUMBER_OPERATORS
        field = forms.DateField(input_formats=["%Y-%m-%d"]) if kind == "date" else forms.DecimalField(
            max_digits=25, decimal_places=9, localize=True)
        self.fields["value"] = field
        self.fields["end"] = type(field)(**(
            {"input_formats": ["%Y-%m-%d"], "required": False} if kind == "date" else
            {"max_digits": 25, "decimal_places": 9, "localize": True, "required": False}))

    def clean(self):
        data = super().clean()
        if data.get("op") == "between" and "value" in data:
            if data.get("end") is None:
                self.add_error("end", "Renseignez la seconde borne.")
            elif data["end"] < data["value"]:
                self.add_error("end", "La seconde borne doit être supérieure ou égale à la première.")
        if data.get("op") == "abs_gt" and data.get("value", 0) < 0:
            self.add_error("value", "Le seuil en valeur absolue doit être positif ou nul.")
        return data


def parameter_names(column):
    return {f"{column.name}_{suffix}" for suffix in ("op", "value", "end")}


def apply_columns(rows, request, columns):
    """Return the filtered queryset and UI state; malformed criteria fail closed.

    Field names come exclusively from the server allowlist. ISO history dates
    use their source calendar day, without timezone conversion. Missing values
    never become zero. JSON amounts are cast only for an active valid filter.
    """
    states = {}
    for column in columns:
        names = parameter_names(column)
        data = {suffix: request.GET.get(f"{column.name}_{suffix}", "")
                for suffix in ("op", "value", "end")}
        active = any(data.values())
        form = Criterion(data, column.kind)
        keep = request.GET.copy()
        for key in names | {"page", "sage_page"}:
            keep.pop(key, None)
        state = {"name": column.name, "label": column.label, "kind": column.kind,
                 "active": active, "op": data["op"], "value": data["value"], "end": data["end"],
                 "operators": DATE_OPERATORS if column.kind == "date" else NUMBER_OPERATORS,
                 "parameters": [(key, value) for key, values in keep.lists() for value in values],
                 "reset_url": "?" + keep.urlencode(), "errors": []}
        states[column.name] = state
        if not active:
            continue
        if not form.is_valid():
            state["errors"] = [str(error) for errors in form.errors.values() for error in errors]
            rows = rows.none()
            continue
        values = form.cleaned_data
        op, value, end = values["op"], values["value"], values.get("end")
        field = column.field
        if column.json:
            field = "filter_" + column.name
            rows = rows.exclude(**{column.field: None}).alias(**{
                field: Cast(NullIf(NullIf(KeyTextTransform.from_lookup(column.field), Value("null")), Value("")),
                            DecimalField(max_digits=24, decimal_places=6))})
        if isinstance(value, date):
            value = value.isoformat()
            end = end.isoformat() if end else None
        if op == "between":
            rows = rows.filter(**{field + "__range": (value, end)})
        elif op == "abs_gt":
            rows = rows.filter(Q(**{field + "__gt": value}) | Q(**{field + "__lt": -value}))
        else:
            rows = rows.filter(**{field + "__" + ("exact" if op == "eq" else op): value})
    return rows, states


def review_columns(items):
    """Join the campaign's source BAP day lazily using its indexed identity."""
    from django.db.models import OuterRef, Subquery, Value
    from django.db.models.functions import Replace, Substr, Upper
    from .models import CampaignBapHistory

    reference = F("transaction__sage_bap_number")
    for whitespace in (" ", "\t", "\r", "\n", "\u00a0", "\u202f"):
        reference = Replace(reference, Value(whitespace), Value(""))
    items = items.alias(filter_bap_reference=Upper(reference))
    history = CampaignBapHistory.objects.filter(
        campaign_id=OuterRef("campaign_id"), project_code=OuterRef("transaction__project__code"),
        bap_sage_number=OuterRef("filter_bap_reference"),
        campaign__metadata__bap_history_policy__isnull=False)
    return items.alias(filter_bap_created=Subquery(
        history.annotate(day=Substr("bap_created_at", 1, 10)).values("day")[:1]))


def column_context(request, states):
    names = {f"{name}_{suffix}" for name in states for suffix in ("op", "value", "end")}
    reset = request.GET.copy()
    for key in names | {"page", "sage_page"}:
        reset.pop(key, None)
    return {"column_filters": states, "active_column_filters": [s for s in states.values() if s["active"]],
            "column_reset_url": "?" + reset.urlencode(),
            "column_parameters": [(key, value) for key, values in request.GET.lists()
                                  if key in names for value in values]}
