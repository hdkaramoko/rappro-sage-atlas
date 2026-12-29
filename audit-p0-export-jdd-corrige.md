# Audit P0 — Export du JDD corrigé — 28 décembre 2026

## 1. Synthèse exécutive

**Échec reproduit ; trois dépenses bloquantes identifiées exhaustivement sur les 465 700 dépenses présentes de la campagne 4. Une seule appartient aux 160 projets de l’export initial.**

La confirmation manuelle et le cadrage acceptent un écart de 0,01 € entre référence Atlas et affectations SAGE ; le moteur d’export exige leur égalité exacte. Les trois décisions ont été acceptées conformément au parcours applicatif existant, puis reprises entre campagnes. Ce ne sont ni des affectations manquantes ni des inversions de signe. Le contrôle d’export protège un invariant que les services métier ne garantissent pas.

Le problème dépasse l’export : pour les deux Comptabilisés incomplets hors matrice, le cadrage projette les parts SAGE avec 0,01 € de plus que la référence retenue par dépense. Pour `23SANIC888`, une divergence de 0,01 € est également établie au niveau du total projet. Pour `24DOP0C284`, la comparaison globale reste indisponible à cause d’autres données insuffisantes.

**Aucun correctif applicatif, aucune réparation de données et aucune modification de production effectués.** Les scripts d’audit s’exécutent contre une copie locale, en transaction PostgreSQL READ ONLY. Aucun contrôle n’a été supprimé ou neutralisé pour produire un export.

## 2. Méthodologie et concordance

### Source et environnement

- Dump : `data/temp/rappro_sage_atlas_prod_28122026_investigation.dump`, 1 491 524 614 octets.
- SHA-256 : `1a6274173d9b2b1fe2b97110d01e64e4fa304bf3ed1ba49addaf05335b6a5fa9`.
- Archive créée le 28/12/2026 à 10:05:15 UTC, après l’échec du job à 09:53:41 UTC. Le manifeste annonce PostgreSQL/pg_dump 19.0.
- Restauration dans le conteneur dédié `equinoxe-audit-export-28122026`, base `audit_export`, port local `127.0.0.1:55458`. Dump monté en lecture seule. PostgreSQL de restauration : 18.7 ; `pg_restore --no-owner --no-privileges -j 4` terminé avec code 0 et journal vide.
- Différence de version serveur explicitement conservée comme limite : la restauration et les lectures fonctionnent, sans prétendre reproduire l’environnement PostgreSQL 19 à l’identique.
- Un `ANALYZE` a actualisé uniquement les statistiques de la copie restaurée. Les lectures d’audit imposent `default_transaction_read_only=on`, puis `REPEATABLE READ, READ ONLY`. Aucun worker, migration, recalcul de cadrage ou service d’écriture métier lancé.

### Campagne, job et code

La campagne 4 est bien `Rapprochement 2026 — 2026-12-26`, courante, publiée, intégrale. Elle succède à la campagne 3 du 22 décembre, elle-même issue de la campagne 1 du 15 décembre. Le manifeste descriptif contient les 31 colonnes sans conflit d’identité déclaré.

Le job `5f993868-4636-458f-851d-1f627aa4178a` existe dans le dump : `FAILED`, phase `WRITING`, 160 projets, 241 898 lignes attendues. Création à 09:52:11 UTC ; fin à 09:53:41 UTC. Sa dernière progression persistée est 76 283 lignes. Elle ne constitue pas un compteur exact jusqu’à l’exception : progression et heartbeat sont échantillonnés. La reproduction stricte émet 77 873 lignes avant de bloquer.

Code analysé : `a91f4685627d45398736d7c86eac2091833befab` — voir [provenance.json](output/audit-p0-export-jdd/provenance.json). La branche locale `main`, commit `b84af8c1aaeb791a01b0ed553cca2e31ceaddbc2`, ne présente aucune différence de contenu avec ce checkout dans `app-suivi-reconciliation` et `reconciliation_contract`. Aucune migration locale n’est absente du dump ; la base contient 74 migrations appliquées.

**Le SHA effectif de l’image du worker en production n’est pas contenu dans les éléments disponibles.** Les manifests utilisent `prod-<sha>`. Concordance campagne/job/schéma et reproduction de l’exception établies ; identité exacte avec le binaire déployé restant à confirmer à partir du digest de l’image, sans connexion à la base active.

### Exécution

