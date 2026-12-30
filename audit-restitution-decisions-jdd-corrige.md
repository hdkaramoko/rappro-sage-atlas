# Restitution des décisions Équinoxe dans le JDD corrigé

Investigation du 29 décembre 2026 — lecture seule, sans implémentation.

## 1. Synthèse exécutive

**Les données existantes permettent de restituer les montants SAGE des six observations historiques sans migration ni modification des décisions.** Il s’agit de quatre dépenses distinctes, dont deux présentes dans les deux sauvegardes. Les affectations enregistrées sont courantes, leurs versions sont compatibles, leurs écritures sont éligibles et leurs capacités sont respectées. Le cadrage les utilise déjà.

Le blocage vient principalement d’une confusion entre deux informations : `ManualReconciliation.amount` conserve la **référence de rapprochement Atlas**, alors que `ManualAllocation.amount` conserve la **part SAGE confirmée**. Le service de confirmation accepte un écart maximal de 0,01 € ; l’export exige ensuite une égalité stricte entre ces deux montants. De plus, `_mirror_link()` copie actuellement la référence du lien dans le champ de revue représentant la charge SAGE.

**Recommandation révisée : privilégier l’option 1**, par un mécanisme de lecture partagé réutilisant les preuves existantes, puis un correctif ciblé du miroir des nouvelles confirmations. Ne pas ajouter un champ monétaire redondant ni transformer les validations historiques en corrections AMOUNT. La recommandation d’extension du modèle formulée dans l’audit précédent n’est donc pas retenue comme préalable.

Cette conclusion ne revient pas à assimiler toute somme d’affectations à une décision. La somme ne devient exploitable qu’après les contrôles d’effectivité, de fraîcheur, de versions, de portée, de signe, de capacité et de provenance détaillés ci-dessous. Les gardes actuelles doivent être conservées ou reformulées selon la bonne signification des montants, jamais supprimées.

Les correctifs de restitution sont également déterministes pour les **984 dépenses générées** et les **81 Envoyés SAGE** de l’export du 29 décembre. Les **78 Comptabilisés incomplets non régularisés** restent un sujet métier distinct. Aucune migration indispensable n’est démontrée pour ces correctifs.

La charge projet Q et la charge SAGE R sont deux informations différentes : restituer fidèlement une part SAGE ne donne pas le droit de remplacer automatiquement Q par R. Une correction explicite doit conserver son sens et son champ d’application.

## 2. Périmètre, méthode et preuves

### Sources effectivement utilisées

| Source | Copie locale interrogée | Campagne |
| --- | --- | ---: |
| `data/temp/rappro_sage_atlas_prod_28122026_investigation.dump` | `127.0.0.1:55458`, base `audit_export` | 4 |
| `data/temp/rappro_sage_atlas_prod_audit_export_29122026.dump` | `127.0.0.1:55459`, base `audit_export` | 5 |
| Exports urgents du 29 décembre | `output/export-jdd-urgent/` et preuves de livraison | 5, copie corrigée `export_urgent` lors de leur production |

Les copies originales restaurées ne sont pas la base corrigée ayant servi aux exports urgents. Les trois corrections techniques de cette dernière ne constituent pas une nouvelle vérité historique pour les originaux.

Références antérieures réutilisées : [audit du 28](audit-p0-export-jdd-corrige.md), [audit du 29](audit-p0-export-jdd-corrige-29122026.md), [rapport des exports](output/export-jdd-urgent/rapport-export.md), [audit de faisabilité](audit-faisabilite-fiabilisation-jdd-corrige.md) et leurs annexes. L’analyse des 469 215 lignes Excel déjà effectuée en flux est réutilisée ; les empreintes des deux classeurs ont été revérifiées. Aucun nouveau classeur n’a été généré.

### Nouvelle investigation

Les connexions imposent `default_transaction_read_only=on`, puis `REPEATABLE READ, READ ONLY`, avec vérification de `transaction_read_only`. Aucun service d’écriture n’est appelé. En particulier, `refresh_project()`, `recalculate()`, `sync_contributions()`, les confirmations et les reprises ne sont pas exécutés.

Les scripts autonomes sont dans [output/audit-restitution-decisions](output/audit-restitution-decisions/). Ils chargent les décisions par lots de 250 et réutilisent `DecisionBatch`, dont les données nécessaires aux effets sont préchargées. Les contrôles sont recalculés sans persistance par `campaign_controls()`, qui travaille par lots de 100 groupes. Les histoires sont chargées en ensembles, avec leurs preuves mutualisées.

La couverture distingue précisément :

- tous les inventaires présents, comptés en base ;
- tous les porteurs de revue, correction active ou lien actif, réévalués par les services natifs ;
- les lignes ne portant aucune décision, couvertes par les analyses exhaustives antérieures des sources et de l’export, sans prétendre avoir rejoué une nouvelle reconstruction complète ;
- toutes les contributions générées incluses et actives ;
- tous les projets matérialisés pour la comparaison des totaux de référence et de projection ;
- les contrôles portant des contributions de revue ou des liens manuels, recalculés indépendamment en lecture seule.

Le code applicatif analysé correspond à `d692b36680a0d26394a6add1e7dbbc65afac83d0`. Les modifications préexistantes du dépôt sont conservées. Les seuls nouveaux fichiers de cette intervention sont ce rapport et les scripts/preuves de son répertoire de sortie.

Les chemins applicatifs `reconciliation/...` cités dans ce rapport sont relatifs à `app-suivi-reconciliation/`. Les **529 fichiers applicatifs suivis** du manifeste antérieur et les deux classeurs ont conservé leurs empreintes ; le résultat est enregistré dans `validation-et-synthese.json`. Aucun code applicatif, donnée métier, dump ou classeur n’a été modifié. Aucun déploiement, migration, commit ou push n’a été réalisé.

## 3. Ce que représentent les montants

| Information | Source de vérité existante | Précaution |
| --- | --- | --- |
| Atlas source exact | `CampaignInventory.jdd_source`, lu par `read_source()` | Préserve notamment les décimales du fichier source |
| Atlas source canonique | `CampaignInventory.data` | Souvent déjà arrondi au centime ; ne remplace pas l’archive exacte |
| Correction explicite | `AtlasAdjustment.reason/amount/active/version`, commentaire et `CampaignAction` | Respecter AMOUNT, SIGN_ERROR, DUPLICATE et le champ ciblé par la politique de campagne |
| Référence utilisée pour comparer | `comparison_amount()` et, selon le parcours, `retained_amount()` | Ce n’est pas une fonction universelle « charge projet validée » ni « part SAGE » |
| Décision individuelle de revue | `LineReview.values`, résolues par `effective()` ; photographie `CampaignReview.decision` | `amount` correspond à `total_sage_charges`, donc à R ; vérifier état et fraîcheur |
| Affectations de revue | `ControlContribution.amount/entries`, allocations confirmées du contrôle, preuves de sélection | Vérifier les parts individuelles, pas uniquement le total d’une pièce |
| Référence du lien manuel | `ManualReconciliation.amount` | Actuellement la référence admise lors du rapprochement, non nécessairement la somme SAGE |
| Parts SAGE du lien | `ManualAllocation.amount` et `entry` | Actives et courantes seulement ; conserver leur précision exacte |
| Contribution générée | `SalaryContribution.amount/entry/included/state`, `GeneratedSalaryLine` et `SalaryEvent` | La contribution incluse fait foi, pas le total du document ni le seul état d’un assessment |
| Projection de cadrage | `CampaignGlobalControl.current_data` ou `data` ; calcul par `business_inputs()` et `campaign_controls()` | C’est une projection contrôlée, pas un remplacement de la décision et de sa provenance |

