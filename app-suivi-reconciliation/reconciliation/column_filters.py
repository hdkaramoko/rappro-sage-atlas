"""Validated, read-only column filters, applied in SQL before pagination."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from django import forms
from django.db.models import Case, F, Func, IntegerField, Q, TextField, Value, When
from django.db.models.fields.json import KeyTextTransform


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
    Column("bap_modified", "Dernière modification du BAP", "filter_bap_modified", "date"),
)
SOURCE_COLUMNS = (
    Column("source_atlas_amount", "Charges Sage dans Atlas", "data__total_sage_charges", json=True),
    Column("source_sage_amount", "Montant des charges Sage", "amount"),
)
CONTROL_COLUMNS = (Column("consolidated_gap", "Écart consolidé", "result__gap", json=True),)

# Calendar-valid ISO source days, including leap years, with optional source time.
YEAR = r"(?:[1-9][0-9]{3}|0[1-9][0-9]{2}|00[1-9][0-9]|000[1-9])"
LEAP_YEAR = r"(?:[0-9]{2}(?:0[48]|[2468][048]|[13579][26])|(?:0[48]|[2468][048]|[13579][26])00)"
VALID_BAP_TIMESTAMP = (
    r"^(?:" + YEAR + r"-(?:(?:01|03|05|07|08|10|12)-(?:0[1-9]|[12][0-9]|3[01])|"
    r"(?:04|06|09|11)-(?:0[1-9]|[12][0-9]|30)|02-(?:0[1-9]|1[0-9]|2[0-8]))|"
    + LEAP_YEAR + r"-02-29)(?:T(?:[01][0-9]|2[0-3]):[0-5][0-9]"
    r"(?::[0-5][0-9](?:\.[0-9]+)?)?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?)?$"
)
NUMBER_TEXT = r"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$"


def decimal_compare(left, right):
    if left is None or right is None:
        return None
    try:
        left, right = Decimal(str(left)), Decimal(str(right))
        return (int(left > right) - int(left < right)) if left.is_finite() and right.is_finite() else None
    except InvalidOperation:
        return None


class DecimalCompare(Func):
    """Exact comparison of canonical JSON monetary strings on both databases."""
    function = "atlas_decimal_compare"
    output_field = IntegerField()

    def as_sqlite(self, compiler, connection, **extra_context):
        connection.ensure_connection()
        if getattr(connection, "_atlas_decimal_compare_connection", None) is not connection.connection:
            connection.connection.create_function(self.function, 2, decimal_compare, deterministic=True)
            connection._atlas_decimal_compare_connection = connection.connection
        return super().as_sql(compiler, connection, **extra_context)

    def as_postgresql(self, compiler, connection, **extra_context):
        left, left_params = compiler.compile(self.source_expressions[0])
        right, right_params = compiler.compile(self.source_expressions[1])
        return f"SIGN(CAST({left} AS NUMERIC) - CAST({right} AS NUMERIC))", [*left_params, *right_params]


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
            text_field = field + "_text"
            rows = rows.alias(**{text_field: KeyTextTransform.from_lookup(column.field)})
            safe_field = field + "_safe"
            rows = rows.alias(**{safe_field: Case(When(**{text_field + "__regex": NUMBER_TEXT},
                then=F(text_field)), default=Value(None), output_field=TextField())})
            rows = rows.alias(**{field: DecimalCompare(F(safe_field), Value(str(value)))})
            if op in ("between", "abs_gt"):
                other = end if op == "between" else -value
                rows = rows.alias(**{field + "_end": DecimalCompare(F(safe_field), Value(str(other)))})
            if op == "between":
                rows = rows.filter(**{field + "__gte": 0, field + "_end__lte": 0})
            elif op == "abs_gt":
                rows = rows.filter(Q(**{field + "__gt": 0}) | Q(**{field + "_end__lt": 0}))
            else:
                rows = rows.filter(**{field + "__" + ("exact" if op == "eq" else op): 0})
            continue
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
    aliases = {}
    for name, field in (("created", "bap_created_at"), ("modified", "bap_modified_at")):
        valid = history.filter(**{field + "__regex": VALID_BAP_TIMESTAMP})
        aliases["filter_bap_" + name] = Subquery(valid.annotate(day=Substr(field, 1, 10)).values("day")[:1])
    return items.alias(**aliases)


def column_context(request, states):
    names = {f"{name}_{suffix}" for name in states for suffix in ("op", "value", "end")}
    reset = request.GET.copy()
    for key in names | {"page", "sage_page"}:
        reset.pop(key, None)
    return {"column_filters": states, "active_column_filters": [s for s in states.values() if s["active"]],
            "column_reset_url": "?" + reset.urlencode(),
            "column_parameters": [(key, value) for key, values in request.GET.lists()
                                  if key in names for value in values]}
