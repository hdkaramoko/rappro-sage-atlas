# Lot 1 — Performance des imports, 13 décembre 2026

## Verdict

| Changement | Parcours | Mesure avant | Mesure après | Écart métier | Décision et justification |
|---|---|---:|---:|---|---|
| Projection de l'inventaire précédent | `insert_inventory`, PostgreSQL et SQLite | 14 colonnes | 4 colonnes : id, business_key, data, present | Empreintes identiques sur les essais ciblés ; limites des suites ci-dessous | Conservée : allocations réduites de 8 à 61 %, sans lecture différée par ligne. |
| Instrumentation agrégée | Imports décorés, phases imbriquées | SQL/RSS systématiques | Diagnostic explicite ; durées propres et inclusives | Tests de contexte, exception et imbrication réussis | Conservée ; gain de temps global non démontré. |
| Avertissements PostgreSQL ANALYZE | Mécanisme existant | Succès INFO malgré table ignorée | WARNING `warning_unverified` | Défaut reproduit avant, test réussi après | Conservé : journal exact, sans maintenance additionnelle. |

Validation locale de ces changements uniquement. Les suites larges ne sont pas entièrement vertes et trois captures PostgreSQL restent différentes ; aucune conclusion générale d'absence de régression.

## Référence et périmètre

Branche `dev-feature-export`, référence `1339ddd41dc0ff51b4db3a946629c83b1f91a00d`, sans changement de branche. Aucun fichier suivi modifié au départ. Les fichiers d'audit préexistants, notamment `docs/conservation_performance_imports_mesures.json`, `tools/audit_campaign_imports.py`, `tools/campaign_imports_readonly.sql`, `tools/summarize_campaign_audit.py` et le rapport d'audit ignoré par Git, sont préservés.

Lectures des appelants et des champs : les objets précédents dans `insert_inventory` ne consomment que business_key, data et present ; Django ajoute id. Aucune autre projection ni aucun cache ajouté. Filtres, comparaisons, clés, sources, lots de 500, absences, transactions et ordre de publication restent identiques. Les phases existantes de préparation, contrôles globaux, ODG, validations, cadrage et publication restent instrumentées ; ajout des sous-phases lecture/comparaison/insertion et de l'agrégat absences.

Trois fichiers applicatifs modifiés : `imports_app/metrics.py`, `reconciliation/campaigns.py`, `reconciliation/import_statistics.py` sous `app-suivi-reconciliation/`. Ajouts : deux fichiers de tests `test_metrics_lot1.py` et `test_import_lot1.py`, les quatre outils Python `lot1_import_runner`, `lot1_import_benchmark`, `lot1_import_report`, `lot1_test_runner`, le SQL de contrôle et les deux présents livrables Markdown/JSON. Aucun schéma, migration, index, réglage d'infrastructure, UI, export, JSONL, règle métier, seuil ou verrou modifié. Aucun worker, déploiement, push ou import réel lancé.

## Mesures bornées

PostgreSQL 18 jetable Docker : 2 CPU, 2 Go RAM, stockage tmpfs 1 Go, port local 55441. SQLite en mémoire pour le benchmark. DEBUG désactivé ; stockage fichiers temporaire, aucune écriture sur base applicative/PVC/Cellar. Conteneur vérifié par nom et label, puis supprimé. Tests Django dans des bases fraîches indépendantes ; benchmark dans une base privée distincte.

Un seul budget de 900 s, échéance effective commune aux processus avant/après/confirmation. Temps mural final 674,456 s, essais actifs 331,965 s (130,740 + 127,532 + 73,693). Timeouts SQL 10 s, verrou 2 s, transaction 30 s. Budget conservé, jamais remis à zéro.

