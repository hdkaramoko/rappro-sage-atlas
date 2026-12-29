# Recette du correctif P0 — Validation des « Confirmés dans Atlas »

## 1. Synthèse du correctif

Le choix individuel d’une écriture SAGE est maintenant possible pour les `MATCH_CONFIRMED_ATLAS` qui ne portent pas de candidate moteur. Les écritures sont recherchées dans l’inventaire existant de la campagne et proposées dans « Option retenue ». Aucune présélection en cas d’ambiguïté ; le bouton habituel « Valider » reste utilisé.

Sur la copie du dump fourni, les lignes `1939341` et `1939339` ont été validées par deux POST HTTP du parcours habituel, sans commentaire ni confirmation supplémentaire du BAP divergent. Deux références distinctes de 6,99 € sont réservées, soit **13,98 €**. Les dix autres dépenses de la pièce restent non validées.

Les **1 917 validations existantes**, dont les **134 AUTO collectives avec plusieurs correspondances individuelles possibles**, sont préservées. **80 tests PostgreSQL passent**, dont le test concurrent de deux utilisateurs choisissant la même écriture.

Pas de migration, de modification du JSONL d’origine, de réparation SQL des validations ou de déploiement. La base active de production n’a pas été utilisée.

## 2. Choix fonctionnels et techniques

- Les preuves importées dans `ReviewGroup.evidence`, les groupes photographiés et leurs signatures restent inchangés. `candidates_for()` conserve son rôle historique ; les choix provenant de l’inventaire sont lus séparément.
- Le nouveau parcours est limité aux Confirmés v3, sans evidence moteur, avec inventaire SAGE et politique `confirmed-exact-v2`. Les autres règles et les campagnes anciennes gardent leur fonctionnement.
- `confirmed_inventory_options()` vérifie la preuve importée, son appartenance au contrôle signé, l’identité projet/exercice/pièce/date/tiers, le montant signé et l’éligibilité. Il fournit séparément les informations d’affichage : BAP, disponibilité et motif d’indisponibilité.
- Une seule écriture compatible : le résolveur existant reste utilisable sans choix supplémentaire. Plusieurs : choix unique explicite dans la section existante, avec ligne analytique pour les distinguer.
- Une écriture déjà réservée ou partiellement consommée ne peut pas être choisie pour cette affectation entière. Les allocations manuelles et les contributions de validation sont relues côté serveur. Un montant partiellement disponible n’est pas assimilé à une écriture entièrement disponible.
- La sélection est rechargée dans `decide()`, sous les verrous existants de campagne et de groupe. Une demande falsifiée, périmée ou concurrente est refusée avant la persistance de la décision.
- Le BAP divergent est informatif pour la validation individuelle et enregistré dans `ReviewEvent.snapshot.confirmed_evidence`. Il ne donne aucun droit de contourner tiers, montant, capacité ou unicité. Les conditions AUTO et collectives restent inchangées.
- La référence canonique sélectionnée est enregistrée dans `manual_assignment`, puis réservée dans `ControlContribution`. Ces formats existants sont déjà exploités par la reprise intercampagnes ; aucun nouveau modèle de décision n’est introduit.
- Dans ce parcours, un partage de pièce avec des **références distinctes** n’exige pas un commentaire supplémentaire. Une référence partagée ou une capacité dépassée reste refusée, même avec commentaire ou confirmation de risque.

## 3. Fichiers modifiés

| Fichier applicatif | Modification |
|---|---|
| `reconciliation/validation_evidence.py` | Recherche des choix dans l’inventaire, disponibilité, diagnostics compréhensibles, résolution d’une référence explicitement choisie |
| `reconciliation/multiple_review.py` | Rechargement des choix, refus des références indisponibles, unicité et capacité non contournables dans ce parcours |
| `reconciliation/review.py` | Résolution de la sélection Confirmé et audit BAP sans commentaire supplémentaire |
| `reconciliation/review_views.py` | Lecture des choix dynamiques, conservation du parcours unique et des redirections usuelles |
| `reconciliation/review_forms.py` | Documentation de la provenance des choix autorisés |
| `templates/components/individual_review.html` | Choix unique, informations utiles, BAP rouge et motifs d’indisponibilité |
| `templates/components/group_summary.html` | Distinction entre informations Atlas et écriture affectée ; libellé du montant déclaré dans Atlas |
| `static/css/app.css` | Couleur de l’avertissement discret et présentation des boutons radio |
| `reconciliation/test_confirmed_inventory.py` | Tests du choix Confirmé, intégrité, reprise, révision et concurrence PostgreSQL |

