# Audit et simulation de la sélection annuelle Atlas — 2026

Audit réalisé le 21 décembre 2026, sur les extractions racine du 6 décembre 2026. **Aucune modification applicative, import, rapprochement complet, écriture en base métier ou sortie JSONL n’a été réalisé.** La simulation ne constitue pas un jeu prêt à importer.

## 1. Synthèse exécutive

La sélection temporelle passe de **405 338 à 407 159 lignes** : **+1 821 lignes (0,45 %)**, toutes comptabilisées. Elles représentent **15 076 603,88 € de charges SAGE** et 15 157 751,03 € de charges projet. Aucune ligne actuellement retenue n’est exclue et aucune année n’est indéterminée dans cette extraction.

Les 1 821 ajouts viennent exclusivement de la **date comptable 2026** : 1 813 portent une année JDD 2025 et 8 une année JDD 2024. Le cas `18DDU0C052` est confirmé. Les replis pièce et BAP n’ajoutent aucune ligne supplémentaire sur ces fichiers ; aucun exemple de non-comptabilisé récupéré par BAP malgré une autre année JDD n’a été trouvé.

La feuille 2 contient **777 comptabilisés sans date ni pièce**, tous avec une référence BAP exploitable. Parmi eux, **74** relèvent de la sélection 2026 et restent incomplets : le rattachement par BAP ne crée ni date ni numéro de pièce.

**Point préalable à une implémentation :** le champ JDD « Année » sert actuellement aussi d’exercice dans les identités métier et le contrat JSONL. L’importeur refuse une ligne dont cet exercice diffère de la campagne. Les 1 821 ajouts ne seraient donc pas importables en 2026 en changeant seulement le filtre du loader ; distinguer année source et exercice de rattachement nécessite une conception/validation ultérieure, sans écrasement des données sources.

## 2. Sources, méthode et sélection actuelle

| Source | Taille | Empreinte SHA-256 |
| --- | --- | --- |
| data/inputs/JDD.xlsx | 439 706 358 octets | `773da11c191c1089db6c5e12d581208c43e713457127df9d62d88aa2f4c13479` |
| data/inputs/ZLISTPJT.csv | 149 622 202 octets | `4371a01160c8762f1935011da459c39f1bd5b42acf026752715a80b5bbe282df` |

Les deux fichiers sont ceux de la commande de référence du README ; les autres extractions archivées de novembre/août ne sont pas mélangées. Le constat porte sur cette photographie, pas sur des données de production au 21 décembre. SAGE est lu seulement pour étudier les identifiants, sans recherche de correspondances.

| Étape | Fichier / fonction | Comportement constaté |
| --- | --- | --- |
| CLI | `reconciliation/main.py`, `build_parser` et `_run` | `--year 2026` transmis aux deux loaders avant transformations et matching. |
| Lecture Atlas | `reconciliation/loaders/atlas.py:31`, `load_atlas` | Toutes les feuilles ayant Id et Code projet sont lues ; lignes entièrement vides supprimées. Sheet3 est vide et ignorée. |
| Année | `reconciliation/loaders/atlas.py:81` | Conversion numérique du champ Année, suppression des espaces, puis égalité stricte à l’année de campagne. Même règle pour tous les statuts ; année absente/invalide exclue. |
| Typage / doublons | `reconciliation/loaders/common.py`, `type_columns` ; `load_atlas` | Typage des dates/montants, contrôle des Id vides, puis premier exemplaire de chaque Id conservé dans l’ordre feuille/ligne, après filtrage annuel. |
| Normalisation | `reconciliation/transformations/atlas.py`, `transform_atlas` | Ajout de colonnes canoniques, normalisation des projets ; pas de nouveau filtre de lignes. |
| Moteur | `reconciliation/matching/engine.py`, `_match_reconciliations` | Seules les Envoyé SAGE entrent dans la recherche de propositions. Comptabilisés et autres statuts restent dans l’inventaire Atlas complet. |
| Contrôles / restitution | `reconciliation/multiples.py`, `inventory_rows`, `build_controls` ; `reconciliation/exporters/review.py`, `export_review_bundle` | Les comptabilisés alimentent les contrôles, toutes les lignes du loader peuvent être émises dans l’inventaire. Les lignes éliminées par l’année ne sont plus disponibles. |
| Périmètres annexes | `reconciliation/matrix.py`, `report_matrix` ; `reconciliation/departments.py`, `project_context` | Matrice : signalement/photographie ; projets, départements et pôles : enrichissement et validations. Aucun filtre annuel Atlas supplémentaire trouvé ici. |
| SAGE / exclusions | `reconciliation/loaders/sage.py`, `load_sage` ; `reconciliation/matching/scope.py`, `restrict_sage` | Filtre SAGE sur la date comptable, dédoublonnage SAGE et préfiltre de blocs inchangés. Les politiques d’exclusion de pièces sont conservées ; elles ne justifient pas de supprimer une ligne Atlas au stade de cet audit. |