Pour les deux campagnes, `metadata.amount_field = total_sage_charges`. Une correction de cette politique porte donc sur R. Le mot « retenu » employé par le code ne permet pas de déduire qu’une correction modifie Q. Dans un export fidèle, Q reprend sa source ou la correction qui lui est effectivement applicable ; R reprend l’effet SAGE démontré. Les deux peuvent légitimement différer.

Pour les générées, la charge projet et la charge SAGE à restituer proviennent toutes deux de la contribution effective : la dépense est précisément créée à partir de cette part SAGE.

## 4. Cartographie des quinze parcours

Abréviations : Rv = `LineReview` + photographie `CampaignReview` ; CC = `ControlContribution` ; LM = `ManualReconciliation` + `ManualAllocation` ; CG = `CampaignGlobalControl` ; SC = `SalaryContribution`. « Lecture partagée » désigne la recommandation, pas un service déjà ajouté.

| Parcours | Modèle portant la décision | Montant validé et ce que l’utilisateur confirme | Affectations et références SAGE | Cadrage existant | Export existant / divergence |
| --- | --- | --- | --- | --- | --- |
| 1. Correspondance exacte | Rv, affectation automatique ou manuelle | Proposition source/SAGE ; validation automatique selon politique, ou confirmation des valeurs individuelles ; `effective().amount` | `automatic_assignment`, `verified_exact_group_entry()`, CC et allocations confirmées | Photographie courante + CC contrôlés | `DecisionBatch.effects()` utilise ces preuves ; pas de divergence monétaire supplémentaire détectée |
| 2. Correspondance par montant | Rv, règle MATCH_AMOUNT | Montant de la proposition, automatique si admissible ; montant SAGE résolu | CC, références de sélection et contrôle global | Même chaîne de contributions | Même résolution ; ne pas déduire une décision d’une simple égalité de montants sans preuve |
| 3. Correspondance individuelle | Rv ou LM selon le bouton emprunté | Revue : montant individuel/écritures ; inventaire : référence Atlas **et** parts sélectionnées | CC pour la revue ; `ManualAllocation` pour l’inventaire | CC ou `business_inputs()` | Revue cohérente ; branche LM impose à tort somme = référence et peut préférer le miroir erroné |
| 4. Correspondance collective | Rv de chaque ligne, événement collectif | Tableau des montants et sélection par dépense ; `prepare_confirmation()` calcule chaque somme sélectionnée | CC individuels, sélection collective atomique | Somme des contributions propres à chaque ligne | Déjà individuel ; ne jamais recopier le total collectif sur chaque dépense |
| 5. Confirmée Atlas puis validée Équinoxe | Rv, preuve MATCH_CONFIRMED_ATLAS | Référence Atlas et écriture explicitement confirmée ; quantité résolue selon `confirmed_manual_evidence()` | Écriture vérifiée et plan d’allocation ; CC | Preuve Confirmé et politique de tolérance existante | Réutilisable ; une simple référence Atlas non validée n’est pas suffisante |
| 6. Comptabilisés incomplets régularisés | LM, actions LINK/CARRY ; parfois aucune Rv | Récapitulatif référence initiale/envisagée, Sage sélectionné, écart et correction éventuelle ; confirmation des parts | `ManualAllocation` et entrées réelles | `business_inputs()` projette les sommes par groupe, avec pièce/date SAGE | Deux blocages par dump : LM référence 209,19/11,43 contre parts 209,20/11,44 |
| 7. Corrections de montant | `AtlasAdjustment` AMOUNT | Montant corrigé explicite et justification ; correction seule ou orchestrée avec confirmation | Pas d’affectation créée par la correction seule ; lien/revue distinct si confirmé | Projection de la correction et invalidation des confirmations incompatibles | Politique de champ déjà appliquée ; ne pas créer AMOUNT pour masquer un défaut de lecture |
| 8. Corrections de signe | `AtlasAdjustment` SIGN_ERROR | Signe corrigé explicitement ; le rapprochement confirme ensuite des parts de même signe | LM ou CC selon parcours | Versions et signe contrôlés ; pas de valeur absolue substituée | Conserver la correction ; lecture des parts signées, sans écrasement par une régularisation générique |
| 9. Affectations partielles | `ManualAllocation` ou CC selon le parcours | Part affectée à chaque écriture et capacité restante, non montant intégral de l’écriture | Parts exactes et références ; `partial_allocation.entry_balances()` | Somme des parts courantes, plafonds individuels et du groupe | Ne pas réallouer le reliquat ni recopier le montant intégral d’une pièce |
| 10. Ventilations financières | LM + actions, parfois correction explicite orchestrée | `prepare_matching()` expose le montant par dépense et la ventilation ; `confirm_matching()` confirme le plan | Parts du plan vers les écritures sélectionnées | Réutilise les liens et `business_inputs()` | Même branche LM ; source existante suffisante si le plan demeure effectif |
| 11. Réaffectations de salaires ODS | Selon l’action : LM pour rattachement Atlas ; ligne générée + SC pour génération sans Atlas | Montant/part ODS récapitulé ; génération : montant de la ligne, ajustable uniquement par action explicite | LM ou SC/entrée ; `SalaryEvent` pour la génération | Contribution réellement incluse ; règles ODS conservées | Rattachement suit LM ; génération suit `_generated_row()`, actuellement Q/M vides |
| 12. Générations du Contrôle financier | `GeneratedSalaryLine`, SC, `SalaryPreview`, `SalaryEvent` | Aperçu des écritures et montants ; confirmation figée avec auteur/événement | SC vers l’entrée de campagne ; montant de la contribution | `included`, état de contribution et preuve courante | `_generated_row()` ne renseigne que le champ de politique R, pas Q/M ; masque aussi pièce/date en REVIEW |
| 13. Réexamen | Contextes de reprise/réexamen + versions des décisions ; SC pour les générées | Ancienne décision et nouveaux éléments ; seule une action autorisée tranche | Affectations anciennes, courantes ou suspendues selon la règle métier | Les décisions périmées ne doivent pas devenir effectives par l’export ; une SC REVIEW peut rester incluse | Conserver le signal interne séparément du statut comptable ; ne pas valider une proposition |
| 14. Reprises intercampagnes | `intercampaign.carry_decisions()`, Rv/LM/allocations recréés et preuves CARRY | Aucune nouvelle confirmation humaine pour une reprise compatible ; origine et date initiales conservées par le parcours moderne | Correspondances d’identités SAGE et montants de parts repris | Contrôles de compatibilité, versions et provenance de nouvelle campagne | Le défaut référence/part est recopié lui aussi ; une lecture correcte s’applique sans réécriture historique |
| 15. Doublons et neutralisations | `AtlasAdjustment` DUPLICATE ; AMOUNT 0 explicite ; preuves dédiées | Confirmation d’exclusion ou de zéro, et non validation d’une écriture fictive | Aucune consommation SAGE pour un doublon/zéro sans preuve | Exclusion ou zéro selon les règles existantes | Conserver 0 distinct de vide ; ne pas réactiver le doublon pour compléter pièce/date |

### Auteur, date, commentaire et preuve

