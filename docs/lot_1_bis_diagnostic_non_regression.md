# Lot 1 bis — Diagnostic des imports

## Synthèse et décision

Le diagnostic est réalisé sans correction applicative ni modification des tests existants. Les deux erreurs ODG sont reproduites avant et après le lot 1 : elles ne sont pas introduites par ce lot. Le remplacement explicite d'une association automatique échoue en contrôlant un ancien groupe devenu vide. Le second test s'arrête avant la reprise de campagne qu'il devait vérifier.

1. **Clôture du lot 1 sans réserve : non.** Aucune régression financière n'est constatée dans les trois scénarios comparés ; le worker passe. Les variations d'ordre existent sans changement de version, mais le déclencheur précis des deux cas collectifs n'est pas isolé et les conséquences de toutes les variations de signature ne sont pas exhaustivement qualifiées. Ce diagnostic ne prouve pas une régression du lot 1, ni une absence générale de régression.
2. **Risque métier préexistant avant production : oui.** Le remplacement ODG explicite est bloqué depuis A et accessible depuis l'interface. L'audit et les signatures manquent aussi de reproductibilité. Corriger le premier et arbitrer le second avant un feu vert de production ; ne pas engager silencieusement le lot 2. Les correctifs proposés attendent l'arbitrage du demandeur.

| Sujet | Avant | Après | Cause et preuve | Impact utilisateur | Risque | Action recommandée |
|---|---|---|---|---|---|---|
| ODG : remplacement manuel | ValidationError | Même erreur | Clé SAGE en mémoire périmée après libération ; nouvelle cible équilibrée | Remplacement explicite impossible | Élevé, préexistant | Relire les cibles après recalcul ; valider les tests d'origine et le HTTP |
| ODG : reprise annoncée par le test | Échec avant N+1 | Même étape d'échec | Même clé périmée ; import suivant jamais atteint | Décision manuelle bloquée ; ce test ne valide pas la reprise | Élevé, préexistant | Même correction, puis atteindre réellement N+1 dans le test |
| Collectif : diagnostics stables | Variante 40/60 dans la référence ancienne ; 60/40 dans les nouveaux A | Deux variantes en B/B | Lectures sans ordre et listes signées ; point de déclenchement précis non isolé | Ordre d'audit et signatures variables ; montants par ligne identiques | Modéré, mécanisme préexistant ; impact complet à qualifier | Stabiliser l'ordre après arbitrage, tester signatures et reprise |
| Collectif : contrôle devenu incertain | Variations A/A | Variations B/B | Même mécanisme ; ordre initial des validations inversé | Historique variable ; invalidation correcte des deux lignes en N+1 | Modéré, préexistant | Même investigation et tests de permutations |
| Reprise de parts | Reproduit en A/A isolé | Reproduit en B/B isolé | DISTINCT sans ORDER BY renvoie des lignes dans l'ordre inverse, puis les liens sont créés dans cet ordre | Audit/PK de liens/signatures variables ; parts et fraîcheur préservées dans les témoins | Modéré, préexistant | Ordonner les sources de reprise, sans réécrire les événements historiques |
| Worker PostgreSQL | 41 réussites | 41 réussites | Verrous, génération, crash réel et reprise vérifiés | Pas de doublon/publication partielle observé | Maîtrisé sur le périmètre local testé | Conserver ces tests ; validation plateforme distincte avant production |

## Versions, isolation et preuves

Référence A : `1339ddd41dc0ff51b4db3a946629c83b1f91a00d`, branche de travail `dev-feature-export`. HEAD correspond toujours à cette référence. B : copie de A avec uniquement les trois fichiers applicatifs du lot 1 : `imports_app/metrics.py`, `reconciliation/campaigns.py`, `reconciliation/import_statistics.py`. Aucune évolution applicative ultérieure trouvée. Reconstruction par `git archive` dans `.work_app/lot1bis/A` et `B` ; tests additionnels identiques, séparés du code applicatif. Empreintes et état initial : `.work_app/lot1bis/manifest.json`. Aucun changement de branche ni checkout du répertoire de travail.

