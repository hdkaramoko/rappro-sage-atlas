# Lot 3C — Nettoyage effectif, périmètre partiel

| Objets de N | Avant | Après nettoyage commité | Retirés | Conservation |
|---|---:|---:|---:|---|
| CampaignInventory | 4 | 2 | **2** | Validation AUTO et correction à zéro conservées avec leurs lignes |
| CampaignSageEntry | 4 | 1 | **3** | Écriture référencée par la preuve AUTO conservée |
| CampaignAction, N et N+1 | 2 | 2 | 0 | Identités et contenus inchangés |
| ReviewEvent | 1 | 1 | 0 | Événement AUTO conservé |
| HistoryEvidence | 4 | 4 | 0 | Toutes les preuves partagées conservées |
| HistorySource | 4 | 4 | 0 | Toutes les projections et FK conservées |
| Inventaires N+1 | 4 Atlas + 4 SAGE | Identiques | 0 | Campagne opérationnelle intégrale |

1. **Nettoyage réel : oui, partiel.** La vraie commande a commité cinq lots, puis une nouvelle connexion a constaté les retraits dans les deux tables. Les lignes Atlas retirées n’avaient aucune intervention ; les lignes SAGE retirées n’avaient aucune dépendance identifiée. Aucun détachement d’une source d’intervention n’est livré.
2. **Consultation et Excel fidèles sur le périmètre testé.** Correction à zéro, commentaire, auteur, décisions et preuves restent inchangés. Les demandes d’inventaire intégral réduit répondent explicitement 410/409 ; l’Excel et le JSON de la campagne courante restent disponibles. Les lignes retirées n’avaient pas d’action propre : leur retrait ne prouve pas l’autonomie d’une intervention dont la source aurait été supprimée.
3. **N+2 identique à la référence intacte.** Sur deux projets : absence puis retour identique de B, modification de C en N+1 puis nouveau changement en N+2, correction de Z, validation AUTO de A, signatures, événements, montants et cadrage. Les observations normales de N+1 restent conservées, conformément au contrat opérationnel.
4. **Interruption, reprise et restauration démontrées.** Arrêt après un lot commité, refus HTTP pendant l’interruption, reprise dans un second processus, relance terminée sans retrait supplémentaire. Sauvegarde externe restaurée avant puis après nettoyage dans deux autres bases, sans écrasement du candidat : contenus des 55 tables et contraintes identiques à l’état sauvegardé.
5. **Recette isolée possible avec limites explicites.** Le moteur reste désactivé par défaut. Le vérificateur livré est volontairement limité aux conteneurs synthétiques. Pour une autre préproduction isolée, installer un vérificateur équivalent approuvé, la clé externe protégée et tous les consommateurs compatibles. Aucune activation applicative autorisée ou effectuée ici. La réduction des lignes liées aux interventions reste bloquée.

## Référence et recette

Branche conservée : `dev-feature-export`, HEAD initial `cb787fa9ccc2944751201597ff5133ba84455d64`. Le lot 3B était **local, non commité** : A comprend ce HEAD et ses 17 fichiers locaux capturés avant les modifications 3C. Référence et empreintes sous `.work_app/lot3c/reference.json`. Pour reproduire cette référence sans prendre accidentellement le code 3C comme témoin, `tools/fixtures/lot3c_reference_3b.zip` conserve uniquement cette surcouche source, avec manifeste et vérification SHA-256 ; aucune donnée, clé ou `.venv` n’y figure. Aucun commit Git, changement de branche ou push réalisé.

Deux scénarios regroupés, sans suite générale :

- `ReductionJourney.test_committed_reduction_history_n2_restore` : **1/1 sur A et 1/1 sur B** ; imports réels, commande réelle, sauvegarde/restauration natives, cinq commits, requêtes HTTP neuves et comparaison N+2.
- `ReductionSafety.test_refusals_and_exclusion` : **1/1 sur B** ; configuration désactivée, mauvais opérateur, plan incorrect ou périmé après apparition d’un job reprenable, reçu absent/altéré, mauvaise liaison de cible, campagne courante, inventaire incomplet, preuve corrompue malgré couverture déclarée complète, exclusion concurrente consultative et refus d’une écriture SQL directe.

Les mêmes deux scénarios ont été rejoués uniquement après corrections ou compléments concernés. Les premières erreurs étaient dans la fixture : des lignes Envoyé SAGE avaient été privées de proposition, puis un import Python manquait au test de corruption. Les fixtures respectent maintenant le contrat métier ; aucun attendu existant affaibli. Journaux intermédiaires conservés.

