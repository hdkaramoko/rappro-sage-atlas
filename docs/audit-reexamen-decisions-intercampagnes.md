# Audit des réexamens intercampagnes — 23 décembre 2026

## Conclusion

**Le blocage est reproduit.** Une validation AUTO invalidée conserve `LineReview.state="VALIDATED"`, mais perd sa signature courante. L’interface autorise alors une nouvelle saisie et masque la révision, tandis que `confirm_individual()` refuse toute modification d’une ligne encore `VALIDATED`.

Le cas `20GDH0C171::2026::1892991` ne présente **aucun changement de sa preuve métier signée**. Son invalidation résulte d’un **nouveau concurrent Atlas dans la population contrôlée**, selon la règle d’unicité actuelle. L’ancienne affectation historique ne bloque pas la nouvelle campagne.

**Deux lignes présentent ce parcours bloqué** dans chacune des deux copies cibles. La simulation comporte par ailleurs **74 autres réexamens**, relevant du parcours de résolution d’inventaire. Ce sont deux populations distinctes.

Correctif minimal proposé : rendre la révision motivée accessible aux validations obsolètes et imposer cette étape avant la nouvelle confirmation, en réutilisant `reopen_review()`. **Aucun correctif métier, aucune migration, aucune réparation de données appliqués pendant cet audit.**

## Périmètre et méthode

Audit exécuté exclusivement sur les PostgreSQL locaux existants :

| Base | Origine | Campagne courante |
|---|---|---|
| `simulation_before`, port 55453 | Dump PROD `rappro_sage_atlas_prod_22122026_avant_campagne_22122026.dump` | id 1, 15/12/2026 |
| `simulation_work`, port 55453 | Même PROD, après l’import réel de simulation déjà terminé | id 3, campagne opérationnelle du **23/12/2026** |
| `comparaison_preprod`, port 55454 | Dump PREPROD déjà importé et publié | id 2, même campagne cible |

La cible porte encore le nom interne `Rapprochement 2026 — 2026-12-22`. Le JSONL `campagne_23122026.jsonl` a été généré le 22/12 à 23:25 UTC, soit **le 23/12 à 00:25 à Paris**. La cible de cet audit est bien celle du **23 décembre**.

Les deux cibles ont le même `file_hash`, `cb1b9b9b509cf9fafc997efa1c4a7fa6b12fe951ad3ea4639cd9eabb4bc7b838`. Le JSONL de production n’a pas été rejoué pour cet audit. Les utilisateurs et les décisions manuelles de référence viennent de PROD ; leur absence en PREPROD n’est pas assimilée à une non-reprise.

Lectures SQL dans des transactions `REPEATABLE READ, READ ONLY`, connexions d’audit configurées en lecture seule. Les lectures Django et les rendus HTTP sont également exécutés dans une transaction PostgreSQL en lecture seule. Aucun accès à la production distante.

**Limite :** la copie PROD disponible est celle d’avant import. Les résultats après import sont ceux de la simulation et de PREPROD, pas une mesure d’une production distante après déploiement. Les compteurs de décisions actives reposent sur les photographies `CampaignReview.decision.current` ; le calcul natif de fraîcheur et le rendu sont contrôlés spécifiquement sur le cas réel et les deux lignes obsolètes.

## Cause racine et parcours exact

Les chemins ci-dessous sont relatifs à `app-suivi-reconciliation/`, sauf mention contraire.

| Étape | Référence | Condition / comportement |
|---|---|---|
| File des réexamens | `reconciliation/reexamination.py:pending_inventory` | Réunit les `CARRY_PENDING` non résolus et les décisions photographiées obsolètes `VALIDATED/REJECTED`, version > 0. |
| Bouton « Réviser la décision » | `templates/reconciliation/reexaminations.html:14` | Simple lien **GET** vers `review-detail` pour une décision obsolète sans événement de reprise à résoudre. Il ne rouvre pas la décision. |
| Autre parcours | Même template ; `review_views.py:264` | Un `CARRY_PENDING` mène à la fiche Atlas, section de résolution. Un GET direct de revue est redirigé vers cette fiche. |
| Actions affichables | `reconciliation/journey.py:64-80`, `line_actions` | `confirmed = state == VALIDATED and is_current(line)` ; `can_revise = writable and state == VALIDATED` ; `show_decision = writable and not confirmed`. |
| Action masquée | `templates/components/individual_review.html:2-3` | Le formulaire `actions.can_revise` est **imbriqué dans** `actions.confirmed`. Une validation obsolète a `can_revise=True`, mais `confirmed=False` : aucun formulaire `REVISE` rendu. |
| Compteur 0/1 | `reconciliation/review_workspace.py:59` | Compte seulement les lignes `VALIDATED` et non obsolètes. Il ne signifie pas que l’état persistant a été remis à `DRAFT`. |
| Soumission | `reconciliation/review_views.py:381-412` | Le formulaire individuel avec `request_id`, inventaire et action `VALIDATED` appelle `confirm_individual()`. |
| Refus exact | `reconciliation/review_operation.py:259-260` | `if line.state == "VALIDATED": raise ValidationError("Révisez le rapprochement avant de modifier cette ligne validée.")`. Le test ne distingue pas une décision courante d’une décision obsolète. |
| Révision effective | `review_views.py:351-371` → `reconciliation/revision.py:reopen_review` | POST `action=REVISE`, motif requis, versions ligne/groupe et signature **actuelle du contexte** ; droits et campagne contrôlés ; `decide(state=DRAFT)` historise et retire les contributions de la seule ligne dans la campagne courante. |

