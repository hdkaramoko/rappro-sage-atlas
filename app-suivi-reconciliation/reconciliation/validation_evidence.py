"""Résolution serveur de preuves importées, sans dérogation comptable implicite."""

from decimal import Decimal
from django.core.exceptions import ValidationError
from reconciliation_contract import STANDARD, compare, digest, money
from reconciliation_contract.piece_coherence import identifier


def uses_confirmed_inventory(line):
    """Le choix humain utilise l'inventaire sans modifier les preuves moteur."""
    from reconciliation_contract.sage_inventory import CAPABILITY
    return bool(line.campaign_id and line.group.rule == "MATCH_CONFIRMED_ATLAS"
                and not line.group.evidence and line.campaign.metadata.get("schema_version") == 3
                and CAPABILITY in line.campaign.metadata.get("capabilities", [])
                and line.campaign.metadata.get("validation_policy") == "confirmed-exact-v2")


def confirmed_inventory_options(line):
    """Lit les preuves signées de la pièce et leur disponibilité, sans réservation.

    Les métadonnées d'affichage restent séparées de l'entrée canonique persistée.
    La disponibilité est relue dans la transaction de validation sous verrou.
    """
    from .models import CampaignSageEntry, ControlContribution, ManualAllocation
    from reconciliation_contract.sage_inventory import validate_inventory_record
    t = line.transaction
    records = list(CampaignSageEntry.objects.filter(campaign_id=line.campaign_id,
        project_code=t.project.code, fiscal_year=t.fiscal_year,
        document=identifier(t.sage_document_number)).order_by("entry_ref", "pk"))
    key = digest({"strategy": STANDARD, "parts": [t.project.code, t.fiscal_year,
                                                       identifier(t.sage_document_number)]})
    control = line.campaign.controls.filter(key=key, strategy=STANDARD).first()
    empty = "Aucune écriture SAGE correspondant à cette dépense n'a été retrouvée."
    if not control or control.data["status"] == "UNKNOWN":
        return {"options": [], "message": empty, "atlas_party": t.sage_third_party_code, "sage_parties": []}
    if control.data.get("signature") != digest({k: v for k, v in control.data.items() if k not in ("signature", "key")}):
        raise ValidationError("Les preuves SAGE ont changé. Rechargez la page.")
    counts = {}
    for r in records:
        counts[r.entry_ref] = counts.get(r.entry_ref, 0) + 1
    refs = [r.entry_ref for r in records]
    contributions = list(ControlContribution.objects.filter(control=control)
                         .exclude(line_id=line.pk).values_list("entries", "amount"))
    reserved = {ref for refs_used, _ in contributions for ref in refs_used if ref in refs}
    allocated = {}
    for ref, amount in ManualAllocation.objects.filter(active=True, entry__campaign_id=line.campaign_id,
            entry__entry_ref__in=refs).values_list("entry__entry_ref", "amount"):
        allocated[ref] = allocated.get(ref, Decimal(0)) + amount
    amount = money(t.total_sage_charges)
    options, other_parties = [], set()
    for record in records:
        e = record.data["entry"]
        if not record.eligible or counts[record.entry_ref] != 1:
            continue
        try:
            validate_inventory_record(record.data, line.campaign.metadata["sage_exclusions"])
        except (ValueError, KeyError, TypeError):
            continue
        if (e not in control.data["entries"] or not e["identity_complete"]
                or e["project_code"] != t.project.code or e["fiscal_year"] != t.fiscal_year
                or e["document"] != identifier(t.sage_document_number)
                or e["date"] != str(t.accounting_date)[:10]
                or amount is None or money(e["amount"]) is None
                or abs(money(e["amount"])-amount) > Decimal("0.01") or money(e["amount"])*amount < 0):
            continue
        if e["third_party"] != identifier(t.sage_third_party_code):
            other_parties.add(e["third_party"])
            continue
        consumed = allocated.get(e["ref"], Decimal(0))
        capacity = compare([a.get(control.data["amount_field"]) for a in control.data["atlas"]]
            + [value for _, value in contributions] + [e["amount"]],
            [proof["amount"] for proof in control.data["entries"]],
            reasons=control.data["reasons"], tolerance=control.data["tolerance"])
        insufficient = capacity["status"] in ("EXCESS", "UNKNOWN")
        unavailable = e["ref"] in reserved or bool(consumed) or bool(control.data["atlas"]) or insufficient
        if consumed and abs(consumed) < abs(money(e["amount"])):
            reason = "Cette écriture SAGE n'est que partiellement disponible."
        elif e["ref"] in reserved or consumed or control.data["atlas"]:
            reason = "Cette écriture SAGE est déjà affectée à une autre dépense."
        elif insufficient:
            reason = "La capacité SAGE disponible est insuffisante pour cette dépense."
        else:
            reason = ""
        bap = record.data.get("attributes", {}).get("Référence", "")
        options.append({**e, "bap": bap, "atlas_bap": t.sage_bap_number,
                        "bap_difference": identifier(bap) != identifier(t.sage_bap_number),
                        "available": not unavailable, "unavailable_reason": reason})
    message = ("Plusieurs écritures SAGE correspondent à cette dépense. Sélectionnez celle à retenir."
               if len(options) > 1 else "Une écriture SAGE correspond à cette dépense." if options else
               "La pièce a été retrouvée dans SAGE, mais le tiers est différent de celui renseigné dans Atlas."
               if other_parties else empty)
    return {"options": options, "message": message, "atlas_party": t.sage_third_party_code,
            "sage_parties": sorted(other_parties)}


