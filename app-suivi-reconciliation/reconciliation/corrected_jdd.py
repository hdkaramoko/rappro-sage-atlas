"""Reconstitution 4B en lecture seule, sans dépendance HTTP ni Excel.

L'appelant garantit une photographie cohérente de campagne ET de révision du
début à la fin de l'itération (voir le compte rendu 4B). Une sortie temporaire
doit être abandonnée sur toute exception, même après émission de lignes.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from itertools import batched, islice

from reconciliation_contract.corrected_jdd import HEADERS
from reconciliation_contract import digest
from reconciliation_contract.jdd_source import CANONICAL, read_source, validate_manifest

from .accounting import accounting_state
from .accounting_models import AccountingProject
from .business import adjustment_version, contribution_is_current, retained_amount
from .decision_effects import (
    InvalidDecisionEffect, accounted_effective_amount, manual_effect, verify_manual_projection,
)
from .incomplete_accounting import current_manual_link
from .models import (
    Campaign,
    CampaignGlobalControl,
    CampaignInventory,
    CampaignReview,
    ControlContribution,
    ManualAllocation,
    MultipleControl,
    SalaryContribution,
)
from .reexamination import with_pending_flag
from .review import effective, is_current

AMOUNT_COLUMNS = {"total_project_charges": HEADERS[16], "total_sage_charges": HEADERS[17]}
ZERO = Decimal(0)


class ReconstructionBlocked(ValueError):
    """Code stable pour 4C ; contexte limité au périmètre explicitement demandé."""

    def __init__(self, code, message, *, project=None, observation=None,
                 source_id=None, retained=None, assigned=None, generated_line_id=None):
        super().__init__(message)
        self.code, self.project, self.observation = code, project, observation
        self.source_id, self.retained, self.assigned = source_id, retained, assigned
        self.generated_line_id = generated_line_id


@dataclass(frozen=True)
class ReconstructedRow:
    project_code: str
    fiscal_year: int
    source_id: str | None
    observation_id: int | None
    generated_line_id: int | None
    values: tuple
    unavailable_columns: tuple = ()
    corrected: bool = False
    zeroed: bool = False
    review_required: bool = False

    def as_source(self):
        """Adaptateur du contrat des 31 colonnes, utilisable par l'écrivain existant."""
        return dict(zip(HEADERS, self.values, strict=True))


@dataclass
class ReconstructionSummary:
    status: str = "complete"
    finished: bool = False
    atlas_rows: int = 0
    generated_rows: int = 0
    corrected_rows: int = 0
    zeroed_rows: int = 0
    review_rows: int = 0
    unavailable_columns: tuple = ()
    blocking_code: str | None = None
    comparisons: dict = field(default_factory=dict)

    @property
    def total_rows(self):
        return self.atlas_rows + self.generated_rows

    @property
    def total_comparison(self):
        """Union arithmétique des comparaisons du périmètre, sans nouveau calcul SQL."""
        available = self.finished and all(
            r["status"] == "matched" for r in self.comparisons.values()
        )
        return {
            "status": "matched" if available else "unavailable",
            "retained_atlas": sum((r["retained_atlas"] for r in self.comparisons.values()), ZERO)
            if available
            else None,
            "accounting_atlas": sum(
                (r["accounting_atlas"] for r in self.comparisons.values()), ZERO
            )
            if available
            else None,
        }