Le garde-fou backend protège correctement une validation existante. Le défaut déterminant est la **combinaison** de ce garde-fou et du formulaire de révision masqué. Supprimer simplement le garde-fou supprimerait l’étape explicite de révision.

Le contrôle `reexamination.assert_resolved()` produit un **autre message**, demandant une résolution justifiée sur la fiche Atlas. Il concerne les événements `CARRY_PENDING` ; il n’explique pas le message exact du cas réel.

La vue possède aussi un ancien chemin de décision passant directement par `decide()` sans l’identifiant d’opération du formulaire actuel. Toute future harmonisation devra contrôler ces chemins ensemble ; ce n’est pas une procédure de réparation retenue ici.

### AUTO, MANUAL, historique et affichage

`reconciliation/auto_validation.py:161-163,184-194,236-246` invalide une ancienne AUTO refusée : signature vidée, contributions **de la campagne cible** retirées, motifs enregistrés. L’état brut peut rester `VALIDATED`. La disparition de l’autorisation AUTO suit le même principe. Une décision humaine existante est prioritaire et n’est pas remplacée par une AUTO.

Sur le cas réel, la photographie source conserve la décision AUTO du 17/12/2026 à 00:45:13 UTC, version 1, origine campagne 1. La photographie cible conserve cet historique avec `current=false`. La comparaison est encore `CARRIED`, car le report des sources inchangées a précédé le refus AUTO : **`comparison=CARRIED` n’est donc pas une preuve suffisante de validation active**.

`templates/reconciliation/review_detail.html:7` affiche directement `line.updated_by`. Pour cette AUTO, `updated_by_id=NULL` est normal : l’application a validé, sans utilisateur humain. Le rendu « par None » est un défaut d’affichage ; aucune perte d’auteur humain n’est démontrée. Le composant de confirmation utilise déjà un repli « Application ».

État attendu : « ancienne validation automatique à réexaminer », avec un accès explicite à la révision motivée, puis une nouvelle décision contrôlée. État observé : avertissement, compteur 0/1 et éditeur de confirmation, mais aucune action de révision utilisable dans cette fiche.

## Pourquoi le cas réel devient obsolète

Comparaison directe PROD source / simulation cible :

| Élément | Résultat |
|---|---|
| Atlas `1892991`, projet, exercice, BAP, tiers, libellé et montant | Inchangés ; `13652.80 EUR`, `Envoyé SAGE`, `ONEPOINT`, `BAPPJT261002372`. |
| Règle / statut / groupe | `MATCH_WITHOUT_LABEL`, `MATCHED`, même clé et même `context_signature`. |
| Preuve Sage | Même pièce `CIF0126102885`, 19/10/2026, journal `ACHCI`, ligne 2 / analytique 1, `13652.8 EUR`. |
| Identité complète de l’écriture | Même `entry_ref`, `3420d805227bb1da1257b6f41f03e712a7e6921f2ef01b69698039b306f90506`. |
| Identifiant technique candidat | `SAGE:22751` → `SAGE:24292` ; sans effet ici. |
| `source_snapshot()` natif | **Aucune différence**. |
| Signature calculée | Identique : `22467ece68530585f560ae1133b4e41d15ff4c39a2b9c64fe20029f65a708153`. |
| Signature enregistrée | Cette valeur en source ; chaîne vide en cible après refus AUTO. |

