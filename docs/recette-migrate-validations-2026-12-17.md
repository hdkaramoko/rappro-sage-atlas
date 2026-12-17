# Recette — migrate_validations

17 décembre 2026. **486 validations sur 517 reprises sur une copie PostgreSQL locale**, avec 48 alignements, 108 changements de nature de dépenses et 3 évolutions descriptives Atlas. Les 28 validations devenues Comptabilisé sont archivées ; les 3 écarts hors tolérance restent en réexamen. Aucun déploiement ni aucune intervention sur une base de production.

## Environnement et exécution

Source : `audit_pre`, cible d’audit intacte : `audit_post`, conteneur PostgreSQL 18 `rappro-reprise-audit-17122026`. Recettes d’écriture exclusivement sur les copies `reprise_work`, `reprise_final`, puis `reprise_verified`. Même source restaurée utilisée pendant les audits ; aucun schéma ni donnée métier source modifié. La nouvelle migration 0040 a été appliquée uniquement aux copies de travail et bases de test.

Les 43 comptes source ont reçu des correspondances explicites vers des comptes de recette locaux sans mot de passe utilisable, avec portefeuilles limités aux projets concernés. Cette préparation est extérieure à la commande ; elle ne vaut pas correspondance validée pour la production. Les 16 auteurs des validations sont effectivement vérifiés.

Dernière application complète sur `reprise_verified` : **203,500 s**, après simulation de **4,735 s**. Vérification des décisions : **3,875 s** ; rejeu : **3,922 s**, résultat `already_applied`, sans nouvelle écriture métier. Manifeste du lot : `9aeae082bd670541ea9668520e1c9e31ce604ace319e7c6b05f1300056ceb3c9` ; empreinte d’implémentation : `132973c2a0e1809f53279c1389918a25ca14fc6c8672cb1f12ba508006f44d67`. Les volumes sont des résultats, jamais des seuils codés dans la commande.

Une relecture source avant commit a volontairement exposé une insuffisance de mémoire partagée PostgreSQL lors d’une tentative précédente : le lot entier a été annulé, sans registre ni correction persistante. La lecture source est maintenant bornée à un seul processus de requête (`max_parallel_workers_per_gather=0`, timeout 60 s), ce qui évite l’épuisement du `/dev/shm` local sans changer les règles métier. Le lot complet a ensuite réussi, relecture finale comprise.

## Résultat des 517 validations

| Population | Résultat effectif |
| --- | ---: |
| Identiques | 327 reprises |
| Alignement de la référence retenue | 48 reprises avec correction |
| Prix unitaire prévisionnel Atlas seul modifié | 3 reprises, descriptif cible conservé |
| Nature de dépenses Sage seule modifiée | 108 reprises, attribut cible conservé |
| Désormais Comptabilisé | 28 archivées, aucune confirmation supplémentaire |
| Écart hors tolérance | 3 non réactivées, file de réexamen |
| **Total** | **517** |

Chaque validation reprise est MANUAL, VALIDATED et courante au sens de `review.is_current`. Les 486 auteurs mappés, dates et commentaires d’origine ont été comparés individuellement à la source. Une campagne d’origine distincte, non publiée et incomplète porte la provenance ; la campagne courante et son chaînage `previous` restent ceux de la cible. Les nouveaux événements techniques ont leur date réelle et ne remplacent pas les événements originaux.

Les **12 162 validations automatiques préexistantes** ont été comparées intégralement avant/après et sont inchangées. Un contrôle automatique ODG supplémentaire, sans validation de ligne classique, est également protégé.

## Corrections, liens et historique

- **56 corrections actives** : les 8 historiques et 48 corrections AMOUNT d’alignement. Pour les alignements, le montant retenu rejoint exactement la part Sage ; impact net de référence **+0,20 EUR**, mouvements absolus **0,62 EUR**, sans modification supplémentaire des anciens montants validés déjà exacts.
- **17 des 18 liens historiques actifs repris ou reconstruits** ; le dernier reste protégé car la cible possède un rapprochement automatique ODG. Les deux liens avec changement de nature de dépenses sont inclus dans les reprises, sur les attributs cibles.
- **24 liens d’inventaire courants au total** : les 17 précédents plus 7 sélections historiques qui ne sont plus candidates du moteur et passent par le service de recherche/confirmation de l’inventaire. Aucun candidat moteur artificiel n’est créé. Les 5 validations historiquement liées à l’inventaire et les 7 conversions représentent 12 des 486 validations ; les 12 autres liens sont hors de la population des 517.
- **540 archives immuables par l’ORM** : décisions, auteurs, dates, commentaires, corrections, liens, parts actives/inactives, événements et preuves d’origine. Les 2 rejets et 5 brouillons modifiés restent historiques ; leurs corrections compatibles peuvent être reprises séparément, sans validation du brouillon.
- Les données `data` et `jdd_source` des **540 lignes Atlas** sont identiques à la cible avant reprise. Les données des **575 écritures Sage concernées** sont identiques, y compris les 108 changements de nature de dépenses conservés côté cible.

