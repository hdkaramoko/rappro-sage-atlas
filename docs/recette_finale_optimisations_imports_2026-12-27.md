# Recette finale des optimisations d'import — 27 décembre 2026

## Verdict : GO pour la DEV Onyxia

**Import SUCCESS, campagne 4 publiée, invariants exécutés conformes.** Aucun
commit, push, déploiement ou accès distant. Cet avis technique vise la DEV avec
le manifeste versionné ; il ne valide pas la configuration effective du cluster,
qui n'a pas été consultée. Le worker déclaré dans `k8s/dev/deployment.yaml`
dispose de 8 Gio ; le pic du processus local a été de 3.64 Gio.
Conserver les protections et l'exécution supervisée prévues, sans modifier
globalement `work_mem`. Aucun nouveau correctif applicatif n'a été nécessaire
pendant cette recette. Les règles métier et la cascade ODG restent inchangées.

## Exécution et périmètre

Job existant `961e5bf1-bf2c-4a11-9780-e879543d51cf`, base locale
`controls_recipe_2412`, PostgreSQL 18.7 ; **work_mem = 4 Mio**. Conteneur limité
à 3 processeurs et 3 Gio, shared_buffers 128 Mio. Reprise avec
`tools/recipe_global_controls_import.py --resume` ; aucune nouvelle restauration,
aucun nouveau job, aucun rechargement du staging. Les **3 111 lots** et l'offset
**2 074 447 334** sont restés identiques. Le fichier est relu pour vérifier son
intégrité et rejouer la finalisation, sans réinsérer ses inventaires.

Sauvegarde du 24/12 au soir déjà restaurée ; fichier local
`campagne_25122026.jsonl`, généré le 26/12 selon son en-tête, 2,07 Go.
Cette différence de date interdit d'assimiler strictement la recette à l'incident
Onyxia du 25/12. Aucun benchmark déjà documenté n'a été recommencé.

## Durées mesurées

**Durée totale du runner : 3465.10 s, soit 57 min 45 s.**
Ces durées concernent cette reprise complète ; elles n'incluent pas les anciens
essais interrompus ni l'ensemble des vérifications après publication.
Les phases sont inclusives : ne pas additionner un parent et ses sous-phases.
`publication` englobe la finalisation et le commit. Les autres compteurs et
sous-phases sont conservés dans le [résultat brut](global_controls_recipe.json).

| Phase | Secondes |
| --- | ---: |
| `verification` | 78.63 |
| `preparation` | 0.01 |
| `inventory_statistics` | 4.92 |
| `projection_writes` | 69.62 |
| `proposal_decision_carry` | 43.87 |
| `odg_plan_validation` | 54.18 |
| `inventory_absences` | 17.34 |
| `control_statistics` | 1.93 |
| `validation_carry` | 287.14 |
| `automatic_collective_validations` | 246.88 |
| `source_controls` | 512.78 |
| `business_carry` | 115.95 |
| `odg_cascade` | 908.57 |
| `global_controls` | 11.35 |
| `global_control_statistics` | 1.69 |
| `control_index` | 3.45 |
| `accounting` | 542.59 |
| `publication` | 3381.25 |

Le passage résiduel après les 29 413 rapprochements ODG a été franchi :
`global_controls` termine en **11.35 s**.
Les gains de sélection démontrés précédemment restent ceux des bancs à données
et état logique identiques : environ 22 fois pour la sélection métier, et
suppression des expirations du curseur résiduel à faible mémoire. Voir le
[diagnostic et les plans](optimisation_finalisation_imports_postgresql.md).

**Aucun facteur global de gain par rapport à Onyxia n'est revendiqué** : matériel,
configuration effective et fichier ne sont pas strictement identiques, et le
témoin distant avait échoué avant publication. Aucun gain global estimé n'est
présenté comme mesuré.

## Volumes et résultats métier

- Atlas : **465 700 présentes**, **633 absentes historisées**
  (inventaire total 466 333).
- Sage : **636 217 écritures** ; contrôles moteur fournis : **392 802**.
- Contrôles globaux après traitement : **406 866** ; revues : **17 359**.
- Reprises intercampagnes : **932 validations manuelles restaurées**, auteurs
  et dates conservés ; **45 réexamens en attente**, avec motifs conservés.
- Revues validées : 932 manuelles et 13 640 automatiques ; 2 787 en brouillon.
- États globaux : 395 322 EQUILIBRE, 7 961 ECART, 3 312 EXCLU,
  271 INDETERMINE. Ces états et les réexamens représentent des résultats métier
  à traiter dans l'application ; leur présence n'est pas assimilée à une
  régression technique. 98 contrôles portent une alerte cohérente avec l'index.

## Invariants et non-régression