class Reconstruction:
    """Flux à usage unique ; les compteurs ne sont définitifs qu'après épuisement.

    project_codes est une liste explicite de codes déjà autorisés par l'appelant.
    Aucune sélection implicite de portefeuille ; un périmètre vide reste vide.
    Le statut complete/partial décrit la disponibilité source, pas un quitus
    comptable. Les comparaisons peuvent signaler un cadrage non calculable.
    """

    def __init__(self, campaign, project_codes, *, batch_size=250):
        if isinstance(project_codes, (str, bytes)):
            raise ValueError("Une liste explicite de projets est requise")
        codes = tuple(project_codes)
        if any(not isinstance(code, str) or not code or len(code) > 100 for code in codes):
            raise ValueError("Code projet invalide")
        if type(batch_size) is not int or not 1 <= batch_size <= 500:
            raise ValueError("Taille de lot attendue entre 1 et 500")
        self.project_codes = tuple(sorted(set(codes)))
        self.campaign = Campaign.all_objects.get(pk=campaign.pk)
        self.batch_size = batch_size
        self.summary = ReconstructionSummary()
        self._started = False
        self._check_campaign()
        try:
            availability = validate_manifest(self.campaign.metadata)
            conflicts = (
                self.campaign.metadata.get("load_quality", {})
                .get("atlas", {})
                .get("conflicting_ids", 0)
            )
            if conflicts or availability and availability["identity_conflicts"]:
                raise ReconstructionBlocked(
                    "identity_conflict", "Conflits d'Id Atlas : portée inconnue."
                )
            unavailable = (
                availability["unavailable"]
                if availability is not None
                else [column for column in HEADERS if column not in CANONICAL]
            )
        except ValueError as exc:
            if isinstance(exc, ReconstructionBlocked):
                raise
            raise ReconstructionBlocked(
                "invalid_source", "Manifeste descriptif incohérent."
            ) from exc
        self.summary.unavailable_columns = tuple(unavailable)
        self.summary.status = "partial" if unavailable else "complete"

    def _check_campaign(self):
        row = self.campaign
        if (
            not row.is_current
            or not row.published
            or not row.inventory_complete
            or row.inventory_state != "FULL"
        ):
            raise ReconstructionBlocked(
                "campaign_unavailable", "Une campagne courante, publiée et intégrale est requise."
            )

    def __iter__(self):
        if self._started:
            raise RuntimeError("Créer une nouvelle reconstitution pour une nouvelle lecture")
        self._started = True
        return self._iterate()

    def _iterate(self):
        try:
            for code in self.project_codes:
                comparable, precision, indeterminate = ZERO, defaultdict(Decimal), False
                query = (
                    with_pending_flag(
                        CampaignInventory.objects.filter(
                            campaign=self.campaign, project_code=code, present=True
                        )
                    )
                    .select_related("adjustment", "inventory_match")
                    .order_by("fiscal_year", "source_id", "pk")
                )
                stream = query.iterator(chunk_size=self.batch_size)
                while batch := list(islice(stream, self.batch_size)):
                    context = DecisionBatch(self.campaign, batch)
                    for observation in batch:
                        observation.campaign = self.campaign
                        row, amount, delta = self._atlas_row(observation, context)
                        comparable += amount if amount is not None else ZERO
                        indeterminate |= amount is None
                        for column, difference in delta.items():
                            precision[column] += difference
                        self._count(row)
                        yield row
                generated = (
                    SalaryContribution.objects.filter(
                        campaign=self.campaign, project_code=code, included=True, line__active=True
                    )
                    .exclude(state__in=("DELETED", "REPLACED", "SUSPENDED"))
                    .select_related("line", "entry")
                    .order_by("line__fiscal_year", "line_id")
                )
                for contribution in generated.iterator(chunk_size=self.batch_size):
                    row = self._generated_row(contribution)
                    comparable += contribution.amount
                    self._count(row)
                    yield row
                self._compare(code, comparable, precision, indeterminate)
            # Détecte aussi un basculement de campagne pendant une itération.
            if not Campaign.all_objects.filter(
                pk=self.campaign.pk,
                is_current=True,
                published=True,
                inventory_complete=True,
                inventory_state="FULL",
            ).exists():
                raise ReconstructionBlocked(
                    "campaign_changed", "La campagne a changé ; relancer la génération."
                )
            self.summary.finished = True
        except ReconstructionBlocked as exc:
            self.summary.status, self.summary.blocking_code = "blocked", exc.code
            raise
        except (ValueError, TypeError, ArithmeticError, KeyError) as exc:
            self.summary.status, self.summary.blocking_code = "blocked", "invalid_effective_data"
            raise ReconstructionBlocked(
                "invalid_effective_data", "Données effectives incohérentes."
            ) from exc

    def _count(self, row):
        self.summary.atlas_rows += row.observation_id is not None
        self.summary.generated_rows += row.generated_line_id is not None
        self.summary.corrected_rows += row.corrected
        self.summary.zeroed_rows += row.zeroed
        self.summary.review_rows += row.review_required
        missing = set(self.summary.unavailable_columns) | set(row.unavailable_columns)
        self.summary.unavailable_columns = tuple(h for h in HEADERS if h in missing)
        if missing:
            self.summary.status = "partial"

    def _atlas_row(self, observation, context):
        try:
            source, missing = read_source(
                observation.data, observation.jdd_source, self.campaign.metadata
            )
        except (ValueError, TypeError, ArithmeticError) as exc:
            raise ReconstructionBlocked(
                "invalid_source",
                "Complément descriptif absent ou incohérent.",
                project=observation.project_code,
                observation=observation.pk,
            ) from exc
        values = {column: source.get(column) for column in HEADERS}
        correction = getattr(observation, "adjustment", None)
        adjusted = bool(correction and correction.active)
        changed_amount = False
        if adjusted:
            column = AMOUNT_COLUMNS.get(self.campaign.metadata.get("amount_field"))
            if column is None:
                raise ReconstructionBlocked(
                    "amount_policy",
                    "Politique de montant indéterminée.",
                    project=observation.project_code,
                )
            values[column] = retained_amount(observation)
            changed_amount = True
            append_comment(values, correction.comment)
        review = context.reviews.get(observation.business_key)
        line = review.line if review else None
        pending = observation.has_unresolved_carry or bool(
            review
            and review.decision.get("version")
            and review.decision.get("state") in ("VALIDATED", "REJECTED")
            and not review.decision.get("current")
        )
        if (
            line
            and line.version
            and line.state in ("VALIDATED", "REJECTED")
            and not is_current(line)
        ):
            pending = True
        try:
            parts, decision, comment = context.effects(observation, review)
        except ReconstructionBlocked as exc:
            # Certaines erreurs de distribution ne portent que la pièce. La
            # ligne courante fournit ici l'identité autorisée pour le diagnostic.
            if exc.project is None:
                exc.project = observation.project_code
            if exc.observation is None:
                exc.observation = observation.pk
            if exc.source_id is None:
                exc.source_id = observation.source_id
            raise
        if decision is not None:
            amount = decision["amount"]
            if amount is None:
                raise ReconstructionBlocked(
                    "individual_amount",
                    "Montant individuel de la validation indisponible.",
                    project=observation.project_code,
                    observation=observation.pk,
                )
            values[HEADERS[17]] = amount  # FIELDS['amount'] = total_sage_charges
            changed_amount = True
            # Les autres statuts conservent la restitution de la décision explicite.
            if line and line.values.get("status", {}).get("mode") in ("SET", "CLEAR"):
                values[HEADERS[12]] = decision["status"]
            if parts:
                apply_references(values, parts)
            else:
                for name, column in (("date", HEADERS[13]), ("document", HEADERS[14])):
                    if line and line.values.get(name, {}).get("mode") in ("SET", "CLEAR"):
                        supplied = decision[name]
                        if amount == 0 and supplied:
                            # Une mise à zéro seule n'établit aucune nouvelle référence.
                            continue
                        values[column] = supplied
            append_comment(values, comment)
        elif parts:
            # Un lien d'inventaire peut exister sans proposition moteur.
            amount = sum((part["amount"] for part in parts), ZERO)
            values[HEADERS[17]] = amount
            changed_amount = True
            apply_references(values, parts)
            append_comment(values, comment)
        if source.get(HEADERS[12]) == "Envoyé SAGE":
            # effects() ne restitue que les affectations validées et effectives.
            # L'export restitue la décision acquise, même partielle ou avec écart.
            values[HEADERS[12]] = "Comptabilisé" if parts else "Envoyé SAGE"
        if changed_amount:
            _, gap = accounting_state(
                decimal_or_none(values[HEADERS[16]]), decimal_or_none(values[HEADERS[17]])
            )
            values[HEADERS[18]] = gap
        accounted = observation.data.get("bap_status") == "Comptabilisé"
        amount = (
            accounted_effective_amount(
                observation,
                context.manual.get(observation.inventory_match.pk, ())
                if getattr(observation, "inventory_match", None) else (),
            )
            if accounted
            else (sum((part["amount"] for part in parts), ZERO) if parts else ZERO)
        )
        # Le zéro explicite est sans affectation et ne consomme aucune écriture.
        if not accounted and decision is not None and decision["amount"] == 0:
            amount = ZERO
        control = context.controls.get(observation.control_key, {})
        if control.get("odg") and control.get("auto_validated") and amount is None:
            raise ReconstructionBlocked(
                "odg_distribution",
                "Groupe ODG équilibré sans montant individuel établi.",
                project=observation.project_code,
                observation=observation.pk,
            )
        modified_columns = (
            [AMOUNT_COLUMNS[self.campaign.metadata["amount_field"]]] if adjusted else []
        )
        if decision is not None or parts:
            modified_columns.append(HEADERS[17])
        zeroed = any(values[h] == 0 for h in modified_columns)
        if values[HEADERS[12]] == "Envoyé SAGE":
            # La source peut contenir des indices comptables sans décision effective.
            # Nettoyer après le statut final, sans effacer corrections ou historique.
            for column in (HEADERS[13], HEADERS[14], HEADERS[17], HEADERS[18]):
                values[column] = None
        delta = {}
        for field_name, column in AMOUNT_COLUMNS.items():
            canonical = decimal_or_none(observation.data.get(field_name))
            exact = decimal_or_none(values[column])
            if column not in modified_columns and exact is not None and canonical is not None:
                delta[column] = exact - canonical
        row = ReconstructedRow(
            observation.project_code,
            observation.fiscal_year,
            observation.source_id,
            observation.pk,
            None,
            tuple(values[h] for h in HEADERS),
            missing,
            any(values[h] != source.get(h) for h in HEADERS),
            zeroed,
            pending,
        )
        return row, amount, delta

    def _generated_row(self, contribution):
        line = contribution.line
        if (
            contribution.state not in ("ACTIVE", "REVIEW")
            or line.project_code != contribution.project_code
            or contribution.entry is None
            or not contribution.entry.eligible
            or contribution.entry.campaign_id != self.campaign.pk
            or contribution.entry.project_code != line.project_code
            or contribution.entry.fiscal_year != line.fiscal_year
            or contribution.entry.entry_ref != line.entry_ref
        ):
            raise ReconstructionBlocked(
                "generated_state",
                "État de ligne générée incohérent.",
                project=contribution.project_code,
                generated_line_id=line.pk,
            )
        values = dict.fromkeys(HEADERS)
        original = line.source.get("entry", {})
        values.update(
            {
                HEADERS[0]: line.project_code,
                HEADERS[1]: line.fiscal_year,
                HEADERS[7]: original.get("label"),
                HEADERS[8]: original.get("third_party"),
            }
        )
        if self.campaign.metadata.get("amount_field") not in AMOUNT_COLUMNS:
            raise ReconstructionBlocked("amount_policy", "Politique de montant indéterminée.",
                project=line.project_code, generated_line_id=line.pk)
        values[HEADERS[12]] = "Comptabilisé"
        values[HEADERS[16]] = values[HEADERS[17]] = contribution.amount
        pending = contribution.state == "REVIEW"
        entry = contribution.entry.data.get("entry", {})
        values[HEADERS[13]] = entry.get("date")
        values[HEADERS[14]] = entry.get("document")
        # REVIEW conserve sa contribution incluse ; le suivi reste review_required.
        # AE et les colonnes Atlas sans correspondance restent vides.
        return ReconstructedRow(
            line.project_code,
            line.fiscal_year,
            None,
            None,
            line.pk,
            tuple(values[h] for h in HEADERS),
            review_required=pending,
        )

    def _compare(self, code, comparable, precision, indeterminate):
        accounting = AccountingProject.objects.filter(
            campaign=self.campaign, project_code=code
        ).first()
        if accounting is None:
            self.summary.comparisons[code] = {
                "status": "unavailable",
                "reason": "Cadrage non préparé",
            }
            return
        totals = accounting.data.get("totals", {})
        outside = decimal_or_none(totals.get("outside_atlas"))
        expected = decimal_or_none(totals.get("atlas"))
        comparable -= outside or ZERO
        result = {
            "status": "unavailable"
            if indeterminate or expected is None or outside is None
            else "matched",
            "retained_atlas": None if indeterminate or outside is None else comparable,
            "accounting_atlas": expected,
            "outside_atlas": outside,
            "unattached_sage": decimal_or_none(totals.get("unattached_sage")),
            "pending_initial": decimal_or_none(totals.get("pending_initial")),
            "source_precision_differences": dict(precision),
            "issues": tuple(accounting.data.get("issues", ())),
        }
        self.summary.comparisons[code] = result
        if result["status"] == "matched" and comparable != expected:
            result["status"] = "mismatch"
            raise ReconstructionBlocked(
                "accounting_mismatch",
                "Les montants individuels divergent du cadrage.",
                project=code,
            )