Pour Rv : `updated_by`, `validated_at`, `validation_origin_id`, `comment`, `ReviewEvent` et photographie de campagne. Pour LM : `actor`, `comment`, versions du lien/correction, actions `CampaignAction` et leur origine de reprise. La date d’un LINK technique de reprise n’est pas nécessairement la date de validation humaine. Pour une génération : `GeneratedSalaryLine.actor/origin_campaign`, `SalaryEvent` et sélection de `SalaryPreview`, puis photographie SC.

Pour les automatiques, la source de validation et la règle doivent rester explicites ; ne pas attribuer une validation humaine à une décision moteur. Pour les reprises compatibles, l’acteur technique éventuellement nul du CARRY ne remplace pas l’auteur initial. Les preuves peuvent conserver une décision sans qu’il existe une Rv : c’est le cas des deux incomplets historiques.

## 5. Montant vu, confirmé, persisté, cadré et exporté

### Revue ordinaire, automatique ou collective

La revue résout les modes KEEP/SET/CLEAR par `effective()`. `amount` y désigne la charge SAGE. La sélection individuelle et la confirmation collective rapprochent ce montant des écritures/parts effectivement sélectionnées. Les CC et les allocations confirmées établissent l’effet ; la validité ne se déduit pas de `effective()` seul. Dans les deux snapshots, les **14 469 puis 14 699** décisions natives effectives hors liens manuels ont un montant égal à la somme de leurs parts.

Les décisions automatiques sont produites par la politique d’auto-validation, pas par un clic historique qu’on pourrait reconstituer. La source et la règle de validation font partie de la preuve. Pour une revue manuelle, les templates actuels montrent le montant affecté et les références ; pour le collectif, les montants sont individuels, même si l’opération est atomique.

### Rapprochement d’inventaire et incomplet

`selection_summary()` et le récapitulatif exposent plusieurs quantités : source Atlas, référence retenue, Sage sélectionné et écart. Le composant `templates/components/incomplete_summary.html` affiche explicitement « Référence de revue initiale Atlas », « Référence envisagée », « Sage sélectionné » et la tolérance. Les parts sélectionnées et l’éventuelle correction restent un brouillon jusqu’à la confirmation.

`confirm_inventory_link()` confirme **cette sélection admissible**, pas l’égalité de deux nombres par construction : il vérifie notamment `abs(reference - sage_total) <= tolerance`, le signe, les versions et les capacités. Il persiste la référence dans LM et les montants sélectionnés dans les allocations. Les deux informations sont donc enregistrées par le même acte.

Le cadrage, par `business_inputs()`, consomme la **somme des parts**, après contrôle de la référence et des versions. Pour les sources Comptabilisé, il projette cette somme comme montant comptable individuel ; pour les Envoyés, il produit une allocation confirmée `inventory:<id>` avec `entry_amounts`.

L’export exige au contraire `sum(parts) == link.amount`. Lorsqu’une Rv existe, `_mirror_link()` a aussi écrit `link.amount` dans `values.amount`, ce qui peut afficher la référence comme « montant affecté ». **Un simple remplacement de la garde d’égalité serait donc insuffisant** : `_atlas_row()` pourrait encore prendre le montant du miroir plutôt que l’effet des parts.

### Ce qui est démontré sur l’interface historique

Les événements et leurs preuves établissent les valeurs enregistrées et les parts confirmées. Le code des services et des templates établit le contrat actuel d’affichage/confirmation. Il n’existe pas ici de capture ni de rendu archivé de l’écran de chaque clic historique : **on ne peut certifier le texte exact ni les pixels effectivement vus par l’utilisateur à cette date**. Les montants « présentés » ci-dessous désignent les quantités du récapitulatif reconstituables, avec cette réserve explicite.

L’intention non enregistrée de faire aussi une correction de charge projet ne peut pas être inventée à partir d’une allocation SAGE. En revanche, la sélection SAGE persistée et son effet comptable sont démontrables.

## 6. Les six observations monétaires historiques

Tous les montants sont en euros. Les montants exacts Atlas sont distingués de leur référence canonique au centime. Dans ces six observations, le montant SAGE source Atlas est absent ; aucune correction active n’est présente dans l’original concerné. Les références/date ci-dessous viennent de l’écriture SAGE confirmée.

| Dump / dépense | Atlas Q source exact | Référence présentable / LM | Décision Rv persistée | Parts confirmées / effet individuel cadrage | JDD attendu Q au centime / R |
| --- | ---: | ---: | ---: | ---: | ---: |
| 28 — `22GEF0C204 / 1596616` | 362,2616 | 362,26 | 362,26, miroir manuel | 362,25 | 362,26 / **362,25** |
| 28 — `23SANIC888 / 1770777` | 209,1907 | 209,19 | Pas de Rv ; décision dans LM/actions | 209,20 | 209,19 / **209,20** |
| 28 — `24DOP0C284 / 1616878` | 11,4336 | 11,43 | Pas de Rv ; décision dans LM/actions | 11,44 | 11,43 / **11,44** |
| 29 — `23DDU0C023 / 1869567` | 429,445 | 429,44 | 429,44, miroir manuel | 429,45 | 429,45 / **429,45** |
| 29 — `23SANIC888 / 1770777` | 209,1907 | 209,19 | Pas de Rv ; décision dans LM/actions | 209,20 | 209,19 / **209,20** |
| 29 — `24DOP0C284 / 1616878` | 11,4336 | 11,43 | Pas de Rv ; décision dans LM/actions | 11,44 | 11,43 / **11,44** |

Pour `429,445`, Q exact se présente à **429,45** selon l’arrondi Excel retenu, bien que la référence canonique Atlas soit **429,44**. Ce sont deux étapes différentes : ne pas fabriquer une correction de Q pour les rendre identiques.

Les six lignes doivent restituer **Comptabilisé** et les références suivantes. La règle Q de ce tableau conserve la source : aucune décision distincte de correction de Q n’est démontrée.

| Dépense | Pièce | Date comptable | Origine de la divergence |
| --- | --- | --- | --- |
| `22GEF0C204 / 1596616` | GNF0126021446 | 2026-02-23 | Référence 362,26 gardée dans LM et miroir, part 362,25 admise à 0,01 € |
| `23SANIC888 / 1770777` | GNN0126070507 | 2026-07-20 | Incomplet : référence de revue projet 209,19, part SAGE confirmée 209,20 |
| `24DOP0C284 / 1616878` | CIF0126030660 | 2026-03-09 | Incomplet : référence de revue projet 11,43, part SAGE confirmée 11,44 |
| `23DDU0C023 / 1869567` | CDF0126091472 | 2026-09-30 | Référence canonique 429,44, part SAGE 429,45 ; miroir conserve la référence |

### 6.1. Dump du 28 : 362,26 / 362,25

Observation **1309258**, lien **366**, allocation **366**, écriture **1347292**, Rv **5501**, origine de validation campagne **1**. La revue est VALIDATED, courante, et sa photographie est courante. Auteur conservé **10**, commentaire `ok`, validation du **22 décembre à 13:57:25 UTC**. L’événement de revue **12905** est `INVENTORY_MANUAL` ; les reprises suivantes sont les événements **15988** et **18376**, avec CARRY **2966** en campagne 4.

La référence 362,26 et la part 362,25 ne sont pas deux hypothèses concurrentes : le lien a conservé la référence servant à vérifier l’admissibilité, et l’allocation a conservé l’écriture sélectionnée par le même acte de rapprochement. Le contrôle cible est EQUILIBRE, avec provenance manuelle courante et allocation confirmée individuelle **362,25**. Le total de ce contrôle est **452,82** : recopier ce dernier sur la dépense serait une nouvelle erreur.

