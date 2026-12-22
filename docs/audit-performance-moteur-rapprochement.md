# Audit de performance du moteur Atlas/SAGE

Audit du 22 décembre 2026 — révision `0be6b69`.

## 1. Synthèse exécutive

**Une régression de performance introduite par le lot 3B est identifiée et
reproduite : le transport de la trace détaillée dans `DataFrame.attrs` multiplie
les copies profondes pendant l'agrégation Atlas.** Ce n'est pas le calcul de la
cascade annuelle lui-même, mesuré précédemment à 14,363 s.

Le loader conserve 1 821 dictionnaires de douze champs dans
`attrs['year_normalization_trace']`. pandas 2.3.3 les propage aux projections et
aux groupes par `deepcopy`. Sur **100 groupes synthétiques**, le code nominal
`aggregate` prend **0,027 s sans cette trace contre 10,032 s avec elle**. Les
résultats métier comparés sont identiques. Un profil de dix groupes attribue
**6,072 s sur 6,124 s instrumentées** aux copies profondes, soit environ 99,1 %.
Le mécanisme survient précisément entre le log « Périmètre Sage » et les compteurs.

**Correction minimale proposée, non implémentée :** après publication du CSV,
retirer cette seule liste des métadonnées du DataFrame de travail dans le CLI,
avant transformation/matching ; conserver le CSV, ses compteurs et son chemin.
L'API du loader et la traçabilité sur disque peuvent rester inchangées.

La génération comporte aussi des coûts historiques significatifs : recours sur
les inventaires complets, multiples reconversions canoniques et préparation ODG
sur disque. Ils ne doivent pas être confondus avec la régression ci-dessus.
La durée réelle de chaque règle n'est pas mesurable avec les logs fournis ;
aucun gain global en production n'est promis.

## 2. Sources, méthode et état observé

- Lecture du prompt, du code nominal et de l'historique Git, sans checkout,
  restauration ou modification de branche.
- Réutilisation de la recette 3B et de son CSV de 1 821 lignes ; aucune lecture
  du JDD Excel pendant cet audit.
- Lecture bornée des JSONL existants : uniquement la première ligne, limitée à
  4 Mio, et les derniers 64 Kio ; aucun parcours intégral ou import.
- Microbenchmarks de la seule fonction suspecte `aggregate`, puis contrôle de
  propagation sur cinq lignes synthétiques. Aucun rapprochement du portefeuille.
- Aucun changement applicatif, contrat, configuration, tolérance, dépendance ou
  base de données ; aucune interruption ou instrumentation du processus réel.

Le fichier `data/outputs/campagne_test_22122026.jsonl` existe désormais avec un
marqueur final déclarant 14 808 propositions. Cela confirme une sortie finalisée
au sens du producteur, **sans constituer une validation intégrale de son contenu
ni de son empreinte**, qui nécessiterait de le parcourir.

L'ancien audit `audit_performance_prepare_accounting.md` concerne la préparation
SQL **après import Django**. Ses gains liés aux statistiques SQLite ne mesurent
pas le présent moteur pandas et ne lui sont pas transposables.

## 3. Cartographie et volumes

Notations : A = 407 159 Atlas, S = 553 756 SAGE, E = 16 330 Envoyé SAGE,
U = 14 346 lignes sans preuve Atlas complète, F = 11 749 lignes SAGE préfiltrées.
G désigne les groupes Atlas de U, C les candidats examinés et H les contrôles.
G n'est pas fourni par les logs : les compteurs finaux ne permettent pas de le
reconstituer exactement, notamment après éclatement des recours résiduels.

### Avant « Périmètre Sage »

`main.run` appelle `matching.engine.match_reconciliations`, puis
`_match_reconciliations` :

1. `transformations.matching.prepare_matching(atlas, 'ATLAS')` projette A.
2. Filtre de statut : E lignes ; `confirmed_atlas_mask` et `confirmed_result`
   produisent 1 984 preuves directes. Il reste U lignes.
3. Projection **de S entier**, puis `matching.scope.restrict_sage` : numérotation
   globale des groupes, copie et sélection des blocs projet/tiers/BAP utiles.
   Le log annonce F lignes. Ce coût précède donc l'intervalle silencieux étudié.

