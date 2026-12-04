# Dates BAP, écarts consolidés, origine et filtres organisationnels

## Résultat de l'audit

Les filtres d'en-têtes sont déjà centralisés dans `column_filters.py`, avec
formulaires, opérateurs, états visuels et paramètres GET conservés. Les dates
métier viennent de `CampaignBapHistory`, lié par campagne/projet/BAP ; la dernière
modification était disponible mais sans filtre.

Les contrôles financiers exposent le résultat courant via `Coalesce(current_data,
data)`. Son `gap` est la valeur affichée à filtrer ; aucun recalcul de sources
n'est nécessaire. Les catégories d'origine existent déjà dans cette même vue.

`CampaignDepartment` fournit une association unique par campagne/projet, contenant
un département transcodifié et un pôle. Cette association n'impose pas qu'un pôle
appartienne à un seul département. La cascade utilise donc les couples réels.
Les quatre listes chargeaient déjà leurs codes projets autorisés pour les menus.
Le tableau de bord n'a qu'un sélecteur départemental, sans filtre enfant ; les
autres vues à seul sélecteur projet n'ont pas de dépendance à ajouter.

## Implémentation

### Dates

Le champ `bap_modified` étend le même composant que `bap_created`. Les deux filtres
se cumulent. La comparaison porte sur le jour ISO source, sans conversion de fuseau,
ce qui inclut toutes les heures, secondes et fractions de seconde de la journée.
Les jours/horaires invalides, absences et chaînes mal formées sont exclus par une
validation SQL calendaire commune aux deux champs, années bissextiles comprises.
La sous-requête réutilise l'index unique campagne/projet/BAP et n'est consommée
que lorsqu'un filtre correspondant est actif.

### Écart consolidé

`CONTROL_COLUMNS` ajoute le filtre sur `result.gap` après les filtres de périmètre
et avant pagination. Le JSON courant lu pour filtrer est celui utilisé pour l'affichage.
Les valeurs manquantes, vides ou non numériques ne deviennent jamais zéro.
Les compteurs de pagination suivent les contrôles filtrés ; aucune écriture,
somme ou qualification métier n'est modifiée.

`DecimalCompare` compare les chaînes financières canoniques sans conversion
flottante : fonction Python Decimal déterministe enregistrée sur la connexion
SQLite, comparaison NUMERIC native sous PostgreSQL. Cette extension profite aussi
aux filtres de montants JSON déjà existants. Un test à `9007199254740991.01` vérifie
que la comparaison ne perd pas les centimes. Aucune fonction persistante ni
migration SQL n'est créée.

### Origine

Les raccourcis alimentent exclusivement le paramètre existant `origin`.
Ils reprennent les catégories et les prédicats métier déjà présents. Le lien
serveur conserve les GET répétés, retire la page et ne change que l'origine.
Avec JavaScript, les champs en cours du formulaire sont également conservés.
Les changements manuels du menu mettent à jour le raccourci visuel, sans soumettre
le tableau tant qu'Appliquer n'est pas activé. Une multisélection n'active aucun
raccourci individuel. Les anciens cas à origine inconnue gardent leur comportement.

### Cascade générique

`organization_cascade.py` joint les seuls codes déjà autorisés aux associations
de la campagne. Il produit les menus Département/Pôle/Projet et un référentiel
compact contenant uniquement ces trois informations par projet, jamais des
écritures ou montants financiers. Les campagnes anciennes sans politique
organisationnelle n'effectuent aucune requête d'association inutile.

Le frontend recalcule les options sur ce référentiel local, dès un changement
de parent. Cela évite toute requête de calcul métier ou d'options et supprime
le risque qu'une ancienne réponse asynchrone écrase une nouvelle sélection.
Les options seulement sont remplacées, les sélections compatibles conservées,
les autres retirées avec un message. La table attend le bouton Appliquer.

Le serveur normalise et applique à nouveau le même périmètre, indépendamment du
navigateur. Un projet ou pôle incompatible est retiré ; aucun code non autorisé
n'est ajouté aux options ou au QuerySet. Les valeurs Non renseigné et Hors DP
réutilisent les conventions historiques. Le pôle peut être commun à plusieurs
départements ; les projets sont toujours l'intersection des parents effectivement choisis.

