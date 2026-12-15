# Lot 3B — Conservation et précontrôle du nettoyage

1. **Dépendances levées :** pages de campagne historique certifiée, inventaire paginé et filtré, autorisation de l’export des décisions photographiées. Les détails de lignes, détails globaux SAGE/Atlas, sources comptables héritées, allocations, ODS et export administratif intégral imposent encore la conservation. Aucune FK détachée.
2. **Retraits physiques : 0 Atlas, 0 SAGE, 0 autre objet.** Aucune famille n’est ouverte à l’écriture. Le refus fermé prévu par le prompt est retenu ; aucun moteur de suppression n’est livré derrière l’interrupteur.
3. **Historique et continuité :** quatre parcours communs passent sur référence et candidat, dont absence/retour/changement, ODG et rollback collectif. Les pages historiques et l’export sont comparés aux faits d’origine, avec barrière SQL sur les anciens inventaires côté candidat. Correction à zéro, commentaire, auteur renommé et révocation du portefeuille sont vérifiés. Cela démontre les lectures concernées et la continuité sur sources conservées, **pas une continuité après réduction**.
4. **Gain admissible : 0 octet ; espace rendu réutilisable : 0 ; rendu au système : 0.** Les tailles historiques restent diagnostiques, sans gain attribué aux lignes bloquées. Aucun benchmark supplémentaire ni garantie des 5 Go ; le pic réel de coexistence demeure inconnu.
5. **3B.1 est livrable seul sur ce périmètre.** Le diagnostic et les refus 3B.2 sont testables en environnement isolé. Le mode d’écriture n’est pas prêt : contrats de restitution, références physiques, exclusion des consommateurs, vérification post-publication et attestation opérationnelle de restauration restent à résoudre. Une option de configuration ne lève aucun de ces blocages.

## Référence et séparation

Branche `dev-feature-export`, HEAD initial `cb787fa9ccc2944751201597ff5133ba84455d64`, arbre initial propre. Les travaux antérieurs sont dans cette référence. Rapports 1 ter, 2, 3A et 3A bis consultés ; règles métier, seuils, signatures, ordre des reprises, JSONL et lecteurs v1/v2 conservés.

Le volet 3B.1 regroupe `history_models.py`, `history_sources.py`, le nouveau `historical_observations.py`, `campaign_views.py`, le template de campagne et **0035_historical_observation_manifest**. Le volet 3B.2 ajoute séparément `retention_plan.py`, `retention_service.py`, `reduce_campaign_inventory.py`, adapte le simulateur et ajoute les deux paramètres de configuration. Outils de recette : `tools/lot3b_run.py`, `lot3b_cases.py`, `lot3b_report.py`.

## Matrice des dépendances conservées

Les FK SQL observées sont différables, initialement différées, sans `ON DELETE CASCADE`. Les comportements Django ci-dessous s’y ajoutent ; une cascade ORM et une cascade SQL ne sont pas interchangeables. Le plan restitue les définitions effectivement présentes dans `pg_constraint`.

