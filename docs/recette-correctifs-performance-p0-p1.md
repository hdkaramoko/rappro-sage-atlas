# Recette des correctifs de performance P0 et P1

22 décembre 2026 — référence avant correction : `0be6b69`.

## Synthèse

P0 retire uniquement `year_normalization_trace` des métadonnées du DataFrame
Atlas de travail, après production du CSV et avant toute transformation dans le
CLI. Un garde-fou protège aussi les projections des appels directs au moteur.

P1 ajoute des logs horodatés au CLI, des chronomètres monotones par phase, une
progression espacée de quinze secondes et un bilan compact après une exécution
réussie. Aucune durée détaillée n'est stockée dans les attrs pandas ou le JSONL.

Sur cent groupes synthétiques : **8,827080 s avant correction contre 0,028257 s
sur le chemin CLI corrigé**, avec résultat métier strictement identique.
Le gain sur une génération complète reste à mesurer lors de la prochaine
exécution normale : aucun facteur global n'est extrapolé.

## Fichiers et emplacement du correctif

| Fichier | Modification |
|---|---|
| `reconciliation/main.py` | Retrait ciblé juste après le loader, horodatage CLI, phases amont/aval et bilan réussi |
| `reconciliation/transformations/matching.py` | Projection protégée pour les appels directs, sans mutation de l'appelant |
| `reconciliation/performance.py` | Chronomètres scalaires, suivi d'itérables paresseux, cadence 15 s, bilan limité au contexte CLI |
| `reconciliation/matching/engine.py` | Phases réelles du moteur et progression des groupes ; chronométrage cumulé Exact/Amount et Fuzzy |
| `reconciliation/matching/residual.py` | Inventaires/réservations, BAP, index individuel et recours individuel |
| `reconciliation/exporters/review.py` | Préparation et étapes d'émission/publication du JSONL |
| `reconciliation/multiples.py` | Temps réellement consommé pour construire les index des contrôles |
| `reconciliation/odg_export.py` | Préparation du spool et plans ODG, avec progression temporisée |
| `tests/test_performance.py` | Quatre vérifications ciblées : garde-fou, CSV/source, cadence et consommation paresseuse |

Le retrait dans `main.run` intervient après le retour réussi de
`load_atlas(..., normalization_output=...)`, donc après publication atomique du
CSV, immédiatement avant les transformations. Il ne concerne que la liste
détaillée. `annual_selection_summary`, le chemin CSV, `load_summary`, les autres
attrs et la colonne `_jdd_source_raw` restent disponibles.

L'API du loader n'est pas modifiée : un appel direct conserve sa trace en attrs.
Les deux documents d'audit préexistants, encore non suivis au début de la mission,
sont préservés.

## Garde-fou des appels directs

Les utilisateurs du moteur peuvent fournir directement la sortie du loader,
sans passer par le CLI. `prepare_matching` crée dans ce seul cas une enveloppe
`pd.DataFrame(df, copy=False)`, sans copier les données, puis lui affecte les attrs
existants sauf la trace. La projection habituelle intervient ensuite sur cette
enveloppe. Aucune suppression temporaire sur l'objet de l'appelant et aucune
copie profonde préalable de la trace.

Un test utilise une trace dont `__deepcopy__` lève une exception : la projection
réussit, conserve les autres métadonnées et laisse la trace de l'appelant intacte.
Modifier une valeur de la projection ne modifie pas l'entrée. Le garde-fou vise
l'agrégation coûteuse ; il ne réécrit pas les autres parcours du moteur.

## Mesures P0 réellement exécutées

Python 3.12.0, pandas 2.3.3, environnement applicatif existant ; cent groupes,
comme le maximum du microbenchmark d'audit, et une trace de 1 821 dictionnaires
chargée depuis le petit CSV déjà disponible. Aucun Excel réel lu.

| Variante | Durée |
|---|---:|
| Agrégation sans trace détaillée | 0,037379 s |
| Agrégation avec trace, comportement antérieur | 8,827080 s |
| Retrait ciblé puis agrégation, chemin CLI corrigé | 0,028257 s |
| Projection directe protégée puis agrégation | 0,040743 s |

Un passage par variante, sans maîtrise des caches ni de la charge machine.
L'écart entre les deux variantes rapides ne démontre pas une accélération
supplémentaire : elles sont du même ordre de grandeur.

`assert_frame_equal` vérifie strictement les résultats, dont valeurs, ordre,
positions et identifiants. Le cas direct vérifie aussi la conservation de la
trace source et de `load_summary`, et son absence dans la projection.
Script local : `.work_app/benchmark_performance_p0_p1.py`.

