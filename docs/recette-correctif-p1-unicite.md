# P1 — Correction ciblée de l’unicité bidirectionnelle

## Résultat et correctif retenu

Le correctif supprime les faux concurrents démontrés, sans utiliser le BAP d’affichage comme motif suffisant d’exclusion.

**9 autorisations AUTO changent dans la campagne locale du 23/12/2026, toutes en `MATCH_WITHOUT_LABEL` : 1 ancienne AUTO aurait pu être maintenue et 8 nouvelles AUTO deviennent possibles.** Les neuf preuves ont été inspectées et les neuf décisions AUTO natives ont réussi dans une transaction annulée. Aucune réservation concurrente de ces preuves, aucune modification persistante ni perte de décision humaine.

Solution implémentée :

- Activer le mécanisme existant `distinct_accounted` pour `MATCH_WITHOUT_LABEL`, avec la même politique partagée par l’exporteur JSONL et Equinoxe.
- Exiger toujours une écriture Sage complète, unique dans le catalogue et distincte de celle visée, avec pièce, projet, exercice, tiers, date et montant compatibles.
- Refuser l’exclusion si les deux champs BAP sont contradictoires ou si le BAP connu contredit celui de la preuve Sage distincte.
- Classer un BAP contradictoire comme inconnu dans l’index de sécurité, pour qu’il reste potentiellement concurrent au lieu de disparaître dans un autre bloc.

**Aucun fallback systématique `sage_bap_number ← display_bap`.** Une différence de BAP, de date ou de libellé ne suffit pas à exclure une ligne. Les règles de capacité, propriété, montant, priorité humaine, export, reprise et P0 sont conservées.

## Investigation BAP et preuve distincte

### Provenance et fiabilité

L’exporteur `reconciliation/exporters/review.py` conserve la colonne Atlas `N° BAP (SAGE)` dans le JSONL d’inventaire. `reconciliation/campaigns.py:normalize_inventory`, dans l’application, la stocke sous `display_bap`. Les propositions de revue possèdent séparément `sage_bap_number`, issu de la même colonne source et projeté dans les sources de revue.

Le moteur ajoute `sage_bap_number` à ses populations de sécurité depuis cette colonne canonique. Equinoxe utilise les sources de revue pour les propositions, mais les données d’inventaire pour les comptabilisées : celles-ci portent généralement `display_bap`, et pas `sage_bap_number`. Cette asymétrie explique le bloc BAP inconnu du cas réel.

Comptage en lecture seule sur les comptabilisées présentes de `simulation_work`, campagne 3 :

| Présence du BAP dans l’inventaire | Nombre |
|---|---:|
| `display_bap` uniquement | 52 887 |
| `sage_bap_number` uniquement | 0 |
| Deux champs non vides | 0 |
| Dont champs contradictoires | 0 |
| Aucun des deux exploitable | 381 944 |
| Total | **434 831** |

Le champ d’affichage est donc une donnée source traçable, mais sa présence ne démontre ni l’unicité d’une écriture ni la disponibilité de sa capacité. L’absence de contradictions observées n’autorise pas à considérer ce risque impossible. Le correctif utilise ce champ uniquement comme **veto en cas de contradiction**, sans le promouvoir en preuve autonome. La normalisation réutilise `reconciliation_contract.text()` : Unicode, espaces et casse, sans suppression des zéros initiaux.

### Conditions de `distinct_accounted`

Le mécanisme existait pour `MATCH_FUZZY_HIGH` et, via `verify_bap_balance()`, pour `MATCH_BAP`. Il n’existait pas d’activation dans l’appel `MATCH_WITHOUT_LABEL`. Aucun commentaire examiné ne justifie une impossibilité métier propre à cette règle ; le choix conservateur était explicite dans la documentation du contrôle.

Une comptabilisée n’est exclue que lorsque son document et son montant désignent **une seule écriture Sage** du même projet et exercice. Cette écriture doit avoir une identité complète et une référence non dupliquée ; elle doit correspondre à la date et au tiers Atlas, et sa référence doit différer de la preuve cible. Les montants signés et la tolérance existante restent contrôlés.

Les numéros de ligne comptable et analytique participent à l’identité Sage stable existante. Plusieurs écritures compatibles dans une même pièce restent ambiguës ; le correctif ne choisit pas arbitrairement une ligne analytique. Une preuve absente, incomplète ou dupliquée reste bloquante. Une part Atlas ne correspondant pas à une écriture entière identifiable ne devient pas une preuve distincte par ce correctif. Les réservations et capacités sont contrôlées ensuite par les services natifs.

