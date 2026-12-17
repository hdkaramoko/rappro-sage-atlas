"""Opt-in PostgreSQL recovery. Compatibility exceptions never escape this module.

Planning only reads. Applying rechecks the signed plan under publication/campaign
locks and uses the ordinary business services. Original events remain separate
archive records rather than being mistaken for new human actions.
"""

import copy
import hashlib
import json
import os
import re
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from django.contrib.auth import get_user_model
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction
from django.utils.dateparse import parse_datetime
from reconciliation_contract import money
from reconciliation_contract.matching_policy import rule_tolerance

from .history import history_batch
from .models import (
    AtlasAdjustment,
    Campaign,
    CampaignAction,
    CampaignInventory,
    CampaignReview,
    CampaignSageEntry,
    ControlContribution,
    LineReview,
    ManualAllocation,
    ManualReconciliation,
    ValidationMigrationRecord,
    ValidationMigrationRun,
)


class MigrationError(ValueError):
    """Safe user-facing error, containing no driver connection details."""


def plain(value):
    return json.loads(json.dumps(value, cls=DjangoJSONEncoder, ensure_ascii=False))


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(plain(value), sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def source_digest(source):
    # Physical database addresses may change after a restore; the provenance is
    # content-addressed. Physical identity is checked separately, before writing.
    return fingerprint({k: v for k, v in source.items() if k != "database_identity"})


def implementation_digest():
    root = Path(__file__).parent
    return fingerprint(
        {
            name: hashlib.sha256((root / name).read_bytes()).hexdigest()
            for name in (
                "validation_migration.py",
                "business.py",
                "review.py",
                "history.py",
                "accounting.py",
                "corrected_jdd.py",
            )
        }
    )


def source_connection(selector):
    if re.fullmatch(r"env:[A-Za-z_][A-Za-z0-9_]*", selector):
        value = os.environ.get(selector[4:])
        if not value:
            raise MigrationError("Variable de connexion source absente.")
        return value
    if re.fullmatch(r"service:[A-Za-z0-9_.-]+", selector):
        return "service=" + selector[8:]
    raise MigrationError(
        "--source doit désigner env:NOM ou service:NOM, jamais une connexion en clair."
    )


def database_identity(cursor):
    cursor.execute("SELECT current_database(), inet_server_addr()::text, inet_server_port()")
    row = cursor.fetchone()
    return fingerprint(list(row.values()) if isinstance(row, dict) else list(row))


def read_source(selector):
    """A separate libpq connection, server-enforced read-only consistent snapshot."""
    import psycopg
    from psycopg.rows import dict_row

    try:
        with psycopg.connect(
            source_connection(selector),
            row_factory=dict_row,
            connect_timeout=10,
            options=(
                "-c default_transaction_read_only=on -c statement_timeout=60000 "
                "-c max_parallel_workers_per_gather=0"
            ),
        ) as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            identity = database_identity(db.cursor())
            campaign_rows = db.execute(
                "SELECT to_jsonb(c) v FROM reconciliation_campaign c WHERE is_current AND published"
            ).fetchall()
            if len(campaign_rows) != 1:
                raise MigrationError("La source doit posséder une seule campagne courante publiée.")
            campaign = campaign_rows[0]["v"]
            rows = db.execute(
                """
                SELECT i.business_key key, to_jsonb(i) inventory, to_jsonb(l) line,
                       to_jsonb(g) review_group, r.decision, r.source review_source,
                       to_jsonb(a) adjustment, to_jsonb(m) link
                FROM reconciliation_campaigninventory i
                LEFT JOIN reconciliation_reconciliationtransaction t
                  ON t.business_key=i.business_key
                LEFT JOIN reconciliation_linereview l
                  ON l.transaction_id=t.id AND l.campaign_id=i.campaign_id
                LEFT JOIN reconciliation_reviewgroup g ON g.id=l.group_id
                LEFT JOIN reconciliation_campaignreview r
                  ON r.line_id=l.id AND r.campaign_id=i.campaign_id
                LEFT JOIN reconciliation_atlasadjustment a ON a.inventory_id=i.id
                LEFT JOIN reconciliation_manualreconciliation m ON m.inventory_id=i.id
                WHERE i.campaign_id=%s AND ((l.validation_source='MANUAL' AND l.version>0)
                      OR a.id IS NOT NULL OR m.id IS NOT NULL)
                ORDER BY i.business_key
            """,
                (campaign["id"],),
            ).fetchall()
            ids = [r["line"]["id"] for r in rows if r["line"]]
            inventories = [r["inventory"]["id"] for r in rows]
            contributions = db.execute(
                """SELECT to_jsonb(c) v, m.key control_key, m.strategy
                FROM reconciliation_controlcontribution c
                JOIN reconciliation_multiplecontrol m ON m.id=c.control_id
                WHERE c.line_id=ANY(%s) AND m.campaign_id=%s ORDER BY c.id""",
                (ids, campaign["id"]),
            ).fetchall()
            allocations = db.execute(
                """SELECT to_jsonb(a) v FROM reconciliation_manualallocation a
                JOIN reconciliation_manualreconciliation m ON m.id=a.link_id
                WHERE m.inventory_id=ANY(%s) ORDER BY a.id""",
                (inventories,),
            ).fetchall()
            refs = {ref for c in contributions for ref in c["v"]["entries"]}
            entry_ids = [a["v"]["entry_id"] for a in allocations]
            sage = db.execute(
                """SELECT to_jsonb(s) v FROM reconciliation_campaignsageentry s
                WHERE campaign_id=%s AND (entry_ref=ANY(%s) OR id=ANY(%s)) ORDER BY id""",
                (campaign["id"], sorted(refs), entry_ids),
            ).fetchall()
            events = db.execute(
                "SELECT to_jsonb(e) v FROM reconciliation_reviewevent e "
                "WHERE line_id=ANY(%s) ORDER BY id",
                (ids,),
            ).fetchall()
            actions = db.execute(
                "SELECT to_jsonb(e) v FROM reconciliation_campaignaction e "
                "WHERE inventory_id=ANY(%s) ORDER BY id",
                (inventories,),
            ).fetchall()
            users = db.execute(
                "SELECT id,username,email,is_active,is_staff,is_superuser "
                "FROM accounts_user ORDER BY id"
            ).fetchall()
            portfolios = db.execute("""SELECT f.user_id,p.code FROM projects_projectportfolio f
                JOIN projects_project p ON p.id=f.project_id
                ORDER BY f.user_id,p.code""").fetchall()
            return plain(
                dict(
                    database_identity=identity,
                    campaign=campaign,
                    rows=rows,
                    contributions=contributions,
                    allocations=allocations,
                    sage=sage,
                    events=events,
                    actions=actions,
                    users=users,
                    portfolios=portfolios,
                )
            )
    except MigrationError:
        raise
    except Exception:
        raise MigrationError(
            "Lecture PostgreSQL source impossible ; vérifier le service ou la variable sécurisée."
        ) from None


def load_target(campaign, source, user_map):
    """Bounded relevant state, also used to detect changes and verify a replay."""
    from projects.models import ProjectPortfolio

    with connection.cursor() as cursor:
        identity = database_identity(cursor)

    keys = [r["key"] for r in source["rows"]]
    inventories = list(
        CampaignInventory.objects.filter(campaign=campaign, business_key__in=keys)
        .order_by("pk")
        .values()
    )
    docs = {r["v"]["document"] for r in source["sage"]}
    projects = {r["inventory"]["project_code"] for r in source["rows"]}
    entries = list(
        CampaignSageEntry.objects.filter(
            campaign=campaign, project_code__in=projects, document__in=docs
        )
        .order_by("pk")
        .values()
    )
    ctl_keys = {i["control_key"] for i in inventories} | {e["control_key"] for e in entries}
    from .models import CampaignGlobalControl, MultipleControl, ReviewControlContext, ReviewGroup

    # Full key contents matter for partial reservations and ODS groups.
    entries = list(
        CampaignSageEntry.objects.filter(campaign=campaign, control_key__in=ctl_keys)
        .order_by("pk")
        .values()
    )
    lines = list(
        LineReview.objects.filter(campaign=campaign, transaction__business_key__in=keys)
        .order_by("pk")
        .values("transaction__business_key", *[f.attname for f in LineReview._meta.fields])
    )
    inventory_ids = [i["id"] for i in inventories]
    names = {m.get("target") for m in user_map.get("users", {}).values() if isinstance(m, dict)}
    users = list(
        get_user_model()
        .objects.filter(username__in=names)
        .order_by("pk")
        .values("id", "username", "email", "is_active", "is_staff", "is_superuser")
    )
    user_ids = [u["id"] for u in users]
    return plain(
        dict(
            database_identity=identity,
            campaign={
                "id": campaign.pk,
                "metadata": campaign.metadata,
                "current": campaign.is_current,
                "published": campaign.published,
                "inventory_state": campaign.inventory_state,
                "scope": campaign.scope,
                "fiscal_year": campaign.fiscal_year,
            },
            inventories=inventories,
            entries=entries,
            lines=lines,
            groups=list(
                ReviewGroup.objects.filter(pk__in=[line_row["group_id"] for line_row in lines])
                .order_by("pk")
                .values()
            ),
            controls=list(
                CampaignGlobalControl.objects.filter(campaign=campaign, key__in=ctl_keys)
                .order_by("pk")
                .values()
            ),
            proofs=list(
                MultipleControl.objects.filter(campaign=campaign, key__in=ctl_keys)
                .order_by("pk")
                .values()
            ),
            accounted=list(
                CampaignInventory.objects.filter(
                    campaign=campaign,
                    present=True,
                    control_key__in=ctl_keys,
                    data__bap_status="Comptabilisé",
                )
                .order_by("pk")
                .values()
            ),
            contributions=list(
                ControlContribution.objects.filter(
                    control__campaign=campaign, control__key__in=ctl_keys
                )
                .order_by("pk")
                .values()
            ),
            allocations=list(
                ManualAllocation.objects.filter(
                    entry__campaign=campaign, entry__control_key__in=ctl_keys
                )
                .order_by("pk")
                .values()
            ),
            links=list(
                ManualReconciliation.objects.filter(inventory_id__in=inventory_ids)
                .order_by("pk")
                .values()
            ),
            adjustments=list(
                AtlasAdjustment.objects.filter(inventory_id__in=inventory_ids)
                .order_by("pk")
                .values()
            ),
            actions=list(
                CampaignAction.objects.filter(inventory_id__in=inventory_ids)
                .order_by("pk")
                .values()
            ),
            reviews=list(
                CampaignReview.objects.filter(
                    campaign=campaign, line_id__in=[line_row["id"] for line_row in lines]
                )
                .order_by("pk")
                .values()
            ),
            index=list(
                ReviewControlContext.objects.filter(
                    campaign=campaign, review__line_id__in=[line_row["id"] for line_row in lines]
                )
                .order_by("pk")
                .values()
            ),
            users=users,
            portfolios=list(
                ProjectPortfolio.objects.filter(user_id__in=user_ids, project__code__in=projects)
                .order_by("pk")
                .values("user_id", "project__code")
            ),
        )
    )


def reference(data, metadata):
    field = "total_project_charges"
    if data.get("bap_status") == "Comptabilisé":
        field = metadata.get("amount_field") or "total_sage_charges"
    elif (
        data.get("sage_document_number")
        and data.get("accounting_date")
        and money(data.get("total_sage_charges")) is not None
    ):
        field = "total_sage_charges"
    return money(data.get(field))


def entry_identity(entry):
    return fingerprint({k: v for k, v in entry.items() if k != "ref"})


def make_plan(source, target, user_map):
    """Pure, deterministic compatibility/capacity plan, no writes or secret data."""
    sm, tm = source["campaign"]["metadata"], target["campaign"]["metadata"]
    if (source["campaign"]["scope"], source["campaign"]["fiscal_year"]) != (
        target["campaign"]["scope"],
        target["campaign"]["fiscal_year"],
    ):
        raise MigrationError("Périmètre ou exercice cible incompatible.")
    if not isinstance(user_map.get("users"), dict):
        raise MigrationError("Le fichier user-map doit contenir un objet users.")
    policies = (
        "schema_version",
        "amount_field",
        "tolerance",
        "validation_policy",
        "matching_tolerances",
        "sage_amount_currency",
        "ods_party_policy",
    )
    policy_errors = [k for k in policies if sm.get(k) != tm.get(k)]
    old_ex, new_ex = sm.get("sage_exclusions", {}), tm.get("sage_exclusions", {})
    clo_exception = old_ex != new_ex
    if clo_exception and (
        old_ex.get("version") != new_ex.get("version")
        or set(new_ex.get("prefixes", [])) != set(old_ex.get("prefixes", [])) | {"CLO"}
    ):
        policy_errors.append("sage_exclusions")
    invs = {i["business_key"]: i for i in target["inventories"]}
    lines = {line_row["transaction__business_key"]: line_row for line_row in target["lines"]}
    groups = {g["id"]: g for g in target.get("groups", [])}
    users = {u["username"]: u for u in target["users"]}
    old_users = {u["id"]: u for u in source["users"]}
    portfolios = {(p["user_id"], p["project__code"]) for p in target["portfolios"]}
    old_portfolios = {(p["user_id"], p["code"]) for p in source["portfolios"]}

    def actor(actor_id, project):
        old = old_users.get(actor_id)
        spec = user_map["users"].get(old["username"], {}) if old else {}
        new = users.get(spec.get("target"))
        if (
            not old
            or not old["is_active"]
            or not (old["is_staff"] or old["is_superuser"] or (actor_id, project) in old_portfolios)
            or not new
            or not new["is_active"]
            or project not in spec.get("projects", [])
            or not (new["is_staff"] or new["is_superuser"] or (new["id"], project) in portfolios)
        ):
            return None
        return new["id"]

    by_entry, by_ref = defaultdict(list), defaultdict(list)
    for e in target["entries"]:
        by_entry[entry_identity(e["data"]["entry"])].append(e)
        by_ref[e["entry_ref"]].append(e)
    old_sage, old_ids = defaultdict(list), {}
    for e in source["sage"]:
        old_sage[e["v"]["entry_ref"]].append(e["v"])
        old_ids[e["v"]["id"]] = e["v"]
    contributions, allocations = defaultdict(list), defaultdict(list)
    for c in source["contributions"]:
        contributions[c["v"]["line_id"]].append(c)
    for a in source["allocations"]:
        if a["v"]["active"]:
            allocations[a["v"]["link_id"]].append(a["v"])
    controls = {c["key"]: c["current_data"] or c["data"] for c in target["controls"]}
    proofs = {c["key"]: c for c in target["proofs"]}
    reserved = {ref for c in target["contributions"] for ref in c["entries"]}
    reserved.update(
        e["entry_ref"]
        for e in target["entries"]
        if any(a["active"] and a["entry_id"] == e["id"] for a in target["allocations"])
    )
    results = []
    for row in source["rows"]:
        inv, line = invs.get(row["key"]), lines.get(row["key"])
        dec = row["decision"] or {}
        old = row["inventory"]
        result = dict(
            key=row["key"],
            category="archive",
            reasons=[],
            correction=None,
            link=False,
            parts=[],
            actor=None,
            correction_actor=None,
            amount=None,
            align=None,
            exceptions=[],
            source_id=old["source_id"],
            project=old["project_code"],
        )
        results.append(result)
        if not inv or not inv["present"]:
            result.update(category="manual", reasons=["Ligne Atlas cible absente."])
            continue
        protected = (
            line
            and (line["version"] or line["state"] != "DRAFT")
            or inv["business_version"]
            or any(
                x["inventory_id"] == inv["id"]
                for name in ("adjustments", "links", "actions")
                for x in target[name]
            )
        )
        protected = protected or any(
            proof["key"] == inv["control_key"] and proof.get("version", 0)
            for proof in target["proofs"]
        )
        own_control = controls.get(inv["control_key"], {})
        protected = protected or bool(
            own_control.get("odg")
            and own_control.get("auto_validated")
            and not own_control.get("odg_released")
        )
        if protected:
            result.update(
                category="protected", reasons=["Travail cible existant, y compris automatique."]
            )
            continue
        validated = dec.get("state") == "VALIDATED" and dec.get("validation_source") == "MANUAL"
        if (
            validated
            and old["data"].get("bap_status") == "Envoyé SAGE"
            and inv["data"].get("bap_status") == "Comptabilisé"
        ):
            result["category"] = "obsolete"
            continue
        changed = {
            k
            for k in set(old["data"]) | set(inv["data"])
            if old["data"].get(k) != inv["data"].get(k)
        }
        if changed - {"planned_unit_price"}:
            result.update(
                category="manual", reasons=["Source Atlas modifiée : " + ", ".join(sorted(changed))]
            )
            continue
        if changed:
            result["exceptions"].append("atlas_descriptive_price")
        result["reasons"].extend("Politique incompatible : " + p for p in policy_errors)
        correction = row["adjustment"]
        if correction and correction["active"]:
            result["correction_actor"] = actor(correction["actor_id"], inv["project_code"])
            if result["correction_actor"] is None:
                result["reasons"].append("Auteur de correction ou périmètre non résolu.")
            elif correction["reason"] != "AMOUNT":
                result["reasons"].append(
                    "Correction non prise en charge : conserver pour réexamen."
                )
            else:
                result["correction"] = correction
        link = row["link"] if row["link"] and row["link"]["active"] else None
        requested = validated or link
        if not requested:
            result["category"] = "correction" if result["correction"] else "archive"
            if result["reasons"]:
                result["category"] = "manual"
            continue
        result["actor"] = actor(
            dec.get("actor_id") if validated else link["actor_id"], inv["project_code"]
        )
        if result["actor"] is None:
            result["reasons"].append("Auteur de validation ou périmètre non résolu.")
        if link and actor(link["actor_id"], inv["project_code"]) is None:
            result["reasons"].append("Auteur du lien ou périmètre non résolu.")
        if link:
            mapped_link_actor = actor(link["actor_id"], inv["project_code"])
            if mapped_link_actor and mapped_link_actor != result["actor"]:
                result["link_actor"] = mapped_link_actor
            old_adjustment_version = correction["version"] if correction else 0
            if link.get("adjustment_version", 0) != old_adjustment_version:
                result["reasons"].append("Lien historique obsolète après correction.")
        if validated and not dec.get("validated_at"):
            result["reasons"].append("Date de validation historique absente.")
        if validated and (
            not dec.get("current")
            or not row["line"]
            or row["line"]["source_signature"] != dec.get("source_signature")
        ):
            result["reasons"].append("Validation historique obsolète.")
        parts = []
        if link:
            result["link"] = True
            for a in allocations[link["id"]]:
                e = old_ids.get(a["entry_id"])
                parts.append(([e] if e else [], money(a["amount"]), True))
        elif row["line"]:
            for c in contributions[row["line"]["id"]]:
                parts.append(
                    (
                        [old_sage[ref][0] for ref in c["v"]["entries"] if len(old_sage[ref]) == 1],
                        money(c["v"]["amount"]),
                        False,
                    )
                )
                if any(len(old_sage[ref]) != 1 for ref in c["v"]["entries"]):
                    result["reasons"].append("Preuve source ambiguë ou absente.")
        if not parts:
            result["reasons"].append("Affectations historiques absentes.")
        dropped_clo = False
        for entries, amount, partial in parts:
            selected = []
            for old_entry in entries:
                # The only cleanup allowed: excluded CLO with an exactly zero part.
                if old_entry["document"].startswith("CLO"):
                    approved_cleanup = (
                        old["source_id"] == "1665867"
                        and old["project_code"] == "19DDU0C041"
                        and old_entry["document"] == "CLO012606001216"
                        and any(
                            e.get("document") == "GNF0126041594" for es, _, _ in parts for e in es
                        )
                    )
                    if partial and amount == 0 and approved_cleanup:
                        dropped_clo = True
                        continue
                    result["reasons"].append("Une preuve CLO non nulle ne peut pas être reprise.")
                    continue
                matches = by_entry[entry_identity(old_entry["data"]["entry"])]
                if len(matches) != 1:
                    result["reasons"].append("Écriture Sage absente ou ambiguë.")
                    continue
                entry = matches[0]
                before_attrs, after_attrs = (
                    old_entry["data"].get("attributes", {}),
                    entry["data"].get("attributes", {}),
                )
                attr_changes = {
                    k
                    for k in set(before_attrs) | set(after_attrs)
                    if before_attrs.get(k) != after_attrs.get(k)
                }
                if attr_changes - {"Nature de dépenses"}:
                    result["reasons"].append("Attribut Sage significatif modifié.")
                elif attr_changes:
                    result["exceptions"].append("sage_expense_description")
                if (
                    not old_entry["eligible"]
                    or not entry["eligible"]
                    or not entry["data"]["entry"].get("identity_complete")
                ):
                    result["reasons"].append("Écriture Sage exclue ou identité incomplète.")
                if len(by_ref[entry["entry_ref"]]) != 1 or entry["entry_ref"] in reserved:
                    result["reasons"].append("Référence Sage ambiguë ou déjà réservée.")
                if (
                    entry["project_code"] != inv["project_code"]
                    or entry["fiscal_year"] != inv["fiscal_year"]
                ):
                    result["reasons"].append("Preuve Sage hors projet/exercice.")
                selected.append(entry)
            if not selected:
                if not (partial and amount == 0 and dropped_clo):
                    result["reasons"].append("Sélection Sage vide.")
                continue
            if len({e["control_key"] for e in selected}) != 1:
                result["reasons"].append("Répartition Sage modifiée.")
            ctl_key = selected[0]["control_key"]
            current_control = controls.get(ctl_key, {})
            if proofs.get(ctl_key, {}).get("version", 0):
                result["reasons"].append("Décision de contrôle cible protégée.")
            if (
                current_control.get("odg")
                and current_control.get("auto_validated")
                and not current_control.get("odg_released")
            ):
                result["reasons"].append("Décision automatique ODG cible protégée.")
            if not partial:
                proof = proofs.get(ctl_key)
                if (
                    not proof
                    or proof["strategy"] != "STANDARD_BY_DOCUMENT"
                    or proof["status"] == "UNKNOWN"
                    or any(e["data"]["entry"] not in proof["data"]["entries"] for e in selected)
                ):
                    result["reasons"].append("Preuve incompatible avec les contrôles courants.")
            if amount is None or any(money(e["amount"]) is None for e in selected):
                result["reasons"].append("Montant Sage absent.")
                continue
            if partial:
                if (
                    amount == 0
                    or amount * money(selected[0]["amount"]) <= 0
                    or abs(amount) > abs(money(selected[0]["amount"]))
                ):
                    result["reasons"].append("Part Sage de signe ou capacité incompatible.")
            elif sum((money(e["amount"]) for e in selected), Decimal(0)) != amount:
                result["reasons"].append("Répartition individuelle historique non exacte.")
            result["parts"].append(
                dict(
                    control=ctl_key,
                    amount=str(amount),
                    partial=partial,
                    entry_ids=[e["id"] for e in selected],
                    refs=[e["entry_ref"] for e in selected],
                )
            )
        total = sum((money(p["amount"]) for p in result["parts"]), Decimal(0))
        expected = (
            money(dec.get("effective", {}).get("amount")) if validated else money(link["amount"])
        )
        if total != expected:
            result["reasons"].append("Montant validé différent des parts effectivement affectées.")
        if link and total != money(link["amount"]):
            result["reasons"].append("Montant du lien différent de ses parts historiques.")
        result["amount"] = str(total)
        retained = (
            money(correction["amount"])
            if correction and correction["active"]
            else reference(inv["data"], tm)
        )
        if retained is None and inv["data"].get("bap_status") == "Comptabilisé":
            retained = money(inv["data"].get("total_project_charges"))
        delta = total - retained if retained is not None else None
        rule = row["review_group"]["rule"] if row["review_group"] else "UNMATCHED"
        if delta:
            if not validated or abs(delta) > rule_tolerance(rule, tm.get("matching_tolerances")):
                result["reasons"].append("Écart de montant hors tolérance : réexamen manuel.")
            else:
                result["align"] = str(total)
        if retained is None:
            result["reasons"].append("Montant Atlas retenu indisponible.")
        if validated and not line:
            result["reasons"].append("Fiche de revue cible absente.")
        if dropped_clo:
            result["exceptions"].append("discard_erroneous_zero_clo")
        if clo_exception:
            result["exceptions"].append("clo_nonimpact_certificate")
        result["category"] = "restore" if validated else "link"
        candidate_refs = {
            raw.get("entry_ref")
            for candidate in groups.get(
                line["group_id"] if line and "group_id" in line else None, {}
            ).get("evidence", [])
            for raw in candidate.get("rows", [])
        }
        result["via_inventory"] = bool(link) or not {
            ref for part in result["parts"] for ref in part["refs"]
        }.issubset(candidate_refs)
        if result["via_inventory"]:
            signed = [
                money(part["amount"]) if part["partial"] else money(entry["amount"])
                for part in result["parts"]
                for entry in target["entries"]
                if entry["id"] in part["entry_ids"]
            ]
            if any(value < 0 for value in signed) and any(value > 0 for value in signed):
                result["reasons"].append("Compensation charge/avoir : réexamen manuel.")
        if result["reasons"]:
            result["category"] = "manual"
        if any(reason.endswith("cible protégée.") for reason in result["reasons"]):
            result["category"] = "protected"
    # Evaluate claims as a set; never give an arbitrary first row priority.
    claims, totals = defaultdict(list), defaultdict(Decimal)
    for r in results:
        if r["category"] not in ("restore", "link"):
            continue
        inv = invs[r["key"]]
        for p in r["parts"]:
            totals[p["control"]] += money(p["amount"])
            for ref in p["refs"]:
                claims[ref].append((r, p))
            for other in target["accounted"]:
                if other["id"] == inv["id"] or other["control_key"] != p["control"]:
                    continue
                value = reference(other["data"], tm)
                if value == 0:
                    continue
                entries = [e for e in target["entries"] if e["control_key"] == p["control"]]
                matched = [
                    e["entry_ref"]
                    for e in entries
                    if value is not None
                    and money(e["amount"]) is not None
                    and value * money(e["amount"]) >= 0
                    and abs(value - money(e["amount"])) <= Decimal(".01")
                ]
                if set(p["refs"]) & set(matched or [e["entry_ref"] for e in entries]):
                    r["reasons"].append("Écriture réservée par une source Comptabilisé.")
    for ref, owners in claims.items():
        entry = by_ref[ref][0]
        if len(owners) > 1 and (
            not all(p["partial"] for r, p in owners)
            or abs(sum((money(p["amount"]) for r, p in owners), Decimal(0)))
            > abs(money(entry["amount"]))
        ):
            for r, _ in owners:
                r["reasons"].append("Conflit de réservation entre décisions candidates.")
    for r in results:
        if r["category"] not in ("restore", "link"):
            continue
        for p in r["parts"]:
            c = controls.get(p["control"], {})
            # A Comptabilisé link replaces its own source projection; its complete
            # capacity is checked by confirm_inventory_link during application.
            if invs[r["key"]]["data"].get("bap_status") == "Comptabilisé":
                continue
            a, e, s = (
                money(c.get(k)) for k in ("accounted_total", "confirmed_sent_total", "sage_total")
            )
            if (
                c.get("state") in ("INDETERMINE", "EXCLU")
                or None in (a, e, s)
                or abs(a + e + totals[p["control"]]) > abs(s) + money(tm["tolerance"])
            ):
                r["reasons"].append("Capacité de pièce insuffisante ou contrôle ambigu.")
        if r["reasons"]:
            r["category"] = "manual"
    for r in results:
        r["reasons"] = sorted(set(r["reasons"]))
        r["exceptions"] = sorted(set(r["exceptions"]))
    return dict(
        version=1,
        implementation_digest=implementation_digest(),
        source_digest=source_digest(source),
        target_digest=fingerprint(target),
        user_map_digest=fingerprint(user_map),
        campaign=target["campaign"]["id"],
        rows=results,
    )


@history_batch
def apply_plan(campaign, source, target, plan):
    """Caller holds the publication and campaign locks and owns the transaction."""
    from .accounting import refresh_project
    from .business import (
        collective_review_changes,
        confirm_inventory_link,
        correct_inventory,
    )
    from .campaigns import save_decision_snapshot
    from .control_index import rebuild_campaign
    from .history import historical_batch
    from .multiple_review import context_for
    from .review import decide, signature

    source_rows = {r["key"]: r for r in source["rows"]}
    users = get_user_model().objects.in_bulk(
        {
            r.get(k)
            for r in plan["rows"]
            for k in ("actor", "correction_actor", "link_actor")
            if r.get(k)
        }
    )
    origin = Campaign.all_objects.create(
        name="Historique repris — " + source["campaign"]["name"],
        scope=source["campaign"]["scope"],
        fiscal_year=source["campaign"]["fiscal_year"],
        is_current=False,
        published=False,
        inventory_complete=False,
        metadata={
            "validation_migration_source": plan["source_digest"],
            "original_campaign": source["campaign"],
        },
    )
    run = ValidationMigrationRun.objects.create(
        target=campaign,
        origin=origin,
        source_digest=plan["source_digest"],
        plan_digest=fingerprint(plan),
        manifest=plan,
    )
    inventories = {
        i.business_key: i
        for i in CampaignInventory.objects.filter(campaign=campaign, business_key__in=source_rows)
    }
    projects, archive_records, origin_inventories = set(), {}, {}
    # Capture original events and proofs with source identities, never target FKs.
    for row in plan["rows"]:
        old = source_rows[row["key"]]
        payload = copy.deepcopy(old)
        payload["events"] = [
            e["v"]
            for e in source["events"]
            if old["line"] and e["v"]["line_id"] == old["line"]["id"]
        ]
        payload["actions"] = [
            e["v"] for e in source["actions"] if e["v"]["inventory_id"] == old["inventory"]["id"]
        ]
        payload["contributions"] = [
            c
            for c in source["contributions"]
            if old["line"] and c["v"]["line_id"] == old["line"]["id"]
        ]
        payload["allocations"] = [
            a["v"]
            for a in source["allocations"]
            if old["link"] and a["v"]["link_id"] == old["link"]["id"]
        ]
        refs = {ref for c in payload["contributions"] for ref in c["v"]["entries"]}
        ids = {a["entry_id"] for a in payload["allocations"]}
        payload["sage"] = [
            e["v"] for e in source["sage"] if e["v"]["entry_ref"] in refs or e["v"]["id"] in ids
        ]
        payload["source_users"] = source["users"]
        record = ValidationMigrationRecord.objects.create(
            run=run, business_key=row["key"], outcome=row["category"], payload=payload
        )
        archive_records[row["key"]] = record.pk
        if row["category"] == "manual":
            archived = CampaignInventory.objects.create(
                campaign=origin,
                business_key=row["key"],
                project_code=old["inventory"]["project_code"],
                fiscal_year=old["inventory"]["fiscal_year"],
                source_id=old["inventory"]["source_id"],
                data=old["inventory"]["data"],
                present=old["inventory"]["present"],
            )
            origin_inventories[row["key"]] = archived.pk
    with historical_batch(), collective_review_changes():
        # Correct sources before allocating capacities, as in ordinary carries.
        for row in plan["rows"]:
            if row["category"] not in ("restore", "link", "correction"):
                continue
            inv = inventories[row["key"]]
            cr = row["correction"]
            if cr or row["align"]:
                actor = users[row["correction_actor"] or row["actor"]]
                inv = correct_inventory(
                    inv.pk,
                    actor,
                    reason="AMOUNT",
                    amount=money(row["align"] or cr["amount"]),
                    comment=(
                        cr["comment"]
                        if cr
                        else "Alignement de reprise sur les parts SAGE affectées."
                    ),
                    expected_version=inv.business_version,
                    request_id=uuid5(
                        NAMESPACE_URL,
                        f"recovery:{run.source_digest}:{campaign.pk}:{inv.business_key}:correction",
                    ),
                )
                if cr:
                    AtlasAdjustment.objects.filter(inventory=inv).update(
                        updated_at=parse_datetime(cr["updated_at"])
                    )
            inventories[row["key"]] = inv
            projects.add(inv.project_code)
        for row in plan["rows"]:
            if row["category"] not in ("restore", "link"):
                continue
            old = source_rows[row["key"]]
            inv = CampaignInventory.objects.get(pk=inventories[row["key"]].pk)
            inv.campaign = campaign
            actor = users[row["actor"]]
            comment = (
                (old["decision"] or {}).get("comment")
                if row["category"] == "restore"
                else old["link"]["comment"]
            )
            entries = list(
                CampaignSageEntry.objects.filter(
                    pk__in=[pk for p in row["parts"] for pk in p["entry_ids"]]
                )
            )
            if row["via_inventory"]:
                amounts = {str(e.pk): str(e.amount) for e in entries}
                if row["link"]:
                    amounts = {str(p["entry_ids"][0]): p["amount"] for p in row["parts"]}
                # Ordinary services require a justification. Preserve a genuinely
                # empty original comment separately in the archive and live link.
                inv = confirm_inventory_link(
                    inv.pk,
                    users[row.get("link_actor") or row["actor"]],
                    entry_ids=list(amounts),
                    amounts=amounts,
                    comment=comment or "Reprise contrôlée du lien historique.",
                    expected_version=inv.business_version,
                    request_id=uuid5(
                        NAMESPACE_URL,
                        f"recovery:{run.source_digest}:{campaign.pk}:{inv.business_key}:link",
                    ),
                )
                ManualReconciliation.objects.filter(inventory=inv).update(
                    comment=old["link"]["comment"] if row["link"] else comment or "",
                    updated_at=parse_datetime(
                        old["link"]["updated_at"]
                        if old["link"]
                        else old["decision"]["validated_at"]
                    ),
                )
            else:
                line = LineReview.objects.select_related(
                    "transaction__project", "group", "campaign"
                ).get(campaign=campaign, transaction__business_key=inv.business_key)
                values = copy.deepcopy(old["decision"]["values"])
                values["amount"] = {"mode": "SET", "value": row["amount"]}
                # Selecting current server-side proofs keeps descriptive SAGE data
                # from the target, including Nature de dépenses.
                line = decide(
                    line.pk,
                    actor,
                    state="VALIDATED",
                    values=values,
                    comment=comment or "Reprise contrôlée de la validation historique.",
                    expected_version=line.version,
                    expected_group_version=line.group.version,
                    expected_source=signature(line),
                    acknowledge=True,
                    manual_refs=[e.entry_ref for e in entries],
                    manual_confirm=True,
                    multiple_confirm=True,
                )
            line = (
                LineReview.objects.filter(
                    campaign=campaign, transaction__business_key=inv.business_key
                )
                .select_related("transaction__project", "group", "inventory_link")
                .first()
            )
            if line:
                line.campaign = campaign
                dec = old["decision"] or {}
                line.updated_by = actor
                line.validated_at = parse_datetime(
                    dec.get("validated_at") or old["link"]["updated_at"]
                    if old["link"]
                    else dec.get("validated_at") or ""
                )
                line.validation_origin = origin
                line.comment = comment or ""
                if row["category"] == "restore":
                    line.values = copy.deepcopy(old["decision"]["values"])
                    line.values["amount"] = {"mode": "SET", "value": row["amount"]}
                line.multiple_context = context_for(line)
                line.source_signature = signature(line)
                line.save()
                save_decision_snapshot(line)
    # collective_review_changes already recalculates all affected controls and
    # prepared accounting projects, after the final snapshots have been saved.
    for row in plan["rows"]:
        inv = inventories.get(row["key"])
        if not inv or row["category"] in ("protected", "obsolete", "archive"):
            continue
        old = source_rows[row["key"]]
        payload = {
            "migration_run": run.pk,
            "source_digest": run.source_digest,
            "source_record": row["key"],
            "archive_record": archive_records[row["key"]],
            "origin_campaign": origin.pk,
            "origin_inventory": origin_inventories.get(row["key"]),
            "original_decision": old["decision"],
            "source": old["inventory"]["data"],
            "decision": old["decision"] or {},
            "adjustment": old["adjustment"],
            "link": old["link"],
            "reasons": row["reasons"],
            "exceptions": row["exceptions"],
            "automatic": True,
        }
        CampaignAction.objects.create(
            inventory=inv,
            actor=None,
            request_id=uuid5(
                NAMESPACE_URL,
                f"recovery:{run.source_digest}:{campaign.pk}:{inv.business_key}:audit",
            ),
            request_hash=fingerprint(payload),
            kind="CARRY_PENDING" if row["category"] == "manual" else "CARRY",
            after=payload,
        )
    rebuild_campaign(campaign)
    from .accounting_models import AccountingProject

    prepared = set(
        AccountingProject.objects.filter(campaign=campaign, project_code__in=projects).values_list(
            "project_code", flat=True
        )
    )
    for project in sorted(projects - prepared):
        refresh_project(campaign, project)
    return run


def execute(selector, campaign_id, user_map, *, apply=False, manifest_path):
    if connection.vendor != "postgresql":
        raise MigrationError("Cette commande exige PostgreSQL.")
    manifest_path = Path(manifest_path)
    source = read_source(selector)
    with transaction.atomic():
        if not apply:
            with connection.cursor() as cur:
                cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        else:
            from imports_app.resumable import publication_lock

            with publication_lock(business_write=True):
                pass
        qs = Campaign.all_objects.select_for_update() if apply else Campaign.all_objects
        campaign = qs.get(pk=campaign_id)
        if not campaign.is_current or not campaign.published or campaign.inventory_state != "FULL":
            raise MigrationError("La cible doit être une campagne courante, publiée et complète.")
        if apply:
            from projects.models import Project, ProjectPortfolio

            names = [spec["target"] for spec in user_map.get("users", {}).values()]
            ids = list(
                get_user_model()
                .objects.select_for_update()
                .filter(username__in=names)
                .order_by("pk")
                .values_list("pk", flat=True)
            )
            list(
                ProjectPortfolio.objects.select_for_update()
                .filter(user_id__in=ids)
                .order_by("pk")
                .values_list("pk", flat=True)
            )
            list(
                Project.objects.select_for_update()
                .filter(code__in={r["inventory"]["project_code"] for r in source["rows"]})
                .order_by("pk")
                .values_list("pk", flat=True)
            )
        target = load_target(campaign, source, user_map)
        with connection.cursor() as cursor:
            if source.get("database_identity") == database_identity(cursor):
                raise MigrationError("La source et la cible doivent être deux bases distinctes.")
        previous = ValidationMigrationRun.objects.filter(
            target=campaign, source_digest=source_digest(source)
        ).first()
        if previous:
            if previous.manifest["user_map_digest"] != fingerprint(
                user_map
            ) or previous.result_digest != fingerprint(target):
                raise MigrationError(
                    "La cible ou la correspondance a changé depuis la reprise ; "
                    "revue du lot requise."
                )
            return dict(
                mode="already_applied",
                counts=dict(Counter(r["category"] for r in previous.manifest["rows"])),
                plan_digest=previous.plan_digest,
                rows=previous.manifest["rows"],
            )
        plan = make_plan(source, target, user_map)
        if apply:
            if not manifest_path.is_file():
                raise MigrationError("Manifeste absent : exécuter d’abord --dry-run.")
            expected = json.loads(manifest_path.read_text(encoding="utf-8"))
            if expected != plan:
                raise MigrationError(
                    "Le plan, les sources, la cible ou user-map ont changé ; refaire la simulation."
                )
            run = apply_plan(campaign, source, target, plan)
            if plan["implementation_digest"] != implementation_digest():
                raise MigrationError("Le code a évolué pendant la reprise ; lot annulé.")
            if source_digest(read_source(selector)) != source_digest(source):
                raise MigrationError("La source a évolué pendant la reprise ; lot annulé.")
            run.result_digest = fingerprint(load_target(campaign, source, user_map))
            run.save(update_fields=["result_digest"])
        else:
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            manifest_path.write_text(
                json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        return dict(
            mode="applied" if apply else "dry_run",
            plan_digest=fingerprint(plan),
            counts=dict(Counter(r["category"] for r in plan["rows"])),
            rows=plan["rows"],
        )
