"""Écrans de décision par ligne et fichier de conservation des validations."""

from copy import copy
from decimal import Decimal
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Case, Count, Exists, IntegerField, OuterRef, Q, Sum, Value, When
from django.http import HttpResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell

from .journey import filter_menu, line_actions, no_match_query, safe_return, selections
from .models import (
    Campaign,
    CampaignInventory,
    CampaignReview,
    LineReview,
    ReconciliationTransaction,
)
from .presentation import decorate, history_rows, rule_choices
from .review import decide, effective, is_current, signature
from .review_forms import LineReviewForm


def visible(user):
    """Retourne les lignes autorisées de la campagne publiée courante, ou héritées.

    Exclut toujours les campagnes cachées et précharge les relations de fraîcheur
    pour éviter les requêtes par ligne. Aucun écrit ; droits portefeuille appliqués
    par visible_for, même pour un identifiant ou filtre fourni manuellement.
    """
    items = LineReview.objects.filter(Q(campaign__isnull=True) | Q(campaign__published=True)).filter(
        transaction__in=ReconciliationTransaction.objects.visible_for(user)
    ).select_related(
        "transaction",
        "transaction__project",
        "group",
        "campaign",
        "validation_origin",
        "updated_by",
        "inventory_link",
    )
    if Campaign.objects.filter(is_current=True).exists():
        items = items.filter(campaign__is_current=True)
    return items


def filtered_reviews(request):
    """Shared authorized, filtered and ordered queue, before pagination."""
    items = visible(request.user)
    items = items.filter(transaction__bap_status="Envoyé SAGE")
    scope = items
    projects = list(scope.order_by("transaction__project__code").values_list("transaction__project__code", flat=True).distinct())
    rules = rule_choices(list(scope.order_by("group__rule").values_list("group__rule", flat=True).distinct()))
    from .organization_cascade import cascade_filters
    campaign = Campaign.objects.filter(is_current=True).first()
    items, organization_menus, organization_context = cascade_filters(items, campaign, request, projects, "transaction__project__code")
    selected_projects = organization_menus[2]["selected"]
    states = [("DRAFT", "À examiner"), ("REEXAMINE", "À réexaminer"), ("VALIDATED", "Validé"), ("REJECTED", "Refusé")]
    state = selections(request.GET, "state", [key for key, _ in states], ("DRAFT",))
    rule = selections(request.GET, "rule", [key for key, _ in rules] + ["UNMATCHED"])
    origins = selections(request.GET, "validation_source", ["AUTO", "MANUAL"])
    match_status = request.GET.get("match_status", "")
    search = request.GET.get("q", "").strip()
    if match_status in ("MATCHED", "AMBIGUOUS", "UNMATCHED"):
        items = items.filter(group__match_status=match_status)
    if rule:
        selected_rules = [value for value in rule if value not in ("__NO_MATCH__", "UNMATCHED")]
        condition = Q(group__rule__in=selected_rules)
        if any(value in rule for value in ("__NO_MATCH__", "UNMATCHED")):
            condition |= no_match_query()
        items = items.filter(condition)
    if search:
        items = items.filter(
            Q(transaction__project__code__icontains=search)
            | Q(transaction__atlas_label__icontains=search)
            | Q(transaction__source_id__icontains=search)
            | Q(transaction__sage_bap_number__icontains=search)
            | Q(transaction__sage_third_party_code__icontains=search)
            | Q(transaction__third_party_name__icontains=search)
        )
    if state:
        stale = CampaignReview.objects.filter(campaign_id=OuterRef("campaign_id"), line_id=OuterRef("pk"),
            decision__current=False).exclude(decision__version=0)
        items = items.annotate(review_stale=Exists(stale))
        needs_review = Q(state="DRAFT") | Q(review_stale=True) | Q(source_signature="", version__gt=0)
        condition = Q(pk__in=[])
        if "DRAFT" in state:
            condition |= needs_review
        if "VALIDATED" in state:
            condition |= Q(state="VALIDATED") & ~needs_review
        if "REJECTED" in state:
            condition |= Q(state="REJECTED") & ~needs_review
        items = items.filter(condition)
    if origins:
        items = items.filter(validation_source__in=origins)
    from .column_filters import REVIEW_COLUMNS, apply_columns, column_context, review_columns
    if any(request.GET.get(name + "_" + suffix) for name in ("bap_created", "bap_modified") for suffix in ("op", "value", "end")):
        items = review_columns(items)
    items, column_states = apply_columns(items, request, REVIEW_COLUMNS)
    size = request.GET.get("page_size", "50")
    size = int(size) if size in ("25", "50", "100") else 50
    items = items.annotate(work_priority=Case(When(no_match_query(), then=Value(1)), default=Value(0), output_field=IntegerField()))
    return items, {
        **organization_context,
        **column_context(request, column_states),
        "campaign": campaign,
        "project": selected_projects[0] if len(selected_projects) == 1 else "",
        "state": state,
        "rule": rule,
        "match_status": match_status,
        "search": search,
        "page_size": size,
        "filter_menus": [*organization_menus,
                         filter_menu("rule", "Règle", rules, ["__NO_MATCH__" if r == "UNMATCHED" else r for r in rule]),
                         filter_menu("state", "Décision", states, state),
                         filter_menu("validation_source", "Origine", [("AUTO", "Automatique"), ("MANUAL", "Manuelle")], origins)],
    }