| Table / relation | Propriétaire, lecteurs et références indirectes | Protection ; décision |
|---|---|---|
| Campaign / previous | Publication, politiques, origines, chronologie et continuité ; identifiants dans les contextes | Campaign conservée avec sa chaîne ; une FK vers Campaign ne nécessite pas à elle seule chaque ligne d’inventaire |
| CampaignInventory | Faits Atlas de N ; détail par ancien PK, tableaux de campagne, détail global et export administratif JSON | FK vers Campaign ; seules anciennes lignes théoriquement concernées. Détails et export intégral non arbitrés : **bloquées** |
| CampaignSageEntry | Faits SAGE de N ; détails globaux, allocations, ODS et export administratif | FK vers Campaign ; détail global interroge encore plusieurs campagnes : **bloquées** |
| AtlasAdjustment.inventory | Correction active ou annulée, justification, auteur, version ; business_key et avant/après dans les traces | Django PROTECT + FK SQL ; conserver correction et source |
| CampaignAction.inventory | Journal humain/automatique, annulations, refus, idempotence ; contexte et références de preuves | PROTECT + FK SQL ; conserver événements individuellement et source |
| ManualReconciliation.inventory ; LineReview.inventory_link | Liens, révisions et reprise ; clés métier/identités historiques dans les décisions | PROTECT + FK SQL ; aucun détachement |
| ManualAllocation.entry / link | Parts signées et disponibilité courante, reprise ODG ; anciens IDs SAGE projetés | PROTECT + FK SQL ; conserver source et allocations, même inactives |
| HistorySource.inventory / campaign | Continuité, dernière source présente, absence et retour ; JSON v1/v2, PK Atlas/SAGE, clés de preuves | PROTECT + FK SQL ; un manifeste ne remplace jamais cette contrainte |
| HistoryCoverage.campaign | Marqueur de préparation ; nouveau petit manifeste des observations | PROTECT ; pas une preuve suffisante à lui seul |
| HistoryEvidence | Contenus partagés Atlas/SAGE, groupes, témoins ; clés référencées par JSON | Intégrité par empreinte et API immuable ; conservation sans collecte des preuves inutilisées |
| SalaryContribution.entry | Contributions ODS et reprise, source SAGE | PROTECT + FK SQL ; conserver |
| SalaryAssessment.entry | Évaluation ODS, lecteurs salaires | CASCADE Django + FK SQL ; suppression collatérale non autorisée, conserver |
| CampaignReview / CampaignGroup | Source, décision, preuves moteur et comparaisons photographiées | PROTECT vers Campaign/groupe ; export XLSX des décisions déjà autonome en contenu, habilitation maintenant prioritaire sur les snapshots |
| ReviewEvent, SalaryEvent, GeneratedSalaryLine, contributions et contrôles | Chronologies, décisions, traces ODS, cadrage et références JSON | Hors liste positive ; aucune suppression ni modification des protections |
| MatchingJob, maintenance, imports et fichiers | Publication/reprise, consommateurs en attente, échec ou abandon | Aucun nettoyage ; RETRYABLE et FAILED ne deviennent pas sûrs par expiration du heartbeat |

Les lecteurs `inventory_detail`, détails globaux et export administratif conservent leurs contrats et leurs sources exactes. La liste de campagnes utilise encore son parcours historique d’autorisation ; cette dépendance n’est pas présentée comme levée. L’export XLSX de campagne ne reconstitue pas un ancien JDD : il exporte ses décisions validées et actuelles photographiées. Cela corrige l’amalgame du diagnostic antérieur entre export de décisions et restitution d’inventaire.

## Certification des observations

La capture complète existante calcule une empreinte ordonnée des observations brutes déjà projetées. Elle ne crée aucune copie supplémentaire d’inventaire. Le manifeste est scellé uniquement si l’inventaire d’origine est complet et si toutes ses lignes ont été projetées. Une capture partielle ne peut pas fabriquer cette certification.

À la lecture, vérification du manifeste, des versions v1/v2, des empreintes, de la correspondance des identités, des contenus partagés, des témoins requis et des écritures des allocations. La certification ne lit aucun ancien inventaire. Elle porte sur les faits sources, pas sur une autorisation de suppression des relations métier. Les événements gardent leur propre validation existante.

Pour une ancienne campagne certifiée, compteurs, filtre de changement, recherche, ordre et pagination utilisent les projections puis les adaptateurs existants. L’export et les détails de revue utilisent leurs snapshots. Les droits actuels sur les projets restent contrôlés côté serveur. Un budget de vérification de deux secondes, contrôlé entre les observations, déclenche le repli exact ; il ne constitue pas un timeout SQL HTTP autonome.

Une campagne héritée sans manifeste, une preuve invalide ou une couverture incomplète conserve les lecteurs originaux et affiche que la source complète est conservée. Aucun ancien lien n’est redirigé vers les chiffres courants. Aucun backfill implicite ni nouvelle commande de préparation massive n’est introduit.

## Plan et refus fermé

Le simulateur et le précontrôle partagent `read_report` : transaction PostgreSQL indépendante `REPEATABLE READ, READ ONLY`, délais SQL/lock locaux, budget global et absence de verdict positif si interruption. Le plan distingue retenu/bloqué/indéterminé, avec candidats à zéro, sans double comptage. Le diagnostic historique conserve ses tailles physiques dédupliquées ; elles ne sont pas assimilées à un espace libérable.

La cible inclut un identifiant d’environnement explicite et une empreinte de la base/instance. La révision globale parcourt par lots les données du domaine, sans restituer leur contenu ni les mots de passe. Elle inclut campagnes, décisions, preuves, droits, maintenance et travaux. Le plan inclut révision du code, campagne sélectionnée, courante/staging, FK réelles et **périmètre exact vide**. Une nouvelle session seule ne change pas l’empreinte ; un changement de données, de cible ou de code l’invalide. Cette lecture n’est pas un verrou d’exécution : aucun moteur d’écriture n’existe.

