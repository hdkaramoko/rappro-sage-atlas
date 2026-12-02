# Recherche et filtres de colonnes — première étape

## Périmètre livré

- Recherche exacte ou partielle par code projet ajoutée à Envoyé SAGE et aux
  deux onglets des campagnes. Recherche existante conservée dans les contrôles
  financiers, les projets incomplets et le cadrage.
- Filtres numériques : montants individuels Atlas et charges SAGE dans Envoyé
  SAGE, référence courante des Comptabilisés incomplets, sources Atlas/Sage dans
  la fiche d'un contrôle financier.
- Filtre sur la date métier de création du BAP déjà importée dans
  `CampaignBapHistory`, lié par campagne, projet et numéro BAP.
- Agrégats de cadrage et montants/écarts de groupe volontairement différés.

## Choix techniques

`reconciliation/column_filters.py` fournit une liste de champs autorisés, la
validation Django Forms et l'application des conditions SQL avant pagination.
Les seuils sont des Decimal ; la colonne SQL native Sage conserve neuf décimales.
Les montants Atlas en JSON sont convertis en DECIMAL seulement lorsqu'un filtre
correspondant est actif. Les valeurs absentes, nulles et vides restent absentes.
Les critères invalides donnent un message et une liste vide, sans les ignorer.

La date est une sous-requête sur l'historique de la même campagne et du même
projet ; la comparaison porte sur les dix caractères ISO du jour source. Aucun
fuseau ni date technique d'import n'est substitué à la date métier. La référence
BAP est normalisée en SQL pour la casse et les espaces usuels. Les historiques
absents ne produisent aucune date de remplacement.

Le composant `components/column_filter.html`, le tag `column_ui` et les fichiers
`static/js/column_filters.js` et `static/css/column_filters.css` sont réutilisables.
Les menus utilisent les popovers natifs du navigateur, ce qui évite leur découpe
par les tableaux défilants. JavaScript gère uniquement l'interface : tous les
filtres de données sont appliqués par Django.

Les formulaires et liens conservent les paramètres GET répétés, notamment les
multisélections. Une nouvelle condition retire les paramètres de pagination.
Les filtres de sources Atlas et Sage sont indépendants et ne recalculent jamais
le résultat du contrôle. Les compteurs de pagination suivent les lignes filtrées.
Les exports de corrections gardent leur portée existante, précisée dans le guide.

## Fichiers d'intégration

- Vues : `review_views.py`, `campaign_views.py`, `global_views.py`, `incomplete_views.py`.
- Templates : `base.html`, `reviews.html`, `campaign.html`, `incomplete_project.html`,
  `global_control_detail.html`, `atlas_control_lines.html`, `sage_control_lines.html`.
- Composants supplémentaires : `column_filter_status.html`, `column_filter_hidden.html`.
- Documentation : `guide_utilisateur_rapprochements.md` et ce compte rendu.

Aucune migration, aucune modification des imports, décisions, verrous ou workers.

## Performances et validation

Les filtres utilisent les QuerySets autorisés avant pagination et ne chargent
aucune campagne complète en mémoire. Les fiches de contrôle profitent des index
campagne/clé existants. La date BAP utilise l'unicité campagne/projet/BAP ; la
sous-requête n'est ajoutée qu'en présence d'un filtre de date. Aucun index
complémentaire n'est ajouté sans mesure justifiant son coût.

Les tests ciblés couvrent les opérateurs, montants signés, zéro, décimales,
valeurs absentes, bornes temporelles, cumuls, paramètres invalides, pagination,
multisélections, droits, historique de campagne et invariance du contrôle.
Résultat : **77 tests réussis** sous SQLite, incluant les suites de non-régression
des revues, de la navigation et du cadrage. Commande depuis la racine du dépôt
(avec `MATCHING_STORAGE_BACKEND=filesystem` dans l'environnement) :

```text
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py test reconciliation.test_column_filters reconciliation.test_bap_history reconciliation.test_ods_bap_filters reconciliation.test_incomplete_v2 reconciliation.test_review reconciliation.test_journey reconciliation.test_accounting_ux --settings=config.import_test_settings --noinput
```

La recette Edge utilise une base SQLite en mémoire avec des données fictives ;
elle vérifie les menus, intervalles, calendriers et paramètres en largeurs
1440 et 390 pixels. Une capture est disponible dans
`../.work_app/column-filters-preview.png`.

Les expressions ORM utilisées sont disponibles avec SQLite et PostgreSQL.
Les tests exécutés ici portent sur SQLite ; PostgreSQL reste à vérifier dans
un environnement de recette disposant de cette base. Les recherches partielles
et conversions JSON peuvent nécessiter un scan du périmètre autorisé ; leur
coût sur une campagne de production reste à mesurer.
