"""Recette C : vraies confirmations, pipeline d'import et deux reprises successives."""
import copy
import json
import os
import time
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from openpyxl import load_workbook
from reconciliation_contract import control_identity, snapshot
from reconciliation_contract.corrected_jdd import HEADERS
from reconciliation_contract.jdd_source import FIELD, encode

from . import business
from . import test_campaigns as fixtures
from . import test_group_review as group_fixtures
from .campaigns import normalize_inventory
from .corrected_jdd import reconstruct_jdd
from .corrected_jdd_excel import write_corrected_jdd
from .decision_effects import ManualEffect
from .history import read_context, valid_context
from .models import Campaign, CampaignAction, LineReview, ManualAllocation, AtlasAdjustment
from .reexamination import pending_event
from .review import effective, is_current
from .review_import import import_bundle
from .test_sage_inventory import sign_records

OUT = Path(__file__).resolve().parents[2] / "output/recette-fiabilisation-jdd/lot-c"


def measured(phase, start, queries, **details):
    OUT.mkdir(exist_ok=True)
    with (OUT / "performances-metier.jsonl").open("a", encoding="utf-8") as file:
        file.write(json.dumps({"run":os.getenv("LOT_C_METRICS_RUN","cible"),"phase":phase,"seconds":round(time.perf_counter()-start,6),
            "queries":len(queries),**details},default=str)+"\n")


