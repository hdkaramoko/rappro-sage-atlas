# Audit de la contrainte d’inversion de signe

Date : 27 décembre 2026. Branche : `dev-feature-erreur-signe`.

## 1. Synthèse et verdict

**Une évolution transverse ciblée est nécessaire, d’ampleur moyenne.** La conservation du signe est une validation serveur partagée, documentée et testée. Ce n’est ni une simple restriction d’écran, ni une contrainte SQL interdisant les montants négatifs. Les calculs savent manipuler des montants signés ; en revanche, les réservations SAGE, les reprises et certains consommateurs distinguent explicitement le motif `AMOUNT`.

Recommandation : conserver `Montant erroné` et introduire `Erreur de signe` (`SIGN_ERROR`), calculé depuis la source immuable, avec commentaire obligatoire et protections serveur. Commencer par les lignes complètes sans ventilation ni décision active, avec preuve SAGE non ambiguë. Les situations plus complexes doivent passer par un réexamen explicite. Ne pas supprimer globalement le contrôle de signe.

Les sept cas sont confirmés dans la base SQLite locale : une ligne Atlas Comptabilisé positive et une écriture SAGE négative par pièce, sans correction, lien manuel ou ligne de revue existants. L’écart cumulé est exactement **18 806,10 €**. Cela ne démontre pas à lui seul une erreur Atlas : l’extraction Atlas d’origine et la convention métier doivent encore être rapprochées.

**Aucun correctif implémenté.** Seul ce rapport est créé.

## 2. Constats techniques

Les chemins ci-dessous sont relatifs au dépôt. Sauf indication contraire, les modules applicatifs sont dans `app-suivi-reconciliation/reconciliation/`.

### Parcours de correction et portée

| Étape | Référence | Constat |
|---|---|---|
| Saisie | `business_forms.py:27`, `AdjustmentForm` | Motifs issus du modèle ; Decimal à 18 chiffres et deux décimales. Le montant est obligatoire pour `AMOUNT`. Le commentaire général est facultatif. |
| Écran | `templates/components/incomplete_correction.html:4` sous `app-suivi-reconciliation/` | POST explicite `action=correct`, source et correction distinctes. |
| Vue | `business_views.py:25`, `inventory_detail`, traitement vers les lignes 127–134 | Nettoie le formulaire, appelle le service, restitue les erreurs métier. |
| Service | `business.py:305`, `correct_inventory` | Transaction, droits, campagne courante publiée, présence, réexamen préalable, verrouillage, version et idempotence. |
| Validation | `business.py:281`, `validate_adjustment`, message exact ligne 298 | Pour `AMOUNT`, rejette si `original * value < 0`. Cette fonction est aussi appelée dans les aperçus et reprises. |
| Persistance | `models.py:624`, `AtlasAdjustment` | Relation unique avec la ligne de campagne, montant signé nullable, motif, version, auteur, commentaire et date. |
| Recalcul et audit | `business.py:251`, `_finish` ; `business.py:114`, `recalculate` | Recalcule les clés anciennes/nouvelles, actualise le cadrage des projets concernés et conserve avant/après dans `CampaignAction`. |

Référence effectivement utilisée : `source_amount` (`business.py:24`), **pas le montant corrigé précédent ni le retenu**. Pour Comptabilisé : champ de campagne, par défaut `total_sage_charges`. Pour une ligne avec pièce/date et charges SAGE connues : charges SAGE Atlas ; sinon charges projet. En cas de source absente sur une ligne incomplète, le contrôle se rabat sur les charges projet (`business.py:295`).

Le contrôle `< 0` autorise aujourd’hui zéro et n’interdit pas une correction non nulle depuis une source zéro. Une source inconnue ne déclenche pas ce contrôle. Il ne faut donc pas interpréter le message comme une égalité stricte des fonctions signe dans tous les cas.

Le modèle, la migration `0020_lot2_business_actions.py:74` et le schéma SQLite consulté ne portent pas de CHECK de conservation du signe. Le schéma local d’`AtlasAdjustment` comporte notamment unicité de `inventory_id`, clés étrangères et version positive ; le signe est protégé par le service. Un `save()` direct n’équivaut pas à cette validation métier.

