# Reprise des travaux utilisateurs — migrate_validations

La commande est indépendante des imports ordinaires. Elle lit une base PostgreSQL source en transaction READ ONLY et écrit uniquement dans la base Django `default`, sur une campagne courante, publiée et intégrale. Elle ne crée ni utilisateurs ni permissions. Aucun identifiant technique source n’est utilisé comme clé étrangère cible.

## Préparation

1. Restaurer les deux dumps d’audit ; créer une nouvelle base de travail depuis la cible restaurée. Conserver les deux bases d’audit intactes. Ne jamais utiliser la production pour la recette.
2. Configurer `default` sur cette copie et appliquer les migrations, dont `0040_validation_migration_provenance`. Le schéma source reste inchangé. Les tables de provenance sont couvertes par le verrou de conservation PostgreSQL.
3. Créer/restaurer les comptes et portefeuilles nécessaires dans la copie, puis remplir [le modèle de correspondance](../examples/migrate_validations_user_map.json). Chaque identité source est un username exact ; `target` est le username cible exact, `projects` une liste explicite de codes. Même un administrateur doit être autorisé explicitement pour les projets du lot. Les habilitations sont vérifiées dans les deux bases ; un compte absent/inactif ne provoque aucune élévation automatique de privilèges.
4. Utiliser un rôle source limité à SELECT. La connexion force également READ ONLY et un snapshot REPEATABLE READ. Ne pas exporter de mot de passe dans le terminal, les rapports ou un fichier de correspondance.

Les comptes de recette utilisés pour le rapport ont été créés uniquement dans les copies locales, sans mot de passe utilisable. Leur correspondance ne vaut pas validation d’une correspondance en production.

## Connexions sécurisées

`--source` accepte uniquement `env:NOM_VARIABLE` ou `service:NOM_LIBPQ`. Une URL/DSN brute dans les arguments est refusée. Pour un serveur distant, configurer TLS avec vérification du certificat dans le service libpq (`sslmode=verify-full`), ou le tunnel sécurisé de l’environnement.

Préférer un fichier `pg_service.conf` ne contenant aucun mot de passe et un `PGPASSFILE` protégé, ou une variable DSN injectée par le gestionnaire de secrets. Ne pas utiliser `echo`, le mode shell trace ou `--traceback` avec des secrets.

La cible utilise la configuration Django existante. Pour isoler la recette locale de tout `.env` métier, utiliser `config.import_test_settings`, `IMPORT_TEST_POSTGRES=1` et les variables `IMPORT_TEST_HOST`, `IMPORT_TEST_PORT`, `IMPORT_TEST_DB`, `IMPORT_TEST_USER`, `IMPORT_TEST_PASSWORD` pointant sur la copie. Le nom de cette configuration ne lance pas de tests ni de création automatique de base lorsqu’on appelle la commande.

## Exécution locale PowerShell

Après injection des variables ci-dessus et configuration du service source :

```powershell
$env:DJANGO_SETTINGS_MODULE = 'config.import_test_settings'
$env:IMPORT_TEST_POSTGRES = '1'
# IMPORT_TEST_* désignent exclusivement la copie locale.
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py migrate

# Simulation sans aucune écriture en base ; mode par défaut.
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py migrate_validations --source service:equinoxe_ancienne --target-campaign 1 --user-map chemin/users.json --report chemin/simulation.json --manifest chemin/plan.json

# Application du même plan, après examen du rapport.
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py migrate_validations --source service:equinoxe_ancienne --target-campaign 1 --user-map chemin/users.json --apply --report chemin/application.json --manifest chemin/plan.json
```

Remplacer `1` par l’identifiant vérifié de la campagne cible. `--dry-run` est aussi accepté explicitement ; il est incompatible avec `--apply`. Sans `--manifest`, son chemin est `<report>.manifest.json` : utiliser alors le même rapport entre simulation/application, ou préciser le manifeste pour garder des rapports séparés. Rapport et manifeste doivent avoir des chemins différents.

Une erreur de connexion n’affiche pas le détail libpq. Une erreur métier annule l’ensemble du lot. Si seule l’écriture du rapport échoue après commit, le message indique que le lot est terminé ; consulter le registre avant toute nouvelle action.

## Exécution dans un environnement Onyxia

Ces commandes sont des instructions, aucun déploiement n’a été réalisé. Dans un terminal du conteneur contenant cette version du dépôt, se placer dans `app-suivi-reconciliation`. Injecter les accès aux bases de copie par les secrets de l’environnement, monter les fichiers de correspondance et de service dans un répertoire privé, et conserver rapports/manifeste sur un volume persistant privé.

```bash
# Variables de configuration et secrets fournis par l’environnement, sans valeur en argv.
export DJANGO_SETTINGS_MODULE=config.import_test_settings
export IMPORT_TEST_POSTGRES=1
# IMPORT_TEST_DB doit être la copie de travail, jamais la base de production.
python manage.py migrate
python manage.py migrate_validations --source service:equinoxe_ancienne --target-campaign 1 \
  --user-map /workspace/prive/users.json --dry-run \
  --report /workspace/prive/simulation.json --manifest /workspace/prive/plan.json
python manage.py migrate_validations --source service:equinoxe_ancienne --target-campaign 1 \
  --user-map /workspace/prive/users.json --apply \
  --report /workspace/prive/application.json --manifest /workspace/prive/plan.json
```

