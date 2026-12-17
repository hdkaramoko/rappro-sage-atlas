# Lot 4B — Service de reconstitution du JDD corrigé

Intervention limitée au 4B. Branche `dev-feature-export`, HEAD initial
`0e75116d19628db5106cb55995c4fd3c9a53ba9e`, arbre initial propre.
Consignes et rapport 4A relus ; aucun AGENTS.md trouvé dans le dépôt ou ses parents.
Le moteur métier, le 4A, les migrations et les exports existants restent inchangés.

## Point d'entrée pour 4C

```python
from reconciliation.corrected_jdd import reconstruct_jdd, ReconstructionBlocked

service = reconstruct_jdd(campaign, authorized_project_codes, batch_size=250)
try:
    for row in service:
        source = row.as_source()  # dictionnaire des 31 HEADERS, dans leur ordre
        # Consommer dans une sortie privée temporaire.
except ReconstructionBlocked as error:
    # Abandonner intégralement la sortie ; exploiter code/project/observation.
    raise
assert service.summary.finished
```

API indépendante de HTTP et d'Excel, sans écriture. Elle relit les drapeaux de la
campagne : courante, publiée, extraction intégrale et `inventory_state=FULL` requis.
Le périmètre est explicite, dédoublonné sans normalisation ni élargissement ; vide,
il produit zéro ligne. **L'appelant autorise chaque projet et l'accès à ses données
et commentaires.** Le service n'accorde aucun droit et n'invente pas de portefeuille.

Ordre stable : projet, puis observations Atlas par exercice/Id/PK, puis lignes
générées par exercice/identité de génération. Une observation présente produit
exactement une ligne ; les absentes sont exclues. Les Id identiques entre projets
ou exercices restent distincts. `row.values` conserve les types source du 4A,
`row.as_source()` adapte le résultat à l'écrivain Excel existant.

`summary` expose `status` (`complete`, `partial`, `blocked`), `finished`,
`atlas_rows`, `generated_rows`, `total_rows`, `corrected_rows`, `zeroed_rows`,
`review_rows`, `unavailable_columns`, `blocking_code`, `comparisons` par projet et
`total_comparison`. Les compteurs progressent pendant l'itération et ne sont
définitifs qu'après épuisement. Aucun scan supplémentaire pour les obtenir.
Les colonnes indisponibles décrivent le **transport source** : certaines valeurs
peuvent ensuite être établies par une décision. Un vide connu et zéro restent distincts.
Le caractère complet décrit les sources disponibles, pas une certification comptable.

Un manifeste invalide, complément requis perdu, conflit d'Id de portée inconnue,
montant individuel non attribuable ou divergence au cadrage lève un blocage explicite.
Le code précise le motif ; projet/observation précisent sa portée lorsque connue.
Une anomalie peut apparaître après émission de lignes : **4C doit abandonner toute
sortie temporaire sur toute exception**, et ne publier qu'après `finished=True`.
Un flux est à usage unique ; une nouvelle lecture nécessite une nouvelle instance.

## Cohérence que 4C doit garantir

La totalité de la lecture doit partager la même campagne et la même révision
métier. 4C devra prendre les gardes de publication/conservation existants et
garantir une photographie transactionnelle cohérente, ou un gel couvrant les
producteurs réels. Revalider ensuite la campagne et les droits avant délivrance.
Sous PostgreSQL, une relecture dans le même snapshot ne détecte pas une publication
concurrente : une validation finale indépendante ou un gel approprié est nécessaire.
Le compteur SQLite `ImportRevision` n'est pas une garantie universelle PostgreSQL.
Le service vérifie également les drapeaux de campagne en fin de parcours, mais ce
contrôle seul **ne fige pas les décisions concurrentes**. Aucun verrou HTTP, tâche
différée, stockage de téléchargement ou mécanisme de révocation n'est ajouté ici.

## Règles et services réutilisés

| Restitution | Source effective |
|---|---|
| 31 colonnes, fidélité, anciennes campagnes partielles | `HEADERS`, `jdd_source.read_source` sur l'observation courante ; exceptions 4A prioritaires |
| A–L, P, V–AE | Sources préservées, notamment AA, auteur/date Atlas et Id natif ; aucune substitution technique |
| Corrections indépendantes, doublons à zéro | `business.retained_amount`, `adjustment_version`, correction active de cette campagne |
| Validations manuelles/AUTO, révisions et refus | `review.effective/is_current`, snapshot `CampaignReview`, `business.contribution_is_current` et affectations réellement confirmées du cadrage |
| Liens/parts manuels | `incomplete_accounting.current_manual_link`, `ManualAllocation` actives ; somme individuelle exacte exigée |
| M | Statut explicitement SET/CLEAR d'une décision effective ; VALIDATED seul ne change pas le statut |
| N/O | Attributs communs des écritures effectives, traités séparément ; attribut divergent vide, détails des parts/journal/lignes en U |
| Q/R | Correction selon `amount_field` ; le champ décisionnel `amount` existant cible R ; l'autre montant conserve sa précision source |
| S/T/U | S source sans traitement, sinon Q−R via `accounting.accounting_state` en Decimal ; T source ; U source complété avec les seules justifications effectives, sans doublons ni notes techniques |
| ODS générées | `SalaryContribution` incluse ACTIVE/REVIEW, ligne active et source éligible ; montant signé figé de contribution, jamais le seul montant SAGE |

