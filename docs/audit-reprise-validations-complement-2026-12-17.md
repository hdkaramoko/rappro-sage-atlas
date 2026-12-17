# Audit complémentaire — reprise des validations Equinoxe

17 décembre 2026. **378 validations candidates à une reprise sans revue individuelle, 28 obsolètes et 111 à réexaminer.** Ce bilan suppose une exception CLO limitée aux lignes sans dépendance CLO et la restauration explicite des auteurs/périmètres. Ce n’est pas un nombre de validations déjà réactivées ni une autorisation de contourner le comparateur actuel.

## Bilan des 517 validations

| Catégorie exclusive | Nombre |
| --- | --- |
| Réactivables à l’identique | 327 |
| Réactivables avec alignement du retenu sur Sage | 48 |
| Réactivables malgré évolution Atlas non significative | 3 |
| Devenues obsolètes : Comptabilisé | 28 |
| À réexaminer : Nature de dépenses Sage | 108 |
| À réexaminer : écart hors tolérance | 3 |
| TOTAL | 517 |

Les 486 lignes Atlas strictement identiques se répartissent en 327 identiques + 48 avec alignement + 108 divergences d’attribut Sage + 3 écarts hors tolérance. Les 31 autres donnent 3 évolutions mineures + 28 obsolètes. Les catégories sont exclusives, avec priorité à l’obsolescence puis aux incompatibilités. Les corrections et liens ne s’additionnent pas aux 517 : ils peuvent concerner les mêmes lignes.

Sans exception spécifique CLO ni correspondance des comptes, la reprise intercampagnes existante n’autorise pas ces 378 réactivations telles quelles. Le potentiel retenu ici conserve intégralement le contrôle des autres politiques, attributs, preuves, signes et capacités.

## CLO : un cas réel à isoler, aucun dans les 517 validations

Aucune des 517 validations ne mobilise une preuve CLO. En revanche, un lien d’inventaire hors des 517 en contient une : **Atlas 1665867, projet 19DDU0C041**. Sa correction est de **4 213,38 EUR**, répartie sur GNF0126041594 pour 4 213,38 EUR et CLO012606001216 pour **0 EUR**. La source conserve une action LINK et deux événements de revue contenant CLO. Le lien historique est donc réellement affecté par la nouvelle politique.

En cible, CLO012606001216 est exclue ; les services actuels refusent aussi une part nulle. Ce lien ne peut pas être recopié tel quel. Conserver intégralement son historique et sa correction ; proposer à la revue une nouvelle sélection sur GNF seule, dont la somme reste 4 213,38 EUR. Ne pas supprimer silencieusement l’ancienne part CLO ni la réactiver.

Impact indirect mesuré dans les projets des validations : **546 écritures CLO dans 37 projets**, toutes exclues en cible. Leur somme est **0 EUR dans chacun de ces 37 projets**, mais de nombreuses lignes ont des montants non nuls qui se compensent. L’exclusion change donc les populations, diagnostics et volumes ; une somme nette nulle ne suffit pas à prouver leur neutralité. Les contrôles des 378 candidats sont standards, n’utilisent aucune référence CLO et la simulation conserve les exclusions cibles.

Mécanisme recommandé, à concevoir uniquement dans le futur adaptateur de reprise : un certificat de non-impact par décision vérifie que la seule différence d’exclusion est l’ajout de CLO, qu’aucune preuve/part/clé de contrôle réutilisée ne dépend de CLO, que les écritures restent éligibles, et que les capacités sont démontrées dans la cible avec sa politique réelle. Cette attestation peut lever le motif de différence de politique **pour cette reprise seulement**. Ne modifier ni `carry_compatibility`, ni les métadonnées des campagnes, ni le traitement général des imports. Le lien 1665867 ne satisfait pas ce certificat.

## Preuves Sage, attributs et capacités