Les hôtes, ports, autorités de certification et chemins de montage dépendent de l’espace Onyxia : les renseigner dans la configuration sécurisée de cet espace. Ne pas mettre les accès réels dans ce document ou dans Git. Toute future exécution en production demeure une opération séparée.

## Contrats de sécurité et d’intégrité

- Le manifeste contient les empreintes des données source utiles, de l’état cible utile, du fichier de correspondance et du code de reprise/services. Toute différence impose une nouvelle simulation. Les adresses de connexion et mots de passe n’y figurent pas.
- L’application acquiert les verrous existants de publication/conservation, le verrou Campaign et ceux des utilisateurs/portefeuilles/projets mappés. Les services conservent leurs contrôles de versions, de preuve et de capacité. Une seconde lecture de la source avant commit détecte son évolution pendant le traitement.
- Les archives et mutations métier sont dans une seule transaction. Une exception annule corrections, liens, décisions, index, cadrage et provenance du lot. Une seconde exécution identique retourne `already_applied` ; si l’état pertinent de la cible a évolué depuis, la commande refuse de poursuivre automatiquement.
- Toute décision cible est protégée : MANUAL/AUTO, brouillon modifié, rejet, correction, action existante, arbitrage de contrôle ou rapprochement automatique ODG. Un rapprochement ODG automatique peut être protégé même en l’absence de LineReview.
- Les seules équivalences supplémentaires sont locales à la commande : prix unitaire descriptif Atlas, attribut Sage « Nature de dépenses » et exclusion CLO sans dépendance affectée. Les écritures, éligibilité, comptes, TVA, références, dates, montants, signes et capacités restent contrôlés. Les données descriptives de la cible ne sont jamais restaurées depuis la source.
- L’unique nettoyage de lien CLO autorisé est le cas métier Atlas 1665867 / projet 19DDU0C041 : retrait de la part nulle CLO012606001216, conservation de l’original en archive et reconstruction sur GNF0126041594 si les contrôles du service l’acceptent. Les autres liens CLO ne sont pas nettoyés automatiquement.
- Les 28 validations devenues Comptabilisé sont archivées sans confirmation supplémentaire. Les écarts hors tolérance deviennent des `CARRY_PENDING` visibles dans la file de réexamen ; leur résolution passe par une nouvelle sélection courante, sans relecture de PK source.

Le mode simulation ne lance pas de services d’écriture suivis d’un rollback. Il produit un plan par lectures et calculs purs. Ses capacités pour les liens Comptabilisé, notamment incomplets/ODS/ODG, restent soumises au contrôle final des services pendant `--apply` : un refus annule tout le lot, il n’est pas transformé en succès partiel.

## Provenance et consultation

`ValidationMigrationRun` conserve le manifeste, l’empreinte source, la campagne cible et une campagne d’origine non publiée. Cette origine n’est ni la campagne courante ni le `previous` de la cible. `ValidationMigrationRecord` conserve pour chaque clé métier la source, la décision, les corrections/liens, les événements originaux et leurs preuves. Les identifiants source restent explicitement historiques.

Les dates et auteurs d’origine sont conservés dans les décisions et objets repris ; les nouveaux événements de services ont leur date réelle. Les audits techniques de reprise ont un acteur nul et une référence au lot. Les archives sont en lecture seule par l’ORM et consultables à l’URL `historiques/reprise/<id>/`, sous contrôle du portefeuille cible. La file de réexamen fournit ce lien pour les cas non réactivés. Les rejets, brouillons modifiés, annulations et validations obsolètes restent archivés, sans action courante recréée.

Les validations passant par une sélection qui n’est plus candidate du moteur utilisent `confirm_inventory_link` sur les écritures actuelles : aucun candidat moteur fictif n’est créé. Il peut donc y avoir davantage de liens d’inventaire en cible que de liens d’inventaire historiques, avec les mêmes montants affectés.

## Contrôles et tests

```powershell
# Configuration PostgreSQL de test isolée, avec droit de créer une base de test.
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py test reconciliation.test_validation_migration --noinput
```

La suite couvre les équivalences limitées, signes et parts, protection des décisions/réservations, correspondances, dry-run, manifestes périmés, application et rejeu, rollback, concurrence et consultation protégée. La recette complète utilise les dumps du 17 décembre sur des copies locales distinctes.

Les limites d’export JDD restent celles de l’application : plafond de lignes/durée et précision numérique Excel. La reprise n’arrondit jamais les données descriptives pour contourner ces limites. Le [rapport de recette](recette-migrate-validations-2026-12-17.md) distingue reconstruction métier, génération XLSX effective et anomalies résiduelles.