Les outils et livrables du lot 1 ainsi que l'audit préexistant sont conservés. Les copies utilisent les interpréteurs existants en lecture seule ; une jonction `.venv` permet aux générateurs synthétiques des tests d'utiliser leur chemin habituel. Aucun fichier `.env` réel copié. Connexions forcées par `config.import_test_settings`, fichiers/jobs temporaires, filesystem, Cellar neutralisé. Cible PostgreSQL vérifiée après création et dans les paramètres transmis aux enfants : serveur local 127.0.0.1:55441, base `test_lot1_import_test`, conteneur dédié sans volume applicatif, PostgreSQL 18.7. SQLite en mémoire.

Python 3.12.0, Django 6.1.3, psycopg 3.3.9, SQLite 3.42.0, Windows 11 ; versions consignées par exécution. PostgreSQL Docker : 2 CPU, 2 Go, tmpfs 1 Go. `PYTHONHASHSEED=0`, DEBUG désactivé. UUID aléatoires conservés dans les captures brutes. Délai global par suite 720 s, SQL 20 s, verrou 10 s, transaction inactive 60 s. Les processus enfants du test d'arrêt réel disposent de bornes 20 s d'attente + 10 s de collecte, puis sont tués ; les threads concurrents ont des attentes explicites. Aucune maintenance/base applicative consultée ; aucun benchmark, worker permanent, import réel, déploiement, migration sur base existante, commit ou push. Le conteneur dédié a été supprimé après les tests.

## Ce que signifie l'activation ODG

Il s'agit de rapprocher automatiquement des lignes Atlas comptabilisées et des écritures SAGE dans un groupe justifié par les règles ODG, puis de matérialiser son contrôle équilibré. Cela ne crée pas une ventilation individuelle inventée ni une validation manuelle par un contrôleur.

`OdgTests.activate()` est un raccourci de test : `initialize_controls()` puis `apply_odg_cascade()`. L'opération existe réellement : la finalisation d'import l'appelle après la reprise des décisions, et la commande administrative `apply_odg_cascade --campaign …` permet une activation explicite sur une campagne courante. Aucun bouton d'activation distinct n'est invoqué par ces tests ; la commande n'a pas été exécutée dans ce diagnostic.

Une proposition du moteur ne signifie pas à elle seule une réservation. Une validation courante avec contribution peut réserver une référence SAGE ; un lien manuel actif réserve ses parts exactes. Une source déjà comptabilisée peut aussi rendre une écriture indisponible sans allocation individuelle. Une allocation active périmée reste réservée jusqu'à révision explicite. Brouillon et refus ne doivent pas conserver d'allocation active. Le remplacement exclut sa propre ancienne part du solde par écriture ; il ne libère pas les parts des autres lignes.

Ordre réel d'un remplacement : verrou campagne et contrôle droits/version → sélection et solde → exigence de remplacement explicite → lien/allocations et miroir de revue → `_finish` et recalcul → libération du groupe ODG et restauration des clés sources → contrôle de capacité final. Tout reste dans une transaction atomique. Lors d'un nouvel import : contrôles initiaux → reprise des actions humaines → cascade ODG → contrôles et cadrage ; les sources historiques restent intactes.

## Les deux erreurs ODG chiffrées

Écriture synthétique SAGE `ODG001`, ligne comptable 1, montant +100 €, projet P, exercice 2026. Premier test : ligne Atlas `A`, +100 €. Second test : ligne `ODG_IMPORT`, +100 €. Même défaut sur A et B, PostgreSQL et SQLite.

| Étape et campagne | Atlas | SAGE | Capacité de référence | Affectations et statut | Part libérée | Disponible calculé | Demandé | Attendu / observé |
|---|---|---|---:|---|---:|---|---:|---|
| N, cascade initiale | A | ODG001/1 | +100 € | Groupe ODG automatique, Atlas comptabilisé +100 ; aucune ManualAllocation | 0 | Pièce affichée 100 − 100 − 0 = 0 € ; par écriture, propre ligne exclue : 100 € | — | Groupe équilibré, obtenu |
| N, remplacement non explicite | A | ODG001/1 | +100 € | Même groupe | 0 | Même état | +100 € | Refus explicite attendu et obtenu |
| N, remplacement explicite, avant contrôle final | A | ODG001/1 | Nouvelle cible +100 € ; ancien groupe : référence absente | Une allocation manuelle active +100 créée, ancienne clé ODG libérée ; modifications encore non commitées | Groupe entier +100 € | Nouvelle cible : 100 − 100 − 0 = 0 € après affectation ; ancienne clé : indéterminé, SAGE null | +100 € | Remplacement attendu ; refus car contrôle de l'ancienne clé vide |
| N, cascade initiale | ODG_IMPORT | ODG001/1 | +100 € | Groupe automatique +100, aucune allocation individuelle | 0 | Pièce 0 € ; propre écriture remplaçable 100 € | — | Groupe équilibré, obtenu |
| N, remplacement explicite | ODG_IMPORT | ODG001/1 | Nouvelle cible +100 € ; ancienne référence absente | Allocation +100 et audit provisoires ; aucune autre ligne consommatrice | +100 € | Nouvelle cible 0 € après affectation ; ancienne clé indéterminée | +100 € | Refus avant création/import de N+1 |