Le complément `pause-native-B` rejoue seulement le parcours concerné : une écriture SQL par une nouvelle connexion est refusée **après le premier commit, verrous de session relâchés**, avant la reprise. Résultat 1/1 ; nouvelle comparaison à A sans écart métier. Vérification des migrations sur SQLite en mémoire : aucune dérive détectée. Ruff sur les nouveaux modules et outils, et `git diff --check` : réussis.

Captures finales : `.work_app/lot3c/reference-two-A`, `candidate-two-B`, `comparison.json`. Toutes les tables `reconciliation` sont comparées par identité et contenu, avec cinq retraits attendus, l’état de conservation ajouté et le journal technique propres au candidat. **Aucun écart métier inattendu.** Les trois `request_id` générés séparément diffèrent ; leurs valeurs brutes sont conservées dans la comparaison et les snapshots. Aucune normalisation des dates, montants ou contextes. Horloge synthétique commune, explicitement fixée pour N+2.

Les reprises ODG, collectives, doublons et ODS ne sont pas déclarées réduites : leurs relations sont conservées. Les contributions/évaluations ODS, allocations même inactives, événements et témoins restent hors suppression. Aucun gain généralisé ni compatibilité avec 5 Go déduits de ce petit échantillon.

## Périmètre et protections

La liste positive contient uniquement CampaignInventory et CampaignSageEntry. Toute FK entrante connue retient sa cible, y compris une relation CASCADE. Pour Atlas, une version métier, une projection ou une LineReview de même clé exclut la ligne. Pour SAGE, les occurrences référencées dans les projections et preuves sont aussi exclues. Une relation SQL inconnue, une cascade non démontrée, un contexte insuffisant ou un garde SQL manquant bloque l’ouverture correspondante. Une campagne héritée incomplète reste intégrale. Le premier mode est limité à 10 000 candidats par table, avec lots de 1 à 500 lignes.

| Relation demandée | Stratégie de cette livraison |
|---|---|
| AtlasAdjustment.inventory ; CampaignAction.inventory | PROTECT inchangé ; source et événement conservés |
| ManualReconciliation.inventory ; LineReview.inventory_link | Relations et liens durables conservés |
| ManualAllocation.entry et link | Toutes les allocations conservées avec leurs cibles |
| HistorySource.inventory | FK et projection conservées ; aucun détachement sur la foi du manifeste |
| SalaryContribution.entry ; SalaryAssessment.entry | Source SAGE retenue ; aucune cascade d’une contribution ou évaluation |
| Références JSON, groupes, politiques et contrôles | Conservés ; références SAGE des preuves examinées ; aucun objet partagé collecté |

Le simulateur reste dans son snapshot indépendant `REPEATABLE READ, READ ONLY`. Plan déterministe : cible/instance, environnement explicite, version du code, révision des données, campagne et liste exacte des PK/projets. La signature de code couvre les applications, migrations, templates et contrat. Les tailles physiques historiques restent des estimations d’allocation ; elles ne constituent pas une mesure du gain des candidats.

La commande acquiert les verrous de session du worker, de conservation et de publication. Les requêtes HTTP et imports directs participent au garde de conservation. **0037 ajoute un garde PostgreSQL par instruction d’écriture** aux tables du domaine et à leurs relations automatiques : une commande de gestion ne peut pas écrire entre deux lots ou pendant une interruption. Le corps et l’activation des gardes sont vérifiés dans le catalogue. Le verrou de conservation est distinct de celui de publication, afin de préserver les lectures ordinaires pendant une publication normale. La sonde de vivacité demeure autonome.

Chaque lot relit les préconditions sous verrous de tables, vérifie la session, la révision attendue, les candidats, le code et la cible. Suppression SQL ciblée, sans Collector ORM, sans cascade autorisée et sans désactivation de FK ; effectif réel contrôlé et contraintes vérifiées avant commit. Une empreinte individuelle de toutes les données protégées, incluant le cadrage et les inventaires courants, interdit les effets collatéraux. Les mutations attendues du nettoyage produisent la révision du prochain lot dans le même commit que son journal.

## États et lecteurs

`Campaign.inventory_state` distingue FULL, REDUCING et REDUCED, indépendamment de la complétude de l’extraction d’origine. Un candidat vide reste FULL. Le marqueur REDUCING est durable avant le premier retrait ; un arrêt laisse l’application protégée jusqu’à reprise. Après succès, même une réduction partielle devient REDUCED.