`review.source_snapshot()` utilise `campaigns.stable_evidence()` : les identifiants techniques des candidats sont exclus et les listes de preuves sont triées. Les montants des transactions sont normalisés au centime ; les champs numériques de contexte ont leur normalisation propre. Les contenus bruts des preuves ne bénéficient pas tous d’une normalisation générique de format : il ne faut pas conclure que tout changement purement textuel serait toujours ignoré. **Sur ce cas, aucune variation d’ordre, de précision ou de format n’explique l’invalidation.**

### Unicité bidirectionnelle : résultat natif

`reconciliation/auto_validation.py:automatic_blockers` construit le contrôle sur la population complète des lignes déjà comptabilisées de l’inventaire et des propositions de revue, ainsi que l’inventaire Sage complet. `reconciliation_contract/fuzzy_safety.py:FuzzySafety.verify`, lignes 127-153, exige une seule occurrence compatible de chaque côté, sur projet / tiers / exercice / BAP / montant signé à 0,01 EUR.

Le contrôle natif, réexécuté en lecture seule sur le projet concerné, donne :

| Population | Source 15/12 | Cible 23/12 |
|---|---|---|
| Atlas compatibles | `1892991` uniquement | `1892991` **et `1484392`** |
| Sage compatibles | `CIF0126102885`, ligne 2/1 uniquement | La même écriture uniquement |
| Résultat `FuzzySafety.verify` | OK | « Correspondance non unique dans les deux sens » |

La ligne supplémentaire **`20GDH0C171::2026::1484392`**, absente de l’inventaire source disponible, est `Comptabilisé`, tiers `ONEPOINT`, charges Sage `13652.80`, charges projet `13652.72`. Elle désigne **une autre pièce**, `FAF0126031210`, au 24/03/2026, et affiche le BAP `BAPPJT251206691`.

Son inventaire expose ce BAP sous **`display_bap`**, pas sous `sage_bap_number`. L’index de sécurité consulte `sage_bap_number` : cette ligne entre donc dans le bloc **BAP inconnu**, qui reste concurrent potentiel de `1892991`. Son montant comparé est celui des charges Sage puisqu’elle est comptabilisée. Ce comportement est explicitement prévu par le contrôle conservateur actuel.

L’écriture Sage de mars existe aussi dans les deux inventaires Sage, mais son BAP distinct la maintient hors du bloc Sage de la pièce d’octobre : la concurrence démontrée est **côté Atlas**, pas deux occurrences identiques de la preuve Sage.

L’exclusion des comptabilisées prouvées sur une écriture distincte (`distinct_accounted`) est activée pour certaines autres règles, notamment `MATCH_FUZZY_HIGH`, mais **pas pour `MATCH_WITHOUT_LABEL`** dans l’appel actuel. Étendre cette exception serait une modification de règle métier séparée. Le correctif du parcours de révision n’exige pas de la modifier.

Ainsi, « Les sources ont changé » est trop générique : ici les sources signées de la ligne sont inchangées, mais la population de sécurité a changé et l’autorisation effective AUTO a été retirée. Une nouvelle confirmation humaine peut être envisagée avec justification et contrôles de réservation ; la précédente AUTO ne doit pas être réactivée en restaurant sa signature.

## Étendue mesurée

Comptages globaux de la campagne courante, avant restrictions du portefeuille de l’utilisateur :

| Indicateur | PROD avant import | Simulation après import | PREPROD cible |
|---|---:|---:|---:|
| Validations AUTO actives, photographie `current=true` | 12 162 | 13 612 | 13 612 |
| Validations MANUAL actives, même définition | 755 | 736 | 0 |
| Validations AUTO obsolètes, état brut `VALIDATED` | 0 | **2** | **2** |
| Validations MANUAL obsolètes, état brut `VALIDATED` | 0 | 0 | 0 |
| File totale de réexamens, inventaires distincts | 2 | **76** | 56 |
| Dont `CARRY_PENDING` non résolus | 2 | 74 | 54 |
| Dont décisions obsolètes `VALIDATED/REJECTED` | 0 | 2 | 2 |
| Chevauchement des deux populations | 0 | 0 | 0 |
| Groupes avec une validation obsolète | 0 | 2 | 2 |
| Groupes mêlant validation active et obsolète | 0 | 0 | 0 |
| Contributions de contrôle courantes | 12 871 | 14 304 | 13 612 |
| Contributions courantes associées à une photographie non validée/obsolète | 0 | 0 | 0 |
| Allocations manuelles actives courantes | 58 | 56 | 0 |

Les milliers de lignes `DRAFT` sans signature ne sont pas assimilées à des validations devenues obsolètes : état et version de décision font partie du filtre.

Les **74** réexamens de reprise de la simulation se répartissent en :

