"""Audit autonome Atlas : lecture XLSX en flux, calculs pandas par lots, SQLite local.

Aucun import du moteur/Django, aucune sortie JSONL et aucune base métier utilisée.
"""

import argparse
from collections import Counter
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
import gzip
import json
from pathlib import Path
import posixpath
import re
import sqlite3
import time
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import pandas as pd
from openpyxl.styles.numbers import BUILTIN_FORMATS, is_date_format

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
FIELDS = ("Id", "Code projet", "Statut BAP", "Année", "Date comptable",
          "N° pièce SAGE", "N° BAP (SAGE)", "Total charges projet (€)",
          "Total charges SAGE (€)", "Devise")
COLS = ("atlas_id", "project", "status", "jdd_year_raw", "date_raw", "document",
        "bap", "project_amount_raw", "sage_amount_raw", "currency")

DOC_PATTERNS = {
    "3L_2soc_YY_MM_4seq": r"^([A-Z]{3})(\d{2})(\d{2})(\d{2})(\d{4})$",
    "3L_2soc_YY_MM_6seq": r"^([A-Z]{3})(\d{2})(\d{2})(\d{2})(\d{6})$",
    "3L_3soc_YY_MM_6seq": r"^([A-Z]{3})(\d{3})(\d{2})(\d{2})(\d{6})$",
}


def identifier_year(values, *, bap=False, century=2000):
    values = values.astype("string").fillna("").str.strip().str.upper()
    years = pd.Series(pd.NA, index=values.index, dtype="Int64")
    months = years.copy()
    rules = pd.Series("non_reconnu", index=values.index, dtype="string")
    rules.loc[values.eq("")] = "absent"
    patterns = {"BAP_AVO_YY_MM_5seq": r"^((?:BAP(?:PJT|ETR|AVA)|AVO(?:PJT|ETR)))()(\d{2})(\d{2})(\d{5})$"} if bap else DOC_PATTERNS
    for name, pattern in patterns.items():
        parts = values.str.extract(pattern)
        year = pd.to_numeric(parts[2], errors="coerce").astype("Int64") + century
        month = pd.to_numeric(parts[3], errors="coerce").astype("Int64")
        valid = year.notna() & month.between(1, 12).fillna(False)
        years.loc[valid], months.loc[valid], rules.loc[valid] = year[valid], month[valid], name
    return years, months, rules


def normalized_number(values):
    return values.astype("string").str.replace(r"[ \u00a0\u202f]", "", regex=True).str.replace(",", ".", regex=False)


def cents(values):
    # Un seul calcul Decimal par valeur distincte du lot, pas une boucle métier
    # par ligne. Reproduit str(nombre Excel) puis quantize(0.01) de l'inventaire.
    values = normalized_number(values)
    mapping = {}
    for value in values.dropna().unique():
        try:
            number = Decimal(str(float(value)))
            mapping[value] = int(number.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN) * 100) if number.is_finite() and abs(number) < Decimal("1e16") else pd.NA
        except (ValueError, InvalidOperation, OverflowError):
            mapping[value] = pd.NA
    return values.map(mapping).astype("Int64")


