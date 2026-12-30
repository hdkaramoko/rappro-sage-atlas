# Recette du correctif de restitution du JDD corrigé — Lots A, B et C

Mise à jour le 30 décembre 2026. **Lots A, B et C implémentés et vérifiés. Aucun déploiement, migration, commit ou push.** Les sections 1 à 6 conservent la recette du lot A ; les sections 7 à 13 conservent les résultats du lot B. Les sections 14 à 21 présentent le lot C et la recette finale recentrée selon la dernière instruction utilisateur.

## 1. Résultat et périmètre

Le JDD restitue désormais les contributions générées incluses comme **Comptabilisé**, avec leur montant individuel en Q et R, leur date comptable et leur pièce SAGE. Une contribution REVIEW toujours incluse conserve ces informations et son signal interne `review_required`.

Pour une ligne dont le statut final est **Envoyé SAGE**, N/date, O/pièce, R/charge SAGE et S/écart comptable sont vides, même lorsque R valait zéro. Q, les corrections persistées, les commentaires et les sources sont conservés. Une ligne source Envoyé devenue Comptabilisé par une décision effective garde ses références.

Les Comptabilisés incomplets sans régularisation conservent leurs données et diagnostics. Aucune pièce, date, charge ou affectation n’est inventée ; les doublons et les corrections explicites à zéro restent applicables.

Le lot A seul ne traitait pas le défaut monétaire référence du lien/parts affectées. Celui-ci est désormais corrigé par le **lot B**, décrit à partir de la section 7. Le test de l'ancien blocage a été adapté à la restitution d'une part admissible prouvée, avec des tests distincts conservant le refus des incohérences réelles.

## 2. Modifications réalisées

| Fichier | Modification |
| --- | --- |
| [corrected_jdd.py](app-suivi-reconciliation/reconciliation/corrected_jdd.py) | `_generated_row()` renseigne M/N/O/Q/R à partir de la contribution et de l’entrée courantes ; `_atlas_row()` nettoie N/O/R/S uniquement après résolution du statut final |
| [test_corrected_jdd.py](app-suivi-reconciliation/reconciliation/test_corrected_jdd.py) | Adaptation des assertions de l’ancien affichage, contrôle des sources et corrections inchangées, zéro distinct de vide, doublons/incomplets, ACTIVE/REVIEW, non-écriture et statut final |
| [test_financial_actions.py](app-suivi-reconciliation/reconciliation/test_financial_actions.py) | Le scénario financier existant à deux lignes vérifie les montants individuels 100/50 en Q et R, et non le total 150 répété |

Le filtre existant des générées reste inchangé : contribution incluse, ligne active, hors DELETED/REPLACED/SUSPENDED. Les contrôles existants de campagne, projet, exercice, référence et éligibilité SAGE sont conservés. Aucun recalcul/synchronisation de génération n’est ajouté pendant l’export.

Le compteur des corrections explicites à zéro est déterminé avant le nettoyage des cellules Envoyé : masquer R ne supprime pas la décision ni son suivi. Une correction R n’est pas transformée en correction Q. Les arrondis Excel existants au centime et les calculs Decimal sont inchangés.

Le service de lecture commun et la résolution des liens manuels n’étaient pas modifiés par le lot A ; ils sont traités ci-dessous par B. Le miroir producteur de confirmation reste réservé à C.

## 3. Tests unitaires et fonctionnels réellement exécutés

Même sélection de sept modules sur deux moteurs locaux :

```text
reconciliation.test_corrected_jdd
reconciliation.test_corrected_jdd_excel
reconciliation.test_financial_actions
reconciliation.test_salary_focus
reconciliation.test_jdd_export_http
reconciliation.test_export_async
reconciliation.test_export_progress_cancel
```

| Exécution | Résultat | Durée de la suite |
| --- | --- | ---: |
| SQLite, base de test en mémoire | 99 tests recensés, OK ; 10 scénarios PostgreSQL ignorés | 32,826 s |
| PostgreSQL local, base de test dédiée `test_lot_a_restitution_recette` | **99 tests, OK, aucun ignoré** | 91,978 s |

La base de test PostgreSQL est créée et détruite par Django ; ce n’est ni `audit_export` ni la production. La suite couvre aussi la livraison HTTP/XLSX et la non-régression des exports asynchrones, dont les tests de verrouillage/concurrence propres à PostgreSQL. Aucun code de worker ou d’infrastructure n’est modifié.

Les scénarios de reconstruction couvrent notamment : Envoyé sans affectation, indices comptables source résiduels dont R=0, rejet/révocation/obsolescence de revue, passage effectif à Comptabilisé, correction de Q ou R, incomplet non résolu, doublon/zéro explicite, génération négative exacte, contribution modifiée puis REVIEW encore incluse, suppression de génération, plusieurs pièces et confirmation collective.

Les assertions qui exigeaient auparavant des informations SAGE sur un Envoyé final ou M vide pour une générée ont été adaptées à la nouvelle règle. Les contrôles de conservation des données correspondantes ont été maintenus ou renforcés.

Journaux : [SQLite](output/recette-fiabilisation-jdd-tests-lot-a.log), [PostgreSQL](output/recette-fiabilisation-jdd/lot-a/tests-postgresql.log).

## 4. Recette ciblée sur l’original du 29 décembre

Source : copie locale restaurée du dump original `data/temp/rappro_sage_atlas_prod_audit_export_29122026.dump`, base **audit_export**, campagne **5**, `127.0.0.1:55459`. La copie corrigée `export_urgent` n’est pas utilisée pour ce contrôle.

La recette autonome impose `default_transaction_read_only=on`, puis `REPEATABLE READ, READ ONLY`, et vérifie ce mode côté PostgreSQL. Elle utilise les identités de l’audit exhaustif antérieur pour contrôler les 81 Envoyés et les 78 incomplets, puis sélectionne les 984 générées actuellement incluses. Elle appelle les constructeurs natifs `_atlas_row()` / `_generated_row()` avec `DecisionBatch`, puis le writer XLSX natif. Elle n’exécute pas de service de correction ou de recalcul métier.