1. Reproduction stricte avec le véritable `Reconstruction` et le périmètre du job ; arrêt naturel à la première exception.
2. Diagnostic indépendant de chaque dépense présente, dans l’ordre du moteur, par lots de 500, avec `DecisionBatch` et `_atlas_row()` inchangés. Chaque exception est conservée ; la boucle poursuit le diagnostic des autres dépenses. Cette boucle ne produit aucun JDD.
3. Contrôle des 441 contributions de lignes générées avec `_generated_row()` et comparaison au cadrage des projets sans ligne bloquante.
4. Audit des 229 liens courants, puis des liens historiques et événements pertinents par requêtes en ensemble. Vérification séparée de `_part()` et du prédicat `inactive_assignment`, pour révéler les contrôles masqués par la première exception.
5. Seconde lecture ciblée des 3 581 dépenses des trois projets concernés : identifiants BAP et déterminabilité des totaux. Analyse arithmétique distincte des projets bloqués, sans transformer ces résultats en lignes exportables.

Les scripts ne consultent aucune adresse distante et remplacent les paramètres Django de base avant son initialisation. La base du `.env` applicatif n’est pas utilisée. Pas de requête individuelle d’historique pour chacune des 465 700 dépenses.

## 3. Résultats quantitatifs

| Périmètre | Projets avec dépenses présentes | Dépenses Atlas | Lignes générées actives | Total de lignes | Dépenses bloquantes |
| --- | ---: | ---: | ---: | ---: | ---: |
| Export initial | 160 | 241 720 | 178 | 241 898 | 1 |
| Campagne entière | 1 631 | 465 700 | 441 | 466 141 | 3 |

633 observations supplémentaires sont marquées absentes et n’entrent pas dans le flux exporté. Les liens ont aussi été examinés par SQL sans filtre de présence ; les 229 liens de la campagne courante correspondent aux liens courants examinés dans le flux.

| Diagnostic des 229 liens courants | Nombre |
| --- | ---: |
| Affectations présentes et somme exactement égale au lien | 226 |
| Écart non nul admis par la tolérance canonique de campagne | 3 |
| Lien courant sans affectation active | 0 |
| Sous-affectation hors tolérance | 0 |
| Sur-affectation hors tolérance | 0 |
| Incohérence de signe | 0 |
| Affectation hors campagne/projet ou écriture inéligible | 0 |

Les trois exceptions effectives sont toutes `individual_distribution`, avec le même message que l’incident. Aucune autre famille d’exception n’est survenue sur les autres dépenses ou les lignes générées.

Écarts des trois liens : 0,03 € en valeur absolue cumulée, +0,01 € net entre parts et références. Ces écarts concernent trois décisions distinctes et ne doivent pas être compensés entre eux.

Comparaison réelle du moteur au cadrage : **1 588 projets concordants, 40 comparaisons indisponibles, 3 interrompues par une dépense bloquante**. Aucun `accounting_mismatch` n’a été levé pour les 1 628 projets sans dépense bloquante. « Indisponible » ne vaut pas concordance certifiée.

Vérifications indépendantes : sur les 229 liens, **un prédicat `inactive_assignment` est actuellement en échec**, sur la même dépense que le blocage initial. Une divergence comptable de 0,01 € est établie arithmétiquement sur un autre projet bloqué ; voir section 7. Ce ne sont pas des dépenses bloquantes supplémentaires à additionner aux trois cas.

## 4. Cas réels documentés

| Projet | Atlas | Observation | Lien | BAP | Pièce SAGE affectée | Export initial |
| --- | --- | ---: | ---: | --- | --- | --- |
| `22GEF0C204` | `1596616` | 1309258 | 366 | `BAPETR260203262` | `GNF0126021446` | Oui |
| `23SANIC888` | `1770777` | 1314383 | 328 | `BAPETR260702764` | `GNN0126070507` | Non |
| `24DOP0C284` | `1616878` | 1309933 | 305 | `BAPPJT260203980` | `CIF0126030660` | Non |

| Atlas | Charges projet source exactes | Charges projet canoniques | Montant retenu du lien | Somme affectée = montant de l’écriture SAGE | Écart affecté − retenu |
| --- | ---: | ---: | ---: | ---: | ---: |
| `1596616` | 362,2616 € | 362,26 € | 362,26 € | 362,250000000 € | −0,010000000 € |
| `1770777` | 209,1907 € | 209,19 € | 209,19 € | 209,200000000 € | +0,010000000 € |
| `1616878` | 11,4336 € | 11,43 € | 11,43 € | 11,440000000 € | +0,010000000 € |

