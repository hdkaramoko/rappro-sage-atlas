# Préparation Clever Cloud — compte rendu du 20 décembre 2026

## Résultat

La configuration existante est réutilisée : Python 3.12/uv, Gunicorn, PostgreSQL, Cellar, deux workers supervisés et un cron de purge. Les adaptations et la procédure de restauration sont préparées dans [deploiement-clever-cloud.md](deploiement-clever-cloud.md). **Aucun déploiement distant, modification de variable distante, accès à une base de production ou transfert de fichiers métier n'a été effectué.** Aucune nouvelle ressource payante créée.

## Constats et décisions

| Sujet | Constat du dépôt et réponse |
| --- | --- |
| Web uv | Les anciennes commandes contenaient `${PORT:-8080}`, non développé par le lancement uv sans shell décrit par la documentation Clever Cloud. Ajout d'un wrapper shell qui résout le port et conserve les options Gunicorn existantes. |
| Statique Django | `STATIC_URL` était fixé à `/proxy/8000/static/`. Le backend déclaré via l'ancien `STATICFILES_STORAGE` ne suffit pas à sélectionner WhiteNoise dans la version Django récente. Ajout de variables explicites de chemin/backend utilisant `STORAGES` pour Clever Cloud, sans changer les valeurs historiques quand elles sont absentes. |
| HTTPS/PostgreSQL | Ajout des cookies sécurisés et du mode SSL PostgreSQL par variables optionnelles, sans modifier les valeurs existantes d'Onyxia. TLS et CSRF réels restent à vérifier sur la plateforme. |
| Imports | Backend Cellar, source durable, vérification de contenu, checkpoints/staging PostgreSQL, reprise, abandon et verrou global de session déjà présents. Pas de nouveau moteur ni changement métier. Les jobs restaurés conservent leur backend propre et ne suivent pas automatiquement la nouvelle valeur globale. |
| Exports | Worker indépendant des requêtes HTTP, sous-processus de génération, budgets, purge, stockage S3 privé, téléchargement authentifié déjà présents. Le modèle Clever Cloud indiquait 700 Mo : il est aligné sur **500 000 000 octets**, conformément à la demande. Les valeurs Kubernetes et le défaut applicatif existant ne sont pas modifiés. |
| Purge pendant préparation | Le cron existant est conservé avec une garde `EQUINOXE_EXPORT_CRON_ENABLED` : défaut `1`, `0` sur Task et cible hors ligne. Cette garde évite le nettoyage pendant restauration/relocalisation sans lancer de worker permanent dans un hook. |
| Fichiers restaurés | JSONL, artefacts d'import et exports READY du PVC nécessitent une copie indépendante du dump. Ajout d'une commande de relocalisation explicitement limitée à une base restaurée hors ligne. Les checkpoints, validations, auteurs et preuves historiques ne sont pas réécrits. |
| Restauration | Nouvelle base PostgreSQL 18 ; restauration sans ownership/ACL source, transaction unique et arrêt à la première erreur. Ancienne base Clever Cloud conservée ; pas de réimport JSONL ni de rejeu des validations. |
| Concurrence et indépendance | Les verrous sont locaux à une base : ils ne protègent pas deux bases indépendantes. La procédure fige tous les écrivains Onyxia avant snapshot et impose des buckets cibles distincts, puis une seule plateforme ouverte en écriture. |
| Ressources | Les workers Clever Cloud partagent les ressources de l'instance. Les limites Kubernetes par conteneur ne se transposent pas. Les 15 Gio de temporaire export ne couvrent pas à eux seuls les imports concurrents. Dimensionnement réel à vérifier avant activation. |

Les configurations existantes examinées comprennent `docs/imports_clever_cloud.md`, `docs/lot_c_export_clever_cloud.md`, les fichiers `clevercloud/`, les manifests Kubernetes des trois environnements, les paramètres Django, stockage/jobs import/export et maintenance. Aucune hypothèse de configuration effectivement déployée n'est présentée comme une observation distante.

