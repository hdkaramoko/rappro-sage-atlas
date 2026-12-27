# Finalisation des imports PostgreSQL — investigation du 26 décembre 2026

> **Recette complète validée le 27 décembre 2026.** Import SUCCESS, invariants
> conformes et idempotence vérifiée. Consulter le
> [rapport final](recette_finale_optimisations_imports_2026-12-27.md) pour les
> durées, preuves et conditions du GO DEV. La passation du 26/12 reste historique.

## Diagnostic et correctif

Référence : `5aac6f45c7b7c9dbb49a1df160f4febc5d69ce33`, identique au commit signalé
dans le prompt. Les investigations et modifications sont exclusivement locales.

Le second passage de `initialize_controls()` élimine les clés déjà matérialisées
dans `CampaignGlobalControl`. Le témoin réalise cette exclusion dans chaque
branche Sage/Atlas avec `NOT IN`, puis `UNION` et tri. À 4 Mio, le plan peut
remplacer le hachage du sous-plan par `Materialize`. Il parcourt alors à répétition
les clés stockées pour vérifier les sources. Ce mécanisme reproduit localement
un blocage avant la première clé ; il est cohérent avec le `FETCH FORWARD 100`
et les attentes `BuffileRead` rapportés. La cause exacte sur Onyxia reste une
inférence : aucune requête n'a été exécutée à distance.

Deux changements sont nécessaires ensemble :

1. Utiliser `NOT EXISTS` corrélé sur `(campaign_id, key)` dans chacune des deux
   branches. La contrainte unique correspondante et les index campagne/clé des
   inventaires existent déjà. `UNION`, ordre, filtre JSON, taille de lecture 100
   et lots d'écriture 500 sont conservés.
2. Actualiser les statistiques des contrôles **avant** de construire ce curseur,
   dans la connexion et la transaction d'import. L'ANALYZE final existant reste
   utile pour les consommateurs suivants mais arrive trop tard pour ce passage.
   Le helper existant conserve son seuil de 10 000 lignes, sa gestion des droits
   et son absence d'effet sur SQLite.

Avec les seules anti-jointures et des statistiques périmées, un SELECT analysé
peut être rapide alors que son curseur expire. Avec les seules statistiques,
le témoin `NOT IN` peut choisir la matérialisation à 4 Mio. Il ne faut retenir
aucune de ces corrections isolément à partir d'un EXPLAIN favorable.

Les clés concernées sont non nulles : `NOT IN` et `NOT EXISTS` ont ici la même
sémantique, y compris pour la chaîne vide. La corrélation inclut la campagne.
Les preuves déjà matérialisées restent exclues ; aucun recalcul ni remplacement
de leur contenu initial ou courant n'est ajouté.

Un troisième correctif concerne la sélection des inventaires de
`business_inputs()`, après reproduction sur les **données réelles** de recette.
Il est détaillé ci-dessous ; la petite fixture synthétique seule ne permettait
pas d'en démontrer l'intérêt.
Une quatrième réécriture élimine le même type de grand sous-plan `IN` dans la
sélection des décisions historiques intercampagnes, identifiée pendant la recette.

## Mesures ciblées

PostgreSQL 18.7, Docker local limité à 3 processeurs et 3 Gio, `shared_buffers`
128 Mio. Base dédiée `controls_bench`, port local 55455. Les tables, index et
contraintes proviennent des migrations réelles. Aucun réglage global du serveur
n'a été modifié.

Scénario : 400 000 clés de 64 caractères, 800 000 lignes Sage et 800 000 lignes
Atlas ; 360 000 contrôles insérés dans la transaction avant sélection. Atlas
contient des lignes absentes et des statuts autres que Comptabilisé. Les deux
branches se recouvrent et comportent des doublons. Résultat attendu : 40 000 clés
distinctes ordonnées. Les variantes partagent les mêmes lignes et le même état
initial. Trois répétitions, ordre des variantes alterné.
Les caches ne sont pas purgés ; l'égalité porte sur les données et l'état logique
de la transaction, et non sur un état physique identique du cache disque.

La volumétrie est synthétique et volontairement comparable à celle du fichier
fourni : 465 700 observations Atlas, 636 217 écritures Sage et 392 802 contrôles
moteur annoncés par son marqueur final. Elle ne reproduit pas toutes les
distributions de données métier ou de décisions historiques.

| Statistiques fraîches | Témoin NOT IN | Anti-jointures | Mesure |
| --- | ---: | ---: | --- |
| work_mem 4 Mio | > 15 s, 3 expirations | 4,68 s | Lecture complète du curseur, médiane |
| work_mem 32 Mio | 1,57 s | 1,79 s | Lecture complète du curseur, médiane |
| work_mem 64 Mio | 1,61 s | 1,80 s | Lecture complète du curseur, médiane |