Le montant attendu en R est donc 362,25 sans réécriture de LM/Rv. La branche historique du miroir doit être reconnue par sa provenance, pas traitée comme une correction explicite indépendante. L’erreur native est `individual_distribution`.

### 6.2. Dump du 28 : 209,19 / 209,20

Observation **1314383**, lien **328**, allocation **328**, écriture **1576159**. Aucun `CampaignReview` ne porte cette dépense : utiliser exclusivement `effective()` laisserait donc le cas sans solution. Le LINK/CARRY de campagne 4 est **2807/2808**, origine campagne 3, inventaire **846983**, action d’origine **2621**. Auteur du lien **6**, commentaire `ok`.

Les données Atlas sont Comptabilisé avec les trois informations SAGE manquantes. La référence de revue s’appuie sur le montant projet. Le cadrage projette **209,20**, et le contrôle de cette pièce est EQUILIBRE. Les pièces, dates et montant SAGE sont déjà apportés par l’allocation, sans compléter la photographie Atlas.

### 6.3. Dump du 28 : 11,43 / 11,44

Observation **1309933**, lien **305**, allocation **305**, écriture **1613852**, sans Rv. LINK/CARRY **2759/2760**, origine campagne 3, inventaire **843258**, décision de reprise résolue **2677**. Auteur conservé **1**, commentaire `Cohérente`. Le parcours antérieur contient un réexamen résolu : ne pas confondre cet état historique avec une reprise encore pendante.

L’effet individuel est **11,44**, dans un contrôle dont le total est **1 761,32**. Le groupe est EQUILIBRE et la provenance est courante. L’absence de Rv ne signifie pas absence de validation : les actions, le lien et les parts en constituent la preuve.

### 6.4. Dump du 29 : 429,44 / 429,45

Observation **1788174**, lien **1187**, allocation **1189**, écriture **2063871**, Rv **16254**, validation d’origine campagne **5**. Auteur **1**, commentaire `Correspondance de dépense`. Action **6300** de type DECISION à **09:57:25 UTC**, puis LINK **6301** à **09:58:58 UTC** ; événement de revue **22441** à **09:58:55 UTC**, `INVENTORY_MANUAL`. La revue et sa photographie sont courantes.

L’écriture sélectionnée porte **429,45** et le cadrage confirme cette part. Le miroir stocke pourtant **429,44**. Le code d’export bloque avant de pouvoir restituer l’effet. Il faut prendre l’effet SAGE prouvé, conserver la référence et l’origine historiques, et ne pas convertir ce défaut d’interprétation en correction AMOUNT obligatoire.

### 6.5. Dump du 29 : 209,19 / 209,20

Observation **1782341**, lien **784**, allocation **786**, écriture **2213820**, sans Rv. LINK **4695**, CARRY **4696**, origine campagne 4 via **2808**, inventaire **1314383** ; auteur **6**, commentaire `ok`. La reprise a reproduit la même référence et la même part. Elle n’a pas créé une nouvelle décision de montant.

Le contrôle recalculé conserve **209,20**. L’effet est démontrable sans créer une ligne de revue ni corriger la référence 209,19. Pièce et date restent GNN0126070507 / 2026-07-20.

### 6.6. Dump du 29 : 11,43 / 11,44

Observation **1778649**, lien **753**, allocation **755**, écriture **2251526**, sans Rv. LINK **4629**, CARRY **4630**, origine campagne 4 via **2760**, inventaire **1309933** ; auteur **1**, commentaire `Cohérente`. Même preuve et même écart qu’au 28, avec nouvelle identité technique de campagne.

Le cadrage consomme **11,44**, pas 11,43. Une restitution correcte peut suivre la reprise existante sans réenregistrer une correction, changer l’auteur ou déplacer la date de validation initiale.

### Évolution du premier cas entre les sauvegardes

`22GEF0C204 / 1596616` est déjà cohérent dans l’original du 29 : correction AMOUNT **362,25**, lien **835**, allocation **837**, revue à **362,25**. Les actions d’origine **4555/4556** du 28 décembre puis CARRY **4944** le 29 démontrent une correction antérieure à cet audit. **Elle doit être conservée**, même si la lecture proposée aurait permis de traiter le cas sans créer cette correction. Ce n’est pas une raison pour annuler une décision existante.

## 7. Résultats exhaustifs et comparaison au cadrage

| Mesure nouvelle, originaux restaurés | 28 décembre | 29 décembre |
| --- | ---: | ---: |
| Inventaires Atlas présents | 465 700 | 468 231 |
| Projets avec inventaire présent | 1 631 | 1 631 |
| Porteurs de décision/correction/lien évalués | 17 412 | 17 367 |
| Lignes sans ces porteurs, comptées séparément | 448 288 | 450 864 |
| Décisions natives effectives hors LM | 14 469 | 14 699 |
| Montants de ces décisions égaux à leurs parts | 14 469 | 14 699 |
| Liens manuels courants | 229 | 456 |
| Liens dont référence ≠ somme des parts | **3** | **3** |
| Liens disposant des preuves de projection contrôlées | 229 | 456 |
| Miroirs Rv dont montant ≠ parts manuelles | 1 | 1 |
| Contrôles cibles manuels recalculés, distincts | 193 | 364 |
| Divergences de signature entre cache et recalcul de ces contrôles | 0 | 0 |
| Tous contrôles portant CC ou LM recalculés indépendamment | 11 159 | 11 378 |
| Divergences cache/recalcul sur ce périmètre élargi | **0** | **0** |
| Blocages de `DecisionBatch.effects()` | **3** | **3** |
| Contributions générées incluses | 441 | 984 |
| Montant total des contributions générées | 19 229,58 | 790 474,13 |
| Références d’entrée distinctes des générées | 441 | 984 |
| Écart contribution générée / montant de son entrée dans ces données | 0 | 0 |
| Chevauchement des entrées générées / allocations manuelles | 0 | 0 |
| Projets matérialisés examinés, y compris hors inventaire présent | 1 693 | 1 693 |
| Projets avec `accounted_expected ≠ accounted_projected` | **2** | **2** |

Les 226 puis 453 autres liens ont déjà référence = affectations. Le mécanisme recommandé doit rendre exactement les mêmes montants pour ces liens, ainsi que pour les 14 469/14 699 revues ordinaires. Dans les deux snapshots, aucune autre exception native de reconstruction n’a été trouvée parmi tous les porteurs évalués.

Le recalcul élargi a épuisé **11 159 / 11 159**, puis **11 378 / 11 378** contrôles portant des contributions de revue ou des liens manuels, sans persistance, en environ **92 secondes par sauvegarde**. Montants comptabilisés/confirmés, états et signatures correspondent tous aux contrôles stockés. Cela écarte un cache périmé comme origine des six blocages. Il reste **104 / 170 contrôles ECART** dans ce périmètre : ce sont des états métier présents, pas des exceptions natives supplémentaires, et ils ne doivent pas être effacés par le correctif de lecture.

Les historiques des quatre identités métier, toutes campagnes disponibles dans chaque sauvegarde, ont également été vérifiés avec les fonctions natives `valid_context()` et `read_context()` : **17 événements sur 17 au 28, 30 sur 30 au 29**, contextes valides et complets, preuves mutualisées disponibles. Cette vérification établit l’intégrité des événements disponibles ; elle ne crée pas une archive des écrans utilisateur.

