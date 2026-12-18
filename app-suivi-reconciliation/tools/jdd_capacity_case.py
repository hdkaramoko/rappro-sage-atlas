"""Banc synthétique uniquement : préparation PostgreSQL privée et serveur HTTP WSGI.

Aucune tâche de fond applicative n'est implémentée. Ce serveur ne doit jamais
être utilisé en production ; ses réglages élevés servent seulement aux mesures.
"""

import argparse
import hashlib
import json
import os
import sys
import tempfile
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from time import perf_counter

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))


def configure(args):
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.import_test_settings"
    from django.conf import settings

    if not os.environ.get("JDD_CAPACITY_ISOLATED") == "1":
        raise ValueError("Banc isolé requis")
    settings.DEBUG = False
    settings.SECRET_KEY = "synthetic-jdd-capacity-only"
    settings.ALLOWED_HOSTS = ["127.0.0.1", "localhost", "testserver"]
    settings.FORCE_SCRIPT_NAME = None
    settings.STATIC_URL = "/static/"
    settings.SESSION_COOKIE_PATH = "/"
    settings.CSRF_COOKIE_PATH = "/"
    settings.MATCHING_S3_BUCKET = ""
    settings.MATCHING_STORAGE_BACKEND = "filesystem"
    settings.MATCHING_JOB_ROOT = args.folder / "imports-private"
    import django

    django.setup()
    from django.db import connection

    if (
        connection.vendor != "postgresql"
        or connection.settings_dict["NAME"] != "jdd_export_capacity"
    ):
        raise ValueError("Base synthétique exclusivement")
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), current_setting('server_version_num')")
        name, version = cursor.fetchone()
        assert name == "jdd_export_capacity" and int(version) // 10000 == 18