La lecture `selection_summary` rend explicite la différence entre le disponible global affiché (0 € : la ligne est déjà comptabilisée) et le solde de remplacement par écriture (100 € : sa propre réservation est exclue). Cela n'autorise pas une consommation supplémentaire de 100 € par une autre ligne.

Cause précise : la liste `entries` provient de la sélection avant recalcul. `recalculate()` appelle `release_groups()`, qui change en base les `control_key` de CampaignInventory et CampaignSageEntry. `_finish()` recharge l'inventaire, mais `confirm_inventory_link()` construit ensuite `target_keys` à partir des instances SAGE déjà chargées, dont la clé est restée celle du groupe ODG. `_assert_capacity()` examine donc un contrôle retiré (`odg_released`, INDETERMINE, sage_total null), au lieu de la cible restaurée. L'exception survient après l'écriture provisoire du lien et de l'audit, qui sont annulés avec la transaction. Aucun double comptage +200 € n'est observé dans cette erreur ; c'est une mauvaise cible de contrôle.

Formule du contrôle final : refus si état INDETERMINE/EXCLU, montant absent, ou `abs(accounted_total + confirmed_sent_total) > abs(sage_total) + tolerance`. Tolérance de campagne 0,01 €. Le disponible signé affichable est `sage_total − accounted_total − confirmed_sent_total`, sauf contrôle ambigu/exclu : disponible indéterminé. Les parts sont des Decimal signés, sans arrondi opportuniste ; sélection cohérente en signe, précision maximum neuf décimales, capacité exacte par écriture sans tolérance, différence sélection/référence bornée à 0,01 €. Périmètres : campagne, projet, exercice, éligibilité et identité SAGE univoque. Le contrôle final conserve la tolérance de pièce, distincte du plafond exact de chaque écriture.

Verdict pour chacune : **préexistante ; défaut applicatif**, et non donnée de test incompatible ou contrôle légitime de dépassement. Le contrat explicite de remplacement et le formulaire UI rendent ce parcours accessible. Le témoin HTTP séparé confirme le même blocage ; le service n'est pas appelé avec un état impossible à produire normalement. Le second test ne démontre ni succès ni échec de la reprise N→N+1 : il n'atteint pas `import_bundle`.

Correction minimale proposée, non appliquée : après `_finish`, relire les clés courantes des seules écritures sélectionnées avant `_assert_capacity`, en conservant verrou, transaction et tous les contrôles. Risque : vérifier toutes les cibles après libération/recléage, y compris anciennes pièces et groupes multiligne, sans autoriser une surconsommation. Preuve attendue : les deux tests d'origine passent, témoin HTTP passe, 60/40/+1 reste bloquant au dernier euro, refus/annulation/reprise et rollback intégral inchangés. Aucun arbitrage fonctionnel n'est nécessaire pour accepter un remplacement explicitement autorisé ; une politique différente exigerait de revoir le contrat et l'interface, pas seulement les tests.

## Brouillon, refus et capacité réellement consommée

Témoins additionnels distincts des tests d'origine : `CapacityWitnesses` et `DraftWitnesses`. Dans le témoin partiel, +100 € SAGE et trois lignes envoyées à SAGE : +60, +40 et +1. Après +60, reste +40 ; après +40, reste 0 ; tentative +1 rejetée, deux seules allocations actives pour +100 au total. Les sources envoyées ne sont pas comptées comme déjà comptabilisées.

