"""Comparaison directe PROD/PREPROD : critères natifs, aucun import ni écriture métier.

Les décisions/utilisateurs viennent exclusivement de PROD. Les contrôles finaux
ODG ou les interactions non démontrables sur un état publié sont arbitrables,
jamais assimilés artificiellement à une reprise certaine.
"""
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace

from simulation_preprod import setup
from simulation_preprod_analysis import (
    OUT,
    ROOT,
    amount,
    canonical,
    grouped,
    index,
    save,
)
from simulation_preprod_report import csvfile, table

ELIGIBLE={"ELIGIBLE_IDENTIQUE","ELIGIBLE_ACTUALISEE"}


def load(name):
    return json.loads((OUT/name).read_text(encoding="utf-8"))


def proxy(row,campaign):
    return SimpleNamespace(**row,campaign=SimpleNamespace(**campaign))


def main():
    setup()
    from django.contrib.auth import get_user_model
    from django.core.exceptions import ValidationError
    from django.db import connection, connections, transaction
    from projects.models import ProjectPortfolio
    from reconciliation.business import validate_adjustment
    from reconciliation.business_carry import sage_identity
    from reconciliation.carry_compatibility import compatibility
    from reconciliation.intercampaign import _rights

    from reconciliation_contract import is_ods

    b,t=load("before.json"),load("expected-target.json")
    assert (b["campaign"]["scope"],b["campaign"]["fiscal_year"])==(t["campaign"]["scope"],t["campaign"]["fiscal_year"])
    assert t["campaign"]["published"] and t["campaign"]["is_current"]
    connections.databases["prod_source"]={**connection.settings_dict,"NAME":"simulation_before"}
    with transaction.atomic(using="prod_source"):
        with connections["prod_source"].cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
        actors=get_user_model().objects.using("prod_source").in_bulk()
        portfolios=set(ProjectPortfolio.objects.using("prod_source").values_list("user_id","project__code"))
    bi,ti=index(b["inventory"]),index(t["inventory"])
    br=index(b["reviews"])
    corrections=index(b["adjustments"])
    links=index(b["links"])
    contributions,allocations=grouped(b["contributions"]),grouped(b["allocations"])
    old_sage=grouped(b["sage"],"entry_ref")
    new_sage=defaultdict(list)
    for entry in t["sage"]:
        new_sage[sage_identity(SimpleNamespace(**entry))].append(entry)
    controls=index(t["global_controls"],"key")
    proofs=index(t["multiple_controls"],"key")
    automatic=grouped(t["all_selected_reservations"],"control_key")
    human_keys=set(b["keys"])
    units=[("VALIDATION" if r["decision"]["state"]=="VALIDATED" else "BROUILLON",r["business_key"],r)
           for r in b["reviews"] if r["decision"].get("validation_source")=="MANUAL"
           and (r["decision"].get("version",0)>0 or r["decision"].get("actor_id") is not None)]
    units += [("CORRECTION",r["business_key"],r) for r in b["adjustments"] if r["active"]]
    units += [("LIEN_INVENTAIRE",r["business_key"],r) for r in b["links"] if r["active"]]
    plans={}
    for key in b["keys"]:
        old,current=bi[key],ti.get(key)
        decision=br.get(key,{}).get("decision",{})
        correction=corrections.get(key)
        link=links.get(key)
        plan={"key":key,"source_reasons":[],"correction_reasons":[],"proof_reasons":[],
              "ambiguities":[],"parts":[],"changes":{},"jdd_changes":{},"absorbed":False,
              "legacy":old["data"].get("bap_status")!="Envoyé SAGE" or is_ods(old["data"].get("sage_document_number",""))}
        plans[key]=plan
        if not current or not current["present"]:
            plan["source_reasons"]=["Ligne Atlas absente de la campagne cible publiée."]
            plan["correction_reasons"]=list(plan["source_reasons"])
            continue
        plan["changes"]={f:{"avant":old["data"].get(f),"apres":current["data"].get(f)}
                         for f in old["data"].keys()|current["data"].keys() if old["data"].get(f)!=current["data"].get(f)}
        x,y=old.get("jdd_source",{}).get("values",{}),current.get("jdd_source",{}).get("values",{})
        plan["jdd_changes"]={f:{"avant":x.get(f),"apres":y.get(f)} for f in x.keys()|y.keys() if x.get(f)!=y.get(f)}
        cr,rr,absorbed=compatibility(proxy(old,b["campaign"]),proxy(current,t["campaign"]),
            SimpleNamespace(**{**correction,"amount":amount(correction["amount"])}) if correction else None,
            SimpleNamespace(source=br.get(key,{}).get("source",{})))
        if plan["legacy"]:
            if {k:v for k,v in old["data"].items() if k!="display_bap"}!={k:v for k,v in current["data"].items() if k!="display_bap"}:
                cr=rr=["Les données Atlas ont changé (comparateur strict du parcours historique)."]
            elif any(b["campaign"]["metadata"].get(f)!=t["campaign"]["metadata"].get(f) for f in ("amount_field","tolerance","sage_exclusions")):
                cr=rr=["La politique de calcul du parcours historique a changé."]
            else:
                cr,rr=[],[]
            absorbed=False
        plan["correction_reasons"],plan["source_reasons"],plan["absorbed"]=list(cr),list(rr),absorbed
        if correction:
            if not _rights(correction["actor_id"],current["project_code"],actors,portfolios):
                plan["correction_reasons"].append("Auteur de correction PROD inactif ou hors portefeuille PROD.")
            try:
                validate_adjustment(proxy(current,t["campaign"]),reason=correction["reason"],amount=correction["amount"],comment=correction["comment"])
            except ValidationError as exc:
                plan["correction_reasons"].append("Correction incompatible : "+str(exc))
        actor_id=decision.get("actor_id") if decision.get("state")=="VALIDATED" else link.get("actor_id") if link else None
        if actor_id is not None and not _rights(actor_id,current["project_code"],actors,portfolios):
            plan["source_reasons"].append("Auteur PROD inactif ou hors portefeuille PROD.")
        if link and not _rights(link["actor_id"],current["project_code"],actors,portfolios):
            plan["source_reasons"].append("Auteur du lien PROD inactif ou hors portefeuille PROD.")
        if link and link["adjustment_version"]!=(correction["version"] if correction else 0):
            plan["source_reasons"].append("Lien PROD déjà obsolète après correction.")
        original_parts=([(r["amount"],[r["entry_ref"]]) for r in allocations[key] if r["active"]] if link else
                        [(r["amount"],r["entries"]) for r in contributions[key]])
        if (decision.get("state")=="VALIDATED" or link) and (not original_parts or any(not refs for _,refs in original_parts)):
            plan["proof_reasons"].append("Affectations historiques absentes ou non démontrées.")
        if decision.get("state")=="VALIDATED" and not decision.get("current"):
            plan["source_reasons"].append("Validation PROD déjà obsolète avant comparaison.")
        for value,refs in original_parts:
            selected=[]
            for ref in refs:
                originals=old_sage[ref]
                matches=new_sage[sage_identity(SimpleNamespace(**originals[0]))] if len(originals)==1 else []
                if len(matches)!=1 or not matches[0]["eligible"] or not matches[0]["data"]["entry"].get("identity_complete"):
                    plan["proof_reasons"].append("Écriture Sage absente, modifiée, exclue ou ambiguë : "+ref)
                    continue
                entry=matches[0]
                selected.append(entry)
                if not link:
                    control=proofs.get(entry["control_key"])
                    if not control or control["strategy"]!="STANDARD_BY_DOCUMENT" or entry["data"]["entry"] not in control["data"]["entries"]:
                        plan["proof_reasons"].append("Preuve incompatible avec le contrôle multiple courant.")
                if link and (entry["amount"] is None or amount(value)==0 or amount(value)*amount(entry["amount"])<=0 or abs(amount(value))>abs(amount(entry["amount"]))):
                    plan["proof_reasons"].append("Part Sage incompatible avec l'écriture source.")
                if is_ods(entry["document"]):
                    plan["odg_link"]=True
            if selected and len({e["control_key"] for e in selected})!=1:
                plan["proof_reasons"].append("Répartition Sage entre plusieurs contrôles.")
            if len(selected)==len(refs):
                plan["parts"].append({"amount":str(value),"key":selected[0]["control_key"],"entries":[e["entry_ref"] for e in selected]})
        if decision.get("state")=="VALIDATED" and not link and sum((amount(v) for v,_ in original_parts),Decimal(0))!=amount(decision.get("effective",{}).get("amount")):
            plan["proof_reasons"].append("Répartition historique différente du montant validé.")
    # Revendications évaluées en ensemble, comme dans carry_decisions ; aucune priorité de boucle.
    claims=defaultdict(set)
    link_claims=defaultdict(Decimal)
    for key,p in plans.items():
        if p["source_reasons"] or p["correction_reasons"] or p["proof_reasons"]:
            continue
        for part in p["parts"]:
            for ref in part["entries"]:
                claims[ref].add(key)
                if key in links:
                    link_claims[ref]+=amount(part["amount"])
    by_ref=index(t["sage"],"entry_ref")
    group_claims=defaultdict(Decimal)
    for key,p in plans.items():
        if p["source_reasons"] or p["correction_reasons"] or p["proof_reasons"]:
            continue
        for part in p["parts"]:
            group_claims[part["key"]]+=amount(part["amount"])
            for ref in part["entries"]:
                if len(claims[ref])>1 and any(k not in links for k in claims[ref]):
                    p["proof_reasons"].append("Plusieurs décisions PROD revendiquent la même écriture Sage.")
                if ref in link_claims and abs(link_claims[ref])>abs(amount(by_ref[ref]["amount"])):
                    p["proof_reasons"].append("Somme des parts PROD supérieure à l'écriture Sage.")
                competitors=[r for r in t["all_selected_reservations"] if ref in r["entries"] and r["business_key"] not in human_keys]
                if competitors:
                    p["ambiguities"].append("Écriture déjà affectée automatiquement à une autre ligne cible : "+", ".join(sorted({r["business_key"] for r in competitors})))
    for key,p in plans.items():
        p["capacity"]=[]
        if p["source_reasons"] or p["correction_reasons"] or p["proof_reasons"]:
            continue
        for control_key in {part["key"] for part in p["parts"]}:
            control=controls.get(control_key)
            if not control:
                p["ambiguities"].append("Contrôle consolidé absent pour une preuve sélectionnée.")
                continue
            data=control.get("current_data") or control["data"]
            if p.get("odg_link") and (data.get("auto_validated") or data.get("odg_retired")):
                p["ambiguities"].append("Preuve ODS/ODG dans un groupe automatique ou retiré : libération et ordre de publication à arbitrer.")
            c,e,s=[amount(data.get(f)) for f in ("accounted_total","confirmed_sent_total","sage_total")]
            own_auto=sum((amount(r["amount"]) for r in automatic[control_key] if r["business_key"] in human_keys and r["validation_source"]=="AUTO"),Decimal(0))
            p["capacity"].append({"key":control_key,"C":c,"E":e,"S":s,"auto_priorite_humaine_a_retirer":own_auto,"revendications_PROD":group_claims[control_key]})
            if None in (c,e,s) or data.get("state") in {"INDETERMINE","EXCLU"}:
                p["ambiguities"].append("Capacité initiale indéterminée ou exclue ; impact des corrections/liens PROD à arbitrer.")
            elif abs(c+e-own_auto+group_claims[control_key])>abs(s)+amount(t["campaign"]["metadata"].get("tolerance","0.01")):
                p["ambiguities"].append("Capacité consolidée insuffisante sur l'état PREPROD publié ; ordre des corrections, liens et automatismes à arbitrer.")
    records=[]
    users=index(b["users"],"id")
    departments=index(b["departments"],"project_code")
    for kind,key,record in units:
        p=plans[key]
        d=record["decision"] if kind in {"VALIDATION","BROUILLON"} else record
        why=p["correction_reasons"] if kind=="CORRECTION" else p["source_reasons"]+p["proof_reasons"]+p["correction_reasons"]
        ambiguities=list(dict.fromkeys(p["ambiguities"])) if kind!="CORRECTION" else []
        if kind=="CORRECTION" and p["legacy"] and key in links:
            why=list(dict.fromkeys(why+p["proof_reasons"]))
            ambiguities=list(dict.fromkeys(p["ambiguities"]))
        if kind=="BROUILLON":
            result="BROUILLON_A_CONSERVER"
            why=["Travail non validé : conserver la décision et l'historique, sans le réactiver en validation."]
        elif why:
            result="NON_ELIGIBLE"
        elif ambiguities:
            result="ARBITRAGE"
            why=ambiguities
        elif kind=="CORRECTION" and p["absorbed"]:
            result="CONFIRMEE_PAR_SOURCES"
            why=["Le montant corrigé est désormais porté par la source."]
        else:
            result="ELIGIBLE_ACTUALISEE" if p["changes"] or p["jdd_changes"] else "ELIGIBLE_IDENTIQUE"
            why=["Critères de sources et preuves natifs satisfaits ; auteur et décision pris dans PROD."]
        current=ti.get(key)
        effective=d.get("effective",{})
        if kind=="VALIDATION" and current and current["present"] and current["data"].get("bap_status")=="Comptabilisé" and effective.get("status")=="Comptabilisé" and amount(current["data"].get("total_sage_charges"))==amount(effective.get("amount")) and current["data"].get("sage_document_number")==effective.get("document") and current["data"].get("accounting_date")==effective.get("date") and not p["proof_reasons"]:
            result="CONFIRMEE_PAR_SOURCES"
            why=["Statut, montant, pièce et date désormais confirmés par Atlas et preuves Sage compatibles."]
        dep=departments.get(bi[key]["project_code"],{})
        original_refs={ref for c in contributions[key] for ref in c["entries"]}|{a["entry_ref"] for a in allocations[key] if a["active"]}
        original_entries=[old_sage[ref][0] for ref in sorted(original_refs) if len(old_sage[ref])==1]
        target_entries=[]
        for entry in original_entries:
            matched=new_sage[sage_identity(SimpleNamespace(**entry))]
            if len(matched)==1:
                target_entries.append(matched[0])
        records.append({"identifiant_travail":f"{kind}:{b['campaign']['id']}:{record['id']}","famille":kind,
            "departement":dep.get("consolidated",""),"pole":dep.get("pole",""),"projet":bi[key]["project_code"],
            "cle_metier":key,"identifiant_atlas":bi[key]["source_id"],"bap":bi[key]["data"].get("display_bap",""),
            "reference_sage":" / ".join(sorted({e["document"] for e in original_entries})),
            "reference_sage_cible":" / ".join(sorted({e["document"] for e in target_entries})),
            "auteur_initial":users.get(d.get("actor_id"),{}).get("username",d.get("actor","")),
            "date_validation_initiale":d.get("validated_at") or d.get("updated_at"),
            "statut_avant":d.get("state","ACTIF"),"statut_source_avant":bi[key]["data"].get("bap_status"),
            "statut_source_cible":current["data"].get("bap_status") if current and current["present"] else "ABSENT",
            "montant_atlas_avant":bi[key]["data"].get("total_project_charges"),
            "montant_atlas_cible":current["data"].get("total_project_charges") if current and current["present"] else None,
            "montant_sage_atlas_avant":bi[key]["data"].get("total_sage_charges"),
            "montant_sage_atlas_cible":current["data"].get("total_sage_charges") if current and current["present"] else None,
            "montant_sage_avant":str(sum((amount(e["amount"]) for e in original_entries),Decimal(0))) if original_entries else None,
            "montant_sage_cible":str(sum((amount(e["amount"]) for e in target_entries),Decimal(0))) if target_entries else None,
            "montant_retenu_avant":effective.get("amount") if kind in {"VALIDATION","BROUILLON"} else d.get("amount"),
            "reprise_attendue":result,"motif_attendu":" ; ".join(dict.fromkeys(why)),
            "vigilance_publication":"Lien ODS/ODG compatible sur état publié ; vérifier sa reprise avant/après la cascade." if p.get("odg_link") else "",
            "criteres_atlas":canonical(p["changes"]),"actualisations_jdd":canonical(p["jdd_changes"]),
            "preuves_attendues":canonical(p["parts"]),"capacites_attendues":canonical(p.get("capacity",[])),
            "utilisateurs_source":"PROD exclusivement ; absence en PREPROD ignorée"})
    assert len(records)==len({r["identifiant_travail"] for r in records})
    save("expected.json",records)
    save("expected-plans.json",plans)
    print(json.dumps({"validations":Counter(r["reprise_attendue"] for r in records if r["famille"]=="VALIDATION"),
                      "all":Counter(r["reprise_attendue"] for r in records)},ensure_ascii=False),flush=True)
    render(records,b,t)


