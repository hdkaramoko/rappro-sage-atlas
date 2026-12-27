# Passation — optimisation des imports, 26 décembre 2026

> **Document historique.** La reprise a abouti le 27 décembre : voir le
> [rapport final de recette](recette_finale_optimisations_imports_2026-12-27.md).
> Les états d'arrêt et commandes ci-dessous décrivent la situation du 26/12.
> Le job étant maintenant SUCCESS, ne pas relancer sa finalisation.

**Travaux suspendus à la demande de l'utilisateur. Aucun commit, push ou
déploiement. La recette complète reste NON VALIDÉE.**

## État d'avancement

- **Terminé :** examen du SQL, reproduction locale de trois goulots, correctifs,
  instrumentation, benchmarks ciblés, tests différentiels PostgreSQL/SQLite et
  comparaison des échecs avec le commit initial.
- **Partiel :** recette intégrale sur copie de PROD. Des tentatives ont révélé
  des goulots supplémentaires ; les corrections ont été testées isolément,
  puis la finalisation reprise. La dernière tentative utilisait tous les
  correctifs ; elle a été interrompue pendant la préparation des contrôles moteur,
  à **330 500 contrôles**. Aucun résultat de cette finalisation n'a été publié.
- **Non réalisé :** fin de recette, contrôles historiques après publication,
  idempotence après succès et mesure complète des phases du dernier code.

Référence : `5aac6f45c7b7c9dbb49a1df160f4febc5d69ce33`.
Sauvegarde : `data/outputs/backups-prod/rappro_sage_atlas_prod_24122026_soir_2049.dump`,
archive créée le **24/12/2026 à 19:49:32 UTC**, PostgreSQL 18.7.
Source : `data/outputs/campagne_25122026.jsonl`, **2 074 447 334 octets**.
Attention : son en-tête indique une génération le **26/12**, malgré son nom.
Marqueur final : 465 700 observations Atlas, 636 217 écritures Sage,
392 802 contrôles moteur, 15 598 propositions, 1 015 plans ODG.

## Constats techniques

**Démontré localement :**

1. Le `NOT IN` du second passage de `initialize_controls()` peut produire des
   sous-plans matérialisés à 4 Mio. `NOT EXISTS` et des statistiques fraîches
   avant le curseur corrigent le scénario reproduit. Les deux sont nécessaires :
   la réécriture seule peut aussi choisir un mauvais plan avec des statistiques
   périmées. `EXPLAIN SELECT` et le plan du curseur peuvent différer.
2. Dans `business_inputs()`, le `OR` entre clés et jointures inverses fait
   parcourir une grande partie de l'inventaire à chaque lot. Sélectionner d'abord
   les identifiants par `UNION`, puis charger leurs données, évite ce parcours.
3. La sélection des décisions historiques dans `intercampaign._sources()` et
   `_legacy_sources()` présente un autre grand `IN` sous `OR`. Un `EXISTS`
   corrélé conserve les clés et utilise l'index campagne/clé métier.

**Écarté comme correction suffisante :** ajouter seulement un ANALYZE final,
réécrire seulement le premier `NOT IN`, ou conclure à partir du seul temps SQL
execute, qui omet les FETCH. Les index utiles existaient déjà.

**Non démontré :** causalité exacte sur Onyxia, gain global en production,
performances complètes du dernier code et coût final des phases restantes.
Aucune intervention distante n'a été réalisée. Le rapprochement avec les
symptômes `BuffileRead` est cohérent, mais reste une inférence pour le distant.

## Correctifs conservés, non committés

Dans `app-suivi-reconciliation/reconciliation/` :

- `global_control.py` : anti-jointures des clés résiduelles, ANALYZE dans la
  transaction avant leur sélection, mesures des FETCH, lectures, agrégations,
  contributions, calculs et écritures ; extraction de l'écriture par lots.
- `business_calculation.py` : helper `business_inventories()` sélectionnant les
  identifiants par branches avant le chargement des JSON. Filtres et DISTINCT
  conservés, notamment pour liens inactifs et écritures liées d'autres campagnes.
- `intercampaign.py` : helper `_prior_review_candidates()` partagé par les deux
  chemins historiques. Les décisions manuelles validées restent candidates
  indépendamment de la présence et du statut courant.
- Nouveaux tests : `test_global_control_initialization.py`,
  `test_business_input_selection.py`, `test_prior_review_selection.py`.