La contradiction BAP est maintenant conservatrice dans les règles partageant ce mécanisme. Aucun changement de résultat n’est observé parmi les autorisations éligibles des autres règles de la campagne mesurée.

### Cohérence moteur / Equinoxe

Les deux appelants de `FuzzySafety` utilisent désormais **la même constante `DISTINCT_ACCOUNTED_RULES`**. Aucun algorithme parallèle de comparaison n’a été créé ; ni l’identité Sage, ni la précision des montants, ni les seuils ne changent.

Des différences de population et de représentation BAP préexistaient : le moteur connaît le BAP canonique de toutes ses lignes, tandis que l’inventaire applicatif conserve ce BAP sous le champ d’affichage ; Equinoxe possède en plus les décisions humaines et les réservations locales. Le P1 n’est pas une refonte de ces représentations. Il apporte une preuve indépendante de cette asymétrie pour exclure les comptabilisées réellement distinctes. Les exportations synthétiques `MATCH_WITHOUT_LABEL` et `MATCH_FUZZY_HIGH`, puis les imports PostgreSQL, vérifient les deux côtés du contrat.

## Comparaison avant / après

Sources : inventaires et photographies de la copie locale `simulation_work`, campagne publiée 3, cible opérationnelle du **23 décembre 2026**, nom interne `Rapprochement 2026 — 2026-12-22`. Référence du contrôle avant correctif : révision Git `9eac73d`.

Le précontrôle natif `automatic_blockers()` a été exécuté deux fois dans une transaction PostgreSQL **READ ONLY**, sans rejouer le JSONL : 61,66 s avant, 58,52 s après. Le renforcement final du classement des BAP contradictoires ne change pas cette population : les inventaires comptabilisés n’ont aucun double champ non vide, et les sources de revue n’exposent pas de `display_bap` contradictoire.

Pour compter les autorisations modifiées, les résultats sont filtrés sur les métadonnées AUTO effectivement émises dans le JSONL et sur la priorité humaine : une décision MANUAL de version supérieure à zéro ne devient jamais candidate à un remplacement AUTO.

| Mesure | Avant | Après |
|---|---:|---:|
| Autorisations `MATCH_WITHOUT_LABEL` passant ce précontrôle, hors décisions humaines prioritaires | 590 | **599** |
| Refus de cette même population pour non-unicité | 9 | **0** |
| Autorisations dont le résultat change | — | **9** |
| Réexamen d’une ancienne AUTO évitable | — | **1** |
| Nouvelles AUTO potentielles parmi ces lignes | — | **8** |
| Changements d’autorisation dans les autres types de match | — | **0** |
| Conflits de propriété sur les neuf preuves cibles | — | **0** |
| Décisions AUTO natives des neuf cas essayées en rollback | — | **9 réussies** |

Les huit nouvelles lignes sont `DRAFT` sans décision humaine enregistrée (version zéro), malgré l’étiquette d’origine par défaut `MANUAL`. Elles ne doivent pas être confondues avec des brouillons ou validations réellement enregistrés par un utilisateur.

Le compteur brut de motifs de `automatic_blockers()` passe de 3 736 à 3 721. Ce compteur n’est pas un nombre d’autovalidations : il couvre aussi des lignes exclues par les métadonnées/priorités et les contrôles d’autres parcours. **Seuls les neuf changements d’autorisation éligibles ci-dessus sont retenus comme impact métier.** Les résolutions collectives ne sont pas assimilées à ces décisions individuelles.

Aucun nouveau refus n’est constaté dans la population éligible. Les deux refus de non-unicité `MATCH_FUZZY_REVIEW` persistent ; le P1 ne cherche pas à supprimer toutes les ambiguïtés. Les 74 `CARRY_PENDING` de la simulation précédente ne sont pas comptés comme des gains P1.

### Liste et examen des neuf changements

Liste exploitable : [recette-correctif-p1-unicite-changements.csv](recette-correctif-p1-unicite-changements.csv).

