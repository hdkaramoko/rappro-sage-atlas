# Lot 2 — Conservation intercampagnes des corrections et validations

## Synthèse

Les imports v3 avec inventaire Sage reprennent désormais ensemble les corrections
et les décisions humaines compatibles des Envoyé SAGE standard. Leur compatibilité
est évaluée séparément. La correction peut rester active alors que le rapprochement
doit être réexaminé ; elle ne constitue jamais une confirmation Sage.

Une correction intégrée dans le nouveau montant source est reconnue, sans correction
active redondante. Les reprises conservent auteur, motif, date de validation et
campagne d'origine. Leurs événements d'import sont automatiques, avec un acteur
technique nul ; ils ne représentent pas de nouvelles validations humaines.

Les incompatibilités utilisent `CARRY_PENDING`, présenté sous **À réexaminer**.
Le filtre et le compteur incluent les lignes devenues Comptabilisé. La résolution
est motivée, versionnée, idempotente et atomique avec les corrections, affectations
et recalculs qu'elle implique. Les anciens boutons ne contournent pas cette étape.

Les sources historiques et courantes, les formules financières, les tolérances,
le moteur et les règles ODS/ODG sont conservés. Aucun modèle ni migration ajouté.

## Audit et architecture

Le constat du lot 1 est confirmé : les corrections sont reprises par le mécanisme
historique, mais une décision avec `adjustment_version` ou `inventory_link` est
rendue obsolète lors du renouvellement de sa photographie. Reprendre uniquement
`AtlasAdjustment` ne reconstitue pas ses `ControlContribution`.

La publication continue à utiliser la transaction et les verrous existants :
staging/checkpoints, publication PostgreSQL et révisions SQLite. Le traitement
intervient après initialisation des contrôles et avant indexation, cadrage final
et commit de publication. Les modifications provisoires de `published` restent
à l'intérieur de cette transaction, sans nouvelle publication intermédiaire.

Les services concernés :

- `business_carry.py` coordonne d'abord la reprise historique des autres populations,
  puis la reprise des Envoyé SAGE standard. Les corrections Comptabilisé doivent
  précéder le contrôle de capacité des Envoyé confirmés.
- `carry_compatibility.py` définit les champs significatifs et l'absorption.
- `intercampaign.py` identifie les décisions, charge les preuves par pièces,
  prépare les reprises, contrôle ensemble réservations et capacités, reconstruit
  les corrections, décisions et contributions puis finalise financièrement.
- `reexamination.py` centralise les événements non résolus et la file commune.
- `reexamination_resolution.py` résout une alerte avec les primitives métier du lot 1.
- `business.py` protège les écritures en présence d'un réexamen et inclut les
  allocations d'inventaire dans le contrôle final des opérations groupées.
- Les vues de revue, inventaire et tableau de bord présentent le parcours dans
  les pages existantes. `journey.py` permet aussi la révision d'une validation
  obsolète ; les décisions anciennes restent consultables selon le portefeuille.

Les modèles réutilisés sont `AtlasAdjustment`, `CampaignAction`, `CampaignInventory`,
`CampaignReview`, `LineReview`, `ReviewEvent`, `ControlContribution`,
`ManualReconciliation` et `ManualAllocation`. Les décisions du lot 1 conservent
leurs contributions ; elles ne sont pas converties en liens d'inventaire pour
faciliter la reprise. Un nouveau choix humain via la recherche Sage utilise
normalement le service de confirmation d'inventaire existant.

## Matrice de compatibilité