### Les deux écarts internes au cadrage

Le cadrage n’est pas uniformément cohérent jusque dans ses contrôles de total. `business_inputs()` utilise les parts effectives, mais `accounting.refresh_project()` calcule aussi un attendu individuel fondé sur `retained_amount()`, qui peut rester la référence. Les résultats persistés en montrent la conséquence :

| Snapshot / projet | Attendu fondé sur référence | Projection effective | Attendu − projection |
| --- | ---: | ---: | ---: |
| 28 / 23SANIC888 | 863 727,12 | 863 727,13 | −0,01 |
| 28 / 24DOP0C284 | 119 408,12 | 119 408,13 | −0,01 |
| 29 / 23SANIC888 | 816 952,26 | 816 952,27 | −0,01 |
| 29 / 24DOP0C284 | 119 408,12 | 119 408,13 | −0,01 |

Il faut donc partager l’interprétation des effets **aussi avec cet attendu de cadrage et la comparaison de reconstruction**. Corriger uniquement le contrôle `individual_distribution` déplacerait le problème vers `_compare()` ou conserverait un diagnostic comptable contradictoire.

Sur 23SANIC888 au 29, le total Atlas projeté vaut **1 043 896,66**, contre **1 043 896,65** pour une reconstruction fondée sur l’ancienne référence. Sur 24DOP0C284, le total Atlas demeure indéterminé pour d’autres lignes : la correction des 0,01 € ne permet pas de déclarer tout le projet fiable. Les diagnostics d’insuffisance doivent rester présents quand leur cause demeure.

### Comparaison aux exports déjà livrés

Le global contient **469 215** lignes : **468 231 Atlas + 984 générées**. La matrice contient **244 065** lignes : **243 469 Atlas + 596 générées**. Les audits Excel existants ont épuisé ces flux et vérifié les montants au centime.

Les trois R corrigés dans la copie urgente sont **429,45**, **209,20**, **11,44**, identiques aux effets SAGE démontrés dans l’original non modifié. Les pièces et dates viennent des mêmes écritures ; les identifiants/montants/états d’allocations n’ont pas été changés par ce traitement. L’export global les restitue ; celui de la matrice inclut le cas 23DDU0C023. Q continue de provenir de la source selon la politique actuelle. La solution de lecture permettrait donc les mêmes R sans créer les trois corrections techniques dans une nouvelle copie de l’original.

Les sources sans cadrage comparable ne sont pas certifiées par extension : les audits de reconstruction antérieurs indiquent respectivement **1 588 / 1 597 projets comparés**, **40 / 31 sans comparaison disponible**, **3 bloqués**. La nouvelle analyse complète les preuves sur les décisions et les écarts internes ; elle ne transforme pas les totaux inconnus en totaux validés.

### Anomalies de restitution dans les 469 215 lignes

Les preuves Excel de l’audit précédent restent valides : **1 143 lignes distinctes**, **115 projets**, **3 264 contrôles de restitution en échec**. Pour la matrice : **698 lignes**, **67 projets**, **1 951 contrôles**. Ce ne sont pas 1 143 nouvelles décisions à prendre.

| Famille du dernier export | Volume | Source de vérité / traitement |
| --- | ---: | --- |
| Générées avec M/Q manquants | 984 | Contribution incluse, correctif de projection |
| Dont REVIEW avec pièce/date masquées | 3, incluses dans les 984 | Preuve SAGE encore valide et effet conservé ; distinguer suivi et statut comptable |
| Envoyé SAGE avec R renseigné | 81 | Statut effectif Envoyé : vider R/pièce/date dans la restitution seulement |
| Comptabilisés source incomplets | 138 | 60 régularisés par lien effectif ; **78 sans régularisation** |

Les 60 régularisés ne doivent pas être comptés comme 60 absences de décision. Les familles et les nombres de contrôles peuvent se recouper ; la liste dédoublonnée fait foi.

## 8. Réutilisation des services et source de vérité partagée

**Il existe déjà les données et les vérifications, mais pas un unique appel public renvoyant pour tous les parcours Q, R, pièces, dates, statut, effectivité et provenance.** Il faut composer les services existants dans une lecture cohérente, plutôt que persister un montant supplémentaire.

| Composant | Réutilisation utile | Insuffisant pris seul |
| --- | --- | --- |
| `effective()` | Résout KEEP/SET/CLEAR de la revue | Ne vérifie ni validation, ni fraîcheur, ni capacités ; miroir LM historique potentiellement faux |
| `is_current()` | Vérifie signature des sources, contexte et base métier/version de lien | Ne prouve pas à lui seul l’effet d’une sélection ni la somme des parts |
| `current_manual_link()` | Active le lien compatible avec référence/correction/version et non doublon | Ne vérifie pas à lui seul toutes les allocations et leurs plafonds |
| `business_inputs()` | Applique les corrections et projette les liens selon leur effet réel ; fournit la provenance | Fonction par lots de projection de groupes, pas une API universelle de restitution d’une ligne |
| `campaign_controls()` | Recalcule sans écrire les effets et leurs contrôles de groupe ; utilisable pour la preuve de fraîcheur | À appeler en ensembles, pas une fois par ligne ni via un service de recalcul persistant |
| `DecisionBatch` | Charge les revues, parts et contrôles sans requête par effet | Son contrat LM confond encore référence et effet ; son résultat doit être corrigé sur ce point |
| `contribution_is_current()` et preuves Exact/Confirmé | Préservent les règles fines déjà validées | Ne pas remplacer ces règles par une tolérance générale |
| SC + sélection actuelle des générées | Conservent inclusion, montant, entrée et signal de suivi | Ne pas déclencher `sync_contributions()` pendant un export pour refaire les décisions |

### Contrat de lecture minimal recommandé

Sans nouveau modèle, le lecteur devrait rendre séparément : charge projet avec sa provenance/correction applicable ; référence de comparaison ; montant SAGE effectif ; parts exactes et références ; statut comptable ; preuve d’effectivité ; commentaire/corrections ; signal de réexamen et origine de validation.

Priorités : doublon/neutralisation selon leurs règles ; lien manuel courant et sa preuve ; revue validée courante et ses contributions ; contribution générée incluse pour une ligne créée ; données source applicables si aucune décision nouvelle n’existe. Il ne faut pas faire d’un cache la priorité absolue contre une décision plus récente.

Pour LM, vérifier au minimum : lien actif ; versions de correction et référence compatibles ; absence de doublon/pending incompatible ; allocations actives et non vides ; campagne/projet/exercice et éligibilité des entrées ; signes ; montant de chaque part et capacité cumulée de l’écriture ; capacité du groupe ; provenance manuelle courante et projection conforme ; références non ambiguës. Pour un Envoyé confirmé, vérifier aussi les montants et `entry_amounts` de l’allocation confirmée individuelle.

La référence doit encore satisfaire les règles d’admission et la tolérance existantes. L’effet doit être **égal exactement** à la somme des parts effectives, pas « proche » de n’importe quel montant d’écran. L’égalité aujourd’hui erronée référence = effet est remplacée par deux contrôles distincts ayant chacun leur sens. Si ces preuves échouent, maintenir le blocage/réexamen existant.