### Origine de la règle

`git log -S` et `git blame` attribuent le contrôle au commit **79e6ab98b3abcc642e570bff715db2650dcfd54f**, du 6 novembre 2026, « Mise en place du rapprochement manuel et recalcul automatique des contrôles après validation, refus, action ». L’extraction de la validation dans une fonction partagée date du commit `e9fe595f` ; le repli pour incomplets apparaît avec `e17befcc`.

`docs/lot2_sage_atlas.md:78` documente explicitement le montant de même signe. `test_business.py:196`, `BusinessTests.test_wrong_sign_precision_reason_and_partial_selection_are_rejected`, attend le rejet de `-4000` depuis une source positive, sans audit ni allocation créés.

**Justification confirmée :** choix contractuel du Lot 2 distinguant correction financière, exclusion et confirmation SAGE. **Justification non retrouvée :** décision métier expliquant pourquoi une erreur de signe réelle ne pourrait jamais être corrigée. Présenter cette interdiction comme une obligation comptable universelle serait une hypothèse.

### Contrôles apparentés et code partagé

- `partial_allocation.py:101`, `assigned_amounts` : montant non nul, borné, précision maximale de neuf décimales, même signe que l’écriture SAGE et valeur absolue au plus égale à celle-ci.
- `partial_allocation.py:12`, `entry_balances` : soldes signés ; les allocations actives périmées restent réservées jusqu’à révision explicite. Les lignes générées, contributions courantes et sources Comptabilisé peuvent bloquer une écriture.
- `business.py:400`, `selection_summary` : refuse des parts de signes mixtes, vérifie disponible signé et somme dans la tolérance. `confirm_inventory_link` (`:509`, contrôle vers `:542`) vérifie aussi le signe et la concordance retenu/somme.
- `business.py:491`, `_assert_capacity` : contrôle les montants consolidés et refuse les preuves ambiguës ou surconsommations. Ce contrôle n’est pas appelé directement par `correct_inventory` : son existence ne suffit pas à sécuriser une nouvelle inversion.
- `business_calculation.py:38`, `business_inputs` : applique la correction sans réécrire la source ; une association dont montant/version ne correspondent plus devient non courante.
- `reconciliation_contract/sage_inventory.py:194–226` : consommations partielles, plafonds absolus, cohérence du signe des preuves et calcul signé `C + E − S`. `piece_coherence.py:90` vérifie également les signes des montants rapprochés.
- JavaScript : `static/js/partial-allocation.js:41–43` sous l’application contrôle le signe et le disponible des **allocations** avec des entiers exacts. Aucun contrôle équivalent de conservation du signe de la correction n’a été identifié dans les scripts de l’écran inspectés (`business_modes.js`, `incomplete_workflow.js`, `partial-allocation.js`).
- Appelants partagés : `incomplete_workflow.py:38,50,100`, `review_operation.py:170,181`, `intercampaign.py:223`, `business_carry.py:153` et résolution de réexamen. Les actions financières utilisent également le parcours de correction/confirmation. Une modification du validateur affecterait ces parcours.

## 3. Vérification du cas métier

### Source et méthode

Base examinée : `app-suivi-reconciliation/db.sqlite3`, ouverte par URI SQLite `mode=ro` et `PRAGMA query_only=ON`, sans démarrer Django. Campagne 1, courante, publiée, inventaire `FULL`, exercice 2026, générée le **15 décembre 2026**, politique `amount_field=total_sage_charges`, tolérance `0.01`.

Les requêtes SAGE ont ciblé les pièces ; les lectures Atlas ont utilisé leurs clés de contrôle indexées. Les corrections, liens, événements et revues ont été vérifiés pour les sept identités. Aucun import, reconstruction ou parcours exhaustif des JSON de campagne.

Les deux bases PostgreSQL du conteneur local existant (`postgres`, `equinoxe_dev`) n’ont pas fourni de tables applicatives publiques lors des vérifications. Aucune infrastructure n’a été créée. Les copies SQLite ont seulement été identifiées par leur schéma/campagne ; l’analyse métier utilise `db.sqlite3`.

### Résultats