| Changement | Correction Atlas | Validation du rapprochement | Réexamen |
|---|---|---|---|
| Sources métier et preuves compatibles | Reprise | Reprise et reconstitution des affectations | Non |
| Information secondaire seulement | Reprise | Reprise | Non |
| Nouvelle source égale à la cible corrigée, autres champs compatibles | Absorbée, aucune correction active redondante | Reprise | Non |
| Source Atlas vers une autre valeur | Non reconduite | Suspendue | Oui : montant source |
| Sage modifié/disparu/exclu/ambigu | Conservée si Atlas compatible | Suspendue | Oui : preuve Sage |
| Projet, exercice ou identité significative modifié | Suspendue | Suspendue | Oui, si l'historique est relié sans ambiguïté |
| Envoyé → Comptabilisé sans décision ni correction | Aucune reprise requise | Traitement de la nouvelle source | Non, pour cette seule transition |
| Envoyé → Comptabilisé avec validation ou correction antérieure | Non reconduite sous le nouveau statut | Ancienne confirmation suspendue | Oui, même à montants égaux |
| Politique de rapprochement significative modifiée | Selon référence Atlas et devise | Suspendue | Oui |
| Auteur inactif ou portefeuille retiré | Non reprise pour cet auteur | Non reprise pour cet auteur | Oui |
| Écriture déjà réservée ou capacité insuffisante | Conservée si Atlas compatible | Suspendue | Oui |
| Réexamen antérieur non résolu | Correction compatible éventuellement conservée | Pas de réactivation silencieuse | Alerte conservée |
| Correction annulée | Jamais réactivée | Selon décision actuelle | Pas de résurrection de l'ancienne correction |
| Ligne absente | Historique conservé | Aucune contribution courante de cette ligne | Aucune ligne courante artificielle |
| Ligne réapparue | Recherche historique ciblée et contrôles complets | Reprise seulement si démontrée | Oui si incompatibilité |

### Champs significatifs

Pour une correction : identité Atlas complète (identifiant, projet, exercice),
statut source, devise, champ de référence choisi par `source_amount` et valeur
de cette référence, politique de devise. La même cible sous une autre identité
ou un autre statut n'est pas assimilée à une absorption.

Pour une validation : les identités précédentes, charges projet, charges Sage
dans Atlas, pièce et date comptable Atlas, tiers, référence BAP et libellé Atlas.
La modification du champ de référence absorbant la correction est l'exception
explicitement admise lorsque les autres informations restent compatibles.

Les politiques vérifiées sont le schéma, le champ comptable de référence, la
tolérance, les exclusions Sage, la politique de validation, les tolérances de
rapprochement et la devise financière. Leur évolution peut changer la validité
des preuves ou la capacité, même sans changement du montant d'une ligne.

Les écritures Sage sont retrouvées à partir de leur contenu métier exact et de
leur éligibilité (`sage_identity` existant), sans dépendre de la clé primaire ni
de l'empreinte du fichier. Montant, projet/exercice, pièce, journal, numéros de
ligne, date, tiers, libellé, devise et attributs métier sont contrôlés. Les
collisions empêchent la reprise. Une égalité de montant ne suffit jamais.

Les dates de modification BAP, auteurs de dernière modification des extractions,
libellés de présentation du projet, département/pôle et autres informations
non utilisées par ces décisions ne constituent pas seuls une incompatibilité.
Les nouvelles sources et les différences de comparaison restent conservées.
Un ancien BAP absent de l'inventaire est recherché dans sa photographie de revue.

Le libellé Atlas reste significatif pour la validation (il peut qualifier la
preuve), mais ne détermine pas à lui seul la pertinence d'une cible corrigée
standard. Les preuves Sage conservent la comparaison stricte du mécanisme
existant : aucun assouplissement implicite de leur équivalence.

## Groupes et intégrité financière

Les reprises sont individuelles. Un changement de composition ne suffit pas à
invalider tous les membres si leurs sources et preuves restent compatibles.
Les références revendiquées sont contrôlées en ensemble. En cas de collision
entre décisions candidates, les décisions concernées sont toutes suspendues,
sans priorité arbitraire liée à l'ordre de parcours.

La capacité tient compte des Comptabilisé courants, des confirmations déjà
projetées et des nouvelles reprises. Les anciennes contributions des lignes
traitées sont remplacées, sans modifier celles de la campagne historique.
La signature de chaque décision est reconstruite sur sa nouvelle base autorisée,
après les contrôles de compatibilité ; une validation déjà obsolète n'est pas
réactivée silencieusement.

Les formules restent **C + E − S**. Une correction compatible mais non confirmée
n'alimente pas E. Une ligne devenue Comptabilisé contribue à C selon sa source
courante, tandis que son ancienne contribution Envoyé n'est pas reconduite.
Une alerte n'exclut donc pas arbitrairement une dépense réellement comptabilisée.

Le cadrage reste indépendant du statut d'alerte. Le cas Comptabilisé 2 000 /
Sage 2 000 peut rester financièrement cadré tout en nécessitant un réexamen.
`AccountingGroup`, `AccountingProject` et l'index des contrôles sont reconstruits
avant publication, sans modification de leur formule ni de leur tolérance.

## Parcours utilisateur