La liste positive d’écriture est vide dans le code. `--apply` est refusé avec la configuration par défaut, puis sans prérequis, avec plan périmé, opérateur non habilité ou attestation invalide. Même une attestation structurée correctement reste insuffisante : son émetteur et la restauration opérationnelle ne sont pas authentifiés. Une simple déclaration `backup_ok` ne vaut rien. `--resume` est refusé, puisqu’aucun lot durable de suppression n’a été créé.

## Procédure d’exploitation — aucune exécution applicative réalisée

Commandes ci-dessous depuis `app-suivi-reconciliation`, **sur une connexion PostgreSQL préalablement identifiée**. `42`, `7`, `RECETTE_ISOLEE_FICTIVE`, le chemin et l’empreinte sont fictifs.

**Simulation et préparation.** Sauvegarder la configuration et identifier explicitement la cible sans secret. Appliquer 0035 avec le code compatible selon la procédure normale de déploiement ; aucune migration n’a été exécutée sur une base applicative ici.

```powershell
$env:CAMPAIGN_RETENTION_ENVIRONMENT_ID = 'RECETTE_ISOLEE_FICTIVE'
$env:CAMPAIGN_RETENTION_REDUCTION_ENABLED = '0'
python manage.py simulate_campaign_retention --campaign 42 --format json --timeout-ms 10000 --max-seconds 60
python manage.py reduce_campaign_inventory --campaign 42 --timeout-ms 10000 --max-seconds 60
```

Le premier JSON contient `plan`, le second est directement le plan. Conserver l’empreinte et les causes de blocage. Sans environnement configuré, le diagnostic reste possible mais le prérequis d’exécution est explicitement absent. Une ancienne base ne devient pas certifiée par migration ; conserver ses sources et analyser les lacunes. Une base neuve produit les manifestes pendant les captures complètes normales, sans import exceptionnel demandé par ce lot.

**Migration.** 0035 ajoute seulement un JSON à HistoryCoverage, valeur initiale `{}`, après 0034. Aucun transfert de faits ni relâchement de FK. Prévoir le verrou DDL de l’ajout de colonne et vérifier sa durée sur une copie représentative ; aucune durée n’est garantie. Déployer la migration avant les lecteurs qui accèdent au champ. Un retour à l’ancien code peut garder cette colonne additive. Ne pas réécrire 0034 ni supprimer les preuves v1/v2.

**Contrôle de restauration.** Sauvegarder avant toute future réduction, restaurer sur une autre cible, comparer les objets par identité/contenu, liens, contraintes, événements et cadrage. L’outil vérifie uniquement la forme et la liaison d’un reçu local version 1 : `source_target_sha256`, `source_revision_sha256`, `source_plan_sha256`, `dump_sha256`, `restored_target_sha256`, `restore_verification_sha256`. La cible restaurée doit différer de la source. Cela ne prouve ni l’authenticité du reçu ni la restauration opérationnelle : **écriture toujours bloquée**.

**Activation manuelle.** Cette commande documente le précontrôle à éprouver uniquement en environnement isolé ; elle doit échouer sans mutation dans cette version :

```powershell
$env:CAMPAIGN_RETENTION_REDUCTION_ENABLED = '1'
python manage.py reduce_campaign_inventory --campaign 42 --apply --expected-plan aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --backup-manifest C:\recette-fictive\restauration.json --operator-id 7
$env:CAMPAIGN_RETENTION_REDUCTION_ENABLED = '0'
```

Aucune valeur ne déverrouille le moteur absent. Une future ouverture exige une liste positive démontrée, l’arbitrage des anciens parcours, des références historiques durables avec contraintes, la suspension vérifiée des consommateurs et un protocole de restauration fiable. Le bandeau maintenance ne suspend pas les workers, exports ni requêtes déjà démarrées. Aucun mécanisme de purge à la publication.

**Interruption et reprise.** Une interruption du diagnostic ne laisse aucun lot ni suppression partielle ; relancer une nouvelle simulation. `python manage.py reduce_campaign_inventory --campaign 42 --resume` refuse explicitement. Les interruptions entre lots, points de reprise durables et réentrance d’un moteur destructif ne sont ni implémentés ni déclarés testés.