class ConfirmationMirrorTests(TestCase):
    setUp = fixtures.CampaignTests.setUp
    bundle = fixtures.CampaignTests.bundle

    def records(self):
        path=Path(self.folder.name)/"campaign.jsonl"
        return path,[json.loads(row) for row in path.read_text(encoding="utf-8").splitlines()]

    def write_records(self,path,records):
        from reconciliation_contract.atlas_context import ATLAS_CONTEXT
        accounted=[normalize_inventory(r["atlas"],extended=True) for r in records
                   if r.get("type")=="inventory" and r["atlas"]["Statut BAP"]=="Comptabilisé"]
        accounted=[{k:v for k,v in row.items() if k not in ATLAS_CONTEXT.values()} for row in accounted]
        sage=[r["data"]["entry"] for r in records if r.get("type")=="sage_inventory"]
        for r in records:
            if r.get("type")=="control":
                identity=r["data"]["identity"]
                r["data"]=snapshot(identity,[a for a in accounted if control_identity(a)==identity],
                    [e for e in sage if control_identity(e,sage=True)==identity],
                    amount_field=records[0]["amount_field"])
        from .contract_fixtures import complete_accounted_controls
        complete_accounted_controls(records)
        from collections import Counter
        controls=[r["data"] for r in records if r.get("type")=="control"]
        records[-1]["control_count"]=len(controls)
        records[-1]["control_statuses"]=dict(Counter(row["status"] for row in controls))
        sign_records(records)
        path.write_text("\n".join(json.dumps(r,ensure_ascii=False) for r in records),encoding="utf-8")

    def load_case(self,reference="100",parts=("99.99",),legacy=False,sign=False,incomplete=False):
        real_import=group_fixtures.import_bundle
        def transformed(path):
            if legacy or sign or incomplete:
                records=[json.loads(r) for r in path.read_text(encoding="utf-8").splitlines()]
                for r in records:
                    rows=[r["atlas"]] if r.get("type")=="inventory" else r.get("atlas",[])
                    for row in rows:
                        if legacy:row["N° pièce SAGE"]="ODS-LEGACY"
                        if sign:row.update({"Statut BAP":"Comptabilisé","Total charges SAGE (€)":reference,
                            "N° pièce SAGE":"D","Date comptable":"2026-01-01"})
                        if incomplete:row.update({"Statut BAP":"Comptabilisé","Total charges SAGE (€)":None,
                            "N° pièce SAGE":"","Date comptable":None})
                    if r.get("type")=="inventory" and FIELD in r:
                        for column in ("Statut BAP","Total charges SAGE (€)","N° pièce SAGE","Date comptable"):
                            if column in r["atlas"]:r[FIELD]["values"][column]=encode(column,r["atlas"][column])
                if sign or incomplete:
                    records=[r for r in records if r.get("type")!="proposal"]
                    records[-1]["complete"]=0
                self.write_records(path,records)
            real_import(path)
        with patch.object(group_fixtures,"import_bundle",side_effect=transformed):
            line=group_fixtures.GroupReviewTests.load(self,amounts=(reference,),proof_amounts=parts,lot2=True)
        return Campaign.objects.get(is_current=True)

    def confirm(self,campaign,old_mirror=False,**options):
        inventory=campaign.inventory.get()
        entries=list(campaign.sage_inventory.order_by("pk"))
        original=business._mirror_link
        def legacy_mirror(inventory,link,user,**kwargs):
            # Fixture du producteur antérieur : les événements sont scellés avec
            # l'ancienne valeur dès leur création, jamais réécrits ensuite.
            with patch("reconciliation.decision_effects.manual_effect",return_value=
                       ManualEffect(link.amount,link.amount,tuple(kwargs["allocations"]))):
                return original(inventory,link,user,**kwargs)
        start=time.perf_counter()
        with CaptureQueriesContext(connection) as queries:
            with patch.object(business,"_mirror_link",side_effect=legacy_mirror) if old_mirror else transaction.atomic():
                result=business.confirm_inventory_link(inventory.pk,self.user,entry_ids=[e.pk for e in entries],
                    comment="Confirmation humaine C",expected_version=inventory.business_version,**options)
        measured("confirmation",start,queries,old_mirror=old_mirror)
        return result

    def exported(self,campaign,expected,project_amount):
        from .accounting import refresh_project
        start=time.perf_counter()
        with CaptureQueriesContext(connection) as cadrage_queries:summary=refresh_project(campaign,"P")
        measured("cadrage",start,cadrage_queries)
        self.assertEqual(Decimal(summary.data["totals"]["accounted_expected"]),Decimal(summary.data["totals"]["accounted_projected"]))
        before=list(campaign.reviews.values("decision"))
        service=reconstruct_jdd(campaign,["P"])
        with CaptureQueriesContext(connection) as queries:
            rows=list(service)
            with write_corrected_jdd((r.as_source() for r in rows),row_count=len(rows)) as file:
                book=load_workbook(file,read_only=True)
                row=tuple(book.active.iter_rows(min_row=2,max_col=31,values_only=True))[0]
                self.assertEqual(row[12],"Comptabilisé")
                self.assertTrue(row[13] and row[14])
                self.assertEqual(Decimal(str(row[17])).quantize(Decimal("0.01")),Decimal(expected).quantize(Decimal("0.01")))
                book.close()
        self.assertEqual(rows[0].as_source()[HEADERS[17]],Decimal(expected))
        self.assertEqual(rows[0].as_source()[HEADERS[16]],Decimal(project_amount))
        self.assertEqual(list(campaign.reviews.values("decision")),before)
        self.assertFalse(any(q["sql"].lstrip().upper().startswith(("UPDATE","INSERT","DELETE")) for q in queries))

    def next_campaign(self,change=None):
        path,records=self.records()
        records[0]["name"]+=" suivante"
        if change:change(records)
        self.write_records(path,records)
        start=time.perf_counter()
        with CaptureQueriesContext(connection) as queries:import_bundle(path)
        measured("import_et_reprise",start,queries)
        return Campaign.objects.get(is_current=True)

    def assert_current(self,campaign,reference,amount,origin):
        inventory=campaign.inventory.get()
        line=LineReview.objects.get()
        self.assertTrue(is_current(line))
        self.assertIsNone(pending_event(inventory))
        self.assertEqual(inventory.inventory_match.amount,Decimal(reference))
        self.assertEqual(sum(inventory.inventory_match.allocations.filter(active=True).values_list("amount",flat=True)),Decimal(amount))
        self.assertEqual((line.updated_by_id,line.validated_at,line.validation_origin_id),origin)
        self.assertTrue(campaign.reviews.get().decision["current"])
        for event in line.events.filter(campaign=campaign):
            self.assertTrue(valid_context(event))
            self.assertTrue(read_context(event)["complete"])
        return inventory,line

    def test_exact_precision_atomicity_idempotence_and_snapshot(self):
        for reference,parts in (("100",("100",)),("100",("99.99",)),("100",("100.01",)),
                                ("100",("99.999",)),("-100",("-99.99",)),("100",("60","39.99"))):
            with self.subTest(reference=reference,parts=parts),transaction.atomic():
                campaign=self.load_case(reference,parts)
                request=uuid4()
                inventory=self.confirm(campaign,request_id=request)
                line=LineReview.objects.get()
                amount=sum(map(Decimal,parts))
                self.assertEqual(effective(line)["amount"],amount)
                self.assertIsInstance(line.values["amount"]["value"],str)
                self.assertEqual(Decimal(campaign.reviews.get().decision["effective"]["amount"]),amount)
                self.assertEqual(inventory.inventory_match.amount,Decimal(reference))
                self.assertFalse(AtlasAdjustment.objects.exists())
                ids=list(ManualAllocation.objects.values_list("pk",flat=True))
                business.confirm_inventory_link(inventory.pk,self.user,
                    entry_ids=list(campaign.sage_inventory.values_list("pk",flat=True)),comment="Confirmation humaine C",
                    expected_version=0,request_id=request)
                self.assertEqual(list(ManualAllocation.objects.values_list("pk",flat=True)),ids)
                self.assert_current(campaign,reference,str(amount),(line.updated_by_id,line.validated_at,line.validation_origin_id))
                self.exported(campaign,str(amount),reference)
                transaction.set_rollback(True)

    def test_two_imports_preserve_old_new_corrected_and_legacy_decisions(self):
        for legacy,old_mirror,correction,parts in (
            (False,False,False,("99.99",)),(False,True,False,("99.99",)),
            (False,False,True,("99.99",)),(True,False,False,("99.99",)),
            (True,True,False,("99.99",)),(False,False,False,("100",)),
            (False,False,False,("60","39.99"))):
            with self.subTest(legacy=legacy,old=old_mirror,correction=correction,parts=parts),transaction.atomic():
                campaign=self.load_case("101" if correction else "100",parts,legacy=legacy)
                if correction:
                    obs=campaign.inventory.get()
                    business.correct_inventory(obs.pk,self.user,reason="AMOUNT",amount="100",comment="Correction explicite",expected_version=0)
                self.confirm(campaign,old_mirror=old_mirror)
                line=LineReview.objects.get()
                origin=(line.updated_by_id,line.validated_at,line.validation_origin_id)
                first=campaign
                before=list(first.reviews.values("decision"))
                amount=str(sum(map(Decimal,parts)))
                for _ in range(2):
                    campaign=self.next_campaign()
                    inventory,line=self.assert_current(campaign,"100",amount,origin)
                    self.exported(campaign,amount,"101" if correction else "100")
                    if correction:self.assertEqual(inventory.adjustment.amount,Decimal(100))
                    if not old_mirror:self.assertEqual(effective(line)["amount"],Decimal(amount))
                self.assertEqual(list(first.reviews.values("decision")),before)
                def incompatible(records):
                    from reconciliation_contract.sage_inventory import inventory_record
                    for r in records:
                        if r.get("type")=="sage_inventory":
                            entry={**r["data"]["entry"],"amount":"1"}
                            r["data"]=inventory_record(entry,records[0]["sage_exclusions"],attributes=r["data"].get("attributes"))
                        if r.get("type")=="proposal":
                            proofs=[raw for candidate in r["evidence"] for raw in candidate.get("rows",[])]
                            for raw in proofs:raw["Charges (Dépenses)"]="1"
                            r["sage_total"]=str(len(proofs))
                changed=self.next_campaign(incompatible)
                self.assertIsNotNone(pending_event(changed.inventory.get()))
                transaction.set_rollback(True)

    def test_sign_correction_survives_two_real_imports(self):
        campaign=self.load_case("39.21",("-39.21",),sign=True)
        inventory=campaign.inventory.get()
        business.correct_inventory(inventory.pk,self.user,reason="SIGN_ERROR",amount="-39.21",
            comment="Signe confirmé",expected_version=inventory.business_version)
        self.confirm(campaign)
        link=campaign.inventory.get().inventory_match
        origin=(link.actor_id,link.updated_at)
        for _ in range(2):
            campaign=self.next_campaign()
            inventory=campaign.inventory.get()
            self.assertIsNone(pending_event(inventory))
            self.assertEqual(inventory.inventory_match.amount,Decimal("-39.21"))
            self.assertEqual((inventory.inventory_match.actor_id,inventory.inventory_match.updated_at),origin)
            self.assertEqual(inventory.adjustment.reason,"SIGN_ERROR")
            self.exported(campaign,"-39.21","39.21")

    def test_failure_after_mirror_rolls_back_every_new_decision(self):
        campaign=self.load_case()
        before=list(campaign.reviews.values("decision"))
        events=CampaignAction.objects.count()
        with patch.object(business,"_finish",side_effect=ValidationError("Échec simulé")):
            with self.assertRaises(ValidationError):self.confirm(campaign)
        self.assertFalse(ManualAllocation.objects.exists())
        self.assertEqual(list(campaign.reviews.values("decision")),before)
        self.assertEqual(CampaignAction.objects.count(),events)

    def test_normal_import_rebuilds_incomplete_accounted_expected_without_refresh(self):
        campaign=self.load_case(incomplete=True)
        self.confirm(campaign)
        link=campaign.inventory.get().inventory_match
        origin=(link.actor_id,link.updated_at)
        for index in range(3):
            if index:campaign=self.next_campaign()
            inventory=campaign.inventory.get()
            self.assertIsNone(pending_event(inventory))
            self.assertEqual((inventory.inventory_match.actor_id,inventory.inventory_match.updated_at),origin)
            summary=campaign.accounting_projects.get(project_code="P")
            self.assertEqual(Decimal(summary.data["totals"]["accounted_expected"]),Decimal("99.99"))
            self.assertEqual(Decimal(summary.data["totals"]["accounted_projected"]),Decimal("99.99"))
            self.assertNotIn("Projection Atlas contradictoire : total retenu non attribuable aux sources",summary.data["issues"])
            self.exported(campaign,"99.99","100")