Tous ces chemins sont sous `app-suivi-reconciliation/`. Les services du moteur de matching, de validation collective, de cadrage, d’export et de reprise n’ont pas été modifiés.

Scripts de recette ajoutés : [recipe_confirmed_atlas.py](tools/recipe_confirmed_atlas.py), [recipe_confirmed_atlas_imports.py](tools/recipe_confirmed_atlas_imports.py) et [recipe_confirmed_atlas_replay.py](tools/recipe_confirmed_atlas_replay.py). Ils imposent la base locale jetable nommée ci-dessous. Le premier attend une copie fraîche du dump avant les validations de test ; le dernier rouvre les deux décisions de recette, efface leur choix en brouillon par le service applicatif, rejoue les deux POST avec le code final, puis annule ce rejeu transactionnel. Les captures et exports fournis ont été rafraîchis sur ce rejeu final.

## 4. Comportement avant / après

| Situation | Avant | Après |
|---|---|---|
| Deux écritures de 6,99 € | Refus ambigu, aucune candidate affichée | Deux choix distingués par leur analytique ; aucun précoché |
| Une seule écriture | Résolution serveur | Même parcours, aucune sélection imposée |
| BAP différent | Impasse sur les deux lignes, divergence peu lisible | Deux valeurs affichées en rouge ; information non bloquante et auditée |
| Écriture déjà prise | Choix moteur absent pour ce cas | Choix désactivé avec explication ; serveur refuse aussi une requête forgée |
| Disponibilité partielle | Pas de choix dans ce parcours | Message explicite ; pas d’affectation entière au-delà du disponible |
| Tiers différent | Erreur générique d’ambiguïté | Pièce retrouvée mais tiers différent, avec les deux valeurs |
| Aucune preuve compatible | Message générique | Absence de correspondance explicitée ; pas de validation sans preuve |
| Proposition locale Atlas | « Correspondance trouvée » dans la synthèse | « Informations comptables présentes dans Atlas » tant que non affectée |
| Après validation | Parcours bloqué pour les deux lignes | Retour et statut « Validé » via la redirection habituelle |

Le montant « SAGE renseigné dans Atlas » n’est plus présenté comme une preuve d’affectation. Le montant SAGE affecté à la dépense est affiché après confirmation. Les valeurs techniques restent dans les mécanismes d’audit et ne servent pas de libellés de choix.

## 5. Captures et contrôle visuel

Contrôle Edge en mode invisible sur les pages HTML réellement rendues par Django, avec les styles et scripts locaux. Captures bureau 1 440 px et mobile 390 px ; pas de débordement horizontal constaté sur ces vues. Les captures sont des restitutions locales du rendu, pas des captures de production.

- [Première ligne : deux choix et BAP divergent](output/recette-confirmes-atlas/1939341-before-preview-1440.png).
- [Seconde ligne : première écriture indisponible](output/recette-confirmes-atlas/1939339-before-preview-1440.png).
- [Après validation](output/recette-confirmes-atlas/1939339-after-preview-1440.png).
- [Vue mobile de la sélection](output/recette-confirmes-atlas/1939341-before-preview-390.png).

Contrôles exécutés : deux options sans présélection ; une seule option cochée après changement de choix ; montant prérempli 6,99 € ; avertissements calculés en `rgb(180, 35, 24)` ; une option désactivée sur la seconde ligne. Les POST de validation sont testés par le client HTTP Django ; les captures ne constituent pas une soumission navigateur de bout en bout.

## 6. Recette sur la sauvegarde de production

### Environnement