@login_required
def review_list(request):
    """Présente Envoyé SAGE ou la façade de contrôles, avec filtres SQL multiples.

    GET uniquement en lecture ; union dans chaque dimension et intersection
    entre dimensions. Le défaut est À examiner, propositions avant cas manuels.
    Les anciennes URLs match_status restent acceptées, sans widget dédié.
    Les preuves sont chargées pour la seule page autorisée du portefeuille.
    Le filtre suit l'ordre partagé de la cascade, sans trier ses libellés.
    Département filtre le rattachement transcodifié de la campagne courante,
    dans le seul portefeuille autorisé, avant compte et pagination.
    Pôle réutilise ce circuit sur le périmètre visible, avec Hors DP historique.
    L'historique BAP est joint pour la seule page, hors tri et filtres métier.
    Le canal Comptabilisés incomplets délègue à une file projet distincte, sans
    modifier les lignes ni les décisions du parcours Envoyé SAGE.
    """
    if "REEXAMINE" in request.GET.getlist("state"):
        from .reexamination_views import reexamination_list
        return reexamination_list(request)
    if request.GET.get("view") == "controls":
        if request.GET.get('channel') == 'salary':
            from .salary_views import workspace
            return workspace(request)
        if request.GET.get("channel") == "incomplete":
            from .incomplete_views import project_list
            return project_list(request)
        from .global_views import control_workspace
        return control_workspace(request)
    items, filters = filtered_reviews(request)
    page = Paginator(items.order_by("work_priority", "transaction__project__code", "pk"), filters["page_size"]).get_page(
        request.GET.get("page")
    )
    rows = list(page.object_list)
    from .bap_history import attach_history
    attach_history(rows)
    groups = {
        row["group_id"]: row
        for row in LineReview.objects.filter(group_id__in={line.group_id for line in rows})
        .values("group_id")
        .annotate(
            n=Count("pk"),
            amounts=Count("transaction__total_project_charges"),
            atlas_total=Sum("transaction__total_project_charges"),
        )
    }
    for line in rows:
        decorate(line)
        summary = groups[line.group_id]
        line.atlas_count = summary["n"]
        line.sage_count = sum(len(candidate.get("rows", [])) for candidate in line.group.evidence)
        line.group_gap = (
            summary["atlas_total"] - line.group.sage_total
            if summary["amounts"] == summary["n"] and line.group.sage_total is not None
            else None
        )
    page.object_list = rows
    return render(
        request,
        "reconciliation/reviews.html",
        {
            **filters,
            "page": page,
            "page_range": page.paginator.get_elided_page_range(page.number, on_each_side=2),
        },
    )


def validation_redirect(request, line, collective=False):
    """Sign the pre-validation sorting position, independent of list membership."""
    query = request.GET.copy()
    query["completed"] = signing.dumps({
        "line": line.pk, "return": safe_return(query.get("return", "")),
        "priority": int(no_match_query_for_line(line)),
        "project": line.transaction.project.code,
        "group": line.group_id if collective else None,
    }, salt="review-navigation")
    return redirect(request.path + "?" + query.urlencode())