Une ligne couvrant 30+70 € reste une ligne à 100 €. Une écriture partagée 60/40 €
produit les deux parts individuelles. Un équilibre ODG ne crée ni ventilation
ni nouveaux numéros de pièce : les montants source individuels établis sont
conservés ; une part indispensable manquante bloque. Les ODS à réexaminer gardent
leur contribution retenue et sont comptées dans `review_rows`, sans statut, pièce
ou date déduits du montant seul. AE et M restent vides sur les lignes générées ;
les champs Atlas sans correspondance ne sont pas inventés.

Les comparaisons lisent `AccountingProject.data.totals` sans recalculer le cadrage :
retenus individuels comptabilisés + confirmations + ODS, sur le périmètre comparable,
avec les postes `outside_atlas`, `unattached_sage`, `pending_initial` et les différences
de précision Q/R explicités. L'union des comparaisons fournit le global du périmètre.
Toute divergence calculable bloque, même de 0,01 €. Un cadrage non préparé ou un
montant source réellement inconnu est marqué `unavailable`, jamais certifié zéro.

## Arbitrage isolé

Le moteur autorise certains écarts de tolérance entre un montant retenu et ses
parts. Exemple testé : retenu **60 €**, part confirmée **59,99 €**, tolérance 0,01 €.
Le service refuse avec `individual_distribution` et l'identité de la ligne : choisir
60 ou 59,99 en R contredirait une des preuves actuelles. Aucun changement de moteur,
arrondi compensatoire ou ventilation implicite. Cet arbitrage reste nécessaire
pour rendre ces cas exportables ; les scénarios indépendants fonctionnent.

## Recette et limites

Fixtures 4A, campagnes, groupes, ODG et ODS existantes réutilisées. Les tests ajoutés
couvrent les 31 valeurs et l'adaptation Excel locale, ancien format partiel,
complément incohérent après émission, zéro/annulation, politiques Q et R, validations
AUTO et reprises puis rouvertes, brouillon/refus, correction indépendante, 60/40,
30/70, attribut commun distinct de l'attribut divergent, multiplicité des écritures,
ODS modifiée/à réexaminer/supprimée, ODG sans ventilation, union des projets, exercice,
observations absentes/hors cadrage, périmètre vide, campagne réduite/en réduction et
basculement de campagne. Aucune campagne réelle utilisée.

Les lectures par lots mutualisent les groupes de preuves et les contrôles. Les
témoins individuels `MultipleControl` et les `CampaignGlobalControl` restent bien
distincts, joints par leur clé métier. Les listes de clés/références sont lues par
500 au maximum. Sur le même projet, **10 requêtes pour 3 lignes et 10 pour 30 lignes** ;
zéro requête dans la transformation individuelle testée sur les liens et validations
collectives actifs. Un groupe volumineux peut encore occuper la mémoire de son lot ;
aucun benchmark ou dimensionnement de production n'est revendiqué.

Commandes de recette depuis la racine, avec le Python applicatif :

Résultats : **18/18 sur SQLite en mémoire**, **18/18 sur PostgreSQL 18.7 jetable**
(12,074 s pour la recette PostgreSQL finale). Aucun test ignoré. Ruff sur les
deux nouveaux modules et `git diff --check` réussissent.

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot1_import_runner start --output .work_app/lot4b
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot1_import_runner test reconciliation.test_corrected_jdd --engine sqlite --output .work_app/lot4b --log sqlite-final-complete
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot1_import_runner test reconciliation.test_corrected_jdd --output .work_app/lot4b --log postgresql-complete
app-suivi-reconciliation/.venv/Scripts/python.exe tools/lot1_import_runner.py stop --output .work_app/lot4b
```

Les essais intermédiaires ont corrigé des fixtures et une confusion entre les deux
types de contrôle lors de leur mutualisation ; journaux conservés sous `.work_app/lot4b`.
La livraison ajoute uniquement le service, ses tests et ce rapport. Aucune migration,
installation de dépendance, base applicative modifiée, import complet, suite générale,
push ou déploiement. L'interface et le téléchargement relèvent du 4C.