| Indicateur | Avant, audit | Après, contrôle ciblé exécuté |
| --- | ---: | ---: |
| Générées incluses contrôlées | 984 | 984 |
| Générées sans statut | 984 | **0** |
| Générées sans charge projet | 984 | **0** |
| Générées sans pièce/date du fait de REVIEW | 3 | **0** |
| Montant total des contributions générées | 790 474,13 € | **790 474,13 €** en Q et en R |
| Envoyés concernés avec informations SAGE résiduelles | 81 | **0 sur les 81 contrôlés** |
| Valeurs résiduelles de R retirées de ces Envoyés | 1 012 487,43 € | **1 012 487,43 €**, uniquement dans la restitution |
| Comptabilisés incomplets non régularisés | 78 | **78 préservés** |
| Modifications des données contrôlées par l’export | — | **0** |
| Corrections AMOUNT techniques créées | — | **0** |

Les trois REVIEW **816 / 23EDI0C377 / 4 500,00**, **532 / 23EDI0C378 / 22 155,00**, **486 / 25EDI0C033 / 45,18** ont toutes M/N/O/Q/R renseignés et `review_required=True`. Les quatre doublons neutralisés et les deux corrections explicites à zéro restent inclus dans la liste des incomplets conservés, sans réactivation ni référence fictive.

### Fichier produit

[XLSX de contrôle ciblé du lot A](output/recette-fiabilisation-jdd/exports/lot-A_controle-cible_29122026.xlsx) : **1 143 lignes de données, 31 colonnes**, structure et writer natifs. Le classeur a été rouvert et ses lignes rapprochées des valeurs attendues, avec vérification de M, Q et R au centime et épuisement simultané des deux flux.

**Ce fichier est un contrôle ciblé, pas l’export complet ni l’export matrice.** Il contient 984 générées + 81 Envoyés + 78 incomplets. Les exports complets des deux sauvegardes et la recette des six observations monétaires restent à réaliser avec le lot B ; aucun contournement du blocage natif n’a été ajouté pour les produire.

La recette ciblée dure **2,01 s**, avec **7 requêtes** dans la phase de lecture/construction instrumentée. Ce nombre exclut les lectures de préparation et d’empreintes avant/après. Le temps global de cette petite recette n’est pas un benchmark d’export complet ; la mémoire maximale et les performances de campagne complète ne sont pas mesurées à ce stade. Le correctif n’introduit aucun nouvel accès en base dans les constructeurs de ligne.

### Conservation

Les empreintes avant/après sont identiques pour les sources et corrections des 159 inventaires contrôlés, les contributions générées et leurs sources SAGE, les allocations manuelles de ce périmètre, les actions d’inventaire, les événements de revue concernés et les événements des générées. La transaction PostgreSQL en lecture seule interdit en outre une écriture métier, y compris hors de ce périmètre de comparaison. Aucune requête INSERT/UPDATE/DELETE n’est observée dans la phase instrumentée.

Les deux anciens XLSX urgents conservent leurs empreintes. Parmi les 529 fichiers applicatifs du manifeste précédent, seuls les trois fichiers annoncés ont changé ; les **526 autres sont inchangés**. Les modifications préexistantes des outils et les rapports antérieurs sont conservés.

Preuves :

- [Résultats et empreintes avant/après](output/recette-fiabilisation-jdd/lot-a/resultats.json).
- [Détail des 1 143 lignes contrôlées](output/recette-fiabilisation-jdd/lot-a/comparaisons.json).
- [Journal de recette](output/recette-fiabilisation-jdd/lot-a/execution.log).
- [Script autonome de recette](output/recette-fiabilisation-jdd/lot-a/recette_lot_a.py).
- [Conservation du périmètre applicatif et des anciens exports](output/recette-fiabilisation-jdd/lot-a/conservation-code-et-anciens-exports.json).

## 5. Vérifications techniques finales

Configuration Django exclusivement locale `config.import_test_settings` :

| Commande | Résultat |
| --- | --- |
| `python manage.py check` | Aucun problème |
| `python manage.py makemigrations --check --dry-run` | `No changes detected` |
| `python manage.py migrate --plan` | Plan consulté sur configuration de test SQLite vierge ; migrations existantes listées, aucune appliquée |
| `git diff --check` | Conforme |
| `git diff --stat` et revue des fichiers | Trois fichiers applicatifs/test concernés ; changements préexistants des outils distingués |

Les journaux des trois commandes Django sont dans `output/recette-fiabilisation-jdd/lot-a/`. Aucun nouveau modèle, champ ou fichier de migration n’est créé. Aucun rafraîchissement du cadrage matérialisé n’est nécessaire pour ces seules modifications de restitution ; l’évaluation ciblée requise pour le lot B reste distincte.

## 6. Limites, suite et retour arrière

À la fin de la phase A, les quatre exports complets, la lecture commune et la recette des décisions monétaires n’étaient pas encore réalisés. La phase B ci-dessous les complète. Le changement du miroir producteur reste réservé à C ; aucun rejeu massif de confirmations n’est effectué.

La phase A conservait les trois blocages monétaires par original ; B les résout sans réécriture. Les diagnostics réels du cadrage, les incomplets et les représentations existantes de références multiples restent conservés. Aucune nouvelle validation ni nouvelle restriction d’export pour les incomplets n’est introduite.

**Déploiement : non réalisé.** La recette intégrée DEV/PREPROD/PROD, le rafraîchissement éventuellement nécessaire du cadrage pour B et la validation préalable au déploiement seront documentés à la fin du périmètre autorisé. Aucun worker, stockage, plafond opérationnel ou manifeste Kubernetes n’a changé.

Retour arrière du lot A : retirer uniquement le diff annoncé de `corrected_jdd.py` et ses adaptations de tests, en préservant les autres travaux. Aucun rollback de données ou de migration n’est requis. Les XLSX déjà produits sont des artefacts indépendants ; un retour arrière du code ne les réécrit pas.

## 7. Lot B — mécanisme commun de lecture

**Les six observations historiques sont restituées sans correction AMOUNT technique et sans modification des liens, des affectations ou des décisions.** La référence de rapprochement est conservée ; le montant SAGE effectif est la somme exacte des parts confirmées, après vérification de leur effectivité.

Le nouveau module [decision_effects.py](app-suivi-reconciliation/reconciliation/decision_effects.py) contient un noyau de lecture ciblé :

- `manual_effect()` distingue `reference`, `sage_amount` et allocations ; il vérifie activité/version/référence, présence et unicité des parts, campagne/projet/exercice, éligibilité, signes, montants et admissibilité selon la tolérance existante ;
- `verify_manual_projection()` vérifie reprise pendante, capacités cumulées, provenance courante/version du lien, plafonds du groupe et, pour les Envoyés confirmés, les montants individuels et `entry_amounts` ;
- `accounted_effective_amount()` réutilise cet effet pour l’attendu individuel du cadrage, sans faire disparaître la référence source lorsqu’un lien n’est plus interprétable ;
- `displayed_review()` utilise le même lecteur prouvé pour les détails de revue et d’inventaire. Une preuve incohérente produit un diagnostic et aucun montant affecté fictif.