def no_match_query_for_line(line):
    return LineReview.objects.filter(pk=line.pk).filter(no_match_query()).exists()


def next_review_context(request, line, return_url):
    try:
        completed = signing.loads(request.GET.get("completed", ""), salt="review-navigation")
    except signing.BadSignature:
        return {}
    if completed["line"] != line.pk or completed["return"] != return_url:
        return {}
    from django.urls import resolve
    target = resolve(urlsplit(return_url).path)
    query = QueryDict(urlsplit(return_url).query)
    if target.url_name != "reviews" or query.get("view") == "controls" or "REEXAMINE" in query.getlist("state"):
        return {}
    origin = copy(request)
    origin.META = request.META.copy()
    origin.GET = query
    origin.resolver_match = target
    origin.session = {}
    items = filtered_reviews(origin)[0]
    priority, project = completed["priority"], completed["project"]
    items = items.filter(Q(work_priority__gt=priority) |
        Q(work_priority=priority, transaction__project__code__gt=project) |
        Q(work_priority=priority, transaction__project__code=project, pk__gt=line.pk))
    if completed["group"] is not None:
        items = items.exclude(group_id=completed["group"])
    # Even a list showing all decisions must skip already confirmed lines.
    following = next((candidate for candidate in items.order_by(
        "work_priority", "transaction__project__code", "pk").iterator()
        if candidate.state != "VALIDATED" or not is_current(candidate)), None)
    return {"navigation_complete": True, "next_review_url":
        reverse("reconciliation:review-detail", args=[following.pk]) + "?" + urlencode({"return": return_url}) if following else ""}


