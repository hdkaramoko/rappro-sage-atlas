"""Étude A/B/C bornée, sans import de campagne ni écriture dans une base existante.

Depuis la racine : app-suivi-reconciliation/.venv/Scripts/python.exe
tools/measure_jdd_postgresql.py --docker

Le superviseur impose un budget unique de 900 secondes, préparation comprise.
Il refuse de relancer des mesures dans un dossier d'étude déjà utilisé.
Sans --docker, seules les mesures de sérialisation sont réalisées.
Les résultats ne contiennent aucune ligne ni identité individuelle.
"""

import argparse
import collections
import datetime as dt
import gzip
import json
import os
import sqlite3
import statistics
import subprocess
import sys
import time
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app-suivi-reconciliation"
sys.path.insert(0, str(ROOT))

from reconciliation_contract.corrected_jdd import HEADERS

TRANSPORTED = {
    "Code projet": "project_code", "Année": "fiscal_year", "Libellé SAGE": "sage_label",
    "Code tiers SAGE": "sage_third_party_code", "N° BAP (SAGE)": "display_bap",
    "Statut BAP": "bap_status", "Date comptable": "accounting_date",
    "N° pièce SAGE": "sage_document_number", "Total charges projet (€)": "total_project_charges",
    "Total charges SAGE (€)": "total_sage_charges",
    "Montant refacturable (€)": "rebillable_amount", "Prix unitaire prévu": "planned_unit_price",
    "Id": "source_id",
}
MISSING = tuple(column for column in HEADERS if column not in TRANSPORTED)
NUMBERS = {
    "Année", "Total charges projet (€)", "Total charges SAGE (€)", "Ecart comptable",
    "Montant refacturable (€)", "Marge (€)", "Nb unités prévues", "Prix unitaire prévu",
}
DATES = {"Date début", "Date fin", "Date comptable", "Date d'import", "Modifié le"}


def serial(value):
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def dumps(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, default=serial)


def equivalent(column, source, restored):
    """Égalité des valeurs Excel, pas du format d'affichage d'une cellule."""
    if source in (None, "") and restored in (None, ""):
        return True
    if column in NUMBERS:
        try:
            left = Decimal(str(source).replace(" ", "").replace("\u00a0", "").replace(",", "."))
            right = Decimal(str(restored).replace(" ", "").replace("\u00a0", "").replace(",", "."))
            return left.is_finite() and right.is_finite() and left == right
        except InvalidOperation:
            return source == restored
    if column in DATES:
        try:
            return dt.datetime.fromisoformat(str(serial(source))) == dt.datetime.fromisoformat(
                str(serial(restored)))
        except (ValueError, TypeError):
            return source == restored
    return source == restored


def variants(original, current):
    """B conserve aussi les valeurs transportées dont la normalisation est destructive."""
    complement = {column: original[column] for column in MISSING if column in original}
    overrides = []
    for column, field in TRANSPORTED.items():
        if column in original and not equivalent(column, original[column], current.get(field)):
            complement[column] = original[column]
            overrides.append(column)
    b = {**current, "jdd_source_v1": complement}
    c = {**current, "jdd_source_v1": original}
    restored = {
        column: complement[column] if column in complement else current.get(TRANSPORTED.get(column))
        for column in original
    }
    if any(not equivalent(column, value, restored[column]) for column, value in original.items()):
        raise ValueError("Échec du contrôle de fidélité B")
    return {"A": current, "B": b, "C": c}, overrides


def percentile(values, fraction):
    values = sorted(values)
    return values[min(len(values) - 1, int((len(values) - 1) * fraction))] if values else None


def stats(values):
    return {"min": min(values), "median": statistics.median(values), "max": max(values),
            "p95": percentile(values, .95), "mean": statistics.mean(values)} if values else {}