`business_calculation.business_inputs()` réutilise le noyau d’admission, au lieu de sa propre formule référence/parts. `DecisionBatch` conserve les chargements par lots ; les seuls groupes contenant des liens actifs sont relus via `campaign_controls()`, sans persistance, puis comparés au contenu du cadrage stocké. Les autres revues conservent leur mécanisme de preuve existant. Les constructeurs de ligne restent sans requête SQL individuelle.

`EntryCapacityBatch`, dans [partial_allocation.py](app-suivi-reconciliation/reconciliation/partial_allocation.py), charge les réservations une fois par lot et fournit `available()` sans lecture SQL. La confirmation `entry_balances()` délègue à ce même mécanisme : parts manuelles actives, générations actives, contributions moteur courantes et sources Comptabilisé sans allocation restent réservées selon les mêmes règles. La décision remplacée est exclue par propriétaire, et non en libérant les parts concurrentes. Le plafond de groupe reste un contrôle distinct.

Il ne s’agit pas de remplacer l’égalité référence/parts par une tolérance générale. L’admission conserve sa tolérance ; **l’effet SAGE est exactement la somme des parts**, contrôlée aussi contre la projection individuelle lorsqu’elle existe.

### Compatibilité des miroirs historiques

Un miroir manuel n’est reconnu que par son lien explicite et sa photographie courante compatible : identités et versions, état VALIDATED, signature courante, valeurs/version de revue, correction, référence et allocations portables doivent correspondre. Son ancien montant peut représenter la référence ou déjà l’effet SAGE. Une autre valeur indépendante ne reçoit pas cette priorité.

La lecture peut donc restituer 362,25 € à partir d’un miroir historique à 362,26 €, sans modifier ce miroir. Les corrections explicites AMOUNT/SIGN_ERROR/DUPLICATE conservent leurs effets et leur champ d’application. Le cas 1596616 déjà corrigé dans l’original du 29 demeure inchangé.

Q continue de provenir de la source exacte ou de la correction explicitement applicable à Q. Le noyau n’égalise jamais Q et R. `retained_amount()` et `comparison_amount()` ne sont pas modifiés. Les informations de référence, charge projet, charge SAGE, statut, références/date, commentaire, signal de réexamen et origine restent distinguées entre l’effet, la ligne reconstruite et sa preuve de campagne.

Les archives de décisions restent des photographies : aucune réécriture des valeurs historiques pour leur donner l’apparence de nouvelles validations. Les auteurs, dates et origines sont conservés.

## 8. Fichiers du lot B

Les fichiers suivants complètent le lot A ; les chemins sont relatifs à `app-suivi-reconciliation/`.

| Fichier | Rôle et portée |
| --- | --- |
| `reconciliation/decision_effects.py` — nouveau | Noyau de lecture et contrôles, aucune écriture |
| `reconciliation/partial_allocation.py` | Capacités communes chargées par lots ; mêmes réservations de confirmation |
| `reconciliation/business_calculation.py` | Admission commune dans la projection existante |
| `reconciliation/accounting.py` | Attendu individuel fondé sur les parts admissibles ; une lecture groupée des allocations par projet |
| `reconciliation/corrected_jdd.py` | Preuves fraîches ciblées, contrôle du miroir portable, R effectif et montant comparable cohérent ; règles A conservées |
| `reconciliation/review_views.py`, `business_views.py` | Montant affecté affiché par la lecture commune sur le détail autorisé |
| `templates/components/individual_review.html`, `templates/reconciliation/inventory_detail_content.html` | Diagnostic de lecture si la preuve est insuffisante |
| `reconciliation/test_decision_effects.py` — nouveau | Références/parts distinctes, précision, refus, non-écriture, affichage et attendu comptable |
| `reconciliation/test_corrected_jdd.py` | Ancien test d’arbitrage adapté, sans supprimer les refus légitimes |
| `reconciliation/test_jdd_export_http.py` | Réponse XLSX 200 pour la part admissible ; 409 et montants structurés conservés pour une part réellement incohérente |
| `reconciliation/test_business_concurrency.py` | Fixture de la dépense clonée remise au contrat JDD/source_amounts actuel, pour exécuter réellement le conflit concurrent |

Le miroir producteur `business.py::_mirror_link()`, les modèles, les migrations, les limites opérationnelles, les workers, le stockage et les manifests de déploiement ne sont pas modifiés. Le lot C reste à réaliser après autorisation. Les modifications préexistantes des outils d’audit sont conservées.

## 9. Comparaison exhaustive des décisions sur les deux originaux

Bases `audit_export` originales restaurées, campagne 4 sur le port local 55458 et campagne 5 sur 55459. Aucune utilisation de `export_urgent` pour cette recette. Connexions forcées en lecture seule.

| Mesure | 28 décembre | 29 décembre |
| --- | ---: | ---: |
| Porteurs de décisions/corrections/liens comparés à l’audit précédent | 17 412 | 17 367 |
| Porteurs sans ancien blocage, effets identiques | **17 409** | **17 364** |
| Anciens blocages monétaires résolus | **3/3** | **3/3** |
| Liens cohérents conservés | 226 | 453 |
| Décisions natives effectives hors liens conservées | 14 469 | 14 699 |

Le nombre des porteurs inchangés comprend aussi les revues non effectives : il ne faut pas le présenter comme autant de validations. La comparaison porte sur les montants attribués et les montants résolus lorsqu’ils existent, en conservant les absences de décision.

| Original | Projet / Id Atlas | Q Excel | R Excel | Référence du lien conservée |
| --- | --- | ---: | ---: | ---: |
| 28 | 22GEF0C204 / 1596616 | 362,26 | **362,25** | 362,26 |
| 28 | 23SANIC888 / 1770777 | 209,19 | **209,20** | 209,19 |
| 28 | 24DOP0C284 / 1616878 | 11,43 | **11,44** | 11,43 |
| 29 | 23DDU0C023 / 1869567 | 429,45 | **429,45** | 429,44 |
| 29 | 23SANIC888 / 1770777 | 209,19 | **209,20** | 209,19 |
| 29 | 24DOP0C284 / 1616878 | 11,43 | **11,44** | 11,43 |