- Dump : `data/temp/rappro_sage_atlas_prod_28122026_investigation.dump`, SHA-256 `1a6274173d9b2b1fe2b97110d01e64e4fa304bf3ed1ba49addaf05335b6a5fa9`.
- Copie créée par `createdb -T audit_export recette_confirmes_29122026` dans le conteneur local `equinoxe-audit-export-28122026` ; accès `127.0.0.1:55458`.
- La base `audit_export` reste la référence isolée de l’audit ; aucune validation de recette n’y est enregistrée. Seule `recette_confirmes_29122026` reçoit les décisions de test.
- PostgreSQL local 18.7. La différence avec le PostgreSQL annoncé dans le manifeste du dump reste celle documentée par l’audit ; aucune certification d’un serveur 19 n’est prétendue.
- Les tests unitaires PostgreSQL utilisent une base distincte `test_confirmed_tests`, créée puis supprimée par Django.

### Résultats

| Dépense | Choix de recette | Pièce / date | Montant réservé | Résultat |
|---|---|---|---:|---|
| 1939341 — Forfait 3 | Analytique 1, référence `1e4a8455…` | FAF0126111155 / 23/11/2026 | 6,99 € | VALIDATED, signature actuelle |
| 1939339 — Forfait 1 | Analytique 3, référence `cd58d7a3…` | FAF0126111155 / 23/11/2026 | 6,99 € | VALIDATED, signature actuelle |

Ces associations sont **des hypothèses de test**, pas un arbitrage comptable. Le script choisit les références pour exercer le parcours ; l’interface applicative ne présélectionne aucune écriture ambiguë.

Les deux POST utilisent le formulaire et le bouton usuels, sans commentaire, sans justification BAP et sans confirmation ajoutée. Deux contributions distinctes, somme exacte 13,98 €. Dix autres lignes de cette pièce restent DRAFT ; aucun autre montant de la pièce de 1 718,21 € n’est réservé par ces décisions.

Un essai de réutilisation de la première référence sur la seconde ligne est refusé, y compris avec confirmation des risques ; compte des événements et contributions inchangé après l’échec. La ligne réelle à 175 € (`1591564`, pièce `NDF0126020497`) affiche également la divergence de tiers `808734792` / `M80146` ; le contrôle n’est pas assoupli.

Preuves : [results.json](output/recette-confirmes-atlas/results.json), [extra_checks.json](output/recette-confirmes-atlas/extra_checks.json), pages HTML avant/après dans le même répertoire.

## 7. Tests de non-régression exécutés

**80 tests PostgreSQL, tous réussis, code de sortie 0**, dans les suites :

- `reconciliation.test_confirmed_inventory` ;
- `reconciliation.test_collective_validation` ;
- `reconciliation.test_review_operation` ;
- `reconciliation.test_intercampaign` ;
- `reconciliation.test_corrected_jdd`.

Journal : [postgres-tests.log](output/recette-confirmes-atlas/postgres-tests.log). Commande et code de sortie : [postgres-tests.json](output/recette-confirmes-atlas/postgres-tests.json).

Les nouveaux tests couvrent : unicité, ambiguïté, mêmes montants sur références distinctes, BAP divergent sans commentaire, tiers incompatible, absence de pièce compatible, écriture inéligible, source de montant/signe/identité modifiée côté serveur, référence inconnue, sélection multiple falsifiée, capacité partielle, refus sans persistance partielle, révision et libération de l’écriture, reprise avec ordre changé, disparition de preuve, montant modifié et identité modifiée.

Le test concurrent PostgreSQL utilise deux connexions et deux utilisateurs : une validation réussit, l’autre échoue ; une seule contribution et un seul événement persistent. Les scénarios existants de correction concurrente et d’idempotence passent également. Les validations collectives continuent de refuser les pièces incohérentes et de préserver leurs affectations légitimes.

Un contrôle SQLite ciblé du rendu et des deux sélections passe après l’ajustement final des textes d’aide. La compatibilité PostgreSQL est vérifiée par la suite principale, pas déduite du test SQLite.

## 8. Préservation des 1 917 validations, dont les 134 collectives