Les 538 preuves du premier audit retrouvent toutes exactement leur contenu métier d’écriture hors référence dérivée, avec une correspondance unique. Les 116 différences strictes s’expliquent entièrement par **115 changements de l’attribut « Nature de dépenses »** et **1 changement d’éligibilité CLO**. Exemple : LBF0126100074 passe de « Rembt hebergt Experts » à « Utiliser 625210 » ; montant, date, tiers, journal, numéros de ligne et pièce restent identiques.

Parmi les 517 validations : 115 sont touchées par cet attribut, dont 7 devenues Comptabilisé et **108 encore candidates**. Les autres attributs vérifiés, notamment Référence/BAP, comptes comptables et TVA, sont inchangés. Le code de calcul ne mobilise pas directement ce libellé, mais **`business_carry.sage_identity` le signe**. L’absence de différence financière ne permet pas de neutraliser cette garantie existante. Les 108 restent donc en réexamen dans le scénario conservateur. Un élargissement requerrait une décision explicite sur une équivalence limitée à cet attribut et une recette dédiée ; il n’est pas appliqué dans ce bilan.

Pour les 489 validations non obsolètes, les preuves cibles sont présentes : contrôles standards et appartenance des écritures pour les contributions ; sélection explicite d’inventaire pour les liens manuels, sans exiger une proposition moteur. Les règles de rapprochement source/cible sont identiques ligne par ligne. Aucune collision de référence ni réservation cible concurrente n’a été trouvée sur les références sélectionnées ; aucun conflit entre les candidats ou avec les 15 liens compatibles. Les réservations des sources Comptabilisé ont aussi été contrôlées selon le principe de `partial_allocation.entry_balances`.

Les 517 décisions totalisent chacune leurs contributions/parts à leur montant validé exact. Elles comprennent 5 montants négatifs, 7 sélections multiécritures et 5 liens d’inventaire. Aucun fractionnement non nul inférieur au montant de l’écriture n’a été observé dans les parts explicites examinées ; aucune ventilation supplémentaire n’a été inventée. Les calculs gardent les montants signés et la précision Decimal, avec vérification distincte des capacités par écriture et par contrôle.

## Les 31 évolutions Atlas

Les 28 passages à Comptabilisé concernent 4 projets : 21DDU0C313 (1), 20GEF0C003 (6), 22DDU0C190 (20), 22SSE0C327 (1). Tous présentent le même ensemble de champs modifiés : `bap_status`, `sage_document_number`, `accounting_date`, `total_sage_charges`. La pièce et la date sources initialement vides deviennent renseignées ; le statut passe d’Envoyé SAGE à Comptabilisé. Cinq exemples :

| Id Atlas | Projet | Pièce Sage actuelle | Date actuelle | Charges Sage Atlas avant → après | Ancien validé |
| --- | --- | --- | --- | --- | --- |
| 1775965 | 21DDU0C313 | NDF0126070478 | 2026-07-15 | absent → 1500.00 | 1500.00 |
| 1784167 | 20GEF0C003 | NDF0126071090 | 2026-07-30 | absent → 3555.00 | 3555.00 |
| 1788188 | 22DDU0C190 | TUF0126070227 | 2026-07-30 | absent → 1.79 | 1.79 |
| 1788186 | 22DDU0C190 | TUF0126070227 | 2026-07-30 | absent → 1.05 | 1.05 |
| 1569116 | 22SSE0C327 | FAF0126011144 | 2026-01-20 | absent → 69.27 | 69.27 |

Les 28 montants courants totalisent **23 063,59 EUR**, exactement leurs anciens montants validés. Ils figurent déjà dans C des contrôles cibles, avec E nul et contrôles équilibrés sur les clés concernées. L’ancienne confirmation ne doit pas être rejouée : elle ajouterait à tort la même dépense dans E. L’archivage des anciens états ne contribue ni à C ni à E ; il ne crée donc aucun double comptage. Les 28 n’ont plus de LineReview en cible et ne doivent pas en recevoir une artificiellement pour réactiver l’ancienne décision.