Q exact 429,445 devient 429,45 dans Excel selon l’arrondi existant ; cela ne change pas la référence canonique 429,44. Les pièces et dates attendues sont conservées : GNF0126021446/2026-02-23, GNN0126070507/2026-07-20, CIF0126030660/2026-03-09 et CDF0126091472/2026-09-30.

Preuves : [comparaison du 28](output/recette-fiabilisation-jdd/lot-b/verification-decisions-28122026.json), [comparaison du 29](output/recette-fiabilisation-jdd/lot-b/verification-decisions-29122026.json).

## 10. Les quatre exports XLSX natifs réellement produits

Génération par `reconciliation.jdd_export.generate(asynchronous=True)` avec les paramètres opérationnels existants, les autorisations applicatives locales, la lecture cohérente native, le moteur de reconstruction et le writer natifs. Aucune désactivation de garde ni modification de données pour débloquer les fichiers.

| Original / périmètre | Lignes | Générées | Génération | Relecture/validation |
| --- | ---: | ---: | ---: | ---: |
| [28 — matrice](output/recette-fiabilisation-jdd/exports/JDD_corrige_28122026_projets_matrice.xlsx) | **241 898** | 178 | 336,92 s | 218,61 s |
| [28 — complet](output/recette-fiabilisation-jdd/exports/JDD_corrige_28122026_campagne_complete.xlsx) | **466 141** | 441 | 581,55 s | 412,67 s |
| [29 — matrice](output/recette-fiabilisation-jdd/exports/JDD_corrige_29122026_projets_matrice.xlsx) | **244 065** | 596 | 347,44 s | 222,14 s |
| [29 — complet](output/recette-fiabilisation-jdd/exports/JDD_corrige_29122026_campagne_complete.xlsx) | **469 215** | 984 | 592,42 s | 419,19 s |

Chaque classeur a 31 colonnes et la structure native. Les quatre flux ont été épuisés sans reste en parallèle d’une nouvelle reconstruction native en lecture seule : identités/projets, statuts, Q/R au centime, pièce/date et absence de données SAGE sur tous les Envoyés sont contrôlés. Cette comparaison vérifie les omissions/doublons d’identité et la cohérence de la sérialisation ; les vérifications indépendantes des décisions et des empreintes métier complètent ce contrôle.

| Résultat sur les complets | 28 | 29 |
| --- | ---: | ---: |
| Envoyés SAGE finaux, tous N/O/R/S vides | 2 711 | 2 154 |
| Générées avec statut, Q/R et références | 441 | **984** |
| Comptabilisés restés sans pièce/date | 89 | **78** |
| Lignes signalées à réexaminer selon les règles existantes | 48 | 3 |
| Projets avec comparaison au cadrage déterminable et concordante | 1 590 | 1 599 |
| Projets avec comparaison indisponible | 41 | 32 |

Les nombres d’incomplets diffèrent entre les snapshots ; la cible de 78 s’applique au dernier dump. Les 3 REVIEW générées de ce dernier sont conservées. Les 984 contributions restent celles totalisant exactement 790 474,13 € ; les valeurs retirées des 81 Envoyés résiduels restent celles de 1 012 487,43 €, sans modification des affectations. Les preuves A et les identités de contribution inchangées complètent les contrôles du flux complet.

Un projet « matched » signifie que le montant reconstruit concorde avec le total de cadrage calculable, pas que toutes ses anomalies métier sont résolues. Les comparaisons indisponibles et les diagnostics persistants sont conservés.

Les recettes ont utilisé **6 471 / 19 448** requêtes pour les deux générations du 28 et **7 131 / 20 188** pour celles du 29, comptées sans conserver les textes SQL en mémoire. Les lectures restent par lots, sans requête par ligne. Les deux snapshots ont été traités simultanément ; les durées ne constituent donc pas un benchmark isolé comparable strictement aux anciens 291,19/652,49 s du 29. Aucun pic mémoire fiable n’a été relevé pendant ces quatre générations : cette mesure n’est pas déclarée réalisée.

Preuves complètes, SHA-256 et comparaisons par projet : [exports du 28](output/recette-fiabilisation-jdd/lot-b/exports-28122026.json), [exports du 29](output/recette-fiabilisation-jdd/lot-b/exports-29122026.json), [script autonome](output/recette-fiabilisation-jdd/lot-b/recette_lot_b.py) et journaux `execution-*` du même répertoire.

### Conservation intégrale des périmètres protégés

Avant et après les quatre exports, les nombres de lignes et empreintes de **14 tables/périmètres métier** sont identiques dans chaque original : inventaires Atlas/SAGE, corrections, liens, allocations, photographies de campagne, revues, contributions de contrôle, contributions et lignes générées, actions, événements de revue/génération et preuves historiques mutualisées. Les inventaires/contributions de campagne sont filtrés sur le snapshot ; les autres tables protégées sont comparées intégralement, incluant l’histoire disponible.

Ces empreintes sont des contrôles de conservation, calculés côté serveur sans transférer les JSON volumineux. Les transactions sont en lecture seule ; aucune nouvelle correction, affectation, validation ou preuve ne peut être écrite par l’export.

Résultats : [conservation du 28](output/recette-fiabilisation-jdd/lot-b/conservation-apres-28122026.json), [conservation du 29](output/recette-fiabilisation-jdd/lot-b/conservation-apres-29122026.json).

## 11. Tests du lot B, résultats et limites préexistantes

Les nouveaux tests couvrent les références 100 avec parts 100, 99,99, 100,01 et 99,999 ; les parts négatives ; refus hors tolérance ; absence de parts ; versions/exercice/signe/capacité incohérents ; conflit avec une génération ; miroir modifié ; cadrage corrompu ; reprise pendante ; correction explicite conservée ; affichage courant sans réécriture du miroir ; attendu d’un incomplet utilisant les parts sans résidu artificiel de 0,01 €.

La sélection élargie PostgreSQL finale a exécuté **253 scénarios en 314,993 s** : 251 réussis à cette passe, un ancien test HTTP attendant encore 409 pour la part admissible, et une fixture de concurrence devenue invalide avec le contrat JDD/source_amounts actuel. Le test HTTP a été adapté et renforcé : 200 et montants corrects pour la part prouvée, puis 409 et diagnostic pour une part hors contrat. Les **15 tests HTTP ont ensuite réussi**. La fixture de concurrence a été corrigée en conservant le complément descriptif et la preuve monétaire de la dépense clonée ; le **test concurrent a ensuite réussi**, avec une seule confirmation gagnante. Les 253 scénarios de cette sélection sont donc couverts par la passe principale et ces reprises ciblées ; il n’est pas prétendu qu’un unique journal affiche « 253 OK » après les adaptations.

