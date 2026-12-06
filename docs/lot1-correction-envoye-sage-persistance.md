# Lot 1 — Correction Atlas et validation Envoyé SAGE

## Fonctionnement livré

La correction proposée est un montant cible au centime dans `AtlasAdjustment`,
enregistré avec le rapprochement. Les JSON sources Atlas et Sage restent
inchangés. Aucun nouveau modèle ni migration n'est nécessaire.

Le mode individuel et le mode collectif existants transmettent montants,
affectations, justification et identifiant UUID. Une justification non vide est
obligatoire pour chaque changement effectif ; elle peut être commune au groupe.
Un montant identique au retenu actuel ne crée ni correction ni événement de
correction, et préserve le motif d'une correction existante.

Seuls les Envoyé SAGE standard présents dans la campagne courante publiée,
autorisés dans le portefeuille et non validés sont modifiables. ODS/ODG,
Comptabilisé incomplets et doublons exclus conservent leurs parcours.
Une ligne déjà validée doit être révisée avant modification. Les lignes fixes
d'un groupe partiellement validé sont protégées, y compris côté serveur.

La révision d'une ligne corrigée propose KEEP par défaut ou SOURCE : les deux
libèrent ses affectations et rouvrent sa décision. SOURCE désactive aussi la
correction via `correct_inventory`, avec le motif de révision. Les autres
membres du groupe restent inchangés. Aucune option supplémentaire n'est ajoutée
aux autres populations.

## Architecture et intégrité

L'audit initial reste applicable : `correct_inventory`, `decide`, les plans
d'affectation et les contrôles financiers existants sont réutilisés. Le nouveau
module `review_operation.py` les orchestre dans une transaction commune.

Ordre : verrou campagne, groupe, ligne si individuel ; droits, publication,
versions et signatures initiales ; validation des cibles et affectations ;
corrections ; reconstruction du contexte interne ; décisions et réservations ;
finalisation financière et audit. Les corrections restent individuelles, même
si elles se compensent ou modifient le total du groupe.

La reconstruction du jeton collectif n'intervient qu'après vérification de la
base initiale signée sous les mêmes verrous. Une base périmée ne devient jamais
valide par cette reconstruction. L'ordre des verrous et les tables métier
existantes conservent la compatibilité avec la publication PostgreSQL et les
révisions SQLite.

La recette de concurrence a révélé un cycle possible entre verrou de table de
publication et verrou de ligne Campaign. `publication_lock` prend désormais un
verrou consultatif exclusif avant ses verrous de table. Les nouvelles opérations
de revue et les révisions prennent son partagé avant tout verrou métier
(clé PostgreSQL 734129827, distincte du verrou worker). Les opérations métier
restent concurrentes entre elles et attendent une publication sans prendre une
ligne qu'elle devra modifier. Une attente expirée affiche un conflit réessayable.

`CampaignAction(kind=REVIEW_OPERATION)` conserve l'UUID et l'empreinte complète :
acteur, campagne, ligne/groupe, bases initiales, affectations, cibles et motif.
Chaque correction reçoit un UUID enfant déterministe. Un rejeu exact restitue
le résultat sans nouvelle écriture ; un autre contenu est refusé. Versions et
fraîcheur des membres enregistrés empêchent un rejeu après révision.

Tout échec annule corrections, décisions, versions, contributions, snapshots,
événements et agrégats de l'opération, y compris un échec au recalcul final.

## Finalisation financière et traçabilité

`collective_review_changes` inclut désormais les corrections et accepte les
contextes imbriqués. `_finish` met les actions en attente dans ce contexte,
conserve leur état métier individuel et collecte les clés affectées. Une seule
invocation de `recalculate` traite leur union ; `refresh_project` s'exécute une
fois par projet concerné. La capacité est revérifiée avant l'écriture des audits.

Les contrôles de fraîcheur répétés dans la boucle collective réutilisent leurs
résultats sous les verrous campagne/groupe, après les corrections. Le cache est
borné à 1 000 entrées et indexé par ligne, version et signature enregistrée ;
chaque mutation de décision change la version. Il ne couvre ni le contrôle du
jeton initial, ni un import, ni une lecture écran. Les relations projet/lien des
membres sont chargées ensemble pour éviter des lectures N+1.