**Tous les contrôles exécutés sont conformes**, avec résultats détaillés dans
[les invariants](global_controls_recipe_invariants.json) et
[l'historique métier](global_controls_business_history.json) :

- Campagnes historiques 1 et 3 : volumes et empreintes des inventaires Atlas,
  Sage, contrôles et décisions photographiées strictement identiques.
- Corrections, liens manuels, affectations, contributions et audits historiques
  identiques aux références. **Les références initiales n'ont pas été remplacées**,
  y compris comparaison aux copies de début de reprise.
- **407 343 signatures initiales/courantes vérifiées** ; aucune erreur.
  Projections d'état cohérentes ; totaux des contributions validées et des
  ventilations manuelles conformes. Affectations actives rattachées à la bonne campagne.
- Aucun doublon de clé métier Atlas, record_id Sage, clé de contrôle global ou
  ligne photographiée ; aucun écart d'auteur ni de date sur les reprises vérifiées.
- Réexamens en attente motivés, alertes de contrôles conformes à l'index.
- Atomicité observée depuis une connexion indépendante : campagne 3 seule
  courante pendant la transaction, campagne 4 non publiée ; après succès,
  campagne 4 seule courante et publiée. Voir [les observations](global_controls_atomic_visibility.json).
- Idempotence après succès : nouvel appel avec le même fichier, aucune campagne
  ni contrôle supplémentaire.

Les tests du 26/12 ne sont pas rejoués sans nécessité : suites ciblées 17 SQLite
et 21 PostgreSQL réussies ; 20 tests PostgreSQL de reprise/concurrence réussis
pour le dernier filtre. Les contrôles ci-dessus complètent ces tests sur les
données réelles. [Résultats antérieurs](global_controls_validation.json).

## Anomalies résiduelles et limites

| Sujet | Criticité pour cette recette / suite |
| --- | --- |
| Invariants exécutés, publication, idempotence | Aucun échec ; aucun blocage identifié |
| Suites élargies historiques : 3 échecs + 3 erreurs PostgreSQL, 5 échecs + 15 erreurs SQLite, 25 ignorés SQLite | Préexistants et reproduits sur le témoin ; fixtures JDD, budgets de requêtes et écrans JSON SQLite. Non bloquants pour cette recette locale ; ne pas annoncer une suite intégralement verte |
| 45 réexamens, écarts et états indéterminés | Résultats métier conservés ; décisions humaines restant à traiter, pas d'acceptation automatique forcée |
| Transaction longue, attente possible des purges d'exports | Limite opérationnelle conservée ; les verrous n'ont pas été affaiblis |
| RAM et configuration distante | Pic processus 3.64 Gio ; vérifier la conformité effective au manifeste avant déploiement. Aucun contrôle distant effectué |

**Aucune migration Django nécessaire.** Aucun modèle ni fichier de migration
modifié ; le contrôle antérieur `makemigrations --check --dry-run` ne détectait
aucun changement et le runner n'a appliqué aucune migration nouvelle.

## Fichiers et preuves conservés

Les trois fichiers applicatifs corrigés sont `global_control.py`,
`business_calculation.py`, `intercampaign.py` dans
`app-suivi-reconciliation/reconciliation/` ; leur date de modification reste
le 26/12. Cette session a ajouté le vérificateur de recette en lecture seule et
actualisé la documentation et les résultats. Liste exhaustive des fichiers
de ces travaux, non committés, avec empreintes applicatives dans
[le manifeste d'exécution](global_controls_execution_manifest.json) :

- `app-suivi-reconciliation/reconciliation/business_calculation.py`
- `app-suivi-reconciliation/reconciliation/global_control.py`
- `app-suivi-reconciliation/reconciliation/intercampaign.py`
- `app-suivi-reconciliation/reconciliation/test_business_input_selection.py`
- `app-suivi-reconciliation/reconciliation/test_global_control_initialization.py`
- `app-suivi-reconciliation/reconciliation/test_prior_review_selection.py`
- `docs/global_controls_atomic_visibility.json`
- `docs/global_controls_benchmark.json`
- `docs/global_controls_business_history.json`
- `docs/global_controls_business_selection_benchmark.json`
- `docs/global_controls_cursor_benchmark.json`
- `docs/global_controls_cursor_stream_benchmark.json`
- `docs/global_controls_execution_manifest.json`
- `docs/global_controls_intercampaign_keys_benchmark.json`
- `docs/global_controls_phases_benchmark.json`
- `docs/global_controls_real_batch_plans.json`
- `docs/global_controls_real_batch_plans_before.json`
- `docs/global_controls_recipe.json`
- `docs/global_controls_recipe_invariants.json`
- `docs/global_controls_validation.json`
- `docs/optimisation_finalisation_imports_postgresql.md`
- `docs/passation_optimisation_imports_2026-12-26.md`
- `docs/recette_finale_optimisations_imports_2026-12-27.md`
- `tools/benchmark_business_input_selection.py`
- `tools/benchmark_global_control_phases.py`
- `tools/benchmark_global_controls.py`
- `tools/benchmark_intercampaign_review_keys.py`
- `tools/check_global_control_business_history.py`
- `tools/inspect_global_control_recipe.py`
- `tools/profile_global_control_batch.py`
- `tools/recipe_global_controls_import.py`
- `tools/validate_global_controls_recipe.py`

`compose.local.yml` était préexistant et n'a pas été modifié. Les journaux
locaux et copies de références restent dans `.work_app/` :
`global-control-recipe-27122026.log`, `global-control-business-history-27122026.log`,
`global-control-invariants-27122026.log`, et
`global-control-recipe/*before-reprise-27122026.json`.

## Clôture

La recette est aboutie ; aucun nouveau chantier d'optimisation n'est ouvert.
Le worker est terminé et le PostgreSQL dédié est arrêté proprement.
Aucun commit, push ou déploiement. La base locale et les preuves sont conservées
pour revue ; ne pas supprimer le conteneur dédié, dont les données sont dans
sa couche inscriptible. Le job est SUCCESS : **ne pas le reprendre avec --resume**.
Le conteneur peut être redémarré pour lecture avec
`docker start equinoxe-global-controls-bench` si arrêté après clôture.