## Traçabilité et non-régression métier

Une microcampagne a été générée **avant toute modification**, puis régénérée avec
le code corrigé, depuis les mêmes sources synthétiques : neuf lignes Atlas et
neuf écritures SAGE, dont une année Atlas 2025 rattachée à 2026 et une pièce ODG.

Les **36 enregistrements JSONL** sont strictement égaux après retrait de deux
seules différences de transport : `campaign.generated_at` et le
`stream_sha256` final qui couvre cet horodatage. Aucune signature métier n'est
neutralisée. La comparaison porte ainsi sur :

- 9 inventaires Atlas, compléments JDD compris ;
- 9 inventaires SAGE ;
- 1 plan ODG, contraintes et signatures comprises ;
- 7 propositions : 1 confirmé Atlas, 1 Exact, 1 Fuzzy High, 2 BAP, 1 Individuel,
  1 non rapproché ;
- 8 contrôles multiples et leurs diagnostics/signatures ;
- en-tête et marqueur final, hors les deux champs de transport cités.

Cela couvre aussi identités, preuves, autorisations AUTO et diagnostics de pièce.
Le CSV de normalisation et le XLSX source sont identiques **octet pour octet**
avant/après. Le test CLI contrôle également que le matching reçoit la capture
JDD normalisée, les compteurs et le chemin CSV, mais aucune liste détaillée.

La recette existante `AnnualNormalizationTests.test_direct_import_and_excel_31_columns`
passe : flux accepté par l'importeur actuel, puis reconstruction/export à
31 colonnes. Elle utilise exclusivement la base SQLite de test créée puis
détruite par `config.import_test_settings`, sans accès à une base existante.
La microcampagne comparée de neuf lignes n'a pas été importée en base ; son
égalité complète avant/après est vérifiée séparément.

## Tests ciblés exécutés

- 31 tests existants moteur, recours, export et plans ODG : **succès en 4,01 s**.
- 4 nouveaux tests de performance/traçabilité/journalisation : **succès**.
- Après finalisation de l'instrumentation, 16 tests concernés, incluant ces
  quatre tests, la sélection annuelle, l'export et les recours : **succès en
  2,47 s**. Ils recouvrent en partie les précédents, sans suite complète.
- 1 test Django existant d'import/export : **succès en 1,975 s**, hors préparation
  du schéma de test.
- Comparaison de la microcampagne avant/après : **succès**, source/CSV inchangés.
- Vérification de l'espacement des logs avec horloge simulée : deux progressions
  aux instants 15 s et 30 s, aucune aux instants 14,9 s, 20 s et 29,9 s.
  Pourcentage seulement avec total connu ; itérable observé non consommé avant
  sa lecture. Aucune attente réelle de quinze secondes.
- Le test de `build_controls` confirme l'absence de construction au moment de
  créer le générateur et mesure les cinq secondes simulées de consommation,
  sans inclure les dix secondes simulées d'attente avant consommation.

Au total : **38 tests pytest distincts et 1 test Django**, tous réussis.

## Phases désormais instrumentées

Amont : chargements et transformations Atlas/SAGE, sélection annuelle réutilisant
son compteur monotone existant, Matrice et cadrage, historique BAP et enrichissement
projets/départements lorsqu'ils sont demandés.

Moteur : projections, preuves directes, restriction SAGE, agrégations SAGE/Atlas,
index candidats, cascade par groupe, concurrence avant/après recours,
inventaires/réservations, BAP, index individuel, Individuel et finalisation.
Exact/Amount et Fuzzy restent entrelacés dans chaque groupe. Deux compteurs
scalaires mesurent leurs calculs cumulés ; aucune fausse phase globale séparée.
Without Label reste dans la cascade, sans chronométrage séparé de son simple choix.

JSONL : diagnostics de pièce, manifeste/compléments JDD, projections/index AUTO,
inventaires Atlas/SAGE, historiques BAP, préparation ODG sur disque, plans,
propositions/preuves, construction et émission des contrôles, fermeture/publication.
Les annexes et le classeur optionnel ont leurs propres phases.

Les logs ODG conservent leur libellé et leurs compteurs ; leur fréquence est
désormais bornée à quinze secondes, au lieu de dépendre seulement de cent projets.
Le bilan principal donne les durées globales et quelques sous-durées explicitement
incluses, sans les additionner au total. Les chronomètres de générateurs mesurent
la consommation effective, y compris les émissions du consommateur ; ils ne sont
pas présentés comme des temps CPU exclusifs.