Les diagnostics relisent les contributions à chaque étape pour conserver les
réservations actuelles. Leur chargement déduplique cependant les groupes : le
JSON des preuves du même groupe n'est plus répété dans chaque ligne d'une
jointure. Ce changement de lecture ne cache ni les contributions ni les
décisions pendant leur mutation. Les cas de partage de pièce hors groupe sont
vérifiés dans les suites des multiples et de cohérence des pièces.
Le contrôle des candidates indexe aussi les preuves par référence avant de
comparer leur contenu complet. Les références dupliquées restent comparées à
toutes leurs preuves : aucune collision ni contradiction n'est masquée.

Les audits différencient explicitement l'état métier `AFTER_ACTION` des états
financiers partagés `OPERATION_INITIAL` / `OPERATION_FINAL`. Les montants des
contrôles ne prétendent pas représenter un recalcul intermédiaire inexistant.

Les formules restent C + E − S. E provient des affectations validées et actuelles,
jamais de la somme des corrections. `source_amount`, `retained_amount`,
`business_calculation`, le contrôle global et les définitions du cadrage sont
inchangés. Le cas isolé 2 200 → 2 000, affecté à Sage 2 000, conserve la source
2 200, confirme 2 000 et produit un écart nul.

Les calculs serveur restent en Decimal. Une correction doit conserver le signe
source et la précision au centime. Un montant Sage à neuf décimales incompatible
avec l'égalité exacte d'une correction active est refusé explicitement ; aucun
arrondi implicite ni nouvelle tolérance. Le parcours individuel historique sans
correction ne reçoit pas de nouvelle obligation générale d'égalité.

## Interface et recette

Aucune refonte graphique : champs et listes existants sont raccordés aux
services. La justification apparaît lors d'une modification ; un alignement
exact peut être confirmé. Les brouillons des deux modes restent séparés.
Les erreurs conservent les montants, affectations, justification et UUID.
Les gardes de soumission bloquent une requête incomplète et les doubles envois.

Les tests ciblés couvrent persistance individuelle/collective, compensation,
total modifié, groupe partiel, no-op, justification, signe/précision, conflit,
rejeu puis révision KEEP/SOURCE, et rollback injecté à plusieurs étapes.
La recette HTTP vérifie aussi conservation des saisies après erreur puis succès.
La recette Edge utilise des pages synthétiques, sans base métier : cas isolé,
groupes petits/grands, écarts compensés, correction existante, groupe partiel,
montants négatifs et nuls, avec contrôle des trois largeurs d'écran existantes.

Les résultats définitifs des vérifications et mesures figurent ci-dessous.

## Vérifications exécutées

- SQLite : suite de 135 tests ciblés, 130 réussis, 5 cas de verrous réels
  PostgreSQL ignorés, incluant multiples et cohérence des pièces.
  Après indexation des preuves : 94 tests ciblés supplémentaires de non-régression
  (multiples, validation automatique et opération), 91 réussis et 3 ignorés.
- PostgreSQL : suite de 92 tests couvrant les mêmes parcours et les mécanismes
  d'import PostgreSQL ; 91 réussis, un échec de fixture corrigé (la modification
  du nom d'une campagne de test nécessitait de resigner son inventaire Sage).
  Réexécution des deux tests de concurrence et du cas individuel avec cadrage :
  3 réussis, dont publication réelle concurrente sous `publication_lock`.
  Le contrat HTTP individuel et son rejeu sont également vérifiés (1 test réussi).
  Après optimisation du chargement des groupes : 77 tests PostgreSQL réussis
  (opération, groupe, multiples et cohérence des pièces).
- Edge : 308 assertions sur 9 fixtures et mises en page 390, 1 024 et 1 440 px.
  Après précision des messages d'égalité au centime : recette ciblée du groupe
  avec corrections compensées, 25 assertions et les trois largeurs réussies.
- `manage.py check` et `makemigrations --check --dry-run` : aucun problème,
  aucune migration. `git diff --check` : conforme. Ruff est conforme sur les
  nouveaux modules et outils ainsi que les modules de groupe/présentation.
- La suite globale du dépôt n'a pas été relancée : les vérifications portent sur
  les services modifiés et leurs dépendances métier, sans tests supplémentaires
  des fonctionnalités hors périmètre.