La sélection inclut les réaffectations partielles, collectives, financières, salaires, signatures de corrections de signe, reprises modernes et concurrence intercampagnes, ainsi que l’export HTTP/asynchrone, annulation et verrous PostgreSQL. Aucun de ces parcours n’est déclaré vérifié uniquement par simulation.

Une première sélection encore plus large a également inclus `test_business` et `test_accounting`. **Cinq échecs préexistants subsistent**, reproduits à l’identique avec les modules de référence HEAD chargés en mémoire, sans remplacement des fichiers du workspace :

- trois fixtures Business dont le complément JDD est absent ou appartient à une autre observation, avant d’exécuter le scénario métier visé ;
- un seuil de requêtes de confirmation déjà dépassé : 163 requêtes hors INSERT groupés sur HEAD, 164 avec B ; le surcoût est une lecture groupée des allocations du projet, pas une requête par dépense ;
- un seuil de liste de cadrage déjà dépassé : 19 contre une exigence `<15`, identique sur HEAD et B.

Ces tests n’ont pas été supprimés ni leurs seuils relâchés pour masquer un échec. La passe SQLite élargie présente aussi des lookups JSON `contains` non supportés par ce moteur ; la validation métier et concurrente de B repose sur PostgreSQL. Les résultats ne doivent pas être résumés comme « toute la suite applicative est verte ».

Journaux : [sélection finale](output/recette-fiabilisation-jdd/lot-b/tests-postgresql-finale.log), [HTTP repris](output/recette-fiabilisation-jdd/lot-b/tests-http-concurrence.log), [concurrence finale](output/recette-fiabilisation-jdd/lot-b/test-concurrence-final.log), [échecs préexistants sur HEAD](output/recette-fiabilisation-jdd/lot-b/tests-baseline-head.log), [première sélection élargie](output/recette-fiabilisation-jdd/lot-b-tests-postgresql.log).

Les commandes `check`, `makemigrations --check --dry-run`, `migrate --plan` sur configuration locale et `git diff --check` ont été exécutées. Aucun problème Django ni changement de migration détecté. Le plan SQLite vierge liste les migrations existantes, sans les appliquer.

## 12. Cadrage matérialisé : rafraîchissement ciblé proposé, non exécuté

Le nouveau code corrige les futurs attendus calculés, et l’export compare correctement les effets existants. Il ne réécrit pas les `AccountingProject` déjà matérialisés. Dans les deux snapshots, les projets concernés par l’attendu artificiellement décalé sont précisément :

| Projet / snapshot | Attendu stocké | Attendu après recalcul ciblé | Projection existante |
| --- | ---: | ---: | ---: |
| 23SANIC888 / 28 | 863 727,12 | 863 727,13 | 863 727,13 |
| 23SANIC888 / 29 | 816 952,26 | 816 952,27 | 816 952,27 |
| 24DOP0C284 / 28 et 29 | 119 408,12 | 119 408,13 | 119 408,13 |

Pour une campagne déployée encore concernée, proposer une opération distincte, après validation : relire l’état courant et les deux écarts ; sauvegarder les projections et empreintes décisionnelles ; verrouiller la campagne ; appeler le service normal `accounting.refresh_project(campaign, code)` uniquement pour ces deux codes ; comparer les décisions, parts, corrections et preuves avant/après ; annuler la transaction si un changement inattendu apparaît. Cette opération n’est ni déclenchée par l’export, ni exécutée ici sur les originaux ou sur une production active.

Ne pas lancer `prepare_accounting` sur toute la campagne pour ce besoin ciblé. Le service `refresh_project()` synchronise aussi ses contributions techniques selon les règles existantes : cette portée doit être contrôlée, et ne doit pas être présentée comme une simple mise à jour de deux cellules.

Sur 23SANIC888, le diagnostic artificiel de contradiction doit disparaître si sa cause reste uniquement ce centime, sans déclarer le projet entièrement cadré. Sur 24DOP0C284, les autres informations insuffisantes subsistent et son total Atlas reste indéterminé. Les diagnostics stockés apparaissent encore dans les annexes des exports puisqu’aucun rafraîchissement n’a été exécuté.

## 13. Déploiement envisagé, retour arrière et reste à faire

**Aucun déploiement effectué.** Après validation des résultats : DEV avec les tests PostgreSQL ciblés ; PREPROD avec les mêmes contrôles de décision et un export natif sur ses données autorisées ; PROD selon le circuit habituel, sans migration, sans modification des workers/stockage/limites. Ne pas traiter les références historiques par correction AMOUNT automatique. Évaluer séparément le rafraîchissement ciblé ci-dessus sur l’état réel de la campagne au moment du déploiement.

Retour arrière : retirer les seuls changements A/B identifiés et redéployer la version précédente, en préservant les travaux sans rapport. Aucune migration inverse ni restauration de décisions historiques n’est nécessaire. Les fichiers XLSX déjà produits restent indépendants. Si un rafraîchissement de projections a été explicitement autorisé et exécuté plus tard, sa réversibilité doit être traitée dans cette opération distincte ; elle n’est pas présumée exécutée ici.

**État à la clôture du lot B (désormais réalisé en C, sections 14 et suivantes) :** faire persister le montant SAGE exact dans les nouveaux miroirs de confirmation, conserver la référence du lien, les signatures, l’idempotence et la provenance, sans créer de correction AMOUNT ni changer les affectations. B assure déjà la lecture compatible des anciens miroirs ; il ne prétend pas avoir modifié ce producteur.

Limites constatées à la clôture du lot B : cinq échecs antérieurs documentés dans des modules étendus, pic mémoire non mesuré sur ses quatre runs, arbitrage métier distinct des incomplets et des références multiples non scalaires. Les quatre exports et la conservation des données sont effectivement vérifiés malgré ces limites.

## 14. Synthèse finale A/B/C et périmètre de recette retenu

**Lot C implémenté et recette intégrée réussie. Aucun déploiement, migration, commit ou push.** Le producteur des nouvelles confirmations écrit désormais le montant SAGE exact issu des parts validées, sans modifier la référence du lien ni créer de correction AMOUNT. Les anciennes décisions restent lisibles selon le contrat B.