Les lignes écartées sur « Année » le sont **avant le moteur et avant le JSONL**. Une date ou une pièce concordante ne peut donc pas les récupérer dans le parcours actuel. La capture JDD privée antérieure au filtrage reste en mémoire du loader et ne publie pas les lignes exclues.

La sélection actuelle est réexécutée sous forme de masque vectorisé équivalent, puis de `MIN(position_source)` par Id dans le seul cache d’audit. La règle existante de dédoublonnage est appliquée séparément après chaque masque annuel, sans nouvelle règle. Le contrôle synthétique compare son résultat au véritable `load_atlas` sur six lignes seulement. Sur les données réelles, les effectifs avant et après ce dédoublonnage sont identiques et aucun premier exemplaire n’est remplacé entre méthodes.

## 3. Constats sur les deux feuilles brutes

| Feuille | Lignes | Comptabilisés | Sans date | Sans pièce | Sans date ET pièce | Parmi ces dernières, BAP exploitable |
| --- | --- | --- | --- | --- | --- | --- |
| Sheet1 | 1 000 001 | 997 759 | 0 | 0 | 0 | 0 |
| Sheet2 | 639 421 | 617 834 | 777 | 777 | 777 | 777 |

Total : **1 639 422 lignes physiques**, sans ligne entièrement vide dans les deux feuilles de données. Le troisième onglet est vide, pas une troisième population métier. Le JDD comporte uniquement les statuts Comptabilisé (1 615 593) et Envoyé SAGE (23 829) dans ces feuilles.

Ces 777 absences sont observées dans les cellules sources avant coercition, pas créées par le pipeline. Aucune date non vide invalide n’a été détectée. Un contrôle indépendant avec openpyxl confirme 2 000 cellules utiles, réparties sur les 100 premières lignes de chacune des deux feuilles.

Les **74** lignes incomplètes conservées en 2026 sont toutes dans Sheet2 ; leur montant SAGE est absent. Leurs charges projet totalisent **277 073,52 €**, utilisables comme référence de revue existante, mais pas comme montant SAGE inventé. Les 703 autres lignes sans date/pièce relèvent d’autres années. La structure de la feuille 2 explique donc ces absences dans cette extraction, sans prouver une cause technique au niveau d’Atlas amont.

## 4. Formats et règles d’interprétation

Les identifiants sont seulement normalisés en casse et espaces de bord pour l’étude ; leur valeur brute est conservée. Les regex sont ancrées sur toute la valeur. Un mois doit être compris entre 01 et 12. Les deux chiffres d’année sont interprétés dans le siècle **2000**, explicitement paramétrable : ce n’est ni une date fabriquée ni un moyen de rechercher à tout prix 2026. Le siècle n’est pas garanti par deux chiffres seuls, particulièrement à une frontière de siècle.

| Structure pièce | Exemple réel | Lecture | Occurrences Atlas |
| --- | --- | --- | --- |
| 3 lettres + société 2 chiffres + YY + MM + séquence 4 chiffres | FAF0126041292 | FAF / 01 / 26 / 04 / 1292 | 898 752 |
| 3 lettres + société 2 chiffres + YY + MM + séquence 6 chiffres | ODA012601000691 | ODA / 01 / 26 / 01 / 000691 | 698 748 |
| 3 lettres + société 3 chiffres + YY + MM + séquence 6 chiffres | UNI0012607002185 | UNI / 001 / 26 / 07 / 002185 | 19 557 |

