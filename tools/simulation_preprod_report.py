"""Rapport fondé sur les photographies réelles de la simulation du 23/12/2026."""
import csv
import json
from collections import Counter
from datetime import datetime
from decimal import Decimal

from simulation_preprod_analysis import (
    OUT,
    amount,
    canonical,
    grouped,
    index,
    sage_content,
    same_amount,
    save,
)

IDENTICAL = "REPRISE_IDENTIQUE"
UPDATED = "REPRISE_ACTUALISEE"
CONFIRMED = "CONFIRMEE_PAR_SOURCES"
JUSTIFIED = "NON_REPRISE_JUSTIFIEE"
ABNORMAL = "NON_REPRISE_ANORMALE"
UNKNOWN = "NON_REPRISE_INEXPLIQUEE"
INCORRECT = "REPRISE_INCORRECTE"
LABELS = {
    IDENTICAL:"Reprise à l'identique", UPDATED:"Reprise avec actualisation",
    CONFIRMED:"Désormais confirmée par les sources", JUSTIFIED:"Non-reprise justifiée",
    ABNORMAL:"Non-reprise anormale / limitation", UNKNOWN:"Non-reprise inexpliquée",
    INCORRECT:"Reprise incorrecte",
}


def load(name):
    return json.loads((OUT / name).read_text(encoding="utf-8"))


def table(headers, values):
    def cell(v):
        return str(v).replace("|", "/").replace("\n", " ")
    return "\n".join(["| " + " | ".join(map(cell, headers)) + " |",
                       "| " + " | ".join("---" for _ in headers) + " |"] +
                      ["| " + " | ".join(map(cell, row)) + " |" for row in values])


def csvfile(path, records, fields=None):
    fields = fields or list(records[0])
    with path.open("w", encoding="utf-8-sig", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fields, delimiter=";")
        writer.writeheader()
        for record in records:
            writer.writerow({k:record.get(k, "") for k in fields})


def source_amount(inventory, campaign):
    data = inventory["data"]
    field = (campaign["metadata"].get("amount_field", "total_sage_charges")
             if data.get("bap_status")=="Comptabilisé"
             else "total_sage_charges" if data.get("sage_document_number") and data.get("accounting_date")
                  and data.get("total_sage_charges") is not None else "total_project_charges")
    return data.get(field)


def same_values(before,after):
    if before.keys()!=after.keys():
        return False
    for key in before:
        old,new=before[key],after[key]
        if old.get("mode")!=new.get("mode"):
            return False
        if key=="amount":
            if not same_amount(old.get("value"),new.get("value")):
                return False
        elif old.get("value")!=new.get("value"):
            return False
    return True