Deux vérifications indépendantes ont été exécutées :

1. Photographie des 1 917 lignes validées avant les deux POST, puis égalité après : état, fraîcheur, signature source, version, affectations automatiques et manuelles, date de mise à jour et campagne d’origine.
2. Comparaison en lecture seule entre `audit_export` et la copie de recette : mêmes sources, décisions photographiées et propositions originales pour les 1 917 validations antérieures. Les 134 lignes identifiées par l’audit comme individuellement ambiguës restent AUTO et leurs données sont identiques.

Preuve : [preservation.json](output/recette-confirmes-atlas/preservation.json). Aucun recalcul global des décisions historiques ni changement de leurs formats n’est nécessaire.

## 9. Cadrage comptable et export JDD corrigé

| Indicateur du projet 24DDU0C314 | Avant | Après | Variation |
|---|---:|---:|---:|
| Atlas retenu dans le cadrage | 613 922,70 € | 613 936,68 € | +13,98 € |
| SAGE du projet | 615 650,80 € | 615 650,80 € | 0,00 € |
| Écart Atlas − SAGE | −1 728,10 € | −1 714,12 € | +13,98 € |
| Confirmations prises en compte | 13 971,56 € | 13 985,54 € | +13,98 € |
| État du projet | NON_CADRE | NON_CADRE | Autres écarts conservés |

Le moteur `reconstruct_jdd()` a été exécuté intégralement sur le projet avant et après. Les lignes produites ont été transmises à l’écrivain applicatif `write_corrected_jdd()`, puis les deux classeurs ont été relus avec openpyxl.

**1 989 lignes dans chaque classeur ; seules les deux dépenses signalées changent.** Elles passent d’Envoyé SAGE à Comptabilisé ; montant SAGE 6,99 €, pièce et date conservés. Les autres 1 987 lignes exportées sont identiques. Aucun contrôle de reconstruction ou d’export n’a été neutralisé.

- [JDD corrigé avant](output/recette-confirmes-atlas/JDD-corrige-before.xlsx).
- [JDD corrigé après](output/recette-confirmes-atlas/JDD-corrige-after.xlsx).
- [Vérification Excel et comparaisons du moteur](output/recette-confirmes-atlas/excel-verification.json).
- [Cadrage avant](output/recette-confirmes-atlas/accounting_before.json) et [après](output/recette-confirmes-atlas/accounting_after.json).

**Limite de lecture d’un indicateur existant :** `unattached_sage` est calculé par pièce liée, et non par référence individuelle encore libre (`accounting.py`, calcul de `bound`). Il passe ici de 1 728,36 € à 10,15 € dès que cette pièce est liée, alors que les réservations réelles nouvelles totalisent seulement 13,98 €. Cela ne valide pas les dix autres dépenses et ne les ajoute pas au montant Atlas cadré. Cet indicateur ne doit donc pas servir à déduire leur affectation individuelle. Sa refonte ne fait pas partie du correctif P0.

## 10. Simulations intercampagnes

Des fichiers de recette dérivés des 12 lignes Atlas et des 12 écritures réelles de la pièce sont importés avec le service applicatif, sur la copie jetable. Le JSONL original reste ouvert en lecture seule. Les variantes sont testées sous transaction annulée ; elles ne remplacent pas la campagne 4 conservée dans la copie.

Le périmètre de ces fichiers est restreint au cas réel ; **ce ne sont pas des extractions cumulatives à importer en production**. L’import sur la copie traite aussi les absences et l’historique global de la sauvegarde. Ce test n’est pas un benchmark d’un nouvel import complet des 465 700 dépenses présentes.

Résultats détaillés : [intercampaign-real-case.json](output/recette-confirmes-atlas/intercampaign-real-case.json). Les sept variantes ci-dessous ont été exécutées et leurs assertions ont réussi. Les états de la dépense 1939341 sont conservés pour chaque variante ; les deux lignes ont également été vérifiées et leur détail persisté lors des replays inchangé, réordonné et capacité insuffisante. Le journal synthétique de la première exécution est fourni dans `intercampaign-first-run.log`.