`logging.basicConfig` ajoute l'horodatage au CLI sans `force=True` et sans modifier
la configuration Django. Les appels directs utilisent le logger existant ; le
bilan final n'est installé que pendant un appel CLI réussi. Aucun nouveau fichier
de reporting des performances n'est produit par le pipeline.

## Exemples réels de logs

Extrait de la microcampagne corrigée, fichier local
`.work_app/performance-p0-p1/after.log` :

```text
2026-12-22 02:37:04,691 INFO - Agrégation Atlas : démarrage, 6 lignes
2026-12-22 02:37:04,702 INFO - Agrégation Atlas : terminé, 6 lignes, durée 0.011 s
2026-12-22 02:37:04,702 INFO - Agrégation Atlas : 6 groupes produits
2026-12-22 02:37:04,702 INFO - Cascade principale : démarrage, 6 groupes
2026-12-22 02:37:04,702 INFO - Cascade principale : terminé, 6 groupes, durée 0.000 s
2026-12-22 02:37:04,778 INFO - Plans ODG exportés : démarrage, 1 projets
2026-12-22 02:37:04,778 INFO - Plans ODG exportés : terminé, 1 projets, durée 0.001 s
2026-12-22 02:37:04,806 INFO - Construction et émission des contrôles multiples : démarrage
2026-12-22 02:37:04,815 INFO - Construction et émission des contrôles multiples : terminé, 8 contrôles, durée 0.006 s
```

Les durées affichées `0.000 s` sont des mesures inférieures à la précision
d'affichage, pas une absence de mesure. Cette microcampagne dure moins de quinze
secondes : elle ne produit donc pas de logs de progression intermédiaires.

Extrait du bilan réel de la même exécution :

```text
2026-12-22 02:37:04,815 INFO - Bilan des performances (sous-durées incluses, non additionnables) :
2026-12-22 02:37:04,815 INFO - Chargement Atlas : 0.074 s
2026-12-22 02:37:04,815 INFO -   Sélection annuelle Atlas : 0.015 s (incluse)
2026-12-22 02:37:04,815 INFO - Transformation Atlas : 0.006 s
2026-12-22 02:37:04,815 INFO - Chargement Sage : 0.011 s
2026-12-22 02:37:04,815 INFO - Transformation Sage : 0.007 s
2026-12-22 02:37:04,815 INFO - Rapprochement : 0.051 s
2026-12-22 02:37:04,815 INFO -   Agrégations et index : 0.021 s (incluse)
2026-12-22 02:37:04,815 INFO -   Cascade principale : 0.000 s (incluse)
2026-12-22 02:37:04,815 INFO -   Recours résiduels : 0.006 s (incluse)
2026-12-22 02:37:04,815 INFO - Génération JSONL : 0.103 s
2026-12-22 02:37:04,815 INFO -   Préparation des index et projections JSONL : 0.023 s (incluse)
2026-12-22 02:37:04,815 INFO -   Plans ODG et préparation sur disque : 0.040 s (incluse)
2026-12-22 02:37:04,815 INFO -   Écriture propositions et preuves : 0.022 s (incluse)
2026-12-22 02:37:04,815 INFO -   Construction et émission des contrôles multiples : 0.006 s (incluse)
2026-12-22 02:37:04,815 INFO - Durée totale : 0.267 s
```

Ce bilan extrait omet uniquement les lignes Matrice/cadrage pour rester court.
La durée totale ne contient pas le démarrage de Python/imports précédant l'appel
CLI ; elle inclut validation, pipeline, publication et libération des temporaires.

## Écarts, limites et rollback

Pas de blocage. Les phases facultatives BAP/départements/annexes sont instrumentées
mais non exercées par la microcampagne de neuf lignes ; leur instrumentation se
limite à des chronomètres autour des appels existants. L'impact sur un portefeuille
complet, le débit réel des logs et le pic mémoire restent à observer lors de la
prochaine génération normale. Aucun résultat de performance globale n'est déduit
de la mesure locale d'agrégation.

Aucune règle, priorité, tolérance, réservation, signature métier ou structure
JSONL n'est modifiée. Aucune migration, nouvelle dépendance, modification d'une
base existante, lecture intégrale du JDD réel, génération du portefeuille réel ou
déploiement n'a été effectué.

Rollback minimal : restaurer ensemble les sept fichiers applicatifs existants
modifiés à leur version de référence et retirer `reconciliation/performance.py`.
Les sources, CSV, JSONL déjà produits et bases restent utilisables sans migration.
Ne pas faire un rollback global qui écraserait les autres travaux du dépôt.