Les outils et résultats se trouvent dans `tools/*global_control*.py`,
`tools/benchmark_business_input_selection.py`,
`tools/benchmark_intercampaign_review_keys.py` et `docs/global_controls_*.json`.
Le [rapport technique](optimisation_finalisation_imports_postgresql.md) détaille
les plans et leur méthode. `compose.local.yml` était déjà non suivi avant les
travaux : il n'a pas été modifié.

## Résultats et limites

| Mesure locale démontrée | Avant | Après |
| --- | ---: | ---: |
| Curseur résiduel, 400 000 clés, statistiques fraîches, 4 Mio | expiration avant la première clé, limite 15 s | médiane 4,68 s, 40 000 clés identiques |
| Sélection métier, lot réel de 100 clés | médiane 383 ms | 17,2 ms, mêmes 116 lignes ordonnées |
| Sélection métier avec 50 clés métier supplémentaires | 485 ms | 21,4 ms, mêmes 166 lignes |
| Décisions historiques, 4 Mio | expiration à la limite SQL de 5 s | 0,44 s, 957 clés |
| Décisions historiques, 64 Mio | 1,09 s | 0,37 s, mêmes 957 clés |

Les premiers bancs utilisent trois répétitions alternées ; le dernier un essai
par variante. La vérification des clés historiques du témoin a réussi à 64 Mio.
Les réglages mémoire sont locaux aux mesures ; aucun réglage global n'est changé.
Les caches ne sont pas purgés ; l'état logique et les données sont identiques
entre variantes, pas nécessairement leur état physique en cache.

**Limites et résultats défavorables :** à 32/64 Mio, l'ancienne sélection
résiduelle est déjà rapide et la nouvelle est légèrement plus lente. Sur la
fixture de 5 000 clés : source_controls 2,59 → 2,64 s ; complétion 1,10 → 1,54 s.
Un premier passage réel d'environ 389 000 contrôles a été observé autour de
huit minutes dans une tentative ensuite annulée : ce n'est ni une mesure complète
du dernier code, ni une comparaison directe aux 37 minutes distantes.

**Gains estimés :** aucun pourcentage global retenu. Les facteurs d'accélération
ci-dessus concernent uniquement les sélections mesurées. Aucun gain global
d'import ni baisse globale de RAM n'est démontré. Un pic de mémoire du processus
d'environ 3 Gio a été observé dans la validation automatique préexistante.

## Tests

- Suites ciblées : **17 tests SQLite et 21 PostgreSQL réussis**.
- Dernier filtre historique : **20 tests PostgreSQL réussis**, reprises et
  concurrence comprises. Sur SQLite : 18 tests, 4 erreurs d'écrans JSON déjà
  présentes ; le nouveau test du filtre passe.
- Suite élargie avant ce dernier filtre : 242 tests par moteur. PostgreSQL :
  3 échecs et 3 erreurs ; SQLite : 5 échecs, 15 erreurs, 25 ignorés. Ces anomalies
  ont été reproduites sur le commit initial : budgets de requêtes, fixtures JDD
  et recherches JSON `contains` non supportées sur des écrans SQLite.
- Le premier lanceur désactivait INFO et faisait échouer à tort des `assertLogs`.
  Il a été corrigé ; les tests concernés ont ensuite réussi.
- Analyse statique ciblée Ruff `F` et `git diff --check` réussies.
- `makemigrations --check --dry-run` : aucun changement ; **aucune migration**.
- Recettes complètes interrompues : aucune validée, aucun import réussi à annoncer.
  Conservation historique finale et idempotence après succès **non exécutées**.

Références : [validation](global_controls_validation.json),
[banc de phases](global_controls_phases_benchmark.json),
[banc métier](global_controls_business_selection_benchmark.json),
[banc historique](global_controls_intercampaign_keys_benchmark.json).
Les journaux bruts restent dans `.work_app/global-control-*.log`.

## État technique arrêté

- Worker Python arrêté ; **aucune session cliente d'import restante**, vérifiée
  avant arrêt de PostgreSQL. La transaction ouverte a été annulée.
- Conteneur dédié **`equinoxe-global-controls-bench` arrêté**, non supprimé.
  Ses données sont dans sa couche inscriptible : **ne pas le supprimer**.
  Les conteneurs de développement existants n'ont pas été arrêtés.