Atlas : **1 617 057 / 1 617 058 pièces non vides interprétées (99,9999 %)** ; 22 364 absentes et une valeur non reconnue : `A`. Aucun découpage universel par positions fixes n’est appliqué aux trois longueurs.

SAGE brut : les trois formats couvrent **553 756 / 553 756 lignes (100 %)**. L’année encodée concorde avec la date sur 553 692 lignes, soit **99,99 %** ; **64 divergences d’année** et 516 divergences de mois subsistent. Ce sont des occurrences de lignes, pas des pièces distinctes. Reconnaître la syntaxe ne prouve donc pas l’exercice comptable réel : la date reste prioritaire pour les comptabilisés.

| Forme dans la colonne N° BAP (SAGE) | Exemple / règle | Occurrences |
| --- | --- | --- |
| BAPPJT | BAPPJT260602119 : préfixe puis YY, MM, séquence de 5 chiffres | 294 147 |
| BAPETR | BAPETR260400447 : préfixe puis YY, MM, séquence de 5 chiffres | 16 506 |
| AVOPJT | AVOPJT261100202 : préfixe puis YY, MM, séquence de 5 chiffres | 944 |
| AVOETR | AVOETR261100052 : préfixe puis YY, MM, séquence de 5 chiffres | 21 |
| BAPAVA | BAPAVA240400149 : préfixe puis YY, MM, séquence de 5 chiffres | 2 |

**311 621 / 311 626 références BAP non vides** sont interprétées (99,9984 %). Le format AVA ne repose que sur deux occurrences et doit être confirmé métier ; les formes AVO sont distinguées du préfixe BAP, bien qu’elles figurent dans la même colonne. Aucune de ces variantes rares n’explique les 1 821 ajouts, qui viennent de la date.

Cinq valeurs restent non exploitées : deux codes projet `25SSE0C075` et trois références BAPPJT concaténées à des commentaires. Elles sont isolées comme formats non reconnus ; l’audit n’en extrait pas arbitrairement un sous-texte. Le repli JDD peut néanmoins déterminer l’année, donc ces formats non reconnus ne sont pas synonymes d’année indéterminée. Les années JDD observées vont de 2020 à 2026 ; les dates comptables vont de 2020 à 2027.

## 5. Cascade simulée et conventions de montant

Comptabilisé : **date comptable → pièce SAGE → référence BAP → année JDD**. Autres statuts : **référence BAP → année JDD**. Le premier critère valide tranche, y compris s’il désigne une autre année ; les critères suivants ne sont alors pas essayés. Une année absente/invalide à tous les étages donnerait une catégorie distincte, qui est vide ici.

Les montants des colonnes « Total charges projet (€) » et « Total charges SAGE (€) » sont déjà en euros, même lorsque la devise de dépense est BWP/GNF/etc. Aucune nouvelle conversion de devise n’est effectuée. Les montants sont ramenés aux centimes comme l’inventaire existant, avec Decimal/arrondi au pair, puis sommés en entiers ; signes conservés et absence distincte de zéro.

Le **montant principal** est celui des contrôles pour les comptabilisés (charges SAGE), et celui du matching pour les autres (charges projet). Les 74 montants SAGE absents restent absents : les sommes portent sur les montants disponibles. Les CSV fournissent aussi les deux montants sources séparément et la référence de revue avec repli projet, pour rendre le choix vérifiable.

## 6. Comparaison globale et différentielle

| Indicateur | Actuelle | Simulée | Écart nouveau − actuel | Écart % |
| --- | --- | --- | --- | --- |
| Nombre total de lignes | 405 338 | 407 159 | +1 821 | 0,45 % |
| Lignes comptabilisées | 389 008 | 390 829 | +1 821 | 0,47 % |
| Lignes envoyées SAGE | 16 330 | 16 330 | 0 | 0,00 % |
| Autres lignes non comptabilisées | 0 | 0 | 0 | 0,00 % |
| Montant total disponible | 420 070 890,41 € | 435 147 494,29 € | +15 076 603,88 € | 3,59 % |
| Montant des comptabilisés — charges SAGE disponibles | 362 942 921,21 € | 378 019 525,09 € | +15 076 603,88 € | 4,15 % |
| Montant des non-comptabilisés — charges projet | 57 127 969,20 € | 57 127 969,20 € | 0,00 € | 0,00 % |
| Complément : charges projet, tous statuts | 420 012 924,56 € | 435 170 675,59 € | +15 157 751,03 € | 3,61 % |