### Cohérence des menus

Les cases et résumés du composant `multifilter` supportent des options remplacées
dynamiquement. Les menus d'organisation et popovers de colonnes se ferment
mutuellement. Les formulaires d'en-tête reprennent aussi les critères modifiés
dans le formulaire principal avant soumission. Les nouvelles conditions reviennent
à la première page et conservent les autres filtres de colonnes.

## Fichiers

- Backend : `reconciliation/column_filters.py`, `organization_cascade.py`,
  `review_views.py`, `global_views.py`, `incomplete_views.py`, `accounting_views.py`.
- Templates : `reviews.html`, `global_controls.html`, `incomplete_projects.html`,
  `accounting_list.html`, composants `organization_cascade.html` et `origin_shortcuts.html`.
- Frontend : `organization_cascade.js`, `origin_shortcuts.js`, `multifilter.js`,
  `column_filters.js`, mise en évidence dans `column_filters.css`.
- Tests : `test_cascade_filters.py`, adaptation du cas de pôle devenu incompatible
  dans `test_departments.py`, recette `tests/check_cascade_browser.py`.
- Documentation : guide utilisateur et ce compte rendu.

Aucune migration, dépendance, variable d'environnement ou modification de déploiement.
Les imports, workers, validations, tolérances, droits et calculs de cadrage restent inchangés.

## Tests et performances

**86 tests réussis sous SQLite et les mêmes 86 sous PostgreSQL 18**, dans des
bases de test isolées. Les tests couvrent les dates et fractions, le cumul,
les dates invalides/absentes, tous les opérateurs numériques, les écarts signés,
zéro et non calculables, la précision, les origines, les quatre vues, les valeurs
manipulées, les portefeuilles et la non-régression des totaux et de la pagination.
Après la dernière optimisation de requête, **21 tests ciblés SQLite** ont aussi passé.

Recette Edge réussie en 1440 et 390 pixels : cascade immédiate sans modification
du tableau, pôle partagé, conservation/retrait des projets, réinitialisation,
changements rapides, synchronisation d'Origine, reprise des critères non soumis,
filtres d'écart/date et fermeture des menus. Les artefacts sont sous
`.work_app/cascade-preview-*/`, sans utilisation de la base utilisateur.

Le benchmark existant sur 1 000 projets reste borné : environ 0,06 s et 15 requêtes
sous SQLite, environ 0,07–0,09 s et 16 requêtes sous PostgreSQL pour Département/Pôle.
Le test de budget du parcours historique reste respecté sans assouplir son plafond.
Les calculs de totaux restent ceux du cadrage, testés sur le périmètre filtré.

Commande des suites, avec `MATCHING_STORAGE_BACKEND=filesystem` :

```text
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py test reconciliation.test_cascade_filters reconciliation.test_column_filters reconciliation.test_departments reconciliation.test_ods_bap_filters reconciliation.test_accounting_ux reconciliation.test_accounting_totals reconciliation.test_incomplete_v2 reconciliation.test_journey dashboard.tests --settings=config.import_test_settings --noinput
```

Pour PostgreSQL, ajouter les variables `IMPORT_TEST_POSTGRES=1`, `IMPORT_TEST_HOST`,
`IMPORT_TEST_PORT`, `IMPORT_TEST_DB`, `IMPORT_TEST_USER`, `IMPORT_TEST_PASSWORD` avec
une instance réservée aux tests. Django crée puis supprime sa base `test_…`.
La recette Edge se lance avec le Python applicatif et `tests/check_cascade_browser.py`.

Les index existants suffisent aux jointures de référence. Les comparaisons d'écart
JSON et validations de date peuvent parcourir le périmètre autorisé : surveiller
leur coût sur les campagnes réelles les plus volumineuses avant d'ajouter un index
spécifique. Le volume du référentiel transmis dépend du nombre de projets, pas
du nombre d'écritures de la campagne.