### Entre « Périmètre Sage » et les compteurs

Ordre réel dans `matching/engine.py:69`, indépendant de l'ordre des compteurs :

1. `aggregated.aggregate(scoped_sage, 'SAGE')` sur F, puis `CandidateIndex` :
   groupements, index structuré et montants triés.
2. `aggregate(pending, 'ATLAS')` sur U : **point principal de la régression attrs**.
3. Boucle sur les groupes Atlas : clé incomplète/montant absent → rejet ; sinon
   recherche par bloc et dichotomie sur montant, puis `MATCH_EXACT`,
   `MATCH_AMOUNT`, fuzzy si nécessaire, enfin `MATCH_WITHOUT_LABEL`.
   Les règles suivantes ne sont tentées que si les précédentes n'ont pas abouti.
4. `ambiguous.resolve_shared_candidates` : concurrence entre groupes, indexée
   par identifiant de candidat.
5. Si des `UNMATCHED` existent, `residual.final_matches` : lecture canonique de
   **A et S entiers**, réservations des comptabilisées/confirmées et positions
   déjà proposées ; blocs BAP, contrôle des sommes et bijections ; ensuite
   recours individuel seulement sur les lignes restantes.
6. Nouvelle résolution des candidats partagés, traces finales, conversion des
   dataclasses en DataFrame, catalogues et synthèse ; affichage des compteurs.

La réduction à F n'est donc **pas** la volumétrie de tout le moteur. En revanche,
les recours ne rapprochent pas de nouveau les lignes déjà traitées : ils les
relisent pour protéger les preuves, puis ne proposent que les `UNMATCHED`.

Les compteurs transmis totalisent **14 808 résultats**, mélange de preuves
individuelles et de groupes, et non 16 330 lignes : 1 984 confirmé Atlas ;
6 677 Exact ; 10 montant ; 275 fuzzy haut ; 230 fuzzy à revoir ; 618 sans libellé ;
1 943 BAP ; 87 individuel ; 5 ambigus ; 2 979 non rapprochés.

### Après « Écriture des propositions pour validation »

Ce message de `main.py:154` précède bien plus que l'écriture des propositions :

1. Création de l'itérateur `multiples.build_controls` : **son corps n'est pas
   encore exécuté**, car c'est un générateur, y compris avec son décorateur.
2. `exporters.review.export_review_bundle` : `build_piece_checks` sur les sources,
   projection canonique, lecture JSON des compléments JDD pour le manifeste,
   contextes Atlas ; construction des index complets `FuzzySafety` et de la
   seconde projection Atlas en précision source. Tout cela précède l'en-tête.
3. Écriture de l'en-tête, inventaire Atlas avec complément JDD recalculé/validé,
   historique BAP puis inventaire SAGE complet et signé.
4. `odg_export.iter_plans` : nouvelle conversion des inventaires, stockage de
   **A + S** lignes dans une SQLite temporaire privée, index projet/type, puis
   chargement et plan ODG projet par projet. `build_plan` applique contraintes
   statiques et cascade ODG R1/R2/R3, groupes puis individus sur les restants.
5. Propositions : extractions positionnelles Atlas/SAGE, preuves, contrôles AUTO
   structurés/bijectifs et diagnostics de pièce. Les contrôles d'unicité ne sont
   pas remplacés par le score fuzzy.
6. **Consommation effective de `build_controls`** : canonisation Atlas, index des
   identités utiles, parcours SAGE entier, photographies triées/signées, émission.
7. Marqueur final, fermeture et remplacement atomique du JSONL temporaire.
8. Selon options : classeur Excel facultatif ; inventaires projets/départements
   et déplacement depuis le dossier de staging vers les destinations finales.
   Ces inventaires projets sont produits après le JSONL temporaire finalisé.

Le fichier final du 22 décembre déclare A, S, **40 170 historiques BAP**,
**996 plans ODG**, **341 106 contrôles** et 14 808 propositions ; taille
**1 813 443 362 octets**. La génération n'est pas limitée aux propositions.