- **54** « Statut source modifié » ;
- **18** « Capacité Sage insuffisante ou contrôle courant ambigu » ;
- **2** réexamens antérieurs non résolus, initialement pour écart de montant hors tolérance.

Les 18 refus appartiennent à l’analyse de reprise précédente, décrite dans [le rapport de simulation](../simulation-reprises-preprod-2026-12-23.md). Leur présence dans la file ne démontre pas qu’ils rencontrent le garde-fou exact étudié ici. Les 54 changements de statut sont également présents en PREPROD.

### Les deux cas du parcours bloqué

| Clé métier | Ligne | Origine | Motif cible |
|---|---:|---|---|
| `20GDH0C171::2026::1892991` | 6075 | AUTO | Correspondance non unique dans les deux sens |
| `22SAN0C209::2026::1711341` | 15944 | AUTO | Autorisation automatique absente : contrôle manuel requis |

Pour **les deux**, un rendu natif GET de la fiche en lecture seule retourne HTTP 200, affiche le formulaire individuel et masque le formulaire `REVISE`, bien que `can_revise=True`. Le refus du service sur cet état est reproduit dans le test dédié. Pour le premier cas, le rendu reproduit aussi « par None » et l’avertissement d’obsolescence.

**Affectations historiques :** la simulation conserve 12 871 contributions et 58 allocations manuelles de la campagne source archivée. Ces objets ne sont pas des réservations de la campagne cible : les services sélectionnent le contrôle ou l’écriture **de la campagne de la ligne courante**. Leur suppression serait injustifiée.

Pour chacune des deux preuves des lignes obsolètes, la recherche de propriétaires dans la cible trouve **0 contribution d’une autre ligne et 0 allocation manuelle active**. La contribution historique de 13 652,80 EUR du cas réel reste en campagne 1, sans équivalent courant. **Aucun blocage de ces deux cas par une réservation historique n’est démontré.** Aucun décalage entre version de correction et version enregistrée sur les allocations manuelles inspectées n’a été trouvé. Ces contrôles ne constituent pas une certification générale de toutes les affectations possibles.

## Requêtes et éléments reproductibles

Les requêtes PostgreSQL exécutées sont fournies dans [audit-reexamen-diagnostic.sql](audit-reexamen-diagnostic.sql). Le fichier impose une transaction en lecture seule et se termine par `ROLLBACK`. Il contient les comptages par état et origine, la file dédoublonnée, les cas obsolètes et leurs motifs, les contributions historiques/courantes, les allocations manuelles, leurs propriétaires concurrents et le détail du concurrent Atlas.

Elles utilisent la photographie historique associée à **la même campagne**. Il serait incorrect de qualifier les contributions anciennes avec le seul état actuel de `LineReview`, car cette ligne est réutilisée entre campagnes.

Outils ajoutés pour cet audit uniquement :

- `tools/audit_reexamen.py inspect` : états, photographies, événements, sources et premières statistiques des trois copies ;
- `tools/audit_reexamen.py native` : signatures natives, contrôle d’unicité et rendu des deux fiches ;
- `tools/audit_reexamen.py diagnostics` : exécution des requêtes fournies ; `--only pending_reasons` sélectionne la ventilation des motifs ;
- `tools/audit_reexamen_tests.py` : recette isolée décrite ci-dessous.

Résultats détaillés locaux dans `.work_app/audit-reexamen-23122026/` : `database-observations.json`, `native-observations.json`, `diagnostics.json`, `diagnostics-pending_reasons.json`, `case-review.html`, `tests.json`. Les fichiers contiennent des données métier et restent locaux.

## Tests ciblés PostgreSQL

**8 tests réussis, en 8,17 secondes**, sans suite complète ni migration. Base dédiée `audit_reexamen_tests`, créée dans le PostgreSQL local 55453 à partir d’une **copie du seul schéma** de PROD. Chaque cas est annulé par les transactions du framework. Aucun test n’écrit dans les trois bases analysées. Les petits JSONL synthétiques ont une ou deux lignes ; aucun rejeu de la campagne volumineuse.