- PostgreSQL local : `127.0.0.1:55455`, utilisateur `controls_bench`, mot de passe
  local jetable `benchmark_local_only`. Bases conservées : `controls_bench`
  (bancs synthétiques) et `controls_recipe_2412` (copie de recette).
  Les bases Django `test_controls_bench` ont été supprimées par le lanceur.
- Job **`961e5bf1-bf2c-4a11-9780-e879543d51cf`**, marqué volontairement
  **`INTERRUPTED`, `active=false`** après arrêt, pour permettre une reprise manuelle.
  Trois tentatives réelles ; aucun abandon définitif demandé.
- Checkpoint complet conservé : **3 111 lots**, offset **2 074 447 334**,
  ligne **1 555 142**. Les inventaires n'ont pas besoin d'être rechargés.
- Campagne **3 publiée et courante** ; campagne de staging **4 non publiée et
  non courante**, état vérifié après rollback. Les travaux transactionnels de
  finalisation devront être recalculés, conformément au mécanisme existant.
- Fichiers du job : `.work_app/global-control-recipe/jobs/961e5bf1-bf2c-4a11-9780-e879543d51cf/`.
  `propositions.jsonl` est un lien physique vers la source ; ne modifier aucun
  des deux fichiers. Le dernier `progress.json` est provisoire et antérieur au rollback.
- `docs/global_controls_recipe.json` contient le contexte et les empreintes
  initiales, **pas un résultat de recette réussi**.

## Reprise ultérieure, par priorité — commandes NON exécutées lors de la suspension

**P0 — conserver l'environnement**, puis reprendre la finalisation avec le code
actuel, sans restaurer à nouveau le dump et sans créer de nouveau job :

```powershell
docker start equinoxe-global-controls-bench
app-suivi-reconciliation/.venv/Scripts/python.exe tools/inspect_global_control_recipe.py
app-suivi-reconciliation/.venv/Scripts/python.exe tools/recipe_global_controls_import.py --resume
```

Le runner vérifie le fichier, réutilise le staging complet puis rejoue la
finalisation atomique. Une reprise est longue : les projections, validations et
contrôles non committés ont été annulés. Surveiller les phases sans modifier les
règles ni contourner les verrous. Si un verrou persiste, vérifier le propriétaire
avant toute action ; ne pas supprimer un verrou de sécurité arbitrairement.

**P0 — après succès seulement**, vérifier les invariants et compléter le rapport :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe tools/inspect_global_control_recipe.py
app-suivi-reconciliation/.venv/Scripts/python.exe tools/check_global_control_business_history.py after
```

Le runner compare déjà les inventaires, contrôles et décisions photographiées
des campagnes historiques, puis vérifie l'idempotence. Le second outil compare
les corrections, liens, affectations, contributions et audits à
`docs/global_controls_business_history.json` : **ne jamais remplacer son `before`**.
Examiner les métriques finales, la visibilité atomique et les éventuelles erreurs.

**P1 — seulement si nécessaire :** approfondir les coûts résiduels mesurés
(contributions, calculs, en-têtes de campagne, comptabilité, index par projet).
Ne pas relancer tous les bancs : leurs SQL, plans et signatures sont conservés.
Pour un essai ciblé, utiliser le script correspondant dans `tools/` ; les bases
et ports sont explicitement locaux. Les lanceurs de tests et de comparaison
au témoin sont conservés dans `.work_app/run_control_validation.py` et
`.work_app/summarize_global_controls_validation.py`.

**P2 — avant livraison :** revue des modifications, décision sur les anomalies
préexistantes et nettoyage éventuel des ressources dédiées après accord.
Aucun déploiement distant n'est autorisé par cette passation.

## Risques et vigilance

Les changements sont des réécritures de sélection et une instrumentation ; les
modèles, règles métier, cascade ODG et verrous ne sont pas modifiés. Les tests
couvrent signatures, corrections, liens manuels, reprises et annulations, mais
ils ne remplacent pas la recette complète encore manquante. Les statistiques
doivent être actualisées dans la session qui voit les lignes non committées.
Ne pas compenser les mauvais plans par une augmentation globale de mémoire.
Les petits scénarios présentent des surcoûts, et la RAM globale reste à surveiller.
Conserver toutes les modifications, y compris les outils et résultats non suivis
par Git ; aucun nettoyage ou réinitialisation de branche n'a été effectué.
