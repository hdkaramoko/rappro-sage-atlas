# Simulation des reprises — campagne du 23/12/2026

**NO GO.** 754 reprises sont attendues sur 755 validations manuelles PROD ; 736 sont effectivement réalisées. 18 validations éligibles ne sont pas reprises. L'absence des utilisateurs en PREPROD n'intervient dans aucun motif de refus.

| Indicateur — validations manuelles | Attendu | Effectivement observé |
| --- | --- | --- |
| Avant import | 755 | 755 |
| Reprise à l'identique | 746 | 728 |
| Reprise avec actualisation | 8 | 8 |
| Désormais confirmée par les sources | 0 | 0 |
| Non-reprise justifiée / cible absente | 1 | 1 |
| Non-reprise anormale | 0 | 18 |
| Non-reprise inexpliquée | 0 | 0 |
| Reprise incorrecte | 0 | 0 |
| Taux de reprise | 99.87 % | 97.48 % |
| Continuité fonctionnelle | 99.87 % | 97.48 % |
| Pertes de traçabilité | À contrôler dans l'import | 0 |

## Reprises attendues selon les critères du code actuel

| Résultat attendu — validations PROD | Nombre |
| --- | --- |
| Éligible à l'identique | 746 |
| Éligible avec actualisation | 8 |
| Désormais confirmée par les sources | 0 |
| Non éligible | 1 |
| Ambigu / arbitrage nécessaire | 0 |

Taux d'éligibilité démontrée : **99.87 % (754/755)**. Continuité attendue démontrée, sources comprises : **99.87 %**. Les arbitrages ne sont pas inclus dans ces taux.

| Famille | Travaux | Conservation attendue | Conservation effective | Non éligibles | Écarts |
| --- | --- | --- | --- | --- | --- |
| BROUILLON | 4 | 4 | 4 | 0 | 0 |
| CORRECTION | 79 | 78 | 78 | 1 | 0 |
| LIEN_INVENTAIRE | 58 | 57 | 56 | 1 | 1 |
| VALIDATION | 755 | 754 | 736 | 1 | 18 |

Les 896 lignes CSV décrivent des unités de travail distinctes sur 774 clés Atlas : validation, brouillon modifié, correction ou lien. Le dénominateur de validation reste 755 ; les corrections/liens d'une même ligne ne sont pas additionnés aux validations. Aucun ODS généré utilisateur ni refus actif n'est présent dans PROD. Les décisions collectives sont comptées par membre, sans ajouter l'opération collective une seconde fois.

## Sources et garanties

- PROD : `data/outputs/rappro_sage_atlas_prod_22122026_avant_campagne_22122026.dump`, base locale `simulation_before` ; campagne publiée `Rapprochement 2026 — 2026-12-15`.
- PREPROD : `data/outputs/rappro_sage_atlas_preprod_pour_simulation_prod.dump`, second conteneur `equinoxe-comparaison-preprod-23122026`, base `comparaison_preprod`, port `127.0.0.1:55454`.
- Cible fournie le **23/12** : nom interne `Rapprochement 2026 — 2026-12-22`, génération `2026-12-22T23:25:26.197291+00:00` UTC. L'empreinte publiée `cb1b9b9b509cf9fafc997efa1c4a7fa6b12fe951ad3ea4639cd9eabb4bc7b838` est celle du JSONL fourni. Le nom interne du 22/12 est conservé tel quel ; le rapport et la cible opérationnelle sont bien ceux du 23/12, heure de Paris.
- Utilisateurs, habilitations, décisions, auteurs et dates pris **exclusivement dans PROD**. Aucun motif de refus ne provient de l'absence des utilisateurs en PREPROD. Aucune copie de comptes/décisions ni modification de données métier dans la cible.
- Code de référence : commit `71db7baeb3d2cf981880bb302821d28851350a84` de la branche courante. Aucun fichier applicatif ni règle métier modifié. Les fonctions applicatives citées sont dans `app-suivi-reconciliation/reconciliation/` ; le contrat est dans `reconciliation_contract/`.
- La cible conserve 3 corrections résiduelles malgré l'absence de validations humaines ; leurs montants sont comparés aux corrections PROD et ne constituent pas une preuve de reprise des auteurs/dates. Détail : [{"cle": "19DDU0C041::2026::1665867", "montant_PROD": "4213.38", "montant_cible": "4213.38"}, {"cle": "25GEO0C151::2026::1866075", "montant_PROD": "1156.94", "montant_cible": "1518.99"}, {"cle": "25GEO0C151::2026::1866076", "montant_PROD": "589.90", "montant_cible": "227.85"}].
- **Aucun rejeu JSONL pour cette analyse directe.** Lectures PostgreSQL imposées en lecture seule. La simulation réelle initiale est terminée séparément sur `simulation_work`.
- Fonctions natives réellement appelées pour les critères purs : `carry_compatibility.compatibility`, `business_carry.sage_identity`, `business.validate_adjustment`, `intercampaign._rights` avec les comptes et portefeuilles PROD. Les règles de parts, revendications partagées et capacité de `intercampaign.carry_decisions` sont confrontées aux données cibles ; aucun service d'application/reprise n'est exécuté pour cette comparaison.
- Les automatismes PREPROD portant sur les mêmes clés que les décisions humaines PROD sont retirés de la capacité attendue, conformément à la priorité humaine de l'import. Un groupe ODS/ODG, une affectation concurrente ou un contrôle dépendant des corrections à rejouer reste **à arbitrer** si l'état publié seul ne permet pas de démontrer l'ordre des traitements. Une simple compatibilité individuelle n'est pas assimilée à une reprise certaine.