À 4 Mio, le témoin expire avant de renvoyer la première clé. Sa durée complète
n'est pas connue : le gain est seulement borné inférieurement, à plus de 3,2 fois
sur ce scénario. Aucun gain sur l'import entier n'est déduit de ces chiffres.
À 32 et 64 Mio, il n'y a pas de gain de la réécriture sur cette sélection ; une
petite régression est mesurée. La correction vise la robustesse à faible mémoire.

Les signatures SHA-256 du flux ordonné de clés sont identiques entre toutes
les exécutions terminées :
`39d59920613e6bbc6f9f8c09ab69bac2a050ab1f953cfdba7126e57b029c1398`.

L'augmentation de `work_mem` est étudiée séparément, via `SET LOCAL` dans le banc.
Elle n'est pas imposée à l'application ou au serveur. Les anti-jointures peuvent
encore déborder sur disque à 4 Mio : le correctif supprime le sous-plan `NOT IN`
pathologique, il ne promet pas l'absence de fichiers temporaires.

### Plans et limites de mesure

- [Matrice statistiques périmées/fraîches et 4/32/64 Mio](global_controls_benchmark.json).
- [Plans SELECT et plans DECLARE CURSOR, statistiques fraîches](global_controls_cursor_benchmark.json).
- [Mesure directe du curseur à 4 Mio, sans EXPLAIN ANALYZE préalable](global_controls_cursor_stream_benchmark.json).

Les fichiers contiennent le SQL effectivement compilé par Django, ses paramètres,
les plans estimés et, quand la limite le permet, les plans `ANALYZE, BUFFERS,
SETTINGS`. Les expirations restent explicitement identifiées. Il n'existe pas de
plan d'exécution achevé pour une requête interrompue ; son plan estimé est fourni.

`EXPLAIN SELECT` et `EXPLAIN DECLARE ... CURSOR FOR` peuvent choisir des plans
différents. Les mesures de bout en bout utilisent donc réellement
`iterator(chunk_size=100)` dans une transaction. À 4 Mio, le curseur du témoin
présente des nœuds `Materialize`, celui du candidat des anti-jointures, dont une
anti-jointure par hachage. Les temps SQL execute existants ne couvraient pas
l'attente des FETCH : ils ne suffisent pas à localiser ce ralentissement.

## Second goulot : sélection des entrées métier par lot