**Vérification finale et retour arrière.** Contrôler inventaires inchangés, campagne courante/previous, événements par identité, décisions, preuves, droits et cadrage. Distinguer rollback du code, rollback transactionnel et restauration de données : aucune donnée retirée ici à restaurer. Pour une future restauration réelle, inventorier et protéger les interventions postérieures à la sauvegarde, restaurer à part puis réconcilier ; jamais écraser aveuglément une base vivante avec une ancienne image.

**Onyxia / Clever Cloud.** Prérequis uniquement : cible PostgreSQL identifiée, sauvegardes et restauration exercées, capacité de suspendre et constater l’arrêt de tous les consommateurs, rôle SQL approprié, espace dump/restauration/WAL et pic de coexistence vérifiés. Aucun accès à ces services, Cellar, PVC ou worker permanent pendant ce lot.

## Recette exécutée et limites

Deux conteneurs PostgreSQL **18** indépendants, ports locaux A `55442`, B `55443`, sans volume persistant. Label, identité, port et noms des bases sont vérifiés avant tests ; fichiers et processus enfants isolés. Référence archivée du HEAD initial sous `.work_app/lot3b/A`.

Sept tests distincts, sans suite générale :

- Quatre communs A/B : `AutonomousHistoryTests.test_absence_return_same_then_real_change_without_old_sources`, `ODGHistory.test_manual_replacement_protected_before_cascade`, `CollectiveTests.test_savepoint_rolls_back_first_decision_if_second_fails`, `HistoricalReaders.test_campaign_review_export_and_exact_source`.
- Deux garde-fous B : `GuardSafety.test_readonly_plans_and_refusals`, `test_revision_consumer_and_interruption`. Ils couvrent stabilité du plan, absence d’effets, refus répété même avec reçu structuré, interdiction PostgreSQL d’une écriture accidentelle, consommateur RETRYABLE, distinction ABANDONED, manifeste absent malgré couverture, preuve partagée corrompue et repli HTTP sur la source exacte, révision périmée, campagne courante, inventaire incomplet et interruption du diagnostic.
- Une restauration B : `Restoration.test_native_backup_restore_in_another_database`. `pg_dump -Fc` puis `pg_restore --single-transaction --exit-on-error` sur une autre base du conteneur vérifié ; égalité des contenus de **52 tables** et des contraintes. Les données étaient conservées, pas supprimées puis récupérées : ce test ne valide pas un moteur de réduction.

Résultats finaux : **4/4 A**, **4/4 B**, **2/2 garde-fous B**, **1 restauration réussie B**. La première exécution globale B avait un échec de fixture de droits : `create_superuser` conservait `is_staff` après retrait de `is_superuser`. Fixture corrigée pour retirer les deux statuts ; résultats bruts initiaux conservés, attentes métier inchangées. Le scénario de restauration de cette première exécution avait réussi individuellement.

Captures : `.work_app/lot3b/final-reference-A`, `final-verified-B`, `verified-guards-B`, `final-B/restoration.json`, `comparison.json`. L’égalité inclut sources, décisions, signatures, dates complètes, montants, parts et cadrage. Comparaison des événements par PK et tous leurs champs : seuls **sept jetons techniques request_id** créés indépendamment diffèrent ; valeurs brutes conservées dans `comparison.json`. Les contextes, auteurs, commentaires, avant/après, request_hash et dates ne sont pas normalisés. Le seul nouveau champ technique exclu de la comparaison des schémas est `observation_manifest`.

Le contrôle complémentaire de preuve corrompue et de repli exact est passé : **2/2** dans `.work_app/lot3b/final-guards-B`.

Reproduction depuis la racine, dans un nouveau dossier de recette ou après retrait vérifié des seuls conteneurs jetables précédents :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot3b_run prepare
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot3b_run start --variant A
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot3b_run start --variant B
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot3b_run test --variant A --suite common --name final-reference
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot3b_run test --variant B --suite common --name final-verified
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot3b_run test --variant B --suite guards --name verified-guards
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot3b_run test --variant B --suite restore --name restore-check
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot3b_run stop --variant A
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot3b_run stop --variant B
```

`lot3b_report` compare les captures finales de cette intervention et garde l’attestation de restauration initiale ; adapter explicitement le chemin de cette dernière pour une nouvelle recette. Les dossiers existants ne sont pas écrasés par le runner. Aucun benchmark ni import complet. Contrôle de dérive des migrations sur SQLite en mémoire : aucune modification détectée. Aucune base applicative modifiée, aucun push, déploiement ou lot 4.