Les **259 scénarios PostgreSQL passent dans une exécution unique en 302,176 s**. Un nouvel export natif de **241 898 lignes** a été généré depuis la restauration originale du 28 décembre : contenu des 31 colonnes métier identique au témoin B et empreintes des 14 périmètres métier inchangées. Aucun code applicatif ni moteur de reconstruction n'a changé après cette recette ; le manifeste des fichiers figés a été revérifié lors de la finalisation.

**Recentrage explicite demandé par l'utilisateur pendant la recette :** ce premier export constitue la preuve finale proportionnée de non-régression. Les quatre exports déjà validés au lot B restent les témoins de référence. L'export complet du 28 en cours a été interrompu, la chaîne de génération arrêtée et l'absence de connexion de ce processus à la base locale vérifiée. Les deux exports du 29 n'ont pas été lancés. Aucune nouvelle mesure, génération, investigation générale ou réexécution des tests réussis n'a suivi ce recentrage.

Les cinq anomalies préexistantes de la sélection étendue sont confirmées sans aggravation ; il n'est pas affirmé que toute la suite applicative est verte. **Aucun point bloquant nouveau n'a été identifié dans le périmètre recetté.** Les contrôles de déploiement usuels et la validation explicite restent requis avant livraison effective.

Preuve consolidée : [bilan final](output/recette-fiabilisation-jdd/lot-c/bilan-final.json).

## 15. Correctifs C et fonctionnement des nouvelles confirmations

| Fichier sous `app-suivi-reconciliation/reconciliation/` | Changement |
| --- | --- |
| `business.py` | Transmission au miroir des mêmes objets `ManualAllocation` créés dans la transaction ; réutilisation de `manual_effect()` ; montant JSON exact ; contexte de provenance des reprises techniques anciennes. |
| `business_carry.py` | Lecture groupée des photographies et maintien de l'auteur, date et campagne d'origine des liens repris par le chemin historique. |
| `campaigns.py` | Sérialisation ISO explicite de la date de validation, conservant les microsecondes des nouvelles photographies. |
| `intercampaign.py` | Compatibilité ciblée d'une correction active avec le montant SAGE prouvé, sous réserve d'une référence retenue identique ; autres contrôles conservés. |
| `export_diagnostics.py` (nouveau) | Contexte structuré dans le message effectivement imprimé par les logs opérateur. |
| `export_jobs.py`, `export_views.py` | Journalisation des blocages asynchrones/synchrones ; habilitations conservées et message utilisateur simple. |
| `corrected_jdd.py` | Enrichissement du contexte d'erreur avec identité de dépense/projet ou ligne générée ; aucune modification supplémentaire de politique monétaire. |
| `test_confirmation_mirror.py` (nouveau) | Exactitude, idempotence, atomicité et cycles réels confirmation/cadrage/export/import/reprise. |
| `test_export_async.py` | Vérification du message effectivement rendu par le formateur standard du worker. |

Les scripts et preuves de recette sont dans `output/recette-fiabilisation-jdd/lot-c/`. Aucun modèle, migration, manifeste Kubernetes, worker, stockage ou limite d'export n'a changé. Les résultats des lots A et B sont conservés.

### Montant exact et transaction

`confirm_inventory_link()` conserve les contrôles d'admissibilité/capacité et la transaction existants. Les parts créées par `bulk_create` sont transmises à `_mirror_link()` ; le noyau commun `manual_effect()` fournit leur somme exacte, sans recalcul des capacités ni relecture normale de la première allocation. Un repli par lecture groupée reste possible pour un appel interne sans parts transmises. L'annulation garde sa sémantique.

`LineReview.values.amount` est une chaîne JSON : 99,999 reste exactement 99,999 jusqu'à l'arrondi final Excel. `ManualReconciliation.amount`, `retained_amount()` et `comparison_amount()` ne sont pas modifiés pour aligner artificiellement Atlas et SAGE. Q respecte Atlas ou sa correction explicite ; R respecte les parts SAGE. Aucun AMOUNT automatique n'est créé.

Les cas 100,00, 99,99, 100,01, 99,999, négatifs et plusieurs parts ont été exécutés. Sont aussi vérifiés : idempotence avec identifiants d'allocations conservés, signatures, versions, auteur/date, photographie et preuves valides, restitution Q/R et export sans écriture métier. Une erreur injectée après le miroir provoque le rollback de la confirmation et de ses nouvelles décisions. Les refus hors contrat, capacités partagées, annulations, révisions et concurrence PostgreSQL restent couverts par les tests existants de la sélection intégrée.

Les parcours indirects conservent le même service : régularisation des Comptabilisés incomplets, ventilations financières et réaffectations concernées. Le correctif ne crée ni bouton, ni étape de confirmation supplémentaire, ni calcul global par confirmation.

## 16. Reprises intercampagnes et scénario de bout en bout

Les deux pipelines `intercampaign.carry_decisions()` et `business_carry._carry_legacy_actions()` sont exercés par le véritable `import_bundle()`. Sept variantes suivent deux imports compatibles puis un import incompatible : miroir nouveau, miroir ancien, AMOUNT explicite, chemins historiques ancien/nouveau, exact et plusieurs affectations. S'ajoutent SIGN_ERROR et Comptabilisé incomplet. Les scénarios utilisent des bases de test distinctes des originaux.

Le scénario prioritaire confirme Atlas 100/SAGE 99,99, vérifie miroir et montant effectif 99,99, référence 100, absence d'AMOUNT automatique, cadrage cohérent et export Comptabilisé avec Q=100/R=99,99 et références comptables. Deux imports natifs compatibles reprennent ensuite la décision et permettent le nouvel export. Un import dont le montant SAGE a réellement changé provoque le réexamen attendu.

Les assertions contrôlent les références et sommes des parts reprises, leur restitution, la validité des preuves/signatures, les corrections explicites, la conservation de l'auteur/date/campagne de validation initiale, ainsi que l'absence de modification des photographies de la campagne initiale. La sélection existante complète la couverture des capacités, identités et changements de sources. Le chemin technique historique conserve désormais l'origine humaine et distingue les nouveaux événements automatiques de reprise ; il ne crée pas une nouvelle validation humaine.

Les anciens miroirs sont simulés avec leur valeur historique dès la création de la fixture et de ses preuves, sans réécriture après scellement. Ils restent compatibles avec la lecture B. Les anciennes photographies de production ne sont pas normalisées. La précision absente d'une ancienne photographie n'est pas inventée ; l'ISO explicite préserve désormais celle des nouvelles.