Les décisions, événements et l’Excel gardent leurs données figées et les habilitations actuelles. La liste et l’autorisation des campagnes utilisent aussi les projets conservés dans le journal technique. Une demande de tableau d’inventaire réduit, de détail global intégral ou d’ancienne ligne retirée répond explicitement avec un lien vers l’historique autorisé. Aucun repli temporisé 3B vers l’inventaire supprimé sur ces parcours. Les sources d’interventions retenues restent accessibles. Le recalcul comptable d’une ancienne campagne réduite est refusé ; la synthèse conservée n’est pas recalculée sur un sous-ensemble.

L’export administratif global est refusé lorsqu’il comprendrait un inventaire réduit. L’export explicitement ciblé sur une campagne FULL reste disponible : `/rapprochements/administration/export-json/?campaign=42`. Son enveloppe précise la portée. Une demande visant une campagne réduite répond 409 ; aucun fichier partiel présenté comme intégral.

## Sauvegarde et confiance

`tools.lot3c_backup` s’exécute dans un processus séparé. Il vérifie le conteneur, le port, la base synthétique et le plan, gèle la source, écrit un `pg_dump -Fc` **sur le système de fichiers hôte**, puis restaure avec `pg_restore --single-transaction --exit-on-error` dans une base neuve distincte. Comparaison par contenu des tables et par définition/validation des contraintes. Une seconde restauration après réduction récupère les lignes et actions initiales sans toucher au candidat.

Le reçu version 2 est lié à la cible, campagne, révision, version du code, plan, empreinte du dump, date et résultat de restauration. Il est authentifié par HMAC-SHA256 avec une clé aléatoire détenue **hors du dépôt**, jamais journalisée. La commande exige la clé de confiance configurée, vérifie la signature, les liaisons, le fichier externe et sa somme, et refuse un reçu expiré après 24 heures. Aucun JSON déclaratif ou booléen « sauvegarde OK » n’autorise l’écriture. Les clés des tests sont éphémères ; une exploitation future doit gérer leur protection et leur conservation séparément des reçus.

## Mode opératoire reproductible