Dans les trois cas : une affectation active, aucune inactive, aucune correction Atlas, écritures SAGE éligibles de la campagne 4 et du même projet. Les montants SAGE source d’Atlas et les numéros de pièce dans Atlas sont absents ; les pièces indiquées ci-dessus proviennent des affectations. Le CSV distingue ces sources et ne remplit pas artificiellement les champs Atlas manquants.

- **1596616 :** source `Envoyé SAGE`. Lien courant et revue 5501 `VALIDATED`, signature actuelle, montant effectif 362,26 €, origine de validation campagne 1. Le cadrage confirme bien 362,25 € sur `inventory:1309258`. Le lien conserve la date du 22/12/2026 à 13:57:25 UTC ; l’événement initial `LINK` 1406 de campagne 1 date du 22/12 à 13:57:26 UTC. Reprises en campagnes 3 puis 4 ; événement courant `CARRY` 2966.
- **1770777 :** source `Comptabilisé` incomplète. Lien courant sans `CampaignReview` associée ; une confirmation d’inventaire sans proposition moteur est un cas applicatif prévu. Lien initial de campagne 3, 26/12/2026 à 18:01:17 UTC ; reprise technique dans la campagne 4 avec `LINK` 2807 puis `CARRY` 2808. Ne pas interpréter le `LINK` de reprise comme une nouvelle décision utilisateur.
- **1616878 :** source `Comptabilisé` incomplète. Un `CARRY_PENDING` est visible le 23/12 en campagne 3, puis `LINK` et `CARRY_RESOLVED` le 27/12 à 02:42 UTC. Nouvelle reprise technique le 28/12 avec `LINK` 2759 puis `CARRY` 2760. L’écart a donc persisté après un réexamen explicite. Aucune `CampaignReview` associée, comme pour le cas précédent.

Les identifiants d’acteurs, versions, commentaires et contenus des preuves sont conservés dans le CSV/JSON. Les trois cas constituent l’unique famille observée ; il n’existe pas d’exemple réel de lien sans part active, d’inversion de signe ou d’écart hors tolérance dans ce dump courant.

Les deux Comptabilisés ont `sage_missing_mask = 7` : montant SAGE Atlas, numéro de pièce et date comptable source absents ou invalides. Le lien manuel courant explique la référence retenue ; leur absence de revue moteur ne signifie pas une absence de confirmation.

## 5. Causes racines démontrées

### Contrats monétaires divergents

1. `business.confirm_inventory_link()` compare le total des parts à la référence avec `abs(retained - total) <= tolerance`, ici 0,01 €, et conserve `link.amount = retained`. Les parts SAGE sont persistées séparément sans les forcer à cette référence.
2. `_mirror_link()` peut valider une revue au montant du lien. Ainsi, pour 1596616, la revue retient 362,26 € et les parts restent à 362,25 €.
3. `incomplete_accounting.current_manual_link()` contrôle activité, version de correction, absence de doublon et égalité avec la référence de comparaison. Il ne garantit pas la somme des allocations. Les trois liens sont donc courants selon ce service.
4. `business_calculation.business_inputs()` accepte le même écart dans la tolérance et projette les montants réellement affectés dans les contrôles.
5. `corrected_jdd.DecisionBatch.effects()` exige au contraire `assigned == link.amount`. L’exception reproduite est donc conforme à son contrat actuel, mais incompatible avec des états acceptés et conservés par les parcours métier.

La contrainte SQL de `ManualAllocation` empêche seulement deux parts actives pour un même couple lien/écriture. La cohérence de somme dépend des services ; aucune contrainte SQL ne transforme la tolérance métier en égalité exacte.

### Précision et montants source

Les calculs observés utilisent `Decimal`, avec liens à deux décimales et affectations à neuf décimales. L’écart n’est pas un artefact de flottant : 362,250000000 est exactement différent de 362,26.

`campaigns.normalize_inventory()` quantifie les charges canoniques au centime ; `jdd_source` conserve les valeurs descriptives exactes. L’admissibilité actuelle se mesure ici sur la référence canonique. Pour 1596616, l’écart à la charge projet source exacte est 0,0116 €, alors que l’écart à la référence canonique est 0,01 €. Ne pas confondre ces deux comparaisons ni prétendre que la valeur source exacte satisfait la même tolérance.