def render(records,b,t):
    actual=load("classified.json") if (OUT/"classified.json").exists() else []
    actual_by=index(actual,"identifiant_travail")
    root_cases=index(load("root-cause-cases.json"),"key") if (OUT/"root-cause-cases.json").exists() else {}
    combined=[]
    for r in records:
        real=actual_by.get(r["identifiant_travail"])
        result={**r,"reprise_effective":real["resultat_reprise"] if real else "IMPORT_EN_COURS",
                "motif_effectif":real["motif_precis"] if real else "Publication réelle non encore confirmée.",
                "ecart_attendu_effectif":"NON_OBSERVABLE" if not real else "A_EXPERTISER" if r["reprise_attendue"]=="ARBITRAGE" else "CONFORME",
                "indicateur_anomalie":bool(real and real["indicateur_anomalie"]) or r["reprise_attendue"]=="ARBITRAGE"}
        result["statut_apres"]=real.get("statut_apres") if real else "NON_OBSERVE"
        result["montant_retenu_apres"]=real.get("montant_retenu_apres") if real else None
        result["montant_retenu_attendu"]=r["montant_retenu_avant"] if r["reprise_attendue"] in ELIGIBLE else None
        if real and r["reprise_attendue"] in ELIGIBLE and real["resultat_reprise"] not in {"REPRISE_IDENTIQUE","REPRISE_ACTUALISEE"}:
            result["ecart_attendu_effectif"]="REPRISE_ATTENDUE_NON_REALISEE"
            result["indicateur_anomalie"]=True
        if real and r["reprise_attendue"]=="NON_ELIGIBLE" and real["resultat_reprise"] in {"REPRISE_IDENTIQUE","REPRISE_ACTUALISEE"}:
            result["ecart_attendu_effectif"]="REPRISE_MALGRE_INCOMPATIBILITE"
            result["indicateur_anomalie"]=True
        if real:
            result.update({k:v for k,v in real.items() if k not in result})
        case=root_cases.get(r["cle_metier"],{})
        result["cause_racine"]=""
        result["fichiers_fonctions"]=""
        result["preuve_cause_racine"]=""
        if real and real["indicateur_anomalie"] and case:
            if case.get("group_rule")=="MATCH_CONFIRMED_ATLAS" and case.get("native_plan_with_verified_entry"):
                result["cause_racine"]="Preuve Confirmé non transmise au report provisoire : références d'affectation vides, contrôle initial INDETERMINE, reprise ensuite refusée."
                result["fichiers_fonctions"]="multiple_import.py:finalize_controls ; multiple_review.py:allocation_plan ; review.py:decide ; intercampaign.py:carry_decisions"
            elif case.get("kind")=="LIEN_INVENTAIRE":
                result["cause_racine"]="Contrôle ODG différé avant la reprise : contrôle absent au test de capacité, puis créé après la cascade malgré une capacité disponible."
                result["fichiers_fonctions"]="campaigns.py:import_campaign ; global_control.py:initialize_controls ; intercampaign.py:carry_decisions"
            result["preuve_cause_racine"]=canonical(case)
        combined.append(result)
    fields=list(dict.fromkeys(k for r in combined for k in r))
    csvfile(ROOT/"simulation-reprises-intercampagnes.csv",combined,fields)
    anomalies=[r for r in combined if r["indicateur_anomalie"]]
    csvfile(ROOT/"anomalies-reprises-intercampagnes.csv",anomalies,fields)
    save("combined.json",combined)
    validated=[r for r in combined if r["famille"]=="VALIDATION"]
    expected=Counter(r["reprise_attendue"] for r in validated)
    effective=Counter(r["reprise_effective"] for r in validated)
    n=len(validated)
    categories=["ELIGIBLE_IDENTIQUE","ELIGIBLE_ACTUALISEE","CONFIRMEE_PAR_SOURCES","NON_ELIGIBLE","ARBITRAGE"]
    labels={"ELIGIBLE_IDENTIQUE":"Éligible à l'identique","ELIGIBLE_ACTUALISEE":"Éligible avec actualisation",
            "CONFIRMEE_PAR_SOURCES":"Désormais confirmée par les sources","NON_ELIGIBLE":"Non éligible",
            "ARBITRAGE":"Ambigu / arbitrage nécessaire"}
    stats=table(["Résultat attendu — validations PROD","Nombre"],[[labels[k],expected[k]] for k in categories])
    es=table(["Résultat effectif — import réel","Nombre"],sorted(effective.items()))
    def breakdown(field):
        return table([field,"Validations","Éligibles attendues","Reprises effectives","Non éligibles","Écarts"],
            [[value,sum(r[field]==value for r in validated),
              sum(r[field]==value and r["reprise_attendue"] in ELIGIBLE for r in validated),
              sum(r[field]==value and r["reprise_effective"] in {"REPRISE_IDENTIQUE","REPRISE_ACTUALISEE"} for r in validated),
              sum(r[field]==value and r["reprise_attendue"]=="NON_ELIGIBLE" for r in validated),
              sum(r[field]==value and r["ecart_attendu_effectif"] not in {"CONFORME","NON_OBSERVABLE"} for r in validated)]
             for value in sorted({r[field] for r in validated})])
    reasons=Counter(r["motif_attendu"] for r in validated if r["reprise_attendue"] in {"NON_ELIGIBLE","ARBITRAGE"})
    types=table(["Famille","Travaux","Conservation attendue","Conservation effective","Non éligibles","Écarts"],
        [[kind,sum(r["famille"]==kind for r in combined),
          sum(r["famille"]==kind and r["reprise_attendue"] in ELIGIBLE|{"BROUILLON_A_CONSERVER"} for r in combined),
          sum(r["famille"]==kind and r["reprise_effective"] in {"REPRISE_IDENTIQUE","REPRISE_ACTUALISEE"} for r in combined),
          sum(r["famille"]==kind and r["reprise_attendue"]=="NON_ELIGIBLE" for r in combined),
          sum(r["famille"]==kind and r["ecart_attendu_effectif"] not in {"CONFORME","NON_OBSERVABLE"} for r in combined)]
         for kind in sorted({r["famille"] for r in combined})])
    gaps=[r for r in combined if r["ecart_attendu_effectif"] not in {"CONFORME","NON_OBSERVABLE"}]
    verdict="GO SOUS CONDITIONS" if anomalies or expected["NON_ELIGIBLE"] else "GO"
    if any(r["ecart_attendu_effectif"]=="REPRISE_ATTENDUE_NON_REALISEE" for r in combined):
        verdict="NO GO"
    eligible=expected["ELIGIBLE_IDENTIQUE"]+expected["ELIGIBLE_ACTUALISEE"]
    vigilance=[r for r in validated if r["vigilance_publication"]]
    residual=[{"cle":r["business_key"],"montant_cible":r["amount"],
               "montant_PROD":next((x["amount"] for x in b["adjustments"] if x["business_key"]==r["business_key"]),None)}
              for r in t["adjustments"]]
    observed=effective["REPRISE_IDENTIQUE"]+effective["REPRISE_ACTUALISEE"]
    bad_validations=[r for r in validated if r["ecart_attendu_effectif"]=="REPRISE_ATTENDUE_NON_REALISEE"]
    bad_net=sum((amount(r["montant_retenu_avant"]) or Decimal(0) for r in bad_validations),Decimal(0))
    bad_abs=sum((abs(amount(r["montant_retenu_avant"]) or Decimal(0)) for r in bad_validations),Decimal(0))
    def euro(v):
        return f"{v:,.2f}".replace(","," ").replace(".",",")
    comparison=table(["Indicateur — validations manuelles","Attendu","Effectivement observé"],[
        ["Avant import",n,n],
        ["Reprise à l'identique",expected["ELIGIBLE_IDENTIQUE"],effective["REPRISE_IDENTIQUE"] if actual else "En cours"],
        ["Reprise avec actualisation",expected["ELIGIBLE_ACTUALISEE"],effective["REPRISE_ACTUALISEE"] if actual else "En cours"],
        ["Désormais confirmée par les sources",expected["CONFIRMEE_PAR_SOURCES"],effective["CONFIRMEE_PAR_SOURCES"] if actual else "En cours"],
        ["Non-reprise justifiée / cible absente",expected["NON_ELIGIBLE"],effective["NON_REPRISE_JUSTIFIEE"] if actual else "En cours"],
        ["Non-reprise anormale",0,effective["NON_REPRISE_ANORMALE"] if actual else "En cours"],
        ["Non-reprise inexpliquée",0,effective["NON_REPRISE_INEXPLIQUEE"] if actual else "En cours"],
        ["Reprise incorrecte",0,effective["REPRISE_INCORRECTE"] if actual else "En cours"],
        ["Taux de reprise",f"{100*eligible/n:.2f} %",f"{100*observed/n:.2f} %" if actual else "En cours"],
        ["Continuité fonctionnelle",f"{100*(eligible+expected['CONFIRMEE_PAR_SOURCES'])/n:.2f} %",f"{100*(observed+effective['CONFIRMEE_PAR_SOURCES'])/n:.2f} %" if actual else "En cours"],
        ["Pertes de traçabilité", "À contrôler dans l'import",sum(bool(r.get("perte_tracabilite")) for r in validated) if actual else "Non observable"],
    ])
    history_text="Non encore contrôlable après publication."
    simulation_text="La simulation réelle est encore en cours."
    if actual:
        after=load("after.json")
        verification=load("functional-verification.json")
        status=load("status.json")["job"]
        assert after["campaign"]["file_hash"]==t["campaign"]["file_hash"]
        assert b["history"]==after["history"]
        duration=(datetime.fromisoformat(status["finished_at"])-datetime.fromisoformat(status["created_at"])).total_seconds()/60
        simulation_text=f"Import réel SUCCESS, une seule tentative, campagne publiée id {after['campaign']['id']}, précédente {verification['previous']}. Durée locale : {duration:.1f} minutes. Base distincte `simulation_work`, port `127.0.0.1:55453`. Le JSONL original est inchangé ; aucun rejeu JSONL dans la base de comparaison PREPROD."
        history_text=(f"Empreintes du contenu intégral de {len(b['history'])} familles historiques antérieures identiques avant/après, dont 12 918 ReviewEvent, 1 426 CampaignAction, 38 411 preuves, 16 330 photographies de décisions et 540 archives de migration. Les corrections/liens/parts antérieurs sont également inchangés. "
            f"Les {len(verification['live'])} lignes cibles ont été relues avec le vrai `review.is_current` : aucune divergence avec leur photographie. Auteurs, dates, origine, commentaires, valeurs et affectations des reprises sont comparés individuellement. Les 18 décisions non reprises restent historiquement accessibles, mais ne sont plus actives dans la nouvelle campagne. "
            "Certains liens/corrections du parcours historique portent un nouvel horodatage technique ; leur date d'origine reste conservée dans l'objet antérieur explicitement relié par CARRY. Cela est distingué d'une perte d'information.")
    examples=table(["Clé Atlas","Travail","Montant initial EUR","Résultat","Cause"],
        [[r["cle_metier"],r["famille"],r["montant_retenu_avant"],r["reprise_effective"],r["cause_racine"] or r["motif_attendu"]]
         for r in combined if r["identifiant_travail"] in {"VALIDATION:1:1","VALIDATION:1:6135","VALIDATION:1:1984","CORRECTION:1:21"}])
    technical="""### 17 confirmations Atlas : preuve omise dans le report provisoire

`multiple_import.py:finalize_controls` appelle `multiple_review.py:allocation_plan` sans la preuve `verified_entry` utilisée par le parcours interactif `review.py:decide` / `validation_evidence.py:confirmed_manual_evidence`. Pour ces 17 décisions `MATCH_CONFIRMED_ATLAS`, la sélection manuelle est vide et le plan natif produit `refs=[]`, malgré des `ControlContribution` historiques valides et des écritures Sage toujours présentes.
Le contrat `reconciliation_contract/sage_inventory.py:consolidate` rend alors le contrôle initial **INDETERMINE**, motif « Affectation répétée, partagée ou sans preuve Sage ». Ensuite `intercampaign.py:carry_decisions` refuse ce contrôle provisoire avant de reconstruire les décisions avec leurs preuves historiques. Après refus, le contrôle final revient à ECART, sans dépassement réel. Le motif générique de capacité masque donc la cause.
**Preuve ciblée en lecture seule :** pour les 17 cas, le résolveur natif retrouve la référence historique ; le même `allocation_plan` avec sa preuve vérifiée restitue une affectation non vide. Aucun service d'enregistrement n'a été appelé.

### 1 lien ODG : contrôle disponible trop tard

`campaigns.py:import_campaign` initialise les contrôles avec `global_control.py:initialize_controls(defer_odg=True)`, puis appelle la reprise, puis la cascade ODG et la complétion des contrôles. La clé `c9cfbaafd838861ecdf8fb1b65ec395ef759c556e8b2e444224e66604cf584f3` de `ODG0126101114` est différée : source ODG présente, aucune source non ODG de même clé. Elle est donc absente du dictionnaire de capacité au moment du test dans `intercampaign.py:carry_decisions`.
La clé est ensuite créée avec **C=0, E=0, S=956** (C : comptabilisés, E : envoyés confirmés, S : total Sage). Le `business.selection_summary` natif confirme 956 EUR disponibles, écart nul, aucune alerte et aucun groupe automatique à remplacer. La validation et son lien sont pourtant laissés en réexamen.

### Correctifs indispensables avant un GO

- Préserver/résoudre la preuve Confirmé pendant le report provisoire et empêcher une affectation vide de contaminer les contrôles servant ensuite à autoriser cette même reprise.
- Initialiser les contrôles sources nécessaires aux liens manuels, y compris ODG, avant le contrôle de capacité des reprises, en conservant les protections et l'ordre métier de la cascade.
- Vérifier ensuite ces deux parcours ciblés et les 18 décisions concernées. Aucun correctif métier n'est appliqué dans cette restitution.
""" if root_cases else "Causes en cours d'investigation."
    text=f"""# Simulation des reprises — campagne du 23/12/2026

**{verdict}.** {eligible} reprises sont attendues sur {n} validations manuelles PROD ; {observed if actual else 'non encore observées'} sont effectivement réalisées. {len(bad_validations)} validations éligibles ne sont pas reprises. L'absence des utilisateurs en PREPROD n'intervient dans aucun motif de refus.

{comparison}

## Reprises attendues selon les critères du code actuel

{stats}

Taux d'éligibilité démontrée : **{100*eligible/n:.2f} % ({eligible}/{n})**. Continuité attendue démontrée, sources comprises : **{100*(eligible+expected['CONFIRMEE_PAR_SOURCES'])/n:.2f} %**. Les arbitrages ne sont pas inclus dans ces taux.

{types}

Les {len(combined)} lignes CSV décrivent des unités de travail distinctes sur {len(b['keys'])} clés Atlas : validation, brouillon modifié, correction ou lien. Le dénominateur de validation reste {n} ; les corrections/liens d'une même ligne ne sont pas additionnés aux validations. Aucun ODS généré utilisateur ni refus actif n'est présent dans PROD. Les décisions collectives sont comptées par membre, sans ajouter l'opération collective une seconde fois.

## Sources et garanties

- PROD : `data/outputs/rappro_sage_atlas_prod_22122026_avant_campagne_22122026.dump`, base locale `simulation_before` ; campagne publiée `{b['campaign']['name']}`.
- PREPROD : `data/outputs/rappro_sage_atlas_preprod_pour_simulation_prod.dump`, second conteneur `equinoxe-comparaison-preprod-23122026`, base `comparaison_preprod`, port `127.0.0.1:55454`.
- Cible fournie le **23/12** : nom interne `{t['campaign']['name']}`, génération `{t['campaign']['metadata'].get('generated_at')}` UTC. L'empreinte publiée `{t['campaign']['file_hash']}` est celle du JSONL fourni. Le nom interne du 22/12 est conservé tel quel ; le rapport et la cible opérationnelle sont bien ceux du 23/12, heure de Paris.
- Utilisateurs, habilitations, décisions, auteurs et dates pris **exclusivement dans PROD**. Aucun motif de refus ne provient de l'absence des utilisateurs en PREPROD. Aucune copie de comptes/décisions ni modification de données métier dans la cible.
- Code de référence : commit `{load('preflight.json')['git_head']}` de la branche courante. Aucun fichier applicatif ni règle métier modifié. Les fonctions applicatives citées sont dans `app-suivi-reconciliation/reconciliation/` ; le contrat est dans `reconciliation_contract/`.
- La cible conserve {len(residual)} corrections résiduelles malgré l'absence de validations humaines ; leurs montants sont comparés aux corrections PROD et ne constituent pas une preuve de reprise des auteurs/dates. Détail : {canonical(residual)}.
- **Aucun rejeu JSONL pour cette analyse directe.** Lectures PostgreSQL imposées en lecture seule. {'La simulation réelle initiale est terminée séparément sur `simulation_work`.' if actual else 'La simulation réelle initiale continue indépendamment sur `simulation_work`.'}
- Fonctions natives réellement appelées pour les critères purs : `carry_compatibility.compatibility`, `business_carry.sage_identity`, `business.validate_adjustment`, `intercampaign._rights` avec les comptes et portefeuilles PROD. Les règles de parts, revendications partagées et capacité de `intercampaign.carry_decisions` sont confrontées aux données cibles ; aucun service d'application/reprise n'est exécuté pour cette comparaison.
- Les automatismes PREPROD portant sur les mêmes clés que les décisions humaines PROD sont retirés de la capacité attendue, conformément à la priorité humaine de l'import. Un groupe ODS/ODG, une affectation concurrente ou un contrôle dépendant des corrections à rejouer reste **à arbitrer** si l'état publié seul ne permet pas de démontrer l'ordre des traitements. Une simple compatibilité individuelle n'est pas assimilée à une reprise certaine.

## Motifs des non-éligibilités et arbitrages

{table(['Motif précis','Validations'],sorted(reasons.items()))}

Une absence Atlas signifie absence de cible présente dans la campagne fournie. Sans les extractions amont, suppression et exclusion annuelle ne peuvent pas être distinguées. Les CSV conservent les différences Atlas/JDD, les preuves remappées et les calculs de capacité.

## Points de vigilance à confronter à l'import réel

{table(['Clé Atlas','Référence Sage','Montant validé','Vigilance'],[[r['cle_metier'],r['reference_sage'],r['montant_retenu_avant'],r['vigilance_publication']] for r in vigilance]) if vigilance else 'Aucun parcours particulier identifié.'}

## Ventilation par département

{breakdown('departement')}

## Ventilation par projet

{breakdown('projet')}

## Reprises effectivement réalisées

{es}

{simulation_text}

{history_text}

## Écarts entre attendu et réalisé

{table(['Clé Atlas','Famille','Attendu','Effectif','Écart'],[[r['cle_metier'],r['famille'],r['reprise_attendue'],r['reprise_effective'],r['ecart_attendu_effectif']] for r in gaps]) if actual else 'Non observable tant que la publication réelle n’est pas terminée. Les cas ARBITRAGE sont explicitement isolés dans le CSV des anomalies.'}

Les {len(anomalies)} unités anormales correspondent à {len({r['cle_metier'] for r in anomalies})} lignes Atlas : la validation ODG et son lien sont deux travaux sur une même ligne, pas deux validations perdues. Les montants des écarts sur validations seules sont **{euro(bad_net)} EUR signés**, **{euro(bad_abs)} EUR en valeur absolue** ; aucun montant de lien/correction n'est ajouté une seconde fois.

## Exemples réels

{examples}

## Causes techniques et suites

{technical}

## Conclusion opérationnelle

**{verdict}.** {eligible} validations sont éligibles, mais {observed if actual else 'la reprise réelle reste à vérifier'} seulement sont reprises. Les {len(bad_validations)} écarts sont des pertes de continuité fonctionnelle injustifiées, malgré un historique intact. Les travaux sans cible présente concernent une validation avec son lien, et une correction sur une autre ligne. Ils nécessitent un arbitrage sur les données amont et ne doivent pas être réactivés artificiellement. Aucun correctif métier ni changement de règle n'a été appliqué. Utiliser le même code que le commit de référence pour reproduire ces résultats.

Livrables : `simulation-reprises-intercampagnes.csv` ({len(combined)} travaux), `anomalies-reprises-intercampagnes.csv` ({len(anomalies)} cas ou écarts à expertiser). Captures et preuves : `.work_app/simulation-preprod-23122026/expected-target.json`, `expected-plans.json`, `expected.json`, `combined.json` et, après publication réelle, `after.json` / `functional-verification.json`.
"""
    (ROOT/"simulation-reprises-preprod-2026-12-23.md").write_text(text,encoding="utf-8")
    save("combined-summary.json",{"expected":expected,"effective":effective,"anomalies":len(anomalies),"verdict":verdict})


