# Lot C — Déploiement et recette du module Export

Étude et adaptations du 18 décembre 2026. **Un export réel de 300 000 lignes
a réussi avec le moteur asynchrone actuel**, sans relever ses limites. Une
seule recette de volume a été exécutée ; les configurations et procédures
distantes sont préparées mais n'ont pas été appliquées.

## Preuve de capacité utile

Recette isolée : PostgreSQL 18 jetable limité à 2 CPU/2 Gio, application Python
3.12.0/Django 6.1.3 sur Windows, fixture 4C réutilisée avec uniquement les 30
projets de 10 000 lignes. Les règles de reconstruction, le writer, le worker
supervisé, le suivi, les habilitations et les plafonds applicatifs réels sont
conservés. Aucun profil neutralisant les délais n'est utilisé.

| Mesure | Résultat |
| --- | ---: |
| Lignes effectivement téléchargées et vérifiées | **300 000** |
| Génération et publication | **357,02 s — 5 min 57 s** |
| Temps CPU du processus de génération, échantillonné | 328,86 s |
| Taille du XLSX | **44 259 687 octets — 44,26 Mo / 42,21 Mio** |
| Pic de mémoire résidente du générateur | 102,84 Mio |
| Pic de mémoire privée engagée Windows | 761,21 Mio |
| Pic de temporaire échantillonné | 489,40 Mio |
| Téléchargement HTTP local complet | 0,406 s |
| Application consultable pendant la génération | Oui |
| Purger autonome vivant pendant la génération | Oui |
| Compteurs finaux | 300 000 / 300 000, 100 %, état Disponible |
| Purge après échéance | Fichier, métadonnées et réservation nettoyés ; temporaire vide |

Le téléchargement est lu par blocs de 64 Kio vers un fichier. Le XML du XLSX
est ensuite parcouru en flux : 31 en-têtes conformes au contrat, exactement
300 000 lignes, codes des projets du périmètre et CRC du flux ZIP contrôlés.
Le POST de création applique CSRF ; le statut et le téléchargement utilisent
une vraie session de superadministrateur. Le worker et le purger sont deux
processus indépendants. Les migrations, dont 0041/0042, ont été appliquées sur
la base synthétique vide avant la préparation des données.

[Mesures brutes sans données métier ni identifiants de session](lot_c_export_300000_mesures.json).
Le XLSX et les données synthétiques restent dans `.work_app/export-lot-c`, hors
image Docker et hors versionnement. La préparation de fixture est exclue du
temps de génération. Le générateur est limité par affinité à deux processeurs
logiques ; ce n'est pas une réservation CPU ni une limite mémoire de conteneur.
L'échantillonnage à 250 ms peut manquer de brefs pics. La mémoire du web, du
superviseur, du purger et de PostgreSQL n'est pas incluse dans le pic du générateur.

**Cette réussite valide le parcours local à 300 000 lignes, pas les performances
Linux, Cellar ou du réseau utilisateur.** Le serveur HTTP de recette est WSGI
local, pas le Gunicorn Linux de production ; aucun proxy distant n'a été testé.
Le cache Docker local contenait Python 3.13/Django 5.2, différent du runtime
cible : il n'a pas été utilisé pour prétendre certifier le déploiement cible.

## Architecture préparée

| Sujet | Onyxia DEV/PREPROD/PROD | Clever Cloud |
| --- | --- | --- |
| Génération | Sidecar `export-worker` dans le pod existant | Worker Python numéroté `_1`, distinct de l'import `_0` |
| Isolation | Ressources du conteneur propres au worker | Processus indépendants mais CPU/RAM/disque partagés dans l'instance |
| Résultat privé | Nouveau PVC RWO, 4 Gio physiques, quota applicatif 3 Gio | Bucket Cellar privé existant, préfixe `exports/`, quota applicatif 3 Gio |
| Temporaire | `emptyDir` sur disque, taille 15 Gio, partagé avec web/purger | `/tmp/equinoxe-export-tmp`, au moins 15 Gio réellement libres à confirmer |
| Purge indépendante | Sidecar `export-purger`, `purge_exports --loop` | `clevercloud/cron.json`, toutes les 15 minutes avec environnement chargé |
| Web | Deux workers Gunicorn `gthread`, deux threads chacun | Même commande proposée dans `exports.env.example` |
| Redéploiement | Une réplique, `Recreate`, volumes partagés dans le même pod | Arrêt préalable coordonné pour migration ; objets Cellar conservés |