`_part()` ne recalcule pas les montants : il vérifie campagne, projet et éligibilité et transporte la part fournie. Ces contrôles sont satisfaits pour les 229 liens. Changer sa précision ou introduire une tolérance dans l’export ne résoudrait pas la divergence de décision et de cadrage.

### Historique Git

- `79e6ab9`, 06/11/2026 : confirmation manuelle avec tolérance et conservation de la référence retenue.
- `4b20bab`, 09/12/2026 : persistance de parts explicites permettant le partage d’écritures.
- `4f132ed`, 15/12/2026 : moteur d’export avec égalité stricte, et test `test_tolerated_assignment_difference_is_an_explicit_arbitration`, qui vérifie explicitement qu’une confirmation dans la tolérance bloque l’export.
- `5bd1956`, 15/12 : conservation du même contrôle avec contexte `retained`/`assigned` enrichi.
- `51c30e7`, 27/12 : optimisation de la sélection intercampagnes par `Exists`, sans nouvelle égalité sur la somme des parts.
- `c5ecd65`, 27/12 : correction d’erreur de signe ; les trois décisions examinées n’ont aucune correction active.

Il s’agit d’une incompatibilité ancienne entre services, dont la manifestation dépend des décisions présentes. Le premier cas existe déjà dans la campagne 1, avant les évolutions du 27 décembre. Aucune preuve n’attribue ce blocage aux dernières corrections de signe ou à l’optimisation d’import.

## 6. Parcours fonctionnels concernés

| Parcours | Résultat de l’examen |
| --- | --- |
| Correspondance individuelle d’inventaire | Cause directe démontrée : sélection SAGE acceptée avec écart de 0,01 €, montant du lien conservant la référence Atlas. |
| Validation collective d’un BAP | `confirm_group()` produit des `ControlContribution` et un montant de décision fondé sur la sélection. Aucun des trois cas n’est attribué à ce parcours. Les preuves contiennent 203, 101 et 15 événements collectifs respectivement en campagnes 1, 3 et 4. Ces succès ne permettent pas d’exclure un incident sur un autre groupe ; aucune cause commune démontrée. |
| Correction avant/après validation | Change la version et la fraîcheur ; impose une nouvelle confirmation. Les trois cas n’ont aucune correction. Pas de lien orphelin créé par correction observé. |
| Ventilation du Contrôle financier | `financial_actions.confirm_matching()` construit des parts couvrant le montant saisi et délègue à `confirm_workflow()`. Aucun historique ne permet d’attribuer les trois cas à cette interface. Ne pas confondre cette ventilation avec une affectation tolérée quelconque. |
| Affectation partielle | `assigned_amounts()` vérifie signe, capacité et neuf décimales ; le service de confirmation compare ensuite la somme avec tolérance. Ce mécanisme peut accepter un total différent de la référence. Les trois cas réels utilisent toutefois chacun une écriture entière : aucun partage partiel défectueux démontré. |
| Révision/annulation | Désactive le lien et ses parts dans la même transaction, ou exige le parcours dédié pour modifier un lien actif. Aucun lien courant sans affectation active détecté. |
| Réexamen | Le cas 1616878 montre un `CARRY_RESOLVED` après confirmation conservant un écart de 0,01 €. Le réexamen ne garantit donc pas à lui seul l’égalité exigée par l’export. |
| Reprise intercampagnes | Deux chemins concernés : `intercampaign.carry_decisions()` restaure le lien et ses parts ; `business_carry._carry_legacy_actions()` rejoue `confirm_inventory_link()` pour les Comptabilisés incomplets. Le second réapplique la tolérance, le premier conserve les parts historiques sans exiger leur somme exacte au montant du lien. Les historiques démontrent ces reprises. |
| Inversion de signe Atlas | `sign_error_preview()` refuse une association ou des allocations déjà actives. Aucun des trois cas ne possède de correction `SIGN_ERROR`. Aucun lien causal démontré. |
| Génération/suppression depuis SAGE | Les 441 contributions actives passent `_generated_row()`. Aucun `generated_state` ni lien avec les trois cas. Les états supprimés/remplacés/suspendus sont exclus comme dans le moteur. |

## 7. Impact comptable et autres contrôles

### Premier cas : export et décision divergents, cadrage cohérent avec les parts

