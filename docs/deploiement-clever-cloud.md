# Equinoxe : préparation de la continuité sur Clever Cloud

Procédure préparée le 20 décembre 2026. **Aucune commande distante de cette procédure n'a été exécutée.** La PROD Onyxia reste la référence jusqu'à bascule explicite. Sauvegarder ses données et fichiers hors Onyxia avant la suppression annoncée autour du 25 décembre. Les exemples ci-dessous utilisent des paramètres à renseigner, jamais des identifiants réels.

## 1. Architecture retenue et prérequis

Réutiliser l'application **Python/uv** existante, PostgreSQL et Cellar. Web Gunicorn, worker d'import `_0`, worker d'export `_1`, purge export par le cron existant toutes les quinze minutes. Pas de Redis/Celery ni de worker permanent dans un hook. Les workers partagent les ressources de l'instance ; plusieurs instances en lancent plusieurs copies et les verrous PostgreSQL restent nécessaires.

Si l'application réelle est Docker, si les indices `_0`/`_1` sont déjà occupés ou si des hooks supplémentaires existent, relever et adapter cette configuration avant activation. Le dépôt ne permet pas de connaître les valeurs réellement déployées, le commit actuellement en PROD Onyxia ni les quotas souscrits.

Prévoir une **nouvelle base/add-on PostgreSQL 18 dédiée** pour la restauration, pas une restauration destructive dans l'ancienne base Clever Cloud. L'ancienne base, ses variables, son code et ses buckets sont conservés. Une offre DEV PostgreSQL ou une version inférieure à la source n'est pas une cible de continuité validée. Utiliser une connexion PostgreSQL directe conservant les sessions, sans pool transactionnel, pour les workers et opérations de relocalisation.

Prévoir des buckets **privés propres à la cible**, sans partage avec DEV/PREPROD ni avec un Onyxia encore actif. Les clés ont les préfixes `matching/<UUID>/` et `exports/<UUID>/` ; les préfixes ne contiennent pas l'environnement et ne constituent pas une isolation suffisante dans un bucket partagé. Conserver les anciens buckets pour le rollback. Vérifier politiques de bucket ET ACL des objets ; ne jamais ajouter `public-read` ou une expiration globale des sources reprenables.

Le disque local Clever Cloud est temporaire : construction Excel et uploads HTTP uniquement. Les checkpoints/segments PostgreSQL restent dans le dump ; les JSONL et résultats durables vont dans Cellar. Prévoir au moins les **15 Gio libres** du budget temporaire export, plus la marge pour les uploads et traitements concomitants, et mesurer la RAM/CPU agrégée web + import + export. Les limites Kubernetes par conteneur ne s'appliquent pas séparément ici. Si l'offre ne suffit pas, ajuster le dimensionnement ou prévoir un exécuteur distinct avant activation, sans souscription automatique.