Depuis **Mes rapprochements → À réexaminer**, le filtre conserve le portefeuille,
les filtres organisationnels, projet, recherche et les filtres de règle/origine
compatibles. Il s'applique en SQL avant pagination. Les lignes Comptabilisé sont
accessibles dans la même file, sans duplication dans la population Envoyé.
Le tableau de bord présente un seul compteur **Décisions à réexaminer**.

La fiche affiche les données antérieures et courantes, la correction, les
affectations, l'auteur, la date et les motifs. Les détails d'une origine hors
portefeuille sont masqués, y compris dans les formulaires et l'historique affiché.
Les sources et audits stockés ne sont jamais modifiés par ce masquage.

La résolution permet de retenir la source courante, reconduire explicitement
une correction ou saisir un nouveau montant ; puis de ne pas confirmer Sage,
reconfirmer des affectations précédentes encore démontrables ou sélectionner
une correspondance actuelle. Les choix incompatibles avec le nouveau statut
ne sont pas proposés et sont aussi refusés côté serveur.

Toute résolution exige un motif. Le choix sans affectation retire l'alerte mais
laisse le rapprochement non confirmé. La nouvelle source reste la référence si
aucune correction n'est retenue. Une erreur conserve l'alerte et annule toutes
les mutations. Les signatures/versions, droits, preuves et capacités sont
revérifiés ; un rejeu identique ne crée aucun doublon. Une demande devenue
obsolète après une nouvelle action ou publication est refusée.

## Historique, imports et limites de périmètre

Chaque reprise a un UUID propre à la campagne cible, déterministe pour son
inventaire. L'ancien UUID collectif n'est jamais rejoué. Les champs historiques
de `CARRY`/`CARRY_PENDING` conservent l'origine et la proposition ; ils sont
distingués de l'état courant de la décision. `CARRY_RESOLVED` enregistre le choix
humain courant, son motif et sa version, sans effacer l'alerte historique.

Une réapparition recherche la dernière photographie présente dans le même
périmètre/exercice, par projet et identifiant, en chargement groupé. Une annulation
plus récente prend donc le pas sur une ancienne correction. Un déplacement
d'identité n'est rapproché pour réexamen que si l'identifiant est non ambigu
dans les périmètres précédent et courant. Une correspondance ambiguë n'est pas
inventée. Les changements entre périmètres annuels distincts conservent les
règles de sélection historique de l'application ; ils ne sont pas assimilés
automatiquement à une même décision sur le seul identifiant.

Les anciennes campagnes sans inventaire Sage exhaustif conservent leur parcours
historique. Les règles ODS/ODG, doublons et Comptabilisé incomplets restent dans
le service historique. Le chantier d'optimisation approfondie du collectif,
les nouveaux exports et la refonte du moteur ne font pas partie de cette livraison.

## Performances et vérifications

Les mesures et résultats exécutés sont consignés ci-dessous à l'issue de la recette.

Instrumentation : `carry_identification`, `carry_source_comparison`,
`carry_sage_search`, `carry_correction_restore`, `carry_validation_restore`,
`carry_alert_audit`, `carry_financial_finalization`, ainsi que les phases d'import
et le pic RSS existants. Les phases peuvent être imbriquées ; leurs temps ne
doivent pas être additionnés comme un total. Aucun texte SQL n'est journalisé.

Le chargement est ciblé sur les lignes ayant une décision/correction et les
pièces concernées. Les auteurs, portefeuilles, preuves et groupes sont chargés
ensemble ; les JSON de groupe ne sont pas rejoints pour chaque contribution.
La reprise financière standard appelle un recalcul consolidé, puis le cadrage
final de publication. Le workflow interactif n'est pas rejoué pour chaque ligne.