La garde liée aux corrections accepte le montant SAGE de l'ancien lien uniquement lorsque `manual_effect()` est valide et que sa référence coïncide avec le montant retenu cible. Une valeur de miroir arbitraire ne devient donc pas admissible. Les tests existants de preuves altérées, signatures, capacités, écritures absentes et réexamens restent actifs.

Preuves retenues : les cinq méthodes de [tests C](app-suivi-reconciliation/reconciliation/test_confirmation_mirror.py) et leurs sous-cas dans le journal intégré final. Le script d'observation complémentaire `documenter_cycles.py`, préparé mais **non exécuté**, a été abandonné comme redondant après recentrage ; aucun résultat de ce script n'est revendiqué.

## 17. Tests PostgreSQL, anomalies antérieures et vérifications non reprises

[Journal unique final — 259 OK](output/recette-fiabilisation-jdd/lot-c/tests-postgresql-integres.log). Il reprend les 253 scénarios B et ajoute cinq méthodes C ainsi qu'un test de diagnostic du worker, avec plusieurs sous-cas. Aucune suppression de test, désactivation de contrôle ni réduction de seuil pour obtenir ce résultat. Les essais intermédiaires sont conservés ; seul ce journal final cohérent constitue l'acceptation intégrée. Aucun test réussi n'a été rejoué après le recentrage.

Les cinq anomalies de la sélection étendue ont été rejouées sur la référence A/B `354858e8a48e34ac7f336cfddf4f88fd264fe4e6`, chargée en mémoire, puis sur C :

| Anomalie préexistante | Référence A/B | C |
| --- | --- | --- |
| Trois fixtures Business invalides | 3 erreurs de complément JDD | Les mêmes 3 erreurs |
| Budget de requêtes confirmation, exigence `<92` | 164 | 163 |
| Budget liste cadrage, exigence `<15` | 19 | 19 |

Les seuils restent inchangés. Aucun nouvel échec imputable au correctif dans le périmètre recetté. Le résultat ne couvre pas une exécution exhaustive de tous les modules du dépôt ni une recette sur l'infrastructure PREPROD. Preuves : [référence A/B](output/recette-fiabilisation-jdd/lot-c/anomalies-baseline.json), [C](output/recette-fiabilisation-jdd/lot-c/anomalies-lot-c.json).

| Vérification | État final et justification |
| --- | --- |
| Sélection intégrée PostgreSQL | Réalisée, 259 succès ; résultat conservé sans répétition. |
| Nouvelles confirmations et deux reprises natives | Réalisées dans la sélection intégrée ; pas de nouvelle campagne de tests. |
| Export C 28/projets à matrice | Réalisé et validé, 241 898 lignes. |
| Export C 28/complet | Arrêté à la demande utilisateur ; aucun XLSX final validé, aucun résultat de réussite revendiqué. |
| Exports C 29/matrice et 29/complet | Non lancés, redondants avec les quatre témoins B et le contrôle C retenu. |
| Benchmark/export, durée, téléchargement et mémoire supplémentaires | Abandonnés ; aucune poursuite des mesures. Les relevés déjà acquis restent dans les preuves brutes. |
| Observation complémentaire des cycles | Non exécutée, couverture fonctionnelle déjà acquise. |
| Rafraîchissement ciblé de cadrage sur copie distincte | Déjà réalisé puis annulé ; pas de nouvelle exécution. |
| PREPROD/PROD et déploiement | Non réalisés, hors autorisation actuelle. |

## 18. Export retenu, conservation des données et limites de la preuve

[XLSX final C — 28/projets à matrice](output/recette-fiabilisation-jdd/lot-c/exports/JDD_corrige_28122026_projets_matrice.xlsx) : **241 898 lignes, dont 178 générées**. Génération native avec autorisation applicative et connexion PostgreSQL forcée en lecture seule sur `audit_export`, campagne 4, sans utiliser `export_urgent` ni préparer les données pour permettre l'export.

La comparaison SHA-256 du XML complet `sheet1.xml` avec le témoin B établit l'identité des 31 colonnes, lignes, identités, ordre, statuts, Q/R, dates, pièces et commentaires, sans exiger une identité binaire du ZIP dont les métadonnées peuvent varier. Le flux XML a aussi été relu : compteurs, générées avec Q=R et références, Envoyés sans N/O/R/S et incomplets. Les bornes natives sont restées actives.

Les nombres de lignes et empreintes des **14 périmètres métier** sont identiques avant/après et au contrôle B. Aucun nouvel auteur, événement, correction, lien, allocation ou preuve historique n'a été créé/modifié dans cet original. Les autres originaux n'ont reçu aucune nouvelle confirmation ni opération de rafraîchissement. L'export complet interrompu utilisait lui aussi une connexion forcée en lecture seule ; il ne peut produire de modification métier. Les fichiers dump restent inchangés.