Projet commun : **21PSE0C325**. Date comptable commune : **15 octobre 2026**. Chaque pièce possède exactement une écriture SAGE retrouvée et une ligne Atlas rattachée à sa clé de contrôle.

| Pièce | ID inventaire / ID Atlas | ID SAGE | Atlas source et retenu (€) | SAGE (€) | Écart (€) |
|---|---|---:|---:|---:|---:|
| ETR0126101115 | 60288 / 1914862 | 89089 | 39,21 | −39,21 | 78,42 |
| ETR0126101200 | 60283 / 1914867 | 89113 | 3 670,25 | −3 670,25 | 7 340,50 |
| ETR0126101129 | 60286 / 1914864 | 89093 | 281,02 | −281,02 | 562,04 |
| ETR0126101116 | 60287 / 1914863 | 89090 | 40,95 | −40,95 | 81,90 |
| ETR0126101296 | 60282 / 1914868 | 89161 | 1 788,07 | −1 788,07 | 3 576,14 |
| ETR0126101142 | 60284 / 1914866 | 89098 | 1 963,65 | −1 963,65 | 3 927,30 |
| ETR0126101141 | 60285 / 1914865 | 89097 | 1 619,90 | −1 619,90 | 3 239,80 |
| **Total** | | | **9 403,05** | **−9 403,05** | **18 806,10** |

Toutes les lignes Atlas sont Comptabilisé ; charges projet et charges SAGE Atlas sont positives et égales. Aucune correction, association manuelle, action métier ou `LineReview` retrouvée sur ces lignes. Il s’agit d’un rattachement par pièce/clé comptable, **pas d’une validation manuelle SAGE à présumer**. Les sept contrôles stockés sont `ECART`, avec les écarts du tableau et `confirmed_sent_total=0`.

Les écritures SAGE sont éligibles, journal `DPETR`, ligne 2 / analytique 1, tiers `21PSE0C325SVUSD`, devise d’opération USD. Les montants comparés sont les charges EUR de la politique existante : ne pas leur appliquer une nouvelle conversion.

### Origine de l’écart et limites

Pour ETR0126101115, `data/inputs/ZLISTPJT.csv:101243` contient déjà **−39,21** dans les charges. Le signe négatif n’est donc pas créé seulement par le calcul d’écart. Le chargeur `reconciliation/loaders/sage.py:90` conserve les charges décimales ; les transformations `transformations/atlas.py`, `sage.py` et `common.py:35` ne montrent pas d’inversion générale de signe. Ces constats ne prouvent pas que ce CSV soit exactement celui de la campagne locale.

Les libellés SAGE « Reint… » / « Reintegro… » sont compatibles avec une restitution, mais cette interprétation reste métier. La provenance initiale X3 est fournie par le prompt, pas démontrée par ces seuls enregistrements. Le JDD source descriptif de la première ligne conserve notamment son identifiant et sa pièce justificative ; il ne constitue pas ici une preuve brute indépendante du signe.

Le JDD local fait environ 294 Mo ; aucune lecture complète n’a été lancée pour respecter la contrainte de temps/volume. **Le signe dans l’extraction Atlas brute, la convention des restitutions et un éventuel défaut spécifique d’import restent à confirmer.** Rien ne justifie une inversion automatique de toutes les valeurs absolues égales.

### Écart de campagne avec le prompt

Sur les **1 393 groupes ETR du projet** dans cette base locale, les sommes relues et additionnées en Decimal sont : Atlas **1 824 787,62 €**, SAGE **1 805 981,52 €**, écart **18 806,10 €**. Les sept pièces expliquent donc intégralement l’écart ETR de ce périmètre local.

Une inversion légitime des sept lignes donnerait arithmétiquement **1 805 981,52 €** retenus, soit un écart nul. Le total initial **1 992 747,06 €** du prompt n’est pas retrouvé dans ce périmètre local. Sa cible **1 973 940,96 €** est arithmétiquement correcte après soustraction de 18 806,10 €, mais devra être validée sur la campagne et le périmètre correspondants. Aucun de ces résultats après correction n’a été écrit ni obtenu par exécution du futur correctif.

## 4. Analyse des impacts