Cas CLO : Atlas **1665867 / 19DDU0C041** conserve sa correction de **4 213,38 EUR** et reçoit un lien valide avec **GNF0126041594 seule**. Aucune allocation active ne référence une pièce CLO. La part erronée CLO012606001216 de 0 EUR reste uniquement dans l’archive originale. Les validations obsolètes totalisant **23 063,59 EUR** ne sont jamais ajoutées à E : elles sont déjà dans C des sources courantes.

## Contrôles et cadrage

Les services ordinaires de décision, correction et confirmation sont utilisés dans une transaction unique, avec réservations, signatures, snapshots, contexte historique et recalcul groupé. Les parts multiples et les 5 montants validés négatifs ont été conservés exactement. Les capacités des écritures et pièces sont recontrôlées par les services lors de l’application ; aucun contrôle financier n’est neutralisé.

Les **64 projets touchés** ont été recalculés. Comparaison avant/après sur les **68 projets portant un travail utilisateur** : **E augmente de 472 199,01 EUR**, exactement la somme des 486 confirmations reprises. Les corrections et liens Comptabilisé sont projetés dans C via les services, sans ajout artificiel dans E. L’alignement de +0,20 EUR n’est pas ajouté une seconde fois à E.

Le [détail financier par projet](recette-migrate-validations-projets.csv) donne montants Atlas/Sage, confirmations, états et motifs avant/après. Le nombre de projets non calculables passe de **21 à 20** dans ce périmètre : 19DDU0C041 redevient calculable, mais reste NON_CADRE. Tous les projets encore non calculables l’étaient déjà avant la reprise ; leurs données manquantes ne sont pas inventées pour afficher un cadrage favorable.

## JDD corrigé : génération réelle et limites

Sur `reprise_final`, la reconstitution de **99 234 lignes sur 60 projets** a été intégralement parcourue et les **486 lignes reprises** ont été vérifiées : montant exporté égal à la part Sage historique, correction effective, aucune alerte de réexamen sur ces validations.

**55 fichiers XLSX** ont été générés par les services `reconstruct_jdd` / `write_corrected_jdd`. Les **5 projets restants** bloquent sur la précision numérique Excel. La même erreur et les mêmes valeurs ont été reproduites en lecture seule sur `audit_post`, avant toute reprise :

| Projet | Id Atlas | Colonne | Valeur source exacte |
| --- | --- | --- | --- |
| 19SAN0C085 | 1704402 | Total charges projet (€) | `818535.5660999999` |
| 21GDH0C121 | 1581797 | Total charges projet (€) | `2206057.4899999998` |
| 22PSE0C169 | 1777420 | Total charges projet (€) | `2407667.4899999998` |
| 23EDI0C378 | 1581837 | Total charges projet (€) | `2322147.0300000003` |
| 23SAN0C180 | 1581851 | Total charges projet (€) | `2822721.1500000004` |

Les protections Excel existantes restent intactes : aucun arrondi global ou remplacement descriptif pour contourner ces anomalies. Leur traitement relève d’un arbitrage des données source ou du contrat d’export, distinct de la migration.

Sur les 60 projets reconstruits, **42 comparaisons JDD/cadrage sont calculables et concordantes**, 18 restent indisponibles pour données de périmètre insuffisantes ; aucune divergence calculable n’a été masquée. Ces 18 appartiennent aux projets déjà non calculables listés dans les anomalies.

Sur la copie finale `reprise_verified`, **7 générations applicatives effectives via `jdd_export.generate`** ont également réussi, avec autorisation, lecture cohérente, contrôle final, deadline et limite par défaut de 1 000 lignes. Les classeurs obtenus ont été rouverts et leurs 31 colonnes contrôlées : 18GEF0C489, 22SSE0C248, 24GEO0C444, 24SAN0C285, 25GEO0C109, 25GEO0C151, 25GEO0C157. Les 55 classeurs de la recette exhaustive ne doivent pas être confondus avec 55 exports HTTP autorisés à la limite par défaut ; le contrôle de volume de l’application n’a pas été modifié.

## Anomalies et décisions résiduelles