Les trois autres évolutions sont exhaustivement les suivantes :

| Id Atlas | Projet | Référence Sage | Champ unique modifié | Avant | Après |
| --- | --- | --- | --- | --- | --- |
| 1752256 | 23SANIC508 | GNA0126060002 | planned_unit_price | 800 | 46300 |
| 1853952 | 24PSE0C186 | RWF0126090051 | planned_unit_price | 7601.1677 | 10618055.1081 |
| 1853951 | 24PSE0C186 | RWF0126090051 | planned_unit_price | 7172.9329 | 10618055.1081 |

Aucun autre champ de `CampaignInventory.data` ne diffère sur ces trois lignes. `planned_unit_price` est un contexte descriptif absent des champs significatifs du comparateur de reprise ; il ne change ni les charges, ni les parts, ni les preuves Sage. Il reste dans la source cible et dans les signatures reconstruites ; l’ancienne valeur demeure dans l’historique. Ces trois validations sont candidates sans changement de montant.

Le [détail exhaustif des 31 évolutions](audit-reprise-2-evolutions-31.csv) contient les avant/après de chaque champ, identifiants Atlas, projets et références Sage.

## Alignement des montants

Distinction essentielle : **ancien montant validé = part Sage affectée pour les 517 validations**. L’alignement ne consiste donc pas à changer leurs parts ou à remplacer le montant validé par le total d’une pièce. Il concerne la référence Atlas retenue dans le circuit métier, qui peut encore différer du montant déjà validé.

Pour chaque ligne, la référence suit `business.source_amount` et la correction active éventuelle. La simulation utilise les parts persistées pour les liens ; pour les sélections intégrales, les montants des seules écritures sélectionnées, jamais le total répété du groupe. Seuil applicable : **0,05 EUR pour MATCH_BAP/MATCH_INDIVIDUAL**, **0,01 EUR pour les autres règles** ; les règles source/cible sont les mêmes. La capacité exacte d’une écriture n’utilise aucune tolérance.

**48 lignes sont alignables**, toutes dans la population Atlas identique. Écarts entre 0,01 et 0,04 EUR ; **impact net +0,20 EUR**, mouvements absolus **0,62 EUR**. Il faut prévoir une correction AMOUNT à la part Sage via `business.correct_inventory`, puis une décision/confirmation compatible avec sa nouvelle version. Le motif technique d’alignement s’ajoute à la provenance ; le commentaire et les montants historiques restent conservés. Une correction n’est jamais, à elle seule, une confirmation.

| Projet | Lignes alignées | Impact net EUR | Somme absolue EUR |
| --- | --- | --- | --- |
| 21SAN0C248 | 1 | -0.01 | 0.01 |
| 21SSE0C351 | 1 | -0.02 | 0.02 |
| 22GEF0C132 | 3 | -0.03 | 0.03 |
| 22GOV0C192 | 5 | 0.03 | 0.05 |
| 22PSE0C280 | 3 | 0.01 | 0.03 |
| 22SAN0C209 | 3 | 0.06 | 0.06 |
| 23DDU0C023 | 1 | 0.01 | 0.01 |
| 23EDI0C317 | 1 | -0.01 | 0.01 |
| 23EDI0C378 | 3 | 0.03 | 0.03 |
| 23GOV0C265 | 10 | 0.04 | 0.18 |
| 23SAN0C183 | 2 | 0.02 | 0.02 |
| 24GEO0C389 | 1 | -0.01 | 0.01 |
| 24GOV0C328 | 2 | 0.04 | 0.04 |
| 24PSE0C186 | 5 | 0.03 | 0.05 |
| 25GEO0C109 | 2 | 0.02 | 0.02 |
| 25GEO0C151 | 5 | -0.01 | 0.05 |
| TOTAL | 48 | 0.20 | 0.62 |