## Motifs des non-éligibilités et arbitrages

| Motif précis | Validations |
| --- | --- |
| Ligne Atlas absente de la campagne cible publiée. | 1 |

Une absence Atlas signifie absence de cible présente dans la campagne fournie. Sans les extractions amont, suppression et exclusion annuelle ne peuvent pas être distinguées. Les CSV conservent les différences Atlas/JDD, les preuves remappées et les calculs de capacité.

## Points de vigilance à confronter à l'import réel

| Clé Atlas | Référence Sage | Montant validé | Vigilance |
| --- | --- | --- | --- |
| 23GOV0C265::2026::1596157 | ODG0126101114 | 956.0 | Lien ODS/ODG compatible sur état publié ; vérifier sa reprise avant/après la cascade. |

## Ventilation par département

| departement | Validations | Éligibles attendues | Reprises effectives | Non éligibles | Écarts |
| --- | --- | --- | --- | --- | --- |
| CHDS | 6 | 6 | 6 | 0 | 0 |
| DEV_DURABLE | 39 | 39 | 38 | 0 | 1 |
| EDI | 23 | 23 | 23 | 0 | 0 |
| GEO | 550 | 550 | 537 | 0 | 13 |
| GOUV | 106 | 105 | 101 | 1 | 4 |
| P2S | 13 | 13 | 13 | 0 | 0 |
| SANTE | 18 | 18 | 18 | 0 | 0 |

## Ventilation par projet