@login_required
def review_detail(request, pk):
    """Présente les preuves autorisées et délègue les décisions atomiques de la revue pk.

    GET est sans effet métier. POST contrôle versions/signature et conserve le
    parcours existant ; les actions Lot 2 pointent vers la ligne exacte de
    campagne, où les sources et montants retenus restent distincts. Retourne
    HTML/redirection, affiche les ValidationError et masque les lignes hors droits.
    Les champs calculés depuis la sélection sont signalés au service, qui recharge
    les preuves et recalcule leurs charges Decimal avant toute écriture.
    L'historique BAP de cette campagne est lu indépendamment de la décision,
    sans intégrer ses champs au formulaire.
    """
    line = get_object_or_404(visible(request.user), pk=pk)
    return_url = safe_return(request.GET.get("return", ""))
    decorate(line)
    from .bap_history import attach_history
    attach_history([line])
    inventory = CampaignInventory.objects.filter(campaign_id=line.campaign_id, business_key=line.transaction.business_key,
        present=True).select_related("adjustment", "inventory_match", "campaign").first() if line.campaign_id else None
    from .reexamination import pending_event
    if request.method == "GET" and inventory and pending_event(inventory):
        return redirect(reverse("reconciliation:inventory-detail", args=[inventory.pk]) +
                        "?" + urlencode({"return": return_url}) + "#reexamination")
    actions = line_actions(line, inventory)
    initial = {
        "request_id": uuid4(),
        "inventory_version": inventory.business_version if inventory else None,
        "version": line.version,
        "group_version": line.group.version,
        "source": signature(line),
        "comment": line.comment,
        "manual_refs": [e["ref"] for e in line.manual_assignment],
    }
    for name in ("status", "amount", "document", "date"):
        value = line.values.get(name, {"mode": "KEEP"})
        initial[name + "_mode"] = value["mode"]
        initial[name] = value.get("value")
    if not line.values and line.group.match_status == "MATCHED":
        initial.update(status_mode="SET", status="Comptabilisé")
        proofs = [row for candidate in line.group.evidence for row in candidate.get("rows", [])]
        for name, source in (("document", "Numéro pièce"), ("date", "Date comptable")):
            distinct = {
                str(row[source])[:10] if name == "date" else str(row[source])
                for row in proofs
                if row.get(source)
            }
            if len(distinct) == 1:
                initial[name + "_mode"] = "SET"
                initial[name] = distinct.pop()
        if line.group.lines.count() == 1 and line.group.sage_total is not None:
            initial.update(amount_mode="SET", amount=line.group.sage_total)
    from .multiple_review import candidates_for

    manual_candidates = list(candidates_for(line).values())
    from .validation_evidence import uses_confirmed_inventory, confirmed_inventory_options
    confirmed_inventory = None
    if uses_confirmed_inventory(line):
        try:
            confirmed_inventory = confirmed_inventory_options(line)
        except ValidationError as exc:
            confirmed_inventory = {"options": [], "message": " ; ".join(exc.messages)}
        # Une correspondance unique conserve le parcours sans sélection.
        manual_candidates = confirmed_inventory["options"] if (
            len(confirmed_inventory["options"]) > 1 or line.manual_assignment) else []
    form = LineReviewForm(
        request.POST if request.method == "POST" and request.POST.get("action") not in ("COLLECTIVE", "REVISE") else None,
        initial=initial,
        candidates=manual_candidates,
    )
    from .group_review import confirm_group, prepare_group
    from .review_operation import confirm_group_corrections, confirm_individual
    from .revision import RevisionForm, reopen_review, revision_correction
    collective = None
    collective_error = ""
    collective_request_id = str(uuid4())
    if line.group.lines.count() > 1:
        try:
            collective = prepare_group(line, request.user)
        except ValidationError as exc:
            collective_error = " ; ".join(exc.messages)
    if request.method == "POST" and request.POST.get("action") == "COLLECTIVE":
        assignments = {
            key.removeprefix("group_refs_"): request.POST.getlist(key)
            for key in request.POST if key.startswith("group_refs_")
        }
        try:
            if request.POST.get("group_request_id"):
                collective_request_id = request.POST["group_request_id"]
                count, amount = confirm_group_corrections(line.pk, request.user,
                    token=request.POST.get("collective_token", ""), assignments=assignments,
                    proposed_amounts={key.removeprefix("group_atlas_"): request.POST[key]
                                      for key in request.POST if key.startswith("group_atlas_")},
                    comment=request.POST.get("collective_comment", ""),
                    justification=request.POST.get("group_justification", ""),
                    request_id=collective_request_id)
            else:
                if any(key.startswith("group_atlas_") for key in request.POST):
                    raise ValidationError("Identifiant de demande manquant. Actualisez le formulaire avant de confirmer les montants.")
                count, amount = confirm_group(line.pk, request.user,
                    token=request.POST.get("collective_token", ""), assignments=assignments,
                    comment=request.POST.get("collective_comment", ""))
        except ValidationError as exc:
            collective_error = " ; ".join(exc.messages)
            if collective:
                collective["token"] = request.POST.get("collective_token", "")
                collective["comment"] = request.POST.get("collective_comment", "")
                collective["justification"] = request.POST.get("group_justification", "")
                for row in collective["rows"]:
                    row["proposed"] = request.POST.get(f"group_atlas_{row['line'].pk}", row["amount"])
                    row["refs"] = assignments.get(str(row["line"].pk), [])
                    row["selected"] = [entry for entry in collective["entries"] if entry["ref"] in row["refs"]]
        else:
            messages.success(request, f"Rapprochement collectif validé : {count} ligne(s) nouvellement validée(s), pour {amount:.2f} €.")
            return validation_redirect(request, line, collective=True)
    correction_for_revision = revision_correction(line) if actions["can_revise"] else None
    from .business import source_amount
    revision = RevisionForm(request.POST if request.method == "POST" and request.POST.get("action") == "REVISE" else None,
                            corrected=bool(correction_for_revision),
                            initial={"version": line.version, "group_version": line.group.version, "source": signature(line)})
    if request.method == "POST" and request.POST.get("action") == "COLLECTIVE":
        pass
    elif request.method == "POST" and request.POST.get("action") == "REVISE":
        if revision.is_valid():
            try:
                reopen_review(line.pk, request.user, version=revision.cleaned_data["version"],
                    group_version=revision.cleaned_data["group_version"], source=revision.cleaned_data["source"],
                    comment=revision.cleaned_data["comment"],
                    correction_action=revision.cleaned_data.get("correction_action") or "KEEP")
            except ValidationError as exc:
                revision.add_error(None, exc)
            else:
                messages.success(request, "Validation annulée et historisée. Vous pouvez rechercher une autre écriture Sage.")
                if inventory:
                    return redirect(reverse("reconciliation:inventory-detail", args=[inventory.pk]) + "?" +
                                    urlencode({"return": return_url}) + "#search")
                return redirect(request.get_full_path())
    elif request.method == "POST" and line.state == "VALIDATED" and not (
            request.POST.get("action") == "VALIDATED" and request.POST.get("request_id") and inventory):
        form.add_error(None, "Utilisez Réviser le rapprochement pour modifier une validation existante.")
    elif request.method == "POST" and form.is_valid():
        try:
            decision = dict(
                state=request.POST.get("action"),
                values=form.snapshot(),
                comment=form.cleaned_data["comment"],
                expected_version=form.cleaned_data["version"],
                expected_group_version=form.cleaned_data["group_version"],
                expected_source=form.cleaned_data["source"],
                acknowledge=request.POST.get("action") == "VALIDATED",
                manual_refs=form.cleaned_data["manual_refs"],
                selection_autofill=form.cleaned_data["selection_auto"],
                # La soumission enregistre le choix manuel ; Valider accepte
                # les risques recalculés. Les commentaires restent contrôlés.
                manual_confirm=True,
                multiple_confirm=request.POST.get("action") == "VALIDATED",
            )
            if request.POST.get("action") == "VALIDATED" and form.cleaned_data.get("request_id") and inventory:
                confirm_individual(line.pk, request.user,
                    proposed_amount=request.POST.get("atlas_proposed") if "atlas_proposed" in request.POST else None,
                    justification=form.cleaned_data["correction_justification"],
                    request_id=form.cleaned_data["request_id"],
                    inventory_version=form.cleaned_data["inventory_version"], **decision)
            else:
                if "atlas_proposed" in request.POST:
                    from .business import retained_amount
                    proposed = form.cleaned_data["atlas_proposed"]
                    if inventory is None or proposed != retained_amount(inventory):
                        raise ValidationError("Une correction Atlas doit être confirmée avec un rapprochement validé.")
                decide(line.pk, request.user, **decision)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Décision enregistrée et historisée pour cette ligne.")
            if request.POST.get("action") == "VALIDATED":
                return validation_redirect(request, line)
            return redirect(request.get_full_path())
    siblings = list(visible(request.user).filter(group=line.group))
    total = Decimal("0")
    missing = 0
    for sibling in siblings:
        sibling.allocated = effective(sibling)["amount"]
        decorate(sibling)
        if sibling.state == "REJECTED" or sibling.stale:
            sibling.allocated = None
        if sibling.allocated is None:
            missing += 1
        else:
            total += sibling.allocated
    candidates = [
        {
            "id": candidate.get("id"),
            "rows": [
                {
                    "document": row.get("Numéro pièce"),
                    "bap": row.get("Référence"),
                    "date": row.get("Date comptable"),
                    "label": row.get("Libellé pièce"),
                    "amount": row.get("Charges (Dépenses)"),
                    "third_party": row.get("Code Tiers - Tiers doc Orig"),
                    "third_party_name": row.get("Nom du Tiers"),
                }
                for row in candidate.get("rows", [])
            ],
        }
        for candidate in line.group.evidence
        if candidate.get("rows")
    ]
    campaign_snapshot = line.campaign_reviews.select_related("group").filter(campaign_id=line.campaign_id).first() if line.campaign_id else None
    from .review_workspace import workspace_context
    workspace = workspace_context(line, siblings, collective, manual_candidates, {
        **actions, "individual_error": form.is_bound or revision.is_bound,
    })
    if confirmed_inventory is not None:
        workspace["sage_count"] = len(confirmed_inventory["options"])
    workspace["individual"]["proposed"] = request.POST.get("atlas_proposed", workspace["individual"].get("current")) if form.is_bound else workspace["individual"].get("current")
    if collective:
        for row in collective["rows"]:
            row.setdefault("proposed", row["amount"])
    from .decision_effects import displayed_review
    resolved, decision_read_error = displayed_review(inventory, line)
    return render(
        request,
        "reconciliation/review_detail.html",
        {
            **(next_review_context(request, line, return_url) if actions["confirmed"] and request.GET.get("return") else {}),
            "collective": collective,
            "workspace": workspace,
            "collective_request_id": collective_request_id,
            "revision_correction": correction_for_revision,
            "revision_source_amount": source_amount(correction_for_revision) if correction_for_revision else None,
            "collective_error": collective_error,
            "piece_check": campaign_snapshot.group.data.get("piece_coherence") if campaign_snapshot else None,
            "piece_active": bool(line.campaign_id and line.campaign.metadata.get("piece_coherence_mode") == "ACTIVE"),
            "piece_assignment": line.automatic_assignment,
            "line": line,
            "business_inventory": inventory,
            "actions": actions, "revision": revision,
            "resolved": resolved,
            "decision_read_error": decision_read_error,
            "manual_candidates": manual_candidates,
            "confirmed_inventory": confirmed_inventory,
            "selection_restore": {name: {"mode": initial.get(name + "_mode", "KEEP"),
                "value": "" if initial.get(name) is None else str(initial[name])}
                for name in ("amount", "document", "date")},
            "form": form,
            "return_url": return_url,
            "edit_fields": [
                {
                    "mode": form[name + "_mode"],
                    "value": form[name],
                    "name": name,
                    "source": getattr(line.transaction, source),
                }
                for name, source in (
                    ("status", "bap_status"),
                    ("amount", "total_sage_charges"),
                    ("document", "sage_document_number"),
                    ("date", "accounting_date"),
                )
            ],
            "siblings": siblings,
            "total": total,
            "missing": missing,
            "gap": total - line.group.sage_total if line.group.sage_total is not None else None,
            "stale": bool(line.version and not is_current(line)),
            "auto_control_invalidated": bool(line.validation_source == "AUTO" and campaign_snapshot
                                             and campaign_snapshot.comparison == "CARRIED"
                                             and campaign_snapshot.fingerprint == signature(line)),
            "campaign_snapshot": campaign_snapshot,
            "candidates": candidates,
            "events": list(history_rows(line.events.select_related("actor")[:50])),
            "allocation_context": {
                "others": str(
                    sum(
                        s.allocated for s in siblings if s.pk != line.pk and s.allocated is not None
                    )
                ),
                "missing_others": sum(s.allocated is None for s in siblings if s.pk != line.pk),
                "source": str(line.transaction.total_sage_charges)
                if line.transaction.total_sage_charges is not None
                else None,
                "target": str(line.group.sage_total) if line.group.sage_total is not None else None,
            },
        },
    )