def reconstruct_jdd(campaign, project_codes, *, batch_size=250):
    """Point d'entrée 4C ; aucune écriture et aucun contrôle de droits implicite."""
    return Reconstruction(campaign, project_codes, batch_size=batch_size)


def decimal_or_none(value):
    return Decimal(str(value)) if value not in (None, "") else None


def append_comment(values, comment):
    if not comment or not str(comment).strip():
        return
    current = str(values[HEADERS[20]] or "")
    for text in str(comment).strip().splitlines():
        if text not in current.splitlines():
            current += ("\n" if current else "") + text
    values[HEADERS[20]] = current


def apply_references(values, parts):
    for attribute, column in (("date", HEADERS[13]), ("document", HEADERS[14])):
        attributes = {part[attribute] or None for part in parts}
        value = next(iter(attributes)) if len(attributes) == 1 else None
        values[column] = (
            date.fromisoformat(str(value)[:10]) if attribute == "date" and value else value
        )
    if len(parts) > 1:
        descriptions = Counter()
        for part in parts:
            reference = " ; ".join(
                f"{label} {part[name]}"
                for name, label in (
                    ("journal", "journal"),
                    ("line", "ligne"),
                    ("analytic_line", "analytique"),
                )
                if part.get(name)
            )
            description = (
                f"Pièce {part['document'] or 'non renseignée'} ; "
                f"date {part['date'] or 'non renseignée'} ; part {part['amount']} €"
            )
            descriptions[description + (" ; " + reference if reference else "")] += 1
        for description, count in sorted(descriptions.items()):
            append_comment(values, description + (f" ({count} écritures)" if count > 1 else ""))


