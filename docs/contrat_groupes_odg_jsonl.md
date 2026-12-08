# Groupes ODG à l'export — contrat requis

Le JSONL conserve `schema_version: 3` et utilise le mécanisme de capacités du
dépôt. L'import exige désormais exactement les capacités `sage_inventory_v1`
et `odg_initial_groups_v1`, `odg_plan_version: 1` et
`odg_matching_policy: odg-accounted-cascade-v1`. Cette dernière propriété est
distincte de `odg_policy`, marqueur interne d'application effective dans Django.
Un ancien fichier est refusé avant tout effet métier, même sur une base vide.
Une ancienne application refuse la nouvelle capacité : elle doit être mise à
jour avant l'exporteur. Les exports sans inventaire complet produits par des
appels historiques à l'API Python ne sont plus importables ; l'option CLI
`--legacy-review-output` est explicitement refusée.

## Composition et preuves

Ordre des sections : en-tête, inventaire Atlas, historique BAP facultatif,
inventaire SAGE complet, plans ODG, propositions, contrôles sources, marqueur
final. Un enregistrement `{"type":"odg_plan","data":...}` couvre chaque projet
ayant des ODG comptabilisées. Aucun projet supplémentaire ou plan manquant
n'est accepté. Les plans sont conservés dans `CampaignOdgPlan`, séparément des
contrôles effectifs.

Chaque plan contient :

- `project_code`, `policy`, `enabled`, `inputs_sha256`, `signature` ;
- les `protected_ids` Atlas et `reserved_refs` SAGE déterminables à l'export ;
- `result` : résultat du moteur partagé, avec groupes, règle R1/R2/R3,
  nature collective/individuelle, identité, clé, membres Atlas et références
  SAGE, totaux signés, risques, alias, traces, résiduels Atlas et étapes ;
- `sage_residuals` : références et identités des enregistrements SAGE non
  consommés, éligibilité, motif d'exclusion et réservation.

Le footer ajoute `odg_plan_count`. Les plans participent à l'empreinte globale
SHA-256 au même titre que les inventaires et propositions. Leur signature est
une empreinte d'intégrité, pas une signature d'authentification.

Les inventaires complets restent les preuves sources. Les clés d'origine se
retrouvent avec `control_identity()` pour Atlas et `data.control_key` pour
SAGE. La colonne SQL `control_key` porte l'affectation effective, qui peut
changer sans modifier la photographie source. Libérer un groupe restaure ces
clés sources. Les clés partagées avec des pièces hors ODG restent protégées.

Les contrôles `MultipleControl` du JSONL restent nécessaires aux validations
automatiques et aux décisions de revue ; ils ne sont pas les groupes effectifs
`CampaignGlobalControl` utilisés pour le cadrage.

## Règles et contexte

La population est celle des ODG Atlas comptabilisées et des candidats SAGE
ODG du parcours de référence. R1 utilise tiers/libellé, R2 pièce/tiers et R3
pièce, toujours à projet/exercice identiques. Les groupes collectifs précèdent
les individus à chaque étape ; les écritures sont consommées successivement.
La tolérance reste 0,01 EUR, avec les montants signés. Les normalisations,
alias `NA...`, contrôles de date, éligibilité et unicité viennent du moteur
partagé. Le contexte des codes tiers Atlas couvre tous les projets ODG.

L'export met les inventaires canoniques dans un temporaire SQLite indexé puis
travaille projet par projet. Le tri des candidats, groupes et protections
garantit une composition déterministe ; l'horodatage de l'en-tête peut changer.
Le temporaire est fermé explicitement, y compris sous Windows.

`inputs_sha256` couvre tous les candidats ODG du projet, leurs données utiles,
leurs clés sources, le contexte global des codes tiers, les protections et
réservations. Il couvre donc aussi les candidats concurrents non sélectionnés.
Les protections statiques comprennent les clés partagées hors ODG. Les décisions
humaines et contributions applicatives ne sont connues qu'à l'import.

## Application dans Django

L'import vérifie les empreintes, références, totaux, critères de règle,
éligibilité, unicité individuelle, composition collective, conservation des
populations et absence de double affectation. Il vérifie les plans contre les
inventaires réellement importés avant les validations applicatives.

Après validations automatiques, seuls les contrôles sources standard et les
clés partagées sont initialisés : la reprise intercampagne utilise leurs
capacités. C'est l'état intermédiaire nécessaire. Les contrôles ODG dédiés
sont différés, et les reprises manuelles peuvent matérialiser leurs propres
contrôles par `recalculate()` si nécessaire.

Les protections effectives conservent les sources du code de référence :
révisions métier, revues manuelles, événements de campagne, corrections,
liens d'inventaire et clés partagées. Les réservations comprennent les
allocations manuelles actives, les références des contributions de validation,
les écritures des clés partagées et celles des clés Atlas protégées. Les
critères de validité de ces ensembles n'ont pas été élargis.

