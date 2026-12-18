# Lot A — Moteur d'export asynchrone

Implémentation du 18 décembre 2026. Le nouveau parcours utilise PostgreSQL,
un worker d'export dédié et un stockage privé filesystem/PVC ou S3/Cellar.
Le parcours HTML actuel conserve son fonctionnement et ses protections.
Aucune infrastructure distante, interface graphique ou règle de rapprochement
n'a été modifiée. Aucun benchmark massif n'a été exécuté.

## Composants livrés

- `ExportRequest` : propriétaire, campagne, projets figés, emplacement, taille,
  réservation de stockage, heartbeat et échéance technique. Quatre états :
  En attente, En cours, Disponible, Échec. Aucun historique fonctionnel.
- Admission sérialisée en PostgreSQL et contrainte unique sur le créneau actif :
  une demande en attente/en cours au maximum, sans file illimitée. Les résultats
  disponibles n'empêchent pas une nouvelle demande si le quota permet sa réservation.
- Verrou de session global propre aux exports, distinct des imports et de la
  conservation. Un moniteur conserve cette session et actualise le heartbeat
  hors de la transaction de photographie. Perdre sa session provoque l'arrêt
  du processus de production ; une vérification synchrone précède la publication.
- Superviseur au premier plan lançant un sous-processus de fabrication. Budget
  de génération puis budget de publication distincts, arrêt SIGTERM puis arrêt
  forcé au besoin. Une interruption devient un échec relançable, sans reprise
  d'un ZIP partiel. La purge récupère les demandes abandonnées uniquement après
  acquisition du verrou global : un heartbeat ancien ne suffit jamais à tuer
  logiquement une génération encore verrouillée.
- Réservation maximale du résultat avant fabrication ; passage à sa taille
  réelle après publication. Une suppression en échec conserve la réservation
  jusqu'au nettoyage réussi. La suppression d'un compte ne libère donc pas
  prématurément son espace. La référence à une campagne ne bloque pas sa
  suppression par les mécanismes existants ; le fichier devient alors inaccessible.
- XML et XLSX temporaires dans un répertoire privé par demande. Contrôles
  périodiques de disque pendant l'écriture et la compression, nettoyage en
  sortie, après redémarrage et par purge des orphelins. Publication filesystem
  par renommage après copie complète ; objet S3 seulement après finalisation.
- Téléchargement authentifié en flux, répété jusqu'à l'échéance, sans URL publique.
  Baux persistants et verrous partagés PG pendant le transfert ; la purge prend
  un verrou exclusif non bloquant. Si l'échéance passe pendant un transfert,
  le fichier reste protégé et est supprimé après le dernier transfert actif.
- Conservation bornée à une heure et au prochain minuit en `TIME_ZONE`.
  Les corrections/validations ultérieures n'invalident pas la photographie.
  Les contrôles existants de campagne, maintenance et droits restent appliqués.

Les primitives réutilisées sont le client S3 et la classification des erreurs
de `imports_app/storage.py`, ainsi que les principes de verrou de session,
heartbeat et supervision déjà employés pour les imports. Ni `MatchingJob`, ni
sa file, ni son worker, ni ses règles métier n'ont été modifiés.

La reconstruction existante, les 31 colonnes, les lots, `write_only`, la
transaction `REPEATABLE READ READ ONLY`, la garde de rétention et le contrôle
indépendant final sont réutilisés. Les budgets du différé sont explicites ;
le `statement_timeout` SQL individuel de 20 secondes est conservé.

## Fichiers et migration

Tous les chemins applicatifs suivants sont relatifs à `app-suivi-reconciliation/`.

| Fichiers | Rôle |
| --- | --- |
| `reconciliation/export_models.py`, `reconciliation/models.py` | Demande, créneau actif, baux de téléchargement et enregistrement des modèles |
| `reconciliation/migrations/0041_exportrequest_exportdownload_and_more.py` | Deux nouvelles tables, unicité et contrainte de cohérence état/créneau |
| `reconciliation/export_jobs.py` | Admission, exécution, verrou/heartbeat, quotas, transfert et purge |
| `reconciliation/export_storage.py` | Publication, lecture et suppression filesystem/PVC ou S3, espace `exports/` |
| `reconciliation/export_async_views.py`, `reconciliation/urls.py` | Endpoints destinés au lot B |
| `reconciliation/jdd_export.py`, `reconciliation/corrected_jdd_excel.py` | Budgets différés et contrôles pendant la compression ; contenu métier inchangé |
| `reconciliation/management/commands/export_worker.py` | Superviseur permanent et purge périodique |
| `reconciliation/management/commands/run_export.py` | Sous-processus interne, une tentative |
| `reconciliation/management/commands/purge_exports.py` | Purge autonome, utilisable par un ordonnanceur |
| `config/settings.py` | Paramètres et validation des configurations |
| `reconciliation/test_export_async.py` | Tests ciblés avec données synthétiques légères |

