"""P1 : preuve comptabilisée distincte, vrais imports minuscules sur PostgreSQL."""
import copy
from collections import Counter

from django.test import TestCase
from reconciliation_contract import control_identity, entry_from_sage, snapshot
from reconciliation_contract.atlas_context import ATLAS_CONTEXT
from reconciliation_contract.sage_inventory import inventory_record, exclusion_policy

from .test_autovalidation_correctif import CorrectifAutomaticTests
from .campaigns import normalize_inventory
from .models import ControlContribution, LineReview, ReviewEvent
from .review import decide, is_current, signature


class WithoutLabelDistinctTests(TestCase):
    setUp = CorrectifAutomaticTests.setUp
    bundle = CorrectifAutomaticTests.bundle
    exact_records = CorrectifAutomaticTests.exact_records
    load_records = CorrectifAutomaticTests.load_records

    def records(self, *, shared=False, incomplete=False):
        records = self.exact_records(("100",), accounted="100")
        proposal = next(r for r in records if r.get("type")=="proposal")
        proposal["rule"] = "MATCH_WITHOUT_LABEL"
        proposal["auto_validation"]["rule"] = proposal["rule"]
        proof = proposal["evidence"][0]["rows"][0]
        other_raw = {**proof, "Numéro pièce": "OTHER", "Date comptable": "2026-02-01", "Référence": "OTHER"}
        if incomplete:
            other_raw["N° de ligne Analytique"] = ""
        accounted_raw = next(r["atlas"] for r in records if r.get("type")=="inventory" and r["atlas"]["Id"]=="C")
        accounted_raw.update({"N° pièce SAGE":proof["Numéro pièce"] if shared else "OTHER",
            "Date comptable":proof["Date comptable"] if shared else "2026-02-01",
            "N° BAP (SAGE)":proof["Référence"] if shared else "OTHER"})
        source = normalize_inventory(accounted_raw, extended=True)
        source = {k:v for k,v in source.items() if k not in (*ATLAS_CONTEXT.values(),"display_bap")}
        records = [r for r in records if r.get("type") not in ("control","sage_inventory","odg_plan")]
        entries = [entry_from_sage(proof), entry_from_sage(other_raw)]
        controls = [snapshot(control_identity(e,sage=True),
            [source] if e["document"]==source["sage_document_number"] else [], [e], amount_field="total_sage_charges") for e in entries]
        records[-1].update(control_count=2, control_statuses=dict(Counter(c["status"] for c in controls)))
        records[-1:-1] = [{"type":"control","data":c} for c in controls]
        policy = records[0].setdefault("sage_exclusions",exclusion_policy())
        position = next(i for i,r in enumerate(records) if r.get("type")=="proposal")
        records[position:position] = [{"type":"sage_inventory","data":inventory_record(e,policy,attributes={"Référence":raw["Référence"]})}
                        for e,raw in zip(entries,[proof,other_raw])]
        return records

    def test_distinct_auto_carry_and_human_priority(self):
        records = self.records()
        first = self.load_records(records)
        line = LineReview.objects.select_related("group","transaction__project").get(transaction__source_id="1")
        self.assertEqual((line.state,line.validation_source),("VALIDATED","AUTO"))
        self.assertTrue(is_current(line))
        history = copy.deepcopy(first.reviews.get(line=line).decision)
        current = self.load_records(records)
        line.refresh_from_db()
        self.assertTrue(is_current(line))
        self.assertEqual(current.reviews.get(line=line).comparison,"CARRIED")
        self.assertEqual(first.reviews.get(line=line).decision,history)
        self.assertEqual(ControlContribution.objects.filter(control__campaign=current).count(),1)
        line = decide(line.pk,self.user,state="VALIDATED",values=line.values,comment="Décision humaine vérifiée",
            expected_version=line.version,expected_group_version=line.group.version,expected_source=signature(line),acknowledge=True)
        events = list(ReviewEvent.objects.filter(line=line).values())
        self.load_records(records)
        line.refresh_from_db()
        self.assertEqual(line.validation_source,"MANUAL")
        self.assertEqual(line.updated_by_id,self.user.pk)
        self.assertEqual(list(ReviewEvent.objects.filter(pk__in=[e["id"] for e in events]).values()),events)

    def test_shared_or_incomplete_accounted_proof_stays_blocking(self):
        for kwargs in ({"shared":True},{"incomplete":True}):
            campaign = self.load_records(self.records(**kwargs))
            line = LineReview.objects.select_related("group","transaction__project").get(transaction__source_id="1")
            self.assertFalse(is_current(line))
            self.assertFalse(campaign.reviews.get(line=line).decision["current"])
            self.assertFalse(ControlContribution.objects.filter(control__campaign=campaign).exists())

    def test_sent_atlas_competitors_for_same_entry_are_refused(self):
        records = self.exact_records(("100","100"),sage_amounts=("100",),assignments=(0,0))
        for record in records:
            if record.get("type")=="proposal":
                record["rule"]="MATCH_WITHOUT_LABEL"
                record["auto_validation"]["rule"]=record["rule"]
        campaign=self.load_records(records)
        self.assertFalse(campaign.reviews.filter(decision__current=True).exists())
        self.assertFalse(ControlContribution.objects.filter(control__campaign=campaign).exists())