Parcours brouillon → refus → nouvelle validation sur une écriture +1 575 € initialement entièrement disponible : aucune allocation active après brouillon/refus, confirmation de la part +630 € acceptée. Variante : un consommateur synthétique distinct réserve réellement +1 575 € avant la nouvelle confirmation ; solde 0 et part +630 refusée avec « déjà affectée ». Le message provient ici de `entry_balances`/`selection_summary`, avant le contrôle final de pièce, avec capacité effectivement épuisée. Il ne partage pas la cause de la clé ODG périmée. L'autre message similaire dans `multiple_review.diagnose_plan` protège des références revendiquées par des contributions courantes : ressemblance textuelle insuffisante pour assimiler les causes. Aucun incident utilisateur réel n'est accessible dans ce périmètre synthétique ; pas de conclusion universelle sur tous les anciens messages.

Les premiers témoins de diagnostic contenaient deux erreurs de montage, conservées dans les journaux initiaux : sources partagées déjà comptabilisées dans le témoin 60/40, et request_id manquant dans le POST HTTP. Seuls ces nouveaux témoins ont été corrigés (sources explicitement Envoyé SAGE et UUID du formulaire) ; aucun test, donnée ou attendu existant modifié.

## Worker PostgreSQL

Classe `imports_app.test_resumable.PostgreSQLRunnerTests` réellement exécutée sur A et B, sans skip, avec les deux tests `ConcurrentIntercampaignTests` et les tests `IntercampaignTests` : **41 réussites par version**. La classe worker comprend ses dix tests propres et les douze tests hérités de ResumableImportTests ; ne pas compter l'héritage comme des scénarios distincts supplémentaires.

Couverture effective : verrou de session advisory anti-concurrence et refus du second worker ; session perdue et zombie ne pouvant écraser la nouvelle génération ; backend PostgreSQL réellement terminé ; processus réellement tué avant/après commit ; checkpoint durable et reprise sans doublon ; reprise du même UUID ; abandon HTTP pendant publication ; échec de finalisation et source absente récupérables ; backoff ; abandon entre lots et avant publication ; ancien état publié et revues conservés ; staging non visible via Campaign.objects ; décision utilisateur pendant staging reprise depuis son dernier état ; résolution concurrente idempotente et refus d'une résolution devenue obsolète après publication.

Les enfants du test de crash utilisent la base de test, l'hôte/port et les fichiers temporaires du parent, explicitement réinjectés dans leur environnement. Ils exécutent A ou B depuis leur copie, sans remplacement en mémoire limité à une fonction. Pas de worker distant ni stockage S3 testé. Limites : mono-serveur PostgreSQL local, pas multi-pod réseau, panne de stockage distant, bascule HA ni charge de production. L'assertion du verrou et les contrôles de génération valident la prise en charge unique dans ces scénarios ; aucune preuve exhaustive de toutes les interleavings concurrentes.

## Comparaisons PostgreSQL

Le protocole utilise des bases recréées à chaque exécution, dans l'ordre A, A, B, B, A, avec les mêmes 189 tests communs et le même ordre de découverte. Cela fournit A/A, B/B, A/B et B/A, sans substituer une seule fonction de B dans A. L'ordre est conservé dans `order.json`. Le journal ancien permet de retrouver 188 identifiants en début de ligne, dans le même ordre ; le 189e (ANALYZE nominal) est intercalé dans une sortie de journal et présent dans la liste complète. Les tests de métriques spécifiques ajoutés après lot 1 sont exclus de ce protocole commun.

Chaque test produit une capture brute avant rollback : identifiants réels synthétiques, dates, signatures, montants et événements, y compris les campagnes staging via `all_objects`. Les objets sont énumérés par PK pour comparer les captures, ce qui ne réordonne aucun événement applicatif. Des observations séparées gardent les SQL synthétiques et leur appelant uniquement pour les cas ciblés. Ces textes restent privés, aucun SQL ni contenu de décision n'est publié dans le JSON de synthèse.

La comparaison secondaire réutilise explicitement le rapprochement du lot 1 : UUID techniques, empreinte du fichier généré, durées et en-tête technique ; tri des UUID jobs/prévisualisations selon leur création ; id de projection reconstruisible ReviewControlContext ; enveloppe de jeton signé après vérification de son request_hash et conservation des claims ; rapprochement cohérent des identifiants de demande collective. Aucune signature métier/source, montant, date fonctionnelle ni séquence d'événements supprimée. Les modèles projects et ImportRevision restent dans le brut et sont hors de cette comparaison secondaire compatible avec celle du lot 1. Les anciennes captures privées ne fournissent que leur version déjà normalisée : le brut original ne peut pas être reconstitué ; le nouveau brut est conservé intégralement.