| Projet / Atlas | Preuve cible | Comptabilisées exclues : Atlas / pièce distincte |
|---|---|---|
| `20GDH0C171 / 1892991` | `CIF0126102885` | `1484392 / FAF0126031210` |
| `23REX0C071 / 1587622` | `GNN0126020044` | `1853890 / FAF0126090937` ; `1728409 / FAF0126060175` |
| `24EDI0C002 / 1856914` | `CIF0126092521` | `1867028 / FAF0126090873` |
| `25EDI0C089 / 1915799` | `CIF0126113102` | `1879000 / FAF0126100798` ; `1869839 / FAF0126091428` ; `1867131 / FAF0126091347` |
| `25EDI0C089 / 1969962` | `FAF0126120671` | `1919230 / FAF0126110370` |
| `23EDI0C190 / 1969829` | `FAF0126120663` | `1921583 / FAF0126111004` ; `1823652 / FAF0126080932` ; `1735818 / NDF0126060705` |
| `24DDU0C011 / 1975304` | `NDF0126120221` | `1903683 / NDF0126110133` |
| `22GOV0C192 / 1993912` | `LBF0126120151` | `1595283 / FAF0126021425` ; `1595278 / FAF0126021416` |
| `22GOV0C192 / 1993941` | `LBF0126120152` | `1595271 / FAF0126021414` ; `1595250 / FAF0126021403` ; `1595263 / FAF0126021399` |

Pour chaque exclusion, le catalogue natif fournit une preuve distincte complète et unique, avec date/tiers/montant compatibles et BAP non contradictoire. Pour chacune des neuf preuves cibles : **zéro contribution d’une autre ligne, zéro allocation manuelle active**, puis une décision AUTO native réussie. Les neuf décisions ont été essayées dans la même transaction, ce qui vérifie aussi qu’elles ne se disputent pas leur capacité lors de leur traitement conjoint.

Les décisions humaines existantes sont comparées avant/après et restent inchangées. Après rollback, les états, versions, signatures et origines des neuf lignes sont identiques à leur état initial. Aucun de ces résultats de recette n’a été conservé dans la campagne de référence.

### Cas `1892991` et second cas obsolète

Pour `1892991`, la preuve cible reste `CIF0126102885`, 19/10/2026, journal `ACHCI`, ligne comptable 2 / analytique 1, 13 652,80 EUR. La comptabilisée `1484392` désigne la preuve complète et distincte `FAF0126031210`, 24/03/2026, BAP `BAPPJT251206691`. Son exclusion ne repose pas sur la seule différence de BAP. L’unicité est rétablie avec les sources inchangées ; la décision AUTO native réussit en rollback. C’est **le réexamen évitable d’une ancienne AUTO**.

Pour `22SAN0C209 / 1711341`, le JSONL courant ne porte **aucune métadonnée d’autorisation automatique**. Le correctif ne l’invente pas et ne réactive pas cette décision. Son réexamen reste nécessaire ; il n’appartient pas aux neuf deltas.

## Fichiers et vérifications

Fichiers de production modifiés :

- `reconciliation_contract/fuzzy_safety.py` : politique partagée, classement conservateur des BAP contradictoires, veto BAP sur la preuve distincte.
- `reconciliation/exporters/review.py` : activation de cette politique pour l’export moteur.
- `app-suivi-reconciliation/reconciliation/auto_validation.py` : même activation côté application.

Tests et outils ajoutés/modifiés :

- `tests/test_fuzzy_safety.py` : export Sans libellé/Libellé proche et cas de preuve/BAP/concurrence.
- `app-suivi-reconciliation/reconciliation/test_without_label_distinct.py` : imports synthétiques PostgreSQL, reprise, priorité humaine, preuve partagée/incomplète et concurrence réelle.
- `tools/recette_unicite_p1.py` : comparaison native en lecture seule et CSV.
- `tools/recette_unicite_p1_cases.py` : inspection des deltas et décisions natives annulées.
- `tools/recette_unicite_p1_tests.py` : runner PostgreSQL ciblé sur le schéma local existant.
- Le présent rapport et son CSV.

| Vérification finale | Résultat | Durée |
|---|---|---:|
| Contrat partagé + exports, sélection pytest `distinct or competitor_requires` | **15 réussis**, 23 non sélectionnés | 8,95 s |
| PostgreSQL P1 : cinq tests, avec petits imports et cas de preuve insuffisante/partagée | **5 réussis** | 4,53 s |
| Recette P0 existante : révision, export, capacité/propriété, multiligne, `CARRY_PENDING`, rejeu HTTP | **10 réussis** | 12,52 s |
| Inspection et décisions natives des neuf cas réels | **9 réussies**, rollback vérifié | 23,11 s |