Cet impact compare la référence retenue avant/après. **L’effet additionnel sur E et sur les montants validés/JDD par rapport à la reprise des anciennes décisions est nul**, puisque ces décisions portaient déjà les montants Sage exacts. Ne pas ajouter 0,20 EUR une seconde fois au total des confirmations reprises.

Trois écarts hors tolérance sont isolés pour décision humaine, même si leurs validations historiques étaient documentées :

| Id Atlas | Projet | Sage | Atlas retenu | Ancien validé = part Sage | Écart |
| --- | --- | --- | --- | --- | --- |
| 1681270 | 17GEF0C086 | CIF0126040937 | 731.50 | 1322.08 | 590.58 |
| 1572183 | 23GOV0C186 | CIF0126020328 | 6774.65 | 7217.55 | 442.90 |
| 1572185 | 23GOV0C186 | CIF0126020328 | 2903.42 | 2460.52 | -442.90 |

Les deux lignes 23GOV0C186 se compensent à 442,90 EUR ; cette compensation ne constitue pas une autorisation d’aligner automatiquement chaque ligne. Les décisions historiques sont conservées sans qualification d’erreur.

La [liste des 48 alignements](audit-reprise-2-alignements-48.csv) donne aussi séparément charges projet Atlas, charges Sage Atlas, ancien validé, part Sage et tolérance. Toutes les lignes figurent également en annexe ci-dessous.

## Corrections, liens et auteurs

**8 corrections AMOUNT actives** retrouvent des sources Atlas strictement identiques, sans décision cible à écraser. Leurs contenus sont récupérables séparément des confirmations ; la correction liée à 1665867 exige le traitement CLO décrit plus haut. Les montants sont 13,92 ; 17,53 ; 4 213,38 ; 522,00 ; 0,00 ; −4 800,75 ; 4 406,87 ; 2 303,00 EUR. Aucune ancienne correction active du circuit `ReconciliationTransaction` n’a été trouvée. La capacité et les effets comptables des corrections indépendantes restent à recetter, notamment les sources incomplètes et le traitement explicite à zéro.

**18 liens actifs / 19 parts actives** : **15 compatibles sur sources, preuves, éligibilité et parts**, 2 à réexaminer pour Nature de dépenses, 1 pour CLO et part nulle. Les 15 représentent 15 parts ; 3 de ces liens appartiennent aux 378 validations candidates et 12 sont hors des 517. Les deux liens avec changement d’attribut sont inclus dans les 108 validations en réexamen. Les cinq parts inactives sont conservées historiquement, sans être réactivées.

| Id Atlas | Projet | Références Sage | Montant EUR | Résultat |
| --- | --- | --- | --- | --- |
| 1593528 | 21SSE0C157 | CIF0126020509 | 914.69 | Compatible |
| 1768758 | 21SSE0C157 | CIF0126071753 | 1524.49 | Compatible |
| 1700658 | 15SSE0C157 | ODG0126050035 | 2995.22 | Compatible |
| 1915085 | 24SSE0C449 | RWF0126100135 | 850.19 | Compatible |
| 1750723 | 20GDH0C171 | CIF0126061511 | 10320.00 | Compatible |
| 1596157 | 23GOV0C265 | ODG0126101114 | 956.00 | Réexamen : attribut Sage |
| 1585853 | 20GDH0C171 | CIF0126020372 | 7113.12 | Compatible |
| 1586139 | 20GDH0C171 | CIF0126020405 | 6200.00 | Compatible |
| 1594774 | 20GDH0C171 | CIF0126020484 | 6200.00 | Compatible |
| 1678793 | 20GDH0C171 | CIF0126040963 | 44200.00 | Compatible |
| 1678809 | 20GDH0C171 | CIF0126040962 | 11100.00 | Compatible |
| 1678821 | 20GDH0C171 | CIF0126040961 | 15400.00 | Compatible |
| 1817961 | 23GOV0C179 | LBF0126080072 | 836.52 | Compatible |
| 1665867 | 19DDU0C041 | GNF0126041594, CLO012606001216 | 4213.38 | Réexamen : CLO exclu et part nulle |
| 1682405 | 20GDH0C171 | CIF0126041027 | 15400.00 | Compatible |
| 1678836 | 20GDH0C171 | CIF0126040960 | 15400.00 | Compatible |
| 1750777 | 20GDH0C171 | CIF0126061510 | 14320.00 | Compatible |
| 1893925 | 25GEO0C109 | LBF0126100074 | 4406.87 | Réexamen : attribut Sage |