Pour `22GEF0C204`, le cadrage retient effectivement 362,25 € sur cette affectation, alors que le lien et la revue indiquent 362,26 €. Le total Atlas du cadrage est 738 279,38 €. L’addition indépendante des lignes réussies et de la part de 362,25 € retrouve exactement ce total. Le cadrage n’a pas perdu l’affectation.

Le prédicat suivant d’`effects()` est cependant lui aussi faux : somme des `confirmed_allocations` 362,25 € contre `link.amount` 362,26 €. **Modifier uniquement les parts ou neutraliser la première exception sans traiter le contrat de décision/cadrage serait insuffisant.** Aucun `inactive_assignment` supplémentaire n’est trouvé sur les autres liens courants.

### Comptabilisés incomplets : divergence de projection

| Projet | Diagnostic établi |
| --- | --- |
| `23SANIC888` | `accounted_expected = 863 727,12 €`, `accounted_projected = 863 727,13 €`. Le cadrage signale déjà « Projection Atlas contradictoire : total retenu non attribuable aux sources ». Les contributions individuelles, avec la référence retenue 209,19 €, donnent 1 090 671,51 € contre 1 090 671,52 € dans `data.totals.atlas` : écart −0,01 €. |
| `24DOP0C284` | `accounted_expected = 119 408,12 €`, `accounted_projected = 119 408,13 €`. Le cadrage possède d’autres alertes de données insuffisantes ; `data.totals.atlas` est absent et la reconstruction des autres lignes contient des montants indéterminés. Aucune égalité globale ne peut être certifiée. |

L’écart de projet `23SANIC888` est un **diagnostic arithmétique séparé**, pas une seconde exception effectivement traversée : le vrai moteur reste arrêté au contrôle de distribution. Il identifie le risque `accounting_mismatch` si l’on contournait ce premier contrôle sans rendre cohérents les montants effectifs. Un correctif qui modifie explicitement la décision pourrait changer ce résultat ; il doit être revérifié après arbitrage.

Les états et montants d’alerte existaient dans le dump : aucun recalcul de cadrage n’a été déclenché. Les validations manuelles sont conservées ; les écritures SAGE n’ont pas été modifiées et les allocations gardent leurs montants source. Le problème est la coexistence de références/decisions/projections différentes, pas une preuve d’erreur dans les écritures comptables SAGE elles-mêmes.

Les 40 autres comparaisons indisponibles restent une limite de certification comptable, même si leurs lignes n’ont pas levé d’exception. Il ne faut pas présenter un futur export réussi comme un quitus comptable de toute la campagne.

## 8. Risques lors des prochains imports

Les liens concernés apparaissent sous sept identités techniques dans les campagnes 1, 3 et 4, pour seulement trois identités métier. Le cas 1596616 a déjà traversé deux reprises ; les deux autres ont traversé la dernière reprise. Modifier seulement l’export laisserait ces états acceptés réapparaître.

Les deux mécanismes de reprise doivent partager le contrat décidé : références source, correction, somme effective des parts et preuve de validation. Les contrôles existants de droits, unicité, identité SAGE, capacité, changement de sources et réexamen restent nécessaires. Ajouter uniquement un nouveau contrôle lors de l’import ferait basculer des décisions jusque-là valides en réexamen : cette conséquence métier doit être explicitement arbitrée, pas introduite silencieusement.

Pour les reprises techniques des Comptabilisés incomplets, distinguer la date de la décision utilisateur, sa campagne d’origine et la date du rejeu technique ; ne pas prendre le dernier événement `LINK` pour une décision humaine nouvelle.

## 9. Recommandations priorisées — non mises en œuvre

### P0 : rendre explicite le montant effectif à restituer et rétablir les cohérences

Il faut d’abord arbitrer le sens métier de l’écart accepté. Les preuves montrent une confirmation admise par les services et refusée par le contrat d’export ; elles ne justifient pas de réécrire arbitrairement l’une de ces valeurs.

Option à privilégier si les écarts acceptés doivent rester valides : distinguer explicitement référence Atlas, montant effectif affecté/confirmé et résiduel accepté, avec preuve historique. L’export doit vérifier l’égalité exacte entre parts et montant effectif démontré, restituer la décision et conserver le résiduel explicatif. Il ne doit pas introduire une tolérance supplémentaire ou supprimer le contrôle de fidélité. Le cadrage des Comptabilisés incomplets doit utiliser le même contrat et exposer le résiduel sans contribution contradictoire.