Les niveaux ci-dessous évaluent le risque d’introduire le nouveau motif sans adaptation.

| Domaine | Risque et preuve | Protections existantes | Adaptation recommandée |
|---|---|---|---|
| Correction et validations | **Élevé, avéré** : modifier une correction invalide la fraîcheur de revue (`business.py:335`) ; lien et correction ne sont pas la même décision. | Droits, transaction, verrous, version, UUID, audit ; signatures et `adjustment_version`. | Conserver ces contrôles ; ne jamais confirmer une association au seul enregistrement de l’inversion. |
| Unicité / double consommation | **Élevé, potentiel** : une preuve disponible aujourd’hui peut être réservée concurremment. | Verrou campagne, soldes `entry_balances`, contributions courantes, unicité lien/écriture (`models.py:685`). | Vérifier disponibilité sous verrou ; ne pas créer d’association automatique. Un rapprochement ultérieur repasse par les contrôles existants. |
| Ventilations et allocations | **Élevé, avéré** : les parts doivent garder le signe SAGE ; un ancien lien actif peut rester réservé tout en cessant de contribuer (`partial_allocation.py:15`, `business_calculation.py:104`). | Invalidation par version et montant, limites signées et absolues, remplacement explicite. | Bloquer le nouveau motif tant qu’une ventilation/lien actif ou une contribution est présent ; proposer annulation/réexamen motivé. Ne jamais retourner automatiquement le signe des parts. |
| 1 Atlas / N SAGE | **Élevé, potentiel** : égalité des sommes sans preuve suffisante d’identité ; signes mixtes refusés. | `selection_summary`, parts signées, tolérance. | Hors premier périmètre ; réexamen avec sélection explicite et contrôles de chaque disponible. |
| N Atlas / 1 SAGE | **Élevé, potentiel** : plusieurs inversions peuvent revendiquer la même écriture. | Réservations et limites de capacité. | Hors premier périmètre ; ne pas traiter chaque égalité absolue comme une preuve indépendante. |
| Cadrage / contrôle financier | **Moyen** : projection générique du montant corrigé déjà signée (`business_calculation.py:60`, `accounting.py:103`). Effets voisins possibles sur la capacité. | Source immuable, recalcul ciblé, versions des contrôles, tolérance de campagne. | Vérifier le résultat proposé sur les clés et consommateurs affectés ; préserver la formule et éviter une nouvelle capacité fictive. Tester initial/ret en parallèle. |
| Reprise Envoyé standard | **Élevé, avéré** : absorption limitée à `correction.reason == 'AMOUNT'` (`carry_compatibility.py:69`). | Comparaison identité/source/politique, reconstruction contrôlée des preuves, réexamen. | Inclure explicitement `SIGN_ERROR` dans les corrections monétaires absorbables ; ne pas recalculer une inversion depuis une source déjà corrigée. |
| Reprise Comptabilisé et autres populations | **Élevé, avéré** : chemin historique distinct, `_carry_legacy_actions` (`business_carry.py:54`), exige une photographie source identique. | Source modifiée => `CARRY_PENDING` ; anciennes annulations non réactivées. | Pour les sept cas Comptabilisé, prévoir aussi l’absorption contrôlée ou conserver un réexamen explicite si Atlas intègre le signe. Ne pas promettre l’absorption du chemin standard sur ce chemin historique. |
| Audit intercampagnes | **Moyen, avéré** : `_restore_correction` (`intercampaign.py:223`) préserve auteur/date ; chemin historique réappelle `correct_inventory` et produit une nouvelle date courante. | Origine et proposition présentes dans les événements de reprise. | Conserver auteur, motif, commentaire, date d’origine et lien à la campagne dans les deux parcours ; distinguer reprise technique et nouvel acte humain. |
| JDD retraité | **Moyen** : `corrected_jdd.py:252–264` applique toute correction active via `retained_amount`, sans test exclusif `AMOUNT`. | Contrat de reconstruction, politique de colonne, commentaires, fraîcheur et export borné. | Tester le signe numérique exporté, la bonne colonne, le commentaire et l’absence de validation implicite. Ne pas modifier le JDD source. |
| X3 LISTPJT | **Limite de périmètre identifiée** : `ZLISTPJT.csv` est une entrée ; aucun générateur de sortie nommé LISTPJT retrouvé dans les recherches ciblées. | Source distincte de la projection corrigée. | Ne pas annoncer une réécriture X3. Clarifier la restitution attendue si un export spécifique externe est visé. |
| Synthèse Excel historique | **Moyen, avéré** : `reconciliation/exporters/excel.py:127` écrit les résultats et attributs du moteur fournis, sans lecture des corrections Django. | Séparation des sources et résultats d’exécution. | Une synthèse historique d’import reste historique ; elle ne se met pas automatiquement à jour. Si une synthèse courante corrigée est attendue, préciser ce besoin avant d’étendre le correctif. |
| Salaires / pièces générées | **Élevé, avéré** : `salary_assessment.py:68` prend en compte seulement les corrections `AMOUNT` dans ses témoins. | Références de pièces générées réservées dans `entry_balances`. | Reconnaître explicitement le nouveau motif comme correction monétaire dans les témoins ; bloquer les pièces déjà consommées par une ligne générée. Aucun nouveau couplage ni inversion d’une ligne générée. |
| Révision / réexamen | **Moyen, avéré** : `revision.py:23` filtre `AMOUNT` ; `reexamination_resolution.py:298` utilise `AMOUNT` pour `SET`, mais conserve le motif précédent pour `KEEP`. | Versionnement, choix explicites et annulation. | Adapter les filtres et prévoir le choix explicite de signe lors d’un réexamen ; ne pas faire passer une inversion sous le motif ordinaire. |
| ODS/ODG et zéro | **Moyen, potentiel** : clés/agrégations spécifiques ; `zero_incomplete.py` et migration des validations ont des branches `AMOUNT`. | Contrôles dédiés ; zéro explicite distinct du doublon. | Ne pas remplacer globalement chaque chaîne `AMOUNT`. Vérifier chaque usage ; zéro ne peut jamais être une erreur de signe. ODS/ODG restent hors parcours initial tant que leur compatibilité n’est pas démontrée. |