Ces trois validations restent volontairement à réexaminer, avec pages de détail et liens vers l’archive testés en HTTP 200 :

| Id Atlas | Projet | Référence Atlas retenue | Validé historique / Sage affecté | Écart |
| --- | --- | --- | --- | --- |
| 1681270 | 17GEF0C086 | 731.50 | 1322.08 | 590.580000000 |
| 1572183 | 23GOV0C186 | 6774.65 | 7217.55 | 442.900000000 |
| 1572185 | 23GOV0C186 | 2903.42 | 2460.52 | -442.900000000 |

Ces deux travaux cibles ne sont jamais remplacés :

| Id Atlas | Projet | Décision protégée |
| --- | --- | --- |
| 1700658 | 15SSE0C157 | Rapprochement automatique ODG0126050035 |
| 1922642 | 21DDU0C145 | Validation automatique de ligne déjà présente |

La [liste détaillée des anomalies](recette-migrate-validations-anomalies.csv) réunit les 3 réexamens, 2 protections de décisions cibles, 5 blocages Excel préexistants et 20 cadrages non calculables préexistants. Ces catégories peuvent concerner un même projet ; ne pas additionner leurs volumes comme un nombre de projets distincts. Le [registre des 540 opérations](recette-migrate-validations-operations.csv) détaille les résultats et exceptions par clé métier.

Avant une éventuelle exécution réelle, les correspondances de comptes/portefeuilles devront être établies pour l’environnement concerné et un nouveau manifeste produit sur une sauvegarde cible à jour. Aucun accès de production n’a été utilisé ni demandé.

## Tests et vérifications

**27 tests automatisés dédiés passent sur PostgreSQL** : exceptions bornées, conservation cible, signes/parts, protection AUTO/ODG, auteurs et périmètres, auteurs/commentaires de lien distincts de ceux de la validation, dry-run par défaut, commande réelle, manifeste de données/code périmé, source évoluant en cours de lot, rollback après écritures métier, concurrence entre deux applications, idempotence, archives non réécrites et consultation protégée par portefeuille.

Le contrôle des tests intercampagnes existants donne **16 réussites sur 17**. Le test `test_historical_details_are_hidden_outside_authorized_portfolio` tente de réécrire un `CampaignAction` déjà scellé et échoue dans `history_base.py` avec « Conflit avec la première preuve historique ». Cette erreur a été reproduite en remplaçant en mémoire le module `reexamination_resolution` par sa version HEAD, sans le changement propre à la commande. Il ne s’agit pas d’un checkout complet de référence et la suite globale n’est pas déclarée verte ; ce test existant n’a pas été modifié.

Ruff sur les nouveaux modules, contrôle Django, absence de migration manquante et `git diff --check` passent. Les preuves locales détaillées se trouvent dans `.work_app/reprise_recipe_verified`, les générations exhaustives dans `.work_app/reprise_recipe_final`, et la reproduction des blocages Excel dans `.work_app/reprise_recipe/baseline_export_anomalies.json`. Les fichiers de connexions et correspondances de recette ne sont pas ajoutés à Git.

## Fichiers livrés ou modifiés pour l’implémentation

- `app-suivi-reconciliation/reconciliation/management/commands/migrate_validations.py`
- `app-suivi-reconciliation/reconciliation/validation_migration.py`
- `app-suivi-reconciliation/reconciliation/validation_migration_models.py`
- `app-suivi-reconciliation/reconciliation/migrations/0040_validation_migration_provenance.py`
- `app-suivi-reconciliation/reconciliation/models.py`
- `app-suivi-reconciliation/reconciliation/test_validation_migration.py`
- `app-suivi-reconciliation/reconciliation/validation_migration_views.py`
- `app-suivi-reconciliation/reconciliation/urls.py`
- `app-suivi-reconciliation/reconciliation/reexamination_resolution.py`
- `app-suivi-reconciliation/templates/reconciliation/migration_history.html`
- `app-suivi-reconciliation/templates/components/reexamination.html`
- `examples/migrate_validations_user_map.json`
- `docs/migrate-validations.md`
- `docs/recette-migrate-validations-2026-12-17.md`
- `docs/recette-migrate-validations-projets.csv`
- `docs/recette-migrate-validations-anomalies.csv`
- `docs/recette-migrate-validations-operations.csv`

Les rapports et annexes des deux audits précédents sont conservés sans modification. Les scripts temporaires d’investigation et de recette sous `.work_app` ne font pas partie de la commande distribuée. Voir la [documentation d’exécution locale et Onyxia](migrate-validations.md) et le [modèle de correspondance](../examples/migrate_validations_user_map.json).