Un miroir historique `INVENTORY_MANUAL` ne doit pas l’emporter sur les parts de son propre lien. Une correction AMOUNT/SIGN_ERROR explicite n’est pas ce miroir : elle reste une décision distincte à conserver et à vérifier. Aucune priorité aveugle « somme des allocations remplace tout » n’est recommandée.

### Partage avec le cadrage et les vues

Réutiliser la même lecture pour le montant affecté affiché, R dans l’export, les attendus individuels du cadrage et le montant comparable de `_atlas_row()`. Conserver les sources initiales et la référence de rapprochement à part. `business_inputs()` apporte déjà le bon principe de projection ; son contrôle doit rester cohérent avec le lecteur individuel.

La matérialisation persistée du cadrage est une opération distincte. Un correctif de code ne réécrit pas spontanément les `AccountingProject` existants ; si leur rafraîchissement devient nécessaire pour l’interface après validation, utiliser ultérieurement le service normal, avec une opération explicitement cadrée. L’export ne doit pas réparer silencieusement les caches ni réécrire les décisions. Pour la lecture, utiliser une projection vérifiée cohérente et conserver les diagnostics réellement indépendants.

## 9. Correctif minimal des générées

Fichiers concernés : `reconciliation/corrected_jdd.py`, principalement `Reconstruction._generated_row()`, et son point de consommation des preuves d’effectivité. Complexité faible pour les cellules, modérée pour les garanties partagées. Aucun changement de modèle nécessaire.

Le filtre existant retient `included=True`, `line.active=True`, hors DELETED/REPLACED/SUSPENDED. `_generated_row()` contrôle déjà la campagne, le projet, l’exercice, la référence et l’éligibilité de l’entrée. Pour une contribution qui satisfait ces conditions et reste effective :

- M = **Comptabilisé** ;
- Q = `contribution.amount` ; R = le même `contribution.amount` ;
- N/O = date/pièce de l’entrée SAGE effective ;
- conserver `review_required` et son signal de suivi séparément du statut comptable.

Ne pas copier le montant intégral d’un document. Au 29, les **984 contributions ont 984 entrées distinctes** et totalisent **790 474,13**. Certains documents sont communs à plusieurs entrées : 14 groupes projet/pièce comportent 40 générées. Le fait que chaque contribution égale actuellement son entrée ne justifie pas de remplacer durablement `contribution.amount` par le total de pièce ou une autre quantité.

Répartition : **822 ODS**, **162 hors ODS** ; **981 ACTIVE**, **3 REVIEW**. Les trois REVIEW sont toujours incluses, avec entrée et montant SAGE inchangés :

| Projet / ligne générée | Montant | Restitution proposée |
| --- | ---: | --- |
| 23EDI0C377 / 816 | 4 500,00 | Comptabilisé, Q/R et références, signal REVIEW conservé |
| 23EDI0C378 / 532 | 22 155,00 | Même règle |
| 25EDI0C033 / 486 | 45,18 | Même règle |

Il ne faut pas exclure indistinctement un `SalaryAssessment.REVIEW` : 12 autres contributions sont ACTIVE, vérifiées et rattachées à un assessment REVIEW. Le mécanisme d’inclusion de SC distingue déjà les situations. `salary_assessment.sync_contributions()` peut suspendre une génération face à une nouvelle correspondance Atlas ; cette règle doit rester inchangée et ne doit pas être rejouée pendant cet audit/export.

Le risque principal du correctif est de confondre REVIEW avec absence de comptabilisation ou, inversement, de réinclure une contribution suspendue. La dépendance est la preuve d’effectivité existante, pas une nouvelle confirmation.

## 10. Envoyés SAGE et incomplets à isoler

### 10.1. Les 81 Envoyés

Fichier concerné : `reconciliation/corrected_jdd.py`, finalisation de `_atlas_row()` après détermination du statut effectif. Complexité faible ; risque de nettoyer trop tôt une ligne ensuite devenue Comptabilisé.

**Si le statut effectif final est Envoyé SAGE**, vider R, N/date et O/pièce, y compris si R vaut zéro. Conserver Q et les commentaires/corrections applicables ; laisser la source Atlas intacte. Une ligne source Envoyé devenue Comptabilisé par une affectation effective doit conserver ses informations SAGE.

Les 81 cas comprennent **65 UNMATCHED/DRAFT** et **16 Confirmé sans validation courante effective** ; 16 comportent aussi une pièce et une date. Aucun de ces indices source ne justifie de créer une affectation. Un R égal à zéro reste une information à enlever pour cette règle d’affichage.

Si l’écart comptable S dépend de R, appliquer la règle cohérente de colonne calculée avec une valeur absente : ne pas conserver un écart présenté comme recalculé à partir d’un R effacé. L’absence de R ne doit pas être transformée en zéro de calcul.

Le nettoyage retire **1 012 487,43** de la somme des R affichés dans le global, **1 005 601,85** dans la matrice. Il ne supprime aucune allocation ni charge du cadrage : c’était de l’information source conservée à tort dans une colonne de restitution.

### 10.2. Les 78 incomplets sans régularisation

Parmi les 138 Comptabilisés source incomplets, 60 ont déjà une solution effective par LM ; les 78 autres ne doivent pas être arbitrairement régularisés. Pour ces 78 : pièce/date absentes ; **72 R absents**, **6 R nuls**.

| Situation à préserver | Volume / identités | Conséquence |
| --- | --- | --- |
| Doublons neutralisés | 4 : 1734866, 1785727, 1788569, 1941209 | Ne pas réactiver ni affecter une écriture pour remplir les colonnes |
| Corrections AMOUNT 0 explicites | 2 : `23PSE0C318 / 1587122`, `24DDU0C258 / 1709649` | Préserver le zéro, sans inventer pièce/date |
| Autres incomplets | 72 | État source conservé et manque documenté ; arbitrage ultérieur si aucune décision effective |

La recherche de candidats avait identifié 56 candidats uniques compatibles, dont les 4 doublons ; les **52 autres restent des candidats**, pas des validations. Elle identifie aussi 17 cas insuffisants, 4 sans candidat à partir des références disponibles et 1 à plusieurs candidats. Cette classification ne permet ni nouvelle validation implicite ni rétrogradation automatique vers Envoyé SAGE.

Pour la matrice : 21 des 60 régularisés et 31 des 78 non régularisés. Le traitement de ces exceptions ne doit pas bloquer les corrections déterministes des générées et des Envoyés.

### 10.3. Références multiples

L’audit a relevé 19 revues à plusieurs parts : 18 avec deux parts et une avec quatre. Elles ont actuellement une seule pièce et une seule date par ligne : pas d’arbitrage scalaire nécessaire pour ces observations. Si une future décision porte plusieurs pièces/dates distinctes, l’export à une cellule ne peut inventer une référence principale. La conservation détaillée en commentaire existe, mais rendre pièce/date obligatoires dans ce cas demanderait une convention métier de restitution, éventuellement plusieurs lignes. Ce n’est pas un manque de montant à combler par un nouveau champ.

## 11. Précision monétaire et migration

| Niveau | Situation observée | Choix minimal |
| --- | --- | --- |
| Source Atlas | Décimales exactes dans `jdd_source`, canonique parfois au centime | Lire la bonne source sans écraser l’archive |
| Parts SAGE | `ManualAllocation.amount` à neuf décimales ; références/parts détaillées des décisions | Additionner en Decimal exact |
| Référence LM, corrections, CC | Plusieurs champs à deux décimales | Ne pas leur imposer artificiellement le rôle d’un effet exact déjà représenté ailleurs |
| Générées | `ExactEuroField`, jusqu’à neuf décimales | Réutiliser SC exacte ; pas de nouveau champ nécessaire |
| Cadrage | Sommes Decimal des effets et contrôles de tolérance selon parcours | Ne pas arrondir les parts avant l’intégrité |
| Excel | Présentation finale au centime | Conserver la politique actuelle, sans généralisation à neuf décimales |