Recette **uniquement jetable**, depuis la racine, dans un espace où `.work_app/lot3c` n’existe pas encore ; les captures existantes ne sont jamais écrasées. Prévoir Docker local et l’image `postgres:18` déjà disponible, ainsi que l’environnement Python du projet.

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot3c_run verify-reference
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot3c_run prepare
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot3c_run start --variant A
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot3c_run start --variant B
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot3c_run test --variant A --name reference-two
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot3c_run test --variant B --name candidate-two
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot3c_report
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot3c_run stop --variant A
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot3c_run stop --variant B
```

Les ports A/B sont `127.0.0.1:55442/55443`, bases `test_lot1_import_test` créées par Django dans deux conteneurs dédiés vérifiés. Les restaurations portent un nom aléatoire `lot3c_restore_*`. Fichiers et processus enfants sont isolés ; les accès S3/Cellar sont désactivés dans cette recette.

Pour une **future** recette isolée hors de ces conteneurs, voici les commandes internes, depuis `app-suivi-reconciliation`. Cible, PK, chemin et empreinte ci-dessous sont fictifs ; elles n’ont été exécutées sur aucun environnement applicatif.

1. Déployer les migrations puis les lecteurs/gardes sur tous les consommateurs, conserver l’écriture désactivée. Activer la maintenance via le pilotage existant, suspendre les anciennes versions, workers et traitements externes ; vérifier les sessions avant de préparer le plan. Le bandeau seul ne suffit pas.
2. Identifier explicitement la cible puis simuler et enregistrer le plan en UTF-8 :

```powershell
$env:CAMPAIGN_RETENTION_ENVIRONMENT_ID = 'RECETTE_ISOLEE_FICTIVE'
$env:CAMPAIGN_RETENTION_REDUCTION_ENABLED = '0'
python manage.py simulate_campaign_retention --campaign 42 --format json --max-seconds 60
python manage.py reduce_campaign_inventory --campaign 42
$plan3c = python manage.py reduce_campaign_inventory --campaign 42 | ConvertFrom-Json
[IO.File]::WriteAllText('C:\recette-fictive\plan.json', ($plan3c | ConvertTo-Json -Depth 100), [Text.UTF8Encoding]::new($false))
```

3. Préparer les dossiers externes et faire réaliser par le vérificateur de confiance le dump, sa restauration séparée et le reçu signé. Sur la recette livrée, `python -m tools.lot3c_backup --plan C:\recette-fictive\plan.json --folder C:\recette-fictive\backup --key-file C:\confiance-fictive\verifier.key` est appelé automatiquement avec les cibles synthétiques autorisées ; il refuse une autre cible. Depuis le répertoire applicatif, ajouter la racine au chemin Python (`$env:PYTHONPATH = (Resolve-Path '..').Path`). Aucune valeur de clé réelle à inscrire dans une commande, un fichier du dépôt ou un journal.
4. Configurer le chemin de clé protégée et appliquer le plan attendu ; `--max-batches 1` fournit un point d’arrêt contrôlé :

```powershell
$env:CAMPAIGN_RETENTION_RECEIPT_KEY_FILE = 'C:\confiance-fictive\verifier.key'
$env:CAMPAIGN_RETENTION_REDUCTION_ENABLED = '1'
python manage.py reduce_campaign_inventory --campaign 42 --apply --expected-plan aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --backup-manifest C:\recette-fictive\backup\receipt.json --operator-id 7 --batch-size 100 --max-batches 1
python manage.py reduce_campaign_inventory --campaign 42 --status
python manage.py reduce_campaign_inventory --campaign 42 --apply --resume --expected-plan aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --backup-manifest C:\recette-fictive\backup\receipt.json --operator-id 7 --batch-size 100
```

5. Exiger DONE et les effectifs attendus, vérifier les objets protégés et restaurer à nouveau le dump à part (`python -m tools.lot3c_backup --plan C:\recette-fictive\plan.json --folder C:\recette-fictive\backup --key-file C:\confiance-fictive\verifier.key --restore-again` dans la recette livrée). Une relance terminée n’ajoute aucun retrait. Remettre ensuite le flag à `0`, puis utiliser `python manage.py maintenance_normal --reason 'Recette isolée terminée et vérifiée'` avant de redémarrer les consommateurs suspendus.

Après interruption, garder la maintenance et reprendre avec **le plan et le reçu initiaux**, la même version et le même opérateur habilité. Une mutation extérieure, une perte de session, une nouvelle dépendance ou un reçu expiré provoque un arrêt, sans rebasage aveugle du plan ; une intervention d’exploitation contrôlée est alors nécessaire. Ne pas modifier le journal ou désactiver les gardes pour forcer une reprise.

## Migrations, livraison et limites

- **0036** : champ de conservation, CampaignReduction et ReductionBatch, avec références protégées, portée par projet et unicité du lot. Aucun remplissage massif ni modification des événements.
- **0037** : gardes d’écriture PostgreSQL ; aucun transfert de données, aucune modification des FK existantes. Prévoir les verrous DDL de création des triggers en maintenance. SQLite conserve les structures mais le moteur refuse toute écriture hors PostgreSQL.
- Sources principales : `retention_candidates.py`, `retention_writer.py`, `retention_receipt.py`, `retention_gate.py`, `retention_sql.py`, `reduction_models.py`, plan/commandes, modèles, vues de campagne/inventaire/contrôle/export, garde comptable, imports et configuration. Outils `lot3c_*`, archive source de référence et ce rapport. **0034, 0035, lecteurs v1/v2 et contenus partagés antérieurs conservés.**

Base neuve : migrations normales, puis production habituelle des contextes. Base héritée : mêmes migrations additives, sources incomplètes retenues ; aucune préparation massive implicite. Ne pas activer pendant un déploiement mixant des lecteurs anciens et nouveaux. Les comptes opérateurs du journal technique sont protégés par FK.

Le rollback du writer consiste à le désactiver en conservant les lecteurs 3C, les états et les journaux. **Une image 3B seule ne comprend pas une campagne réduite.** Ne pas retirer les migrations après une réduction sans procédure validée. Restaurer les données sur une cible séparée, comparer puis réconcilier les interventions postérieures à la sauvegarde ; aucune ancienne image ou restauration par écrasement ne les protège automatiquement.

Le test prouve cinq suppressions de lignes, pas un nombre d’octets rendu réutilisable ni un espace restitué au système. Aucun benchmark, VACUUM FULL ou objectif 5 Go validé. Aucun nettoyage de fichiers, jobs, preuves ou staging. Aucun accès opérationnel à DEV/PREPROD/PROD, Onyxia, Clever Cloud, Cellar ou PVC. Pour une future exploitation : connexion PostgreSQL de session directe, schéma public, consommateurs homogènes, gardes vérifiés, maintenance effective, stockage et clés externes protégés, espace dump/restauration/WAL dimensionné et restauration exercée. Pas d’activation automatique ni de lot 4.
