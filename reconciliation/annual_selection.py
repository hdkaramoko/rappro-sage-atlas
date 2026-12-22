"""Sélection annuelle vectorisée Atlas, sans modification des sources sur disque."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import perf_counter

import pandas as pd

DOCUMENT_PATTERNS = (
    r"^[A-Z]{3}\d{2}(\d{2})(\d{2})\d{4}$",
    r"^[A-Z]{3}\d{2}(\d{2})(\d{2})\d{6}$",
    r"^[A-Z]{3}\d{3}(\d{2})(\d{2})\d{6}$",
)
BAP_PATTERNS = (r"^(?:BAP(?:PJT|ETR|AVA)|AVO(?:PJT|ETR))(\d{2})(\d{2})\d{5}$",)
TRACE_COLUMNS = (
    "ID Atlas", "Code projet", "Feuille source", "Statut Atlas", "Année JDD originale",
    "Année normalisée", "Critère de rattachement", "Date comptable", "Numéro de pièce SAGE",
    "Numéro de BAP", "Total charges SAGE", "Total charges projet",
)


def column(frame, name):
    return frame[name] if name in frame else pd.Series(pd.NA, index=frame.index, dtype="object")


def numeric_year(values):
    values = values.astype("string").str.replace(r"[ \u00a0\u202f]", "", regex=True)
    number = pd.to_numeric(values, errors="coerce")
    return number.where(number.mod(1).eq(0) & number.between(2000, 2200)).astype("Int64")


def document_year(values, *, bap=False):
    values = values.astype("string").str.strip().str.upper()
    result = pd.Series(pd.NA, index=values.index, dtype="Int64")
    for pattern in BAP_PATTERNS if bap else DOCUMENT_PATTERNS:
        parts = values.str.extract(pattern)
        year = pd.to_numeric(parts[0], errors="coerce").astype("Int64") + 2000
        month = pd.to_numeric(parts[1], errors="coerce")
        result = result.fillna(year.where(month.between(1, 12)))
    return result


def select_annual(frame, year, *, sheet):
    """Retourne les lignes retenues, leurs critères et la trace des seules années modifiées.

    Le siècle 2000 des identifiants est la convention validée des extractions,
    indépendante de la campagne : ne pas décaler un YY hors cible pour le retenir.
    Le premier critère valide tranche, même hors de la campagne demandée.
    """
    started = perf_counter()
    if type(year) is not int or not 2000 <= year <= 2200:
        raise ValueError("Exercice attendu entre 2000 et 2200")
    original = numeric_year(column(frame, "Année"))
    dates = column(frame, "Date comptable").astype("string").str.strip()
    # Une heure seule n'est pas une date comptable ; pandas lui attribuerait
    # sinon la date du jour. Les dates Excel typées arrivent déjà en ISO ici.
    dates = dates.mask(dates.str.fullmatch(r"\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?", na=False))
    accounting = pd.to_datetime(dates, format="mixed", dayfirst=True, errors="coerce").dt.year.astype("Int64")
    accounted = column(frame, "Statut BAP").astype("string").str.strip().eq("Comptabilisé").fillna(False)
    document = document_year(column(frame, "N° pièce SAGE"))
    bap = document_year(column(frame, "N° BAP (SAGE)"), bap=True)
    attached = pd.Series(pd.NA, index=frame.index, dtype="Int64")
    criterion = pd.Series("indeterminee", index=frame.index, dtype="string")
    for name, years, eligible in (
        ("date_comptable", accounting, accounted), ("piece_sage", document, accounted),
        ("bap_sage", bap, True), ("annee_jdd", original, True),
    ):
        take = attached.isna() & eligible & years.notna()
        attached.loc[take] = years.loc[take]
        criterion.loc[take] = name
    retained = attached.eq(year).fillna(False)
    changed = retained & original.ne(year).fillna(True)
    changed_rows = frame.loc[changed]
    trace = pd.DataFrame({
        "ID Atlas": column(changed_rows, "Id"), "Code projet": column(changed_rows, "Code projet"),
        "Feuille source": sheet, "Statut Atlas": column(changed_rows, "Statut BAP"),
        "Année JDD originale": column(changed_rows, "Année"), "Année normalisée": year,
        "Critère de rattachement": criterion.loc[changed], "Date comptable": column(changed_rows, "Date comptable"),
        "Numéro de pièce SAGE": column(changed_rows, "N° pièce SAGE"), "Numéro de BAP": column(changed_rows, "N° BAP (SAGE)"),
        "Total charges SAGE": column(changed_rows, "Total charges SAGE (€)"),
        "Total charges projet": column(changed_rows, "Total charges projet (€)"),
    })
    selected = frame.loc[retained].copy()
    if "Année" not in selected:
        selected["Année"] = pd.Series(pd.NA, index=selected.index, dtype="object")
    selected.loc[changed.loc[retained], "Année"] = year
    return selected, criterion.loc[retained], trace, {
        "undetermined": int(attached.isna().sum()), "seconds": perf_counter() - started,
    }


def write_normalization_csv(trace, path):
    """Publication atomique d'une restitution technique, jamais dans le JSONL."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8-sig", newline="", dir=target.parent,
                                prefix=".atlas-year-", suffix=".csv", delete=False) as stream:
            temporary = Path(stream.name)
            trace.reindex(columns=TRACE_COLUMNS).to_csv(stream, sep=";", index=False)
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