## 4. Goulets et complexité

Les complexités suivantes sont des analyses du code, **pas des chronométrages**.
T = nombre de traces détaillées ; W = taille d'une trace ; k = candidats proches
dans un bloc ; d = écritures d'une pièce ; P = projets ODG.

| Opération | Complexité approximative et mémoire | Diagnostic |
|---|---|---|
| `aggregate` avec trace dans attrs | Coût métier proche de O(N), plus callbacks par groupe ; copies parasites O(G × T × W), allocations répétées | Régression reproduite, copies sans utilité métier |
| Préparation/préfiltre SAGE | O(S) à O(S log S) pour groupements/numérotation ; copies O(S) | Avant le dernier log ; nécessaire pour identifiants stables, projection à limiter prudemment |
| `CandidateIndex` et cascade | Construction O(F log F), requêtes O(log bloc + k), fuzzy proportionnel à C et longueur des libellés | Déjà indexé ; aucun produit global U × S, pas de raison mesurée de cibler RapidFuzz en premier |
| Concurrence candidats, deux passages | O(nombre de liens résultats/candidats), mémoire proportionnelle aux liens | Nécessaire avant et après ajout des recours ; second passage n'est pas un doublon gratuit |
| `residual.final_matches` | Canonisation O(A + S), tris O(S log S) au pire ; O(A + S) mémoire Python, puis recherches indexées | Coût historique important malgré F réduit ; canonicalisation et empreintes répétées |
| Réservations résiduelles et individus ambigus | Dichotomie puis parcours des occurrences proches ; peut approcher O(claims × k) sur une pièce dense, ou O(U × k) | Pas de recherche de toutes les combinaisons ; conserver tous les concurrents peut amplifier CPU/mémoire |
| Préparation export et `FuzzySafety` | Plusieurs O(A + S), index triés O((A + S) log(A + S)) au pire ; listes/dicts simultanés O(A + S) | Réutilisation possible, mais préserver précision, doublons et périmètre complet |
| `FuzzySafety._distinct_accounted` | Parcours O(d) par vérification d'une comptabilisée proche ; répétitions possibles | Index par pièce existant, mais pas par montant ; coût sensible à la composition |
| `exact_bijection` | O(a × s) à l'intérieur d'un même groupe Exact multiligne ; arrêt précoce en cas d'ambiguïté | Point quadratique local historique, non combinatoire ; volume réel des gros groupes inconnu |
| Complément JDD et sérialisation | O(A × champs JDD + octets émis) ; décodage du RAW pour manifeste puis inventaire | Nouveau coût de décembre ; validation et signatures ne sont pas supprimables sans analyse |
| `iter_plans` | Insertion indexée O((A + S) log(A + S)), puis lectures par projet et cascade locale ; disque O(A + S), mémoire d'un projet | INSERT par ligne dans une transaction, pas un commit par ligne ; traitement volontairement borné en mémoire |
| `build_controls` / `snapshot` | Indexation O(A + S), tri des H clés O(H log H), tri/signature des preuves locales | Nécessaire sur l'inventaire entier ; pas de scan SAGE par contrôle, mais reconversions répétées |

Les listes de lignes canoniques, `source_entries`, index de documents et variantes
Atlas précises coexistent. Aucun pic RSS réel n'a été mesuré : un risque de
pression mémoire ne permet pas de conclure à du swap sur le traitement observé.
Les `.iloc` des propositions sont des accès positionnels locaux, pas des
filtrages complets du DataFrame à chaque ligne.

## 5. Incidence précise du lot 3B

### Effet technique indépendant des règles métier

Chaîne vérifiée :
`load_atlas.attrs['year_normalization_trace']` → `build_canonical` →
`prepare_matching` → `pending` → `groupby` / séries des groupes → `deepcopy`.
La trace complète est recopiée alors que les groupes ne contiennent que des
Envoyé SAGE. Le coût augmente avec **T et G**, même si E ne change pas.
Le résultat agrégé termine avec des attrs vides dans le contrôle de propagation,
mais les copies coûteuses se sont déjà produites pendant son calcul.