Phase ciblée réelle `insert_inventory` uniquement : 1 000 puis 10 000 clés Atlas distinctes, groupes entiers, 100 projets ; aucune écriture SAGE nécessaire à cette fonction. Premier chargement, précédent inchangé, 5 % et 50 % changés, trois répétitions. Variante historique avec différences synthétiques volumineuses (deux chaînes de 2 048 caractères), sans prétendre reproduire les 18 colonnes d'un JDD réel. 168 essais avant/après et 24 essais de confirmation ; toutes les empreintes des lignes métier comparées sont identiques.

Médianes à 10 000 lignes, secondes (dispersion min/max et résultats à 1 000 dans le JSON associé) :

| Parcours | PostgreSQL avant → après | SQLite avant → après |
|---|---:|---:|
| Initial | 1,187 → 1,209 | 0,945 → 0,678 |
| Inchangé, courant | 1,684 → 1,546 | 1,023 → 0,967 |
| 5 %, courant | 1,518 → 1,792 | 0,985 → 1,136 |
| 50 %, courant | 1,654 → 1,438 | 1,045 → 1,009 |
| Inchangé, historique | 1,891 → 1,508 | 1,068 → 1,042 |
| 5 %, historique | 1,928 → 1,669 | 1,121 → 1,317 |
| 50 %, historique | 1,916 → 1,435 | 1,112 → 0,989 |

Les ralentissements à 5 % ont motivé une confirmation appariée AB/BA/AB, dans le même budget, fonction originale extraite du commit fixe et candidate dans des espaces isolés. PostgreSQL courant : 1,572 [1,507–1,575] → 1,513 [1,488–1,535] ; historique : 1,920 [1,873–2,073] → 1,552 [1,474–1,623]. SQLite courant : 1,017 [0,970–1,081] → 0,943 [0,942–1,080] ; historique : 1,172 [1,047–1,176] → 1,149 [1,102–1,185]. La dégradation initiale n'est pas reproduite. Le gain de mémoire motive la conservation ; les temps sont variables. Le premier chargement ne lit aucun précédent : sa variation ne prouve aucun effet de la projection. Aucun gain sur import complet démontré.

Allocations Python maximales tracemalloc, appel séparé à 1 000 lignes inchangées : PostgreSQL courant 2 615 330 → 2 383 793 octets, historique 6 137 396 → 2 383 691 ; SQLite courant 3 662 596 → 3 351 524, historique 6 459 521 → 3 148 012. Mesure unique par variante, distincte du chronométrage. RSS dans le JSON : maximum du processus entier, pas mémoire attribuable à une phase ni preuve de gain causal.

Requêtes totales inchangées : PostgreSQL 1 000 initial/précédent 6/8, 10 000 60/80 ; SQLite 8/10 et 80/100. L'écart entre moteurs vient du fractionnement des paramètres SQL. Une seule lecture du précédent à 2 puis 20 lignes dans le test dédié, aucun N+1. Le volume réseau exact n'a pas été mesuré. Débit d'un cas = nombre de lignes / durée ; par exemple PostgreSQL courant inchangé à 10 000 : environ 5 938 → 6 468 lignes/s.

## Preuves fonctionnelles et limites

Caractérisation ajoutée avant les modifications : NEW/UNCHANGED/CHANGED, None distinct de zéro, disparition puis retour en N+2, sources et clés historiques préservées, même Id sur projets/exercices différents, doublon annulant la transaction, lecture constante. Les fixtures existantes couvrent matching manuel/auto, ODG, collectifs, 60/40 et 30/70, correction zéro, révision, brouillon/refus/revalidation, contributions ODS, suppressions, historique/cadrage, lectures HTTP et permissions. PostgreSQL inclut `ResumableImportTests` : interruption, reprise, abandon et publication ; concurrence intercampagne existante également exécutée. Les tests de workers `PostgreSQLRunnerTests` ne sont pas exécutés.