def main():
    b,a = load("before.json"),load("after.json")
    verification=load("functional-verification.json")
    assert verification["state"]=="SUCCESS" and verification["input_unchanged"]
    assert not load("functional-verification-before.json")["discrepancies"], "Fraîcheur initiale à réexaminer."
    live=index(verification["live"],"key")
    diag = index(load("diagnosis.json"), "key")
    bi,ai = index(b["inventory"]),index(a["inventory"])
    br,ar = index(b["reviews"]),index(a["reviews"])
    aa = index(a["adjustments"])
    al = index(a["links"])
    b_alloc,a_alloc = grouped(b["allocations"]),grouped(a["allocations"])
    bc,ac = grouped(b["contributions"]),grouped(a["contributions"])
    actions = grouped(a["actions"])
    users = index(b["users"], "id")
    deps = index(b["departments"], "project_code")
    bs,as_ = index(b["sage"], "entry_ref"),index(a["sage"], "entry_ref")
    new_sage_identity = grouped([{**s,"identity":canonical(sage_content(s))} for s in a["sage"]],"identity")
    new_sage_piece = grouped(a["sage"], "document")
    bg,ag=index(b["global_controls"],"key"),index(a["global_controls"],"key")
    history_ok = b["history"]==a["history"]
    assert history_ok, "Les archives antérieures ont changé : investiguer avant de publier le rapport."
    collective_lines = {member["id"] for e in b["actions"] if e["kind"]=="REVIEW_OPERATION"
                        and e["after"].get("count",0)>1 for member in e["after"].get("members",[])}

    def references(snapshot, key):
        contributions, allocations = (bc,b_alloc) if snapshot=="before" else (ac,a_alloc)
        refs = {ref for c in contributions[key] for ref in c["entries"]}
        refs.update(x["entry_ref"] for x in allocations[key] if x["active"])
        review = (br if snapshot=="before" else ar).get(key,{})
        refs.update(e.get("ref") for e in review.get("decision",{}).get("manual_assignment",[]) if e.get("ref"))
        return sorted(refs)

    def proof_differences(key):
        differences = []
        for ref in references("before",key):
            old = bs.get(ref)
            if old is None:
                differences.append({"ref":ref,"motif":"Preuve historique introuvable"})
                continue
            identical = new_sage_identity.get(canonical(sage_content(old)),[])
            if len(identical)==1:
                continue
            candidates = [s for s in new_sage_piece[old["document"]] if s["project_code"]==old["project_code"]]
            same_line = [s for s in candidates if all(s["data"]["entry"].get(k)==old["data"]["entry"].get(k)
                         for k in ("line","analytic_line","journal"))]
            delta = []
            if len(same_line)==1:
                new = same_line[0]
                for section in ("entry","attributes"):
                    x,y = old["data"].get(section,{}),new["data"].get(section,{})
                    delta += [{"champ":"SAGE."+section+"."+k,"avant":x.get(k),"apres":y.get(k)}
                              for k in x.keys()|y.keys() if k!="ref" and x.get(k)!=y.get(k)]
                if old["eligible"]!=new["eligible"]:
                    delta.append({"champ":"SAGE.eligible","avant":old["eligible"],"apres":new["eligible"]})
            differences.append({"ref":ref,"piece":old["document"],"correspondances_identiques":len(identical),
                                "candidats_piece":len(candidates),"differences":delta,
                                "motif":"Écriture modifiée" if delta else "Écriture absente ou ambiguë"})
        return differences

    def capacity_exceeded(key):
        needed={}
        if b_alloc[key]:
            for part in b_alloc[key]:
                if not part["active"]:
                    continue
                old=bs[part["entry_ref"]]
                matches=new_sage_identity.get(canonical(sage_content(old)),[])
                if len(matches)==1:
                    control_key=matches[0]["control_key"]
                    needed[control_key]=needed.get(control_key,Decimal(0))+amount(part["amount"])
        else:
            for contribution in bc[key]:
                control_key=contribution["control_key"]
                needed[control_key]=needed.get(control_key,Decimal(0))+amount(contribution["amount"])
        for control_key,claim in needed.items():
            control=ag.get(control_key)
            if not control:
                continue
            data=control.get("current_data") or control["data"]
            c,e,s=[amount(data.get(k)) for k in ("accounted_total","confirmed_sent_total","sage_total")]
            if None not in (c,e,s) and abs(c+e+claim)>abs(s)+amount(a["campaign"]["metadata"].get("tolerance","0.01")):
                return True
        return False

    def bookings(snapshot,key):
        contributions,allocations,sage=(bc,b_alloc,bs) if snapshot=="before" else (ac,a_alloc,as_)
        if allocations[key]:
            return sorted((canonical([sage_content(sage[r["entry_ref"]])]),amount(r["amount"]))
                          for r in allocations[key] if r["active"])
        return sorted((canonical(sorted([sage_content(sage[ref]) for ref in r["entries"]],key=canonical)),amount(r["amount"]))
                      for r in contributions[key])

    def trace_checks(key,old,new,kind):
        checks=[]
        if kind in {"VALIDATION","BROUILLON"}:
            for f in ("actor_id","validated_at","comment"):
                if old.get(f)!=new.get(f):
                    checks.append(f+" différent")
            if old.get("origin_id") and old.get("origin_id")!=new.get("origin_id"):
                checks.append("origine différente")
        else:
            if old.get("actor_id")!=new.get("actor_id"):
                checks.append("auteur différent")
            if old.get("comment")!=new.get("comment"):
                checks.append("commentaire différent")
            # Un horodatage technique neuf est acceptable si le CARRY lie
            # explicitement l'objet d'origine dont la date reste intacte.
            if old.get("updated_at")!=new.get("updated_at"):
                linked = any(e["kind"]=="CARRY" and e["after"].get("origin_inventory")==bi[key]["id"]
                             and e["after"].get("origin_campaign")==b["campaign"]["id"] for e in actions[key])
                if not linked:
                    checks.append("date initiale non reliée à la reprise")
        return checks

    records=[]
    units = [("VALIDATION" if r["decision"]["state"]=="VALIDATED" else "BROUILLON",r["business_key"],r)
             for r in b["reviews"] if r["decision"].get("validation_source")=="MANUAL"
             and (r["decision"].get("version",0)>0 or r["decision"].get("actor_id") is not None)]
    units += [("CORRECTION",r["business_key"],r) for r in b["adjustments"] if r["active"]]
    units += [("LIEN_INVENTAIRE",r["business_key"],r) for r in b["links"] if r["active"]]
    for kind,key,old_record in units:
        inventory,target = bi[key],ai.get(key)
        present = bool(target and target["present"])
        od = old_record["decision"] if kind in {"VALIDATION","BROUILLON"} else old_record
        nd = ar.get(key,{}).get("decision",{}) if kind in {"VALIDATION","BROUILLON"} else (aa if kind=="CORRECTION" else al).get(key,{})
        frozen_mismatch=(key in live and nd.get("current")!=live[key]["current"] and kind in {"VALIDATION","BROUILLON"})
        if key in live and kind in {"VALIDATION","BROUILLON"}:
            nd={**nd,"current":live[key]["current"]}
        proof_delta = proof_differences(key)
        fields = diag[key]["fields"]
        jdd_fields = diag[key]["jdd_fields"]
        pending = [s for e in actions[key] if e["kind"]=="CARRY_PENDING" for s in e["after"].get("reasons",[])]
        reasons = list(dict.fromkeys(pending+ar.get(key,{}).get("reasons",[])))
        explanation, motif, anomaly, trace = "", "", False, []
        carry=False
        old_amount = od.get("effective",{}).get("amount") if kind in {"VALIDATION","BROUILLON"} else od.get("amount")
        new_amount = nd.get("effective",{}).get("amount") if kind in {"VALIDATION","BROUILLON"} else nd.get("amount")
        if present:
            if kind=="VALIDATION":
                carry=bool(nd.get("state")=="VALIDATED" and nd.get("current") and nd.get("validation_source")=="MANUAL")
                if carry:
                    trace=trace_checks(key,od,nd,kind)
                    if not same_amount(old_amount,new_amount):
                        trace.append("montant de décision différent")
                    if not same_values(od.get("values",{}),nd.get("values",{})):
                        trace.append("valeurs KEEP/SET/CLEAR différentes")
                    if bookings("before",key)!=bookings("after",key):
                        trace.append("affectations ou preuves Sage de la validation différentes")
            elif kind=="BROUILLON":
                carry=bool(nd and nd.get("state")==od.get("state") and nd.get("values")==od.get("values")
                           and nd.get("comment")==od.get("comment") and nd.get("actor_id")==od.get("actor_id"))
                if carry:
                    trace=trace_checks(key,od,nd,kind)
            elif kind=="CORRECTION":
                carry=bool(nd.get("active") and nd.get("reason")==od.get("reason") and same_amount(old_amount,new_amount))
                if carry:
                    trace=trace_checks(key,od,nd,kind)
            else:
                carry=bool(nd.get("active") and same_amount(old_amount,new_amount))
                if carry:
                    trace=trace_checks(key,od,nd,kind)
                    # Chaque part est comparée sur son contenu Sage, sans PK/ref de fichier.
                    def parts(allocs,sage):
                        return sorted((canonical(sage_content(sage[r["entry_ref"]])),amount(r["amount"]))
                                      for r in allocs if r["active"])
                    if parts(b_alloc[key],bs)!=parts(a_alloc[key],as_):
                        trace.append("parts ou preuves du lien différentes")
                    correction=aa.get(key,{})
                    if nd.get("adjustment_version")!=(correction.get("version",0)):
                        trace.append("lien obsolète après correction")
        if carry:
            if frozen_mismatch:
                trace.append("photographie de fraîcheur incohérente avec l'état fonctionnel")
            if trace:
                outcome=INCORRECT
                anomaly=True
                motif="REPRISE_INCORRECTE"
                explanation=" ; ".join(trace)
            else:
                outcome=UPDATED if fields or jdd_fields or proof_delta else IDENTICAL
                motif="SOURCES_ACTUALISEES" if outcome==UPDATED else "DECISION_ET_PREUVES_CONSERVEES"
                explanation="Travail opérationnel conservé avec ses preuves et sa provenance."
                if fields:
                    explanation+=" Champs Atlas actualisés : "+", ".join(sorted(fields))+"."
                if jdd_fields:
                    explanation+=" Complément JDD actualisé : "+", ".join(sorted(jdd_fields))+"."
        elif not present:
            outcome,motif=JUSTIFIED,"ATLAS_ABSENT_DU_JSONL"
            explanation="La clé Atlas antérieure est absente de l'inventaire présent du JSONL ; son historique reste conservé. L'extraction fournie ne permet pas de distinguer suppression amont et exclusion par le filtrage annuel."
        elif kind=="CORRECTION" and any(e["after"].get("correction_absorbed") for e in actions[key]) and same_amount(source_amount(target,a["campaign"]),old_amount):
            outcome,motif=CONFIRMED,"CORRECTION_ABSORBEE_PAR_SOURCE"
            explanation="La source Atlas retient désormais le montant corrigé ; correction historique conservée sans la réappliquer."
        else:
            # Une décision devenue Comptabilisé est confirmée uniquement si les
            # valeurs financières, pièce et date concordent effectivement.
            effective=od.get("effective",{})
            confirmed=(kind=="VALIDATION" and target["data"].get("bap_status")=="Comptabilisé"
                       and effective.get("status")=="Comptabilisé"
                       and same_amount(source_amount(target,a["campaign"]),old_amount)
                       and (target["data"].get("sage_document_number") or "")== (effective.get("document") or "")
                       and target["data"].get("accounting_date")==effective.get("date") and not proof_delta)
            if confirmed:
                outcome,motif=CONFIRMED,"DECISION_CONFIRMEE_PAR_SOURCES"
                explanation="Statut, montant, pièce et date désormais confirmés par Atlas et preuves Sage inchangées ; décision d'origine historique."
            elif kind=="VALIDATION" and nd.get("state")=="VALIDATED" and nd.get("current") and nd.get("validation_source")=="AUTO":
                outcome,motif=ABNORMAL,"VALIDATION_REMPLACEE_PAR_AUTOMATISME"
                anomaly=True
                explanation="Validation automatique courante remplaçant la décision manuelle : ne constitue pas une reprise du travail utilisateur. "+" ; ".join(reasons)
            elif kind=="CORRECTION" and same_amount(old_amount,0) and any("correspondance Sage est apparue" in s for s in reasons):
                zero=next((z for z in verification["zero_correspondences"] if z["key"]==key),{})
                if zero.get("sage_after"):
                    outcome=JUSTIFIED
                    motif="CORRECTION_ZERO_DEJA_A_REVOIR" if zero.get("sage_before") else "NOUVELLE_CORRESPONDANCE_SAGE"
                else:
                    outcome,motif,anomaly=UNKNOWN,"CORRESPONDANCE_SAGE_NON_CORROBOREE",True
                explanation=" ; ".join(reasons)+" Vérification réelle avant/après : "+canonical(zero)
            elif proof_delta and any("Sage" in s or "SAGE" in s for s in reasons):
                outcome,motif=JUSTIFIED,"PREUVE_SAGE_MODIFIEE_OU_ABSENTE"
                explanation=" ; ".join(reasons)+" Détail des preuves : "+canonical(proof_delta)
            elif fields and any(k in fields for k in ("bap_status","total_project_charges","total_sage_charges","sage_document_number","accounting_date","sage_third_party_code","currency","fiscal_year","project_code")):
                outcome,motif=JUSTIFIED,"SOURCE_ATLAS_SIGNIFICATIVE_MODIFIEE"
                explanation=" ; ".join(reasons)+" Champs modifiés : "+", ".join(sorted(fields))+"."
            elif any("Capacité" in s or "déjà affectée" in s or "Plusieurs décisions revendiquent" in s for s in reasons):
                allocation_conflict=any("déjà affectée" in s or "Plusieurs décisions revendiquent" in s for s in reasons)
                demonstrated=allocation_conflict or capacity_exceeded(key)
                outcome=JUSTIFIED if demonstrated else ABNORMAL
                motif="CONFLIT_OU_CAPACITE_SAGE" if demonstrated else "CAPACITE_NON_DEMONTREE_SUR_SOURCES_COMPATIBLES"
                anomaly=not demonstrated
                explanation=" ; ".join(reasons)
                if not demonstrated:
                    explanation+=" Aucun dépassement démontré sur les contrôles finaux ; refus à investiguer dans l'ordre de construction des contrôles et la couverture de ce type de rapprochement."
            elif any("Auteur" in s or "droits" in s for s in reasons):
                outcome,motif=JUSTIFIED,"HABILITATION_COURANTE"
                explanation=" ; ".join(reasons)
            elif any("antérieur" in s or "antérieure" in s or "historique" in s for s in reasons):
                outcome,motif=JUSTIFIED,"HISTORIQUE_DEJA_A_REEXAMINER"
                explanation=" ; ".join(reasons)
            elif reasons:
                outcome,motif=ABNORMAL,"BLOCAGE_SUR_DONNEES_COMPATIBLES_OU_LIMITATION"
                anomaly=True
                explanation=" ; ".join(reasons)
                if fields:
                    explanation+=" Champs Atlas modifiés : "+", ".join(sorted(fields))+"."
            else:
                outcome,motif=UNKNOWN,"NON_REPRISE_SANS_MOTIF"
                anomaly=True
                explanation="Aucune reprise opérationnelle et aucun motif de réexamen spécifique ne sont enregistrés pour ce travail."
        old_refs,new_refs=references("before",key),references("after",key)
        old_entries=[bs[ref] for ref in old_refs if ref in bs]
        new_entries=[as_[ref] for ref in new_refs if ref in as_]
        matched_refs={s["entry_ref"] for old in old_entries
                      for s in new_sage_identity.get(canonical(sage_content(old)),[])}
        competing_reservations=[r for r in a["all_selected_reservations"]
                                if r["business_key"]!=key and matched_refs.intersection(r["entries"])]
        competing_allocations=[r for r in a["all_selected_manual_allocations"]
                               if r["business_key"]!=key and r["entry_ref"] in matched_refs]
        author_id=od.get("actor_id")
        author=users.get(author_id,{}).get("username",od.get("actor",""))
        date=od.get("validated_at") or od.get("updated_at")
        dep=deps.get(inventory["project_code"],{})
        control_keys={inventory["control_key"]}
        control_keys.update(c["control_key"] for c in bc[key])
        control_keys.update(s["control_key"] for s in old_entries+new_entries)
        def context(controls,selected_control_keys):
            result={}
            for control_key in sorted(selected_control_keys):
                control=controls.get(control_key)
                if control:
                    data=control.get("current_data") or control["data"]
                    result[control_key]={f:data.get(f) for f in (
                        "identity","state","accounted_total","confirmed_sent_total","sage_total","gap",
                        "reasons","accounted_reasons","sage_count","atlas_count","auto_validated")}
            return result
        label={"VALIDATION":"Validation manuelle collective" if old_record.get("line_id") in collective_lines else "Validation manuelle individuelle",
               "BROUILLON":"Brouillon modifié", "CORRECTION":"Correction de montant", "LIEN_INVENTAIRE":"Rapprochement d'inventaire"}[kind]
        if kind=="LIEN_INVENTAIRE" and inventory["data"].get("bap_status")=="Comptabilisé" and inventory["sage_missing_mask"]:
            label="Confirmation Comptabilisé incomplet"
        records.append({
            "identifiant_travail":f"{kind}:{b['campaign']['id']}:{old_record['id']}",
            "famille":kind,"departement":dep.get("consolidated",""),"pole":dep.get("pole",""),
            "projet":inventory["project_code"],"cle_metier":key,"identifiant_atlas":inventory["source_id"],
            "reference_sage":" / ".join(sorted({s["document"] for s in old_entries})),
            "references_sage_techniques_avant":" / ".join(old_refs),"references_sage_techniques_apres":" / ".join(new_refs),
            "bap":inventory["data"].get("display_bap",""),"type_validation":label,
            "auteur_initial":author,"date_validation_initiale":date,
            "statut_source_avant":inventory["data"].get("bap_status"),
            "statut_source_apres":target["data"].get("bap_status") if present else "ABSENT",
            "statut_avant":od.get("state", "ACTIF" if od.get("active") else "INACTIF"),
            "statut_apres":nd.get("state", "ACTIF" if nd.get("active") else "NON_REPRIS"),
            "decision_courante_apres":nd.get("current",nd.get("active",False)) if present else False,
            "montant_atlas_avant":inventory["data"].get("total_project_charges"),
            "montant_atlas_apres":target["data"].get("total_project_charges") if present else None,
            "montant_sage_atlas_avant":inventory["data"].get("total_sage_charges"),
            "montant_sage_atlas_apres":target["data"].get("total_sage_charges") if present else None,
            "montant_sage_avant":str(sum((amount(s["amount"]) or Decimal(0) for s in old_entries),Decimal(0))) if old_entries else None,
            "montant_sage_apres":str(sum((amount(s["amount"]) or Decimal(0) for s in new_entries),Decimal(0))) if new_entries else None,
            "montant_retenu_avant":old_amount,"montant_retenu_apres":new_amount if carry else None,
            "resultat_reprise":outcome,"motif_principal":motif,"motif_precis":explanation,
            "indicateur_anomalie":anomaly,"perte_tracabilite":not history_ok,
            "anomalie_provenance_courante":any(
                any(word in issue for word in ("actor", "auteur", "date", "validated_at", "origine", "comment")) for issue in trace),
            "auteur_apres":users.get(nd.get("actor_id"),{}).get("username",nd.get("actor","")),
            "date_apres":nd.get("validated_at") or nd.get("updated_at"),
            "historique_origine_conserve":history_ok,
            "champs_atlas_modifies":canonical(fields),"differences_sage":canonical(proof_delta),
            "champs_jdd_modifies":canonical(jdd_fields),
            "controles_avant":canonical(context(bg,control_keys)),"controles_apres":canonical(context(ag,control_keys)),
            "affectations_concurrentes_apres":canonical({"contributions":competing_reservations,"parts_manuelles":competing_allocations}),
            "evenements_reprise":" / ".join(str(e["id"])+":"+e["kind"] for e in actions[key]),
        })
    assert len({r["identifiant_travail"] for r in records})==len(records)
    counts=Counter(r["resultat_reprise"] for r in records)
    validations=[r for r in records if r["famille"]=="VALIDATION"]
    vc=Counter(r["resultat_reprise"] for r in validations)
    assert sum(vc.values())==len(validations)
    assert sum(counts.values())==len(records)
    anomalies=[r for r in records if r["indicateur_anomalie"] or r["perte_tracabilite"]]
    csvfile(OUT / "effectif.csv",records)
    csvfile(OUT / "anomalies-effectives.csv",anomalies,list(records[0]))
    save("classified.json",records)
    save("classified-summary.json",{"all":counts,"validations":vc,"units":len(records),"anomalies":len(anomalies)})
    write_markdown(records,b,a,verification)
    print(json.dumps({"all":counts,"validations":vc,"units":len(records),"anomalies":len(anomalies),
                      "motifs":Counter(r["motif_principal"] for r in records)},ensure_ascii=False),flush=True)