## 5. Correctif recommandé, à valider

### Règles et UX minimale

1. Ajouter `SIGN_ERROR` / « Erreur de signe », sans filtre de préfixe ETR. Conserver intégralement le contrôle de `AMOUNT` et le motif Doublon.
2. Calculer côté serveur `-source_amount(inventory)` avec Decimal et précision existante ; afficher source et cible avant confirmation. Refuser source absente, zéro, précision non représentable ou montant soumis différent. Ne pas arrondir une source pour fabriquer une inversion exacte.
3. Exiger un commentaire non vide, conserver auteur/date, motif et valeurs dans l’audit. Une répétition cible toujours l’opposé de la **source**, jamais du retenu ; aucune alternance de signe. Préserver l’idempotence et le traitement des soumissions obsolètes.
4. Premier périmètre proposé : ligne complète Comptabilisé ou Envoyé standard, sans correction active d’un autre motif, sans lien/ventilation/contribution ou pièce générée consommatrice. Une correction de signe identique déjà active reste stable ; pour une correction antérieure différente, imposer annulation/réexamen explicite avant le nouveau motif.
5. Demander une preuve SAGE unique, éligible, même campagne/projet/exercice et identité de pièce, montant compatible avec la cible dans la tolérance existante, sans réservation incompatible. L’égalité absolue seule est insuffisante. Cette preuve autorise l’action mais ne devient pas automatiquement une association confirmée.
6. Contrôler sous verrou les consommateurs et capacités concernés, et conserver les invalidations de validation après modification/annulation. Si la preuve ou la sécurité d’une allocation ne peut être démontrée, bloquer avec une explication et orienter vers le réexamen.
7. Ne pas changer le montant des sources Atlas/SAGE, les allocations anciennes, la formule financière ni les règles d’unicité. L’original reste consultable et exportable selon son rôle.

Exiger une association **déjà confirmée** serait trop restrictif pour les sept cas, qui n’en ont pas. La preuve SAGE fiable proposée peut s’appuyer sur l’identité complète du contrôle existant ; sa suffisance métier doit être arbitrée. Dans les cas multiples, la sélection et la confirmation restent un parcours distinct.