@login_required
def conservation_export(request):
    """Exporte les corrections valides sans y mélanger les brouillons ou refus."""
    campaign = Campaign.objects.filter(is_current=True).first()
    if campaign:
        from .campaign_views import campaign_export

        return campaign_export(request, campaign.pk)
    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = 'attachment; filename="conservation-validee.xlsx"'
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("Corrections validées")
    sheet.append(
        [
            "Id",
            "Code projet",
            "Année",
            "Statut BAP",
            "Total charges SAGE (€)",
            "N° pièce SAGE",
            "Date comptable",
            "Commentaire",
            "Version",
            "Signature source",
        ]
    )
    items = visible(request.user).filter(state="VALIDATED")
    project = request.GET.get("project", "").strip()
    if project:
        items = items.filter(transaction__project__code=project)
    for line in items.iterator():
        if not is_current(line):
            continue
        resolved = effective(line)
        cells = []
        for value in [
            line.transaction.source_id,
            line.transaction.project.code,
            line.transaction.fiscal_year,
            resolved["status"],
            resolved["amount"],
            resolved["document"],
            resolved["date"],
            line.comment,
            line.version,
            line.source_signature,
        ]:
            cell = WriteOnlyCell(sheet, value)
            if isinstance(value, str):
                cell.data_type = "s"
            cells.append(cell)
        sheet.append(cells)
    workbook.save(response)
    return response