Si la règle métier exige au contraire une couverture exacte de la référence retenue, passer les trois cas par une correction/reconfirmation ciblée et explicitement approuvée, avec historique conservé. Cette option change une décision précédemment admise : ce n’est pas une opération technique neutre.

**À proscrire :** `UPDATE link.amount = SUM(parts)`, augmentation arbitraire d’une part SAGE de 0,01 €, arrondi des parts, suppression de l’exception ou remplacement de l’égalité par une tolérance. Un simple changement du montant du lien peut aussi rendre `current_manual_link()` faux, et ne suffit pas à aligner revue, correction et cadrage.

Une éventuelle réparation devra être distincte du correctif applicatif :

1. Prévisualisation par identité métier/PK/version, avec montants exacts, preuve historique, origine et résultat attendu ; périmètre des trois dépenses vérifié.
2. Préconditions explicites sur les signatures, les versions, les parts actives et les contrôles concernés ; abandon si une décision a changé depuis l’audit.
3. Verrouillage de campagne et des objets ciblés ; transaction atomique ; clé d’idempotence stable ; conservation de tous les événements antérieurs.
4. Nouvel événement correctif ou de migration clairement technique, avec avant/après et autorisation métier ; aucun remplacement d’acteur ou de date d’origine par une preuve fictive.
5. Vérification exacte des allocations, décisions, contrôles et totaux concernés, puis reconstruction stricte du périmètre initial et de la campagne. Toute incohérence annule la transaction.

Aucune nécessité de réparation automatique n’est démontrée avant cet arbitrage. Les données existantes correspondent au comportement historique des services.

### P1 : empêcher les divergences dans tous les producteurs

Centraliser le contrat montant de référence/montant effectif/résiduel pour la confirmation individuelle, le workflow incomplet, la ventilation financière, le miroir de revue, le réexamen, le cadrage et les deux reprises. Les nouvelles décisions doivent produire une preuve exportable selon ce contrat, sans changer les capacités SAGE ni les règles de signe. Conserver les neuf décimales des parts et documenter la différence avec les montants canoniques au centime.

Le test existant qui attend un blocage pour une affectation tolérée doit évoluer seulement après validation de la nouvelle règle ; il décrit actuellement un arbitrage volontaire et ne prouve pas une régression récente.

### P2 : diagnostic immédiatement exploitable, accès protégé

`ReconstructionBlocked` stocke `code`, `project`, `observation`, `source_id`, `retained`, `assigned` dans des attributs Python. `logger.exception("Échec de l’export %s", job.pk)` écrit le message et la traceback, mais ne sérialise pas ces attributs. `run_next()` ne transmet ensuite que les erreurs `ExportUnavailable` au champ `ExportRequest.error` ; cette exception reçoit donc un message générique. Aucun champ structuré de contexte n’existe sur le job.

Proposer un traitement ciblé de `ReconstructionBlocked` : événement structuré contenant job, campagne, code stable et identifiants techniques ; contexte monétaire exact dans un journal ou un diagnostic réservé aux opérateurs habilités. Avec le formateur textuel actuel, ajouter `extra=` ne suffirait pas : il faut une sérialisation JSON ou un formateur qui expose explicitement les champs autorisés.

L’utilisateur reçoit un code de support corrélé au job et un message compatible avec ses droits ; ni détail financier, ni référence de pièce, ni commentaire d’un autre projet ne doivent être exposés dans une erreur générique. Le diagnostic détaillé doit rester soumis aux habilitations. Un précontrôle réutilisant le moteur en lecture seule pourra aussi annoncer toutes les dépenses bloquantes du périmètre autorisé.

## 10. Vérifications réalisées et plan de non-régression

Vérifications utiles réalisées : restauration sans erreur, contrôle de transaction READ ONLY, concordance job/campagne/volumétrie, reproduction stricte du blocage, scan exhaustif, examen des 441 lignes générées, comparaison de 1 628 projets sans dépense bloquante, contrôles indépendants des liens, chronologie historique et lecture ciblée des trois projets. Scripts compilés ; aucune suite de tests générale lancée.

Après validation du correctif uniquement, retenir les scénarios suivants :

- Les trois cas réels, leurs décisions, leurs références et leurs montants exacts : reconstruction stricte et cohérence avec le cadrage.
- Décision avec somme exacte, résiduel accepté dans chaque sens, source descriptive à plus de deux décimales et Comptabilisé incomplet sans revue moteur.
- Confirmation, remplacement et annulation : aucune réservation perdue ou doublée, aucune réécriture de preuve passée.
- Reprise des mêmes décisions par les deux chemins intercampagnes, avec idempotence et provenance conservées.
- Erreur de distribution : code et contexte présents dans le diagnostic autorisé, message utilisateur sans fuite financière.