Les tests PostgreSQL synthétiques utilisent `audit_reexamen_tests`, port local 55453, et les transactions annulées du framework. Les essais réels utilisent exclusivement `simulation_work`, avec rollback explicite. Ni production, ni import volumineux, ni suite complète, ni benchmark lourd. Les premières exécutions ont seulement nécessité d’ajuster l’ordre des enregistrements de la nouvelle fixture au contrat d’import existant.

Résultats détaillés locaux : `.work_app/recette-unicite-p1/impact.json`, `cases.json`, `postgres-tests.json`, et journaux `.work_app/recette-unicite-p1-*.log`. Les données métier détaillées restent locales. Les sources de référence et le correctif P0 ne sont pas modifiés.

## Campagne publiée, prochaines campagnes et déploiement

| Action | Campagne actuellement publiée | Prochaines campagnes |
|---|---|---|
| Déploiement seul | Modifie les contrôles lors de leur prochain appel ; **ne réactive aucune décision obsolète automatiquement**. P0 reste utilisable pour une révision humaine. | Les nouveaux appels au moteur et à l’application utilisent la politique corrigée. |
| Migration Django | **Aucune** : aucun modèle ni schéma modifié. | Aucune spécifique à ce correctif. |
| Régénération JSONL | **Non nécessaire pour les neuf cas mesurés**, dont les autorisations figurent déjà dans le JSONL. | Génération normale avec le moteur corrigé, pour bénéficier de sa politique d’autorisation. |
| Nouvel import | **Non nécessaire** pour traiter ces neuf cas. | Import normal de la prochaine campagne. |
| Recalcul AUTO | Nécessaire uniquement si l’on veut réactiver/créer les AUTO des neuf cas dans la campagne publiée, plutôt que les traiter humainement avec P0. **Non exécuté de façon persistante ni livré comme automatisme.** | Réévaluation dans le processus normal d’import. |

Un recalcul ciblé futur doit être une opération explicite, d’abord simulée, portant sur une liste revue de lignes et une campagne/hash attendus. Il doit reprendre les verrous et services métier natifs, revérifier les métadonnées AUTO, les sources et versions, recalculer les blocages, puis les réservations et capacités dans la transaction. Toute décision humaine de version non nulle, même enregistrée après l’import, doit être exclue. Les changements doivent produire les événements et photographies ordinaires ; une seconde exécution ne doit pas créer de nouvelle décision déjà courante. Aucun `UPDATE` direct des états/signatures, aucun recalcul au démarrage.

Cette procédure de recalcul de production **n’est pas implémentée ni exécutée dans ce correctif**. Le service `decide(_automatic=True)` a été exercé uniquement après vérification des précontrôles dans la recette annulée ; il ne constitue pas, à lui seul, une commande de recalcul sécurisée.

Déploiement proposé : livrer ensemble le contrat partagé, le moteur et l’application en DEV puis PREPROD ; contrôler le cas réel, un vrai concurrent, la priorité humaine et le P0 ; déployer les mêmes versions en PROD sans manipulation de données. Une éventuelle réévaluation de la campagne publiée reste une opération distincte, justifiée et contrôlée.

## Limites et risques résiduels

- Les neuf changements sont exhaustifs **parmi les autorisations présentes et éligibles de la copie locale mesurée**. Ils ne constituent pas une estimation exhaustive d’un futur JSONL régénéré : aucune autorisation absente du fichier courant n’a été inventée.
- Les copies ne reflètent pas d’éventuelles décisions humaines enregistrées ensuite sur la production distante ; tout traitement ultérieur doit relire l’état courant et préserver ces décisions.
- Le BAP d’affichage n’est pas utilisé seul pour réduire une population concurrente. Son utilisation comme partition canonique générale reste hors périmètre et demanderait une étude supplémentaire.
- Les preuves manquantes, identités dupliquées, contradictions et capacités insuffisantes restent bloquantes. La validité comptable externe d’un document absent/modifié depuis l’extraction ne peut pas être certifiée par cette photographie : une nouvelle extraction doit alimenter les contrôles lorsqu’elle est nécessaire.
- Le choix de maintenir le P0 et de ne pas réactiver les décisions existantes implique que la file actuelle ne disparaît pas après le seul déploiement. C’est intentionnel : l’historique et les décisions utilisateurs sont préservés.