| Variante | Résultat observé |
|---|---|
| Sources et écritures inchangées | Décision reprise, référence conservée, actuelle |
| Écritures SAGE réordonnées | Même reprise, sans affectation par rang |
| Écriture sélectionnée disparue | DRAFT / réexamen, aucune réservation de remplacement implicite |
| Montant de l’écriture modifié | DRAFT / réexamen |
| Identité analytique modifiée | DRAFT / réexamen |
| BAP divergent connu et inchangé | Reprise sans réexamen causé par cette seule divergence |
| Capacité devenue insuffisante | DRAFT / réexamen ; pas de dépassement repris |

Les tests automatisés de reprise inchangée, ordre modifié, disparition, montant et identité modifiés passent également sur des campagnes synthétiques PostgreSQL. Aucun assouplissement du moteur de reprise n’a été nécessaire.

Sur les reprises réussies, le diagnostic collectif « Pièce non réconciliée : aucune validation collective » reste conservé. Il n’empêche pas la décision individuelle `CARRIED`, `VALIDATED` et actuelle ; ce diagnostic ne doit pas être confondu avec un nouveau réexamen de la décision humaine.

## 11. Migrations

**Aucune migration Django.** Les choix, réservations, signatures et événements existants portent l’affectation et sa provenance. Pas de nouvelle colonne ni de mutation de `group.evidence`, des contrôles signés ou des propositions historiques.

## 12. Procédure de déploiement sur la campagne actuelle

Procédure préparée, **non exécutée** :

1. Faire relire le diff et ce rapport ; confirmer le SHA/digest de l’image réellement déployée. La base de code analysée est `a91f4685627d45398736d7c86eac2091833befab` ; l’identité exacte du binaire en production n’est toujours pas fournie. L’application et le contrat avaient le même contenu sur la branche locale `main` avant le correctif.
2. Construire l’image à partir du code validé et exécuter les tests ci-dessus dans l’environnement de livraison. Publier les fichiers statiques via la procédure existante afin que le style de l’avertissement soit à jour.
3. Déployer l’image après autorisation de déploiement. Aucune migration, régénération JSONL, réimport ou script SQL de réparation à lancer.
4. Ouvrir les deux lignes dans la campagne actuelle, vérifier les disponibilités réelles, puis laisser l’utilisateur métier choisir les écritures. Les associations de recette ne doivent pas être appliquées automatiquement.
5. Vérifier le total effectivement affecté, les événements d’audit, le cadrage et un export ciblé. Recontrôler le cas de tiers divergent sans le forcer.

Ne pas rejouer les scripts de recette contre la production. Ils sont réservés aux bases locales explicitement nommées.

## 13. Risques résiduels et points à arbitrer

- Le choix comptable entre Forfait 1 / Forfait 3 et les lignes analytiques doit être décidé par le métier. L’égalité des montants ne tranche pas ce rattachement.
- La divergence réelle de tiers sur la dépense à 175 € n’est pas corrigée ; son message est amélioré et elle reste bloquée sans preuve compatible.
- Les disponibilités vues à l’ouverture peuvent changer ; la validation serveur les relit sous verrou. Le test concurrent démontre le refus d’une double réservation dans le parcours corrigé.
- Les garanties démontrées portent sur PostgreSQL 18.7 et le code local testé ; vérifier la version effectivement déployée avant livraison. Aucun déploiement ou test sur la production active réalisé.
- L’export ciblé du projet a été généré et relu. Cela ne certifie pas tous les exports possibles de la campagne, notamment les anomalies distinctes déjà documentées dans l’audit P0 export.
- Les captures exercent le JavaScript local et le rendu ; les validations sont soumises via le client HTTP Django. Une navigation de bout en bout sur l’environnement de livraison restera une vérification de mise en service.
- L’indicateur de pièce non rattachée cité en section 9 conserve sa sémantique actuelle ; les références réellement réservées et les montants exportés sont les preuves de la ventilation individuelle.

Les résultats réellement exécutés sont distingués des opérations de déploiement et des arbitrages métier encore nécessaires. Aucun choix comptable de production n’a été réalisé par cette recette.