Les six écarts sont tous au centime. Ils ne proviennent pas d’une impossibilité de stocker 362,25 ou 429,45. L’exemple **429,445 source → 429,44 canonique / 429,45 à l’export** illustre une différence de représentation et d’arrondi, pas une perte de la part SAGE confirmée. Pour un futur effet à neuf décimales déjà enregistré dans les allocations, sa somme exacte peut être lue sans la repersister dans un champ à deux décimales.

Les tests de bornes de l’audit précédent démontraient que certains services de correction/référence n’acceptent pas toutes les valeurs à neuf décimales. **Cela ne démontre pas qu’il faut migrer ces modèles pour exporter des affectations exactes déjà disponibles.** Les contrôles de cohérence doivent porter sur le rôle de chaque quantité.

Un besoin futur de saisir une correction utilisateur exacte non représentable dans `AtlasAdjustment.amount`, ou de conserver un montant effectif indépendant des allocations, demanderait une étude ciblée du contrat concerné. Aucun cas de ce type imposant une migration pour cette restitution n’est démontré sur les deux dumps. Un champ ajouté aujourd’hui ne reconstituerait pas rétrospectivement une intention absente des preuves.

## 12. Comparaison des options techniques

| Option, ordre demandé | Suffisance démontrée | Fichiers principalement concernés | Complexité, risques et dépendances |
| --- | --- | --- | --- |
| **1. Lecture partagée des données/services existants** | Oui pour les six observations monétaires, les liens cohérents, générées et Envoyés déterministes, sous vérification des preuves | `corrected_jdd.py`, `business.py` ou petit module de lecture adjacent, `business_calculation.py`, `accounting.py` ; usages d’affichage dans vues/templates concernés | Modérée : distinguer Q/référence/R, éviter une lecture N+1, comparer un cadrage frais, préserver les gardes et les cas indéterminés |
| **2. Correctif ciblé des confirmations** | Complément utile pour que les nouvelles Rv manuelles n’affichent plus la référence comme effet SAGE ; pas requis pour réécrire l’histoire | `business.py::_mirror_link()`, `confirm_inventory_link()` pour transmettre/réutiliser les parts exactes déjà validées ; revue et photographie | Faible à modérée : atomicité, idempotence, signatures et auteur/date ; dépend du contrat de lecture de l’option 1 |
| **3. Extension localisée du contrat/modèle** | Non nécessaire démontrée ici ; à réserver à une information réellement absente/non représentable | Modèle précis seulement si le besoin est établi ; migrations et reprise alors à concevoir | Plus forte : compatibilité historique/imports, performances, double source de vérité ; ne résout pas une preuve historique absente |

L’option 2 ne doit pas remplacer `link.amount` par les parts : `current_manual_link()` et les versions utilisent encore la référence pour vérifier le contexte. Elle doit rendre cohérente la vue/photographie de l’effet SAGE, tout en conservant la référence et toute correction explicite. Pour les valeurs exactes non représentables dans un champ de synthèse à deux décimales, le lecteur conserve la somme exacte existante plutôt que de tronquer l’effet.

Le montant de revue du miroir est enregistré dans un JSON `values.amount`, sous forme de chaîne : y recopier la somme Decimal exacte des parts ne requiert pas de migration de champ monétaire. La référence à deux décimales du lien garde son rôle distinct.

Les conditions d’admission et de tolérance restent celles d’aujourd’hui. Aucune nouvelle confirmation n’est à demander pour un rapprochement déjà admissible et prouvé. Les écritures transactionnelles futures continuent de passer par les services existants ; l’export reste un lecteur.

## 13. Impact sur l’histoire et les reprises

### Validations historiques

La solution recommandée ne change ni les allocations, ni leur activité, ni les corrections, ni les événements passés. Elle distingue une référence de comparaison d’un effet comptable déjà confirmé. Les commentaires, auteurs, dates et origines sont conservés. Une correction explicite déjà faite, comme 22GEF au 29, demeure applicable.

Les preuves d’origine `INVENTORY_MANUAL`, les actions et leur contexte permettent d’expliquer les miroirs incohérents sans les transformer en nouvelles décisions. Là où une preuve manquerait, le lecteur ne doit pas combler le manque par une supposition. Les annexes distinguent l’état actuel vérifié, l’événement historique et le rendu d’écran non archivé.

### Nouveaux imports

`intercampaign.carry_decisions()` remappe les références et recrée les parts en conservant la référence du lien. `_restore_line()` conserve, selon les conditions de reprise, l’origine/date de validation. Le défaut observé est donc transportable ; la lecture proposée l’est aussi, puisqu’elle reprend les parts et contrôle leur nouvelle effectivité.

Une source modifiée, une écriture disparue, un changement de correction ou une capacité incompatible doivent continuer de produire une reprise à revoir. La règle ne doit pas devenir « toute allocation reprise est valable ». Les empreintes et témoins de compatibilité sont indispensables.

Le parcours ancien de `business_carry._carry_legacy_actions()` peut rejouer les services de confirmation et donc `_mirror_link()`, avec de nouveaux événements/dates. **Ne pas utiliser ce rejeu pour réparer des validations historiques en masse.** Le correctif lecteur évite cette opération ; le producteur peut être corrigé pour les prochains appels, avec recette spécifique des deux chemins de reprise.

## 14. Risques, limites et portée des conclusions

1. Aucun écran historique n’a été rejoué ni aucune requête de confirmation envoyée. Les quantités confirmées sont prouvées par les décisions/allocations/histoires ; l’affichage historique exact n’est pas archivé.
2. Les copies locales sont des restaurations antérieures. L’écart de version de restauration PostgreSQL déjà documenté dans les audits initiaux reste une limite de l’environnement ; aucune production active n’a été consultée.
3. Les sources sans montant ou référence ne deviennent pas complètes parce que le lecteur est corrigé. Les 78 cas et les totaux de projet indéterminés conservent leurs diagnostics.
4. Les chiffres de cache, décision et comptabilité n’ont pas toujours le même périmètre : un total de pièce, un total de projet et une part individuelle ne sont pas interchangeables.
5. Les contrôles de capacité doivent tenir compte des parts concurrentes, y compris signes et allocations multiples. Un total absolu isolé n’est pas une preuve suffisante. Les contrôles existants de parcours doivent être réutilisés, pas remplacés par la seule tolérance de 0,01 €.
6. La correction de présentation modifie légitimement les sommes brutes des colonnes aujourd’hui erronées : remplir Q des générées ajoute 790 474,13 à son affichage, vider R des Envoyés retire 1 012 487,43. L’invariant pertinent est la conservation des décisions/affectations et la concordance avec leur périmètre, pas la conservation de ces sommes affichées fautives.
7. Cette investigation n’est pas une implémentation ni une preuve de recette d’un futur patch. La recette proposée doit vérifier les contrôles reformulés et leurs refus.

## 15. Recommandation technique finale et découpage

Retenir **option 1 + complément ciblé option 2**, sans migration démontrée nécessaire. Ne pas automatiser le script urgent sur la production. Ne pas ouvrir une refonte générale ni une migration à neuf décimales.