### Composants à modifier lors de l’implémentation

`models.py` (choix), `business_forms.py`, gabarit de correction, `business_views.py` (aperçu/cible), `business.py` (validation et protections), `carry_compatibility.py`, `business_carry.py` et `intercampaign.py` (reprise/absorption selon population), `revision.py`, résolution de réexamen et `salary_assessment.py`. Vérifier les exports existants sans les réécrire s’ils consomment déjà correctement le montant retenu. Ajouter ensuite les tests ciblés correspondants.

**Migration Django nécessaire** pour enregistrer l’ajout aux `choices` de `AtlasAdjustment.reason` dans l’état des modèles. `SIGN_ERROR` tient dans `max_length=16` ; aucune nouvelle colonne ni migration de données n’est nécessaire pour cette proposition. L’effet SQL de l’`AlterField` dépendra du backend ; l’absence de changement de colonne ne dispense pas de versionner l’état Django. Aucune migration générée pendant cet audit.

### Reprises : comportement visé

| Situation | Comportement recommandé |
|---|---|
| Source strictement compatible et inchangée | Reprendre la même cible, motif et provenance ; contrôler séparément toute validation. |
| Source égale à la cible corrigée | Reconnaître l’absorption, ne pas recréer une correction active et surtout ne pas inverser à nouveau. Pour Comptabilisé, compléter le chemin historique ou exiger un réexamen explicite. |
| Source changée autrement / identité ou politique incompatible | Suspendre la reprise concernée et créer un réexamen motivé. |
| SAGE changé, absent, ambigu ou réservé | Ne pas reprendre la confirmation. Déterminer séparément si la correction reste compatible ; une correction conservée ne vaut pas validation. |
| Correction annulée | Ne pas la réactiver ; conserver son historique. |

### Alternatives

- **Retirer le test de signe : écarté.** Cela permettrait des changements arbitraires de signe et de valeur absolue sous un motif générique, sans résoudre reprises, allocations ou témoins salariaux.
- **Corriger l’import : conditionnel.** À privilégier si la comparaison avec l’extraction Atlas exacte démontre une transformation fautive. Aucun défaut de ce type n’est démontré ici ; pas de normalisation générale par valeur absolue ni par préfixe ETR.
- **Corriger en amont : possible après arbitrage métier.** Si Atlas est effectivement erroné, sa correction pérenne est pertinente ; Équinoxe doit reconnaître son intégration à la campagne suivante.

## 6. Plan de recette

Tous les scénarios fonctionnels ci-dessous sont **proposés, non exécutés**. Utiliser un environnement isolé et les fixtures minimales des suites existantes ; ne pas appliquer ces essais à une base applicative.

| Scénario | Résultat attendu |
|---|---|
| ETR0126101115, +39,21 → −39,21 | Source inchangée, nouveau motif et audit ; retenu −39,21 ; groupe à zéro si preuve/périmètre corrects, sans confirmation SAGE implicite. |
| Erreur de signe −100 → +100 | Autorisée si toutes les protections sont satisfaites. |
| Montant erroné +100 → +80 et −100 → −80 | Comportement actuel conservé. |
| Montant erroné +100 → −100 | Refus actuel conservé, y compris via API/service et aperçus partagés. |
| Erreur de signe +100 → −80 ; source zéro ; source absente | Refus explicite ; pas d’écriture ni d’événement partiel. |
| Commentaire vide, droits insuffisants, campagne close, version obsolète | Refus atomique ; source/correction/allocation inchangées. |
| Soumission répétée et UUID réutilisé avec autre contenu | Même cible stable sans alternance ; répétition identique idempotente ; autre contenu rejeté. |
| Correction AMOUNT/DUPLICATE préexistante ; annulation | Réexamen/annulation explicites ; retour à la source ; audit conservé ; aucune reconfirmation automatique. |
| Lien confirmé, parts actives, contribution ou ligne générée | Blocage initial ; annulation/réexamen motivé ; les parts ne changent pas de signe automatiquement. |
| 1/N et N/1, signes mixtes et surallocation | Blocage initial ou parcours dédié validé ; jamais de double consommation SAGE ni de compensation artificielle. |
| Deux utilisateurs concurrents | Verrou/version protègent l’action et la disponibilité ; une preuve ne peut pas être réutilisée abusivement. |
| Cadrage et contrôle financier | Initial préservé, retenu et agrégats pièce/type/projet actualisés ; tolérances inchangées ; pas d’effet inexpliqué sur les autres groupes. |
| JDD retraité et restitutions | Montant signé numérique dans la bonne colonne, commentaire et statut cohérents ; fichier source intact. Vérifier séparément la synthèse courante et les exports historiques. |
| Reprise source inchangée | Correction et provenance conservées ; confirmation reprise uniquement si ses preuves restent compatibles. |
| Reprise source déjà corrigée | Absorption sans nouvelle inversion, tant pour Envoyé standard que pour Comptabilisé. |
| Reprise source modifiée / association incompatible | Réexamen, pas de validation silencieuse ; droits et auteur d’origine traités selon règles existantes. |
| Sept pièces, campagne locale auditée | Diminution de 18 806,10 € ; retenu ETR du projet 1 805 981,52 € et écart zéro, si aucune autre modification. |
| Sept pièces, campagne du prompt | Valider le périmètre avant d’attendre 1 992 747,06 → 1 973 940,96 € et zéro d’écart. |