| Population | Lignes | Montant principal disponible | Charges projet | Montants principaux absents |
| --- | --- | --- | --- | --- |
| Retenues par les deux | 405 338 | 420 070 890,41 € | 420 012 924,56 € | 74 |
| Nouvellement intégrées | 1 821 | 15 076 603,88 € | 15 157 751,03 € | 0 |
| Nouvellement exclues | 0 | 0,00 € | 0,00 € | 0 |
| Exclues par les deux | 1 232 263 | 2 137 432 247,60 € | 2 137 949 436,10 € | 719 |

Les montants des lignes exclues par les deux méthodes couvrent plusieurs exercices historiques, pas seulement 2026. Les quatre populations partitionnent les lignes sources. Aucune suppression technique supplémentaire ni changement de représentant d’un Id n’est constaté dans le périmètre comparé.

| Critère qui retient 2026 | Lignes simulées retenues | Dont ajouts | Montant principal disponible |
| --- | --- | --- | --- |
| Date comptable | 390 755 | 1 821 | 378 019 525,09 € |
| Pièce SAGE | 0 | 0 | 0,00 € |
| BAP / référence de la colonne BAP | 16 402 | 0 | 57 122 453,88 € |
| Année JDD | 2 | 0 | 5 515,32 € |
| Indéterminée | 0 | 0 | 0,00 € |

Le BAP rattache 16 402 lignes déjà retenues auparavant : **16 328 Envoyé SAGE et 74 comptabilisés incomplets**. Deux autres Envoyé SAGE utilisent le dernier repli Année JDD. La pièce n’est jamais le premier critère exploitable des comptabilisés dans cette extraction : les 777 lignes sans date sont aussi sans pièce.

### Ventilation des ajouts

| Axe | Valeur | Lignes | Charges SAGE | Charges projet |
| --- | --- | --- | --- | --- |
| criterion | date_comptable | 1 821 | 15 076 603,88 € | 15 157 751,03 € |
| status | Comptabilisé | 1 821 | 15 076 603,88 € | 15 157 751,03 € |
| sheet | Sheet1 | 1 821 | 15 076 603,88 € | 15 157 751,03 € |
| jdd_year | 2025 | 1 813 | 14 305 911,34 € | 14 387 058,49 € |
| jdd_year | 2024 | 8 | 770 692,54 € | 770 692,54 € |
| retained_year | 2026 | 1 821 | 15 076 603,88 € | 15 157 751,03 € |

Les ajouts concernent **321 projets**. Les 15 premiers en volume sont présentés ci-dessous ; la ventilation complète par chaque axe, dont tous les projets, est livrée dans le CSV de ventilation. Les axes sont des ventilations séparées et ne doivent pas être additionnés entre eux.

| Projet | Lignes ajoutées | Charges SAGE | Charges projet |
| --- | --- | --- | --- |
| 17SSE0C203 | 68 | 1 170 529,08 € | 1 163 931,55 € |
| 22SSE0C366 | 53 | 17 690,20 € | 17 690,00 € |
| 22SSE0C327 | 53 | 139 659,55 € | 139 657,67 € |
| 19DDU0C126 | 44 | 220 417,15 € | 220 417,15 € |
| 24SSE0C006 | 40 | 10 833,82 € | 10 834,14 € |
| 23SSE0C230 | 39 | 105 266,86 € | 103 069,45 € |
| 23SAN0C321 | 38 | 250 717,25 € | 250 717,25 € |
| 23SSE0C300 | 30 | 24 278,42 € | 24 278,42 € |
| 23SSE0C288 | 29 | 183 512,47 € | 183 512,47 € |
| 23PSE0C222 | 24 | 54 470,29 € | 54 470,29 € |
| 23GOV0C060 | 24 | 24 968,39 € | 24 968,39 € |
| 25BIL0C001 | 23 | 10 134,49 € | 10 134,49 € |
| 25SSE0C075 | 22 | 280 954,03 € | 279 995,80 € |
| 22PSE0C169 | 22 | 1 446 274,32 € | 1 446 274,32 € |
| 20DDU0C015 | 22 | 96 137,19 € | 96 137,19 € |

