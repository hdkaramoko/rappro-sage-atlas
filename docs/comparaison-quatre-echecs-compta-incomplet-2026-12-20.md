# Comparaison des quatre échecs avant/après correctif — 20 décembre 2026

## Conclusion

**Les quatre anomalies sont préexistantes au correctif de première preuve historique.** Elles se reproduisent avant et après avec les mêmes exceptions ou la même assertion SQL. Aucune régression imputable au correctif n'est mise en évidence par cette comparaison ; ces quatre résultats n'ajoutent donc pas d'obstacle spécifique à son déploiement. Ils restent des anomalies ouvertes : cette conclusion ne déclare pas la suite globale verte et ne remplace pas la procédure habituelle de recette/déploiement.

## Méthode et périmètre

- Avant : archive des sources du commit `cd855ada8fdc04f7444bdf1d5c124daa053e1ad0`, correspondant au code avant le correctif encore non commité.
- Après : seconde archive du même commit, avec les quatre fichiers Python modifiés par l'intervention précédente. Les deux fichiers de tests modifiés (`test_incomplete_workflow.py`, `test_intercampaign.py`) ne sont pas exécutés ici. Les seules différences du code exécuté sont donc celles de `business.py` et `incomplete_workflow.py`.
- `test_business.py`, le générateur `examples.lot1_fixture`, les contrats et les migrations sont identiques dans les deux copies. Un manifeste d'empreintes des fichiers vérifie les différences.
- Même interpréteur et dépendances : Python 3.12.0, Django 6.1.3, psycopg 3.3.9. Les sous-processus de génération utilisent le même environnement virtuel racine, référencé par jonction dans les deux copies.
- Même conteneur de recette existant `equinoxe-history-conflict-test`, image `postgres:18`, port local `127.0.0.1:55449`. Même configuration `config.import_test_settings`, base de test `test_history_test` créée puis détruite à chaque passage. Aucun accès aux bases métier.
- Exécution séquentielle des **quatre seuls tests demandés**, dans le même ordre, avec `--noinput --verbosity=2` et `PYTHONHASHSEED=0`. Aucun seuil, assertion ou fixture modifié. Le scénario existant à 2 000 écritures est exécuté une fois par version, sans charge supplémentaire.
- Durées des tests : avant **11,779 s**, après **14,341 s**. Durée totale des deux processus, création et destruction des bases incluses : **51,187 s**. Ces durées isolées ne constituent pas une mesure de performance comparative.

## Résultats par test

Tous appartiennent à `reconciliation.test_business.BusinessTests`.

| Test | Avant correctif | Après correctif | Écart | Conclusion |
| --- | --- | --- | --- | --- |
| `test_duplicate_excludes_only_one_source_without_deleting_it` | ERROR : `ValidationError`, « Complément JDD absent ou invalide » | Même exception et même message | Aucun | Préexistant |
| `test_duplicate_witness_must_still_exist` | ERROR : `ValidationError`, « Complément JDD d'une autre observation » | Même exception et même message | Aucun | Préexistant |
| `test_same_entry_cannot_be_confirmed_by_another_line` | ERROR : `ValidationError`, « Complément JDD absent ou invalide » | Même exception et même message | Aucun | Préexistant |
| `test_large_unrelated_inventory_does_not_expand_confirmation_queries` | FAIL : `AssertionError: 162 not less than 92` | Même assertion : `162 not less than 92` | **0 requête** sur la métrique contrôlée | Préexistant |

Précision par rapport au rapport précédent : les trois erreurs concernent bien le complément JDD, mais celle du test de témoin indique « d'une autre observation », et non « absent ou invalide ».

Les trois erreurs surviennent lors de l'import des variantes de fixtures, dans `descriptive_inventory` → `validate_complement`, avant d'atteindre les scénarios métier qu'elles devaient vérifier. Elles ne fournissent donc pas de mesure SQL de confirmation comparable ; aucune valeur n'est inventée pour ces tests.

Le nombre **162** est la métrique exacte de l'assertion : `len(queries) - control_inserts - group_inserts`, avec un seuil strictement inférieur à 92. Ce n'est pas le nombre brut total de requêtes. La valeur et le seuil restent identiques avant/après.

## Traces et suites

Les archives temporaires et les traces sont conservées sous `.work_app/history-comparison-20261220/` :

- [Journal avant](../.work_app/history-comparison-20261220/before.log).
- [Journal après](../.work_app/history-comparison-20261220/after.log).
- [Résultats structurés](../.work_app/history-comparison-20261220/results.json).
- [Manifeste des sources](../.work_app/history-comparison-20261220/source-manifest.json).

Aucune correction de ces anomalies préexistantes n'a été implémentée ni proposée comme modification nécessaire au correctif historique. Les modifications présentes dans l'espace de travail ont été préservées. Aucun déploiement ni changement de données métier ou de production effectué. Le conteneur de recette est arrêté après comparaison.