Appliquer la migration avant de lancer les processus avec cette version :

```text
python app-suivi-reconciliation/manage.py migrate --noinput
python app-suivi-reconciliation/manage.py export_worker --poll-seconds 5
python app-suivi-reconciliation/manage.py purge_exports
```

`export_worker --once` exécute un passage du superviseur. `run_export` est une
commande interne : en exploitation, utiliser le superviseur pour disposer de
la borne de temps externe. Le worker exige PostgreSQL, y compris en développement
local avec stockage filesystem. SQLite sert aux fixtures légères ; ses verrous
locaux ne constituent pas une garantie multi-instance.

## Configuration

| Variable | Défaut |
| --- | --- |
| `EXPORT_MAX_ROWS` | `1048575` |
| `EXPORT_MAX_BYTES` | `700000000` octets |
| `EXPORT_MAX_SECONDS` | `3600` secondes |
| `EXPORT_TEMP_BYTES` | `16106127360` octets, soit 15 Gio |
| `EXPORT_STORAGE_BYTES` | `3221225472` octets, soit 3 Gio |
| `EXPORT_RETENTION_SECONDS` | `3600`, maximum une heure, borné aussi au minuit local |
| `EXPORT_PURGE_SECONDS` | `900`, intervalle maximal configurable de 15 minutes |
| `EXPORT_HEARTBEAT_SECONDS` | `5` |
| `EXPORT_STALE_SECONDS` | `120`, notamment pour une demande jamais prise en charge |
| `EXPORT_STORAGE_SECONDS` | `900`, budget distinct de publication sur stockage |
| `EXPORT_TRANSFER_SECONDS` | `3600`, budget de lecture du téléchargement |
| `EXPORT_STORAGE_BACKEND` | `filesystem`, ou `s3` |
| `EXPORT_ROOT` | `BASE_DIR/var/exports`, privé, partageable par PVC |
| `EXPORT_TEMP_ROOT` | `BASE_DIR/var/export-tmp`, disque de fabrication |
| `EXPORT_S3_BUCKET` | Valeur de `MATCHING_S3_BUCKET`, surcharge possible |

S3 réutilise `CELLAR_ADDON_HOST`, `CELLAR_ADDON_KEY_ID`,
`CELLAR_ADDON_KEY_SECRET` et les délais de connexion/lecture existants du client
source. Le préfixe `exports/<UUID>/result.xlsx` est distinct des imports.
Le backend et la racine/bucket sont enregistrés par demande ; changer le défaut
ne déplace pas les fichiers déjà créés. Les répertoires imports, exports et
temporaires ne doivent ni se confondre ni s'imbriquer.

Les paramètres `JDD_EXPORT_*` historiques restent propres au parcours synchrone
actuel : 1 000 lignes, 20 s et 32 Mio. Le nouveau parcours ne les consulte pas
pour fixer ses plafonds. Le seul plafond de lignes supplémentaire est celui
du contrat Excel. Aucun dépassement ne tronque les données.

CPU et RAM sont des paramètres d'infrastructure à appliquer au lot C :
réservation 1 vCPU/1 Gio, limites 2 vCPU/2 Gio pour le worker. Le quota temporaire
applicatif surveille les fichiers ; un quota de volume reste nécessaire pour
une borne physique stricte, sans dépassement entre deux contrôles. Prévoir
15 Gio réellement utilisables, les surcoûts du filesystem et l'espace des
résultats ; le contrôle d'admission tient compte des espaces partageant un disque.

## API pour le lot B

Sous `/rapprochements/exports/async/` :

| Méthode et suffixe | Contrat |
| --- | --- |
| `GET preview/` | Filtres du formulaire existant (`mode`, `departments`, `projects`, `matrix`), comptage différé et sélection signée valable 900 s |
| `POST requests/` | Champ formulaire `selection`, CSRF obligatoire ; réponse 202 avec UUID, état et liens, ou 409 explicite si occupé/quota insuffisant |
| `GET current/` | Dernière demande du compte, pour retrouver le travail après reconnexion |
| `GET <UUID>/` | État technique et lien de téléchargement quand disponible |
| `GET <UUID>/download/` | XLSX en flux et cache `private, no-store` ; téléchargements répétés possibles |