class Study:
    def __init__(self, args):
        self.args = args
        self.folder = args.output.resolve()
        self.budget = json.loads((self.folder / "budget.json").read_text(encoding="utf-8"))
        self.result = {"status": "running", "synthetic": False, "measurements": [],
                       "timings": [], "preparation": {}, "errors": [], "sql_batch_size": 500}
        self.started = time.perf_counter()

    def check(self):
        if time.time() >= self.budget["deadline_epoch"] - 15:
            raise TimeoutError("Budget global atteint ; aucune nouvelle mesure")

    def save(self):
        self.result["elapsed_seconds"] = round(time.perf_counter() - self.started, 3)
        target = self.folder / "results.json"
        temporary = target.with_suffix(".tmp")
        temporary.write_text(dumps(self.result), encoding="utf-8")
        temporary.replace(target)

    def log(self, phase):
        self.save()
        print(dumps({"phase": phase, "elapsed_seconds": self.result["elapsed_seconds"]}), flush=True)

    def metadata(self):
        # Lecture bornée de l'en-tête et du marqueur final ; aucune relecture complète.
        with self.args.bundle.open("rb") as stream:
            header = json.loads(stream.readline())
            stream.seek(max(0, self.args.bundle.stat().st_size - 128 * 1024))
            tail = stream.read().splitlines()
        ending = json.loads(tail[-1])
        if "complete" not in ending:
            raise ValueError("Marqueur final JSONL introuvable")
        self.result["reference"] = {
            "jsonl_bytes": self.args.bundle.stat().st_size,
            "atlas_present_rows": ending.get("inventory_count"),
            "sage_rows_separate": ending.get("sage_inventory_count"),
            "source_basenames": header.get("sources"),
            "fiscal_year": header.get("year"),
            "load_quality": header.get("load_quality", {}),
            "extraction_identity": "Appariement contrôlé sur les 16 champs ; pas de hash du JDD dans le contrat.",
        }
        db = APP / "db.sqlite3"
        if db.exists() and not Path(str(db) + "-wal").exists():
            connection = sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)
            cutoff = time.monotonic() + 10
            connection.set_progress_handler(lambda: int(time.monotonic() >= cutoff), 10_000)
            try:
                campaigns = connection.execute(
                    "SELECT id,published,is_current FROM reconciliation_campaign ORDER BY id"
                ).fetchall()
                counts = connection.execute(
                    "SELECT campaign_id,count(*),sum(present) FROM reconciliation_campaigninventory "
                    "GROUP BY campaign_id"
                ).fetchall()
                self.result["local_reference_readonly"] = {
                    "vendor": "sqlite", "used_for_postgresql_space": False,
                    "published_campaigns": sum(bool(row[1]) for row in campaigns),
                    "unpublished_campaigns": sum(not row[1] for row in campaigns),
                    "atlas_counts_by_campaign": [
                        {"campaign_id": row[0], "stored_rows": row[1], "present_rows": row[2]}
                        for row in counts],
                }
            except sqlite3.Error as exc:
                self.result["errors"].append("Statistiques locales indisponibles : " + type(exc).__name__)
            finally:
                connection.close()
        self.log("metadata_readonly")
        return header

    def sample(self, header):
        from openpyxl import load_workbook

        self.check()
        begin = time.perf_counter()
        raw = {}
        duplicates = conflicts = examined = 0
        workbook = load_workbook(self.args.atlas, read_only=True, data_only=True)
        try:
            source_columns = None
            for sheet in workbook:
                self.check()
                stream = sheet.iter_rows(values_only=True)
                columns = next(stream, ())
                if not {"Code projet", "Id", "Année"}.issubset(columns):
                    continue
                if len(columns) != len(set(columns)):
                    raise ValueError("En-tête brut dupliqué")
                available = tuple(column for column in HEADERS if column in columns)
                if source_columns is not None and source_columns != available:
                    raise ValueError("Manifestes différents entre feuilles de l'échantillon")
                source_columns = available
                for values in stream:
                    examined += 1
                    if examined % 100 == 0:
                        self.check()
                    if examined > 50_000:
                        break
                    row = dict(zip(columns, values, strict=False))
                    if row.get("Id") in (None, "") or str(row.get("Année")) not in (
                        str(header.get("year")), str(header.get("year")) + ".0"
                    ):
                        continue
                    key = (str(row["Code projet"]).strip().upper(), str(row["Id"]).strip())
                    if key in raw:
                        duplicates += 1
                        if raw[key] != row:
                            conflicts += 1
                        continue
                    raw[key] = row
                    if len(raw) == 1000:
                        self.log("1000_distinct_source_rows_seen")
                    if len(raw) >= 10_000:
                        break
                if len(raw) >= 10_000 or examined > 50_000:
                    break
        finally:
            workbook.close()
        self.result["preparation"]["xlsx_read_seconds"] = time.perf_counter() - begin
        if not raw:
            raise ValueError("Aucune ligne source de l'exercice demandé")
        self.log("xlsx_bounded_sample_read")
        from reconciliation.campaigns import normalize_inventory

        matched, mismatch = [], collections.Counter()
        matching_keys, ids_projects = set(), collections.defaultdict(set)
        begin = time.perf_counter()
        with self.args.bundle.open(encoding="utf-8") as source:
            next(source)
            for line in source:
                self.check()
                record = json.loads(line)
                if record.get("type") != "inventory":
                    break
                current = record["atlas"]
                key = (str(current["Code projet"]).strip().upper(), str(current["Id"]).strip())
                if key not in raw:
                    continue
                if key in matching_keys:
                    raise ValueError("Identité répétée dans l'inventaire sélectionné")
                matching_keys.add(key)
                current = normalize_inventory(current, extended=True,
                                              ods_label_policy=header.get("ods_label_policy"))
                source_row = dict(raw[key])
                # Alias réel du loader : le JDD brut emploie la forme singulière.
                if "Montant refacturables" not in source_row:
                    source_row["Montant refacturables"] = source_row.get("Montant refacturable (€)")
                raw_normalized = normalize_inventory(source_row, extended=True,
                                                     ods_label_policy=header.get("ods_label_policy"))
                differences = [field for field in current if current[field] != raw_normalized[field]]
                if differences:
                    mismatch.update(differences)
                    continue
                original = {column: serial(raw[key][column]) for column in source_columns}
                options, overrides = variants(original, current)
                matched.append((original, options, overrides))
                ids_projects[key[1]].add(key[0])
        self.result["preparation"]["jsonl_pairing_seconds"] = time.perf_counter() - begin
        if len(matched) < 1000:
            raise ValueError("Moins de 1000 lignes appariées fidèlement à la même extraction")
        self.result["sample"] = {
            "source_distinct_rows": len(raw), "matched_rows": len(matched),
            "examined_physical_rows": examined, "duplicates_in_scanned_prefix": duplicates,
            "conflicts_in_scanned_prefix": conflicts, "missing_counterparts": len(raw) - len(matching_keys),
            "mismatching_rows": len(matching_keys) - len(matched), "mismatching_fields": dict(mismatch),
            "cross_project_ids_in_sample": sum(len(v) > 1 for v in ids_projects.values()),
            "projects": len({row[1]["A"]["project_code"] for row in matched}),
            "status_counts": dict(collections.Counter(row[1]["A"]["bap_status"] for row in matched)),
            "available_columns": source_columns, "unavailable_columns": sorted(set(HEADERS) - set(source_columns)),
            "transported_columns": list(TRANSPORTED), "missing_transport_columns": MISSING,
            "override_counts": dict(collections.Counter(column for row in matched for column in row[2])),
            "fill_rate": stats([sum(v not in (None, "") for v in row[0].values()) / len(row[0])
                                for row in matched]),
            "comments_lengths": stats([sum(len(str(row[0].get(c) or ""))
                                           for c in ("Commentaires", "Commentaires sur écart"))
                                       for row in matched]),
            "faithful_b_rows": len(matched),
            "bias": "Préfixe déterministe de 10000 identités au plus, pas un échantillon aléatoire global. "
                    "1000 lignes stratifiées par projet/statut/longueur des commentaires dans ce même préfixe. "
                    "Conflits et doublons hors préfixe non vérifiés ; cellules calculées lues en data_only.",
        }
        self.log("sample_paired_and_fidelity_checked")
        return matched

    def subset(self, sample):
        buckets = collections.defaultdict(list)
        for row in sample:
            a = row[1]["A"]
            length = sum(len(str(row[0].get(c) or "")) for c in (
                "Commentaires", "Commentaires sur écart"))
            buckets[(a["project_code"], a["bap_status"], min(length // 100, 10))].append(row)
        result = []
        while len(result) < 1000:
            for bucket in buckets.values():
                if bucket:
                    result.append(bucket.pop())
                    if len(result) == 1000:
                        break
        return result

    def serialization(self, sample):
        for variant in "ABC":
            self.check()
            begin = time.perf_counter()
            encoded = [(dumps({"type": "inventory", "atlas": row[1][variant]}) + "\n").encode()
                       for row in sample]
            elapsed = time.perf_counter() - begin
            lengths = list(map(len, encoded))
            compressed = len(gzip.compress(b"".join(encoded), mtime=0))
            self.result.setdefault("serialization", {})[variant] = {
                "rows": len(sample), "jsonl_bytes": sum(lengths), "gzip_bytes": compressed,
                "seconds": elapsed, "row_bytes": stats(lengths),
                "simulation": "Forme JSONL normalisée côté Django ; pas une régénération du JSONL moteur.",
            }
        self.log("serialization_measured")

    def physical(self, sample):
        from django.db import connection, transaction
        from reconciliation.campaigns import inventory_key
        from reconciliation.incomplete_accounting import missing_mask
        from reconciliation.models import CampaignInventory

        from reconciliation_contract import control_identity, digest
        from reconciliation_contract.sage_inventory import ods_scope

        connection.ensure_connection()
        with connection.cursor() as cursor:
            cursor.execute("SELECT version(),current_database(),current_user")
            version, database, _user = cursor.fetchone()
            if database != "jdd_volume_disposable":
                raise ValueError("Base non jetable : écriture refusée")
            cursor.execute("SET statement_timeout='10000ms'")
            cursor.execute("SET lock_timeout='2000ms'")
            cursor.execute("SET idle_in_transaction_session_timeout='30000ms'")
            cursor.execute("SET transaction_timeout='30000ms'")
            cursor.execute("SHOW default_toast_compression")
            compression = cursor.fetchone()[0]
            cursor.execute("SHOW block_size")
            page_bytes = int(cursor.fetchone()[0])
            self.result["postgresql"] = {
                "version": version, "default_toast_compression": compression,
                "block_size": page_bytes, "isolated": True, "target_version": "inconnue",
                "container_limits": "2 CPU, 1 GiB RAM, données tmpfs 512 MiB, image locale postgres:18",
                "target_occupancy_bytes": None,
            }
        subsets = [self.subset(sample)]
        if len(sample) > 1000:
            subsets.append(sample)
        for rows in subsets:
            for repeat in range(3):
                order = ("ABC", "BCA", "CAB")[repeat]
                for variant in order:
                    self.check()
                    schema = f"bench_{variant.lower()}_{len(rows)}_{repeat}"
                    with connection.cursor() as cursor:
                        cursor.execute(f'CREATE SCHEMA "{schema}"')
                        cursor.execute(f'SET search_path TO "{schema}"')
                        cursor.execute("CREATE TABLE reconciliation_campaign "
                                       "(id bigint PRIMARY KEY, metadata jsonb NOT NULL)")
                        manifest = {} if variant == "A" else {
                            "jdd_source_version": 1,
                            "available_columns": self.result["sample"]["available_columns"],
                            "unavailable_columns": self.result["sample"]["unavailable_columns"],
                        }
                        cursor.execute("INSERT INTO reconciliation_campaign VALUES (1,%s::jsonb)",
                                       [dumps(manifest)])
                    # Schéma physique et index générés par le vrai modèle, sans migration.
                    with connection.schema_editor() as editor:
                        editor.create_model(CampaignInventory)
                    before = self.sizes(connection)
                    begin = time.perf_counter()
                    records = []
                    for row in rows:
                        data = row[1][variant]
                        a = row[1]["A"]
                        records.append(CampaignInventory(
                            campaign_id=1, business_key=inventory_key(a),
                            project_code=a["project_code"], source_id=a["source_id"],
                            fiscal_year=a["fiscal_year"], data=data,
                            control_key=digest(control_identity(a)), ods_scope=ods_scope(a),
                            sage_missing_mask=missing_mask(a, a["fiscal_year"]),
                            differences={}, change="NEW", present=True, business_version=0,
                        ))
                    preparation_seconds = time.perf_counter() - begin
                    begin = time.perf_counter()
                    with transaction.atomic():
                        CampaignInventory.objects.bulk_create(records, batch_size=500)
                    insert_commit_seconds = time.perf_counter() - begin
                    after = self.sizes(connection)
                    self.result["measurements"].append({
                        "variant": variant, "rows": len(rows), "repeat": repeat + 1,
                        "empty": before, "filled": after,
                        "net_total_bytes": after["total"] - before["total"],
                        "net_bytes_per_row": (after["total"] - before["total"]) / len(rows),
                    })
                    self.result["timings"].append({
                        "variant": variant, "rows": len(rows), "repeat": repeat + 1,
                        "prepare_seconds": preparation_seconds,
                        "insert_commit_seconds": insert_commit_seconds,
                        "insert_rows_per_second": len(rows) / insert_commit_seconds,
                    })
                    # Libère uniquement le schéma créé dans cette base jetable.
                    with connection.cursor() as cursor:
                        cursor.execute('SET search_path TO public')
                        cursor.execute(f'DROP SCHEMA "{schema}" CASCADE')
                    self.log(f"postgresql_{len(rows)}_{repeat + 1}_{variant}")

    def sizes(self, connection):
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT pg_total_relation_size(oid),pg_table_size(oid),pg_indexes_size(oid),
                       CASE WHEN reltoastrelid=0 THEN 0 ELSE pg_total_relation_size(reltoastrelid) END
                FROM pg_class WHERE oid='reconciliation_campaigninventory'::regclass
            """)
            total, table, indexes, toast = cursor.fetchone()
            cursor.execute("""
                SELECT count(*),min(pg_column_size(data)),avg(pg_column_size(data)),
                       percentile_cont(0.5) WITHIN GROUP (ORDER BY pg_column_size(data)),
                       percentile_cont(0.95) WITHIN GROUP (ORDER BY pg_column_size(data)),
                       max(pg_column_size(data)) FROM reconciliation_campaigninventory
            """)
            count, minimum, average, median, p95, maximum = cursor.fetchone()
            cursor.execute("""
                SELECT count(*) FROM pg_index
                WHERE indrelid='reconciliation_campaigninventory'::regclass
            """)
            index_count = cursor.fetchone()[0]
        return {"total": total, "table_including_toast": table, "indexes": indexes,
                "toast_included_not_added": toast, "index_count": index_count, "rows": count,
                "jsonb_column_bytes": {"min": minimum, "mean": float(average) if average else None,
                                       "median": median, "p95": p95, "max": maximum}}

    def run(self):
        self.log("start")
        header = self.metadata()
        sample = self.sample(header)
        self.serialization(sample)
        if self.args.docker:
            self.physical(sample)
        else:
            self.result["postgresql"] = {"available": False, "reason": "Exécution sans PostgreSQL isolé"}
        self.result["status"] = "completed"
        self.log("completed")


def self_check():
    # Vérifications sans données réelles : pertes numériques, dates et Id.
    assert len(TRANSPORTED) == 13 and len(MISSING) == 18
    original = dict.fromkeys(HEADERS)
    original.update({"Id": " 0001 ", "Code projet": "p1", "Année": 2026,
                     "Total charges projet (€)": "1.001", "Date comptable": "2026-01-01T10:00:00",
                     "Nb unités prévues": 3, "Commentaires": "=source"})
    current = {field: None for field in TRANSPORTED.values()}
    current.update(source_id="0001", project_code="P1", fiscal_year=2026,
                   total_project_charges="1.00", accounting_date="2026-01-01", unit_count="99")
    result, overrides = variants(original, current)
    assert {"Id", "Code projet", "Total charges projet (€)", "Date comptable"}.issubset(overrides)
    assert result["B"]["jdd_source_v1"]["Nb unités prévues"] == 3
    assert "Commentaires" in result["B"]["jdd_source_v1"]
    assert result["C"]["jdd_source_v1"] == original


def worker(args):
    sys.path.insert(0, str(APP))
    os.environ.update({
        "DJANGO_SETTINGS_MODULE": "config.import_test_settings",
        "IMPORT_TEST_POSTGRES": "1" if args.docker else "0",
        "IMPORT_TEST_HOST": "127.0.0.1", "IMPORT_TEST_PORT": str(args.port),
        "IMPORT_TEST_DB": "jdd_volume_disposable", "IMPORT_TEST_USER": "jdd_volume_test",
        "IMPORT_TEST_PASSWORD": "disposable_local_only", "MATCHING_JOB_RUNNER": "local",
    })
    import django

    django.setup()
    self_check()
    study = Study(args)
    try:
        study.run()
    except Exception as exc:  # noqa: BLE001 -- ne jamais publier une valeur dans une erreur SQL
        # Les messages SQL peuvent contenir des valeurs : ne publier que le type.
        study.result["status"] = "partial"
        study.result["errors"].append({"type": type(exc).__name__,
                                      "phase": "voir le dernier jalon agrégé"})
        study.log("stopped_with_partial_results")
        raise SystemExit(2) from None


def supervisor(args):
    folder = args.output.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    budget_path = folder / "budget.json"
    start = time.time()
    # x : un essai interrompu ne peut pas réinitialiser son compteur.
    with budget_path.open("x", encoding="utf-8") as target:
        json.dump({"start_epoch": start, "deadline_epoch": start + 900,
                   "global_limit_seconds": 900}, target)
    name = "jdd-volume-" + uuid.uuid4().hex[:12]
    container_started = False
    code = 2
    try:
        if args.docker:
            command = ["docker", "run", "--detach", "--rm", "--pull=never", "--name", name,
                       "--label", "purpose=jdd-volume-disposable", "--memory=1g", "--cpus=2",
                       "--tmpfs", "/var/lib/postgresql:rw,size=536870912",
                       "-p", f"127.0.0.1:{args.port}:5432",
                       "-e", "POSTGRES_DB=jdd_volume_disposable",
                       "-e", "POSTGRES_USER=jdd_volume_test",
                       "-e", "POSTGRES_PASSWORD=disposable_local_only", "postgres:18"]
            process = subprocess.run(command, capture_output=True, timeout=30, check=False)
            container_started = process.returncode == 0
            if not container_started:
                print('{"postgresql":"unavailable","fallback":"serialization_only"}', flush=True)
                args.docker = False
            else:
                import psycopg

                while True:
                    if time.time() - start > 45:
                        args.docker = False
                        break
                    try:
                        with psycopg.connect(host="127.0.0.1", port=args.port,
                                             dbname="jdd_volume_disposable", user="jdd_volume_test",
                                             password="disposable_local_only", connect_timeout=2):
                            break
                    except psycopg.OperationalError:
                        time.sleep(.5)
        worker_args = [sys.executable, str(Path(__file__).resolve()), "--worker",
                       "--atlas", str(args.atlas), "--bundle", str(args.bundle),
                       "--output", str(folder), "--port", str(args.port)]
        if args.docker:
            worker_args.append("--docker")
        remaining = max(.1, start + 880 - time.time())
        try:
            result = subprocess.run(worker_args, timeout=remaining, check=False)
            code = result.returncode
        except subprocess.TimeoutExpired:
            print('{"status":"global_deadline_worker_stopped"}', flush=True)
            code = 124
    finally:
        if container_started:
            # Nom généré ici ; aucun conteneur préexistant n'est ciblé.
            subprocess.run(["docker", "rm", "--force", name], capture_output=True,
                           timeout=10, check=False)
        budget = json.loads(budget_path.read_text(encoding="utf-8"))
        budget.update(finished_epoch=time.time(), total_wall_seconds=time.time() - start,
                      worker_exit_code=code, container_created=container_started,
                      container_cleanup_attempted=container_started)
        budget_path.write_text(dumps(budget), encoding="utf-8")
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--atlas", type=Path, default=ROOT / "data/inputs/JDD.xlsx")
    parser.add_argument("--bundle", type=Path, default=ROOT / "data/outputs/campagne_06122026.jsonl")
    parser.add_argument("--output", type=Path, default=ROOT / ".work_app/jdd-volume-20261213")
    parser.add_argument("--port", type=int, default=55439)
    parser.add_argument("--docker", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        worker(args)
    else:
        raise SystemExit(supervisor(args))


if __name__ == "__main__":
    main()