Une troisième lecture rapproche explicitement les parts et décisions par clé métier : ligne via ReconciliationTransaction.business_key, allocation via campagne/ligne/référence SAGE, contributions via ligne et contrôle. Ce n'est pas un remplacement de la comparaison brute : les signatures, l'ordre global des événements et leurs dates restent des résultats distincts et ne sont jamais déclarés égaux par ce rapprochement.

### Ce qui est déjà expliqué par les traces

Les trois tests n'échouaient pas dans leurs assertions ; leurs différences provenaient de la comparaison des objets après leur exécution. Le premier champ différent des captures du lot 1 est `CampaignGlobalControl.data.confirmed_allocations[0].amount` pour les deux collectifs (40/60 inversés dans la liste), et `CampaignAction[2].after.decision.effective.amount` pour la reprise partielle (actions 630/945 interverties). Cela ne signifie pas que le montant d'une même ligne est passé de 40 à 60 ou de 630 à 945 : il faut identifier la ligne avant de comparer.

La chaîne concernée contient plusieurs lectures sans `ORDER BY` : membres CampaignReview dans `apply_collective_validations`, contributions dans `campaign_controls`, inventaires DISTINCT dans `_sources` et `_carry_legacy_actions`, puis itération des dictionnaires/plans dans `carry_decisions`. Les modèles concernés n'imposent pas de tri par défaut. Les traces SQL confirment l'absence de tri dans les lectures observées. Les listes confirmed_allocations/business_provenance sont ensuite conservées dans le document signé ; `digest` trie les clés d'objet JSON, mais pas les éléments des listes. Leur permutation change donc effectivement la signature. `recalculate` compare les documents entiers et peut incrémenter current_version/current_updated_at si seul cet ordre change. Ce risque est distinct d'une variation financière.

Exemple A/A effectivement observé pour `test_unknown_control_invalidates_all_carried_auto` : validations initiales des lignes 2 (+60 €), puis 1 (+40 €), contre 1 puis 2 dans l'autre exécution. Les instants contrôlés .000032 et .000037 sont attribués aux lignes dans cet ordre. Les invalidations STALE ultérieures restent 1 puis 2. Dans les deux exécutions, les deux décisions de N restent courantes dans leur photographie, celles de N+1 sont non courantes et aucune contribution de N+1 ne subsiste. Les dates et l'ordre ne sont pas normalisés.

`test_stable_diagnoses…` modifie volontairement les contributions à 999 après validation pour vérifier que le cache ne fuit pas. Cet état de fin de test ne constitue pas un scénario financier publié normal ; les valeurs exactes restent comparées, sans les corriger.

Dans la reprise partielle, un ordre différent de création des liens peut aussi attribuer des PK différentes à la même ligne. `review.source_snapshot` inclut inventory_link_id dans la base métier signée : les empreintes peuvent donc différer entre deux bases indépendantes tout en restant courantes dans chacune. Une différence de source_signature ne suffit pas à prouver un réexamen indu. Les témoins séparés de troisième campagne vérifient que les parts et la fraîcheur se maintiennent sur leur scénario, sans prétendre couvrir toutes les variantes d'ordre.

Les horloges, séquences de PK, variables globales et caches sont examinés : horloge déterministe réinitialisée par test ; bases fraîches et mêmes séquences de tests ; caches de contribution à portée de contexte ; assertions existantes de cache toujours actives. Les observations et captures elles-mêmes ajoutent des lectures et peuvent influencer le moment des statistiques PostgreSQL ; elles sont identiques dans les comparaisons A/A et B/B. Les UUID et l'ordonnancement des threads ne sont pas déterminisés par PYTHONHASHSEED. Le choix exact du plan PostgreSQL à chaque occurrence n'est pas reconstitué rétrospectivement : il reste une hypothèse de déclenchement de l'ordre variable, pas une preuve d'effet propre au lot 1.