def derive(frame, *, year=2026, epoch="1899-12-30", century=2000):
    frame = frame.copy()
    frame["status"] = frame.status.astype("string").fillna("").str.strip()
    frame["project"] = frame.project.astype("string").fillna("").str.replace("\u00a0", " ", regex=False).str.replace("\u202f", " ", regex=False).str.strip().str.upper()
    years = pd.to_numeric(normalized_number(frame.jdd_year_raw), errors="coerce")
    years = years.where(years.mod(1).eq(0) & years.abs().lt(2**63))
    frame["jdd_year"] = years.astype("Int64")
    dates = pd.Series(pd.NaT, index=frame.index, dtype="datetime64[ns]")
    excel = frame.excel_date.eq(1)
    dates.loc[excel] = pd.to_datetime(pd.to_numeric(frame.loc[excel, "date_raw"], errors="coerce"),
                                    unit="D", origin=epoch, errors="coerce")
    dates.loc[~excel] = pd.to_datetime(frame.loc[~excel, "date_raw"].astype("string").str.strip(),
                                     format="mixed", dayfirst=True, errors="coerce")
    frame["accounting_date"] = dates.dt.strftime("%Y-%m-%d").astype("string")
    frame["date_year"] = dates.dt.year.astype("Int64")
    frame["doc_year"], frame["doc_month"], frame["doc_rule"] = identifier_year(frame.document, century=century)
    frame["bap_year"], frame["bap_month"], frame["bap_rule"] = identifier_year(frame.bap, bap=True, century=century)
    frame["accounted"] = frame.status.eq("Comptabilisé").astype(int)
    frame["status_class"] = "autres_non_comptabilises"
    frame.loc[frame.accounted.eq(1), "status_class"] = "comptabilises"
    frame.loc[frame.status.eq("Envoyé SAGE"), "status_class"] = "envoyes_sage"
    retained = pd.Series(pd.NA, index=frame.index, dtype="Int64")
    reason = pd.Series("indeterminee", index=frame.index, dtype="string")
    for criterion, column, eligible in (
            ("date_comptable", "date_year", frame.accounted.eq(1)),
            ("piece_sage", "doc_year", frame.accounted.eq(1)),
            ("bap_sage", "bap_year", pd.Series(True, index=frame.index)),
            ("annee_jdd", "jdd_year", pd.Series(True, index=frame.index))):
        take = retained.isna() & eligible & frame[column].notna()
        retained.loc[take] = frame.loc[take, column]
        reason.loc[take] = criterion
    frame["retained_year"], frame["criterion"] = retained, reason
    # La sélection actuelle compare directement le nombre Année avant typage Int64.
    frame["old_annual"] = pd.to_numeric(normalized_number(frame.jdd_year_raw), errors="coerce").eq(year).fillna(False).astype(int)
    frame["new_annual"] = retained.eq(year).fillna(False).astype(int)
    frame["project_cents"], frame["sage_cents"] = cents(frame.project_amount_raw), cents(frame.sage_amount_raw)
    frame["amount_cents"] = frame.project_cents.where(frame.accounted.eq(0), frame.sage_cents)
    frame["review_cents"] = frame.amount_cents.fillna(frame.project_cents)
    frame["doc_present"] = frame.document.astype("string").fillna("").str.strip().ne("").astype(int)
    frame["bap_present"] = frame.bap.astype("string").fillna("").str.strip().ne("").astype(int)
    frame["date_present"] = frame.date_raw.astype("string").fillna("").str.strip().ne("").astype(int)
    return frame