def write_markdown(records,b,a,verification):
    validations=[r for r in records if r["famille"]=="VALIDATION"]
    vc=Counter(r["resultat_reprise"] for r in validations)
    carried=vc[IDENTICAL]+vc[UPDATED]
    n=len(validations)
    anomalies=[r for r in records if r["indicateur_anomalie"] or r["perte_tracabilite"]]
    verdict="NO GO" if anomalies else "GO SOUS CONDITIONS" if vc[JUSTIFIED] else "GO"
    status=load("status.json")
    preflight=load("preflight.json")
    meta=a["campaign"]["metadata"]
    duration=(datetime.fromisoformat(status["job"]["finished_at"])-datetime.fromisoformat(status["job"]["created_at"])).total_seconds()
    auto_after=sum(r["n"] for r in a["totals"]["reviews"] if r["source"]=="AUTO" and r["state"]=="VALIDATED" and r["current"]=="true")
    summary=table(["Indicateur — validations manuelles", "Nombre"],[
        ["Validations utilisateurs avant import",n],
        *[[LABELS[k],vc[k]] for k in (IDENTICAL,UPDATED,CONFIRMED,JUSTIFIED,ABNORMAL,UNKNOWN,INCORRECT)],
        ["Taux de reprise opérationnelle",f"{100*carried/n:.2f} % ({carried}/{n})"],
        ["Continuité fonctionnelle",f"{100*(carried+vc[CONFIRMED])/n:.2f} % ({carried+vc[CONFIRMED]}/{n})"],
        ["Pertes de traçabilité parmi les validations",sum(r["perte_tracabilite"] for r in validations)],
        ["Anomalies de provenance dans la décision courante",sum(r["anomalie_provenance_courante"] for r in validations)],
    ])
    types=sorted({r["type_validation"] for r in records})
    by_type=table(["Type de travail","Avant","Identique","Actualisé","Confirmé sources","Non repris justifié","Anormal / inexpliqué / incorrect"],
        [[t,len([r for r in records if r["type_validation"]==t]),
          *[sum(r["type_validation"]==t and r["resultat_reprise"]==s for r in records) for s in (IDENTICAL,UPDATED,CONFIRMED,JUSTIFIED)],
          sum(r["type_validation"]==t and r["indicateur_anomalie"] for r in records)] for t in types])
    non=[r for r in records if r["resultat_reprise"] not in {IDENTICAL,UPDATED,CONFIRMED}]
    by_reason=table(["Motif principal exclusif","Validations","Autres travaux","Total"],
        [[motif,sum(r["motif_principal"]==motif and r["famille"]=="VALIDATION" for r in non),
          sum(r["motif_principal"]==motif and r["famille"]!="VALIDATION" for r in non),count]
         for motif,count in sorted(Counter(r["motif_principal"] for r in non).items())])
    def breakdown(field):
        return table([field.capitalize(),"Validations avant","Reprises","Confirmées sources","Non reprises","Autres travaux non repris"],
            [[value,sum(r[field]==value and r["famille"]=="VALIDATION" for r in records),
              sum(r[field]==value and r["famille"]=="VALIDATION" and r["resultat_reprise"] in {IDENTICAL,UPDATED} for r in records),
              sum(r[field]==value and r["famille"]=="VALIDATION" and r["resultat_reprise"]==CONFIRMED for r in records),
              sum(r[field]==value and r["famille"]=="VALIDATION" for r in non),
              sum(r[field]==value and r["famille"]!="VALIDATION" for r in non)] for value in sorted({r[field] for r in records})])
    sample=[]
    signatures=set()
    for r in sorted(non,key=lambda r:(not r["indicateur_anomalie"],r["motif_principal"],r["cle_metier"])):
        sig=(r["motif_principal"],r["famille"])
        if sig not in signatures:
            sample.append(r)
            signatures.add(sig)
        if len(sample)>=8:
            break
    examples=table(["Clé Atlas","Travail","Montant initial EUR","Résultat","Motif précis"],
        [[r["cle_metier"],r["type_validation"],r["montant_retenu_avant"],LABELS[r["resultat_reprise"]],r["motif_precis"]] for r in sample]) if sample else "Aucune non-reprise observée."
    history=table(["Famille historique protégée","Objets antérieurs","Comparaison SHA-256 avant/après"],
        [[k,v["count"],"Identique" if v==a["history"][k] else "DIFFÉRENT"] for k,v in b["history"].items()])
    risk=[r for r in validations if r["resultat_reprise"] not in {IDENTICAL,UPDATED,CONFIRMED}]
    risk_net=sum((amount(r["montant_retenu_avant"]) or Decimal(0) for r in risk),Decimal(0))
    risk_abs=sum((abs(amount(r["montant_retenu_avant"]) or Decimal(0)) for r in risk),Decimal(0))
    keys={r["cle_metier"] for r in records}
    text=f"""# Simulation pré-PROD des reprises — campagne fournie le 23/12/2026

**Recommandation : {verdict}.** Résultats de l'import réel local, une tentative complète avec publication finale.

{summary}

## Périmètre et comptage

Le dump du 22/12 contient la campagne publiée **{b['campaign']['name']}** (id {b['campaign']['id']}).
Les **{n} validations manuelles** sont toutes courantes avant import. Les {sum(r['famille']=='BROUILLON' for r in records)} brouillons modifiés, {len(b['adjustments'])} corrections de montant et {len(b['links'])} liens d'inventaire sont comptés séparément : **{len(records)} unités de travail sur {len(keys)} clés Atlas distinctes**.
Une unité est une décision de ligne, une correction ou un lien ; une même ligne peut porter plusieurs unités. Les totaux de validations n'additionnent jamais ces objets. Les membres des opérations collectives sont comptés par décision de ligne ; l'opération collective n'est pas ajoutée une seconde fois.
Les 12 162 validations automatiques initiales sont exclues de ce dénominateur. Aucun refus actif, arbitrage manuel de contrôle multiple ou ODS généré utilisateur n'est présent ; les anciennes archives, y compris les refus et brouillons historiques, restent contrôlées séparément.
La campagne cible comporte {auto_after:,} validations automatiques actives, également exclues du taux de reprise du travail utilisateur.

{by_type}

Le taux de reprise mesure les validations manuelles opérationnelles conservées avec décision/provenance. La continuité ajoute les décisions effectivement confirmées par les nouvelles sources. Une simple auto-validation ou un ancien état VALIDATED devenu obsolète ne compte pas comme reprise.

## Import et isolation

- Dump : `data/outputs/rappro_sage_atlas_prod_22122026_avant_campagne_22122026.dump`.
- JSONL : `data/outputs/campagne_23122026.jsonl`, {status['job']['source_size']:,} octets ; SHA-256 `{verification['jsonl_sha256']}`.
- SHA-256 du dump : `{verification['dump_sha256']}`.
- Nom **interne au fichier** : `{meta.get('name')}` ; génération UTC `{meta.get('generated_at')}` (23/12 à 00 h 25, heure de Paris). Le fichier a été utilisé sans modification ; le nom interne du 22/12 n'a pas été corrigé.
- Code : branche de travail actuelle, commit `{preflight['git_head']}` ; aucun fichier métier modifié. Aucune migration en attente.
- PostgreSQL 18 local : conteneur `equinoxe-simulation-23122026`, port `127.0.0.1:55453`, base témoin `simulation_before`, copie d'import `simulation_work`. Dump monté en lecture seule. Stockages imports/exports/temporaire sous `.work_app/simulation-preprod-23122026` ; aucun stockage distant utilisé.
- Job `{status['job']['id']}`, état `{verification['state']}`, **{verification['attempts']} tentative**, campagne publiée id {a['campaign']['id']}, précédente {verification['previous']}. Parcours réel `run_matching_job` → staging PostgreSQL → `import_campaign` → contrôles et reprises → publication atomique. Aucune fonction métier de reprise appelée séparément.
- Inventaire présent : {b['totals']['inventory_present']:,} → {a['totals']['inventory_present']:,} lignes Atlas ; SAGE : {b['totals']['sage']:,} → {a['totals']['sage']:,} écritures.
- Durée locale du job, dépôt du fichier compris : {duration/60:.1f} minutes ; publication atomique : {status['job']['checkpoint'].get('publication_seconds', 'non mesurée')} secondes. Conteneur limité à 4 CPU / 6 Go de RAM ; cette observation locale ne prédit pas la durée en PROD.

## Non-reprises

{by_reason}

Chaque travail a un seul motif principal dans ce tableau ; le CSV conserve les motifs complémentaires, champs modifiés et preuves Sage détaillées. Une absence dans le JSONL prouve l'absence de cible opérationnelle ; elle ne permet pas, à elle seule, de distinguer suppression dans Atlas et exclusion amont par le filtre annuel. Une modification de nature de dépense Sage ne doit pas être présentée comme une disparition d'écriture.

### Ventilation par département

{breakdown('departement')}

### Ventilation par projet

{breakdown('projet')}

### Exemples réels

{examples}

## Traçabilité et contrôles ciblés

{history}

Les empreintes couvrent le contenu complet de chaque objet antérieur, pas seulement son nombre. Les nouvelles preuves/événements sont exclus de la comparaison par borne d'identifiant ou liste exacte des clés initiales.
Les décisions reprises sont comparées sur l'auteur, la date de validation, l'origine, les valeurs KEEP/SET/CLEAR, le commentaire, le montant et les preuves. Les parts des liens sont comparées sur contenu Sage et montant, indépendamment des PK et références techniques de fichier. Une nouvelle date technique de correction/lien n'est admise que si un événement CARRY relie explicitement l'objet d'origine dont la date est conservée.
La relecture `review.is_current` dans la base témoin confirme que les 755 validations manuelles initiales sont toutes actives avec le code de la simulation ; les 759 photographies de décisions suivies concordent avec leur état réel avant import.
La fraîcheur a été relue avec le vrai `review.is_current` après publication pour {len(verification['live'])} lignes concernées : {len(verification['discrepancies'])} incohérence(s) entre photographie et état réel. Les {len(verification['links'])} liens actifs cibles ont aussi été contrôlés. Le SHA-256 du JSONL original est inchangé.
Les lectures d'analyse utilisent des transactions PostgreSQL en lecture seule. Aucune suite complète ni benchmark n'a été exécuté ; les vérifications portent sur l'import effectif, la comparaison exhaustive et la cohérence des totaux.

## Causes techniques et suites

Les reprises de décisions standard et leurs contrôles de droits, preuves et capacité sont dans `app-suivi-reconciliation/reconciliation/intercampaign.py:carry_decisions`. Les champs Atlas et politiques comparés sont dans `carry_compatibility.py:compatibility`. Les corrections et confirmations d'inventaire historiques passent aussi par `business_carry.py:_carry_legacy_actions`. Les changements de contexte collectif sont contrôlés par `multiple_import.py:finalize_controls`. Les lignes absentes sont conservées historiquement par `campaigns.py:add_absences` et ne reçoivent pas de reprise active sans cible présente.

Les anomalies éventuelles sont isolées dans `anomalies-reprises-intercampagnes.csv`. Aucun correctif métier n'a été appliqué. Le classement d'une non-reprise n'est pas fondé sur le seul fait que le code la refuse : les variations Atlas et les différences des preuves Sage sont jointes individuellement au CSV.

## Conclusion opérationnelle

**{verdict}.** Sur {n} validations manuelles, **{carried} sont reprises**, **{vc[CONFIRMED]} sont confirmées par les sources** et **{len(risk)} ne sont pas reprises conformément**. Ces dernières représentent {risk_net:,.2f} EUR signés, {risk_abs:,.2f} EUR en valeur absolue ; ce volume concerne les décisions, sans ajouter corrections/liens qui pourraient porter les mêmes montants.
Sur tous les types de travaux, {len(anomalies)} anomalie(s) ou perte(s) de traçabilité sont recensées. Les non-reprises justifiées nécessitent une prise en charge opérationnelle et ne constituent pas une autorisation de réactivation automatique.

Livrables : `simulation-reprises-intercampagnes.csv` ({len(records)} lignes de données), `anomalies-reprises-intercampagnes.csv` ({len(anomalies)} lignes de données). Captures brutes, empreintes et journaux : `.work_app/simulation-preprod-23122026/`.
"""
    (OUT / "rapport-effectif.md").write_text(text,encoding="utf-8")


if __name__=="__main__":
    main()