| Lot proposé, après validation | Livrable concret | Fichiers, dépendances, risque |
| --- | --- | --- |
| A. Restitution déterministe | Générées M/Q/R/pièce/date ; nettoyage des Envoyés après statut final ; conservation du signal REVIEW | `corrected_jdd.py` ; faible/modéré, dépend des filtres d’inclusion/proof existants ; pas de nouvelle décision |
| B. Lecture des effets partagée | Séparer référence/charge projet/effet SAGE ; contrôler LM et revues ; harmoniser R, montant comparable et attendu du cadrage | `business.py` ou module de lecture dédié proche des services, `business_calculation.py`, `corrected_jdd.py`, `accounting.py` ; modéré, principal risque de divergence ou coût par ligne |
| C. Prévention lors de confirmation | Miroir de revue et affichage du montant affecté cohérents avec les parts ; référence et corrections conservées | `business.py::_mirror_link()`, usages de revue/templates et photographie ; dépend du lot B, signatures et idempotence à vérifier |
| D. Exceptions métier | Liste de 78 incomplets, doublons/zéros et convention multi-références | Aucun automatisme de validation ; spécification/arbitrage distinct, sans bloquer A/B |

Les lots B/C doivent aussi vérifier les usages de `retained_amount()` : ne pas changer globalement sa sémantique de référence si les écrans de comparaison et les reprises en dépendent. Préférer un résultat explicite de lecture d’effet et les points d’appel concernés. Aucun nouveau champ n’est justifié simplement pour éviter cette distinction.

## 16. Plan de tests et de recette utile

Ce plan concerne le futur correctif. Aucune suite applicative générale ni test sans lien avec le besoin n’a été exécuté pendant cette investigation.

| Vérification nécessaire | Preuve attendue |
| --- | --- |
| Six observations, sur originaux non corrigés | R exacts 362,25 / 209,20 / 11,44 et 429,45 / 209,20 / 11,44 ; Q et corrections applicables conservés ; références correctes ; aucune écriture métier |
| Refus de preuve invalide | Lien inactif, version périmée, correction changée, signe incompatible, entrée ambiguë, capacité dépassée, reprise pendante : pas d’export transformé en validation |
| Non-régression des décisions cohérentes | 226/453 LM cohérents et 14 469/14 699 revues ordinaires : mêmes effets ; conserver cas négatifs, parts partagées et corrections de signe |
| Générées sur volumes réels | 984 lignes, 790 474,13, M Comptabilisé, Q/R de chaque contribution ; 3 REVIEW incluses gardent pièce/date et signal ; suspendues/exclues restent exclues |
| Envoyés finaux | 81 cas nettoyés ; R zéro devient vide ; source inchangée ; Envoyé source devenu Comptabilisé conserve ses références effectives |
| Zéros/doublons/incomplets | Zéro distinct de None ; 4 doublons non réactivés ; 2 corrections 0 conservées ; aucun des 78 validé implicitement |
| Cadrage et contrôles de reconstruction | Les attendus utilisent les mêmes effets ; les deux écarts artificiels de 0,01 disparaissent de la comparaison, sans effacer les autres insuffisances |
| Reprise moderne et ancienne | Même décision compatible lue après import, origine conservée ; contexte modifié toujours à revoir ; pas de réécriture de l’histoire comme moyen de réparation |
| Production de classeurs en copie isolée | 469 215 lignes globales et 244 065 matrice à périmètre constant ; montants Excel au centime ; flux par lots, temps/requêtes/mémoire bornés |

La recette de conservation doit comparer les empreintes des tables décisionnelles/sources et les identifiants/montants/états des allocations avant/après lecture. La recette des producteurs autorise seulement les nouvelles actions attendues, pas des réécritures historiques de masse. Ne pas exiger une égalité de sommes brutes Q/R avant/après les correctifs de présentation expliqués ci-dessus.

## 17. Annexes et conclusion explicite

Preuves nouvelles :

- [Synthèse et conservation](output/audit-restitution-decisions/validation-et-synthese.json).
- [Mesures du 28](output/audit-restitution-decisions/synthese-28122026.json) et [du 29](output/audit-restitution-decisions/synthese-29122026.json).
- [Divergences du 28](output/audit-restitution-decisions/divergences-28122026.csv) et [du 29](output/audit-restitution-decisions/divergences-29122026.csv).
- [Liens et preuves de cadrage du 28](output/audit-restitution-decisions/liens-manuels-28122026.json) et [du 29](output/audit-restitution-decisions/liens-manuels-29122026.json).
- [Cas historiques du 28](output/audit-restitution-decisions/cas-historiques-28122026.json) et [du 29](output/audit-restitution-decisions/cas-historiques-29122026.json).
- [Recalcul élargi du cadrage au 28](output/audit-restitution-decisions/cadrage-recalcule-28122026.json) et [au 29](output/audit-restitution-decisions/cadrage-recalcule-29122026.json).
- [Histoire vérifiée au 28](output/audit-restitution-decisions/histoire-verifiee-28122026.json) et [au 29](output/audit-restitution-decisions/histoire-verifiee-29122026.json).
- Les fichiers `decisions-*`, `cadrage-*`, `generations-*`, `histoire-verifiee-*` et journaux du même répertoire permettent de retrouver les contrôles et les données détaillées.

**Peut-on simplement restituer le montant effectivement validé dans Équinoxe ?** Oui, quand la décision et son effet sont démontrés. Il faut lire le bon montant selon le parcours et vérifier sa validité. Pour les six observations, les parts SAGE confirmées fournissent déjà R sans nouvelle décision. Cela ne signifie pas que Q doit systématiquement être égal à R.

**Où se trouve aujourd’hui cette information ?** Dans les valeurs de revue et leur photographie, les contributions/allocations confirmées, les liens et `ManualAllocation`, ou `SalaryContribution` pour les générées ; avec sources/corrections séparées et preuves d’histoire/effectivité. Aucun de ces champs ne couvre seul tous les parcours.

**Pourquoi l’export ne l’exploite-t-il pas correctement dans certains cas ?** Il assimile la référence LM à l’effet SAGE, peut reprendre un miroir Rv de cette référence, omet M/Q des générées, masque pièce/date des REVIEW encore incluses et conserve des informations source SAGE pour des Envoyés finaux. La comparaison de cadrage partage aussi par endroits la confusion référence/effet.

**Peut-on résoudre le problème sans migration ?** Oui pour les anomalies déterministes démontrées ici, avec les données et services existants. Aucune migration n’est justifiée comme préalable. Une preuve absente ne se répare pas en ajoutant un montant redondant.

**Quel est le correctif minimal permettant d’éviter sa réapparition ?** Une lecture d’effet partagée par affichage/cadrage/export, qui conserve séparément la référence et les corrections, puis un miroir des nouvelles confirmations cohérent avec les parts déjà validées. Ajouter les correctifs localisés de présentation des générées et Envoyés. Conserver les contrôles, versions, capacités et règles de reprise.

**Quels cas exigent réellement une évolution plus importante ?** Un besoin nouveau de correction exacte non représentable ou de décision indépendante non stockée, s’il est démontré ; une convention de restitution de plusieurs pièces/dates ; et les arbitrages métier des incomplets sans preuve. Aucun de ces points ne démontre aujourd’hui la nécessité d’une extension générale du modèle pour les six cas ou les corrections de restitution identifiées.