def confirmed_manual_evidence(line, resolved, *, entry_ref=None):
    """Retrouve la preuve Confirmé unique ou explicitement choisie dans la campagne.

    Seul un BAP différent est toléré, après décision humaine. Montants signés,
    projet/exercice/pièce/date/tiers et contenu inventaire doivent correspondre.
    Retourne (entrée canonique, détails d'audit) ; ValidationError si aucune preuve,
    ambiguïté ou autre anomalie. Lecture seule ; aucune preuve importée modifiée.
    """
    from .models import CampaignSageEntry
    from reconciliation_contract.sage_inventory import CAPABILITY
    key = digest({"strategy": STANDARD, "parts": [line.transaction.project.code,
        line.transaction.fiscal_year, identifier(resolved["document"])]})
    control = line.campaign.controls.filter(key=key, strategy=STANDARD).first()
    if not control or control.data["status"] == "UNKNOWN":
        raise ValidationError("Aucune écriture SAGE correspondant à cette dépense n'a été retrouvée."
                              if uses_confirmed_inventory(line) else "Preuve Sage Confirmé absente ou contrôle incertain")
    if control.data.get("signature") != digest({k: v for k, v in control.data.items() if k not in ("signature", "key")}):
        raise ValidationError("Signature du contrôle Confirmé incohérente")
    amount = money(line.transaction.total_sage_charges)
    if (amount is None or money(resolved["amount"]) is None or abs(amount-money(resolved["amount"])) > Decimal("0.01")
            or identifier(resolved["document"]) != identifier(line.transaction.sage_document_number)
            or str(resolved["date"])[:10] != str(line.transaction.accounting_date)[:10]):
        raise ValidationError("Pièce/date/montant différent de la preuve Confirmé Atlas")
    matches = [e for e in control.data["entries"] if e["identity_complete"]
        and e["project_code"] == line.transaction.project.code and e["fiscal_year"] == line.transaction.fiscal_year
        and e["document"] == identifier(resolved["document"]) and e["date"] == str(resolved["date"])[:10]
        and e["third_party"] == identifier(line.transaction.sage_third_party_code)
        and money(e["amount"]) is not None and abs(money(e["amount"])-amount) <= Decimal("0.01")
        and money(e["amount"])*amount >= 0]
    if entry_ref is not None:
        matches = [e for e in matches if e["ref"] == entry_ref]
    if len(matches) != 1 or len({e["ref"] for e in control.data["entries"]}) != len(control.data["entries"]):
        if uses_confirmed_inventory(line):
            raise ValidationError(confirmed_inventory_options(line)["message"])
        raise ValidationError("Écriture Confirmé absente ou ambiguë : sélection manuelle requise")
    entry = matches[0]
    bap = None
    if CAPABILITY in line.campaign.metadata.get("capabilities", []):
        records = list(CampaignSageEntry.objects.filter(campaign=line.campaign, entry_ref=entry["ref"]))
        if len(records) != 1 or not records[0].eligible or records[0].data["entry"] != entry:
            raise ValidationError("Preuve Confirmé absente ou contradictoire dans l'inventaire Sage")
        from reconciliation_contract.sage_inventory import validate_inventory_record
        try:
            validate_inventory_record(records[0].data, line.campaign.metadata["sage_exclusions"])
        except ValueError as exc:
            raise ValidationError("Signature de la preuve Confirmé incohérente") from exc
        bap = records[0].data.get("attributes", {}).get("Référence", "")
    else:
        from .piece_coherence import campaign_check
        data = campaign_check(line) or {}
        evidence = [e for e in data.get("sage", []) if e["ref"] == entry["ref"]]
        if len(evidence) != 1:
            raise ValidationError("Diagnostic individuel Confirmé absent")
        bap = evidence[0]["bap"]
    return entry, {"entry_ref": entry["ref"], "atlas_bap": line.transaction.sage_bap_number,
                   "sage_bap": bap, "bap_difference": identifier(bap) != identifier(line.transaction.sage_bap_number),
                   "checks": ["projet/exercice", "pièce/date", "tiers", "montant signé", "preuve importée",
                              "réservations et capacité revérifiées par la projection transactionnelle"]}


def exact_group_signature(group):
    """Signe les preuves et la composition immuables d'un groupe Exact ; lecture pure."""
    return digest({"context": group.context_signature, "evidence": group.evidence, "total": str(group.sage_total)})


def verified_exact_group_entry(line):
    """Revalide une affectation individuelle Exact créée par la préparation bijective.

    Vérifie signature collective, appartenance aux candidats réels et montant
    individuel. Retourne l'entrée ; ValidationError interdit une attribution
    falsifiée ou périmée. La capacité est contrôlée ensuite par apply_projection.
    """
    from .multiple_review import candidates_for
    assignment = line.automatic_assignment
    entry = assignment.get("entry", {})
    if (line.group.rule != "MATCH_EXACT" or assignment.get("group_signature") != exact_group_signature(line.group)
            or candidates_for(line).get(entry.get("ref")) != entry
            or money(line.transaction.total_project_charges) is None or money(entry.get("amount")) is None
            or abs(money(line.transaction.total_project_charges)-money(entry["amount"])) > Decimal("0.01")
            or money(line.transaction.total_project_charges)*money(entry["amount"]) < 0):
        raise ValidationError("Affectation Exact collective absente ou périmée")
    return entry