Les conteneurs d'import gardent leurs ressources, commande, PVC et verrou.
Les processus partagent la base : les coûts SQL, le snapshot long et la pression
d'I/O ne disparaissent pas. La publication d'une nouvelle campagne peut toujours
faire refuser le résultat au contrôle final, comme avant. Aucune règle métier,
habilitation ou disposition de l'interface n'est modifiée.

### Ressources et stockage Onyxia

Par environnement : worker réservé à 1 vCPU/1 Gio, limites 2 vCPU/2 Gio ;
purger supplémentaire réservé à 100 mCPU/128 Mio, limites 500 mCPU/512 Mio.
Avec les réservations existantes web/import, le pod totalise **2,1 CPU et
4,125 Gio RAM réservés**, limites additionnées **6,5 CPU et 14,5 Gio**.
Les réservations ne signifient pas que tous les processus consomment leur limite.

Le worker réserve 16 Gio de stockage éphémère, limite 17 Gio, pour le budget
de fabrication de 15 Gio et les marges de logs/overlay. Le PVC résultats de
4 Gio fournit la marge du filesystem pour 3 Gio de quota utile. Les imports
ne partagent aucun de ces deux espaces. Le web doit voir le même temporaire
pour son contrôle d'admission et le même résultat pour le téléchargement.