| projet | Validations | Éligibles attendues | Reprises effectives | Non éligibles | Écarts |
| --- | --- | --- | --- | --- | --- |
| 17GEF0C086 | 4 | 4 | 4 | 0 | 0 |
| 18GEF0C489 | 1 | 0 | 0 | 1 | 0 |
| 19DDU0C041 | 17 | 17 | 17 | 0 | 0 |
| 19SAN0C085 | 2 | 2 | 2 | 0 | 0 |
| 20GDH0C142 | 8 | 8 | 8 | 0 | 0 |
| 20GDH0C171 | 25 | 25 | 25 | 0 | 0 |
| 21DDU0C145 | 11 | 11 | 11 | 0 | 0 |
| 21GDH0C121 | 14 | 14 | 14 | 0 | 0 |
| 21GDH0C328 | 3 | 3 | 3 | 0 | 0 |
| 21SAN0C248 | 4 | 4 | 4 | 0 | 0 |
| 21SAN0C292 | 2 | 2 | 2 | 0 | 0 |
| 21SSE0C075 | 8 | 8 | 8 | 0 | 0 |
| 21SSE0C157 | 2 | 2 | 2 | 0 | 0 |
| 21SSE0C250 | 1 | 1 | 1 | 0 | 0 |
| 21SSE0C351 | 1 | 1 | 1 | 0 | 0 |
| 22DDU0C201 | 1 | 1 | 1 | 0 | 0 |
| 22GEF0C132 | 17 | 17 | 17 | 0 | 0 |
| 22GEF0C204 | 17 | 17 | 17 | 0 | 0 |
| 22GEF0C385 | 4 | 4 | 4 | 0 | 0 |
| 22GOV0C192 | 38 | 38 | 38 | 0 | 0 |
| 22GOV0C206 | 24 | 24 | 24 | 0 | 0 |
| 22GOV0C232 | 2 | 2 | 2 | 0 | 0 |
| 22PSE0C169 | 1 | 1 | 1 | 0 | 0 |
| 22PSE0C227 | 4 | 4 | 4 | 0 | 0 |
| 22PSE0C278 | 2 | 2 | 2 | 0 | 0 |
| 22PSE0C280 | 34 | 34 | 34 | 0 | 0 |
| 22SAN0C209 | 10 | 10 | 10 | 0 | 0 |
| 22SAN0C233 | 5 | 5 | 5 | 0 | 0 |
| 22SAN0C269 | 2 | 2 | 2 | 0 | 0 |
| 22SSE0C248 | 1 | 1 | 1 | 0 | 0 |
| 22SSE0C366 | 2 | 2 | 2 | 0 | 0 |
| 23DDU0C023 | 9 | 9 | 9 | 0 | 0 |
| 23EDI0C317 | 5 | 5 | 5 | 0 | 0 |
| 23EDI0C378 | 12 | 12 | 12 | 0 | 0 |
| 23GOV0C060 | 1 | 1 | 0 | 0 | 1 |
| 23GOV0C080 | 1 | 1 | 0 | 0 | 1 |
| 23GOV0C143 | 1 | 1 | 0 | 0 | 1 |
| 23GOV0C174 | 6 | 6 | 6 | 0 | 0 |
| 23GOV0C179 | 1 | 1 | 1 | 0 | 0 |
| 23GOV0C186 | 5 | 5 | 5 | 0 | 0 |
| 23GOV0C242 | 9 | 9 | 9 | 0 | 0 |
| 23GOV0C265 | 24 | 24 | 23 | 0 | 1 |
| 23GOV0C303 | 7 | 7 | 7 | 0 | 0 |
| 23GOV0C309 | 2 | 2 | 2 | 0 | 0 |
| 23GOV0C324 | 1 | 1 | 0 | 0 | 1 |
| 23GOV0C329 | 22 | 22 | 22 | 0 | 0 |
| 23GOV0C361 | 1 | 1 | 1 | 0 | 0 |
| 23PSE0C363 | 5 | 5 | 5 | 0 | 0 |
| 23SAN0C020 | 9 | 9 | 9 | 0 | 0 |
| 23SAN0C180 | 7 | 7 | 7 | 0 | 0 |
| 23SAN0C183 | 61 | 61 | 61 | 0 | 0 |
| 23SAN0C279 | 6 | 6 | 6 | 0 | 0 |
| 23SAN0C321 | 2 | 2 | 2 | 0 | 0 |
| 23SANIC508 | 6 | 6 | 6 | 0 | 0 |
| 23SANIC888 | 6 | 6 | 6 | 0 | 0 |
| 23SSE0C146 | 4 | 4 | 4 | 0 | 0 |
| 23SSE0C236 | 1 | 1 | 0 | 0 | 1 |
| 23SSE0C278 | 5 | 5 | 5 | 0 | 0 |
| 24DDU0C053 | 28 | 28 | 28 | 0 | 0 |
| 24DDU0C314 | 1 | 1 | 0 | 0 | 1 |
| 24EDI0C071 | 2 | 2 | 2 | 0 | 0 |
| 24GEO0C301 | 4 | 4 | 4 | 0 | 0 |
| 24GEO0C389 | 7 | 7 | 7 | 0 | 0 |
| 24GEO0C401 | 3 | 3 | 3 | 0 | 0 |
| 24GEO0C444 | 2 | 2 | 2 | 0 | 0 |
| 24GOV0C050 | 2 | 2 | 2 | 0 | 0 |
| 24GOV0C054 | 1 | 1 | 0 | 0 | 1 |
| 24GOV0C238 | 17 | 17 | 17 | 0 | 0 |
| 24GOV0C328 | 2 | 2 | 2 | 0 | 0 |
| 24PSE0C186 | 33 | 33 | 33 | 0 | 0 |
| 24PSE0C309 | 13 | 13 | 3 | 0 | 10 |
| 24SAN0C285 | 1 | 1 | 1 | 0 | 0 |
| 24SSE0C057 | 1 | 1 | 1 | 0 | 0 |
| 25GEO0C098 | 3 | 3 | 3 | 0 | 0 |
| 25GEO0C109 | 5 | 5 | 5 | 0 | 0 |
| 25GEO0C151 | 23 | 23 | 23 | 0 | 0 |
| 25GEO0C154 | 2 | 2 | 2 | 0 | 0 |
| 25GEO0C157 | 5 | 5 | 5 | 0 | 0 |
| 25GEO0C350 | 114 | 114 | 114 | 0 | 0 |