Correction minimale envisageable, non appliquée : ordonner explicitement les collections qui pilotent la création des décisions et des événements selon une clé métier établie, puis produire un ordre canonique des allocations/provenances avant signature. Risques : changer l'ordre réel d'un audit, les signatures existantes et la priorité en cas de ressources concurrentes ; ne pas trier des événements historiques après coup. Si l'ordre doit refléter une priorité financière plutôt qu'une simple stabilité technique, l'arbitrage précis est : **quelle ligne doit être traitée en premier lorsque plusieurs décisions recevables partagent une ressource limitée ?** Tester les permutations d'entrée, les signatures, les événements datés, les parts, les reliquats et la reprise N+2 ; toute évolution de signatures historiques demande une politique explicite. Ce correctif n'est pas assimilé à une simple modification d'attendu.

### Fréquence et réduction du scénario

Chaque cellule compte une différence secondaire sur une comparaison, pas un taux statistique de production. Les quatre comparaisons d'une série réutilisent des exécutions : elles ne sont pas indépendantes.

| Cas | Suite large A/A | B/B | A/B | B/A | Rejeu isolé A/A, B/B, A/B, B/A |
|---|---:|---:|---:|---:|---|
| Diagnostics stables | 0/1 | 1/1 | 1/1 | 0/1 | 0/4 |
| Contrôle incertain | 1/1 | 1/1 | 0/1 | 1/1 | 0/4 |
| Reprise de parts | 1/1 | 0/1 | 1/1 | 0/1 | 3/4 |

La référence historique A du lot 1 et le nouveau A donnent aussi les deux variantes des diagnostics stables (40/60, puis 60/40), sans changement applicatif. Cela et les variations B/B écartent l'interprétation « toute différence entre avant et après est une régression introduite ». Pour les collectifs, la lecture sans ordre et la propagation aux listes/signatures sont établies ; l'occurrence exacte du changement d'ordre n'est pas expliquée intégralement. Ils restent classés **variabilité reproduite, déclencheur précis non isolé**, mécanisme présent avant lot 1. Un effet indirect du rythme d'exécution ou de l'observation sur l'occurrence n'est pas exclu.

La réduction testée aux modules `test_campaigns`, `test_collective_validation`, `test_partial_allocation` passe en A et B : 55 tests chacun, aucune différence secondaire entre les 55 captures. Elle ne reproduit pas les écarts collectifs de la suite large. Aucun ensemble minimal de tests précédents n'a donc été identifié pour ces deux cas ; l'influence précise de l'état physique/statistique laissé par la suite reste à isoler. Pour les parts, aucun test précédent n'est nécessaire : les trois cas ciblés seuls suffisent à reproduire le défaut en A/A et B/B. Les assertions des trois cas passent dans les cinq rejeux isolés.

Premier point directement observé dans le reproducer des parts : la même lecture DISTINCT de `_sources` retourne les inventaires synthétiques 1762614 puis 1762615 dans un A, et 1762615 puis 1762614 dans l'autre A. Aucun ORDER BY. Les plans estimés des sondes séparées A/B (EXPLAIN sans ANALYZE, sans changement de paramètre) montrent notamment un agrégat de hachage pour ces lectures DISTINCT ; la projection avec acteurs contient aussi la colonne password dans la clé de groupement. Django crée un mot de passe inutilisable avec suffixe aléatoire lorsque `create_user` n'en reçoit pas : les données techniques initiales ne sont donc pas totalement déterministes, malgré l'horloge et PYTHONHASHSEED. Cela fournit un facteur concret de variabilité de la projection hachée ; le rôle causal exclusif du suffixe n'a pas été testé et aucun mot de passe n'est publié. Le défaut démontré est de dépendre d'un ordre SQL non garanti, quelle que soit sa source précise.

Pour ce reproducer, les montants par ligne, parts, contributions et soldes sont strictement égaux. Les liens sont créés dans l'ordre retourné, leurs PK peuvent se permuter entre lignes, les source_signature et les dates/événements diffèrent alors réellement. Les captures rapprochées conservent ces différences : elles ne suppriment ni les signatures ni les dates. La fraîcheur des photographies et les témoins N+2 restent corrects. Aucun réexamen indu n'est démontré, mais une sécurité fondée uniquement sur les totaux serait insuffisante.