Commande de mesure sur une base PostgreSQL de test configurée via les variables
`IMPORT_TEST_*` :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tools/benchmark_intercampaign.py 10 30
```

Le mode `historical` exécute la reprise historique seule sur les mêmes données
de test ; il reprend les corrections mais laisse les validations corrigées
obsolètes. Le mode `lot2` effectue aussi leur reconstruction. La comparaison
mesure donc un coût supplémentaire fonctionnel réel, et non deux traitements
aboutissant au même nombre de confirmations.

La préparation des fixtures et la validation initiale ne sont pas chronométrées.
L'import cible et sa finalisation le sont ; la transaction de fixture est annulée
ensuite, donc le commit disque final n'est pas mesuré. Le pic RSS est celui du
processus depuis son lancement, pas une allocation isolée de chaque phase.
Ces mesures synthétiques ne sont pas une qualification d'import complet de 1,6 Go.

Les métadonnées de campagne sont partagées entre les inventaires chargés : le
gros JSON de campagne n'est pas dupliqué par une jointure pour chaque ligne.
Une ancienne validation sans références Sage démontrables, avec identité
incomplète ou avec affectations incohérentes nécessite un réexamen ; aucune
affectation implicite n'est inventée. Pour les statuts autres qu'Envoyé SAGE et
Comptabilisé, la résolution propose seulement la source courante sans validation.

### Recette exécutée sur PostgreSQL

Dernière mesure PostgreSQL, mêmes données synthétiques par taille :

| Mode | Lignes | Import (s) | Requêtes | SQL (s) | Recalculs | Validations reprises | Pic RSS (Mio) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Historique | 10 | 1,069 | 595 | 0,551 | 10 | 0 | 101,8 |
| Lot 2 | 10 | 0,662 | 322 | 0,314 | 1 | 10 | 101,8 |
| Historique | 30 | 3,066 | 1 615 | 1,529 | 30 | 0 | 125,3 |
| Lot 2 | 30 | 1,337 | 722 | 0,641 | 1 | 30 | 130,5 |

Toutes les corrections sont reprises dans les quatre cas. À 30 lignes, la phase
de reprise métier du lot 2 prend 0,693 s et 429 requêtes. Détail des phases
instrumentées : identification 0,021 s / 3 requêtes ; comparaison source moins
de 0,001 s / 0 ; recherche Sage 0,010 s / 3 ; restauration des corrections
0,104 s / 90 ; restauration des validations 0,137 s / 60 ; audit 0,044 s / 30 ;
recalcul financier final 0,069 s / 13. Le cadrage de publication prend ensuite
0,034 s / 18 requêtes. Ces chiffres sont des observations locales, sans seuil
de performance garanti ; les coûts par ligne de persistance et d'audit subsistent.

Une sélection de 85 tests métier, d'import et d'interface a passé. La vérification
suivante de 39 tests a également passé, notamment les contrôles d'audit et la
concurrence. Les scénarios ajoutés couvrent reprise corrigée, absorption, changement
Atlas/Sage, groupe partiellement compatible, disparition/réapparition, droits,
confidentialité historique, résolution HTTP, rejeu, rollback et concurrence avec
la publication. Trois parcours seulement ont été vérifiés sur SQLite (succès,
environ une seconde), conformément à la priorité PostgreSQL.

La suite globale a exécuté 718 tests en 605 secondes : 16 échecs et 3 erreurs,
avec un test ignoré. Sept assertions d'immuabilité dépendaient de l'ordre SQL
implicite ; elles utilisent désormais un ordre explicite et leur nouvelle
vérification passe. Les douze autres écarts se reproduisent en réinjectant les
services `business.py` et `business_carry.py` de HEAD dans une base de test isolée :
diagnostics exclusivement SQLite exécutés sous PostgreSQL, fixtures de preuves
monétaires, export en transaction TestCase, migration historique incomplète,
état de maintenance et valeur d'exclusion Sage. Ils ne sont pas corrigés dans ce
lot. Cette comparaison porte sur ces services de référence, pas sur un checkout
complet de HEAD ; la suite globale n'est donc pas déclarée entièrement verte.

Après les derniers garde-fous sur les preuves historiques et le partage des
métadonnées, les 19 tests intercampagnes, dont deux de concurrence PostgreSQL,
ont été réexécutés avec succès en 16,652 s. Les contrôles Django, l'absence de
migration nécessaire, Ruff sur les nouveaux modules et `git diff --check` passent.

### Recette manuelle proposée

1. Confirmer un groupe avec une correction, importer une campagne inchangée et
   vérifier montant retenu, auteur, affectations et absence d'alerte.
2. Intégrer la correction dans Atlas et vérifier son absorption sans double compte.
3. Modifier une écriture Sage, puis vérifier correction conservée et validation
   suspendue dans **À réexaminer**.
4. Depuis cette liste, résoudre avec une justification et une nouvelle sélection ;
   contrôler compteur, historique et cadrage financier.
5. Faire passer une ligne décidée à Comptabilisé : vérifier sa présence dans cette
   liste et l'utilisation du montant C courant sans maintien d'un ancien E.

Les parcours HTTP correspondants sont automatisés. Aucune nouvelle capture
de navigateur n'a été produite pour ce lot.