Le [profil initial d'un lot réel de 100 clés](global_controls_real_batch_plans_before.json)
identifie la sélection de `business_inputs()` comme dominante : environ une
seconde côté client, dont environ 318 ms dans le plan SQL analysé. Le `OR`
entre les clés directes, les clés métier et les affectations reliées par des
jointures inverses fait parcourir une grande partie de la campagne à chaque
lot. Ce coût répété concerne notamment `source_controls`.

La correction sélectionne d'abord les **identifiants** par trois branches
indexables : clé de contrôle, clé métier issue des contributions, et lien vers
une affectation active. `UNION` déduplique ces identifiants en base ; la requête
extérieure ne charge que leurs inventaires, avec les mêmes corrections et
liens associés. Le `DISTINCT` extérieur est conservé. Aucun inventaire complet
n'est mis en mémoire et les calculs suivants restent identiques.

Les filtres sont strictement conservés, y compris les détails moins évidents :
le lien lui-même n'était pas filtré sur `active` lors de la sélection, et la
campagne de l'écriture affectée n'était pas filtrée dans cette branche. Ces
conditions ne sont pas ajoutées sous couvert d'optimisation ; les vérifications
métier existantes restent dans `business_inputs()`.

Le [benchmark de sélection métier](global_controls_business_selection_benchmark.json)
compare trois répétitions alternées sur les mêmes inventaires réels, uniquement
en lecture, avec `work_mem=4 Mio` :

| Lot réel de 100 clés | Avant, médiane | Après, médiane | Lignes retournées |
| --- | ---: | ---: | ---: |
| Sans clés métier supplémentaires | 383 ms | 17,2 ms | 116 |
| Avec 50 clés métier supplémentaires | 485 ms | 21,4 ms | 166 |

Le gain mesuré est d'environ **22 fois sur cette sélection**. Les lignes,
leur ordre, leurs données et relations ont les mêmes signatures avant/après.
Ce facteur n'est pas appliqué au temps total d'import. Les tests différentiels
vérifient également les doublons entre branches, les affectations multiples,
leurs annulations logiques, les liens inactifs, les absences, l'isolation des
campagnes et l'égalité des contrôles complets/signatures avec corrections et
liens manuels.

Le [profil du lot après correction](global_controls_real_batch_plans.json)
contient les nouveaux plans et métriques. Les inventaires de cette observation
sont ceux du staging privé ; les décisions humaines reprises ne sont pas encore
publiées. Le coût des contributions historiques est donc complété par la recette
et les tests métier, et non extrapolé de ce lot sans contributions.

## Décisions historiques : IN sous OR dans la reprise intercampagnes

La recette a également rencontré une requête longue après `source_controls`,
dans `intercampaign._sources()`. Elle sélectionnait les décisions antérieures
validées si elles étaient manuelles, ou si leur clé figurait parmi toutes les
observations courantes présentes hors statut Envoyé SAGE. Le grand `IN` sous
`OR` pouvait lui aussi être matérialisé à 4 Mio. Ce ralentissement est distinct
du second passage de `initialize_controls()`.

Le helper `_prior_review_candidates()` remplace seulement ce test d'appartenance
par `EXISTS`, indexé sur `(campaign, business_key)`. Il est partagé par le chemin
d'historique conservé et le chemin hérité. Une décision manuelle validée reste
candidate même si l'observation courante est absente ou encore Envoyé SAGE ;
les contrôles de droits, de fraîcheur, de capacité et de réexamen restent ensuite
inchangés.

Le [banc des clés historiques](global_controls_intercampaign_keys_benchmark.json)
utilise les mêmes données réelles et une transaction en lecture seule :

| Sélection des décisions antérieures | Avant | Après |
| --- | ---: | ---: |
| 4 Mio | expiration à la limite SQL de 5 s | 0,44 s |
| 64 Mio | 1,09 s | 0,37 s |

Les exécutions terminées retournent les mêmes **957 clés**, avec la même
signature SHA-256. L'exécution du témoin à 64 Mio permet de vérifier son résultat
complet sans attendre sa durée pathologique à 4 Mio. Il s'agit d'un essai ciblé
par variante, non d'une médiane répétée ; aucun facteur global d'accélération
n'en est déduit. Aucun réglage serveur n'est appliqué.

Les tests du filtre couvrent décisions manuelles et automatiques, validation
refusée, observation absente, autre campagne, statut courant et statut JSON null.
Les **20 tests PostgreSQL** de reprise et concurrence passent. Sur SQLite,
le nouveau filtre passe ; les quatre erreurs restantes de la suite de reprise
sont les écrans JSON déjà identifiés dans le témoin.

## Premier passage et traitements par lots

Le [banc métier de 5 000 clés](global_controls_phases_benchmark.json) utilise les
fonctions réelles avant/après, dont le témoin extrait du commit de référence.
Il contient pièces standard, ODS et ODG, et diffère la population ODG dédiée.
Chaque mesure est annulée ; la complétion repart des mêmes contrôles stockés.
Trois répétitions alternées vérifient l'égalité des JSON et signatures des
résultats persistés, sans inclure les identifiants techniques auto-incrémentés.

| Phase, fixture synthétique | Avant, médiane | Après, médiane |
| --- | ---: | ---: |
| source_controls, 3 750 clés calculées | 2,59 s | 2,64 s |
| global_controls, 1 250 clés restantes | 1,10 s | 1,54 s |

Ce petit scénario ne déclenche pas le plan pathologique. Il ne suffit pas à
démontrer le gain de la sélection métier à grande échelle. Il met en évidence le coût des lectures par lots,
des deux agrégations ODS, de `business_inputs()`, du calcul et des écritures.
Le premier passage compte 292 requêtes avant comme après, pour 38 lots de
lecture et 8 lots d'écriture. La complétion ajoute une lecture de comptage
PostgreSQL pour décider de l'ANALYZE, soit 114 requêtes contre 113.
Le surcoût sur ce petit scénario est conservé dans les résultats : aucune
accélération générale n'est revendiquée sur de petites campagnes.

Les contributions sont lues avec leurs relations ; les décisions photographiées
et les totaux de contributions sont récupérés par lot. `business_inputs()` lit
les corrections et liens manuels pour les clés concernées et les clés métier
des contributions. Aucun nouveau cache des décisions, allocations ou agrégats
ODS n'est introduit : ces données sont mutables. Cette fixture ne contient pas
de décisions humaines ; elle ne permet pas de quantifier leur coût à grande
échelle. Les tests fonctionnels et la recette sur copie historique complètent
ce point.

Le filtre JSON du statut Atlas est sous-estimé par le planificateur dans le banc.
Les index campagne/clé et campagne/périmètre ODS sont présents. Aucun nouvel
index JSON, index composite ou changement de taille de lot n'est retenu sans
mesure démontrant son intérêt. La sélection de `business_inputs()` est corrigée
sur la base du benchmark réel décrit plus haut.

## Instrumentation livrée

Les métriques existantes restent bornées : des compteurs et durées cumulées,
aucun SQL ou inventaire conservé dans les journaux. Les phases ajoutées couvrent :

- `global_control_residual_statistics` : comptage et actualisation avant complétion ;
- `global_control_deferred_selection` : sélection des clés ODG différées ;
- `global_control_key_selection` : consommation effective du flux de clés, FETCH inclus ;
- `global_control_source_reads` : lecture et décodage des sources du lot ;
- `global_control_ods_aggregations` : périmètres et comptages ODS ;
- `global_control_project_quality` : qualité des identités par projet, cache borné existant ;
- `global_control_contribution_reads` et `global_control_contribution_validation` ;
- `global_control_business_inputs` et `global_control_stored_reads` ;
- `global_control_calculation` : consolidation et résultats ODG ;
- `global_control_incomplete_counts` et `global_control_writes`.

Les compteurs indiquent les lots, clés traitées et contrôles écrits. Aucune phase
chronométrée ne reste ouverte pendant un `yield` vers le consommateur : les
écritures ne sont pas attribuées par erreur au calcul. Ces sous-phases sont
cumulées dans la métrique de l'import ; les parents existants `source_controls`
et `global_controls` conservent leurs propres durées.

## Garanties et validation

Aucune modification des modèles ou de la cascade ODG. Aucune migration Django
nécessaire : `makemigrations --check --dry-run` ne détecte aucun changement.
La publication reste atomique et les verrous, mécanismes de reprise, annulation
et idempotence ne sont pas modifiés. Les sources continuent d'être lues par lots.

Les nouveaux tests vérifient la complétion à travers plusieurs lots de lecture
et d'écriture, la préservation des données et versions existantes, l'isolation
des campagnes, les doublons Sage/Atlas, les statuts et absences, la chaîne vide,
l'idempotence, le rollback après écriture et la reprise avec signatures identiques.

Validation ciblée : **17 tests SQLite et 21 tests PostgreSQL réussis**, incluant
les tests existants de lots, métriques et statistiques transactionnelles. Le
contrôle Django ne signale pas de problème de configuration.

La suite élargie de 242 tests n'est pas entièrement verte. Les anomalies
indépendantes du correctif sont reproduites sur le commit de référence :

- PostgreSQL : 3 échecs et 3 erreurs, principalement budgets de requêtes et
  fixtures de compléments JDD invalides ; les 6 scénarios échouent aussi avec
  le code initial.
- SQLite : 5 échecs et 15 erreurs, avec 25 tests réservés à PostgreSQL ignorés ;
  mêmes anomalies dans les 235 tests historiques du témoin. Les erreurs incluent
  des recherches JSON `contains` non prises en charge sur des écrans existants.

Le premier lanceur de validation désactivait globalement les logs INFO, ce qui
faisait échouer à tort les assertions de journalisation de 2 tests SQLite et
3 tests PostgreSQL. Ce défaut du lanceur a été corrigé ; ces tests passent dans
les suites ciblées réexécutées. Les [résultats de validation](global_controls_validation.json)
conservent les exécutions et la comparaison des anomalies, sans les masquer.

La recette complète sur copie du 24 décembre a abouti le 27/12 : SUCCESS,
57 min 45 s, invariants exécutés conformes. Le rapport final ci-dessus fait foi
pour les mesures et l'avis GO DEV ; aucun déploiement n'a été exécuté.
Les nouveaux goulots observés sur données réelles ont motivé des reprises du
checkpoint complet de staging après validation isolée des corrections. Les
finalisations interrompues sont annulées ; les inventaires validés sont conservés.
La dernière tentative utilise l'ensemble des correctifs décrits dans ce rapport.

## Reproduction

Le conteneur local dédié utilise PostgreSQL 18, 3 Gio et 3 processeurs, le port
55455 lié à `127.0.0.1`, l'utilisateur/base `controls_bench` et le mot de passe
local jetable `benchmark_local_only`. Il est indépendant du compose utilisateur.

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe tools/benchmark_global_controls.py
app-suivi-reconciliation/.venv/Scripts/python.exe tools/benchmark_global_control_phases.py
```

Le premier outil applique les migrations à cette seule base dédiée ; les sources
synthétiques restent disponibles pour réinspection, les contrôles de mesure sont
annulés en fin de transaction. `--campaign-id` permet de réutiliser les sources.
Le second outil part d'une nouvelle campagne synthétique et annule chaque mesure.
La recette intégrale est réservée à une autre base, `controls_recipe_2412`,
restaurée depuis la sauvegarde locale du 24 décembre au soir.

Les outils `benchmark_business_input_selection.py` et `profile_global_control_batch.py`
utilisent uniquement cette copie locale, en lecture seule, après staging complet
des inventaires. `recipe_global_controls_import.py --resume` reprend le job de
recette interrompu ; `inspect_global_control_recipe.py` observe sa visibilité
depuis une connexion indépendante. Les empreintes des corrections, liens,
affectations et audits historiques sont contrôlées séparément par
`check_global_control_business_history.py before|after`.