## Reprises effectivement réalisées

| Résultat effectif — import réel | Nombre |
| --- | --- |
| NON_REPRISE_ANORMALE | 18 |
| NON_REPRISE_JUSTIFIEE | 1 |
| REPRISE_ACTUALISEE | 8 |
| REPRISE_IDENTIQUE | 728 |

Import réel SUCCESS, une seule tentative, campagne publiée id 3, précédente 1. Durée locale : 96.0 minutes. Base distincte `simulation_work`, port `127.0.0.1:55453`. Le JSONL original est inchangé ; aucun rejeu JSONL dans la base de comparaison PREPROD.

Empreintes du contenu intégral de 12 familles historiques antérieures identiques avant/après, dont 12 918 ReviewEvent, 1 426 CampaignAction, 38 411 preuves, 16 330 photographies de décisions et 540 archives de migration. Les corrections/liens/parts antérieurs sont également inchangés. Les 758 lignes cibles ont été relues avec le vrai `review.is_current` : aucune divergence avec leur photographie. Auteurs, dates, origine, commentaires, valeurs et affectations des reprises sont comparés individuellement. Les 18 décisions non reprises restent historiquement accessibles, mais ne sont plus actives dans la nouvelle campagne. Certains liens/corrections du parcours historique portent un nouvel horodatage technique ; leur date d'origine reste conservée dans l'objet antérieur explicitement relié par CARRY. Cela est distingué d'une perte d'information.

## Écarts entre attendu et réalisé

| Clé Atlas | Famille | Attendu | Effectif | Écart |
| --- | --- | --- | --- | --- |
| 23GOV0C060::2026::1655509 | VALIDATION | ELIGIBLE_IDENTIQUE | NON_REPRISE_ANORMALE | REPRISE_ATTENDUE_NON_REALISEE |
| 23GOV0C080::2026::1659643 | VALIDATION | ELIGIBLE_IDENTIQUE | NON_REPRISE_ANORMALE | REPRISE_ATTENDUE_NON_REALISEE |
| 23GOV0C143::2026::1701090 | VALIDATION | ELIGIBLE_IDENTIQUE | NON_REPRISE_ANORMALE | REPRISE_ATTENDUE_NON_REALISEE |
| 23GOV0C265::2026::1596157 | VALIDATION | ELIGIBLE_IDENTIQUE | NON_REPRISE_ANORMALE | REPRISE_ATTENDUE_NON_REALISEE |
| 23GOV0C324::2026::1740749 | VALIDATION | ELIGIBLE_IDENTIQUE | NON_REPRISE_ANORMALE | REPRISE_ATTENDUE_NON_REALISEE |
| 23SSE0C236::2026::1638644 | VALIDATION | ELIGIBLE_IDENTIQUE | NON_REPRISE_ANORMALE | REPRISE_ATTENDUE_NON_REALISEE |
| 24DDU0C314::2026::1939349 | VALIDATION | ELIGIBLE_IDENTIQUE | NON_REPRISE_ANORMALE | REPRISE_ATTENDUE_NON_REALISEE |
| 24GOV0C054::2026::1665982 | VALIDATION | ELIGIBLE_IDENTIQUE | NON_REPRISE_ANORMALE | REPRISE_ATTENDUE_NON_REALISEE |
| 24PSE0C309::2026::1587509 | VALIDATION | ELIGIBLE_IDENTIQUE | NON_REPRISE_ANORMALE | REPRISE_ATTENDUE_NON_REALISEE |
| 24PSE0C309::2026::1587510 | VALIDATION | ELIGIBLE_IDENTIQUE | NON_REPRISE_ANORMALE | REPRISE_ATTENDUE_NON_REALISEE |
| 24PSE0C309::2026::1587511 | VALIDATION | ELIGIBLE_IDENTIQUE | NON_REPRISE_ANORMALE | REPRISE_ATTENDUE_NON_REALISEE |
| 24PSE0C309::2026::1587512 | VALIDATION | ELIGIBLE_IDENTIQUE | NON_REPRISE_ANORMALE | REPRISE_ATTENDUE_NON_REALISEE |
| 24PSE0C309::2026::1830610 | VALIDATION | ELIGIBLE_IDENTIQUE | NON_REPRISE_ANORMALE | REPRISE_ATTENDUE_NON_REALISEE |
| 24PSE0C309::2026::1830611 | VALIDATION | ELIGIBLE_IDENTIQUE | NON_REPRISE_ANORMALE | REPRISE_ATTENDUE_NON_REALISEE |
| 24PSE0C309::2026::1830614 | VALIDATION | ELIGIBLE_IDENTIQUE | NON_REPRISE_ANORMALE | REPRISE_ATTENDUE_NON_REALISEE |
| 24PSE0C309::2026::1830615 | VALIDATION | ELIGIBLE_IDENTIQUE | NON_REPRISE_ANORMALE | REPRISE_ATTENDUE_NON_REALISEE |
| 24PSE0C309::2026::1830617 | VALIDATION | ELIGIBLE_IDENTIQUE | NON_REPRISE_ANORMALE | REPRISE_ATTENDUE_NON_REALISEE |
| 24PSE0C309::2026::1830618 | VALIDATION | ELIGIBLE_IDENTIQUE | NON_REPRISE_ANORMALE | REPRISE_ATTENDUE_NON_REALISEE |
| 23GOV0C265::2026::1596157 | LIEN_INVENTAIRE | ELIGIBLE_IDENTIQUE | NON_REPRISE_ANORMALE | REPRISE_ATTENDUE_NON_REALISEE |