def euros(values):
    values = values.astype("Int64")
    positive = values.abs()
    result = (positive // 100).astype("string") + "." + (positive % 100).astype("string").str.zfill(2)
    return result.where(values.ge(0) | values.isna(), "-" + result)


def analyse(args):
    start = time.monotonic()
    work = Path(args.work)
    metadata = json.loads((work / "extraction.json").read_text(encoding="utf-8"))
    parameters = {"year": args.year, "century": args.century, "rules_version": "audit-2026-12-21-v1"}
    parameter_path = work / "analysis-parameters.json"
    if args.reuse_analysis and (not parameter_path.exists() or json.loads(
            parameter_path.read_text(encoding="utf-8")) != parameters):
        raise RuntimeError("Paramètres d'analyse différents ou absents : recalcul explicite requis")
    db = sqlite3.connect(work / "atlas_raw.sqlite3")
    if args.reset_analysis:
        # Uniquement ce cache d'audit nouvellement créé, jamais la table raw.
        db.executescript("DROP VIEW IF EXISTS final; DROP TABLE IF EXISTS old_kept; DROP TABLE IF EXISTS new_kept; DROP TABLE IF EXISTS analysed;")
    if not args.reuse_analysis and db.execute("SELECT 1 FROM sqlite_master WHERE name='analysed'").fetchone():
        raise RuntimeError("Analyse déjà présente ; conserver les résultats ou choisir une autre racine")
    db.execute("PRAGMA journal_mode=OFF")
    db.execute("PRAGMA synchronous=OFF")
    db.execute("PRAGMA temp_store=FILE")
    if not args.reuse_analysis:
        for number, frame in enumerate(pd.read_sql_query("SELECT * FROM raw ORDER BY seq", db, chunksize=args.batch)):
            enriched = derive(frame, year=args.year, epoch=metadata["epoch"], century=args.century)
            enriched.to_sql("analysed", db, if_exists="append", index=False, chunksize=5000)
            if number % 5 == 0:
                print(f"ANALYSED {min((number+1)*args.batch,metadata['rows']):,} rows; {time.monotonic()-start:.1f}s", flush=True)
    elif db.execute("SELECT COUNT(*) FROM analysed").fetchone()[0] != metadata["rows"]:
        raise RuntimeError("Cache d'analyse incomplet")
    parameter_path.write_text(json.dumps(parameters, indent=2), encoding="utf-8")
    db.executescript("""
        DROP VIEW IF EXISTS final;
        DROP TABLE IF EXISTS old_kept;
        DROP TABLE IF EXISTS new_kept;
        CREATE UNIQUE INDEX IF NOT EXISTS analysed_seq ON analysed(seq);
        CREATE TABLE old_kept AS SELECT atlas_id, MIN(seq) seq FROM analysed WHERE old_annual=1 GROUP BY atlas_id;
        CREATE TABLE new_kept AS SELECT atlas_id, MIN(seq) seq FROM analysed WHERE new_annual=1 GROUP BY atlas_id;
        CREATE UNIQUE INDEX old_kept_seq ON old_kept(seq);
        CREATE UNIQUE INDEX new_kept_seq ON new_kept(seq);
    """)
    existing_columns = {row[1] for row in db.execute("PRAGMA table_info(analysed)")}
    for column in ("old_selected", "new_selected"):
        if column not in existing_columns:
            db.execute("ALTER TABLE analysed ADD COLUMN " + column + " INTEGER")
    db.executescript("""
        UPDATE analysed SET old_selected=CAST(seq IN (SELECT seq FROM old_kept) AS INTEGER),
          new_selected=CAST(seq IN (SELECT seq FROM new_kept) AS INTEGER);
        CREATE INDEX IF NOT EXISTS analysed_old ON analysed(old_selected,new_selected);
        CREATE INDEX IF NOT EXISTS analysed_new ON analysed(new_selected);
        CREATE VIEW final AS SELECT * FROM analysed;
    """)
    invalid_ids = db.execute("SELECT COUNT(*) FROM analysed WHERE (old_annual=1 OR new_annual=1) AND (atlas_id IS NULL OR trim(atlas_id)='')").fetchone()[0]
    if invalid_ids:
        raise RuntimeError(f"{invalid_ids} Id manquants dans le périmètre : le loader réel refuserait l'exécution")
    destination = Path(args.output)
    destination.mkdir(parents=True, exist_ok=True)
    stats = collect_stats(db, year=args.year)
    stats.update(extraction=metadata, year=args.year, century=args.century,
                 sage_profile=json.loads((work/"sage-profile.json").read_text(encoding="utf-8")))
    stats["analysis_before_csv_seconds"] = round(time.monotonic()-start, 3)
    output_columns = {
        "seq": "position_source", "sheet": "feuille_source", "excel_row": "ligne_excel",
        "atlas_id": "id_atlas", "project": "code_projet", "status": "statut_atlas", "currency": "devise_source",
        "amount_cents": "montant_eur", "project_cents": "montant_projet_eur", "sage_cents": "montant_sage_eur",
        "review_cents": "montant_reference_revue_eur", "jdd_year_raw": "annee_jdd_brute", "jdd_year": "annee_jdd",
        "date_raw": "date_comptable_brute_excel", "accounting_date": "date_comptable", "date_year": "annee_date_comptable",
        "document": "numero_piece_sage", "doc_year": "annee_piece_sage", "doc_rule": "format_piece",
        "bap": "numero_bap_sage", "bap_year": "annee_bap_sage", "bap_rule": "format_bap",
        "retained_year": "annee_retenue", "criterion": "critere_retenu",
        "old_annual": "selection_annuelle_actuelle", "new_annual": "selection_annuelle_simulee",
        "old_selected": "selection_actuelle_apres_dedoublonnage", "new_selected": "selection_simulee_apres_dedoublonnage",
    }
    queries = {
        f"atlas_lignes_nouvellement_integrees_{args.year}.csv": "new_selected=1 AND old_selected=0",
        f"atlas_lignes_nouvellement_exclues_{args.year}.csv": "new_selected=0 AND old_selected=1",
        f"atlas_lignes_annee_indeterminee_{args.year}.csv": "retained_year IS NULL",
        f"atlas_selection_trace_{args.year}.csv.gz": "1=1",
    }
    outputs = {}
    for name, condition in queries.items():
        path = destination/name
        count = 0
        opener = gzip.open if name.endswith(".gz") else open
        with opener(path, "wt", encoding="utf-8-sig", newline="") as stream:
            for frame in pd.read_sql_query("SELECT " + ",".join(output_columns) + " FROM final WHERE " + condition + " ORDER BY seq", db,
                                            chunksize=args.batch, dtype_backend="numpy_nullable"):
                if frame.empty:
                    continue
                for column in ("amount_cents", "project_cents", "sage_cents", "review_cents"):
                    frame[column] = euros(frame[column])
                frame.rename(columns=output_columns).to_csv(stream, sep=";", index=False, header=count == 0)
                count += len(frame)
            if count == 0:
                pd.DataFrame(columns=output_columns.values()).to_csv(stream, sep=";", index=False)
        outputs[name] = {"rows": count, "bytes": path.stat().st_size}
        print(f"WROTE {name}: {count:,} rows", flush=True)
    pd.DataFrame(stats["breakdowns"]).to_csv(destination/f"atlas_variations_ventilation_{args.year}.csv",
                                           sep=";", index=False, encoding="utf-8-sig")
    stats["outputs"] = outputs
    stats["analysis_total_seconds"] = round(time.monotonic()-start, 3)
    (destination/f"atlas_selection_statistiques_{args.year}.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2),encoding="utf-8")
    db.close()
    print(f"ANALYSIS DONE {stats['analysis_total_seconds']}s", flush=True)


def collect_stats(db, *, year=2026):
    db.row_factory = sqlite3.Row

    def rows(sql):
        return [dict(row) for row in db.execute(sql)]

    financial = "COUNT(*) rows, COALESCE(SUM(amount_cents),0) amount_cents, COALESCE(SUM(project_cents),0) project_cents, COALESCE(SUM(sage_cents),0) sage_cents, COALESCE(SUM(amount_cents IS NULL),0) missing_amounts"
    result = {"sheets": rows("SELECT sheet, COUNT(*) rows, SUM(accounted) accounted, SUM(accounted=1 AND date_present=0) missing_date, SUM(accounted=1 AND doc_present=0) missing_document, SUM(accounted=1 AND date_present=0 AND doc_present=0) missing_both, SUM(accounted=1 AND date_present=0 AND doc_present=0 AND bap_year IS NOT NULL) missing_both_usable_bap FROM analysed GROUP BY sheet"),
              "populations": rows("SELECT old_selected,new_selected,"+financial+" FROM final GROUP BY old_selected,new_selected"),
              "old": rows("SELECT status_class,"+financial+" FROM final WHERE old_selected=1 GROUP BY status_class"),
              "new": rows("SELECT status_class,"+financial+" FROM final WHERE new_selected=1 GROUP BY status_class"),
              "annual": rows("SELECT old_annual,new_annual,"+financial+" FROM analysed GROUP BY old_annual,new_annual"),
              "criteria": rows("SELECT criterion,"+financial+" FROM final WHERE new_selected=1 GROUP BY criterion"),
              "format_coverage": rows("SELECT sheet,COUNT(*) rows,SUM(doc_present) documents,SUM(doc_year IS NOT NULL) usable_documents,SUM(bap_present) baps,SUM(bap_year IS NOT NULL) usable_baps,SUM(date_present=1 AND date_year IS NULL) invalid_dates FROM analysed GROUP BY sheet"),
              "unrecognized_documents": rows("SELECT document,COUNT(*) rows FROM analysed WHERE doc_present=1 AND doc_year IS NULL GROUP BY document ORDER BY rows DESC LIMIT 25"),
              "unrecognized_baps": rows("SELECT bap,COUNT(*) rows FROM analysed WHERE bap_present=1 AND bap_year IS NULL GROUP BY bap ORDER BY rows DESC LIMIT 25"),
              "target": rows(f"SELECT * FROM final WHERE project='18DDU0C052' AND date_year={year} AND substr(accounting_date,6,2)='04' AND jdd_year={year-1}"),
              "new_nonaccounted_bap_examples": rows(f"SELECT * FROM final WHERE old_selected=0 AND new_selected=1 AND accounted=0 AND criterion='bap_sage' AND jdd_year<>{year} LIMIT 8"),
              "undetermined": rows("SELECT sheet,status,"+financial+" FROM final WHERE retained_year IS NULL GROUP BY sheet,status"),
              "bad_ids": rows("SELECT COUNT(*) rows FROM analysed WHERE atlas_id IS NULL OR trim(atlas_id)=''"),
              "year_range": rows("SELECT MIN(jdd_year) min_jdd,MAX(jdd_year) max_jdd,MIN(date_year) min_date,MAX(date_year) max_date FROM analysed"),
              "identity_changes": rows("SELECT COUNT(*) rows FROM old_kept o JOIN new_kept n ON o.atlas_id=n.atlas_id WHERE o.seq<>n.seq"),
              "breakdowns": [], "disagreements": []}
    for label, condition in (("integrees", "new_selected=1 AND old_selected=0"), ("exclues", "new_selected=0 AND old_selected=1")):
        for column in ("criterion", "status", "project", "sheet", "jdd_year", "retained_year"):
            for row in rows("SELECT " + column + " value," + financial + " FROM final WHERE " + condition + " GROUP BY " + column + " ORDER BY rows DESC"):
                result["breakdowns"].append({"population": label, "dimension": column, **row})
    for left, right in (("jdd_year", "date_year"), ("jdd_year", "doc_year"), ("jdd_year", "bap_year"),
                        ("date_year", "doc_year"), ("date_year", "bap_year"), ("doc_year", "bap_year")):
        condition = left + " IS NOT NULL AND " + right + " IS NOT NULL AND " + left + "<>" + right
        result["disagreements"].append({"left": left, "right": right,
            "all_raw": rows("SELECT " + financial + " FROM analysed WHERE " + condition)[0],
            "selected_union": rows("SELECT " + financial + " FROM final WHERE (old_selected=1 OR new_selected=1) AND " + condition)[0],
            "examples": rows("SELECT sheet,excel_row,atlas_id,project,status,jdd_year,accounting_date,date_year,document,doc_year,bap,bap_year,retained_year,criterion,amount_cents,project_cents FROM final WHERE " + condition + " ORDER BY (old_selected=1 OR new_selected=1) DESC,seq LIMIT 3")})
    return result


class Workbook:
    def __init__(self, path):
        self.zip = ZipFile(path)
        self.strings = []
        if "xl/sharedStrings.xml" in self.zip.namelist():
            with self.zip.open("xl/sharedStrings.xml") as stream:
                tree = ET.iterparse(stream, events=("start", "end"))
                _, root = next(tree)
                for event, node in tree:
                    if event == "end" and node.tag == NS + "si":
                        self.strings.append("".join(t.text or "" for t in node.iter(NS + "t")))
                        root.clear()
        book = ET.fromstring(self.zip.read("xl/workbook.xml"))
        prop = book.find(NS + "workbookPr")
        self.epoch = "1904-01-01" if prop is not None and prop.get("date1904") in {"1", "true"} else "1899-12-30"
        rels = ET.fromstring(self.zip.read("xl/_rels/workbook.xml.rels"))
        targets = {node.get("Id"): node.get("Target") for node in rels}
        self.sheets = []
        for node in book.find(NS + "sheets"):
            target = targets[node.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")]
            self.sheets.append((node.get("name"), target.lstrip("/") if target.startswith("/")
                                else posixpath.normpath("xl/" + target)))
        styles = ET.fromstring(self.zip.read("xl/styles.xml"))
        formats = dict(BUILTIN_FORMATS)
        custom = styles.find(NS + "numFmts")
        if custom is not None:
            formats.update({int(node.get("numFmtId")): node.get("formatCode") for node in custom})
        self.date_styles = {i for i, node in enumerate(styles.find(NS + "cellXfs"))
                            if is_date_format(formats.get(int(node.get("numFmtId")), ""))}

    def value(self, cell):
        kind = cell.get("t")
        if kind == "e":
            return None
        if kind == "inlineStr":
            return "".join(cell.find(NS + "is").itertext())
        value = cell.findtext(NS + "v")
        if value is None:
            return None
        if kind == "s":
            return self.strings[int(value)]
        return value

    def rows(self, member):
        with self.zip.open(member) as stream:
            tree = ET.iterparse(stream, events=("start", "end"))
            _, root = next(tree)
            data = None
            for event, node in tree:
                if event == "start" and node.tag == NS + "sheetData":
                    data = node
                if event == "end" and node.tag == NS + "row":
                    yield node
                    node.clear()
                    if data is not None:
                        data.clear()


def shape(series):
    return series.fillna("").str.replace(r"[0-9]", "9", regex=True)


def profile_sage(args):
    start = time.monotonic()
    result, samples, rows = Counter(), {}, 0
    patterns = {"c2_s4": r"^([A-Z]{3})(\d{2})(\d{2})(\d{2})(\d{4})$",
                "c3_s6": r"^([A-Z]{3})(\d{3})(\d{2})(\d{2})(\d{6})$",
                "c2_s6": r"^([A-Z]{3})(\d{2})(\d{2})(\d{2})(\d{6})$",
                "c3_s4": r"^([A-Z]{3})(\d{3})(\d{2})(\d{2})(\d{4})$"}
    validations = {key: Counter() for key in patterns}
    for frame in pd.read_csv(args.sage, sep=";", encoding="utf-8-sig", dtype="string",
                             usecols=["Numéro pièce", "Date comptable", "Référence"], chunksize=args.batch):
        rows += len(frame)
        values = frame["Numéro pièce"].fillna("").str.strip().str.upper()
        forms = shape(values)
        result.update(forms.value_counts().to_dict())
        for form, part in pd.DataFrame({"value": values, "form": forms}).drop_duplicates().groupby("form", sort=False):
            samples[form] = list(dict.fromkeys(samples.get(form, []) + part.value.head(4).tolist()))[:4]
        dates = pd.to_datetime(frame["Date comptable"].str.strip(), format="mixed", dayfirst=True, errors="coerce")
        for name, pattern in patterns.items():
            parsed = values.str.extract(pattern)
            year = pd.to_numeric(parsed[2], errors="coerce") + 2000
            month = pd.to_numeric(parsed[3], errors="coerce")
            matched = year.notna() & month.between(1, 12)
            compared = matched & dates.notna()
            validations[name].update(rows=int(matched.sum()), compared=int(compared.sum()),
                year_agrees=int((compared & dates.dt.year.eq(year)).sum()),
                month_agrees=int((compared & dates.dt.month.eq(month)).sum()))
        print(f"SAGE {rows:,} rows", flush=True)
    output = {"source": str(Path(args.sage).resolve()), "rows": rows,
              "shapes": dict(result.most_common()), "samples": samples,
              "candidates": {key: dict(value) for key, value in validations.items()},
              "seconds": round(time.monotonic()-start, 3)}
    Path(args.work).mkdir(parents=True, exist_ok=True)
    (Path(args.work)/"sage-profile.json").write_text(json.dumps(output, ensure_ascii=False, indent=2),encoding="utf-8")
    print(json.dumps(output,ensure_ascii=False), flush=True)


def extract(args):
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    cache = work / "atlas_raw.sqlite3"
    if cache.exists():
        raise RuntimeError("Cache existant : utiliser une autre racine --work")
    start = time.monotonic()
    book = Workbook(args.atlas)
    print(f"Shared strings: {len(book.strings):,}; epoch {book.epoch}", flush=True)
    db = sqlite3.connect(cache)
    db.execute("PRAGMA journal_mode=OFF")
    db.execute("PRAGMA synchronous=OFF")
    db.execute("CREATE TABLE raw(seq INTEGER PRIMARY KEY, sheet TEXT, excel_row INTEGER," +
               ",".join(name + " TEXT" for name in COLS) + ",excel_date INTEGER)")
    metadata = {"atlas": str(Path(args.atlas).resolve()), "epoch": book.epoch,
                "source_bytes": Path(args.atlas).stat().st_size, "sheets": [], "batch_size": args.batch}
    seq = 0
    counts = {"document_shapes": Counter(), "bap_shapes": Counter(), "statuses": Counter()}
    examples = {"documents": {}, "baps": {}}

    def flush(records):
        db.executemany("INSERT INTO raw VALUES(" + ",".join("?" for _ in range(14)) + ")", records)
        db.commit()
        frame = pd.DataFrame.from_records(records, columns=("seq", "sheet", "excel_row", *COLS, "excel_date"))
        for column, target, sample in (("document", "document_shapes", "documents"), ("bap", "bap_shapes", "baps")):
            values = frame[column].astype("string").fillna("").str.strip()
            forms = shape(values)
            counts[target].update(forms.value_counts().to_dict())
            for form, part in pd.DataFrame({"value": values, "form": forms}).drop_duplicates().groupby("form", sort=False):
                examples[sample].setdefault(form, [])
                examples[sample][form] = list(dict.fromkeys(examples[sample][form] + part.value.head(4).tolist()))[:4]
        counts["statuses"].update(frame.status.fillna("").value_counts().to_dict())

    for sheet, member in book.sheets:
        iterator = book.rows(member)
        header_row = next(iterator, None)
        if header_row is None:
            metadata["sheets"].append({"name": sheet, "header": [], "included": False})
            continue
        header = {re.sub(r"\d+$", "", c.get("r")): book.value(c) for c in header_row}
        mapping = {name: col for col, name in header.items()}
        info = {"name": sheet, "header": list(header.values()), "included": {"Id", "Code projet"}.issubset(mapping)}
        metadata["sheets"].append(info)
        if not info["included"]:
            print(f"Ignored sheet {sheet}: {info['header']}", flush=True)
            continue
        missing = [field for field in FIELDS if field not in mapping]
        if missing:
            raise RuntimeError(f"Champs nécessaires absents sur {sheet}: {missing}")
        select = {mapping[field]: i for i, field in enumerate(FIELDS)}
        batch, sheet_count, blank_count = [], 0, 0
        for node in iterator:
            values, nonempty, date_excel = [None] * len(FIELDS), False, 0
            for cell in node:
                if cell.tag != NS + "c":
                    continue
                col = re.sub(r"\d+$", "", cell.get("r"))
                # Résoudre uniquement les cellules utiles ; vérifier les autres
                # cellules suffit à reproduire dropna(how='all').
                if col in select:
                    value = book.value(cell)
                    values[select[col]] = value
                    nonempty |= value is not None and value != ""
                    if select[col] == 4 and cell.get("t") not in {"s", "str", "inlineStr", "e"}:
                        date_excel = int(int(cell.get("s", "0")) in book.date_styles and value is not None)
                elif not nonempty:
                    raw = cell.findtext(NS + "v")
                    nonempty = raw is not None and (cell.get("t") != "s" or book.strings[int(raw)] != "")
                    if cell.get("t") == "e":
                        nonempty = False
            if not nonempty:
                blank_count += 1
                continue
            seq += 1
            sheet_count += 1
            batch.append((seq, sheet, int(node.get("r")), *values, date_excel))
            if len(batch) >= args.batch:
                flush(batch)
                batch = []
                print(f"{sheet}: {sheet_count:,} rows; {time.monotonic()-start:.1f}s", flush=True)
        if batch:
            flush(batch)
        info.update(rows=sheet_count, blank_rows_removed=blank_count)
    metadata.update(rows=seq, seconds=round(time.monotonic() - start, 3),
                    profile={key: dict(value.most_common()) for key, value in counts.items()}, examples=examples)
    (work / "extraction.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    db.close()
    print(f"EXTRACTED {seq:,} rows in {metadata['seconds']}s", flush=True)


def finalize(args):
    """Finaliser un cache entièrement écrit si une feuille technique était vide."""
    work = Path(args.work)
    if (work/"extraction.json").exists():
        raise RuntimeError("Métadonnées déjà présentes")
    start = time.monotonic()
    book = Workbook(args.atlas)
    db = sqlite3.connect("file:" + str(work / "atlas_raw.sqlite3") + "?mode=ro", uri=True)
    counts = {"document_shapes": Counter(), "bap_shapes": Counter(), "statuses": Counter()}
    examples = {"documents": {}, "baps": {}}
    for frame in pd.read_sql_query("SELECT document,bap,status FROM raw", db, chunksize=args.batch):
        for column, target, sample in (("document", "document_shapes", "documents"), ("bap", "bap_shapes", "baps")):
            values = frame[column].astype("string").fillna("").str.strip()
            forms = shape(values)
            counts[target].update(forms.value_counts().to_dict())
            for form, part in pd.DataFrame({"value":values,"form":forms}).drop_duplicates().groupby("form",sort=False):
                examples[sample][form] = list(dict.fromkeys(examples[sample].get(form, []) + part.value.head(4).tolist()))[:4]
        counts["statuses"].update(frame.status.fillna("").value_counts().to_dict())
    sheets = []
    for sheet, member in book.sheets:
        iterator = book.rows(member)
        header_row = next(iterator, None)
        headers = [book.value(cell) for cell in header_row] if header_row is not None else []
        info = {"name":sheet,"header":headers,"included":{"Id","Code projet"}.issubset(headers)}
        values = db.execute("SELECT count(*),min(excel_row),max(excel_row) FROM raw WHERE sheet=?",(sheet,)).fetchone()
        if info["included"]:
            # Ne réutiliser le cache que si ses deux feuilles vont bien jusqu'à
            # leur dernier numéro de ligne déclaré par l'export source.
            prefix = book.zip.open(member).read(4096).decode("utf-8")
            dimension = re.search(r'<dimension ref="[A-Z]+\d+:[A-Z]+(\d+)"', prefix)
            expected_last = int(dimension[1]) if dimension else values[2]
            if values[2] != expected_last:
                raise RuntimeError(f"Cache incomplet pour {sheet}: {values[2]} / {expected_last}")
            info.update(rows=values[0],blank_rows_removed=values[2]-1-values[0],last_excel_row=values[2])
        sheets.append(info)
    metadata = {"atlas":str(Path(args.atlas).resolve()),"epoch":book.epoch,
        "source_bytes":Path(args.atlas).stat().st_size,"sheets":sheets,
        "rows":db.execute("SELECT count(*) FROM raw").fetchone()[0],"batch_size":args.batch,
        "seconds":None,"finalization_seconds":round(time.monotonic()-start,3),
        "profile":{key:dict(value.most_common()) for key,value in counts.items()},"examples":examples}
    (work/"extraction.json").write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({key:value for key,value in metadata.items() if key not in {"profile","examples"}},ensure_ascii=False),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("extract", "finalize", "profile-sage", "analyse"))
    parser.add_argument("--atlas", default="data/inputs/JDD.xlsx")
    parser.add_argument("--work", default=".work_app/audit-selection-annuelle-2026")
    parser.add_argument("--batch", type=int, default=25000)
    parser.add_argument("--sage", default="data/inputs/ZLISTPJT.csv")
    parser.add_argument("--year", type=int, default=2026)
    parser.add_argument("--century", type=int, default=2000)
    parser.add_argument("--output", default="data/analysis/selection-annuelle-atlas-2026")
    parser.add_argument("--reset-analysis", action="store_true", help="Recalculer les tables dérivées du seul cache d'audit")
    parser.add_argument("--reuse-analysis", action="store_true", help="Reprendre la publication d'une analyse complète déjà calculée")
    args = parser.parse_args()
    if args.century % 100 or not args.century <= args.year < args.century + 100:
        parser.error("--century doit être le début du siècle explicite de --year")
    if args.reset_analysis and args.reuse_analysis:
        parser.error("Choisir reset-analysis ou reuse-analysis, pas les deux")
    {"extract": extract, "finalize": finalize, "profile-sage": profile_sage, "analyse": analyse}[args.stage](args)


if __name__ == "__main__":
    main()