Les 16 auteurs des 517 validations sont actifs et disposent du périmètre requis dans la source. Cela ne vaut pas habilitation en cible : restaurer une correspondance explicite avec les comptes et projets cibles, sans s’appuyer sur les PK, sans recopier aveuglément privilèges ou mots de passe. Conserver dates et auteurs historiques ; l’événement technique de reprise porte sa date réelle et une provenance distincte. Préserver aussi les 2 rejets et 5 brouillons modifiés, ainsi que l’historique des validations obsolètes. Une validation automatique cible existe sur une autre ligne des 540 travaux : elle est protégée et n’est pas comptée parmi les 517.

## Effets simulés et limites démontrées

Le calcul utilise réellement la fonction pure existante **`reconciliation_contract.sage_inventory.consolidate`**, sur les extractions bornées, sans connexion ni écriture pendant les calculs. Pour les **134 contrôles** des 378 candidats, les totaux C/E/S avant simulation concordent avec les contrôles stockés. Après ajout des seules confirmations candidates : **122 contrôles équilibrés, 12 encore en écart, aucun indéterminé ou exclu**. Toutes les 378 affectations sont retenues, sans dépassement de capacité. Les écarts résiduels ne sont pas masqués : par exemple, les confirmations sélectionnées sur une pièce du projet 23DDU0C023 totalisent 392,06 EUR face à 409,60 EUR Sage ; le solde de 17,54 EUR reste disponible/non expliqué.

| Effet | Résultat et niveau de preuve |
| --- | --- |
| Suivi des rapprochements | 378 validations candidates, 111 réexamens, 28 anciennes décisions archivées ; compteurs et filtres Django à recetter. |
| Capacités Sage | 378 affectations sans collision ni dépassement dans la simulation ; les pièces non entièrement expliquées gardent leur solde. |
| Contrôle des montants | Sur les 134 clés simulées : **ΔC = 0, ΔE = +311 197,19 EUR, ΔS = 0** ; contrôle signé C + E − S conservé. |
| Cadrage par projet | Les confirmations améliorent le cadrage sans garantir l’équilibre de tout le projet. Le CSV dédié détaille les seules clés simulées, pas le total exhaustif des projets. |
| 28 nouvelles sources Comptabilisé | 23 063,59 EUR déjà dans C ; aucune reprise de leur ancien E. |
| Alignements | Référence retenue : +0,20 EUR net ; aucun changement supplémentaire du montant déjà validé ni de ses parts. |
| JDD corrigé | Égalité montant validé/parts Sage et sources `jdd_source` présentes vérifiées ; disponibilité effective de l’export après signatures, snapshots et recalculs non encore démontrée. |

La [projection par projet](audit-reprise-2-projections-projets.csv) concerne les 378 candidats uniquement. Les effets des 12 liens compatibles supplémentaires et des corrections indépendantes ne sont pas additionnés à ce scénario financier : leur reconstruction, notamment pour les Comptabilisé incomplets et les groupes ODS/ODG, exige les services Django dédiés. Cela évite de présenter un total final incomplet comme démontré.

## Décisions restantes avant implémentation