Le commit `0be6b69`, `loaders/atlas.py:170`, introduit cette liste dans attrs.
Il ne modifie pas directement le moteur ; c'est une régression de transport de
métadonnées. Le chiffre de 14,363 s de cascade n'inclut pas ses effets en aval.

### Effets métier et volumétriques légitimes

- Les 1 821 nouvelles comptabilisées représentent environ +0,45 % de A, mais
  participent aux réservations par projet/pièce/date/montant des recours.
  Elles peuvent réduire les écritures disponibles, rendre une pièce incertaine
  ou modifier des propositions résiduelles.
- Elles entrent dans les index d'unicité `FuzzySafety`, y compris l'exclusion
  conditionnelle des comptabilisées distinctes. Un changement d'autorisation
  AUTO peut être légitime sans changement de compteur de règle.
- Elles alimentent identités, contributions, contrôles de cohérence et plans
  ODG. La trace existante compte **deux pièces préfixées ODG** parmi les ajouts :
  cette dépendance n'est donc pas seulement hypothétique.
- `build_piece_checks` ne met que les Envoyé SAGE dans ses groupes Atlas ; les
  ajouts n'y deviennent pas des contributions directes, mais le parcours source
  reste légèrement plus grand.

Comparaison des marqueurs finaux du 15 et du 22 décembre : propositions
14 808 → 14 808, SAGE 553 756 → 553 756, plans ODG 996 → 996 ; contrôles
340 033 → 341 106 (+1 073), historiques BAP 39 098 → 40 170 (+1 072).
Le nombre inchangé de propositions **ne prouve pas** l'égalité des preuves,
autorisations ou diagnostics ; aucun diff intégral des flux n'a été réalisé.

## 6. Historique Git et régressions

| Révision | Évolution | Incidence plausible ou démontrée |
|---|---|---|
| `951e10e`, 16/09 | Préfiltre, index et traces du moteur | Base historique déjà structurée/indexée |
| `2673a82`, 08/11 | Bijection Exact partagée | Recherche quadratique locale ancienne, pas introduite par 3B |
| `430735f`, 11/11 | Sécurité AUTO structurée sur inventaires entiers | Canonisation/indexation complètes, avant 3B |
| `c19f42f`, 11/11 | Recours BAP puis individuel dans le moteur | Parcours des sources entières ajouté après la cascade historique |
| `96b2299`, 11/11 et `fd4ecb5`, 12/11 | Seuils résiduels, concurrence/exceptions et contrôles | Explication de calculs supplémentaires historiques ; aucun seuil modifié ici |
| `fd505d0`, 08/12 | Plans ODG lors de l'export, spool SQLite privé | Coût après « Écriture », pas entre le préfiltre et les compteurs |
| `0e75116`, 15/12 | Complément descriptif JDD | Capture amont et décodages/validations à l'export |
| `0be6b69`, 22/12 | Cascade annuelle et trace détaillée dans attrs | **Régression de copies reproduite sur le code actuel** |

La comparaison Git de `0be6b69` avec son parent ne montre aucun changement de
`matching/`, `transformations/matching.py`, `multiples.py` ou `exporters/review.py`.
Les coûts historiques ne sont pas qualifiés de régressions récentes sans mesure
appariée. La composition des pièces, montants répétés et tailles des groupes
reste une autre explication possible des variations entre campagnes.

## 7. Mesures exécutées et limites des chronomètres

Python **3.12.0**, pandas **2.3.3**, environnement applicatif existant.
Microbenchmark : une ligne synthétique par groupe, clés complètes, même montant,
pièce et date ; seule la longueur de la liste de métadonnées varie. Les douze
champs de trace proviennent du petit CSV 3B, chargés comme chaînes. Les types ne
sont donc pas exactement les Timestamp/int de la trace native ; le mécanisme de
copie et sa structure sont représentatifs, pas une mesure du portefeuille réel.

| Groupes | Trace absente | Trace de 20 lignes | Trace de 1 821 lignes |
|---:|---:|---:|---:|
| 25 | 0,021 s | 0,038 s | 1,935 s |
| 50 | 0,017 s | 0,059 s | 3,639 s |
| 100 | 0,027 s | 0,106 s | 10,032 s |