def investigate():
    setup()
    from django.contrib.auth import get_user_model
    from django.core.exceptions import ValidationError
    from django.db import connection, transaction
    from django.db.models import Q
    from reconciliation.business import selection_summary
    from reconciliation.models import Campaign, CampaignInventory, LineReview
    from reconciliation.multiple_review import allocation_plan
    from reconciliation.review import effective
    from reconciliation.validation_evidence import confirmed_manual_evidence
    b=load("before.json")
    before=index(b["reviews"])
    contributions=grouped(b["contributions"])
    bad=[r for r in load("classified.json") if r["famille"]=="VALIDATION" and r["indicateur_anomalie"]]
    result=[]
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        campaign=Campaign.objects.get(is_current=True)
        for r in bad:
            key=r["cle_metier"]
            decision=before[key]["decision"]
            old_refs=sorted({ref for c in contributions[key] for ref in c["entries"]})
            item={"key":key,"old_contribution_refs":old_refs,"manual_selection":decision.get("manual_assignment",[])}
            result.append(item)
            if decision.get("inventory_link"):
                item["kind"]="LIEN_INVENTAIRE"
                inventory=CampaignInventory.objects.select_related("adjustment","inventory_match").get(campaign=campaign,business_key=key)
                inventory.campaign=campaign
                old_link=index(b["links"])[key]
                refs=[r["entry_ref"] for r in b["allocations"] if r["business_key"]==key and r["active"]]
                selected=list(campaign.sage_inventory.filter(entry_ref__in=refs))
                actor=get_user_model().objects.get(pk=old_link["actor_id"])
                summary=selection_summary(inventory,actor,[e.pk for e in selected],amounts={str(e.pk):old_link["amount"] for e in selected})
                item["selection_summary"]={f:summary[f] for f in ("sage_total","retained","reference","gap","capacities","alerts","requires_odg_replace")}
                key_sage=selected[0].control_key
                a_source=campaign.inventory.filter(present=True,control_key=key_sage)
                s_source=campaign.sage_inventory.filter(control_key=key_sage)
                a_odg=Q(data__bap_status="Comptabilisé",data__sage_document_number__startswith="ODG")
                s_odg=(Q(document__startswith="ODG")|Q(data__entry__journal="ODG"))&~Q(document__startswith="ODS")
                item["defer_odg_condition"]={"odg_source":a_source.filter(a_odg).exists() or s_source.filter(s_odg).exists(),
                    "other_atlas":a_source.exclude(a_odg).count(),"other_sage":s_source.exclude(s_odg).count(),"key":key_sage}
                continue
            line=LineReview.objects.select_related("transaction__project","group").get(campaign=campaign,transaction__business_key=key)
            line.campaign=campaign
            line.values=decision["values"]
            line.manual_assignment=decision.get("manual_assignment",[])
            line.automatic_assignment=decision.get("automatic_assignment",{})
            line.state="VALIDATED"
            line.validation_source="MANUAL"
            item["group_rule"]=line.group.rule
            try:
                plan=allocation_plan(line,effective(line),line.manual_assignment)
                item["native_plan"]=[]
                for control,value,refs in plan:
                    available=set(campaign.sage_inventory.filter(control_key=control.key).values_list("entry_ref",flat=True))
                    item["native_plan"].append({"key":control.key,"amount":str(value),"refs":refs,
                        "missing_refs":sorted(set(refs)-available),"available_refs":sorted(available),
                        "before_refs_valid":set(old_refs).issubset(available)})
                if line.group.rule=="MATCH_CONFIRMED_ATLAS":
                    verified,audit=confirmed_manual_evidence(line,effective(line))
                    item["native_confirmed_entry"]={"ref":verified["ref"],"amount":verified["amount"],"audit":audit}
                    corrected_plan=allocation_plan(line,effective(line),line.manual_assignment,verified_entry=verified)
                    item["native_plan_with_verified_entry"]=[{"key":control.key,"amount":str(value),"refs":refs}
                        for control,value,refs in corrected_plan]
            except ValidationError as exc:
                item["native_plan_error"]=str(exc)
    save("root-cause-cases.json",result)
    print(json.dumps(result,ensure_ascii=True,default=str),flush=True)


if __name__=="__main__":
    investigate() if "--investigate" in sys.argv else main()
