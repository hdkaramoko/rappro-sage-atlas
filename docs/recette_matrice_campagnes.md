# Matrice par campagne — implémentation et recette

## Comportement livré

La génération standard lit le référentiel une fois, déduplique et trie ses codes,
puis embarque sa liste complète dans l'en-tête JSONL v3 :

```json
{"type":"campaign","schema_version":3,"matrix_policy":"project-matrix-v1","matrix_projects":["P01","P03","P99"]}
```

Extrait synthétique ; les autres propriétés existantes de l'en-tête sont conservées.
Cette liste n'est pas une écriture et ne change aucun compteur financier. Les empreintes
du flux et du fichier la couvrent ; les signatures métier et les preuves historiques
restent indépendantes. Un changement de liste seul produit donc un nouvel import.

Chaque campagne possède son référentiel complet. La publication remplace le périmètre
actif d'un seul coup avec les écritures. Les interruptions, abandons et échecs conservent
la campagne publiée ; les reprises ne dupliquent pas les codes. Les consultations
utilisent `is_current` et le gestionnaire des campagnes publiées, jamais le plus grand ID.
Un ancien flux **compatible avec le contrat existant**, sans les deux champs Matrice,
reste importable ; le filtre est désactivé avec l'aide prévue et sans héritage.
Les formats déjà obsolètes avant cette évolution restent soumis aux contrôles existants.

« Oui » teste l'appartenance exacte du code normalisé ; « Non » exige un code identifiable
absent de la liste ; « Tous » conserve le périmètre existant. Les codes inutilisés, comme
P99, restent dans le référentiel sans créer de projet métier. Les projets réellement
présents seulement dans SAGE sont synchronisés par lots dans Project, sans attribution
de portefeuille ni modification des libellés existants.

## Excel et génération

Aucun classeur Matrice réel trouvé dans `data/inputs` pendant cette intervention.
Convention : `data/inputs/Projets_matrice.xlsx`, première feuille, en-tête exact
`Code projet` sur la première ligne. Options : `--matrix-projects`, `--matrix-sheet`,
`--matrix-column`. Codes complets, espaces périphériques nettoyés, casse normalisée,
séparateurs conservés. Saisir les codes en texte, notamment ceux commençant par zéro.
Un entier avec un masque Excel simple `000…` conserve aussi ses zéros affichés.
Les formules sont refusées : fournir des codes explicites.

Une absence, une lecture impossible, une feuille absente, une colonne absente ou
dupliquée, ou une liste vide bloque avant remplacement de la sortie. Les doublons,
codes absents des deux sources et absence totale de correspondance sont signalés.

Commande depuis la racine du dépôt, après fourniture du premier classeur réel :

```powershell
.venv/Scripts/python.exe -m reconciliation.main --atlas data/inputs/JDD.xlsx --sage data/inputs/ZLISTPJT.csv --matrix-projects data/inputs/Projets_matrice.xlsx --review-output output/propositions.jsonl --year 2026 --atlas-projects data/inputs/ProjetAtlas.xlsx --department-mapping data/inputs/transcodification.xlsx
```

Cette commande de génération réelle n'a pas été exécutée. Pour reproduire la recette
avec un petit classeur et des extractions entièrement synthétiques :

```powershell
.venv/Scripts/python.exe -m examples.matrix_fixture .work_app/matrix-recette
```

Avant le premier usage réel : contrôler feuille/en-tête, codes texte et zéros initiaux ;
examiner les avertissements ; comparer la liste dédupliquée de l'Excel à
`matrix_projects` dans la première ligne du JSONL ; vérifier plusieurs projets présents
des deux côtés, uniquement Atlas et uniquement SAGE, puis les résultats Oui/Non/Tous
sur une base de recette avant import opérationnel.

## Migration et import

Migration `reconciliation.0039_campaign_matrix_projects` : table de codes prioritaires
avec FK campagne en cascade et unicité `(campaign, project_code)`. L'index unique sert
aux tests d'appartenance et aux lectures par campagne ; aucun index FK redondant ajouté.
Le garde PostgreSQL de conservation existant est installé sur la nouvelle table.
Aucune campagne ancienne n'est requalifiée, aucun lien vers les anciens inventaires
n'est introduit et aucun mécanisme de purge n'est activé.

