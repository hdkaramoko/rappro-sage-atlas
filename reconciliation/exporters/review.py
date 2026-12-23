"""Contrat JSONL versionné pour la validation métier dans l'application Django."""

import hashlib
import json
import os
import logging
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from reconciliation.performance import Phase
from tempfile import NamedTemporaryFile

from reconciliation.exporters.excel import canonical_atlas
from reconciliation.matching.trace import json_value
from reconciliation_contract.ods_party import POLICY as ODS_PARTY_POLICY, party_context


INVENTORY_COLUMNS = ("Code projet", "Année", "Id", "Statut BAP", "Total charges projet (€)",
                     "Total charges SAGE (€)", "N° pièce SAGE", "Date comptable")


@party_context(new=True)
def export_review_bundle(atlas, sage, result, output_path, *, campaign_name=None,
                        scope="atlas-complet", source_paths=None, year=None,
                        controls=None, amount_field="total_sage_charges", tolerance="0.01",
                        include_sage_inventory=False, excluded_prefixes=None, project_departments=None,
                        department_summary=None, pole_configuration=None, bap_history=None, bap_history_summary=None,
                        matrix_projects=None):
    """Publie atomiquement un JSONL v2/v3 à partir des DataFrames et du résultat.

    Les nouveaux v3 déclarent ods_party_policy ; seuls les tiers absents des
    clés ODS/ODG sont assimilés, jamais les champs des sources ou preuves.

    `controls` est un itérateur v3 ; `include_sage_inventory` déclare la
    capacité sage_inventory_v1 et exige v3. Cet inventaire déclare aussi
    odg_initial_groups_v1 et porte les plans ODG requis par l'importeur.
    Les sorties historiques sans ces capacités ne sont plus importables.
    `excluded_prefixes` est une liste
    stricte, vide par défaut/configuration. L'inventaire Sage complet est
    parcouru en flux avant les propositions. Une empreinte SHA256 certifie
    tous les enregistrements avant le marqueur final. Retourne le Path publié ;
    ValueError/OSError annulent le temporaire sans remplacer la sortie précédente.
    Les charges sont en EUR, `tolerance` est une chaîne décimale en euros.
    Le marqueur validation_policy active les seules nouvelles campagnes v3.
    Les autorisations Exact multilignes sont publiées après preuve bijective ;
    un groupe ambigu conserve sa proposition mais aucune autorisation AUTO.
    En v3, Libellé SAGE Atlas est transmis séparément dans l'inventaire et les
    propositions, avec une politique ODS explicite ; le matching reste sur ATLAS.
    Les AUTO structurées (fuzzy, sans libellé, BAP, individuel) exigent v3 et une unicité sur les inventaires entiers,
    indépendamment des candidats retenus par la similarité du libellé.
    Libellé proche écarte une comptabilisée seulement sur identité Sage distincte prouvée.
    Les références BAP enrichissent uniquement les index privés ; les preuves
    signées restent inchangées et leurs charges sont déjà exprimées en EUR.
    Les montants d'autorisation sont sommés en Decimal depuis les sources,
    afin de ne pas transporter les résidus des agrégats flottants du matching.
    Le volet A déclare les seuils résiduels et conserve leurs bases monétaires
    exactes à côté des projections arrondies, sans changer les contrôles.
    project_departments est une table optionnelle projet/source/consolidé,
    validée et stockée une fois dans l'en-tête v3, sans toucher les preuves.
    department_summary porte le bilan organisationnel facultatif.
    pole_configuration fige la liste suivie ; les champs pole/pole_source sont
    alors requis dans la même table, sans enrichissement des preuves métier.
    bap_history ajoute des contextes dédupliqués après l'inventaire Atlas en v3 ;
    le compteur final et l'empreinte couvrent ces enregistrements facultatifs.
    """
    preparation = Phase("Préparation des index et projections JSONL")
    from reconciliation_contract.sage_inventory import CAPABILITY, exclusion_policy
    from reconciliation_contract.odg_plan import CAPABILITY as ODG_CAPABILITY
    from reconciliation_contract.odg import POLICY as ODG_POLICY
    from reconciliation_contract import ODS_LABEL_POLICY
    from reconciliation import config
    if include_sage_inventory and controls is None:
        raise ValueError("L'inventaire Sage exige les contrôles v3")
    policy = exclusion_policy(config.SAGE_EXCLUDED_PREFIXES if excluded_prefixes is None else excluded_prefixes)
    from reconciliation.auto_validation import validate_config, proposal_metadata
    options = validate_config()
    from reconciliation_contract.bap_history import POLICY as BAP_HISTORY_POLICY, validate_record as validate_bap_history
    if bap_history is not None and controls is None:
        raise ValueError("L'historique BAP exige une campagne v3")
    from reconciliation_contract.departments import POLICY as DEPARTMENT_POLICY, validate_departments
    from reconciliation_contract.departments import POLE_POLICY
    pole_configuration = pole_configuration if pole_configuration is not None else (department_summary or {}).get("pole_configuration")
    department_header = {} if project_departments is None else {
        "department_policy": DEPARTMENT_POLICY, "project_departments": project_departments,
        "department_summary": {key: value for key, value in (department_summary or {}).items() if key != "pole_configuration"},
        **({"pole_policy": POLE_POLICY, "pole_configuration": pole_configuration} if pole_configuration is not None else {})}
    validate_departments({"schema_version": 3 if controls is not None else 2, **department_header})
    from reconciliation_contract.matrix import POLICY as MATRIX_POLICY, validate_matrix
    matrix_header = {} if matrix_projects is None else {"matrix_policy": MATRIX_POLICY, "matrix_projects": matrix_projects}
    validate_matrix({"schema_version": 3 if controls is not None else 2, **matrix_header})
    from reconciliation.piece_coherence import build_piece_checks
    from reconciliation_contract.piece_coherence import identifier
    with Phase("Diagnostics de cohérence des pièces", level=2):
        piece_checks = build_piece_checks(atlas, sage)
    from reconciliation import config
    piece_active = config.PIECE_COHERENCE["enabled"] and config.PIECE_COHERENCE["mode"] == "ACTIVE"
    if piece_active and controls is None:
        raise ValueError("L'activation collective exige un export v3 avec contrôles SAGE")
    target = Path(output_path).resolve()
    if target.suffix != ".jsonl":
        raise ValueError("Le fichier de validation doit porter l'extension .jsonl")
    target.parent.mkdir(parents=True, exist_ok=True)
    from reconciliation_contract.atlas_context import ATLAS_CONTEXT, context_number
    canonical = canonical_atlas(atlas)
    from reconciliation_contract.jdd_source import (
        FIELD as JDD_FIELD, RAW_COLUMN, manifest, complement, inventory_projection, validate_complement,
    )
    jdd_manifest = None
    jdd_phase = Phase("Préparation des compléments JDD", total=len(atlas), level=2)
    if controls is not None and RAW_COLUMN in atlas:
        from reconciliation_contract.corrected_jdd import HEADERS
        available = set(HEADERS)
        previous_columns = None
        for number, raw in enumerate(atlas[RAW_COLUMN], 1):
            columns = set(json.loads(raw))
            if previous_columns is not None and columns != previous_columns:
                raise ValueError("Schémas JDD différents entre feuilles : disponibilité non univoque")
            previous_columns = columns
            available.intersection_update(columns)
            jdd_phase.tick(number)
        jdd_manifest = manifest(available, conflicting_ids=max(
            atlas.attrs.get("jdd_identity_conflicts", 0),
            atlas.attrs.get("load_summary", {}).get("conflicting_ids", 0)))
    jdd_phase.finish(len(atlas) if jdd_manifest is not None else 0)
    for column in ATLAS_CONTEXT:
        canonical[column] = [context_number(json_value(value)) for value in atlas[column]] if column in atlas else None
    if controls is not None:
        from reconciliation_contract import EXTRA_INVENTORY
        canonical["Libellé SAGE"] = atlas["Libellé SAGE"].reset_index(drop=True) if "Libellé SAGE" in atlas else None
        for column in EXTRA_INVENTORY:
            if column not in canonical:
                canonical[column] = atlas[column] if column in atlas else None
        for column, origin in (("Total charges SAGE (€)", "_total_sage_decimal"),
                               ("Total charges projet (€)", "_total_project_decimal")):
            if origin in atlas:
                canonical[column] = atlas[origin]
    candidates = {g["group_id"]: g for g in result.attrs["sage_candidates"]}
    from reconciliation_contract.fuzzy_safety import STRUCTURED_RULES, DISTINCT_ACCOUNTED_RULES, FuzzySafety
    from reconciliation.multiples import inventory_rows
    from reconciliation_contract import entry_from_sage, money
    from reconciliation_contract.matching_policy import MATCHING_TOLERANCES, RESIDUAL_RULES, rule_tolerance
    safety_phase = Phase("Index des autorisations structurées", level=2)
    structured = result["match_rule"].isin(STRUCTURED_RULES).any()
    if structured:
        safety_atlas = Phase("Sources Atlas des autorisations", total=len(atlas), level=3)
        fuzzy_atlas = list(safety_atlas.observe(inventory_rows(atlas)))
        safety_atlas.finish(len(fuzzy_atlas))
    else:
        fuzzy_atlas = []
    for row, bap in zip(fuzzy_atlas, canonical["N° BAP (SAGE)"] if fuzzy_atlas else []):
        row["sage_bap_number"] = json_value(bap)
    precise_atlas = [{**row, "total_project_charges": json_value(amount)} for row, amount in
        zip(fuzzy_atlas, canonical["Total charges projet (€)"] if fuzzy_atlas else [])]
    fuzzy_rows = (json_value(dict(zip(sage.columns, values))) for values in sage.itertuples(index=False, name=None))
    if fuzzy_atlas:
        safety_sage = Phase("Sources SAGE des autorisations", total=len(sage), level=3)
        fuzzy_safety = FuzzySafety(fuzzy_atlas, safety_sage.observe(
            {**entry_from_sage(raw), "matching_reference": raw.get("Référence")} for raw in fuzzy_rows),
            precise_atlas=precise_atlas)
        safety_sage.finish(len(sage))
    else:
        fuzzy_safety = None
    safety_phase.finish()
    preparation.finish()
    handle = NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent, delete=False)
    temporary = Path(handle.name)
    count = 0
    stream_hash = hashlib.sha256()
    try:
        with handle:
            def emit(payload):
                """Écrit le dictionnaire JSON et signe les octets UTF-8 hors marqueur final."""
                line = json.dumps(json_value(payload), ensure_ascii=False, allow_nan=False) + "\n"
                handle.write(line)
                if "complete" not in payload:
                    stream_hash.update(line.encode("utf-8"))

            now = datetime.now(timezone.utc).isoformat()
            version = 3 if controls is not None else 2
            emit({"type": "campaign", "schema_version": version,
                  **({JDD_FIELD: jdd_manifest} if jdd_manifest is not None else {}),
                  **department_header,
                  **matrix_header,
                  **({"bap_history_policy": BAP_HISTORY_POLICY, "bap_history_summary": bap_history_summary or {}}
                     if bap_history is not None else {}),
                  **({"validation_policy": "confirmed-exact-v2", "ods_label_policy": ODS_LABEL_POLICY,
                      "matching_tolerances": MATCHING_TOLERANCES, "ods_party_policy": ODS_PARTY_POLICY} if version == 3 else {}),
                  **({"capabilities": [CAPABILITY, ODG_CAPABILITY], "sage_exclusions": policy,
                      "odg_plan_version": 1, "odg_matching_policy": ODG_POLICY} if include_sage_inventory else {}),
                  "piece_coherence_mode": "ACTIVE" if piece_active else "DIAGNOSTIC",
                  "controls_available": controls is not None,
                  "amount_field": amount_field, "tolerance": tolerance,
                  "sage_amount_currency": "EUR",
                  "load_quality": {"atlas": atlas.attrs.get("load_summary", {}), "sage": sage.attrs.get("load_summary", {})},
                  "name": campaign_name or f"Rapprochement {year or 'toutes années'} — {now[:10]}",
                  "year": year,
                  "scope": scope, "generated_at": now,
                  "sources": {name: Path(path).name for name, path in (source_paths or {}).items()}})
            atlas_phase = Phase("Écriture inventaire Atlas", total=len(canonical))
            if version == 3:
                from reconciliation.multiples import INVENTORY, inventory_rows
                context_rows = canonical[list(ATLAS_CONTEXT)].itertuples(index=False, name=None)
                for position, (row, values, bap) in enumerate(zip(inventory_rows(atlas), context_rows, canonical["N° BAP (SAGE)"], strict=True)):
                    context = dict(zip(ATLAS_CONTEXT, values))
                    raw = {**{column: row[field] for column, field in INVENTORY.items()},
                           "N° BAP (SAGE)": json_value(bap), **context}
                    extra = {}
                    if jdd_manifest is not None:
                        extra[JDD_FIELD] = complement(json.loads(atlas[RAW_COLUMN].iloc[position]),
                                                      inventory_projection(raw), jdd_manifest)
                        validate_complement(extra[JDD_FIELD], inventory_projection(raw), jdd_manifest)
                    emit({"type": "inventory", "atlas": raw, **extra})
                    atlas_phase.tick(position + 1)
            else:
                columns = (*INVENTORY_COLUMNS, *ATLAS_CONTEXT)
                for position, values in enumerate(canonical[list(columns)].itertuples(index=False, name=None), 1):
                    emit({"type": "inventory", "atlas": dict(zip(columns, values))})
                    atlas_phase.tick(position)
            atlas_phase.finish(len(canonical))
            bap_count = 0
            if bap_history is not None:
                history_phase = Phase("Écriture historiques BAP", unit="historiques")
                seen_baps = set()
                for history in bap_history:
                    validate_bap_history(history)
                    key = (history["project_code"], history["bap_sage_number"])
                    if key in seen_baps:
                        raise ValueError("Historique BAP répété")
                    seen_baps.add(key)
                    emit({"type": "bap_history", "data": history})
                    bap_count += 1
                    history_phase.tick(bap_count)
                history_phase.finish(bap_count)
            sage_count = 0
            if include_sage_inventory:
                sage_phase = Phase("Écriture inventaire SAGE", total=len(sage))
                from reconciliation.sage_inventory import inventory_records
                for data in inventory_records(sage, policy):
                    emit({"type": "sage_inventory", "data": data})
                    sage_count += 1
                    sage_phase.tick(sage_count)
                sage_phase.finish(sage_count)
            odg_count = 0
            if include_sage_inventory:
                odg_phase = Phase("Plans ODG et préparation sur disque", unit="plans")
                from reconciliation.odg_export import iter_plans
                for plan in iter_plans(inventory_rows(atlas), inventory_records(sage, policy),
                                       enabled=amount_field == "total_sage_charges"):
                    emit({"type": "odg_plan", "data": plan})
                    odg_count += 1
                odg_phase.finish(odg_count)
            proposal_phase = Phase("Écriture propositions et preuves", total=len(result), unit="propositions")
            for values in result.itertuples(index=False, name=None):
                record = dict(zip(result.columns, values))
                rows = canonical.iloc[list(record["atlas_source_positions"])].to_dict("records")
                from reconciliation_contract.projection_lengths import validate_projection_text
                for row in rows:
                    validate_projection_text(row, number=count + 1, context="Proposition")
                for row in rows:
                    value = row.get("Date comptable")
                    if hasattr(value, "date") and str(value) != "NaT":
                        row["Date comptable"] = value.date().isoformat()
                project = str(rows[0]["Code projet"]).strip().upper()
                identity = [project, sorted(str(row["Id"]) for row in rows)]
                if year is not None:
                    identity.insert(1, year)
                key = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
                evidence = []
                for candidate in record["candidate_ids"]:
                    group = candidates[candidate]
                    evidence.append({"id": candidate, "rows": sage.iloc[list(group["source_positions"])].to_dict("records")})
                for candidate in evidence:
                    for row in candidate["rows"]:
                        if "_charges_decimal" in row:
                            row["Charges (Dépenses)"] = row.pop("_charges_decimal")
                        row.pop("_sage_source_fingerprint", None)
                if version == 3:
                    from reconciliation_contract import entry_from_sage
                    for candidate in evidence:
                        for row in candidate['rows']:
                            row['entry_ref'] = entry_from_sage(json_value(row))['ref']
                payload = {"type": "proposal", "schema_version": version, "key": key, "project": project,
                           "rule": record["match_rule"], "match_status": record["match_status"],
                           "sage_total": record["sage_amount"], "evidence": evidence, "atlas": rows}
                if version == 3:
                    payload["matching_source_amounts"] = {str(row["Id"]): str(money(row.get("Total charges projet (€)")))
                        if money(row.get("Total charges projet (€)")) is not None else None for row in rows}
                authorization = record.copy()
                if record["match_rule"] != "MATCH_CONFIRMED_ATLAS":
                    atlas_amounts = [money(row.get("Total charges projet (€)")) for row in rows]
                    sage_amounts = [money(row.get("Charges (Dépenses)")) for candidate in evidence for row in candidate["rows"]]
                    authorization["atlas_amount"] = sum(atlas_amounts, money(0)) if atlas_amounts and all(v is not None for v in atlas_amounts) else None
                    authorization["sage_amount"] = sum(sage_amounts, money(0)) if sage_amounts and all(v is not None for v in sage_amounts) else None
                metadata = proposal_metadata(authorization, options)
                if metadata and record["match_rule"] in STRUCTURED_RULES:
                    try:
                        proofs = [r for candidate in evidence for r in candidate["rows"]]
                        if version != 3 or not include_sage_inventory or len(rows) != 1 or len(proofs) != 1:
                            raise ValueError("Une preuve individuelle v3 est requise pour cette AUTO structurée")
                        check = (fuzzy_safety.verify_bap_balance if record["match_rule"] == "MATCH_BAP" else
                                 fuzzy_safety.verify_individual if record["match_rule"] == "MATCH_INDIVIDUAL" else fuzzy_safety.verify)
                        residual = record["match_rule"] in RESIDUAL_RULES
                        check((precise_atlas if residual else fuzzy_atlas)[record["atlas_source_positions"][0]],
                              {**entry_from_sage(json_value(proofs[0])), "matching_reference": proofs[0].get("Référence")},
                              tolerance=rule_tolerance(record["match_rule"], MATCHING_TOLERANCES), precise=residual,
                              **({"distinct_accounted": True} if record["match_rule"] in DISTINCT_ACCOUNTED_RULES else {}))
                    except ValueError:
                        metadata = None
                if metadata and record["match_rule"] == "MATCH_EXACT" and len(rows) > 1:
                    from reconciliation_contract.exact_assignment import exact_bijection
                    try:
                        if version != 3:
                            raise ValueError("Les groupes Exact automatiques exigent v3")
                        exact_bijection(json_value(rows), json_value([r for candidate in evidence for r in candidate.get("rows", [])]))
                    except ValueError:
                        metadata = None
                if metadata:
                    payload["auto_validation"] = metadata
                if len(rows) == 1:
                    diagnostic = piece_checks.get((project, identifier(rows[0].get("N° pièce SAGE"))))
                    if diagnostic:
                        payload["piece_coherence"] = diagnostic
                if (piece_active and record["match_rule"] == "MATCH_CONFIRMED_ATLAS"
                        and payload.get("piece_coherence", {}).get("status") != "PIECE_RECONCILED"):
                    payload.pop("auto_validation", None)
                emit(payload)
                count += 1
                proposal_phase.tick(count)
            proposal_phase.finish(count)
            control_count = 0
            statuses = Counter()
            if controls is not None:
                # L'itérateur est consommé ici : préparation et émissions sont
                # incluses, pas seulement la création du générateur dans main.
                control_phase = Phase("Construction et émission des contrôles multiples", unit="contrôles")
                for control in controls:
                    emit({"type": "control", "data": control})
                    control_count += 1
                    statuses[control['status']] += 1
                    control_phase.tick(control_count)
                control_phase.finish(control_count)
            publication = Phase("Finalisation et publication JSONL")
            emit({"complete": count, "inventory_count": len(canonical),
                  **({"bap_history_count": bap_count} if bap_history is not None else {}),
                  **({"sage_inventory_count": sage_count, "odg_plan_count": odg_count,
                      "stream_sha256": stream_hash.hexdigest()} if include_sage_inventory else {}),
                  **({"control_count": control_count, "control_statuses": dict(statuses)} if version == 3 else {})})
            if version == 3:
                logging.info('Contrôles multiples : %s', dict(statuses))
        os.replace(temporary, target)
        publication.finish()
    finally:
        if temporary.exists():
            temporary.unlink()
    return target