Si l'empreinte des entrées effectives est identique, Django applique les
groupes exportés. Sinon il rejoue `match_odg()` sur tous les candidats du
projet avec le même contexte global. Il matérialise les groupes effectifs et
les résiduels, puis les index et le cadrage. Le résumé indique
`exported_projects` et `replayed_projects`. La qualification courante,
les corrections, la libération des groupes et l'historique restent applicatifs.

Le worker PostgreSQL stage les plans dans ses lots transactionnels et les
vérifie à nouveau à la publication. Le worker SQLite transfère leur table avec
les autres photographies dans son protocole de publication atomique. Un
checkpoint validé après un plan reprend sans nouvelle insertion. Une erreur de
publication annule les affectations et conserve la campagne courante précédente.

## Mise en service

1. Conserver les extractions et arrêter les anciens imports.
2. Mettre à jour ensemble application, worker et paquet partagé du contrat.
3. Reconstruire la base réelle et appliquer les migrations, dont
   `0030_campaign_odg_plan` et `0031_atlas_campaign_project_index` : cette
   intervention appartient à l'utilisateur. L'index borne les lectures de
   validation à un projet même avant les premières statistiques SQLite.
4. Mettre à jour l'exporteur, puis régénérer les JSONL depuis les extractions
   avec les paramètres annuels et exclusions voulus.
5. Importer via le worker habituel, contrôler le résumé et le cadrage.

Il n'y a pas de conversion automatique d'un ancien JSONL, ni de migration des
anciennes décisions de production. Les décisions créées après reconstruction
sont reprises entre les campagnes suivant les règles existantes.

## Commandes de recette isolée

Référence : commit `8e5103078a53e7bce605ec47ab0ad8f6529cc312`, extrait dans
`.work_odg/reference`. Les commandes suivantes ne reconstruisent pas la base
réelle. L'outil refuse les bases situées hors de `.work_odg`.

```powershell
New-Item -ItemType Directory -Force .work_odg | Out-Null
git archive --format=zip --output=.work_odg/reference.zip 8e5103078a53e7bce605ec47ab0ad8f6529cc312
.venv/Scripts/python.exe -m zipfile -e .work_odg/reference.zip .work_odg/reference
.venv/Scripts/python.exe tools/odg_parity.py export --checkout .work_odg/reference --bundle .work_odg/A_04122026.jsonl
.venv/Scripts/python.exe tools/odg_parity.py export --checkout . --bundle .work_odg/B_04122026.jsonl
app-suivi-reconciliation/.venv/Scripts/python.exe tools/odg_parity.py import --checkout .work_odg/reference --database .work_odg/A.sqlite3 --bundle .work_odg/A_04122026.jsonl --snapshot .work_odg/A.jsonl --project-index
app-suivi-reconciliation/.venv/Scripts/python.exe tools/odg_parity.py import --checkout . --database .work_odg/B.sqlite3 --bundle .work_odg/B_04122026.jsonl --snapshot .work_odg/B.jsonl --project-index
.venv/Scripts/python.exe tools/odg_parity.py compare --a .work_odg/A.jsonl --b .work_odg/B.jsonl --output .work_odg/diff.json
.venv/Scripts/python.exe tools/odg_parity.py audit --bundles data/outputs/campagne_28112026.jsonl data/outputs/campagne_04122026.jsonl .work_odg/A_04122026.jsonl .work_odg/B_04122026.jsonl --output .work_odg/audit.json
```

La comparaison produit le diff JSON, un CSV des groupes et membres par
projet/règle, et un CSV `_cadrage.csv` avec montants, écarts et états des
deux versions par projet. Les photographies incluent aussi les colonnes
d'état courant utilisées pour la navigation dans les contrôles.

Pour le périmètre du 28 novembre, ajouter `--excluded-prefixes` sans valeur aux
deux commandes d'export et utiliser d'autres noms de bases/fichiers. L'exercice
est 2026 ; les cinq sources sont lues dans `data/inputs`, ou dans le répertoire
fourni à `--inputs`. Le périmètre reste `atlas-complet`, le montant
`total_sage_charges` et la tolérance 0,01 EUR.

`--project-index` crée le même index physique Atlas campagne/projet/présence
dans les deux bases avant import. Pour A, c'est un réglage du seul environnement
de test ; le checkout de référence et ses règles ne sont pas modifiés. Pour B,
l'index est déjà déclaré par la migration 0031. Les états métier initiaux sont
vides dans les deux cas. Cette précaution évite que l'absence de statistiques
SQLite initiales transforme les lectures par projet en parcours de campagne.

Pour une recette de deux campagnes, exporter deux fichiers distincts par version
avec `--synthetic manual`. L'import accepte `--next-bundle` : il crée le même
lien manuel H→S1 avant la deuxième campagne, puis photographie le résultat.
Les fichiers et bases de test déjà présents sont réutilisés ; choisir de nouveaux
noms pour refaire une recette à partir de bases neuves.
