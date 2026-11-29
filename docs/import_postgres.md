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