Les endpoints relisent les droits côté serveur. Les demandes sont privées au
superadministrateur actif qui les a créées ; un autre superadministrateur ne
peut pas utiliser leur UUID. Le worker recontrôle aussi propriétaire/droits à
la prise en charge et à la publication. Le fichier ne devient téléchargeable
qu'après validation et publication. Après purge, l'UUID renvoie 404 ; pas de
cinquième état fonctionnel « expiré ». L'interface actuelle n'est pas raccordée
à ces endpoints dans ce lot.

## Validation ciblée

Tests exécutés sur de petites fixtures, avec simulations des dépassements :

- PostgreSQL 18 jetable local, limité à 1 Gio/2 CPU : **67 tests distincts
  réussis**, répartis entre le nouveau module (23), les exports HTTP existants
  (15), le writer Excel (8), la reconstruction JDD (18) et trois scénarios
  d'import existants. La dernière exécution du module asynchrone valide
  notamment le vrai sous-processus du superviseur contre la base de test isolée.
- Vérification initiale SQLite : **44 tests, 38 réussis et 6 ignorés** car
  spécifiques à PostgreSQL. Ces six scénarios ont été exécutés sur PostgreSQL.
- S3 : génération, lecture en flux, ACL privée et suppression avec Moto,
  sans accès à Cellar réel.
- Scénarios couverts : admissions concurrentes, verrou global et perte de
  session, révocation avant exécution et après upload, conformité des cellules
  avec le moteur historique, quotas, durée, disque, échecs de suppression,
  reprise après interruption, téléchargements répétés, échéance pendant deux
  transferts et verrou encore actif après expiration du bail, minuit local,
  orphelins, CSRF et conservation de la photographie après correction.
- Ruff sur les composants modifiés du moteur, vérification des migrations
  (`makemigrations --check --dry-run`) et `git diff --check`.

La sélection de non-régression des imports couvre
`ManualImportTests.test_upload_and_duplicate`,
`test_invalid_file_rolls_back_and_releases_slot` et `test_worker_is_serialized`.
Les suites lourdes et les tests des plateformes déployées n'ont pas été lancés.

Commande principale de recette PostgreSQL, après configuration des variables
`IMPORT_TEST_*` vers la base jetable exclusivement :

```text
python app-suivi-reconciliation/manage.py test reconciliation.test_export_async reconciliation.test_jdd_export_http reconciliation.test_corrected_jdd_excel reconciliation.test_corrected_jdd imports_app.test_jobs.ManualImportTests.test_upload_and_duplicate imports_app.test_jobs.ManualImportTests.test_invalid_file_rolls_back_and_releases_slot imports_app.test_jobs.ManualImportTests.test_worker_is_serialized --settings=config.import_test_settings --noinput
```

## Réserves et prérequis des lots B et C

**Lot B :** brancher sélection/création, consultation de l'état courant,
reconnexion et téléchargement sur ces endpoints. Présenter les refus de
capacité et erreurs sans créer d'historique ou de gestion d'archives.

**Lot C :** appliquer la migration, démarrer le worker séparément des imports,
configurer PVC privé partagé ou bucket Cellar privé, ressources et quotas disque,
et programmer `purge_exports` toutes les 15 minutes indépendamment du worker.
Le superviseur purge déjà au démarrage et périodiquement, y compris pendant une
génération, mais un ordonnanceur indépendant protège contre son indisponibilité.
Vérifier la stabilité des sessions PostgreSQL : les advisory locks exigent une
connexion de session, sans pooler en mode transaction. Les connexions dédiées
bornent connexion/instructions et désactivent leur expiration de session inactive.

La purge et le nettoyage immédiat supposent que base et stockage soient
accessibles. Une interruption brutale exige le retour d'un worker/ordonnanceur
pour effacer les résidus. Les erreurs sont journalisées et les réservations
conservées tant que la suppression échoue. Un transfert déjà commencé peut
finir après minuit ; aucun nouveau transfert ne démarre après l'échéance.
Les octets déjà envoyés ne sont pas révocables.

Sur Clever Cloud, le différé élimine l'attente de fabrication de la requête
HTTP, mais ne résout pas une éventuelle borne de transfert de 700 Mo. Vérifier
le délai du proxy, la commande Gunicorn, le débit réel et le comportement de
transfert ; adapter leurs délais ou le proxy si nécessaire. Aucune reprise HTTP
par plages ni URL présignée n'est introduite dans ce lot. Voir le
[rapport de dimensionnement](export_jdd_dimensionnement_20261218.md).

Les limites 700 Mo/60 minutes constituent des budgets d'admission et d'exécution,
pas une certification de capacité. Une recette Linux représentative, les quotas
physiques et les vérifications Onyxia/Cellar restent au lot C.