Il n’y a aucune ligne nouvellement exclue : les ventilations correspondantes sont vides, pas omises à la suite d’un échec de calcul.

## 7. Divergences entre critères

| Critères en désaccord | Lignes brutes | Montant principal brut disponible | Lignes dans l’union des sélections 2026 | Montant principal de cette union |
| --- | --- | --- | --- | --- |
| Année JDD ≠ Date comptable | 8 013 | 78 510 263,65 € | 1 821 | 15 076 603,88 € |
| Année JDD ≠ Pièce | 8 249 | 83 246 229,78 € | 1 872 | 15 381 279,38 € |
| Année JDD ≠ BAP | 3 | 14 208,72 € | 0 | 0,00 € |
| Date comptable ≠ Pièce | 276 | 4 879 247,33 € | 53 | 304 476,98 € |
| Date comptable ≠ BAP | 8 000 | 78 447 226,56 € | 1 821 | 15 076 603,88 € |
| Pièce ≠ BAP | 8 047 | 79 466 067,02 € | 1 820 | 15 076 703,14 € |

Ces comptages comparent seulement les paires renseignées/interprétables ; une même ligne peut apparaître dans plusieurs paires. Les comparaisons exploratoires portent sur tous les statuts, sans attribuer pour autant une priorité comptable aux dates des non-comptabilisés. Une divergence BAP/date peut refléter un décalage entre émission et comptabilisation, pas nécessairement une erreur.

| Paire | Feuille / ligne | Id Atlas / projet | Année JDD | Date comptable | Pièce (année) | BAP (année) | Montant principal |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Année JDD / Date comptable | Sheet1 / 67086 | 1410161 / 19GDH0C045 | 2025 | 2026-10-23 | FAF0126101124 (2026) | BAPPJT251206757 (2025) | 16 934,69 € |
| Année JDD / Date comptable | Sheet1 / 70677 | 1377679 / 19GDH0C045 | 2025 | 2026-10-14 | FAF0126100556 (2026) | BAPPJT251206767 (2025) | 39 733,51 € |
| Année JDD / Pièce | Sheet1 / 67086 | 1410161 / 19GDH0C045 | 2025 | 2026-10-23 | FAF0126101124 (2026) | BAPPJT251206757 (2025) | 16 934,69 € |
| Année JDD / Pièce | Sheet1 / 70677 | 1377679 / 19GDH0C045 | 2025 | 2026-10-14 | FAF0126100556 (2026) | BAPPJT251206767 (2025) | 39 733,51 € |
| Année JDD / BAP | Sheet2 / 525791 | 158048 / 20PSE0C040 | 2022 | 2021-06-28 | FAF0121061290 (2021) | BAPPJT210601911 (2021) | 1 291,74 € |
| Année JDD / BAP | Sheet2 / 525792 | 158047 / 20PSE0C040 | 2022 | 2021-06-28 | FAF0121061290 (2021) | BAPPJT210601911 (2021) | 2 013,78 € |
| Date comptable / Pièce | Sheet1 / 331043 | 1628487 / 19SSE0C036 | 2026 | 2026-01-02 | ETR0125034250 (2025) | — (—) | 27 468,00 € |
| Date comptable / Pièce | Sheet1 / 337926 | 1621801 / 21SSE0C138 | 2026 | 2026-01-02 | ETR0125103847 (2025) | — (—) | 17,09 € |
| Date comptable / BAP | Sheet1 / 67086 | 1410161 / 19GDH0C045 | 2025 | 2026-10-23 | FAF0126101124 (2026) | BAPPJT251206757 (2025) | 16 934,69 € |
| Date comptable / BAP | Sheet1 / 70677 | 1377679 / 19GDH0C045 | 2025 | 2026-10-14 | FAF0126100556 (2026) | BAPPJT251206767 (2025) | 39 733,51 € |
| Pièce / BAP | Sheet1 / 67086 | 1410161 / 19GDH0C045 | 2025 | 2026-10-23 | FAF0126101124 (2026) | BAPPJT251206757 (2025) | 16 934,69 € |
| Pièce / BAP | Sheet1 / 70677 | 1377679 / 19GDH0C045 | 2025 | 2026-10-14 | FAF0126100556 (2026) | BAPPJT251206767 (2025) | 39 733,51 € |