| Cas | Vérification observée |
|---|---|
| AUTO devenue obsolète | Deux petits imports, retrait de l’autorisation AUTO : état brut `VALIDATED`, décision non courante, export exclu, contribution cible absente ; formulaire de révision masqué et message exact du service reproduits. `reopen_review()` passe ensuite à `DRAFT`, ajoute l’historique ; une confirmation MANUAL rétablit contribution et export, sans modifier la photographie source. |
| MANUAL devenue obsolète | Import d’un montant Atlas modifié : décision non courante, ancien montant et historique préservés, cible exclue de l’export et confirmation directe refusée avec demande de réexamen. |
| Changement non significatif | Identifiant technique du candidat Sage modifié : reprise `CARRIED` maintenue. Le cas réel confirme aussi que le changement technique de candidat ne change pas sa signature. |
| Changement significatif de preuve | Preuve Sage de 100 à 120 EUR : aucune reprise active, aucune contribution cible, exclusion de l’export ; photographie source inchangée. |
| Sage réellement affecté ailleurs | Une allocation manuelle active appartenant à une autre ligne provoque le refus « déjà affectée » ; aucun événement de validation ni contribution nouvelle n’est créé, le propriétaire reste intact. |
| Groupe partiellement obsolète | Deux décisions validées, invalidation de fraîcheur injectée sur une seule dans la base de recette : export de la sœur active seulement ; révision de l’obsolète sans changement de la contribution, de l’historique ni de la fraîcheur de sa sœur. Ce cas est synthétique, aucun groupe partiellement obsolète n’est observé dans les copies. |
| Validation active non obsolète | Reste exportable et protégée contre une seconde modification sans révision ; historique et contributions inchangés après refus. |
| Évolution d’une autre ligne du groupe | Petit import avec changement d’un membre : décision individuelle inchangée conservée et reprise `CARRIED`. |

Ces tests constatent le fonctionnement actuel et reproduisent le défaut ; ils ne prétendent pas valider un correctif qui n’a pas été appliqué. Pas de test de charge, navigateur complet ou concurrence supplémentaire pour cet audit.

## Correction minimale proposée et déploiement

1. **Interface :** sortir le formulaire de révision de la condition `actions.confirmed`, en conservant `actions.can_revise` comme condition d’accès. Une validation obsolète doit proposer clairement « Réviser la décision précédente ». Tant qu’elle reste `VALIDATED`, ne pas présenter une confirmation ordinaire comme immédiatement possible.
2. **Service :** conserver la révision motivée via `reopen_review()` avec les mêmes droits, verrous, campagne publiée/courante, versions et signature de contexte fraîche. Conserver le garde-fou de `confirm_individual()` ; préciser au besoin son message pour orienter vers l’action désormais visible. Toute nouvelle confirmation doit repasser par les contrôles de montants, capacité et propriété Sage existants.
3. **Lisibilité :** afficher « Application — automatique » pour cette origine sans auteur humain. Distinguer « décision automatique invalidée par le contrôle courant » d’un changement des champs sources de la ligne, et ne jamais utiliser `CARRIED` seul pour annoncer une validation active.
4. **Règles :** conserver les contrôles d’unicité et d’affectation actuels. Une éventuelle extension de `distinct_accounted` à `MATCH_WITHOUT_LABEL` exige une décision métier séparée, avec vérification de l’écriture distincte et de tous les concurrents. Elle n’est pas nécessaire pour rendre le réexamen humain accessible.

**Migration :** aucune évolution du schéma identifiée pour ce correctif de parcours. Aucun besoin de renommer ou réécrire les états historiques. Une nouvelle transition métier persistante serait un chantier différent, non nécessaire au correctif minimal.

**Données existantes :** après correction, les deux lignes peuvent être traitées individuellement avec motif et nouvelle confirmation. La recette prouve la capacité du service existant à rouvrir une ancienne AUTO obsolète. Ne pas restaurer artificiellement la signature, transformer massivement les `VALIDATED` en `DRAFT`, supprimer les événements ou libérer les affectations des autres lignes. Les 74 `CARRY_PENDING` doivent conserver leur parcours de résolution séparé.

**Nouvel import : non nécessaire pour corriger l’accès à la révision.** Un réimport ne corrige pas le template et recalculerait les mêmes refus avec ces sources et règles. La simulation déjà terminée est conservée pour comparaison. Les écarts de reprise manuelle du rapport précédent restent un sujet distinct à résoudre avant de considérer l’import global validé.

**Stratégie de déploiement proposée, non exécutée :** appliquer d’abord le petit correctif UI et d’affichage sur la branche de développement ; adapter les assertions de rendu des tests ciblés au formulaire désormais visible ; vérifier la révision puis la confirmation sur une copie de la cible et le maintien des protections sur une décision active / une preuve réservée ailleurs ; déployer selon la procédure existante, puis contrôler en lecture seule les compteurs et traiter les deux cas explicitement. Les risques à surveiller sont une réouverture non motivée, une édition directe d’une validation active, un export d’obsolètes et une libération touchant une autre ligne. Un retour arrière du code reste possible sans migration ni modification automatique des données.
