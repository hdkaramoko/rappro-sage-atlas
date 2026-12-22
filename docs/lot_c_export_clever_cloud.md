# Procédure Clever Cloud — Export

La [procédure de continuité](deploiement-clever-cloud.md) complète cette note
pour la restauration Onyxia et fixe désormais la limite Clever Cloud à 500 Mo.
Elle prévaut pour l'ordre de bascule et la préservation des bases existantes.

Configuration préparée uniquement. Aucune application, offre, variable distante,
ressource payante ou base distante n'a été modifiée. Les commandes d'écriture
ci-dessous sont réservées à une mise à jour explicitement validée.

## 1. Vérifier l'application existante

Dans la console de chaque application DEV/PREPROD/PROD, relever : runtime,
commit actif et commit de repli, taille/nombre des instances, CPU/RAM réels,
variables web et worker d'import, PostgreSQL, Cellar et bucket privé.
Ne pas exporter les valeurs secrètes dans un compte rendu ou un dépôt.

Le plan simple utilise l'application **Python existante** : web, worker d'import
numéro 0, worker d'export numéro 1 et cron indépendant. Les workers/cron de la
plateforme ne sont pas fournis au runtime Docker de la même façon : si le
runtime actuel est Docker, arrêter cette procédure et adapter explicitement
son orchestration après validation.
[Workers](https://www.clever.cloud/developers/doc/manage/workers/),
[CRON](https://www.clever.cloud/developers/doc/manage/cron/).

Les processus Python d'une même instance partagent CPU, RAM et disque. Il n'y
a donc pas de réservation de 1 vCPU/1 Gio ni de limite de 2 vCPU/2 Gio isolées
par worker comme dans Kubernetes. Vérifier les ressources agrégées avec le
web et les imports, et au moins 15 Gio libres sur le disque temporaire. Si ce
dimensionnement ou l'isolation stricte ne sont pas satisfaits, ne pas activer
le worker sur l'offre courante : proposer un exécuteur séparé ou une offre
adaptée, puis obtenir la validation avant toute création ou coût supplémentaire.

Sur l'instance, via l'accès SSH/console autorisé :

```sh
df -Pk /tmp
free -m
ps -eo pid,ppid,comm,rss,etime
```

Contrôler le disque **disponible**, pas seulement sa capacité annoncée, ainsi
que les métriques Grafana pendant un import représentatif. Les quotas exacts
de l'instance actuelle n'ont pas pu être vérifiés ici.

Les résultats sont stockés dans Cellar privé ; le disque local ne sert qu'à
la fabrication et disparaît avec l'instance. Le préfixe `exports/` est séparé
de `matching/` ; le bucket existant peut être réutilisé sans modifier la rétention
des imports. Vérifier l'absence de politique/ACL publique et la consommation
facturable avant activation. [Cellar](https://www.clever.cloud/developers/doc/deploy/storage/cellar/).

## 2. Préparer les variables et la mise à jour

Le fichier [exports.env.example](../clevercloud/exports.env.example) contient
la configuration cible. Conserver les secrets PostgreSQL, `DJANGO_SECRET_KEY`
et les identifiants `CELLAR_ADDON_*` de l'environnement. Aucun identifiant
Cellar n'est envoyé au navigateur.

Les commandes suivantes supposent Clever Tools installé, lié explicitement
à l'application approuvée ; vérifier `clever status` avant toute écriture.
Attendre la fin des imports, des générations et des téléchargements actifs.
Sauvegarder PostgreSQL et les paramètres dans le coffre d'exploitation.

Après validation du déploiement et de la courte interruption :

```sh
clever status
clever stop
```

Attendre l'arrêt de toutes les anciennes instances/workers avant les migrations.
Configurer les variables pendant que l'application est arrêtée :

```sh
clever env rm CC_WORKER_COMMAND
clever env set CC_WORKER_COMMAND_0 'uv run --frozen --no-dev python app-suivi-reconciliation/manage.py matching_worker --poll-seconds 5'
clever env set CC_WORKER_COMMAND_1 'sh clevercloud/export-process.sh export_worker --poll-seconds 5'
clever env set CC_WORKER_RESTART always
clever env set CC_WORKER_RESTART_DELAY 5
clever env set CC_PYTHON_UV_RUN_COMMAND 'sh clevercloud/web-process.sh'
clever env set EXPORT_STORAGE_BACKEND s3
clever env set EXPORT_S3_BUCKET '<BUCKET_PRIVE_EXISTANT>'
clever env set EXPORT_ROOT /tmp/equinoxe-export-results
clever env set EXPORT_TEMP_ROOT /tmp/equinoxe-export-tmp
clever env set EXPORT_MAX_ROWS 1048575
clever env set EXPORT_MAX_BYTES 500000000
clever env set EXPORT_MAX_SECONDS 3600
clever env set EXPORT_TEMP_BYTES 16106127360
clever env set EXPORT_STORAGE_BYTES 3221225472
clever env set EXPORT_RETENTION_SECONDS 3600
clever env set EXPORT_PURGE_SECONDS 900
clever env set EXPORT_STORAGE_SECONDS 900
clever env set EXPORT_TRANSFER_SECONDS 3600
```

Si `CC_WORKER_COMMAND` n'existe pas, sa suppression n'est pas à refaire. Ne pas
laisser cette variable **et** `_0` lancer deux imports. Préserver toute autre
commande numérotée existante : si les indices 0/1 sont déjà utilisés, adapter
le plan avant de remplacer quoi que ce soit. La numérotation n'impose pas
d'ordre de démarrage. Chaque instance lance sa copie ; les verrous PostgreSQL
restent nécessaires lors des déploiements.
[Documentation des workers](https://www.clever.cloud/developers/doc/manage/workers/).

`clevercloud/export-process.sh` crée le temporaire dédié avant de lancer uv/Django
et y positionne `FILE_UPLOAD_TEMP_DIR` et `TMPDIR` uniquement pour les commandes
d'export et de purge. Ne pas remplacer globalement ces variables pour les imports.
Le cron utilise le même wrapper. La commande web désactive le socket de contrôle
Gunicorn inutilisé avec `--no-control-socket`, sans dépendre d'un `$HOME` inscriptible.

## 3. Appliquer les migrations une seule fois et démarrer

Privilégier la Task de migration **déjà existante**, avec le commit approuvé
et les mêmes add-ons. Commande de la Task :

```sh
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py migrate --noinput
```

Lancer cette Task après arrêt des anciens workers et vérifier sa réussite.
Ne pas créer une nouvelle application Task sans validation.

Si aucune Task n'existe, une application arrêtée à **une seule instance** peut
utiliser ponctuellement le hook ci-dessous. Ne pas l'utiliser simultanément
sur plusieurs instances : les migrations doivent être sérialisées. Toute
adaptation du nombre d'instances est à valider au préalable.

```sh
clever env set CC_PRE_RUN_HOOK 'uv run --frozen --no-dev python app-suivi-reconciliation/manage.py migrate --noinput'
clever restart --commit '<COMMIT_APPROUVE_DEJA_DISPONIBLE>'
```

Si une Task a effectué les migrations, ne pas remplacer un hook existant :
lancer directement le redémarrage du commit approuvé. Si le hook est utilisé,
préserver sa commande précédente et chaîner les tâches nécessaires plutôt que
l'écraser. Il est exécuté avant le démarrage et un échec bloque le déploiement.
Après succès, restaurer le hook antérieur (ou retirer le hook temporaire).
[Hooks](https://www.clever.cloud/developers/doc/develop/build-hooks/),
[redémarrage d'un commit](https://www.clever.cloud/developers/doc/manage/cli/applications/deployment-lifecycle/).

Le commit doit contenir `clevercloud/cron.json` : la plateforme installe une
purge toutes les 15 minutes avec un shell de connexion chargeant l'environnement.
Ce cron est indépendant du worker d'export. Il peut exister sur plusieurs
instances ; les verrous applicatifs sérialisent la purge. Les logs doivent
annoncer l'installation des crons. Aucun lancement manuel du worker n'est requis.

## 4. Vérifications après démarrage

```sh
clever logs
```

Dans la console/SSH de l'instance autorisée :

```sh
cd "$APP_HOME"
uv run --frozen --no-dev python app-suivi-reconciliation/manage.py showmigrations reconciliation
sh clevercloud/export-process.sh export_preflight
sh clevercloud/export-process.sh purge_exports
ps -eo pid,ppid,comm,rss,etime
```

Contrôler 0041/0042 appliquées, import et export dans deux processus distincts,
accès HEAD au bucket et disque suffisant. HEAD ne prouve pas l'absence d'ACL publique.
Vérifier un petit export, l'annulation et le retéléchargement ; puis, après
validation de la recette distante, **un seul export d'au moins 300 000 lignes**
avec mesure de la génération et du téléchargement. Pas de série de volumes.

Le proxy documente une limite de **180 secondes** par requête. À 500 Mo, il
faut environ 22,2 Mbit/s utiles pour tenir ce délai ; un fichier de 300k lignes
mesuré autour de 44 Mo exige environ 2 Mbit/s. La génération asynchrone évite
l'attente de fabrication, mais pas ce plafond de transfert. Vérifier le
parcours réel depuis le poste utilisateur avant de déclarer la capacité validée.
[Load balancers](https://www.clever.cloud/developers/doc/network/load-balancers/).

## 5. Téléchargement et repli

Le parcours livré conserve le téléchargement Django authentifié en flux, sans
chargement du fichier entier en mémoire, avec protection des transferts par les
baux/verrous et purge du lot A. Une coupure permet un nouveau téléchargement
tant que l'échéance n'est pas atteinte ; aucune reprise HTTP par plages n'est ajoutée.

Cellar sait produire une URL privée présignée expirante. Cette alternative
contournerait le proxy web, mais resterait un jeton partageable jusqu'à son
expiration ; l'application ne connaîtrait plus la fin effective du transfert
et ne pourrait pas révoquer immédiatement une URL déjà délivrée. Elle n'est
donc pas activée comme un remplacement équivalent aux garanties actuelles.
[URLs présignées Cellar](https://www.clever.cloud/developers/doc/deploy/storage/cellar/#presigned-urls).

Si la limite est rédhibitoire pour le besoin réel, le repli conservant les
garanties sans nouvelle logique de transfert est un proxy/load balancer avec
des délais adaptés. Il peut engendrer un coût et exige une validation avant
souscription. Une autre option est un téléchargement Cellar présigné très
court, mais sa révocation et la protection des transferts doivent être validées
explicitement ; aucune ouverture publique permanente n'est proposée.

Pour revenir en arrière : arrêter l'application après fin/annulation des
traitements, restaurer les variables et le hook sauvegardés puis :

```sh
clever restart --commit '<COMMIT_PRECEDENT_COMPATIBLE_0042>'
```

Ce commit doit comprendre l'annulation du lot B bis et être compatible avec
les paramètres conservés. Ne pas supprimer les migrations, les objets Cellar
ou les données métier. Les fichiers restent disponibles seulement si le
backend et le bucket/chemin mémorisés restent accessibles au code de repli.