Commandes opérateur depuis la racine, sur l'environnement choisi :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py migrate
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py import_review_bundle output/propositions.jsonl
```

L'interface d'import et son worker existants restent utilisables. Le JSONL suffit :
aucun rechargement d'Excel dans Equinoxe. SQLite transporte la nouvelle table dans sa
copie privée puis ses lots cachés ; l'import reprenable prépare la liste dans la campagne
candidate. Ces commandes n'ont été exécutées que via les tests sur bases isolées.

## Écrans et actions

Filtre natif Matrice près de Département/Pôle/Projet dans Envoyé SAGE, Sans rapprochement
(parcours du contrôle financier), Contrôle financier, Comptabilisés incomplets,
Focus ODS et ses lignes générées, Cadrage comptable. Le sélecteur d'export JDD applique
aussi l'intersection au portefeuille ou à la sélection explicite ; le téléchargement
conserve la liste de projets signée et les contrôles de droits existants.

Prédicat serveur partagé via une sous-requête `EXISTS` indexée, avant agrégation et
pagination. Navigation et liens de retour transportent le filtre ; son changement
réinitialise la page. Les empreintes de sélection ODS comprennent Matrice et la campagne.
Les sélections explicites/globales et confirmations d'aperçus sont contrôlées dans le
périmètre serveur, y compris pour les suppressions de lignes générées.

## Fichiers

- Contrat/générateur : `reconciliation_contract/matrix.py`, `reconciliation/matrix.py`,
  `reconciliation/main.py`, `reconciliation/exporters/review.py`.
- Import et stockage : `reconciliation/models.py`, migration `0039`, `campaigns.py`,
  `review_import.py`, `import_batches.py`, `imports_app/resumable.py`, `sqlite_staging.py`
  dans `app-suivi-reconciliation`.
- Filtre/UI : `reconciliation/matrix.py`, `organization_cascade.py`, `export_views.py`,
  `salary_ux.py`, `salary_views.py`, `journey.py` et composants/templates associés.
- Recette : les deux `test_matrix.py` Django, `tests/test_matrix.py`,
  `imports_app/sqlite_scenarios.py`, `examples/matrix_fixture.py`. Les fixtures CLI
  existantes et trois tests CLI fournissent désormais leur petit Excel synthétique.
- Documentation : ce compte rendu et `app-suivi-reconciliation/README.md`.

## Vérifications et limites

- Générateur : **382 tests réussis, 2 ignorés**, suite complète
  `.venv/Scripts/python.exe -m pytest -q`.
- PostgreSQL 18 : **107 tests réussis** dans la sélection élargie (filtres, navigation,
  export, reprise, validations/corrections). Dernière passe ciblée après ajustements :
  **13 tests Matrice réussis**, incluant l'absence du projet dans les deux inventaires
  en N+1, son retour hors liste et le garde SQL de conservation.
- SQLite mémoire : sélection élargie **70 tests, succès, 3 ignorés** ; dernière passe
  Matrice/export/ODS **28 tests, succès, 3 ignorés**.
- SQLite disque : scénario Matrice de copie privée, interruption de staging,
  nettoyage des seuls lots candidats et nouvelle bascule : **1 test réussi**.
- Coût SQL du prédicat constant entre le petit périmètre et 1 000 projets : une
  lecture de campagne et une requête ensembliste, sans requête par ligne.
- `makemigrations --check --dry-run` : aucun écart ; Ruff sur les nouveaux modules
  et tests : succès ; `git diff --check` : succès.

Commande ciblée reproductible depuis la racine :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py test reconciliation.test_matrix imports_app.test_matrix --settings=config.import_test_settings --noinput
```

Pour PostgreSQL local, définir auparavant `IMPORT_TEST_POSTGRES=1`,
`IMPORT_TEST_PORT=55438`, `IMPORT_TEST_DB=imports_local`,
`IMPORT_TEST_USER=imports_local`, `IMPORT_TEST_PASSWORD=imports_local_only`.
Le runner crée et détruit sa base de test ; il ne charge aucune campagne métier.

La suite PostgreSQL plus large (123 tests) rencontre deux erreurs **reproduites sur
HEAD avant modification**, dans une copie isolée :
`test_historical_details_are_hidden_outside_authorized_portfolio` modifie une preuve
historique immuable ; `test_exact_entry_current_confirmation_and_constant_batch_queries`
dépasse un champ de 64 caractères. Le scénario disque existant
`test_lot2_correction_prevents_publication_of_a_stale_import` échoue également sur
HEAD (écriture Sage déjà affectée). Les consultations d'inventaire réduit de certains
tests intercampagnes utilisent en outre `JSON contains`, indisponible sur SQLite.
Ces défauts hors lot restent à traiter séparément ; les journaux sont conservés dans
`.work_app/matrix-*.log`, dont les comparaisons `matrix-baseline-*`.

La recette HTTP valide les composants rendus et les actions serveur ; aucune recette
visuelle interactive dans un navigateur ni vérification du premier Excel réel effectuée.

Aucun import complet de production, déploiement ou purge. Aucun classeur métier versionné.
Les essais utilisent des classeurs synthétiques, SQLite mémoire et disque ainsi qu'un
PostgreSQL 18 local de test (`compose.test.yml`, port 55438).