Sources officielles : [runtime uv](https://www.clever.cloud/developers/doc/deploy/applications/python/uv/), [workers](https://www.clever.cloud/developers/doc/manage/workers/), [cron](https://www.clever.cloud/developers/doc/manage/cron), [PostgreSQL 18](https://www.clever.cloud/developers/changelog/2026/09-01-postgresql-18-default/), [Cellar](https://www.clever.cloud/developers/doc/deploy/storage/cellar/).

## Fichiers modifiés ou ajoutés

- `app-suivi-reconciliation/config/settings.py` : paramètres optionnels statiques, cookies et SSL PostgreSQL.
- `clevercloud/web-process.sh` : lancement Gunicorn avec expansion du port dans un shell.
- `clevercloud/application.env.example` : inventaire des variables web/import/DB/stockage sans secrets.
- `clevercloud/exports.env.example` : wrapper web, limite de 500 Mo et garde du cron.
- `clevercloud/cron.json` : garde de purge, cadence existante inchangée.
- `clevercloud/continuity_inventory.py` : compteurs de modèles et références de fichiers, en transaction PostgreSQL en lecture seule.
- `clevercloud/onyxia-files-reader.yaml.example` : modèle de pod temporaire de lecture des PVC après arrêt du Deployment, jamais appliqué ici.
- `app-suivi-reconciliation/maintenance/management/commands/relocate_clevercloud_files.py` : simulation par défaut ; transfert vérifié vers S3 d'un UUID filesystem import ou export READY, puis modification transactionnelle des seules références techniques. Application conditionnée à PostgreSQL, base nommée, maintenance ACTIVE, indicateur de restauration et verrous de session ; source locale préservée, collision de contenu refusée, reprise identique possible.
- `app-suivi-reconciliation/maintenance/test_clevercloud.py` : cinq tests ciblés de cette commande.
- `tools/check_clevercloud_startup.py` : smoke Linux borné, explicitement limité à une base locale de recette.
- `tools/check_export_deployment.py` : vérification de la garde de cron en complément des contrôles existants Onyxia.
- `docs/imports_clever_cloud.md`, `docs/lot_c_export_clever_cloud.md` : commandes actualisées et renvoi à la procédure de continuité.
- `docs/deploiement-clever-cloud.md` : variables, commandes et contextes d'exécution, arrêt des écrivains, dump, fichiers, restauration, relocalisation, recette et rollback.
- Ce compte rendu.

Aucune dépendance, migration de schéma, règle métier ni manifest Kubernetes de déploiement existant modifié.

## Validation locale courte

| Vérification réellement exécutée | Résultat et portée |
| --- | --- |
| `uv lock --check --offline` | Réussi, 51 paquets résolus en 2 ms ; pas de modification de dépendances. |
| Imports S3 reprenables | Test existant `S3ResumableTests.test_runner_resumes_without_any_local_artifact` réussi, avec PostgreSQL et S3 simulé Moto ; interruption/staging puis reprise sans artefact disque. |
| Export S3 privé | Test existant `ExportAsyncTests.test_s3_private_storage_roundtrip_and_purge` réussi ; génération, lecture et purge, ACL simulée. |
| Worker export réel | Test existant `ExportAsyncTests.test_supervisor_runs_real_child_against_isolated_test_database` réussi ; vrai sous-processus contre PostgreSQL isolé. |
| Maintenance | Test existant `MaintenanceTests.test_active_blocks_all_business_methods_and_roles` réussi. |
| Relocalisation | **5 tests réussis en 2,476 s** après ajustement de la fixture pour réutiliser le singleton maintenance créé par les migrations. Simulation sans S3/écriture, copie et répétition conservant le checkpoint, collision refusée sans changement de référence, mauvais contexte refusé, export READY préservé. |
| Premier lot ciblé | 9 tests en 14,287 s : les quatre tests existants ci-dessus et quatre nouveaux passent ; seul le premier passage d'une nouvelle fixture échouait sur la clé déjà existante du singleton maintenance. Corrigé dans la fixture, puis les cinq nouveaux tests rejoués avec succès. Ce premier lot n'est pas présenté comme intégralement vert. |
| Smoke Linux | Réussi dans un conteneur local avec code courant monté en lecture seule : migrations, `check`, `collectstatic`, WhiteNoise servant un vrai CSS avec DEBUG désactivé, page de connexion, liveness et port 18080 à travers le wrapper web ; worker export `--once`, boucle import puis vrai SIGTERM propre. |
| Dump/restauration PG18 | Réussi entre bases locales jetables avec `pg_dump -Fc` puis `pg_restore --no-owner --no-acl --single-transaction --exit-on-error`. 72 migrations restaurées. Un utilisateur, un portefeuille, une campagne et un événement historique synthétiques conservent leurs compteurs ; vérification du mot de passe réussie et contexte historique identique/valide après restauration. |
| Inventaire | Exécuté contre la petite base synthétique : sortie JSON lisible, compteurs utilisateur/campagne/événement cohérents, lecture seule. |
| Cron | JSON valide et exécution Linux contre une commande factice : aucune invocation avec `0`, invocation avec `1`, sans accès à une base. |
| Onyxia et syntaxe | Vérification statique des manifests DEV/PREPROD/PROD réussie ; syntaxe Python/JSON et `git diff --check` réussis. |

PostgreSQL local : **18.7**. Les tests fonctionnels Windows utilisent Python 3.12.0, Django 6.1.3 et psycopg 3.3.9. Le smoke Linux réutilise les dépendances d'une image locale existante avec `UV_NO_SYNC=1`, les sources et contrats courants étant explicitement prioritaires. Il ne valide pas une installation propre des dépendances sur Clever Cloud. Le montage des sources et l'attente de disponibilité du worker avant SIGTERM ont été ajustés dans le harnais local ; ces essais initiaux ne constituent pas une anomalie corrigée dans le moteur métier.

Aucune campagne globale, export de 300 000 lignes, fichier de 500 Mo ni benchmark volumétrique exécuté. Les traces locales restent dans `.work_app/` et les logs des conteneurs de recette ; aucune donnée de production n'y est copiée.

## Vérifications et opérations manuelles restantes

1. Relever les versions/configurations effectivement déployées, le commit de référence Onyxia, les accès et ressources Clever Cloud ; choisir la cible PG18 et les buckets privés indépendants.
2. Organiser la coupure et sortir dump/fichiers/reçus/clé de rétention hors Onyxia avant sa suppression annoncée. Vérifier leurs sommes de contrôle et leur lisibilité. Une base seule ne suffit pas aux imports reprenables.
3. Vérifier extensions et droits réels de l'add-on ; restaurer dans la nouvelle base, comparer les inventaires, migrer une seule fois, puis transférer/vérifier les fichiers et leurs références.
4. Réaliser sur Clever Cloud la courte recette documentée : TLS/CSRF/authentification, maintenance, statiques, deux workers, import et export représentatifs, téléchargement et purge, confidentialité Cellar.
5. Valider le dimensionnement, les temps de téléchargement réels et les sauvegardes futures de la cible. Aucune capacité maximale de 300 000+ lignes/500 Mo n'est annoncée comme mesurée ici.

## Risques et limites à garder visibles

- Le dump de PROD et les ACL/quotas Cellar réels ne sont pas inspectés ni restaurés dans cette intervention ; seuls des scénarios synthétiques locaux le sont.
- Les pools transactionnels ne conviennent pas aux verrous de session utilisés par les workers ; l'endpoint direct doit être confirmé.
- Les objets déjà purgés ne sont pas recréés. Les anciens journaux texte restent archivés sous leur nom ; ils ne sont pas transformés en événements S3 structurés. Les exports conservent leur échéance, même si elle expire pendant la bascule.
- La commande de relocalisation peut laisser des objets copiés sans référence après un échec ; elle conserve les sources et refuse d'écraser un objet différent. Réconcilier le plan/reçu par UUID avant ouverture. Le cas déjà S3 se traite séparément après copie et vérification, selon la procédure.
- Le délai du proxy et la bande passante peuvent limiter le téléchargement même lorsque la génération asynchrone réussit. La procédure ne remplace pas le téléchargement authentifié existant par des URL publiques/présignées.
- L'ancienne base Clever Cloud peut être plus ancienne que la PROD Onyxia : son redémarrage seul n'est pas un retour métier sans perte. Après ouverture aux écritures, tout rollback doit préserver/réconcilier les nouvelles données ; pas de migration inverse ou restauration destructive improvisée.
- Les quatre anomalies `test_business` précédemment démontrées préexistantes ne sont ni corrigées ni rejouées dans ce périmètre ; voir [leur comparaison](comparaison-quatre-echecs-compta-incomplet-2026-12-20.md).

La préparation locale est terminée ; la bascule distante reste à réaliser selon la procédure, après les vérifications propres à la plateforme.