def prepare(args):
    from django.conf import settings
    from django.contrib.auth import get_user_model
    from django.core.management import call_command
    from django.db import connection, transaction
    from django.test import Client
    from imports_app.services import build_business_key
    from projects.models import Project, ProjectPortfolio
    from reconciliation.accounting_models import AccountingProject
    from reconciliation.campaigns import decision_record, group_snapshot, source_record
    from reconciliation.models import (
        AtlasAdjustment,
        Campaign,
        CampaignGlobalControl,
        CampaignGroup,
        CampaignInventory,
        CampaignReview,
        CampaignSageEntry,
        ControlContribution,
        LineReview,
        MultipleControl,
        ReconciliationTransaction,
        ReviewGroup,
    )
    from reconciliation.review import signature

    from reconciliation_contract import control_identity, digest, entry_from_sage, snapshot
    from reconciliation_contract.corrected_jdd import HEADERS
    from reconciliation_contract.jdd_source import complement, encode, manifest
    from reconciliation_contract.sage_inventory import (
        consolidate,
        exclusion_policy,
        inventory_record,
    )

    call_command("migrate", verbosity=0)
    if Campaign.objects.exists():
        raise ValueError("Base non vide : aucune réécriture autorisée")
    started = perf_counter()
    users = [get_user_model().objects.create_user(f"capacity-{index}") for index in range(2)]
    campaign = Campaign.objects.create(
        name="Capacité JDD strictement synthétique",
        scope="capacity",
        fiscal_year=2026,
        is_current=True,
        metadata={
            "schema_version": 3,
            "generated_at": "2026-12-15T12:00:00+00:00",
            "amount_field": "total_sage_charges",
            "tolerance": "0.01",
            "capabilities": ["sage_inventory_v1", "odg_initial_groups_v1"],
            "jdd_source": manifest(HEADERS),
        },
    )
    policy = exclusion_policy([])
    specs = [
        ("SMALL", min(1000, args.rows_per_project)),
        ("MID", min(5000, args.rows_per_project)),
        ("BIG", 3 * args.rows_per_project),
    ] + [(f"P{index:03}", args.rows_per_project) for index in range(1, args.projects + 1)]
    if getattr(args, "portfolio_only", False):
        specs = [(code, size) for code, size in specs if code.startswith("P")]
    stats = {"atlas": 0, "validated": 0, "accounted": 0, "pending": 0, "zero": 0}
    for code, size in specs:
        project = Project.objects.create(code=code, label=f"Projet synthétique {code}")
        ProjectPortfolio.objects.bulk_create(
            [ProjectPortfolio(user=u, project=project) for u in users]
        )
        total, pending = Decimal(0), Decimal(0)
        for lower in range(0, size, 250):
            inventories, extras, transactions, groups, entries, native, links = (
                [],
                [],
                [],
                [],
                [],
                [],
                [],
            )
            for index in range(lower, min(lower + 250, size)):
                identifier = f"{index:08}"
                accounted = index % 10 < 6
                validated = index % 10 in (6, 7, 8)
                zero = index % 100 < 2
                raw_amount = (
                    Decimal("120.12")
                    + Decimal(index % 37) / 100
                    + Decimal(index % 3) * Decimal("0.000123")
                )
                if index % 20 == 0:
                    raw_amount = -raw_amount
                amount = raw_amount.quantize(Decimal("0.01"))
                document = f"FAC-{code}-{identifier}"
                seed = f"{code}:{identifier}"
                comment = (
                    (
                        "Clôture synthétique ; justificatif vérifié "
                        + hashlib.sha256(seed.encode()).hexdigest()
                    )
                    if index % 10 < 2
                    else None
                )
                if index % 100 == 99:
                    comment = hashlib.shake_256(seed.encode()).hexdigest(512)
                data = dict(
                    project_code=code,
                    fiscal_year=2026,
                    source_id=identifier,
                    bap_status="Comptabilisé" if accounted else "Envoyé SAGE",
                    total_project_charges=str(amount),
                    total_sage_charges=str(amount) if accounted else None,
                    sage_document_number=document if accounted else "",
                    accounting_date="2026-01-15" if accounted else None,
                    atlas_label=f"Dépense synthétique {index % 97}",
                    sage_label=f"Charge {index % 97}",
                    sage_third_party_code=f"T{index % 71:04}",
                    currency="EUR",
                    display_bap=f"BAP-{index // 50}",
                    rebillable_amount="0",
                    planned_unit_price="12.123456",
                    unit_count="99",
                )
                source = dict.fromkeys(HEADERS)
                source.update(
                    dict(
                        zip(
                            (HEADERS[i] for i in (0, 1, 7, 8, 11, 12, 13, 14, 16, 17, 21, 25, 30)),
                            (
                                code,
                                2026,
                                data["sage_label"],
                                data["sage_third_party_code"],
                                data["display_bap"],
                                data["bap_status"],
                                data["accounting_date"],
                                data["sage_document_number"],
                                raw_amount,
                                data["total_sage_charges"],
                                0,
                                Decimal("12.123456"),
                                identifier,
                            ),
                            strict=True,
                        )
                    )
                )
                source.update(
                    {
                        HEADERS[2]: datetime(2026, 1, 1, 10, 30),
                        HEADERS[3]: datetime(2026, 12, 31) if index % 2 else None,
                        HEADERS[4]: f"{index % 50:04}",
                        HEADERS[5]: f"Budget {index % 50}",
                        HEADERS[6]: f"Tiers {index % 71}",
                        HEADERS[9]: "Prestation" if index % 3 else None,
                        HEADERS[10]: "Service",
                        HEADERS[15]: document if index % 2 else None,
                        HEADERS[18]: raw_amount - amount if accounted else None,
                        HEADERS[19]: "Oui" if index % 4 else None,
                        HEADERS[20]: comment if index % 10 == 0 else None,
                        HEADERS[22]: Decimal("5.75") if index % 4 else None,
                        HEADERS[23]: "MBO" if index % 5 == 0 else None,
                        HEADERS[24]: Decimal("2.5"),
                        HEADERS[26]: comment,
                        HEADERS[27]: datetime(2026, 1, 1, 12, 13, 14),
                        HEADERS[28]: "Auteur synthétique",
                        HEADERS[29]: datetime(2026, 1, 5, 11, 12),
                    }
                )
                key = digest(control_identity(data))
                inventory = CampaignInventory(
                    campaign=campaign,
                    project_code=code,
                    fiscal_year=2026,
                    source_id=identifier,
                    business_key=build_business_key(code, identifier, 2026),
                    data=data,
                    control_key=key,
                    jdd_source=complement(
                        {h: encode(h, v) for h, v in source.items()},
                        data,
                        campaign.metadata["jdd_source"],
                    ),
                )
                inventories.append(inventory)
                stats["atlas"] += 1
                if accounted:
                    stats["accounted"] += 1
                    total += 0 if zero else amount
                    if zero:
                        extras.append(inventory)
                        stats["zero"] += 1
                elif not validated:
                    pending += amount
                    stats["pending"] += 1
                else:
                    total += amount
                    stats["validated"] += 1
                    raw = {
                        "Projet": code,
                        "Numéro pièce": document,
                        "Date comptable": "2026-01-15",
                        "Journal": "FAC",
                        "N° de ligne comptable": "1",
                        "N° de ligne Analytique": "1",
                        "Charges (Dépenses)": str(amount),
                        "Libellé pièce": data["sage_label"],
                        "Code Tiers - Tiers doc Orig": data["sage_third_party_code"],
                        "Devise": "EUR",
                    }
                    entry = entry_from_sage(raw)
                    raw["entry_ref"] = entry["ref"]
                    record = inventory_record(entry, policy)
                    sage = CampaignSageEntry(
                        campaign=campaign,
                        project_code=code,
                        fiscal_year=2026,
                        document=document,
                        entry_ref=entry["ref"],
                        record_id=record["record_id"],
                        control_key=record["control_key"],
                        amount=amount,
                        data=record,
                    )
                    group = ReviewGroup(
                        project=project,
                        key=digest([code, identifier]),
                        rule="MATCH_AMOUNT",
                        match_status="MATCHED",
                        sage_total=amount,
                        evidence=[{"rows": [raw]}],
                    )
                    item = ReconciliationTransaction(
                        project=project,
                        business_key=inventory.business_key,
                        reference=identifier,
                        label=data["atlas_label"],
                        source_id=identifier,
                        fiscal_year=2026,
                        atlas_label=data["atlas_label"],
                        bap_status="Envoyé SAGE",
                        total_project_charges=amount,
                        sage_third_party_code=data["sage_third_party_code"],
                        sage_bap_number=data["display_bap"],
                        rebillable_amount=0,
                        planned_unit_price=Decimal("12.123456"),
                        unit_count=99,
                    )
                    transactions.append(item)
                    groups.append(group)
                    entries.append(sage)
                    identity = control_identity(entry, sage=True)
                    proof = snapshot(identity, [], [entry], amount_field="total_sage_charges")
                    native.append(
                        MultipleControl(
                            campaign=campaign,
                            key=record["control_key"],
                            project_code=code,
                            strategy=identity["strategy"],
                            status=proof["status"],
                            data=proof,
                        )
                    )
                    links.append((item, group, sage, raw, record, identity))
            with transaction.atomic():
                CampaignInventory.objects.bulk_create(inventories, batch_size=250)
                AtlasAdjustment.objects.bulk_create(
                    [
                        AtlasAdjustment(
                            inventory=i,
                            reason="AMOUNT",
                            amount=0,
                            comment="Correction synthétique à zéro",
                            actor=users[0],
                        )
                        for i in extras
                    ],
                    batch_size=250,
                )
                if links:
                    ReconciliationTransaction.objects.bulk_create(transactions, batch_size=250)
                    ReviewGroup.objects.bulk_create(groups, batch_size=250)
                    CampaignSageEntry.objects.bulk_create(entries, batch_size=250)
                    MultipleControl.objects.bulk_create(native, batch_size=250)
                    frozen_groups = [
                        CampaignGroup(campaign=campaign, key=g.key, data=group_snapshot(g))
                        for g in groups
                    ]
                    CampaignGroup.objects.bulk_create(frozen_groups, batch_size=250)
                    reviews = []
                    for item, g, sage, _raw, _record, _identity in links:
                        line = LineReview(
                            transaction=item,
                            group=g,
                            campaign=campaign,
                            state="VALIDATED",
                            version=1,
                            updated_by=users[0],
                            validated_at=datetime.fromisoformat("2026-12-15T00:00:00+00:00"),
                            values={
                                k: {"mode": "SET", "value": v}
                                for k, v in {
                                    "amount": str(item.total_project_charges),
                                    "status": "Comptabilisé",
                                    "document": sage.document,
                                    "date": "2026-01-15",
                                }.items()
                            },
                            comment="Justificatif synthétique contrôlé",
                        )
                        line.source_signature = signature(line)
                        reviews.append(line)
                    LineReview.objects.bulk_create(reviews, batch_size=250)
                    CampaignReview.objects.bulk_create(
                        [
                            CampaignReview(
                                campaign=campaign,
                                line=line,
                                group=fg,
                                project=project,
                                source=source_record(line),
                                decision=decision_record(line),
                                fingerprint=digest(line.transaction.business_key),
                            )
                            for line, fg in zip(reviews, frozen_groups, strict=True)
                        ],
                        batch_size=250,
                    )
                    ControlContribution.objects.bulk_create(
                        [
                            ControlContribution(
                                control=control,
                                line=line,
                                amount=sage.amount,
                                entries=[sage.entry_ref],
                            )
                            for control, line, sage in zip(native, reviews, entries, strict=True)
                        ],
                        batch_size=250,
                    )
                    global_rows = []
                    for line, sage, info in zip(reviews, entries, links, strict=True):
                        record, identity = info[4], info[5]
                        allocation = {
                            "line_key": str(line.pk),
                            "amount": str(sage.amount),
                            "refs": [sage.entry_ref],
                            "validated": True,
                            "current": True,
                            "source_status": "Envoyé SAGE",
                        }
                        result = consolidate(
                            identity,
                            [],
                            [record],
                            [allocation],
                            amount_field="total_sage_charges",
                            tolerance="0.01",
                        )
                        global_rows.append(
                            CampaignGlobalControl(
                                campaign=campaign,
                                key=sage.control_key,
                                project_code=code,
                                state=result["state"],
                                data=result,
                            )
                        )
                    CampaignGlobalControl.objects.bulk_create(global_rows, batch_size=250)
        AccountingProject.objects.create(
            campaign=campaign,
            project_code=code,
            atlas=total,
            sage=total,
            state="CADRE",
            gap=0,
            data={
                "prepared": True,
                "totals": {
                    "atlas": str(total),
                    "outside_atlas": "0",
                    "unattached_sage": "0",
                    "pending_initial": str(pending),
                },
                "issues": [],
            },
        )
        print(
            json.dumps(
                {
                    "prepared_project": code,
                    "rows": size,
                    "elapsed": round(perf_counter() - started, 2),
                }
            ),
            flush=True,
        )
    cookies = []
    for user in users:
        client = Client()
        client.force_login(user)
        cookies.append(client.cookies[settings.SESSION_COOKIE_NAME].value)
    with connection.cursor() as cursor:
        cursor.execute("ANALYZE")
        cursor.execute("SELECT pg_database_size(current_database())")
        database_bytes = cursor.fetchone()[0]
    (args.folder / "fixture.json").write_text(
        json.dumps(
            {
                "campaign": campaign.pk,
                "cookie_name": settings.SESSION_COOKIE_NAME,
                "cookies": cookies,
                "scopes": {
                    "1k": ["SMALL"],
                    "5k": ["MID"],
                    "10k": ["P001"],
                    "30k": ["BIG"],
                    "portfolio": [code for code, _ in specs if code.startswith("P")],
                },
                "rows": {
                    "1k": min(1000, args.rows_per_project),
                    "5k": min(5000, args.rows_per_project),
                    "10k": args.rows_per_project,
                    "30k": 3 * args.rows_per_project,
                    "portfolio": args.projects * args.rows_per_project,
                },
                "stats": stats,
                "database_bytes": database_bytes,
                "preparation_seconds": perf_counter() - started,
            }
        ),
        encoding="utf-8",
    )