Commandes de recette :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py test reconciliation.test_review_operation reconciliation.test_review_workspace reconciliation.test_group_review reconciliation.test_business reconciliation.test_incomplete_workflow --settings=config.import_test_settings --noinput
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tools/render_group_review.py --suite
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tools/check_group_review_browser.py .work_app/group-review-preview.html --suite
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tools/benchmark_review_operation.py
```

Pour PostgreSQL, utiliser les variables `IMPORT_TEST_POSTGRES=1`,
`IMPORT_TEST_HOST`, `IMPORT_TEST_PORT`, `IMPORT_TEST_DB`, `IMPORT_TEST_USER`,
`IMPORT_TEST_PASSWORD` du serveur de test. Ces réglages créent et détruisent une
base Django préfixée `test_`, jamais la base métier. Les rendus navigateur
utilisent une base SQLite isolée.

## Mesures de performances

Mesures locales sur PostgreSQL, données synthétiques v3 avec inventaire Sage,
un projet et une pièce. Chaque ligne Atlas 50 est explicitement corrigée à 49
et affectée à une écriture Sage 49 distincte. Préparation de la fixture/import
et du formulaire exclue ; services de correction/validation et finalisation
financière inclus. La transaction parente de la fixture est annulée ensuite :
le coût du commit disque final n'est pas mesuré.
Le compteur inclut toutes les requêtes SQL des services, sans conserver leurs
textes en mémoire. Les durées dépendent de la machine et ne constituent pas un SLA.

| Lignes | Durée (s) | Requêtes | Recalcul financier | Actualisation projet |
|---:|---:|---:|---:|---:|
| 1 | 0,303 | 175 | 1 | 1 |
| 10 | 1,670 | 940 | 1 | 1 |
| 30 | 5,008 | 2 640 | 1 | 1 |
| 100 | 29,405 | 8 590 | 1 | 1 |
| 300 | 2 818,271 | 25 590 | 1 | 1 |

Ces mesures incluent les chargements groupés, le cache de fraîcheur et le
verrou consultatif d'entrée de publication. L'attente de celui-ci dépend d'une
éventuelle publication concurrente.

La première mesure, avant optimisation des contrôles de fraîcheur, donnait
62,265 s et 18 488 requêtes pour 100 lignes. Une première tentative à 300 lignes
a été interrompue pour corriger le chargement répété des preuves de groupe,
puis la mesure a été relancée. Le nombre de recalculs financiers
et de reconstructions de cadrage reste constant. Le coût des contrôles et
snapshots individuels reste élevé pour les très grands groupes : les preuves
Sage et contextes de groupe sont encore examinés plusieurs fois. Une prochaine
optimisation pourra mutualiser ces lectures sans supprimer les vérifications
individuelles ni modifier les règles financières. Cette limite est distincte
de la mutualisation du recalcul financier, effectivement livrée et vérifiée.

La durée murale brute à 300 lignes est d'environ 47 minutes sur cette exécution
locale. Elle n'est pas acceptable comme objectif de latence utilisateur. Le
compteur confirme un coût SQL approximativement linéaire et un seul recalcul,
mais cela ne suffit pas à garantir un temps raisonnable pour ces volumes.
Le coût CPU et le temps par sous-service n'étaient pas instrumentés dans cette
mesure : il reste à profiler décisions, diagnostics, sérialisation des preuves
et écritures des snapshots avant toute promesse de performance sur de tels
groupes. Aucun seuil artificiel ni traitement partiel n'a été ajouté pour
masquer cette limite. La validation de 300 lignes a néanmoins abouti avec les
300 décisions et la finalisation financière unique.

Recette manuelle recommandée : traiter 2 200 → 2 000, les deux corrections
compensées 26 161/140 → 25 461/840, puis un total 10 200 → 10 000 ; vérifier
contrôle de pièce et cadrage projet. Réviser une seule ligne avec KEEP, puis
SOURCE, et vérifier que les autres décisions restent présentes. Enfin, ouvrir
deux fois le groupe puis publier une campagne ou valider dans l'autre fenêtre :
la proposition obsolète doit être refusée et les saisies rester visibles.

## Imports et préparation du lot 2

Les règles de `carry_business_actions` sont conservées. Une correction active
peut être reprise si sources, identité, politique et auteur restent compatibles ;
sinon le mécanisme existant produit une proposition de reprise. Les annulations
ne sont pas reprises. L'UUID d'opération appartient à sa campagne.

Les nouvelles validations utilisent `ControlContribution` et les snapshots de
revue ; elles ne créent pas un `ManualReconciliation` équivalent. La reprise
d'une correction ne garantit donc pas à elle seule une validation corrigée
actuelle dans la campagne suivante. Le lot 2 devra coordonner corrections,
bases de décision, preuves Sage et reprise des validations, sans effacer les
sources ni rejouer l'opération de la campagne précédente. Aucune absorption
d'une correction répercutée dans Atlas, règle de réexamen ou évolution d'export
n'est introduite ici.