Exemple décisif de priorité : Id `1628487`, date `2026-01-02`, pièce `ETR0125034250` encodant 2025. La ligne reste rattachée à 2026 par la date ; le désaccord de pièce ne remplace pas le premier critère exploitable.

## 8. Vérifications ciblées

| Champ | Valeur |
| --- | --- |
| Projet / Id Atlas | 18DDU0C052 / 1524602 |
| Feuille / ligne Excel | Sheet1 / 270626 |
| Statut | Comptabilisé |
| Année JDD | 2025 |
| Date comptable | 2026-04-27 |
| Pièce / année déduite | FAF0126041292 / 2026 |
| BAP / année déduite | BAPPJT251206726 / 2025 |
| Charges SAGE / projet | 188 438,29 € / 188 438,29 € |
| Sélection actuelle | Exclue |
| Sélection simulée | Retenue en 2026 par la date comptable |

Le cas demandé est donc effectivement récupéré. En revanche, **aucune ligne non comptabilisée nouvellement intégrée grâce au BAP avec une année JDD différente de 2026 n’est présente** dans ces extractions. Aucun exemple n’est inventé pour satisfaire cette hypothèse.

## 9. Risques, compatibilité et recommandation métier

- **Valider l’intérêt du critère date** sur les 1 821 lignes et leurs 15,08 M€ de charges SAGE. Le résultat est indépendant d’une récupération par un format rare de pièce/BAP : tous les ajouts disposent d’une vraie date comptable.
- **Faire confirmer les conventions documentaires**, notamment les formes AVO/AVA et le siècle. Une syntaxe reconnue n’est pas une preuve équivalente à une date comptable ; conserver les désaccords visibles et le repli conservateur pour les commentaires concaténés.
- **Ne pas remplacer seulement le filtre** : `reconciliation/multiples.py` mappe Année vers `fiscal_year` ; `reconciliation_contract.__init__.py:93` l’utilise dans les clés de contrôle ; `campaigns.py:710` rejette une année inventaire différente de la campagne. Le complément JDD contrôle aussi l’identité et la cohérence de l’Année source dans `reconciliation_contract/jdd_source.py:240`. Distinguer année JDD conservée et exercice de rattachement impose d’étudier ces contrats, clés, exports, reprises intercampagnes et historiques avant toute implémentation.
- **Ne pas écraser l’Année JDD, fabriquer une date à partir du BAP, réaffecter rétroactivement des historiques ou modifier les règles de rapprochement/dédoublonnage.** Cet audit ne prend aucune de ces décisions et ne modifie aucun contrôle.
- **Conserver les incomplets comme tels** : le BAP sélectionne leur exercice, pas une date ou une pièce absente. Les 74 cas 2026 nécessitent toujours le parcours de revue dédié.
- **Vérifier sur une extraction plus récente avant mise en production** : les fichiers analysés datent du 6 décembre ; absence de nouveaux non-comptabilisés ou d’exclusions ici ne garantit pas cette absence sur toute future extraction.

Conclusion métier proposée : **oui, la sélection actuelle exclut des lignes réellement datées de 2026 ; la priorité de la date est suffisamment étayée pour une validation métier et une conception ultérieure.** Les replis documentaires sont couverts syntaxiquement, mais leur effet incrémental n’est pas démontré sur ce jeu. Ce résultat n’autorise pas une mise en production immédiate d’un changement de filtre.

## 10. Livrables, reproductibilité et vérifications limitées

| Livrable | Lignes de données | Rôle |
| --- | --- | --- |
| [atlas_lignes_nouvellement_integrees_2026.csv](../data/analysis/selection-annuelle-atlas-2026/atlas_lignes_nouvellement_integrees_2026.csv) | 1 821 | Contrôle métier |
| [atlas_lignes_nouvellement_exclues_2026.csv](../data/analysis/selection-annuelle-atlas-2026/atlas_lignes_nouvellement_exclues_2026.csv) | 0 | Contrôle métier |
| [atlas_lignes_annee_indeterminee_2026.csv](../data/analysis/selection-annuelle-atlas-2026/atlas_lignes_annee_indeterminee_2026.csv) | 0 | Contrôle métier |
| [atlas_selection_trace_2026.csv.gz](../data/analysis/selection-annuelle-atlas-2026/atlas_selection_trace_2026.csv.gz) | 1 639 422 | Traçabilité complète compressée |