def serve(args):
    from unittest.mock import patch
    from wsgiref.simple_server import WSGIRequestHandler, make_server

    from django.conf import settings
    from django.core.wsgi import get_wsgi_application

    from reconciliation import jdd_export

    tmp = args.folder / "temp"
    tmp.mkdir()
    tempfile.tempdir = str(tmp)
    settings.JDD_EXPORT_MAX_ROWS = 1000 if args.profile == "default" else 1_048_575
    settings.JDD_EXPORT_MAX_BYTES = 1024**3 if args.profile == "completion" else 32 * 1024**2
    original = jdd_export.write_corrected_jdd

    def writer(*a, **kw):
        result = original(*a, **kw)
        size = result.seek(0, 2)
        result.seek(0)
        (args.folder / "generated.json").write_text(
            json.dumps({"xlsx_bytes": size}), encoding="utf-8"
        )
        return result

    jdd_export.write_corrected_jdd = writer
    app = get_wsgi_application()

    class Quiet(WSGIRequestHandler):
        def log_message(self, *a):
            pass

    clock = (
        patch.object(jdd_export, "monotonic", lambda: 0) if args.profile == "completion" else None
    )
    if clock:
        clock.start()
    with make_server("127.0.0.1", args.port, app, handler_class=Quiet) as server:
        (args.folder / "ready.json").write_text(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "profile": args.profile,
                    "max_rows": settings.JDD_EXPORT_MAX_ROWS,
                    "max_seconds": settings.JDD_EXPORT_MAX_SECONDS,
                    "max_bytes": settings.JDD_EXPORT_MAX_BYTES,
                }
            ),
            encoding="utf-8",
        )
        server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "serve"))
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--projects", type=int, default=30)
    parser.add_argument("--port", type=int, default=18540)
    parser.add_argument("--rows-per-project", type=int, default=10000)
    parser.add_argument("--portfolio-only", action="store_true")
    parser.add_argument("--profile", choices=("default", "strict", "completion"), default="strict")
    args = parser.parse_args()
    configure(args)
    prepare(args) if args.action == "prepare" else serve(args)
