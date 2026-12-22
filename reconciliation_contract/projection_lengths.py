"""Limites des colonnes de projection, sans altérer les preuves ou identifiants."""

# Le code budgétaire est un texte source libre (migration 0043), pas une clé SQL.
PROJECTION_TEXT_LIMITS = {
    "Id": ("reference", 100), "Code projet": ("Project.code", 50),
    "Libellé projet": ("source_project_label", 255), "Activité": ("activity", 255),
    "Libellé ATLAS": ("label", 255), "Nature de dépense (ATLAS)": ("atlas_expense_nature", 255),
    "Code tiers SAGE": ("sage_third_party_code", 100), "Nom du tiers": ("third_party_name", 255),
    "N° BAP (SAGE)": ("sage_bap_number", 100), "Statut BAP": ("atlas_status_source", 80),
    "Lieu de paiement": ("payment_location", 255), "Moyen de paiement": ("payment_method", 100),
    "N° pièce SAGE": ("sage_document_number", 100),
    "Suggestion - Statut BAP": ("suggestion_bap_status", 100),
    "Suggestion - N° pièce SAGE": ("suggestion_sage_document_number", 100),
}


def validate_projection_text(raw, *, number, context="Ligne"):
    for column, (field, maximum) in PROJECTION_TEXT_LIMITS.items():
        value = str(raw.get(column) or "").strip()
        if column == "Code projet":
            value = value.upper()
        if len(value) > maximum:
            raise ValueError(
                f"{context} {number}, champ {field} : longueur {len(value)}, maximum {maximum}; "
                f"identifiant={str(raw.get('Id') or '')[:40]!r}."
            )