| Suite | Référence | Après |
|---|---|---|
| SQLite | 177 : 167 réussis, 2 erreurs, 8 ignorés | 181 : 171 réussis, 2 erreurs, 8 ignorés |
| PostgreSQL | 189 : 186 réussis, 1 échec, 2 erreurs | 193 : 191 réussis, 2 erreurs |
| Confirmation PostgreSQL originale/candidate | 8 réussis | 8 réussis, captures identiques |
| Vérification finale ciblée | — | PostgreSQL 15 réussis ; SQLite 12 réussis, 3 ignorés |

Échec PostgreSQL de référence : le nouveau test prouve qu'ANALYZE peut émettre un WARNING sans exception et journaliser à tort un succès. Corrigé. Les deux erreurs préexistantes, identiques avant/après sur les deux moteurs, sont `OdgTests.test_manual_replacement_is_explicit_and_no_double_assignment` et `OdgTests.test_real_import_then_manual_link_carried_before_next_odg_activation` : ValidationError de capacité dans `_assert_capacity`. Aucun attendu ni règle métier corrigé.

Captures objet par objet avant rollback, montants exacts, champs métier/signatures conservés : SQLite 169/169 identiques ; PostgreSQL 186/189 identiques. Trois différences larges subsistent dans `CollectiveTests.test_stable_diagnoses_share_reads_and_do_not_leak_into_later_decisions`, `CollectiveTests.test_unknown_control_invalidates_all_carried_auto`, `PartialAllocationTests.test_shared_parts_carry_to_unchanged_campaign` (ordre d'allocations/événements, signatures, updated_at). Elles ne sont ni effacées ni déclarées résolues ; chemins de champs dans le JSON. Les huit cas initialement divergents ont ensuite été rejoués originale/candidate sur bases indépendantes, dans le même ordre : 8/8 captures identiques, y compris ces trois cas. Cela valide le chemin ciblé et suggère un effet de l'environnement global des suites ; la cause des écarts larges reste à établir. La preuve n'est pas universelle.

Normalisations documentées dans `lot1_test_runner.py` et `lot1_import_report.py` : UUID techniques rapprochés de façon cohérente, empreintes de fichier de transport et durées d'exécution ; tri des jobs/prévisualisations par création, id de projection reconstruisible ReviewControlContext ignoré. Jeton signé : contrôle préalable du request_hash original, conservation intégrale des claims métier ; seule enveloppe timestamp/HMAC normalisée puis hash recalculé. Identifiant technique collective_request rapproché en préservant les groupes et l'ordre des événements. Aucune normalisation des signatures métier/source, montants, dates fonctionnelles ou ordre des événements. Captures via managers applicatifs, donc portée limitée à ces objets visibles et fixtures.

Le premier protocole à horloge complètement figée créait artificiellement une égalité d'ordre SalaryPreview. Harnais corrigé avant les références définitives : progression déterministe d'une microseconde par appel. Aucun attendu applicatif modifié pour obtenir un succès.

## Statistiques PostgreSQL et télémétrie

ANALYZE conserve son seuil de 10 000 et ses appels existants dans la session d'écriture après insertion, avant les contrôles concernés. Savepoint existant conservé, exception 42501 interceptée après sa sortie ; erreurs inattendues propagées. Tests réels : statistiques visibles sur 20 lignes non commitées avec seuil déclaré atteint, permission refusée par erreur et avertissement, transaction utilisable ensuite, table absente propagée. SQLite et petits lots : aucune requête. Pas de nouveau commit ni d'ANALYZE systématique. Le gain d'audit 1 130 ms → 4,6 ms concerne le mécanisme préexistant, pas ce lot.

Les imports décorés utilisent désormais les compteurs simples et une horloge monotone. `MATCHING_IMPORT_DIAGNOSTICS=1` active explicitement SQL/RSS ; le réglage Django du même nom prend priorité. Les appels explicites `import_metrics(...)` conservent leur diagnostic par défaut. Sans diagnostic, `queries/sql_seconds` restent des zéros compatibles mais non mesurés : lire `diagnostic:false`, RSS null. Les durées inclusives restent compatibles ; utiliser `self_seconds/self_queries/self_sql_seconds` pour éviter le double comptage. Pas de texte SQL conservé. Le temps SQL mesure execute, pas tout le fetch ni le CPU serveur. Compteurs de lignes/lots écrits : activité de tentative, pas preuve de commit final.

Pour Onyxia/Clever, `tools/lot1_imports_readonly.sql` et l'ancien `tools/campaign_imports_readonly.sql` fournissent les contrôles bornés en lecture seule. Ils n'ont pas été exécutés sur ces services. Restent à confirmer : version/driver et notices, rôle propriétaire ou droits de maintenance, fraîcheur des statistiques, plan estimé de couverture, stockage réel et comportement sous charge. Aucun changement de service réalisé.

Observer uniquement le prochain import déjà planifié : collecter journaux agrégés, nombre de lignes/lots, durées propres et résultat final de publication ; distinguer reprise et tentative. Si un diagnostic ponctuel est décidé par l'exploitant, activer explicitement le réglage pour cette tentative puis le désactiver. Ne pas lancer un import supplémentaire pour mesurer.

## Reproduction et retour arrière

Python utilisé : `app-suivi-reconciliation/.venv/Scripts/python.exe`. Commandes exécutées via ce Python :

```text
tools/lot1_import_runner.py start
tools/lot1_import_runner.py test <labels> --engine sqlite --log reference-sqlite
tools/lot1_import_runner.py test <labels> --engine postgresql --log reference-postgresql
tools/lot1_import_runner.py before
tools/lot1_import_runner.py after
tools/lot1_import_runner.py confirm
tools/lot1_import_runner.py test <labels> --engine sqlite --log after-sqlite
tools/lot1_import_runner.py test <labels> --engine postgresql --log after-postgresql
tools/lot1_import_runner.py test <8 labels> --original --log paired-original-postgresql
tools/lot1_import_runner.py test <8 labels> --log paired-candidate-postgresql
tools/lot1_import_runner.py test reconciliation.test_import_lot1 imports_app.test_metrics_lot1 --engine postgresql --log final-smoke-postgresql
tools/lot1_import_runner.py test reconciliation.test_import_lot1 imports_app.test_metrics_lot1 --engine sqlite --log final-smoke-sqlite
tools/lot1_import_report.py
tools/lot1_import_runner.py stop
```

Labels larges : `reconciliation.test_import_lot1`, `imports_app.test_metrics`, `reconciliation.test_campaigns`, `test_intercampaign`, `test_intercampaign_concurrency`, `test_auto_validation`, `test_odg`, `test_collective_validation`, `test_partial_allocation`, `test_review_operation`, `test_salary_focus`, `test_salary_deletion`, `test_zero_incomplete` (ces derniers préfixés `reconciliation.`). Après : ajout `imports_app.test_metrics_lot1`. PostgreSQL : ajout `imports_app.test_resumable.ResumableImportTests`.

Pour une étude indépendante future, choisir un nouveau `--output` pour toutes les commandes du runner ; ne pas effacer le budget terminé. Le report lit les résultats de cette étude livrée dans `.work_app/lot1-imports`. Journaux, captures synthétiques privées et patch applicatif y restent ; le JSON public ne contient que mesures agrégées, noms de tests et chemins de champs.

Retour arrière ciblé : patch des trois fichiers applicatifs conservé dans `.work_app/lot1-imports/application.patch`. Vérifier `git apply --reverse --check .work_app/lot1-imports/application.patch`, puis appliquer avec `--reverse` uniquement si les fichiers n'ont pas été retravaillés entre-temps. Ce retour arrière n'a pas été exécuté. Les tests/outils/documents du lot peuvent rester pour investigation ; préserver tous les fichiers de l'audit précédent. Aucun reset global.

Contrôle final : diff limité aux trois fichiers applicatifs annoncés, aucune migration. Ruff sur nouveaux fichiers et métriques/statistiques ; campaigns conserve ses 36 diagnostics préexistants, zéro nouveau. Travail arrêté au lot 1.
