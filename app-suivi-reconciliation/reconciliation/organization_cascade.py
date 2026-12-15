"""Project-level organizational facets, shared by server filtering and the UI.

Each project has one campaign association; poles may span departments. Options
therefore follow actual pairs, never an assumed unique department per pole.
Only authorized project references are exposed; no financial rows leave SQL.
"""

from .departments import MISSING
from .journey import filter_menu, selections
from .models import CampaignDepartment


def remembered_scope(request, campaign, view_codes, *, project_search=True):
    """Merge only organizational choices; an explicit empty value clears them."""
    if not hasattr(request, "session"):
        return
    target = getattr(request, "resolver_match", None)
    if target and target.url_name != "reviews":
        return
    from .campaign_views import projects_for
    previous = request.session.get("reconciliation_scope", {})
    query = request.GET.copy()
    explicit_project = "project" in query
    search = query.get("q", "").strip()
    codes = set(view_codes)
    requested = set(query.getlist("project") if explicit_project else previous.get("project", [])) - {""}
    if (campaign and campaign.metadata.get("department_policy") or requested - codes or campaign and search and search not in codes):
        codes = set(projects_for(request.user).values_list("code", flat=True))
    if project_search and search in codes:
        query.setlist("project", [search])
        query.pop("q", None)
        explicit_project = True
    department_changed = "department" in query and query.getlist("department") != previous.get("department", [])
    for name in ("department", "project"):
        if name not in query:
            query.setlist(name, previous.get(name, []))
    projects = [] if "" in query.getlist("project") else [code for code in query.getlist("project") if code in codes]
    associations = dict(CampaignDepartment.objects.filter(campaign=campaign, project_code__in=codes)
                        .values_list("project_code", "consolidated")) if campaign and campaign.metadata.get("department_policy") else {}
    departments = query.getlist("department")
    allowed_departments = {associations.get(code) or MISSING for code in codes}
    departments = [] if "" in departments else [value for value in departments if value in allowed_departments]
    query.setlist("department", departments or [""])
    project_changed = projects != [code for code in previous.get("project", []) if code in codes]
    if explicit_project and len(projects) == 1 and (project_changed or not department_changed):
        if departments and "" not in departments and any((associations.get(code) or MISSING) not in departments for code in projects):
            query.setlist("department", list(dict.fromkeys(associations.get(code) or MISSING for code in projects)))
            query.pop("pole", None)
    elif department_changed and departments and "" not in departments:
        projects = [code for code in projects if (associations.get(code) or MISSING) in departments]
    query.setlist("project", projects or [""])
    request.GET = query
    # Detail links and pagination must carry the effective inherited scope too.
    request.META["QUERY_STRING"] = query.urlencode()
    current = {name: query.getlist(name) for name in ("department", "project")}
    if current != previous:
        request.session["reconciliation_scope"] = current


def cascade_filters(rows, campaign, request, codes, code_field="project_code", *, project_search=True):
    remembered_scope(request, campaign, codes, project_search=project_search)
    target = getattr(request, "resolver_match", None)
    remembered = hasattr(request, "session") and (not target or target.url_name == "reviews")
    if remembered:
        codes = list(dict.fromkeys([*codes, *(value for value in request.GET.getlist("project") if value)]))
    associations = {}
    metadata = campaign.metadata if campaign else {}
    if campaign and (metadata.get("department_policy") or metadata.get("pole_policy")):
        associations = {code: (department, pole) for code, department, pole in
            CampaignDepartment.objects.filter(campaign=campaign, project_code__in=codes)
            .values_list("project_code", "consolidated", "pole")}
    references = []
    for code in codes:
        department, pole = associations.get(code, ("", "Hors DP"))
        references.append([code,
            department if metadata.get("department_policy") and department else MISSING,
            pole if metadata.get("pole_policy") and pole else "Hors DP"])
    departments = {row[1] for row in references}
    if remembered:
        departments.update(value for value in request.GET.getlist("department") if value)
    departments = sorted(departments)
    chosen_departments = selections(request.GET, "department", departments)
    department_rows = [row for row in references if not chosen_departments or row[1] in chosen_departments]
    poles = sorted({row[2] for row in department_rows})
    chosen_poles = selections(request.GET, "pole", poles)
    compatible = [row[0] for row in department_rows if not chosen_poles or row[2] in chosen_poles]
    chosen_projects = selections(request.GET, "project", compatible)
    removed = [name for name, chosen in (("pole", chosen_poles), ("project", chosen_projects))
               if any(value and value not in chosen for value in request.GET.getlist(name))]
    if remembered and request.GET.getlist("project") != (chosen_projects or [""]):
        query = request.GET.copy()
        query.setlist("project", chosen_projects or [""])
        request.GET = query
        request.META["QUERY_STRING"] = query.urlencode()
        request.session["reconciliation_scope"] = {
            name: query.getlist(name) for name in ("department", "project")}
    if chosen_departments or chosen_poles or chosen_projects:
        rows = rows.filter(**{code_field + "__in": chosen_projects or compatible})
    menus = [filter_menu("department", "Département", [(value, "Non renseigné" if value == MISSING else value) for value in departments], chosen_departments),
             filter_menu("pole", "Pôle", [(value, value) for value in poles], chosen_poles),
             filter_menu("project", "Projet", [(value, value) for value in compatible], chosen_projects)]
    from .matrix import matrix_filter
    rows, matrix_menu = matrix_filter(rows, campaign, request, code_field)
    menus.append(matrix_menu)
    return rows, menus, {"organization_cascade": {"references": references, "missing": MISSING},
        "organization_notice": "Des sélections incompatibles avec le périmètre ont été retirées." if removed else ""}