Les reprises vers une troisième campagne passent dans les deux moteurs, en A et B : parts +630/+945 conservées et photographies courantes ; les confirmations collectives restent VALIDATED/AUTO et courantes dans leur témoin. Il s'agit de témoins distincts, pas d'une validation de toutes les permutations de la suite large.

Les trois cas passent aussi en A/B sans les observations supplémentaires (ni wrapper de capacité/sélection, ni trace SQL/résultats), avec horloge réelle. Les captures restent effectuées après le test. Montants, affectations et fraîcheur sont égaux ; les dates réelles diffèrent naturellement et sont conservées. Cela ne démontre pas une égalité brute et ne suffit pas à exclure tout effet du harnais sur l'ordre des collectifs. Les outils ont été enrichis après la matrice pour tracer l'ordre des résultats, vérifier les chemins des modules et obtenir les plans : A/B utilisent le même dispositif à l'intérieur de chaque série, sans prétendre reproduire la fréquence exacte d'une série à l'autre.

### Autres écarts découverts

Les comparaisons larges trouvent respectivement 8, 7, 7 et 5 tests différents après rapprochement technique, pas seulement les trois sujets initiaux. Les noms complets et premiers champs sont dans `lot_1_bis_diagnostic_mesures.json`. Parmi eux : ordre d'événements et de contributions dans d'autres tests collectifs ; signatures lors de révision/annulation et de correction groupée ; diagnostics intermédiaires dans `AutomaticTests.test_fuzzy_distinct_entries_on_same_piece_are_auto` ; gagnant différent dans `ConcurrentPartialAllocationTests.test_two_confirmations_cannot_consume_the_same_balance`.

Le dernier test autorise explicitement qu'une seule des deux confirmations concurrentes gagne : comparer ses états finaux comme un scénario séquentiel déterministe crée un faux critère d'équivalence. Le refus de la seconde consommation reste vérifié. Les autres écarts supplémentaires ne sont pas intégralement diagnostiqués individuellement dans ce lot ciblé ; ils restent une limite et une raison supplémentaire de ne pas délivrer une preuve globale. Aucun montant ni signature n'a été normalisé pour les éliminer. Une investigation ultérieure doit séparer ordre d'audit, diagnostics intermédiaires et différence de décision effective avant toute correction ou changement d'attendu.

## Résultats et reproduction

| Série définitive | A | B | Ignorés |
|---|---|---|---:|
| Suite large commune | 3 × 189 : 186 réussis, 1 échec ANALYZE attendu, 2 erreurs ODG à chaque passage | 2 × 189 : 187 réussis, 2 erreurs ODG à chaque passage | 0 |
| Worker + reprise/concurrence intercampagnes | 41 réussis | 41 réussis | 0 |
| ODG + six témoins supplémentaires, SQLite | 6 réussis, 2 erreurs ODG | 6 réussis, 2 erreurs ODG | 0 |
| ODG + six témoins supplémentaires, PostgreSQL | 6 réussis, 2 erreurs ODG | 6 réussis, 2 erreurs ODG | 0 |
| Trois cas PostgreSQL isolés | 3 passages × 3 réussis | 2 passages × 3 réussis | 0 |
| Préfixe réduit | 55 réussis | 55 réussis | 0 |
| Horloge réelle, observations supplémentaires désactivées | 3 réussis | 3 réussis | 0 |
| Sonde de plan sans ANALYZE | 1 réussi | 1 réussi | 0 |

Les premiers montages des seuls témoins nouveaux et les rejeux SQLite intermédiaires sont aussi conservés dans le JSON/journaux. Ils ne remplacent pas les séries définitives. Les tests existants n'ont reçu aucun changement d'attendu ni de donnée.

Depuis la racine, commandes exécutées avec `app-suivi-reconciliation/.venv/Scripts/python.exe` :

```text
-m tools.lot1bis_diagnostic prepare
-m tools.lot1bis_diagnostic start
-m tools.lot1bis_diagnostic odg
-m tools.lot1bis_diagnostic worker
-m tools.lot1bis_diagnostic matrix
-m tools.lot1bis_diagnostic finish
-m tools.lot1bis_compare
-m tools.lot1bis_diagnostic stop
```