Suites existantes à cibler : `test_business`, `test_business_concurrency`, `test_partial_allocation`, `test_partial_retouches`, `test_accounting`, `test_corrected_jdd`, `test_intercampaign`, `test_incomplete_workflow`, `test_review_operation` et tests salariaux pertinents. Le test actuel de mauvais signe doit rester valide pour `AMOUNT` ; les tests du nouveau motif seront à écrire après validation de la proposition.

**Vérifications exécutées :** recherches ciblées, historique Git, schéma SQL en lecture seule, sept couples Atlas/SAGE, absence de corrections/liens/revues sur ces identités, états des contrôles, agrégats ETR du projet et calcul Decimal indépendant des sommes/cibles. Le premier agrégat SQLite flottant a été vérifié par relecture des valeurs et sommation Decimal.

**Tests Django exécutés : aucun.** L’investigation statique et les lectures réelles suffisent à établir le blocage et ses dépendances ; le futur motif n’existe pas et aucun test isolé n’a été nécessaire pour ces constats. Aucun nouveau test écrit, aucune base de test créée. Les comportements projetés restent donc à valider par la recette après implémentation.

## 7. Passation

- État initial Git propre ; branche conservée. Sources, migrations et données applicatives non modifiées. L’ouverture SQLite en lecture seule a créé des fichiers auxiliaires SHM et WAL vides de transactions sur les deux copies inspectées ; ces seuls auxiliaires créés par l’investigation ont été retirés après fermeture des connexions. Seul le rapport reste ajouté au dépôt.
- Aucun import, déploiement, installation, commit, push ou traitement de reconstruction. Aucun export généré.
- Limites : campagne locale du 15 décembre seulement ; extraction Atlas brute exacte non comparée ; origine X3 initiale et convention des restitutions non démontrées ; sortie LISTPJT spécifique non identifiée ; comportement du futur motif non exécuté.
- Arbitrages métier : preuve SAGE suffisante sans association préalable, traitement des restitutions, acceptation du périmètre initial sans ventilations, restitution « Synthèse » réellement attendue, campagne faisant foi pour les totaux du prompt.
- Prochaine étape : valider cette proposition et ces arbitrages, puis implémenter le motif et les adaptations de reprise/consommateurs avec la recette ciblée. Ne pas appliquer les sept corrections avant cette validation et la vérification des preuves sur la campagne cible.

**Recommandation finale : évolution transverse ciblée nécessaire, ampleur moyenne.** Les calculs signés et l’audit existants sont réutilisables, mais la reprise distincte des Comptabilisé, l’absorption limitée à `AMOUNT`, les témoins salariaux et la gestion des allocations excluent un simple retrait de validation. L’origine amont reste à confirmer ; elle ne bloque pas la conception encadrée, mais conditionne la légitimité des corrections réelles. Mission arrêtée à la remise de ce rapport.
