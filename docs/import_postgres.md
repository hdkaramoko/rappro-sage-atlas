# Imports JSONL volumineux sur PostgreSQL

Le guide actuel de reprise et de déploiement est
[Imports reprenables sur Onyxia](imports_reprenables_onyxia.md). Il précise les
checkpoints PostgreSQL, le worker supervisé, le PVC et la finalisation encore
monolithique. Les mesures datées ci-dessous décrivent l'ancien chemin.

En mode local, le formulaire conserve le fichier, enregistre un traitement puis lance
`run_matching_job` dans un processus indépendant de Gunicorn. Le transfert HTTP
doit se terminer avant l'affichage du suivi ; le chargement métier s'effectue
ensuite en arrière-plan.

## Déploiement

### PostgreSQL 18 local pour les tests

Depuis la racine du dépôt, avec Docker Desktop démarré :

```powershell
docker compose -f compose.test.yml up -d --wait
.venv/Scripts/python.exe -m examples.run_postgresql_tests check
.venv/Scripts/python.exe -m examples.run_postgresql_tests migrate
.venv/Scripts/python.exe -m examples.run_postgresql_tests test
.venv/Scripts/python.exe -m examples.run_postgresql_tests benchmark
```

Le conteneur utilise uniquement `127.0.0.1:55438`, la base `imports_local`,
l'utilisateur `imports_local` et le mot de passe de développement
`imports_local_only`. Son volume `rappro-imports-local-test_postgres18-test`
est indépendant des bases déployées. Le montage `/var/lib/postgresql`
correspond à l'organisation de l'[image officielle PostgreSQL 18](https://github.com/docker-library/docs/blob/master/postgres/README.md).

Le lanceur configure explicitement `config.import_test_settings` et vérifie
`connection.vendor`, la version 18, le port et le nom de base. Il transmet
les paramètres locaux aux sous-processus sans modifier le `.env` ni les
variables du terminal. Les tests créent puis suppriment `test_imports_local` ;
le benchmark utilise séparément `benchmark_imports_local`. Ces deux noms sont
réservés à ces outils. `imports_local` conserve ses migrations et ses données
locales entre deux démarrages.

Les tests reprennent la sélection du workflow `imports-postgresql.yml` et
ajoutent les validations automatiques, le cadrage et les actions métier.
Une sélection ciblée reste possible :

```powershell
.venv/Scripts/python.exe -m examples.run_postgresql_tests test imports_app.test_resumable
```

Le benchmark compare la fonction d'absences réelle au code d'avant correctif,
extrait d'une révision Git fixe. Il utilise les modèles, migrations, index et
lots de 500 réels, avec 10 % d'absences, des JSON synthétiques et trois
répétitions alternées. Il vérifie les données puis annule chaque mesure pour
préserver les mêmes conditions. Il mesure cette phase, sans promettre un gain
identique sur l'import complet. Les requêtes pathologiques sont bornées par
une limite globale de 60 secondes ; un dépassement est rapporté comme une
borne inférieure, jamais comme une durée d'exécution complète.

Pour ne mesurer que certains volumes :

```powershell
.venv/Scripts/python.exe -m examples.run_postgresql_tests benchmark 50000 300000
```

Les variables `IMPORT_BENCHMARK_DEADLINE`, `IMPORT_BENCHMARK_REPETITIONS`,
`IMPORT_BENCHMARK_REPORT` et `IMPORT_BENCHMARK_BASELINE` permettent de changer
la limite, le nombre de répétitions, le nom du JSON sous `prompts` et la révision
de référence. Les journaux sont dans `prompts/audit_postgresql18_*_latest.log`.
Exécuter les tests et les benchmarks séparément pour ne pas biaiser les mesures.

Pour arrêter l'environnement en conservant le volume :

```powershell
docker compose -f compose.test.yml stop
```

### Paramètres des environnements déployés

- Renseigner `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`
  et `POSTGRES_PORT`, puis exécuter `python manage.py migrate`.
- Définir `DJANGO_DEBUG=False` (la variable `DEBUG` seule n'est pas utilisée).
  Les commandes d'import désactivent également le debug pour éviter la rétention
  des requêtes SQL et de leurs paramètres JSON en mémoire.
- Appliquer les manifestes Ingress actualisés : taille maximale de requête
  de 5 Go plus la marge multipart, délais de transmission et de réponse de
  600 secondes. Vérifier les limites du proxy éventuellement placé en amont.
  Référence : [annotations Ingress NGINX](https://kubernetes.github.io/ingress-nginx/user-guide/nginx-configuration/annotations/).
- Conserver `var/matching` sur un volume persistant. Si plusieurs pods servent
  l'application, ils doivent partager les fichiers de suivi et les JSONL.
  Un processus détaché survit à la requête, mais pas à l'arrêt de son conteneur.

## Garanties et coûts

L'empreinte est calculée pendant la réception puis revérifiée par le worker.
Sur Linux et sur le même volume, le fichier temporaire est renommé sans seconde
copie. Sur Windows ou entre volumes, une copie reste nécessaire.

Un verrou consultatif PostgreSQL de session sérialise les imports, y compris
ceux lancés en ligne de commande ou depuis un autre pod. Il est libéré à la fin
du traitement et lorsque PostgreSQL détecte la déconnexion du processus.
Ce mécanisme requiert une connexion stable : avec PgBouncer, utiliser un accès
direct ou le mode de pooling par session pour les workers.

Inventaires, contrôles et photographies des propositions sont insérés par lots.
Les projets sont réutilisés pendant l'import ; les validations lisent les
photographies progressivement, et le traitement collectif conserve des
identifiants plutôt que toutes les preuves en mémoire. Les contrôles métier et
le report des décisions restent appliqués.

Pour les jobs v2/v3, les inventaires PostgreSQL sont validés par lots dans une
campagne privée, avec leur checkpoint en base. La transaction finale englobe
encore les projections et les traitements métier ; une erreur à ce stade annule
la finalisation, mais conserve les inventaires préparés. Elle peut retenir les
verrous métier longtemps. Les compteurs durables et le heartbeat sont en base ;
`progress.json` et `import.log` complètent les mesures.
Les exceptions complètes sont conservées dans `worker.log`.

## Relancer après une interruption

Vérifier d'abord que le worker est réellement arrêté et conserver son répertoire
de fichiers. Depuis le même environnement et avec la même configuration :

```sh
python manage.py run_matching_job <uuid-du-traitement> --resume
```

Pour les nouveaux jobs PostgreSQL v2/v3, cette commande reprend au checkpoint des
sources. La finalisation métier est rejouée intégralement si elle n'a pas été
publiée. Les jobs `RETRYABLE` et `INTERRUPTED` peuvent être repris ; un traitement
`FAILED` pour contrat invalide doit être soumis à nouveau après correction.
Les anciens jobs sans checkpoint, v1 et l'import direct restent atomiques.
Le même fichier déjà publié est détecté comme doublon.

Pour un fichier déjà présent sur le serveur, on peut éviter le transfert HTTP :

```sh
python manage.py import_review_bundle /chemin/campagne_30102026.jsonl
```

Cette commande est synchrone et ne crée pas de ligne de suivi `MatchingJob`.
Ne pas exécuter `prepare_sqlite_imports` sur PostgreSQL.

## Mesures et optimisation SQL des imports (3 décembre 2026)

Le worker émet un seul journal JSON `imports_app.metrics: import_metrics` par
tentative, y compris si elle est interrompue. Il ne conserve ni texte SQL ni
paramètres. `seconds` est la durée de la phase ; `cumulative_seconds` indique
le temps écoulé depuis le début de la tentative. Les phases parentes incluent
leurs sous-phases : **ne pas additionner leurs durées ou leurs requêtes**.
Le compteur SQL couvre la connexion Django du thread d'import ; le heartbeat
utilise une connexion indépendante. `sql_seconds` mesure les appels client
`execute`, pas le CPU PostgreSQL ni tous les fetchs des curseurs serveur.

Phases : `verification`, `preparation`, `preparation_batches`, `publication`,
`publication_batch_reads`, `projection_writes`, `proposal_decision_carry`,
`validation_carry`, `automatic_collective_validations`, `global_controls`,
`business_carry`, `odg_cascade`, `control_index` et `accounting`.
Les métriques complètent les durées déjà conservées dans les checkpoints.

Sur Cellar, `cellar_source_head` et `cellar_source_reads` mesurent les accès à
la source. `source_opens`, `source_get_requests` et `source_bytes_read` comptent
les ouvertures, tentatives GET et octets réellement lus (y compris les octets
relus). La vérification complète, la préparation depuis l'offset durable et la
publication relisent intentionnellement le JSONL. La création du staging lit
aussi son en-tête ; le buffering peut alors lire quelques octets supplémentaires.
`verification_bytes` et `preparation_bytes` distinguent les volumes logiques.
Les anciens chemins atomiques peuvent encore relire le fichier pour son hash.
Le protocole de reprise et ces relectures sont conservés.

`cellar_progress` mesure ensemble les deux écritures existantes : progression
mutable et événement immuable. `progress_put_attempts` et `event_put_attempts`
en donnent les nombres. Aucun envoi Cellar n'est ajouté par la télémétrie.
Le journal `import_upload_receive` mesure la réception par Django avec hash et
taille ; il exclut le buffering du proxy en amont. Pour Django → Cellar,
`upload` mesure le transfert et sa vérification HEAD. Le benchmark filesystem
mesure une copie locale, pas un transfert navigateur ni le renommage du parcours
HTTP Linux. `peak_rss_bytes` est le maximum RSS **du processus depuis son
démarrage**, en octets, et non le pic isolé de chaque phase ; utiliser un
processus neuf pour comparer les pics. Il ne couvre pas la mémoire PostgreSQL.

Les propositions sont lues par lots d'au plus 500 propositions et 500 lignes
Atlas ; une proposition individuelle plus grande reste indivisible. Inventaire,
transactions, revues et décisions précédentes sont chargés pour ce lot, sous les
verrous de publication, jamais pendant la préparation durable. Les transactions
canoniques nouvelles sont insérées par lots, sans ignorer les conflits. Les
identités de publication utilisent une lecture et une insertion groupées avec
la contrainte unique toujours active entre lots. Les identités historiques
conservent leur chemin de compatibilité. Les écritures des décisions et des
groupes conservent leur ordre et leurs versions ; elles ne sont pas converties
en mises à jour massives. Le cache des contributions est réservé à la passe
stable de diagnostic du report et à la projection collective avant décisions :
16 pièces et 500 contributions au maximum.
Il est détruit avant les suppressions et reste désactivé pendant les décisions
automatiques/manuelles. Les savepoints par pièce ne changent pas.
L'en-tête immuable de la campagne est partagé pendant le report ; les métadonnées
volumineuses de la campagne d'origine ne sont pas chargées pour afficher son nom.
Le précontrôle et l'examen automatique partagent aussi cet en-tête quand l'identité
de campagne correspond. Les contrôles globaux réutilisent, pour au plus 1 000
projets, le seul indicateur d'identités Sage incomplètes fondé sur les colonnes
sources immuables. Ce cache est limité à une lecture ; affectations, corrections
et compteurs ODS restent frais à chaque lot.
Le calcul des entrées métier, commun aux contrôles globaux et au cadrage,
réutilise également cette campagne au lieu de joindre son en-tête pour chaque
observation. Les corrections et liens restent chargés depuis la base.

### Reproduire sur PostgreSQL, Onyxia ou Clever Cloud

Depuis un checkout du dépôt avec les dépendances de développement installées,
utiliser un PostgreSQL de recette avec le droit de créer une base. Le script
crée puis supprime une **nouvelle base de benchmark** à chaque invocation ; les
tables de la base applicative ne sont pas utilisées. Les ressources et la
configuration PostgreSQL doivent être identiques avant/après, sans tests ni
autre charge en parallèle. Le worker supervisé de recette doit rester arrêté.

```sh
export DJANGO_SETTINGS_MODULE=config.import_test_settings
export IMPORT_TEST_POSTGRES=1
export IMPORT_TEST_HOST=127.0.0.1 IMPORT_TEST_PORT=55438
export IMPORT_TEST_DB=imports_local IMPORT_TEST_USER=imports_local
export IMPORT_TEST_PASSWORD=imports_local_only
export MATCHING_STORAGE_BACKEND=filesystem
for repetition in 1 2 3; do
  for variant in baseline optimized; do
    python -m examples.benchmark_campaign_import --variant "$variant" \
      --rows 1000 --report "prompts/import_benchmark/$variant-$repetition.json"
  done
done
python -m examples.compare_campaign_import \
  --before 'prompts/import_benchmark/baseline-*.json' \
  --after 'prompts/import_benchmark/optimized-*.json' \
  --output prompts/import_benchmark/comparison.json
```

Sur Onyxia/Clever Cloud, remplacer les variables `IMPORT_TEST_*` par celles du
PostgreSQL de recette. Pour Cellar, définir aussi `MATCHING_STORAGE_BACKEND=s3`,
`MATCHING_JOB_RUNNER=supervised`, les quatre paramètres Cellar/bucket documentés
dans le guide Clever Cloud et les paramètres `POSTGRES_*` nécessaires au contrôle
initial de configuration. Le benchmark écrit et nettoie seulement les préfixes
S3 des UUID qu'il crée. Son processus appelle le même `run_job` que le worker.
La configuration de test évite de lancer un second worker en arrière-plan.

Pour le fichier réel, remplacer `--rows 1000` par
`--file /volume/campagne.jsonl` **dans les deux variantes**. Le script conserve
le fichier original et prépare une copie de renouvellement : nom différent
et empreinte de flux recalculée. Sur le jeu synthétique seulement, 10 % des
libellés Atlas sont aussi modifiés pour couvrir les décisions invalidées.
Il ajoute jusqu'à 20 décisions humaines via le service métier réel entre les
deux imports. Vérifier la représentativité de cette variante pour le JDD réel.
La référence `--baseline` par défaut est le commit
`7519948b33657a945b77fb16af7371e0f5621780` ; ses fonctions métier sont chargées
dans le processus de benchmark avec la même instrumentation et le même worker.
La branche courante n'est pas changée.

La comparaison échoue si les photographies métier diffèrent. Elle couvre toutes
les tables de rapprochement, inventaires, montants, affectations, décisions,
signatures, diagnostics, audits et cadrage. Seuls les horodatages, UUID de requête,
référence au job et hash physique du fichier sont exclus des empreintes de
comparaison. Les signatures métier et les relations numériques restent incluses.
Les rapports bruts et les médianes de la mesure locale sont dans
[`prompts/import_benchmark`](../prompts/import_benchmark/).
Le jeu v3 synthétique n'établit pas le gain sur 1,6 Go : l'objectif de 20–30 %
doit encore être vérifié avec le fichier réel et le réseau Cellar.

### Résultats locaux du premier chantier

État de validation : les 294 tests PostgreSQL ciblés passent. Le premier import
historique de `campagne_28112026.jsonl` (1 352 270 824 octets) a réussi sur la
référence : 5 192,32 s, 1 093 535 requêtes, 2 739,58 s d'appels SQL client et
4,51 Gio de pic mémoire processus. Les contrôles globaux prennent 2 296,67 s,
les validations automatiques/collectives 1 108,06 s et le cadrage 183,98 s.
Le scénario manuel du benchmark a ensuite demandé une sélection explicite sur
des Confirmé ambigus ; le générateur choisit désormais des Exact individuels
admissibles. La comparaison historique complète avant/après n'est pas terminée :
**aucun gain sur ce volume n'est validé**. Les mesures synthétiques ci-dessous
sont intermédiaires, antérieures aux derniers changements de lecture d'en-tête.

Trois répétitions alternées avant/après, chacune dans un processus et une base
neufs, sur PostgreSQL 18.7 Docker (4 CPU, limite de 4 Gio), worker Python 3.12
sous Windows. Le JSONL synthétique fait 1 282 772 octets : 500 lignes Atlas,
500 écritures Sage, 500 propositions et 125 contrôles, avec quatre écritures
par pièce. Le renouvellement contient vingt décisions humaines, ainsi que des
sources inchangées et modifiées. Les empreintes de **toutes les tables métier
sont identiques avant/après pour les trois répétitions et les deux scénarios**.

Médianes ; le temps inclut la copie locale initiale et le vrai `run_job` :

| Mesure | Avant | Après |
| --- | ---: | ---: |
| Premier import, durée | 38,00 s | 31,57 s (−16,9 %) |
| Premier import, requêtes | 25 705 | 19 716 (−23,3 %) |
| Premier import, temps SQL client | 23,30 s | 18,47 s |
| Premier import, pic RSS processus | 111,1 Mio | 110,7 Mio |
| Renouvellement manuel, durée | 21,89 s | 14,04 s (−35,8 %) |
| Renouvellement manuel, requêtes | 13 030 | 7 716 (−40,8 %) |
| Renouvellement manuel, temps SQL client | 11,98 s | 7,76 s |
| Renouvellement manuel, pic RSS processus | 122,5 Mio | 126,4 Mio |

Au premier import, les écritures de projection passent de 9 000 à 4 501
requêtes (10,19 → 4,80 s). Les validations automatiques/collectives restent
à 11 009 requêtes et environ 19 s : elles dominent désormais le temps total.
Au renouvellement, le report contrôlé passe de 3 825 à 3 510 requêtes
(6,10 → 5,34 s) ; les écritures de projection passent de 3 000 à 1 001.
Les mesures des autres phases et le temps SQL correspondant figurent dans
le JSON de comparaison. Le cache stable ne s'applique pas aux réservations
en cours de mutation, ni aux premiers imports sans contributions reportées.
La [synthèse JSON versionnée](import_performance_results.json) conserve les
durées, requêtes et temps SQL de toutes les phases mesurées.

La copie locale du petit fichier prend environ 8 ms. Le réseau HTTP et Cellar
ne sont pas mesurés ici : aucun accès à ces environnements ni au JDD de 1,6 Go
n'a été utilisé. Les trois parcours de lecture et les deux PUT de progression
par rappel restent en place, avec leurs compteurs pour la prochaine mesure
réelle. Ces résultats ne permettent pas d'extrapoler une durée sur 1,6 Go ni de
revendiquer l'objectif de 20–30 % pour tous les premiers imports.

## Vérification du 1er novembre 2026

Le fichier `data/outputs/campagne_30102026.jsonl` (534 535 510 octets) a été
importé intégralement dans une base SQLite de test isolée, via le parcours ORM
utilisé pour PostgreSQL : 342 910 observations d'inventaire, 12 548 groupes et
243 561 contrôles. Publication réussie en 851,53 secondes (environ 14 minutes),
avec une mémoire observée autour de 100 Mo. Ce temps local n'est pas un
benchmark PostgreSQL et ne mesure pas le transfert HTTP.

La sélection de tests ciblés comporte 90 réussites et un test d'intégration
PostgreSQL ignoré, faute d'instance disponible. Les deux scénarios en échec dans
la suite complète ont été reproduits sur le code d'origine : compatibilité
d'un en-tête historique v2 avec le mode collectif ACTIVE et scénarios de
publication SQLite (concurrence et reprise d'une décision historique).