class DecisionBatch:
    """Chargements bornés communs aux lignes ; aucune requête dans effects()."""

    def __init__(self, campaign, observations):
        self.campaign = campaign
        self.reviews = {
            review.line.transaction.business_key: review
            for review in CampaignReview.objects.filter(
                campaign=campaign,
                line__transaction__business_key__in=[o.business_key for o in observations],
            )
            .select_related("line__transaction__project", "line__inventory_link")
            .prefetch_related("line__group")
        }
        for review in self.reviews.values():
            review.line.campaign = campaign
        line_ids = [r.line_id for r in self.reviews.values()]
        self.contributions = defaultdict(list)
        contributions = list(
            ControlContribution.objects.filter(control__campaign=campaign, line_id__in=line_ids)
        )
        # Le témoin individuel MultipleControl et le cadrage global sont deux
        # modèles distincts partageant leur clé métier, jamais leurs PK.
        witnesses = {}
        for id_batch in batched(sorted({c.control_id for c in contributions}), 500):
            witnesses.update(
                {
                    row.pk: row
                    for row in MultipleControl.objects.filter(
                        campaign=campaign, pk__in=id_batch
                    ).only("key", "campaign_id")
                }
            )
        for contribution in contributions:
            contribution.control = witnesses[contribution.control_id]
            self.contributions[contribution.line_id].append(contribution)
        self.manual = defaultdict(list)
        manual = list(
            ManualAllocation.objects.filter(
                link__inventory_id__in=[o.pk for o in observations], active=True
            ).select_related("entry")
        )
        for allocation in manual:
            self.manual[allocation.link_id].append(allocation)
        keys = (
            {o.control_key for o in observations}
            | {c.control.key for c in contributions}
            | {a.entry.control_key for a in manual}
        )
        control_objects = {}
        for key_batch in batched(sorted(keys), 500):
            control_objects.update(
                {
                    control.key: control
                    for control in CampaignGlobalControl.objects.filter(
                        campaign=campaign,
                        key__in=key_batch,
                        project_code__in={o.project_code for o in observations},
                    )
                }
            )
        self.controls = {
            key: control.current_data or control.data for key, control in control_objects.items()
        }
        # La lecture fraîche des seuls groupes manuels prouve le cadrage sans
        # rafraîchissement persistant. Aucun coût supplémentaire sans lien actif.
        active_links = {o.inventory_match.pk for o in observations
                        if getattr(o, "inventory_match", None) and o.inventory_match.active}
        selected = [a for a in manual if a.link_id in active_links]
        self.manual_controls, self.manual_capacities = {}, None
        if selected:
            from .global_control import campaign_controls
            from .partial_allocation import EntryCapacityBatch

            entries = {a.entry_id: a.entry for a in selected}
            self.manual_capacities = EntryCapacityBatch(campaign, entries.values())
            self.manual_controls = {data["key"]: data for data in campaign_controls(
                campaign, keys=sorted({e.control_key for e in entries.values()}),
            )}
        self.confirmed = defaultdict(list)
        for key, data in self.controls.items():
            for allocation in data.get("confirmed_allocations", []):
                self.confirmed[str(allocation["line_key"])].append((key, allocation))
        refs = {ref for c in contributions for ref in c.entries}
        self.entries = defaultdict(list)
        for ref_batch in batched(sorted(refs), 500):
            for entry in campaign.sage_inventory.filter(
                entry_ref__in=ref_batch, project_code__in={o.project_code for o in observations}
            ):
                self.entries[entry.entry_ref].append(entry)

    def effects(self, observation, review):
        correction = getattr(observation, "adjustment", None)
        if correction and correction.active and correction.reason == "DUPLICATE":
            return [], None, ""
        link = getattr(observation, "inventory_match", None)
        if link and link.active:
            assigned = sum((a.amount for a in self.manual[link.pk]), ZERO)
            try:
                effect = manual_effect(observation, self.manual[link.pk])
                verify_manual_projection(observation, effect, self.manual_controls, self.manual_capacities)
                for key in {a.entry.control_key for a in effect.allocations}:
                    if digest(self.controls.get(key, {})) != digest(self.manual_controls[key]):
                        raise InvalidDecisionEffect("inactive_assignment", "Projection de cadrage périmée ; rafraîchissement métier requis.")
                decision = None
                if review:
                    line, frozen = review.line, review.decision
                    portable = frozen.get("inventory_link") or {}
                    expected = {a.entry.entry_ref: a.amount for a in effect.allocations}
                    recorded = {a["ref"]: decimal_or_none(a["amount"]) for a in portable.get("allocations", [])}
                    if (line.inventory_link_id != link.pk or line.campaign_id != self.campaign.pk
                            or line.state != "VALIDATED" or not is_current(line)
                            or frozen.get("state") != "VALIDATED" or not frozen.get("current")
                            or frozen.get("version") != line.version or frozen.get("values") != line.values
                            or frozen.get("source_signature") != line.source_signature
                            or line.adjustment_version != adjustment_version(observation)
                            or frozen.get("adjustment_version", 0) != line.adjustment_version
                            or portable.get("id") != link.pk or portable.get("version") != link.version
                            or decimal_or_none(portable.get("amount")) != link.amount
                            or len(portable.get("allocations", [])) != len(effect.allocations)
                            or set(portable.get("entries", [])) != set(expected)
                            or not portable.get("active") or recorded != expected
                            or effective(line)["amount"] not in (effect.reference, effect.sage_amount)):
                        raise InvalidDecisionEffect("inactive_assignment", "Miroir manuel sans preuve courante compatible.")
                    # Ce lien explicite identifie le miroir INVENTORY_MANUAL ou
                    # sa reprise portable, pas une correction utilisateur libre.
                    decision = {**effective(line), "amount": effect.sage_amount}
                parts = [self._part(a.entry, a.amount, observation) for a in effect.allocations]
                return parts, decision, link.comment
            except InvalidDecisionEffect as exc:
                raise ReconstructionBlocked(
                    exc.code, str(exc), project=observation.project_code,
                    observation=observation.pk, source_id=observation.source_id,
                    retained=link.amount, assigned=assigned,
                ) from exc
        if not review:
            return [], None, ""
        line, frozen = review.line, review.decision
        valid = (
            line.campaign_id == self.campaign.pk
            and line.state == "VALIDATED"
            and is_current(line)
            and frozen.get("state") == "VALIDATED"
            and frozen.get("current")
            and line.adjustment_version == adjustment_version(observation)
        )
        if not valid:
            return [], None, ""
        decision, parts = effective(line), []
        for contribution in self.contributions[line.pk]:
            contribution.line = line
            if not contribution_is_current(contribution, observation):
                continue
            established = [
                a
                for key, a in self.confirmed.get(str(line.pk), [])
                if key == contribution.control.key
            ]
            if len(established) != 1:
                continue
            allocation = established[0]
            entries = []
            for ref in allocation["refs"]:
                matches = self.entries[ref]
                if len(matches) != 1:
                    raise ReconstructionBlocked(
                        "ambiguous_entry",
                        "Référence Sage absente ou ambiguë.",
                        project=observation.project_code,
                    )
                entries.append(matches[0])
            amount = decimal_or_none(allocation["amount"])
            if len(entries) == 1:
                amounts = [amount]
            else:
                amounts = [decimal_or_none(e.data["entry"].get("amount")) for e in entries]
                if any(v is None for v in amounts) or sum(amounts, ZERO) != amount:
                    raise ReconstructionBlocked(
                        "individual_distribution",
                        "Parts des pièces multiples indisponibles.",
                        project=observation.project_code,
                    )
            parts.extend(
                self._part(e, a, observation) for e, a in zip(entries, amounts, strict=True)
            )
        assigned = sum((p["amount"] for p in parts), ZERO)
        if assigned != decision["amount"]:
            raise ReconstructionBlocked(
                "individual_distribution",
                "Validation sans montant individuellement attribuable au cadrage.",
                project=observation.project_code,
                observation=observation.pk,
                source_id=observation.source_id, retained=decision["amount"], assigned=assigned,
            )
        return parts, decision, line.comment

    def _part(self, entry, amount, observation):
        if (
            entry.campaign_id != self.campaign.pk
            or entry.project_code != observation.project_code
            or entry.fiscal_year != observation.fiscal_year
            or not entry.eligible
        ):
            raise ReconstructionBlocked(
                "entry_scope",
                "Écriture hors du périmètre de la ligne.",
                project=observation.project_code,
            )
        source = entry.data["entry"]
        return {
            "document": source.get("document"),
            "date": source.get("date"),
            "amount": amount,
            "journal": source.get("journal"),
            "line": source.get("line"),
            "analytic_line": source.get("analytic_line"),
        }