1. Retenir ou non l’exception CLO **par certificat de non-impact**, en excluant le cas 1665867 et sans modifier les règles générales.
2. Conserver les 108 divergences Nature de dépenses en revue, ou autoriser une étude/recette d’équivalence strictement limitée à cet attribut. Le scénario prudent n’en réactive aucune.
3. Valider la correspondance des comptes/périmètres et la représentation historique des origines, puis l’alignement des 48 références dans la tolérance. Les 3 écarts importants restent manuels.
4. Prévoir la recette transactionnelle des services `correct_inventory`, `confirm_inventory_link`, `review.decide`, snapshots/historique, `recalculate`, `accounting.refresh_project` et `corrected_jdd` avant toute application. Vérifier dates/auteurs conservés, signatures reconstruites, protection AUTO, rejouabilité et rollback.

Le calcul pur démontre la cohérence financière du scénario ; il ne démontre ni les autorisations cibles, ni les signatures applicatives finales, ni l’intégration des index/historiques, ni l’export réel. Aucune validation n’a été réactivée, aucune donnée métier écrite, aucun code applicatif modifié et aucune commande de reprise implémentée.

## Traçabilité de l’investigation

Réutilisation des dumps, bases Docker et requêtes du premier audit, sans nouvelle restauration. Même code de référence : main `e98c62c5320a759057331b70dd788deff0231540`, branche courante `00f4dd6994b2e95b75c2180f1dd9316b4687c87f`. Extractions complémentaires : `.work_app/audit2_pre.sql`, `audit2_post.sql`, `audit2_extra.sql`, `audit2_clo.sql`, `audit2_clo_projects.sql`. Calculs d’investigation hors base : `.work_app/audit2/analyse.py`, `simulate.py`, `extras.py`. Extraits bornés : environ 8 Mo, 540 travaux, 575 écritures Sage et 71 sources Comptabilisé utiles ; pas de parcours complet de l’application ni de traitement de masse métier.

Le [registre des 517 validations](audit-reprise-2-validations-517.csv) permet de retrouver chaque classification avec montant, référence, auteur/date d’origine et motifs. Le [registre des 18 liens](audit-reprise-2-liens-18.csv) complète le périmètre.

## Annexe — les 48 alignements

Dans cette table, « Atlas retenu avant » applique la référence métier et la correction historique éventuelle. Le CSV associé conserve également les deux colonnes de charges Atlas séparées.