La préparation nécessite les jonctions de lecture `.work_app/lot1bis/A/.venv` et `B/.venv` vers `.venv` de la racine pour les générateurs existants. Elles ont été créées avec `New-Item -ItemType Junction`. `prepare` et les noms d'exécution existants refusent l'écrasement ; ne pas effacer les preuves pour rejouer. Un rejeu individuel peut utiliser un nom neuf, par exemple :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot1bis_diagnostic run reconciliation.test_odg.OdgTests.test_manual_replacement_is_explicit_and_no_double_assignment reconciliation.test_odg.OdgTests.test_real_import_then_manual_link_carried_before_next_odg_activation --version A --engine sqlite --name nouveau-rejeu-odg-A

app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot1bis_diagnostic run reconciliation.test_collective_validation.CollectiveTests.test_stable_diagnoses_share_reads_and_do_not_leak_into_later_decisions reconciliation.test_collective_validation.CollectiveTests.test_unknown_control_invalidates_all_carried_auto reconciliation.test_partial_allocation.PartialAllocationTests.test_shared_parts_carry_to_unchanged_campaign --version B --engine postgresql --name nouveau-rejeu-cible-B
```

Pour PostgreSQL, recréer préalablement un conteneur dédié selon le runner, dans un espace d'étude neuf : le serveur de cette étude est supprimé. Les mêmes commandes `run` avec `--real-clock --no-observe` produisent le contrôle sans observations supplémentaires. Les sondes `plan-probe-A/B` utilisent le seul test `reconciliation.test_partial_allocation.PartialAllocationTests.test_shared_parts_carry_to_unchanged_campaign`, avec `LOT1BIS_EXPLAIN=1`. Aucun EXPLAIN ANALYZE exécuté. Les détails exacts de chaque commande, labels complets, ordre et durées figurent dans chaque `command.json`, `order.json`, `result.json` et dans le JSON public de synthèse.

La suite worker appelle `imports_app.test_resumable.PostgreSQLRunnerTests`, `reconciliation.test_intercampaign_concurrency` et `reconciliation.test_intercampaign`. Les dix tests propres du worker sont :

```text
imports_app.test_resumable.PostgreSQLRunnerTests.test_http_cancel_during_long_publication_rolls_back_without_waiting_for_worker
imports_app.test_resumable.PostgreSQLRunnerTests.test_terminated_backend_rolls_back_batch_and_new_owner_resumes
imports_app.test_resumable.PostgreSQLRunnerTests.test_failed_finalization_remains_manually_resumable
imports_app.test_resumable.PostgreSQLRunnerTests.test_missing_source_waits_for_manual_recovery
imports_app.test_resumable.PostgreSQLRunnerTests.test_transient_failure_has_backoff
imports_app.test_resumable.PostgreSQLRunnerTests.test_process_killed_before_and_after_commit_resumes_without_duplicates
imports_app.test_resumable.PostgreSQLRunnerTests.test_lost_worker_session_cannot_write_again
imports_app.test_resumable.PostgreSQLRunnerTests.test_zombie_does_not_overwrite_new_worker_generation_on_failure
imports_app.test_resumable.PostgreSQLRunnerTests.test_worker_recovers_active_job_with_same_uuid
imports_app.test_resumable.PostgreSQLRunnerTests.test_second_worker_is_rejected
```

Les douze tests hérités de ResumableImportTests et les dix-neuf tests intercampagnes sont consignés sous leur nom complet dans les journaux et les listes d'ordre, sans les confondre avec des skips. Les échecs de référence ANALYZE sont attendus pour A, le lot 1 corrigeant précisément ce journal ; ce lot bis ne retouche pas cette correction.

Fichiers ajoutés par le lot bis uniquement : `tools/lot1bis_diagnostic.py` (copies/serveur/exécution bornée), `tools/lot1bis_runner.py` (observations/captures brutes), `tools/lot1bis_cases.py` (six témoins synthétiques séparés), `tools/lot1bis_compare.py` (comparaison sans effacement du brut), ce rapport et `docs/lot_1_bis_diagnostic_mesures.json`. Artefacts privés sous `.work_app/lot1bis`, sans données applicatives réelles. Les trois fichiers applicatifs du lot 1 restent identiques à leur empreinte initiale B ; les tests existants restent identiques à A. Ruff et `git diff --check` passent pour les nouveaux outils ; aucun nouveau diff applicatif ni migration. Le travail s'arrête à ce diagnostic.