Le partage dans un seul pod évite un CronJob montant un PVC RWO sur un autre
nœud. Les quotas, le stockage par défaut, le support de `fsGroup: 1000` et la
capacité des nœuds doivent être confirmés avant provisionnement.
[Volumes Kubernetes](https://kubernetes.io/docs/concepts/storage/volumes/),
[stockage éphémère](https://kubernetes.io/docs/concepts/storage/ephemeral-storage/).

### Compatibilité Clever Cloud

Le runtime Python permet des workers numérotés et un cron par instance.
Le modèle retire l'ancien `CC_WORKER_COMMAND` avant de passer à `_0` et `_1`,
pour ne pas doubler l'import. Les copies pendant un redéploiement restent
sérialisées par PostgreSQL. [Workers officiels](https://www.clever.cloud/developers/doc/manage/workers/).

L'isolation stricte 1/2 vCPU et 1/2 Gio par processus n'est pas fournie par ce
modèle partagé. L'offre et le nombre d'instances actuels n'ont pas été inspectés.
Si les ressources agrégées ou les 15 Gio libres ne sont pas disponibles, cette
configuration ne doit pas être activée sans solution validée : exécuteur séparé
ou offre adaptée. Aucune nouvelle application ou augmentation d'offre n'a été créée.

Les résultats privés persistent dans Cellar après remplacement d'instance.
Le cron utilise `/bin/bash -l -c` pour charger les variables ; il ne dépend pas
du worker de génération. [CRON officiel](https://www.clever.cloud/developers/doc/manage/cron/).

## Téléchargement : ce qui est préparé et ce qui reste à prouver

Le parcours existant transmet le fichier final en flux via `FileResponse` et
le navigateur effectue un téléchargement natif, sans `Blob` géant. Gunicorn
utilise désormais `gthread` et plusieurs workers : un transfert n'immobilise
plus l'unique worker web. Son délai de silence reste 600 s ; le délai gracieux
est 60 s dans une grâce de pod de 90 s. Les ingress conservent 600 s entre
lectures et désactivent explicitement le buffering des réponses. Les autres
proxies et les délais vers le client doivent être vérifiés sur les cibles.
[Gunicorn](https://gunicorn.org/reference/settings/),
[NGINX](https://kubernetes.github.io/ingress-nginx/user-guide/nginx-configuration/configmap/#proxy-read-timeout).

Clever Cloud documente une requête backend limitée à **180 s**, même si la
fabrication est asynchrone. 700 Mo requièrent environ **31,1 Mbit/s utiles**
pour tenir 180 s ; le XLSX de cette recette de 300k lignes requiert environ
**2 Mbit/s**. Ces calculs ne prouvent pas le débit réel ni la durée maximale
observée sur l'application. [Limite officielle](https://www.clever.cloud/developers/doc/network/load-balancers/).

Un lien privé présigné Cellar permettrait de contourner ce proxy, mais ne
conserve pas automatiquement la révocation immédiate et l'observation de la fin
du transfert. Il n'est pas activé comme une solution équivalente. Le repli
préservant les garanties actuelles est un proxy à délais adaptés, soumis à
validation commerciale ; l'alternative Cellar nécessite une validation explicite
de ses garanties de révocation et de conservation.
[Présignature Cellar](https://www.clever.cloud/developers/doc/deploy/storage/cellar/).

Le contrôle cible est un export représentatif **d'au moins 300 000 lignes**,
après les vérifications légères et autorisation. Les paliers 10k/100k et les
volumes supérieurs ne sont pas multipliés. Un test de transport de 700 Mo,
indépendant de la fabrication Excel, reste une vérification optionnelle ciblée
si la capacité maximale doit être ouverte : voir la recette ci-dessous.

## Fichiers et vérifications livrés

- `k8s/{dev,preprod,prod}/deployment.yaml` : worker, purger, montages,
  ressources et web multithread. Référence explicite au Secret applicatif par
  environnement, à renseigner avec la clé existante correcte, sans rotation implicite.
- `exports-config.yaml` et `exports-pvc.yaml` dans chacun de ces répertoires :
  budgets validés et volume privé distinct ; `ingress.yaml` : buffering désactivé.
- `dockerfile` : commande web cohérente ; `.dockerignore` : exclusion des données,
  environnements virtuels, secrets et artefacts de travail du contexte/image.
- `clevercloud/exports.env.example`, `clevercloud/cron.json` : modèle de
  configuration et purge indépendante. Aucun secret réel dans ces fichiers.
- Commandes `export_preflight` (lecture seule : PostgreSQL, migrations, disque,
  HEAD du bucket) et `purge_exports --loop` (mode autonome avec SIGTERM/retry).
  HEAD ne certifie pas les ACL privées ; les erreurs de nettoyage restent journalisées.
- `tools/render_export_deployment.py` : plan local avec image SHA et Job de
  migration nommés, sans connexion distante ; `tools/check_export_deployment.py` :
  cohérence YAML des trois environnements et syntaxe du cron, vérifiées.
- `tools/export_capacity_once.py`, `config/export_capacity_settings.py` et
  option `--portfolio-only` du préparateur 4C : recette strictement isolée,
  sans neutralisation des plafonds et sans répétition des volumes.

Contrôles réussis : trois jeux de manifests, modèle concret de rendu DEV/PROD,
cron JSON, diagnostic local, purge autonome et après échéance, recette unique
300k, Ruff et `git diff --check`. Aucun ensemble de tests métier lourd n'a été
rejoué : les changements concernent le déploiement et les commandes techniques.

La lecture locale a constaté **aucun contexte Kubernetes sélectionné** et
l'absence de CLI Clever Cloud. Les ressources et quotas distants, l'offre
courante, les secrets applicatifs, le bucket privé et les contraintes effectives
du téléchargement ne sont donc pas déclarés vérifiés. Il n'y a pas de validation
serveur Kubernetes ni de build Linux certifié dans cette recette.

## Procédures opérationnelles et recette restante

- [Onyxia : préparation, quotas, arrêt, migrations, démarrage et retour arrière](lot_c_export_onyxia.md).
- [Clever Cloud : ressources, variables, migration, workers, cron et retour arrière](lot_c_export_clever_cloud.md).

Les deux procédures distinguent lecture/préparation et actions distantes à
valider. Aucune migration distante, application de manifeste, création de PVC,
modification d'offre, création de service ou push n'a été réalisée.

Après validation du déploiement : petit export et droits, suivi/annulation,
reconnexion, redémarrage du worker et purge, puis un seul export 300k avec
mesures réelles. Préserver la protection des téléchargements actifs et constater
la libération des réservations après leur fermeture ou expiration.

Pour un contrôle **ultérieur** du transport 700 Mo, utiliser un artefact
synthétique de transport dans un environnement isolé approuvé, pas un export
métier ni un nouveau passage de reconstruction. Vérifier 700 000 000 octets et
une empreinte, puis mesurer via la route authentifiée et son proxy réel :

```sh
curl --fail --location --cookie cookies-prives.txt --max-time 3600 \
  --output transport-700mo.bin \
  --write-out 'http=%{http_code} octets=%{size_download} duree=%{time_total} debit=%{speed_download}\n' \
  '<URL_AUTHENTIFIEE_DE_L_ARTEFACT_SYNTHETIQUE_700MO>'
```

Les cookies et l'URL ne sont pas à committer. Ce test n'a pas été exécuté ;
il ne remplace ni la vérification d'intégrité du vrai XLSX 300k déjà réalisée,
ni la validation préalable des essais distants.
