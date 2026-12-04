"""Project-level organizational facets, shared by server filtering and the UI.

Each project has one campaign association; poles may span departments. Options
therefore follow actual pairs, never an assumed unique department per pole.
Only authorized project references are exposed; no financial rows leave SQL.
"""

from .departments import MISSING
from .journey import filter_menu, selections
from .models import CampaignDepartment


def cascade_filters(rows, campaign, request, codes, code_field="project_code"):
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
    departments = sorted({row[1] for row in references})
    chosen_departments = selections(request.GET, "department", departments)
    department_rows = [row for row in references if not chosen_departments or row[1] in chosen_departments]
    poles = sorted({row[2] for row in department_rows})
    chosen_poles = selections(request.GET, "pole", poles)
    compatible = [row[0] for row in department_rows if not chosen_poles or row[2] in chosen_poles]
    chosen_projects = selections(request.GET, "project", compatible)
    if chosen_departments or chosen_poles or chosen_projects:
        rows = rows.filter(**{code_field + "__in": chosen_projects or compatible})
    menus = [filter_menu("department", "Département", [(value, "Non renseigné" if value == MISSING else value) for value in departments], chosen_departments),
             filter_menu("pole", "Pôle", [(value, value) for value in poles], chosen_poles),
             filter_menu("project", "Projet", [(value, value) for value in compatible], chosen_projects)]
    removed = [name for name, chosen in (("pole", chosen_poles), ("project", chosen_projects))
               if any(value and value not in chosen for value in request.GET.getlist(name))]
    return rows, menus, {"organization_cascade": {"references": references, "missing": MISSING},
        "organization_notice": "Des sélections incompatibles avec le périmètre ont été retirées." if removed else ""}