Preuve détaillée : [résultat de l'export retenu](output/recette-fiabilisation-jdd/lot-c/resultat-28122026-projets_matrice.json), avec SHA, empreintes, contrôles et relevés déjà acquis. Le [manifeste de code figé](output/recette-fiabilisation-jdd/lot-c/code-final-avant-recette.json) est identique après l'arrêt de la chaîne. Les changements de contexte d'erreur de `corrected_jdd.py` étaient déjà inclus dans cette version recettée.

Les quatre fichiers B, leurs contrôles exhaustifs, les six observations monétaires historiques, les **984 générées/790 474,13 €** du complet 29, les **78 incomplets du 29** et **89 du 28**, ainsi que leurs preuves de conservation, restent documentés aux sections 9 et 10. Ils ne sont pas présentés comme quatre nouvelles générations C. La preuve C unique est retenue comme suffisante pour la non-régression de l'export par décision explicite de l'utilisateur, sous réserve d'absence de modification ultérieure du moteur. Si ce moteur doit encore changer, réévaluer uniquement la couverture affectée.

Les relevés existants ne sont pas transformés en campagne de performance ni en garantie de ressources Onyxia. Aucun nouveau benchmark n'est requis pour conclure dans ce périmètre. Aucun surcoût fonctionnel significatif non expliqué n'a été identifié ; le budget étendu de confirmation est légèrement amélioré. Les contrôles habituels de santé/ressources au déploiement restent applicables.

## 19. Cadrage matérialisé : recommandation opérationnelle

Le scénario Comptabilisé incomplet démontre qu'un **nouvel import normal** reconstruit attendu et projection à 99,99 **avant tout appel manuel à `refresh_project()`**, puis conserve Q=100/R=99,99 après deux reprises. Déployer puis importer une nouvelle campagne rend inutile le rafraîchissement manuel pour ce défaut, sous réserve de données toujours compatibles.

Si la campagne actuelle doit rester utilisée, les attendus déjà matérialisés ne changent pas spontanément. Le service normal a donc déjà été réellement recetté sur une **copie locale distincte des deux projets du 29**, avec toutes leurs campagnes et dépendances FK : **31 tables, 47 633 lignes**, contraintes référentielles vérifiées. Il ne s'agit pas d'une copie complète des 16,48 Go. Les originaux et leurs dumps n'ont pas été recalculés.

| Projet | Attendu avant | Attendu recalculé | État après |
| --- | ---: | ---: | --- |
| 23SANIC888 | 816952.26 | 816952.270000000 | NON_CADRE |
| 24DOP0C284 | 119408.12 | 119408.130000000 | INSUFFISANT |

Dans la transaction de recette, seules `AccountingProject` et `AccountingGroup` changent. Les contrôles globaux, assessments et contributions générées restent identiques, de même que les décisions, parts, corrections et preuves protégées. Les effets des contributions sont comparés séparément. Le défaut artificiel disparaît sans effacer les vrais écarts : 23SANIC888 reste NON_CADRE et 24DOP0C284 INSUFFISANT. La transaction a été **annulée volontairement**, puis l'état initial revérifié.

Preuves : [recette du rafraîchissement](output/recette-fiabilisation-jdd/lot-c/rafraichissement-cadrage.json), [périmètre copié](output/recette-fiabilisation-jdd/lot-c/copie-cadrage-perimetre.json), [script](output/recette-fiabilisation-jdd/lot-c/recetter_rafraichissement.py).

Sans nouvel import : après autorisation distincte, vérifier que les deux écarts existent encore dans la campagne réelle, capturer projections et empreintes, verrouiller la campagne dans une transaction, appeler uniquement `refresh_project(campaign, code)` pour ces deux codes, comparer les effets et l'ensemble des tables techniques touchées, puis valider seulement si le diff attendu est strictement respecté. Sinon rollback. Ne pas lancer `prepare_accounting` sur toute la campagne. L'export ne déclenche jamais cette opération. La recette présente ne vaut pas autorisation de l'exécuter en production.

## 20. Diagnostics disponibles et absence de migration

Le test appelle le vrai `export_jobs.run_next()` avec un blocage de reconstruction contrôlé, puis rend le message avec le formateur standard. Le contexte figure dans le **texte effectivement émis**, pas uniquement dans des attributs `extra` invisibles : job, campagne, projet, identité source/observation ou ligne générée, code, raison et montants pertinents. Le chemin synchrone bénéficie du même contexte après les contrôles d'habilitation. Aucun commentaire ni ensemble d'écritures n'est ajouté au log ; les journaux opérateur conservent leur accès restreint habituel.

Le message utilisateur signale simplement le blocage d'intégrité et la référence du job pour le support. Les incomplets historiques ne subissent aucun nouveau blocage. Preuve réelle du message rendu : [log worker](output/recette-fiabilisation-jdd/lot-c/observabilite-worker.log). Ce journal provient de la recette contrôlée du worker, pas d'un incident en production.

Contrôles déjà exécutés, conservés sans répétition : `manage.py check` sans problème ; `makemigrations --check --dry-run` sans changement ; `migrate --plan` sur **chacune des deux bases PostgreSQL restaurées**, sans opération planifiée. Aucun nouveau champ monétaire ni migration. Journaux `django-check.log`, `makemigrations-check.log` et `migrate-plan-*.log` du lot C. Le diff final reste limité au périmètre décrit ; les travaux A/B sont conservés.

## 21. Aptitude au déploiement, précautions et retour arrière

**Aucun point bloquant nouveau identifié. Le correctif A/B/C est techniquement recetté avec un niveau de confiance proportionné au risque et apte à entrer dans le circuit de déploiement DEV/PREPROD puis PROD.** Les nouvelles confirmations et reprises natives sont vérifiées, la compatibilité historique est conservée et l'export C retenu est identique au témoin B. Les cinq anomalies étendues préexistantes sont connues et non aggravées.

**Procédure uniquement : aucun déploiement, commit ou push effectué. La validation explicite des résultats reste requise.**

1. **Avant DEV** : identifier la version A/B/C livrée et la précédente ; conserver sauvegarde et empreintes de référence ; vérifier le schéma et les paramètres d'export. Ne lancer aucune réparation historique automatique.
2. **DEV** : livrer le code recetté sans changement d'infrastructure. Capitaliser sur les 259 tests ; ne réexécuter une couverture que si le code livré ou un risque fonctionnel concret le justifie. Contrôler santé, configuration et disponibilité des diagnostics.
3. **PREPROD** : valider le fonctionnement dans l'environnement cible et les habilitations avec le circuit habituel. Les contrôles de santé et de ressources Onyxia restent à effectuer ; aucune campagne de benchmark ni régénération systématique des quatre exports n'est demandée. Tout nouvel échec fonctionnel lié au correctif doit être traité avant PROD.
4. **PROD** : après validation explicite, appliquer le circuit de livraison habituel sans migration ni changement des workers/stockage/limites ; contrôler version, santé et logs, puis les reprises au prochain import. Un rafraîchissement de la campagne courante exige l'opération distincte de la section 19.

Retour arrière : redéployer la version précédente des seuls changements autorisés, sans annuler les travaux sans rapport. Aucun rollback de schéma ni réécriture/restauration massive des décisions n'est requis. Les nouveaux miroirs restent lisibles par le contrat B ; les XLSX déjà produits sont des artefacts indépendants. Si un rafraîchissement ciblé est approuvé ultérieurement, sa réversibilité transactionnelle ou la restauration de ses seules projections techniques relève de cette opération, sans toucher aux validations humaines.

Les incomplets résiduels, candidats non confirmés, doublons neutralisés, corrections explicites à zéro et décisions à plusieurs pièces/dates restent des sujets métier distincts. Aucune tolérance ni règle d'admissibilité n'a été élargie. Les essais locaux ne remplacent pas la validation d'environnement cible ; aucun résultat PREPROD/PROD n'est revendiqué. Aucun nouvel audit, optimisation ou refonte n'est nécessaire pour clôturer ce lot.
