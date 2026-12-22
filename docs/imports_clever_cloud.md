# Imports reprenables sur Clever Cloud

Pour la mise à niveau complète et la restauration Onyxia, suivre désormais
[la procédure de continuité](deploiement-clever-cloud.md), qui coordonne les
deux workers, les fichiers et le rollback. Les sections ci-dessous décrivent
aussi les étapes historiques de livraison des imports.

Le paramètre web `SESSION_IDLE_TIMEOUT_SECONDS` vaut `1800` par défaut. Il peut
être déclaré dans les variables Clever Cloud puis appliqué au redémarrage de
toutes les instances web. Le stockage de session reste la base PostgreSQL partagée ;
aucun cache local ou affinité d'instance n'est nécessaire. Le suivi automatique
des imports ne prolonge plus la session. Voir [la gestion des sessions](ux_departements_sessions.md).

## Reconnexion S3 et continuité du worker — 2 décembre 2026

Les lectures de source utilisent un budget de reconnexion commun à la
vérification, au staging et à la publication, avec backoff exponentiel et jitter.
Le lecteur rouvre le flux à l'octet suivant effectivement reçu, avec `If-Match` ;
les lots et checkpoints restent transactionnels. Après arrêt du processus,
la reprise reste fondée sur le dernier checkpoint validé, après contrôle SHA-256.
Les erreurs permanentes ne sont pas retentées. Le budget épuisé laisse le job
reprenable manuellement, sans déclencher une nouvelle tentative globale automatique.
Le heartbeat continue et publie le suivi de reconnexion en base, sans dépendre
de S3. L'abandon et SIGTERM sont contrôlés pendant l'attente ; une requête réseau
déjà en cours reste limitée par ses timeouts.

| Variable | Défaut | Rôle |
| --- | --- | --- |
| `MATCHING_S3_MAX_RETRIES` | `8` | Reconnexions cumulées par tentative d'import |
| `MATCHING_S3_RETRY_BASE_DELAY` | `1` | Base du backoff, en secondes |
| `MATCHING_S3_RETRY_MAX_DELAY` | `30` | Plafond du délai avec jitter |
| `MATCHING_S3_RETRY_MAX_SECONDS` | `180` | Budget cumulé des requêtes échouées et des attentes |
| `MATCHING_S3_CONNECT_TIMEOUT` | `5` | Timeout de connexion, en secondes |
| `MATCHING_S3_READ_TIMEOUT` | `10` | Timeout de lecture réseau, en secondes |

Le budget ne limite pas la durée d'un import sain. Une requête déjà engagée
peut dépasser le budget restant jusqu'à ses timeouts. Les retries SDK sont
désactivés sur les lectures couvertes par ce budget et sur les écritures de suivi,
pour éviter leur multiplication ; le transfert initial conserve ses retries SDK.
Les écritures de suivi restent facultatives, y compris pendant la publication.
Une panne de heartbeat arrête la tentative courante sans arrêter le worker.
La publication conserve une transaction unique ; une reconnexion pendant cette
phase peut donc prolonger la transaction, dans les limites du budget.

Avant déploiement, arrêter les anciens workers, appliquer la migration
`imports_app.0007` avec `manage.py migrate --noinput`, puis redéployer web et
worker avec la même version. Cette migration ajoute uniquement le suivi JSON
`storage_retry`, sans modifier les données métier ni les checkpoints.

Pour **DEV**, **PREPROD** et **PROD**, dans la console de chaque application
Python web, conserver `MATCHING_JOB_RUNNER=supervised` et définir :

```text
CC_WORKER_COMMAND=uv run --frozen --no-dev python app-suivi-reconciliation/manage.py matching_worker --poll-seconds 5
CC_WORKER_RESTART=always
CC_WORKER_RESTART_DELAY=5
```

Les autres variables et commandes web/Task figurent ci-dessous. Appliquer les
valeurs S3 ci-dessus à chaque environnement, avec ses propres add-ons et bucket.
Redéployer après changement de variables ; vérifier dans les logs console que
le worker démarre. Les Clever Tasks restent réservées à la migration, au
diagnostic et au secours. Aucun déploiement distant n'est effectué ici.

Validation locale : suite imports SQLite (97 tests, 25 ignorés), suite
PostgreSQL avec campagnes et rapprochements multiples (147 tests, 1 ignoré),
puis 68 tests ciblés avec PostgreSQL et un service S3 Moto réseau, tous réussis.
Les tests supplémentaires couvrent aussi la reconnexion en publication,
l'épuisement avant staging, la reprise après rollback de publication et
l'abandon pendant un backoff avec heartbeat visible. Une recette sur Cellar
réel et un contrôle des variables déployées restent nécessaires.

## Déploiement de l'abandon coopératif — 1er décembre 2026