Les 19 unités anormales correspondent à 18 lignes Atlas : la validation ODG et son lien sont deux travaux sur une même ligne, pas deux validations perdues. Les montants des écarts sur validations seules sont **22 004,99 EUR signés**, **26 784,13 EUR en valeur absolue** ; aucun montant de lien/correction n'est ajouté une seconde fois.

## Exemples réels

| Clé Atlas | Travail | Montant initial EUR | Résultat | Cause |
| --- | --- | --- | --- | --- |
| 18GEF0C489::2026::1562729 | VALIDATION | -2500.0 | NON_REPRISE_JUSTIFIEE | Ligne Atlas absente de la campagne cible publiée. |
| 23GOV0C265::2026::1596157 | VALIDATION | 956.0 | NON_REPRISE_ANORMALE | Contrôle ODG différé avant la reprise : contrôle absent au test de capacité, puis créé après la cascade malgré une capacité disponible. |
| 24DDU0C314::2026::1939349 | VALIDATION | 15.08 | NON_REPRISE_ANORMALE | Preuve Confirmé non transmise au report provisoire : références d'affectation vides, contrôle initial INDETERMINE, reprise ensuite refusée. |
| 22SSE0C103::2026::1754921 | CORRECTION | -4800.75 | NON_REPRISE_JUSTIFIEE | Ligne Atlas absente de la campagne cible publiée. |

## Causes techniques et suites

### 17 confirmations Atlas : preuve omise dans le report provisoire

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


## Conclusion opérationnelle

**NO GO.** 754 validations sont éligibles, mais 736 seulement sont reprises. Les 18 écarts sont des pertes de continuité fonctionnelle injustifiées, malgré un historique intact. Les travaux sans cible présente concernent une validation avec son lien, et une correction sur une autre ligne. Ils nécessitent un arbitrage sur les données amont et ne doivent pas être réactivés artificiellement. Aucun correctif métier ni changement de règle n'a été appliqué. Utiliser le même code que le commit de référence pour reproduire ces résultats.

Livrables : `simulation-reprises-intercampagnes.csv` (896 travaux), `anomalies-reprises-intercampagnes.csv` (19 cas ou écarts à expertiser). Captures et preuves : `.work_app/simulation-preprod-23122026/expected-target.json`, `expected-plans.json`, `expected.json`, `combined.json` et, après publication réelle, `after.json` / `functional-verification.json`.