Un passage par combinaison, sans maîtrise des caches ni de la charge machine :
ne pas interpréter le rapport 25/50/100 comme un exposant mesuré précisément.
Sur 100 groupes, le coût disparaissant avec cette seule métadonnée représente
environ 99,7 % du temps ; **ce n'est pas le gain global de génération**.
L'égalité des DataFrames métier est vérifiée à chaque taille après exclusion des
attrs de la comparaison. Le contrôle complémentaire de cinq lignes utilise
réellement `prepare_matching` puis `aggregate` et confirme la propagation.

Profil séparé de dix groupes : 6,124 s, dont `__finalize__` 6,077 s et `deepcopy`
6,072 s ; 3 369 368 appels récursifs à `deepcopy` (74 appels primitifs).
Ces durées **cumulatives se recouvrent** et ne s'additionnent pas. Le profilage
ralentit fortement ce cas Python ; utiliser le tableau non profilé pour les
comparaisons. L'ensemble du premier script a pris environ 22 s, profil inclus.

Lecture de l'en-tête et du mtime final des sorties existantes :

| Sortie | `generated_at` UTC | mtime UTC | Intervalle observé |
|---|---|---|---:|
| 22/12 | 00:51:18,148 | 00:59:51,065 | 512,917 s |
| 15/12 | 22:39:59,316 | 22:48:10,462 | 491,146 s |

L'en-tête est créé **après les index préparatoires d'export**. Ces intervalles
incluent le reste de l'émission, contrôles, ODG et éventuels déplacements ; ils
ne mesurent ni tout l'export ni le matching. Ils suggèrent un coût de sortie déjà
ancien, d'ordre comparable, sans établir une comparaison expérimentale.
L'heure de démarrage du matching et ses temps par règle ne sont pas disponibles.

Pièces locales : `.work_app/audit_matching_performance.py`,
`.work_app/audit-performance-moteur/measurements.json`, `aggregate-profile.txt`,
`check_metadata_flow.py` et `metadata-flow.json`. Les mesures agrégées sont
également conservées dans `audit-performance-moteur-mesures.json` auprès de ce rapport.

## 8. Journalisation proposée, non implémentée

Le silence vient de logs seulement autour de toute la fonction et de ses
compteurs finaux. La trace optionnelle décrit des décisions, pas des durées par
phase. Le calcul d'agrégation intervient avant la première itération des groupes.
Pendant l'export, les seuls points existants sont notamment le début du spool
ODG, chaque centaine de projets ODG et les contrôles finaux.

Ajouter à l'avenir des logs agrégés début/fin avec temps mural :

- Projection/préfiltre ; agrégation SAGE ; index SAGE ; agrégation Atlas.
- Cascade principale : groupes traités/total, lignes représentées, résultats et
  temps cumulé ; ne pas prétendre qu'Exact/fuzzy/BAP sont des phases globales
  identiques, car les premières règles sont entrelacées par groupe.
- Concurrence 1, préparation/réservations résiduelles, BAP, individuel,
  concurrence 2 et finalisation du résultat.
- Export : index préparatoires, inventaires Atlas/SAGE, spool et plans ODG,
  propositions, construction/émission des contrôles, fermeture/publication.

Pour les longues boucles : au plus un log toutes les 10–15 s, avec comptages
peu coûteux, total connu et phase ; chronométrage par règle accumulé puis résumé,
sans log par ligne ni recalcul de DataFrame à chaque message. Réserver les
durées CPU/RSS détaillées à une instrumentation ponctuelle.

## 9. Recommandations hiérarchisées

### A — Simples, sans incidence métier attendue

**P0 — Retirer la trace détaillée du DataFrame de travail après CSV**
(`main.run`, immédiatement après `load_atlas` et avant `transform_atlas`).
Conserver uniquement compteurs et chemin ; ne retirer ni les colonnes, ni les
attrs de qualité, ni la capture JDD. Le loader appelé directement conserve son
API actuelle. Gain local mesuré dans le tableau ; disparition du terme parasite
O(G × T × W) attendue, gain global restant à mesurer. Risque métier faible,
vérifier les consommateurs techniques de la trace et la non-mutation des entrées.