N’ajouter des tests de parcours collectif, de signe ou de génération que si le correctif modifie leurs services partagés ; les rejouer systématiquement dans cet audit n’apporterait pas de preuve supplémentaire sur les trois anomalies.

## 11. Limites et points ouverts

- SHA/digest de l’image réellement déployée non attesté ; divergence PostgreSQL source 19/restauration 18.7 documentée.
- Incident de validation collective non reproduit faute d’identification du groupe et de la demande en échec. Aucun lien causal avec ces trois anomalies établi.
- Quarante projets sans dépense bloquante ont une comparaison de cadrage indisponible ; `24DOP0C284` a aussi d’autres données insuffisantes. Le présent audit ne les déclare pas comptablement concordants.
- Les contrôles suivant la première exception ont été examinés indépendamment, sans prétendre avoir exécuté un export corrigé. Les résultats après correction dépendront de l’arbitrage retenu.
- Aucun Excel final ni essai d’écriture de réparation : l’intervention est une investigation, conformément au prompt.

## Livrables et reproduction

- [CSV exhaustif des trois dépenses bloquantes](output/audit-p0-export-jdd/anomalies-export-jdd.csv) : BAP, références SAGE, montants canoniques/exacts, parts actives/inactives, décisions, origines, historiques et contrôles complémentaires.
- [Anomalies détaillées](output/audit-p0-export-jdd/anomalies.json), [229 liens courants](output/audit-p0-export-jdd/manual-links.json), [comparaisons par projet](output/audit-p0-export-jdd/project-comparisons.json).
- [Provenance et comptages](output/audit-p0-export-jdd/provenance.json), [complément SQL et historique](output/audit-p0-export-jdd/sql-details.json), [diagnostic ciblé des projets bloqués](output/audit-p0-export-jdd/affected-projects/project-comparisons.json).
- [Manifeste du dump](output/audit-p0-export-jdd/dump-toc.txt), [empreinte du dump](output/audit-p0-export-jdd/dump-sha256.txt), [journal de restauration](output/audit-p0-export-jdd/restore.log).
- [Vérification finale des comptages CSV/JSON et du périmètre initial](output/audit-p0-export-jdd/validation-summary.json).
- [Script principal](tools/audit_p0_export_jdd.py) et [complément SQL](tools/audit_p0_export_jdd_sql.py).

Pour créer une nouvelle copie avec le même nom et le même port, uniquement si ce conteneur n’existe pas déjà, depuis la racine du dépôt :

```powershell
docker run --name equinoxe-audit-export-28122026 --label purpose=audit-export-jdd --memory 6g --cpus 4 --shm-size 512m -e POSTGRES_PASSWORD=audit_export_local -e POSTGRES_USER=audit_export -e POSTGRES_DB=audit_export -p 127.0.0.1:55458:5432 -v "${PWD}/data/temp:/dumps:ro" -d postgres:18
docker exec equinoxe-audit-export-28122026 pg_isready -U audit_export -d audit_export
docker exec equinoxe-audit-export-28122026 pg_restore -U audit_export -d audit_export --no-owner --no-privileges -j 4 /dumps/rappro_sage_atlas_prod_28122026_investigation.dump
docker exec equinoxe-audit-export-28122026 psql -U audit_export -d audit_export -c ANALYZE
```

Attendre que `pg_isready` réussisse avant la restauration, et vérifier son code de sortie avant les lectures. Les paramètres ci-dessus sont exclusivement ceux de la copie d’audit locale.

Après restauration de la copie isolée et `ANALYZE` :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe tools/audit_p0_export_jdd.py
app-suivi-reconciliation/.venv/Scripts/python.exe tools/audit_p0_export_jdd.py --skip-strict --projects 22GEF0C204 23SANIC888 24DOP0C284 --output output/audit-p0-export-jdd/affected-projects
app-suivi-reconciliation/.venv/Scripts/python.exe tools/audit_p0_export_jdd_sql.py
```

Les résultats financiers restent dans le répertoire local `output/`, ignoré par Git. Le conteneur et la base isolée sont conservés pour permettre la revue des conclusions. Les recommandations ne sont pas appliquées avant validation.