Sources officielles consultées : [Python/uv](https://www.clever.cloud/developers/doc/deploy/applications/python/uv/), [workers](https://www.clever.cloud/developers/doc/manage/workers/), [PostgreSQL 18](https://www.clever.cloud/developers/changelog/2026/09-01-postgresql-18-default/), [Cellar](https://www.clever.cloud/developers/doc/deploy/storage/cellar/). La commande uv web est exécutée sans expansion shell : le wrapper livré résout `PORT`.

## 2. Variables, secrets et commandes des processus

Inventaire sans secrets : [application.env.example](../clevercloud/application.env.example), à compléter par [exports.env.example](../clevercloud/exports.env.example). Ce sont des modèles documentaires à saisir dans la console, pas des fichiers à sourcer.

| Groupe | Variables et consignes |
| --- | --- |
| Runtime/build | `.python-version=3.12`, `CC_PYTHON_VERSION=3.12`, `uv.lock` racine, `CC_PYTHON_UV_RUN_COMMAND`, `CC_POST_BUILD_HOOK`. Laisser `CC_APP_FOLDER` et `APP_FOLDER` non définis ; retirer un éventuel `CC_RUN_COMMAND` du web qui remplacerait le démarrage uv. |
| Web | `DJANGO_ENV=production`, `DJANGO_DEBUG=false`, `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `DJANGO_STATIC_URL=/static/`, `DJANGO_STATICFILES_STORAGE=whitenoise.storage.CompressedManifestStaticFilesStorage`, cookies sécurisés activés. `DJANGO_STATIC_ROOT` facultatif, défaut `app-suivi-reconciliation/staticfiles`. Ne pas recopier `FORCE_SCRIPT_NAME=/proxy/8000` d'un accès notebook. |
| PostgreSQL | Les cinq `POSTGRESQL_ADDON_HOST/PORT/DB/USER/PASSWORD` de la **nouvelle cible**, identiques web/Task/workers ; `POSTGRESQL_ADDON_SSLMODE=require` pour TLS, ou `verify-full` avec la CA et les paramètres libpq nécessaires validés. Les alias `POSTGRES_*` restent acceptés, mais les variables d'add-on ont priorité : éviter deux jeux contradictoires. |
| Import | `MATCHING_JOB_RUNNER=supervised`, `MATCHING_STORAGE_BACKEND=s3`, `MATCHING_S3_BUCKET`, `MATCHING_JOB_ROOT` temporaire distinct, batch `500`, tentatives `3`, heartbeat `120 s`, rétention `30 jours`. Les budgets `MATCHING_S3_*` existants restent applicables, voir [imports](imports_clever_cloud.md). |
| Cellar | `CELLAR_ADDON_HOST`, `CELLAR_ADDON_KEY_ID`, `CELLAR_ADDON_KEY_SECRET` ; endpoint HTTPS, mêmes paramètres pour web/Task/workers. |
| Export | `EXPORT_STORAGE_BACKEND=s3`, `EXPORT_S3_BUCKET`, racines temporaires distinctes, `EXPORT_MAX_ROWS=1048575`, **`EXPORT_MAX_BYTES=500000000` (500 Mo décimaux)**, durée `3600 s`, temporaire `16106127360`, réserve stockage `3221225472`. Rétention `3600 s` au plus et borne de minuit existante, purge `900 s`, baux et budgets storage/transfer existants conservés. |
| Sessions/maintenance | `SESSION_IDLE_TIMEOUT_SECONDS=1800`, clé Django stable dans la cible ; maintenance stockée et auditée en PostgreSQL, pas une variable ni un arrêt des workers. |
| Réduction des campagnes | `CAMPAIGN_RETENTION_REDUCTION_ENABLED=0` pendant la bascule. Archiver les reçus, plans et le secret `CAMPAIGN_RETENTION_RECEIPT_KEY_FILE` hors Onyxia ; définir un nouvel `CAMPAIGN_RETENTION_ENVIRONMENT_ID` propre à la cible avant toute réactivation future. Ne pas rejouer une réduction lors de la restauration. |
| Transfert ponctuel | `CLEVERCLOUD_RESTORE_MODE=1` uniquement dans l'environnement hors ligne exécutant la relocalisation ; à retirer ensuite. |

Le secret Django peut être propre à la cible ; le changer invalide notamment les sessions/signatures de transport existantes, pas les mots de passe utilisateurs ni les validations/historiques en base. Ne pas conserver les cookies d'un domaine différent comme preuve d'une authentification fonctionnelle. Configurer TLS et la redirection HTTPS du domaine dans la console, puis vérifier l'en-tête proxy et CSRF réels.

**Console Clever Cloud — variables du web, racine du dépôt :**

```text
CC_PYTHON_UV_RUN_COMMAND=sh clevercloud/web-process.sh
CC_POST_BUILD_HOOK=uv run --frozen --no-dev python app-suivi-reconciliation/manage.py collectstatic --noinput
CC_WORKER_COMMAND_0=uv run --frozen --no-dev python app-suivi-reconciliation/manage.py matching_worker --poll-seconds 5
CC_WORKER_COMMAND_1=sh clevercloud/export-process.sh export_worker --poll-seconds 5
CC_WORKER_RESTART=always
CC_WORKER_RESTART_DELAY=5
```

Ne pas conserver simultanément `CC_WORKER_COMMAND` et `_0` pour l'import. Ne définir les workers sur la cible qu'après restauration/migrations/transferts. Le fichier `clevercloud/cron.json` lance la purge indépendante ; une Task ponctuelle et toute cible hors ligne utilisent `EQUINOXE_EXPORT_CRON_ENABLED=0` pour rendre ce cron inactif. Le web exploité utilise `1` (défaut conservé si la variable est absente).

**Console Clever Cloud — Task existante de migration, même commit et mêmes add-ons cibles :**

```text
CC_RUN_COMMAND=uv run --frozen --no-dev python app-suivi-reconciliation/manage.py migrate --noinput
CC_PYTHON_UV_RUN_COMMAND=uv run --frozen --no-dev python app-suivi-reconciliation/manage.py migrate --noinput
```

Ne pas y définir `CC_WORKER_COMMAND*`. Une Task se termine ; les hooks build ne doivent exécuter ni boucle worker ni restauration. Ne pas démarrer la Task de migration contre la base vide avant restauration.

## 3. Préparer les sauvegardes et figer Onyxia

Les commandes « poste local » suivantes sont prévues pour **Bash/WSL**, depuis un checkout du commit retenu, avec clients PostgreSQL 18, `uv`, `kubectl` et éventuellement `rclone`. Elles sont à exécuter ultérieurement par l'exploitation. Les fichiers de service PostgreSQL `onyxia-prod`, `clever-old`, `clever-new` et les mots de passe sont préparés dans `PGSERVICEFILE`/`PGPASSFILE` protégés (`chmod 600`), hors dépôt. Aucun mot de passe dans une commande, une URL, un journal ou ce guide.

1. **Console Clever Cloud** : relever application/runtime, commit, domaines, variables, hooks, crons et add-ons existants dans le coffre. Garder l'ancien PostgreSQL ; provisionner la nouvelle cible PG18 et ses buckets privés. Ne pas ouvrir les workers cibles. Sauvegarder aussi l'ancienne base avec la commande ci-dessous.
2. **UI PROD Onyxia** : annoncer la coupure, empêcher les nouveaux imports/exports, attendre la fin des traitements et téléchargements, puis activer la maintenance avec le compte autorisé. La maintenance HTTP ne stoppe ni les workers ni la purge. Finir ou interrompre proprement un import reprenable ; ne pas abandonner un import pour le migrer. Exiger zéro export `WAITING/RUNNING` et zéro réduction `RUNNING` avant le snapshot ; conserver les résultats `READY` encore utiles.
3. **Poste local** : relever le nombre de réplicas et le commit/image exact de PROD ; arrêter le Deployment Onyxia (il contient les quatre processus) et tout cron/job externe susceptible d'écrire. Attendre la disparition de toutes les anciennes instances. Cette coupure précède le dump et la copie des fichiers.

```sh
# Poste local — paramètres non sensibles ; adapter à l'installation réelle.
export ONYXIA_NAMESPACE='<namespace>'
export ONYXIA_DEPLOYMENT='rappro-sage-atlas'
mkdir -p /secure/equinoxe-continuity
kubectl -n "$ONYXIA_NAMESPACE" get deployment "$ONYXIA_DEPLOYMENT" -o yaml > /secure/equinoxe-continuity/deployment-before.yaml
kubectl -n "$ONYXIA_NAMESPACE" scale deployment "$ONYXIA_DEPLOYMENT" --replicas=0
kubectl -n "$ONYXIA_NAMESPACE" get pods

# Poste local — connexion Onyxia directe autorisée ou tunnel déjà préparé.
psql 'service=onyxia-prod' -X -v ON_ERROR_STOP=1 -c 'SHOW server_version; SELECT extname, extversion FROM pg_extension ORDER BY extname;'
pg_dump 'service=onyxia-prod' --format=custom --no-owner --no-acl --file=/secure/equinoxe-continuity/onyxia-final.dump
pg_dump 'service=clever-old' --format=custom --no-owner --no-acl --file=/secure/equinoxe-continuity/clever-before.dump
pg_restore --list /secure/equinoxe-continuity/onyxia-final.dump > /secure/equinoxe-continuity/dump.list
sha256sum /secure/equinoxe-continuity/*.dump > /secure/equinoxe-continuity/dumps.sha256
```

Le dump inclut données, séquences, utilisateurs Django et hashes de mots de passe, portefeuilles, campagnes, rapprochements, validations, historiques et staging PostgreSQL. Il n'inclut ni rôles PostgreSQL globaux ni fichiers PVC. Pour une source supérieure à PG18, arrêter cette procédure et démontrer la compatibilité d'une cible adaptée ; ne pas supposer qu'un dump se restaure vers une version majeure inférieure.

**Poste local — inventaire source en lecture seule après arrêt des écrivains :** charger les variables Django/PostgreSQL source depuis le coffre dans un terminal réservé à la source, vérifier la base annoncée dans le résultat, puis :

```sh
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py shell --verbosity=0 --command "exec(open('clevercloud/continuity_inventory.py', encoding='utf-8').read())" > /secure/equinoxe-continuity/source-inventory.json
```

L'inventaire lit les compteurs des tables, extensions et références de fichiers, sans exposer de secrets ni relire les contenus métier. Si le code source déployé a un schéma plus ancien, exécuter l'inventaire avec le code compatible avec ce schéma ; ne pas migrer la source pour produire l'inventaire.

## 4. Sortir les fichiers d'Onyxia

**Poste local, après arrêt du Deployment** : renseigner une copie de [onyxia-files-reader.yaml.example](../clevercloud/onyxia-files-reader.yaml.example) avec les PVC réels (dans le manifest PROD actuel : `rappro-imports-prod` et `rappro-exports-prod`). Le pod temporaire monte les deux volumes en lecture seule. Attendre le détachement RWO de l'ancien pod avant de le lancer.

```sh
kubectl apply -f /secure/equinoxe-continuity/onyxia-files-reader.yaml
kubectl -n "$ONYXIA_NAMESPACE" wait --for=condition=Ready pod/equinoxe-files-reader --timeout=120s
kubectl -n "$ONYXIA_NAMESPACE" cp equinoxe-files-reader:/imports /secure/equinoxe-continuity/imports -c reader
kubectl -n "$ONYXIA_NAMESPACE" cp equinoxe-files-reader:/exports /secure/equinoxe-continuity/exports -c reader
```

Conserver hors Onyxia : `imports/<UUID>/propositions.jsonl`, segments éventuels, progression et journaux ; `exports/<UUID>/result.xlsx` pour les résultats `READY` à conserver ; reçus/plans externes de réduction et leur clé dans le coffre ; fichiers d'exploitation et configuration nécessaires. Les preuves historiques et les segments du staging PostgreSQL sont déjà dans le dump. Le dossier `tmp` d'upload, les `.part` et fichiers Excel de fabrication interrompue ne sont pas des sources de reprise. Les JSONL originaux peuvent être archivés, mais **ne doivent pas être réimportés** pour reconstruire les campagnes du dump.

Si l'inventaire montre déjà du S3, relever aussi le bucket effectivement mémorisé par chaque job, et le bucket global source quand le champ est vide. Archiver/copier ces objets : le dump ne les contient pas. Exemple ultérieur depuis un poste avec deux profils rclone privés correctement configurés :

```sh
rclone copy cellar-source:<bucket-source> cellar-cible:<bucket-cible-prive> --immutable
rclone check cellar-source:<bucket-source> cellar-cible:<bucket-cible-prive> --download
```

Ne pas connecter les deux plateformes à un même bucket mutuellement modifiable. Les identifiants Cellar n'étant pas mémorisés par job, tous les buckets conservés dans la cible doivent être accessibles depuis le **même endpoint configuré**. Toute copie incomplète doit être résolue avant activation.

## 5. Restaurer dans la nouvelle base, puis migrer

**Console Clever Cloud** : arrêter le web cible si nécessaire, ne pas lancer ses workers/cron. Vérifier que les variables des futures Task/web visent exclusivement le nouvel add-on. Conserver l'association de l'ancienne base dans le dossier de rollback ; ne pas l'écraser ni laisser deux jeux de variables concurrents.

**Poste local — base cible neuve et non exploitée :**

```sh
psql 'service=clever-new' -X -v ON_ERROR_STOP=1 -c 'SELECT current_database(), current_user; SHOW server_version; SELECT extname, extversion FROM pg_extension ORDER BY extname;'
pg_restore --dbname='service=clever-new' --no-owner --no-acl --single-transaction --exit-on-error /secure/equinoxe-continuity/onyxia-final.dump
```

Ne pas utiliser `--clean`, `--create`, une suppression de schéma ni l'ancienne base Clever Cloud. Le rôle cible doit pouvoir créer les objets applicatifs ; les objets restaurés appartiennent à ce rôle grâce à `--no-owner`. Les privilèges source ne sont pas réappliqués. Vérifier les extensions du dump et celles autorisées par l'offre, collations, encodage, contraintes et connexion directe. Aucune extension additionnelle n'est demandée explicitement par les migrations inspectées, mais une extension ajoutée manuellement en source doit être traitée selon l'inventaire. Si une permission/extension bloque la restauration, ne pas ignorer l'erreur : conserver les logs et reprendre dans une nouvelle cible vide après résolution.

**Poste local — terminal configuré Django contre la nouvelle base restaurée, avant migration/écritures :**

```sh
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py shell --verbosity=0 --command "exec(open('clevercloud/continuity_inventory.py', encoding='utf-8').read())" > /secure/equinoxe-continuity/target-before-migrate.json
```

Comparer les compteurs avec l'inventaire source, le nombre de validations/campagnes, les références de fichiers et les checkpoints. Si nécessaire utiliser le commit correspondant au schéma source pour cette comparaison, puis revenir au commit cible retenu.

**Console Clever Cloud — exécution de la Task de migration de la section 2**, une seule fois après restauration, avec le code cible retenu. Puis **environnement d'exécution cible** ou terminal local connecté uniquement à cette cible :

```sh
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py migrate --check
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py showmigrations
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py check
```

Ne lancer ni `import_bundle`/import JSONL ni commande de migration des validations : leurs résultats sont déjà restaurés. Ne pas recréer les utilisateurs ou réinitialiser leurs portefeuilles. `collectstatic` s'exécute au build du web, pas contre une base à reconstruire.

## 6. Relocaliser les références filesystem avant ouverture

Changer `MATCHING_STORAGE_BACKEND`/`EXPORT_STORAGE_BACKEND` ne convertit pas les jobs restaurés : ils mémorisent leur backend et les exports leur ancien chemin absolu. La commande livrée les déplace un UUID à la fois, sans toucher aux validations, auteurs, dates, checkpoints ou durées de rétention.

**Poste local Bash/WSL**, dans le dépôt, avec les fichiers extraits et uniquement les variables Django de la **nouvelle base restaurée**, les identifiants Cellar cibles et les dépendances du commit cible. Tous les web/workers/cron cibles sont arrêtés ; les sources Onyxia restent figées. La maintenance `ACTIVE` restaurée doit être conservée (sinon l'activer par le parcours d'exploitation avant fermeture). La commande refuse SQLite, une cible différente, un objet existant différent et des sessions concurrentes détectables par les verrous.

```sh
export CLEVERCLOUD_RESTORE_MODE=1
# Simulation : lecture des références et fichiers, aucune connexion S3 ni écriture.
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py relocate_clevercloud_files --kind import --id '<UUID_IMPORT>' --source-root /secure/equinoxe-continuity/imports --bucket '<BUCKET_IMPORT_CIBLE>' --target-database '<NOM_BASE_CIBLE>'
# Après vérification du plan, transfert et mise à jour des seules références techniques.
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py relocate_clevercloud_files --kind import --id '<UUID_IMPORT>' --source-root /secure/equinoxe-continuity/imports --bucket '<BUCKET_IMPORT_CIBLE>' --target-database '<NOM_BASE_CIBLE>' --apply
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py relocate_clevercloud_files --kind export --id '<UUID_EXPORT_READY>' --source-root /secure/equinoxe-continuity/exports --bucket '<BUCKET_EXPORT_CIBLE>' --target-database '<NOM_BASE_CIBLE>'
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py relocate_clevercloud_files --kind export --id '<UUID_EXPORT_READY>' --source-root /secure/equinoxe-continuity/exports --bucket '<BUCKET_EXPORT_CIBLE>' --target-database '<NOM_BASE_CIBLE>' --apply
unset CLEVERCLOUD_RESTORE_MODE
```

Répéter à partir des UUID de l'inventaire, conserver le plan et les reçus JSON de chaque transfert hors dépôt. La source d'import est comparée au hash/taille en base lorsqu'ils sont renseignés ; chaque objet est relu et comparé octet pour octet par SHA-256 avant changement de référence. Les fichiers locaux ne sont jamais supprimés. Une erreur laisse la référence en base inchangée pour cet UUID ; des objets déjà copiés peuvent rester sans référence et sont conservés pour une reprise identique. Un UUID déjà transféré au même bucket ne change plus la base. Ne pas faire ce transfert depuis un disque éphémère Clever Cloud qui disparaîtrait au redémarrage.

Un ancien import terminal dont les fichiers ont déjà été purgés n'est pas reconstitué ; le noter comme tel dans le rapprochement des inventaires. Un import reprenable dont la source manque bloque sa reprise : récupérer la source, ne pas inventer un JSONL ni réinitialiser son checkpoint. Les anciens journaux texte copiés restent archivés sous leur nom ; l'interface S3 lit les événements structurés et ne transforme pas ces anciens textes en événements.

Pour les jobs déjà S3, la commande filesystem ne s'applique pas. Après `rclone check --download` réussi, mettre à jour **uniquement dans la cible hors ligne** les références d'un bucket réellement copié, dans une transaction. Exemple **poste local** (paramètres non secrets) :

```sh
psql 'service=clever-new' -X -v ON_ERROR_STOP=1 -v old_bucket='<ANCIEN_BUCKET>' -v new_bucket='<NOUVEAU_BUCKET>' <<'SQL'
BEGIN;
UPDATE imports_app_matchingjob SET storage_bucket=:'new_bucket'
 WHERE storage_backend='s3' AND storage_bucket=:'old_bucket';
UPDATE reconciliation_exportrequest SET location=:'new_bucket'
 WHERE backend='s3' AND location=:'old_bucket';
COMMIT;
SQL
```

Si les imports utilisent le fallback `storage_bucket=''`, traiter ce cas séparément après avoir identifié et copié leur bucket global source ; ne pas supposer que tous les buckets vides désignent la même source sans inventaire. Ne modifier aucun contenu d'événement historique pour adapter un bucket.

## 7. Démarrage et recette courte sur Clever Cloud

1. **Console Clever Cloud** : sélectionner le commit retenu et les variables cibles ; activer les deux workers et le cron ; démarrer le web en maintenance. Les réglages de build produisent les statiques WhiteNoise. Vérifier la connexion directe PG et les logs des deux workers avant d'ouvrir l'application. Un import interrompu et éligible peut reprendre dès ce démarrage : les fichiers/checkpoints doivent donc déjà être vérifiés.
2. **Environnement d'exécution Clever Cloud**, racine du dépôt :

```sh
df -Pk /tmp
free -m
ps -eo pid,ppid,comm,rss,etime
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py migrate --check
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py matching_job_status
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py matching_job_status '<UUID_IMPORT_REPRENABLE>' --verify-source
sh clevercloud/export-process.sh export_preflight
sh clevercloud/export-process.sh purge_exports
```

`export_preflight` vérifie la connexion, les migrations export, le disque et HEAD du bucket, pas sa confidentialité. `purge_exports` applique la politique existante et ne doit être lancé qu'après validation des transferts et des références. Les exports expirés peuvent disparaître selon leur échéance d'origine ; ne pas prolonger artificiellement leur rétention pour la bascule.

3. **UI Clever Cloud** : un opérateur autorisé sort de maintenance via le panneau, ou **environnement d'exécution Clever Cloud** utilise le secours audité :

```sh
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py maintenance_normal --reason 'Recette de continuité terminée, ouverture validée'
```

Checklist courte, avec comptes et données de recette autorisés :

- [ ] Liveness, page connexion, statiques et HTTPS accessibles ; connexion réelle, CSRF, droits et portefeuilles conformes.
- [ ] Maintenance : 503 autonome pour le métier, accès de secours autorisé, retour NORMAL audité.
- [ ] Inventaires source/cible réconciliés ; consulter une ancienne campagne et une validation/historique sans les rejouer.
- [ ] Un petit import asynchrone, puis un arrêt/reprise contrôlé sans doublon ; source disponible sur Cellar et progression durable.
- [ ] Un petit export asynchrone, téléchargement authentifié, retéléchargement et suppression à l'échéance ; objets privés. Le test doit utiliser le worker, pas seulement la génération synchrone.
- [ ] Aucun écrivain Onyxia encore actif, aucun accès croisé aux fichiers entre environnements ; restauration et sauvegardes hors Onyxia lisibles.

Les capacités >300 000 lignes ne sont **pas validées par un benchmark dans cette intervention**. La limite de lignes reste compatible Excel et la taille est limitée à 500 Mo dans la configuration Clever Cloud. La génération asynchrone ne supprime pas le délai du proxy lors du téléchargement. Vérifier le transfert réel avec l'offre et le réseau retenus avant de garantir le débit maximal ; ne pas remplacer ce parcours par des URL publiques ou présignées sans décision explicite sur les garanties d'accès. Voir les [limites du load balancer](https://www.clever.cloud/developers/doc/network/load-balancers/) et la [note export existante](lot_c_export_clever_cloud.md).

## 8. Rollback et fin de bascule

Avant ouverture aux écritures, conserver le dump Onyxia final, la copie des PVC, le code correspondant, l'ancienne base Clever Cloud et ses buckets/configurations. Une erreur de préparation doit laisser la cible fermée ; corriger ou recommencer sur une **autre base neuve**, sans toucher à ces sauvegardes.

Après ouverture, pour revenir au code précédent : **console Clever Cloud**, remettre en maintenance, arrêter web/workers/cron après arrêt propre des jobs, sauvegarder la base et les objets cibles, puis redéployer uniquement un commit explicitement compatible avec le schéma conservé. Ne pas appliquer de migration inverse non démontrée. Restaurer les variables du code choisi en gardant l'accès aux buckets référencés.

Pour revenir à Onyxia tant qu'il existe, ne le réactiver que si la référence des données est établie : sans écriture sur Clever Cloud depuis la bascule, reprendre la source figée ; sinon transférer/restaurer la sauvegarde la plus récente dans une cible compatible et réconcilier les nouvelles écritures avant ouverture. Ne jamais laisser les deux environnements écrire simultanément.

**L'ancienne base Clever Cloud peut être plus ancienne que la PROD Onyxia** : sa simple remise en service constitue un retour technique à l'ancien état, pas un rollback métier sans perte. Après la disparition d'Onyxia, seuls les dumps/fichiers archivés et les nouvelles sauvegardes cibles permettent la continuité. Ne supprimer ni ancienne base ni bucket dans cette procédure ; décider leur retrait après recette et sauvegarde démontrées.
