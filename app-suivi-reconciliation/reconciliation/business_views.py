"""Détail métier de campagne : correction, recherche et confirmation explicites."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from reconciliation_contract import money
from reconciliation_contract.sage_inventory import CAPABILITY

from .business import (affected_keys, cancel_inventory_link, confirm_inventory_link,
                       correct_inventory, line_for, retained_amount, search_sage,
                       selection_summary, source_amount)
from .business_forms import AdjustmentForm, BusinessActionForm, CancelLinkForm, SageSearchForm, IncompleteWorkflowForm, ManualWorkflowForm
from .journey import safe_return
from .campaign_views import inventory_for


@login_required
@require_http_methods(["GET", "POST"])
def inventory_detail(request, pk):
    """Présente une ligne Atlas exacte et les deux actions Lot 2 autorisées.

    `pk` identifie CampaignInventory, filtré par publication et portefeuille.
    GET/recherche/prévisualisation sont sans effet métier. POST délègue aux
    services atomiques (versions, UUID, corrections, capacité et audit).
    Retourne HTML ou redirection après succès ; les erreurs métier sont affichées
    dans le formulaire, les accès hors périmètre répondent 404.
    Le mode UX reste stable (recherche par défaut), ou suit le formulaire soumis
    pour rendre ses erreurs visibles. Aucun champ d'un autre mode n'est traité.
    Le BAP affiché vient uniquement de l'inventaire ou de la photographie Atlas
    de cette campagne ; la recherche montre la référence native de Sage.
    Les incomplets affichent référence, écarts exacts et indices sur 25 candidats,
    sans remplacer le montant source absent ni créer de décision lors d'un GET.
    """
    from .reduced_views import removed_inventory_response
    removed = removed_inventory_response(request.user, pk)
    if removed is not None:
        return removed
    inventory = get_object_or_404(inventory_for(request.user).select_related(
        "campaign", "adjustment", "inventory_match__actor", "adjustment__actor"), pk=pk)
    initial = {"version": inventory.business_version}
    adjustment = getattr(inventory, "adjustment", None)
    from .incomplete_accounting import missing_labels, comparison_amount
    diagnostic = missing_labels(inventory)
    enhanced = bool(diagnostic)
    sent = inventory.data.get("bap_status") == "Envoyé SAGE"
    from .reexamination import pending_event
    pending = pending_event(inventory)
    from .campaign_views import projects_for
    history_visible = bool(pending and projects_for(request.user).filter(
        code=pending.after.get("source", {}).get("project_code", inventory.project_code)).exists())
    correction_initial = {**initial, "reason": adjustment.reason if adjustment and adjustment.active else "AMOUNT",
                          "amount": comparison_amount(inventory)}
    if pending and history_visible and pending.after.get("adjustment"):
        correction_initial.update(pending.after["adjustment"])
    action = request.POST.get("action", "") if request.method == "POST" else ""
    from .reexamination_resolution import ReexaminationForm, resolve_reexamination
    reexamination = ReexaminationForm(request.POST if action == "resolve_reexamination" else None,
        inventory=inventory, pending=pending, history_visible=history_visible,
        initial={**initial, "pending_id": pending.pk, "correction_action": "KEEP" if
                 pending.after.get("adjustment") and history_visible else "SOURCE", "review_action": "NONE",
                 "treatment": "MODIFY"},
        auto_id="reexamination_%s") if pending else None
    reex_ui = {}
    if pending:
        from .reexamination_ui import presentation
        from .review import is_current
        reex_line = line_for(inventory)
        reex_link = getattr(inventory, "inventory_match", None)
        reex_confirmed = bool(reex_line and reex_line.state == "VALIDATED" and is_current(reex_line)
            or not reex_line and reex_link and reex_link.active)
        reex_ui = presentation(inventory, pending, request.user, reexamination,
                               history_visible, reex_confirmed, reex_line)
        reexamination.previous_available = reex_ui["previous"]["available"]
        if reex_line and reex_line.state in ("VALIDATED", "REJECTED") or reex_link and reex_link.active:
            reexamination.fields["replace_existing"].required = True
    if action == "resolve_reexamination" and reexamination and reexamination.is_valid():
        values = reexamination.cleaned_data
        try:
            from .partial_allocation import posted_amounts
            resolve_reexamination(pk, request.user, version=values["version"], pending_id=values["pending_id"],
                request_id=values["request_id"], comment=values["comment"],
                correction_action=values["correction_action"], review_action=values["review_action"],
                amount=values["amount"], entry_ids=request.POST.getlist("entries"),
                amounts=posted_amounts(request.POST) if values["review_action"] == "SELECT" else None)
        except ValidationError as exc:
            from .reexamination_ui import resolution_error
            reexamination.add_error(None, resolution_error(exc))
        else:
            messages.success(request, "Réexamen résolu et historisé.")
            return redirect(request.get_full_path())
    correction = AdjustmentForm(request.POST if action == "correct" else None, inventory=inventory,
                                initial=correction_initial, auto_id="correction_%s")
    operation_class = ManualWorkflowForm if sent else BusinessActionForm
    operation = operation_class(request.POST if action and action != "correct" else None, initial=initial, auto_id="operation_%s")
    cancellation = CancelLinkForm(request.POST if action == "cancel_link" else None, initial=initial, auto_id="cancel_%s")
    preview = None
    workflow_action = enhanced and action in ("workflow_preview", "workflow_confirm")
    workflow_form = IncompleteWorkflowForm(request.POST if workflow_action else None, initial=initial, auto_id="workflow_%s")
    selected_entries = request.POST.getlist("entries") if request.method == "POST" else request.GET.getlist("entries")
    selected_entries = list(dict.fromkeys(str(value) for value in selected_entries))[:100]
    if workflow_action and workflow_form.is_valid():
        from .incomplete_workflow import confirm_workflow, workflow_summary
        values = workflow_form.cleaned_data
        try:
            if action == "workflow_confirm":
                confirm_workflow(pk, request.user, entry_ids=request.POST.getlist("entries"), values=values)
                messages.success(request, "Rapprochement validé. La correction éventuelle et l’association ont été enregistrées.")
                from .inventory_navigation import confirmed_redirect
                return confirmed_redirect(request, inventory)
            if values["version"] != inventory.business_version:
                raise ValidationError("Cette ligne a changé. Actualisez avant de confirmer.")
            preview = workflow_summary(inventory, request.user, request.POST.getlist("entries"), values)
        except ValidationError as exc:
            workflow_form.add_error(None, exc)
            # Keep all fields and selected IDs. A failed confirmation never writes.
            if action == "workflow_confirm":
                try:
                    preview = workflow_summary(inventory, request.user, request.POST.getlist("entries"), values)
                except ValidationError:
                    pass
    if request.method == "POST" and not workflow_action and action != "resolve_reexamination":
        form = correction if action == "correct" else cancellation if action == "cancel_link" else operation
        if form.is_valid():
            try:
                values = form.cleaned_data
                options = {"expected_version": values["version"], "request_id": values["request_id"], "comment": values["comment"]}
                if action == "correct":
                    correct_inventory(pk, request.user, reason=values["reason"], amount=values["amount"], **options)
                elif action == "cancel_correction":
                    correct_inventory(pk, request.user, cancel=True, **options)
                elif action == "preview":
                    if values["version"] != inventory.business_version:
                        raise ValidationError("Cette ligne a changé. Actualisez avant de confirmer.")
                    from .partial_allocation import posted_amounts
                    if sent:
                        from .incomplete_workflow import workflow_summary
                        preview = workflow_summary(inventory, request.user, request.POST.getlist("entries"), values,
                                                   amounts=posted_amounts(request.POST))
                    else:
                        preview = selection_summary(inventory, request.user, request.POST.getlist("entries"), amounts=posted_amounts(request.POST))
                elif action == "confirm":
                    from .partial_allocation import posted_amounts
                    if sent:
                        from .incomplete_workflow import confirm_workflow
                        confirm_workflow(pk, request.user, entry_ids=request.POST.getlist("entries"),
                                         values=values, amounts=posted_amounts(request.POST))
                    else:
                        confirm_inventory_link(pk, request.user, entry_ids=request.POST.getlist("entries"),
                                               replace_existing=values["replace_existing"], amounts=posted_amounts(request.POST), **options)
                elif action == "cancel_link":
                    cancel_inventory_link(pk, request.user, **options)
                else:
                    raise ValidationError("Action inconnue.")
            except ValidationError as exc:
                form.add_error(None, exc)
                if action == "confirm":
                    try:
                        from .partial_allocation import posted_amounts
                        if sent:
                            from .incomplete_workflow import workflow_summary
                            preview = workflow_summary(inventory, request.user, request.POST.getlist("entries"),
                                                       {"apply_correction": False}, amounts=posted_amounts(request.POST))
                        else:
                            preview = selection_summary(inventory, request.user, request.POST.getlist("entries"), amounts=posted_amounts(request.POST))
                    except ValidationError:
                        pass
            else:
                if action != "preview":
                    if action in ("correct", "cancel_correction"):
                        messages.success(request, "Correction annulée. Les montants retenus ont été actualisés."
                            if action == "cancel_correction" else "Correction financière enregistrée. Les contrôles concernés ont été actualisés.")
                        from .inventory_navigation import correction_redirect
                        return correction_redirect(request, cancelled=action == "cancel_correction")
                    messages.success(request, "Action enregistrée. Les contrôles concernés ont été actualisés.")
                    if action == "confirm":
                        from .inventory_navigation import confirmed_redirect
                        return confirmed_redirect(request, inventory)
                    if enhanced:
                        query = request.GET.copy()
                        query["outcome"] = "updated"
                        query.pop("entries", None)
                        return redirect(request.path + "?" + query.urlencode())
                    return redirect(request.get_full_path())
    manual_summary_open = sent and action in ("preview", "confirm")
    if manual_summary_open and preview is None:
        # Une erreur de formulaire ou une capacité devenue insuffisante garde le
        # récapitulatif et ses erreurs visibles, sans simuler une validation.
        try:
            from .incomplete_workflow import workflow_summary
            from .partial_allocation import posted_amounts
            preview = workflow_summary(inventory, request.user, request.POST.getlist("entries"),
                                       {"apply_correction": False}, amounts=posted_amounts(request.POST))
        except ValidationError:
            pass
    search = SageSearchForm(request.GET, auto_id="search_%s")
    if pending:
        for field in search.fields.values():
            field.widget.attrs["form"] = "reex-search"
    page, search_error = None, ""
    if inventory.campaign.is_current and search.is_valid():
        try:
            page = Paginator(search_sage(inventory, request.user, search.cleaned_data), 25).get_page(request.GET.get("page"))
        except ValidationError as exc:
            search_error = " ; ".join(exc.messages)
    link = getattr(inventory, "inventory_match", None)
    keys = affected_keys(inventory)
    controls = list(inventory.campaign.global_controls.filter(key__in=keys).order_by("key"))
    for control in controls:
        control.result = control.current_data or control.data
        from .partial_allocation import piece_available
        control.available = piece_available(control.result)
    odg_group = next((c.result["odg"] for c in controls if c.result.get("odg") and c.result.get("auto_validated")), None)
    if page:
        entries = list(page.object_list)
        entry_keys = {e.control_key for e in entries}
        capacities = {c.key: c.current_data or c.data for c in inventory.campaign.global_controls.filter(key__in=entry_keys)}
        for entry in entries:
            entry.reex_selected = str(entry.pk) in request.POST.getlist("entries")
            data = capacities.get(entry.control_key)
            from .partial_allocation import piece_available
            entry.available = piece_available(data)
        from .partial_allocation import entry_balances
        balances = entry_balances(inventory, entries)
        reference = comparison_amount(inventory)
        previous_parts = {a.entry_id: a.amount for a in link.allocations.filter(active=True)} if link and link.active else {}
        for entry in entries:
            entry.entry_available = balances[entry.pk]
            entry.occupied = entry.entry_available is None or entry.entry_available == 0 or entry.amount * entry.entry_available <= 0
            proposed = reference if reference is not None and entry.entry_available is not None and reference * entry.entry_available > 0 else entry.entry_available
            if proposed is not None and entry.entry_available is not None and abs(proposed) > abs(entry.entry_available):
                proposed = entry.entry_available
            entry.default_amount = previous_parts.get(entry.pk, proposed)
            entry.proposed_amount = request.POST.get(f"allocation_{entry.pk}", entry.default_amount)
        page.object_list = entries
        from .assignment_display import attach_validated_assignments
        attach_validated_assignments(entries, inventory.campaign, request.user)
    reex_offpage = []
    if pending and request.method == "POST":
        visible_ids = {str(entry.pk) for entry in page.object_list} if page else set()
        selected_ids = [value for value in selected_entries if value.isdecimal() and value not in visible_ids]
        if selected_ids:
            try:
                reex_offpage = list(search_sage(inventory, request.user).filter(pk__in=selected_ids))
            except ValidationError:
                pass
        for entry in reex_offpage:
            entry.reex_amount = request.POST.get(f"allocation_{entry.pk}", str(entry.amount))
    line = line_for(inventory)
    from .presentation import inventory_baps
    inventory.atlas_bap = inventory_baps([inventory], inventory.campaign)[inventory.pk]
    if page and diagnostic:
        from .incomplete_candidates import candidate_clues
        reference = comparison_amount(inventory)
        for entry in page.object_list:
            entry.clues = candidate_clues(inventory, entry, inventory.atlas_bap)
            amount = money(entry.data["entry"].get("amount"))
            entry.reference_gap = reference - amount if reference is not None and amount is not None else None
    from .review import effective, is_current
    confirmed = bool(line and line.state == "VALIDATED" and is_current(line) or
                     not line and link and link.active and link.adjustment_version == (adjustment.version if adjustment else 0))
    original, retained = source_amount(inventory), retained_amount(inventory)
    events_page = Paginator(inventory.business_events.select_related("actor").order_by("-pk"), 25).get_page(request.GET.get("history_page"))
    from .history import decorate_events
    decorate_events(events_page)
    origin_projects = {event.after.get("source", {}).get("project_code") for event in events_page}
    allowed_origins = {inventory.project_code} | set(projects_for(request.user).filter(
        code__in=origin_projects - {None, inventory.project_code}).values_list("code", flat=True))
    for event in events_page:
        origin = event.after.get("source", {}).get("project_code")
        if origin and origin not in allowed_origins:
            # Masquage de présentation uniquement : l'audit stocké reste intact.
            event.before, event.after = {}, {}
        event.display_decision = event.after.get("current_decision") or (
            event.after.get("decision") if event.kind != "CARRY_PENDING" else None)
    from .decision_effects import displayed_review
    previous_values, decision_read_error = (displayed_review(inventory, line)
        if line and line.state == "VALIDATED" else (None, None))
    context = {
        "inventory": inventory, "source_amount": source_amount(inventory), "retained": retained_amount(inventory),
        "sage_missing_labels": diagnostic, "search_reference": comparison_amount(inventory),
        "correction_gap": retained - original if retained is not None and original is not None else None,
        "correction": correction, "operation": operation, "search": search, "page": page,
        "preview": preview, "search_error": search_error, "adjustment": adjustment, "link": link,
        "sent_detail": sent, "manual_summary_open": manual_summary_open,
        "cancellation": cancellation, "confirmed": confirmed,
        "validated_decision": {"decision_tone": "success", "decision_label": "Validé"},
        "previous_values": previous_values, "decision_read_error": decision_read_error,
        "return_url": safe_return(request.GET.get("return", ""),
                                  reverse("reconciliation:campaign", args=[inventory.campaign_id]) + "?tab=inventory"),
        "revision_open": not confirmed or bool(action) or request.GET.get("revise") == "1" or
                         request.GET.get("mode") in ("search", "correct"),
        "business_mode": ("correct" if action in ("correct", "cancel_correction") else "search") if action else
                         ("correct" if request.GET.get("mode") == "correct" else "search"),
        "carry_pending": pending, "carry_event": inventory.business_events.filter(kind="CARRY").first(),
        "reexamination": reexamination, "reex_history_visible": history_visible,
        "reex_ui": reex_ui,
        "reex_offpage": reex_offpage,
        "allocations": link.allocations.filter(active=True).select_related("entry") if link else [],
        "odg_group": odg_group,
        "requires_replace": bool(odg_group or preview and preview.get("requires_odg_replace")
                                 or link and link.active or line and line.version and line.state in ("VALIDATED", "REJECTED")),
        "controls": controls, "controls_available": CAPABILITY in inventory.campaign.metadata.get("capabilities", []),
        "events": events_page,
        "readonly": not inventory.campaign.is_current or not inventory.present,
    }
    from .zero_incomplete import treated_zero_ids
    context["treated_zero"] = inventory.pk in treated_zero_ids([inventory], inventory.campaign)
    from .inventory_navigation import financial_navigation, navigation_context
    context.update(financial_navigation(context["return_url"]))
    context["corrected_decision"] = {"decision_tone": "success", "decision_label": "Corrigée"}
    context["correction_completed"] = bool(request.method == "GET" and adjustment and (
        request.GET.get("outcome") == "corrected" and adjustment.active
        or request.GET.get("outcome") == "correction_cancelled" and not adjustment.active))
    if confirmed:
        context.update(navigation_context(request, inventory, line))
    if enhanced and not pending:
        from .incomplete_workflow import tolerance_for
        from .incomplete_accounting import current_manual_link
        visible_ids = {str(entry.pk) for entry in page.object_list} if page else set()
        if page:
            for entry in page.object_list:
                entry.workflow_selected = str(entry.pk) in selected_entries
        back_query = request.GET.copy()
        back_query["workspace"] = "1"
        back_query.setlist("entries", selected_entries)
        back_query.pop("outcome", None)
        context.update(incomplete_workflow=True, workflow_form=workflow_form,
            review_tolerance=tolerance_for(inventory), selected_entries=selected_entries,
            selected_count=len(selected_entries), workflow_summary_open=workflow_action,
            selected_offpage=[value for value in selected_entries if value not in visible_ids],
            workflow_search_url=request.path + "?" + back_query.urlencode(),
            confirmed=bool(current_manual_link(inventory)) or bool(line and line.state == "VALIDATED" and is_current(line)),
            revision_open=bool(action) or request.GET.get("workspace") == "1" or request.GET.get("revise") == "1",
            workflow_outcome=request.GET.get("outcome", ""))
        if request.headers.get("X-Incomplete-Workflow") == "1":
            part = request.headers.get("X-Workflow-Part", "")
            if request.GET.get("outcome"):
                target, template = "detail", "reconciliation/inventory_detail_content.html"
            elif workflow_action:
                target, template = "summary", "components/incomplete_summary.html"
            elif request.method == "GET" and part == "results":
                target, template = "results", "components/incomplete_candidates.html"
            elif request.method == "POST" and action in ("correct", "cancel_correction"):
                target, template = "correction", "components/incomplete_correction.html"
            else:
                target, template = "workspace", "components/incomplete_workspace.html"
            context["partial_response"] = True
            return JsonResponse({"target": target, "html": render_to_string(template, context, request=request),
                                 "confirmed": context["confirmed"], "correction_completed": context["correction_completed"],
                                 "version": inventory.business_version})
    return render(request, "reconciliation/inventory_detail.html", context)