[Ventilation complète par axe](../data/analysis/selection-annuelle-atlas-2026/atlas_variations_ventilation_2026.csv) ; [statistiques et provenance](../data/analysis/selection-annuelle-atlas-2026/atlas_selection_statistiques_2026.json). Les deux CSV sans ligne de données contiennent leur en-tête unique : c’est un résultat attendu. Le CSV d’année indéterminée porte sur l’ensemble brut, pas seulement les lignes proches de 2026.

CSV UTF-8 avec BOM et séparateur `;`. La trace contient pour chaque ligne la feuille, la ligne Excel, l’Id, le projet, le statut, les montants, les champs bruts, les années interprétées, le critère retenu et les sélections avant/après dédoublonnage. Le serial Excel brut et sa date calendaire décodée sont distingués ; aucune valeur n’est réécrite dans le fichier source.

Script autonome : [tools/audit_selection_annuelle_atlas.py](../tools/audit_selection_annuelle_atlas.py). Exemple depuis la racine du dépôt avec une nouvelle racine de cache :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe tools/audit_selection_annuelle_atlas.py profile-sage --work .work_app/atlas-audit-reproduction
app-suivi-reconciliation/.venv/Scripts/python.exe tools/audit_selection_annuelle_atlas.py extract --work .work_app/atlas-audit-reproduction
app-suivi-reconciliation/.venv/Scripts/python.exe tools/audit_selection_annuelle_atlas.py analyse --work .work_app/atlas-audit-reproduction --year 2026 --century 2000 --output data/analysis/atlas-audit-reproduction
```

Les chemins `--atlas`/`--sage`, l’exercice et le siècle sont explicites/paramétrables. Le cache SQLite est créé uniquement pour l’audit ; aucune base existante n’est connectée. `finalize` permet de finaliser un cache complet après une feuille technique vide, avec contrôle du dernier numéro de ligne déclaré des deux feuilles ; `--reuse-analysis` reprend les restitutions sans relire le JDD. Ces mécanismes ont évité une seconde lecture complète après mise au point de la gestion de Sheet3.

**Approche mémoire/performance :** décompression ZIP et XML en flux pour ne lire qu’une fois les deux grandes feuilles ; résolution des dix champs utiles, lots pandas de 25 000 lignes pour les dates/regex/cascades, sommes en centimes et dédoublonnage dans le seul cache SQLite. L’itération Python est limitée à la lecture séquentielle du format XLSX et à l’écriture technique ; les règles temporelles ne sont pas évaluées dans une boucle Python ligne à ligne. Aucun nouveau paquet installé, pas de lectures répétées avec `skiprows`, pas de matching complet. Pic observé du lecteur : **414 826 496 octets (~396 Mio)**, sans charger 1,6 million de lignes dans un DataFrame.

| Étape mesurée | Durée |
| --- | --- |
| Lecture complète / cache des deux feuilles | 368.859 s |
| Finalisation du profil du cache complet | 20.953 s |
| Profil des 553 756 lignes SAGE | 6.172 s |
| Calcul vectorisé des années/critères sur les 1 639 422 lignes | environ 41 s |
| Publication finale : index, statistiques, trois CSV et trace complète | 79.359 s |
| Contrôle indépendant de 2 000 cellules avec openpyxl | 29.906 s |
| Relecture et réconciliation des CSV finaux | 4.594 s |

Durées des étapes ayant produit/validé les résultats ; hors rédaction et essais de mise au point. Le lot complet n’a pas été relu pour produire chaque ventilation. Vérifications indispensables uniquement : cas synthétiques de cascade (critère valide hors campagne, mois invalide, année indéterminée, formats courts/longs/AVO, centimes, feuille vide, dédoublonnage), équivalence au vrai loader sur six lignes, contrôle indépendant de 2 000 cellules réelles, partition des quatre populations et rapprochement des nombres/montants sur la relecture des CSV. **Aucune suite de tests applicatifs lancée.**

L’intervention s’arrête à ces résultats pour validation métier. Le seul fichier de code ajouté est le script d’audit ; les scripts applicatifs et les fichiers sources restent inchangés.