Tests minimaux : microagrégation avec/sans trace et égalité stricte des valeurs,
positions et ordres ; petite campagne normalisée par CLI, CSV inchangé,
propositions/preuves/contrôles identiques, complément JDD accepté. Comparer les
enregistrements hors horodatages et empreintes de transport dépendantes de ceux-ci,
sans neutraliser les signatures métier. Un second garde-fou possible serait
d'exclure cette métadonnée de la projection privée `prepare_matching` pour les
appels directs du moteur ; ne pas effacer globalement tous les attrs.

**P1 — Logs et chronomètres de phase** (`engine`, `review`, `residual`,
`odg_export`, `multiples`). Gain de diagnostic, pas de gain CPU démontré.
Tester seulement progression bornée et absence de modification des sorties.

### B — Optimisations nécessitant une non-régression ciblée

| Cible | Modification envisagée | Gain potentiel et risque | Vérifications minimales |
|---|---|---|---|
| `residual.final_matches`, `inventory_records`, `build_controls`, `review` | Réutiliser des projections canoniques/empreintes dans un périmètre borné ; réduire les colonnes sérialisées aux champs prouvés nécessaires | Réduction de plusieurs parcours O(A + S), non mesurée ; mémoire et perte de champs/occurrences possibles | Dates absentes, identités dupliquées, signe, précision, référence et exclusions ; preuves/signatures identiques |
| `odg_export.iter_plans` | Insertion par petits lots `executemany` et réutilisation prudente d'une préparation signée | Réduction d'appels Python/SQLite, non mesurée ; I/O et index restent présents | Plans, ordre source/rowid, signatures, réservations, mémoire bornée et nettoyage après erreur identiques |
| `FuzzySafety._distinct_accounted` | Index/cache local des preuves par pièce et montant | Peut réduire les parcours répétés de pièces denses ; non mesuré, risque de masquer un concurrent | Montants proches, doublons, même pièce/date, écritures distinctes ; AUTO refusées/conservées à l'identique |
| `exact_bijection` | Index trié par montant dans le groupe au lieu du scan complet | O(n²) local vers O(n log n + candidats), non mesuré ; prudence sur ambiguïtés | Répétitions, signe, tolérance limite, dates et références distinctes ; mêmes refus et associations |

Ne pas remplacer les contrôles complets par le seul SAGE préfiltré et ne pas
supprimer arbitrairement un des deux passages de concurrence. Ne pas modifier
seuils, priorités ou réservations pour accélérer.

### C — Structurelles, après clôture

Une représentation canonique commune entre moteur/export, pipeline par projet,
parallélisme ou stockage intermédiaire partagé nécessiteraient un travail sur
mémoire, ordre déterministe et réservations globales. Gains non chiffrés,
surface de régression importante : **hors correctif minimal**.

## 10. Plan minimal proposé pour validation

1. Autoriser séparément le correctif P0 ; garder le CSV et toutes les règles.
2. Vérifier la microcampagne et les quelques assertions de compatibilité décrites
   ci-dessus, sans suite complète ni portefeuille réel.
3. Ajouter les logs agrégés P1 si souhaité pour la prochaine génération autorisée.
4. Mesurer cette prochaine génération dans son usage normal. Ne sélectionner
   une optimisation B qu'après attribution des temps résiduels.
5. Rollback du correctif : rétablir le transport précédent de la métadonnée ;
   aucune migration ni modification d'une campagne existante ne serait requise.

## 11. Limites et arrêt

Le goulet de copies est démontré sur code nominal et données synthétiques ; sa
part exacte dans le traitement réel reste inconnue faute de profil par phase.
Les autres coûts sont des observations statiques, sauf les intervalles
en-tête/mtime des fichiers existants. Aucun ancien moteur n'a été exécuté, aucun
JSONL complet revalidé et aucun rapprochement relancé. La qualité des résultats
métiers réels n'a pas été réauditée.

**Audit terminé : aucune optimisation ni journalisation implémentée.**