| Id Atlas | Projet | Pièce Sage | Atlas retenu avant | Ancien validé = Sage affecté | Écart EUR |
| --- | --- | --- | --- | --- | --- |
| 1848054 | 21SAN0C248 | CDF0126091387 | 1875.82 | 1875.81 | -0.01 |
| 1583001 | 21SSE0C351 | CIF0126020340 | 170348.80 | 170348.78 | -0.02 |
| 1583676 | 22GEF0C132 | RDC0126020252 | 38.39 | 38.38 | -0.01 |
| 1583723 | 22GEF0C132 | RDC0126020254 | 12.79 | 12.78 | -0.01 |
| 1915483 | 22GEF0C132 | CDF0126111651 | 35.23 | 35.22 | -0.01 |
| 1701103 | 22GOV0C192 | LBF0126050017 | 181.68 | 181.69 | 0.01 |
| 1701105 | 22GOV0C192 | LBF0126050017 | 163.33 | 163.32 | -0.01 |
| 1701107 | 22GOV0C192 | LBF0126050017 | 324.02 | 324.03 | 0.01 |
| 1762760 | 22GOV0C192 | LBF0126060202 | 1670.21 | 1670.22 | 0.01 |
| 1763118 | 22GOV0C192 | LBF0126060203 | 2100.86 | 2100.87 | 0.01 |
| 1831246 | 22PSE0C280 | CDF0126091391 | 76161.82 | 76161.81 | -0.01 |
| 1858526 | 22PSE0C280 | CDF0126091416 | 51.53 | 51.54 | 0.01 |
| 1858529 | 22PSE0C280 | CDF0126091416 | 51.53 | 51.54 | 0.01 |
| 1711381 | 22SAN0C209 | GNN0126070501 | 901.14 | 901.18 | 0.04 |
| 1711382 | 22SAN0C209 | GNN0126070501 | 344.11 | 344.12 | 0.01 |
| 1788693 | 22SAN0C209 | GNN0126070605 | 54.17 | 54.18 | 0.01 |
| 1781824 | 23DDU0C023 | CDF0126071198 | 144.66 | 144.67 | 0.01 |
| 1815479 | 23EDI0C317 | CIF0126082215 | 1561.02 | 1561.01 | -0.01 |
| 1626942 | 23EDI0C378 | CIF0126030670 | 45.73 | 45.74 | 0.01 |
| 1626943 | 23EDI0C378 | CIF0126030670 | 45.73 | 45.74 | 0.01 |
| 1626944 | 23EDI0C378 | CIF0126030670 | 45.73 | 45.74 | 0.01 |
| 1601971 | 23GOV0C265 | GNN0126020104 | 1047.41 | 1047.42 | 0.01 |
| 1601975 | 23GOV0C265 | GNN0126020104 | 1198.52 | 1198.48 | -0.04 |
| 1601977 | 23GOV0C265 | GNN0126020104 | 19.86 | 19.85 | -0.01 |
| 1788599 | 23GOV0C265 | GNN0126080654 | 347.96 | 347.95 | -0.01 |
| 1803615 | 23GOV0C265 | GNF0126072186 | 310.23 | 310.24 | 0.01 |
| 1803617 | 23GOV0C265 | GNF0126072186 | 310.23 | 310.24 | 0.01 |
| 1841767 | 23GOV0C265 | GNN0126090785 | 142.80 | 142.82 | 0.02 |
| 1883722 | 23GOV0C265 | GNN0126100934 | 20.00 | 19.99 | -0.01 |
| 1906624 | 23GOV0C265 | GNN0126100951 | 1608.79 | 1608.82 | 0.03 |
| 1915297 | 23GOV0C265 | GNN0126101000 | 1270.90 | 1270.93 | 0.03 |
| 1785939 | 23SAN0C183 | GNN0126070556 | 60.17 | 60.18 | 0.01 |
| 1823695 | 23SAN0C183 | GNN0126080728 | 61.39 | 61.40 | 0.01 |
| 1785582 | 24GEO0C389 | GNN0126070481 | 29.72 | 29.71 | -0.01 |
| 1831271 | 24GOV0C328 | GNF0126082277 | 655.62 | 655.64 | 0.02 |
| 1831272 | 24GOV0C328 | GNF0126082277 | 655.62 | 655.64 | 0.02 |
| 1683878 | 24PSE0C186 | RWF0126040094 | 9.50 | 9.49 | -0.01 |
| 1683965 | 24PSE0C186 | RWF0126040094 | 14.86 | 14.87 | 0.01 |
| 1683969 | 24PSE0C186 | RWF0126040094 | 2300.29 | 2300.30 | 0.01 |
| 1683971 | 24PSE0C186 | RWF0126040094 | 14.86 | 14.87 | 0.01 |
| 1857066 | 24PSE0C186 | RWF0126090039 | 49.15 | 49.16 | 0.01 |
| 1893106 | 25GEO0C109 | LBF0126100068 | 2.70 | 2.71 | 0.01 |
| 1893109 | 25GEO0C109 | LBF0126100070 | 3.75 | 3.76 | 0.01 |
| 1687226 | 25GEO0C151 | RWF0126040106 | 15.25 | 15.24 | -0.01 |
| 1687227 | 25GEO0C151 | RWF0126040106 | 2579.12 | 2579.11 | -0.01 |
| 1687230 | 25GEO0C151 | RWF0126040106 | 2491.98 | 2491.99 | 0.01 |
| 1687238 | 25GEO0C151 | RWF0126040106 | 10.47 | 10.48 | 0.01 |
| 1687241 | 25GEO0C151 | RWF0126040106 | 22.15 | 22.14 | -0.01 |