La demande persistante `cancel_requested_at` est commune aux sources PVC et
Cellar ; aucun objet S3 supplémentaire ni changement de configuration n'est
nécessaire. Voir le [mécanisme et l'audit court](imports_reprenables_onyxia.md#abandon-coopératif--1er-décembre-2026).

Arrêter proprement les anciens workers, appliquer `python manage.py migrate
--noinput` (migration `imports_app.0006`) avec la nouvelle version, puis relancer
web et workers sur cette même version. Conserver le bucket, les identifiants
Cellar et les réglages de rétention. Les demandes non confirmées sont traitées
au redémarrage du worker ; les imports abandonnés ne sont jamais repris.
Le nettoyage après rétention conserve les événements S3 de diagnostic tout en
supprimant les sources et les données intermédiaires expirées.

## Architecture et audit

L'audit de `imports_app/jobs.py`, `resumable.py`, `sqlite_staging.py`, des vues
et des commandes existantes a confirmé les garanties suivantes : verrou de
session PostgreSQL global, contrôle du propriétaire, heartbeat en base,
staging invisible, checkpoint et données du lot dans une même transaction,
publication métier atomique, retries bornés et signal SIGTERM.

Les dépendances au disque étaient la source JSONL, les chemins des vues,
les journaux et la progression. `storage.py` fournit maintenant un accès aux
artefacts filesystem/PVC ou Cellar. Chaque job mémorise son backend et son bucket.
Les anciens jobs restent sur filesystem après migration ; changer la variable
globale ne déplace pas leurs fichiers.

Sur Cellar :

- `matching/<UUID>/propositions.jsonl` : source durable ;
- `matching/<UUID>/progress.json` : dernière progression provisoire ;
- `matching/<UUID>/events/*.json` : journal immuable des phases/tentatives ;
- PostgreSQL : checkpoints, identités, inventaires intermédiaires, état du job.

Le worker n'a besoin d'aucun fichier local en mode PostgreSQL/S3. Le transfert
HTTP classique utilise encore un fichier temporaire Django avant l'envoi S3 ;
il n'est jamais utilisé pour reprendre un job. Le job n'est consommable qu'après
la fin du transfert S3 et le contrôle HEAD de la taille et des métadonnées.
Le SHA-256 complet et le contrat JSONL sont vérifiés par le worker avant staging.
Une métadonnée SHA-256 n'est pas une preuve d'intégrité du contenu côté S3.

Une reprise relit intégralement la source pour vérifier son SHA-256, puis ouvre
une lecture `Range` au checkpoint en octets pour les lots restants. L'ETag est
figé entre les ouvertures de cette tentative et transmis via `If-Match`.
L'ETag n'est jamais assimilé à un SHA-256 ou à un MD5 multipart.
La publication reste une transaction monolithique : une interruption pendant
cette phase la rejoue entièrement, en réutilisant le staging déjà validé.
Aucune règle métier de rapprochement, validation, ODG, ODS ou cadrage n'est modifiée.

## Variables

Configurer le même environnement sur l'application web et la Task associée.
Ne jamais recopier des identifiants de PROD dans DEV ou PREPROD.

| Variable | Valeur Clever Cloud / rôle |
| --- | --- |
| `MATCHING_STORAGE_BACKEND` | `s3` ; défaut `filesystem` |
| `MATCHING_JOB_RUNNER` | `supervised` ; défaut local `local` |
| `CELLAR_ADDON_HOST` | Hôte injecté par l'add-on, avec ou sans `https://` |
| `CELLAR_ADDON_KEY_ID` | Identifiant injecté par Cellar |
| `CELLAR_ADDON_KEY_SECRET` | Secret injecté par Cellar |
| `MATCHING_S3_BUCKET` | Nom du bucket privé déjà créé |
| `MATCHING_IMPORT_BATCH_SIZE` | `500` par défaut |
| `MATCHING_MAX_ATTEMPTS` | `3` par défaut ; ensuite reprise manuelle |
| `MATCHING_HEARTBEAT_TIMEOUT` | `120` secondes par défaut |
| `MATCHING_RETENTION_DAYS` | `30` jours par défaut ; nettoyage explicite |
| `MATCHING_JOB_ROOT` | Racine locale/PVC ; inutilisée pour les sources S3 |
| `FILE_UPLOAD_TEMP_DIR` | Facultatif ; temporaire HTTP uniquement |
| `POSTGRESQL_ADDON_HOST` | Hôte PostgreSQL injecté |
| `POSTGRESQL_ADDON_DB` | Base PostgreSQL injectée |
| `POSTGRESQL_ADDON_USER` | Utilisateur injecté |
| `POSTGRESQL_ADDON_PASSWORD` | Mot de passe injecté |
| `POSTGRESQL_ADDON_PORT` | Port injecté ; défaut `5432` |
| `DJANGO_ENV` | `production` sur les trois environnements distants |
| `DJANGO_DEBUG` | `false` |
| `DJANGO_SECRET_KEY` | Secret propre à l'environnement, partagé web/Task |
| `DJANGO_ALLOWED_HOSTS` | Domaines autorisés séparés par des virgules |
| `CSRF_TRUSTED_ORIGINS` | Origines HTTPS séparées par des virgules |
| `CC_PYTHON_VERSION` | `3.12`, compatible avec le projet racine |
| `CC_PYTHON_UV_RUN_COMMAND` | Commande web ci-dessous ; active le mode uv |
| `CC_POST_BUILD_HOOK` | Commande `collectstatic` ci-dessous, sur le web |
| `CC_WORKER_COMMAND` | Commande worker ci-dessous, web uniquement |
| `CC_WORKER_RESTART` | `always` |
| `CC_WORKER_RESTART_DELAY` | `5` secondes |
| `CC_RUN_COMMAND` | Commande ponctuelle, sur une application Task séparée |

Les alias existants `POSTGRES_HOST`, `POSTGRES_DB`, `POSTGRES_USER`,
`POSTGRES_PASSWORD`, `POSTGRES_PORT` restent acceptés. Aucun Redis/Celery.
La limite existante reste de 5 Gio par fichier.

## Commandes exactes

Les commandes partent de la racine du dépôt, avec `APP_FOLDER` non défini.
Le projet racine et son `uv.lock` contiennent les dépendances Django/S3.

Application web, `CC_PYTHON_UV_RUN_COMMAND` :

```sh
sh clevercloud/web-process.sh
```

Worker permanent, `CC_WORKER_COMMAND` :

```sh
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py matching_worker --poll-seconds 5
```

Clever Tasks, choisir une seule commande `CC_RUN_COMMAND` par exécution :

```sh
# Migration 0005 : storage_backend (défaut filesystem) et storage_bucket.
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py migrate --noinput
# Préparer les ressources statiques pendant le build web.
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py collectstatic --noinput
# Diagnostic des 20 derniers jobs ; aucune écriture.
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py matching_job_status
# Diagnostic approfondi : remplacer UUID par l'identifiant affiché dans le suivi.
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py matching_job_status UUID --verify-source
# Reprendre un job précis ou consommer au plus un job actif éligible.
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py run_matching_job UUID --resume
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py run_matching_job --resume
# Rétention : simulation puis suppression explicitement demandée.
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py cleanup_matching_jobs
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py cleanup_matching_jobs --apply
```

Sur une Task Python, renseigner aussi `CC_PYTHON_UV_RUN_COMMAND` avec la même
commande que `CC_RUN_COMMAND` pour activer uv. Ne pas y définir
`CC_WORKER_COMMAND` : une Task doit se terminer.

## Déploiement depuis la console

1. Créer trois applications **Python** distinctes, liées respectivement aux
   branches `dev`, `preprod`, `main`. Les workers Clever ne sont pas disponibles
   dans le runtime Docker ; le déploiement Docker/Onyxia existant reste distinct.
2. Pour chacune, lier son PostgreSQL et son Cellar ; créer un bucket privé
   distinct dans le dashboard Cellar. Utiliser des add-ons/identifiants séparés
   pour isoler les environnements. Ne pas activer une expiration automatique des
   sources de jobs encore reprenables.
3. Renseigner les variables ci-dessus. Ne pas activer le worker avant migration.
   Configurer le build web pour exécuter `collectstatic` avec la commande donnée.
   Conserver la configuration existante de service des statiques et de proxy.
4. Créer une application Python séparée, cocher **Task** dans **Information**,
   lier les mêmes add-ons et le même commit que le web. Exécuter la commande
   `migrate` via `CC_RUN_COMMAND` et vérifier la sortie dans les logs console.
5. Déployer/redéployer le web avec `CC_WORKER_COMMAND`. Clever lance le worker
   au premier plan sur chaque instance ; le verrou PostgreSQL sérialise aussi
   les anciens/nouveaux workers pendant un déploiement.
6. En DEV, importer une campagne de test, redémarrer l'application depuis la
   console pendant le staging et vérifier la reprise du même UUID. Comparer
   le résultat avec un import complet. Vérifier aussi une Task de diagnostic.
7. Répéter en PREPROD avec un volume représentatif et des données appropriées,
   puis promouvoir le même code en PROD après sauvegarde PostgreSQL et test
   des accès au bucket. Les comptes et données ne sont pas copiés entre bases.

Cette procédure est préparée ; aucun déploiement Clever Cloud n'a été effectué
par cette modification. Une recette sur Cellar réel reste nécessaire.

## Diagnostic et reprise sans SSH

Dans l'écran administrateur des imports, relever l'UUID, la phase, l'erreur,
les lots validés et le heartbeat. Le checkpoint en base fait référence ;
la progression S3 est une télémétrie facultative. Les exceptions complètes sont
envoyées aux logs de l'application Clever ; les phases sont conservées dans S3.
L'écran et le téléchargement du journal présentent au plus les 40 derniers
événements et 24 ko. Le reste reste consultable dans Cellar Explorer.

- Arrêt brutal ou redéploiement : le worker reprend automatiquement le job
  actif. Un lot non commité est annulé et rejoué.
- Retry épuisé ou erreur réparée : cliquer **Reprendre** ou lancer la Task
  `run_matching_job UUID --resume`. Ne pas créer un nouvel import pour reprendre.
- Worker toujours actif : le verrou refuse une exécution concurrente, même si
  le heartbeat semble ancien. Attendre sa fin ou redémarrer l'application.
- Source absente : le job attend une correction manuelle. Restaurer les octets
  originaux via Cellar Explorer à `matching/<UUID>/propositions.jsonl` dans le
  bucket indiqué par `matching_job_status`, vérifier le SHA-256 par la Task,
  puis reprendre. Un fichier différent sera refusé.
- Accès S3 refusé : vérifier les variables des add-ons et les droits du bucket,
  redéployer après correction, puis reprendre. Ne jamais publier le bucket.
- `UPLOADING` bloqué après arrêt du serveur web : aucun checkpoint exploitable
  n'existe ; abandonner ce transfert dans l'interface puis retransférer.
- Une erreur de validation impose de corriger la source et de créer un nouvel
  import ; ne jamais modifier une source dont des lots ont déjà été validés.
- Les jobs filesystem historiques exigent leur volume d'origine. Cette version
  ne migre pas automatiquement un historique PVC vers Cellar.

Le nettoyage ne cible que les jobs terminaux expirés. Les jobs RETRYABLE et
INTERRUPTED restent conservés ; leurs campagnes non publiées restent invisibles.

## Étude : upload multipart direct navigateur → Cellar

Faisable avec les API S3 multipart et des URL présignées. Cette version conserve
le formulaire HTTP ; le multipart automatique de boto3 concerne Django → Cellar,
et **ne supprime donc pas le risque de timeout du transfert HTTP initial**.
Le parcours direct navigateur n'est pas activé dans cette livraison.

Pour le réaliser : conserver une session de transfert PostgreSQL séparée des
MatchingJob, liée à l'administrateur, avec taille, SHA-256 attendu, clé aléatoire
et UploadId. Authentifier et protéger par CSRF les opérations d'initialisation,
signature des parts, finalisation et abandon. Limiter taille, nombre de parts,
durée et nombre de sessions ; ne jamais accepter une clé ou un UploadId arbitraire
du navigateur. Présigner uniquement UploadPart pour cette session et une durée
courte, avec contrôle d'intégrité de part compatible Cellar.

Restreindre CORS aux origines web exactes et aux méthodes nécessaires, exposer
ETag sans rendre le bucket public. Après CompleteMultipartUpload, vérifier HEAD,
taille et parts côté serveur. Un validateur asynchrone de la session contrôle
SHA-256 complet et contrat JSONL ; créer le MatchingJob QUEUED seulement après
validation, de façon idempotente. Les données restent à la même clé immuable
ou sont copiées vers une clé finale non réinscriptible par les URL du transfert.
Un nettoyage explicite annule les uploads incomplets et expire les sessions.
Tester CORS, signature/checksums multipart et finalisation sur Cellar réel avant
d'activer ce parcours ; le support S3 générique ne suffit pas à les garantir.

## Tests

`imports_app.test_storage` utilise boto3 avec Moto et réutilise les assertions
existantes de staging, rollback, isolation, équivalence et publication métier.
Avec `IMPORT_TEST_S3_ENDPOINT`, il utilise un service S3 séparé ; combiné à
PostgreSQL, il tue un vrai processus avant et après commit, sans source locale,
puis vérifie la reprise. La CI PostgreSQL 16/18 lance le service Moto réseau.
Les accès refusés, pertes réseau, Unicode/offsets, remplacement de source,
source absente et nettoyage par UUID sont également couverts.

Sources de configuration vérifiées le 30 novembre 2026 :
[Workers](https://www.clever.cloud/developers/doc/manage/workers/),
[Clever Tasks](https://www.clever.cloud/developers/doc/deploy/tasks/),
[Python/uv](https://www.clever.cloud/developers/doc/deploy/applications/python/),
[Cellar](https://www.clever.cloud/developers/doc/deploy/storage/cellar/),
[Boto3 GetObject](https://docs.aws.amazon.com/boto3/latest/reference/services/s3/client/get_object.html).
