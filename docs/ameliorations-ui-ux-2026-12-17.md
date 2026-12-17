# Améliorations visuelles du 17 décembre 2026

## Évolutions réalisées

- Aide « Atlas retenu proposé » dans les parcours individuel et groupe, avec explication de la saisie manuelle et de l’alignement sur SAGE. Rendu des cellules et montants conservé.
- Dans « Envoyé SAGE », correction de l’aide Origine, déplacement de l’aide Règle depuis la colonne et ajout de l’aide Matrice. Les autres vues conservent leurs aides.
- Pastilles harmonisées via le composant existant, interactions indépendantes des filtres et conservation de la grille responsive et de la largeur de recherche.
- Favicon issu du pictogramme existant, avec fond contrasté pour les onglets clairs et sombres. Logo source inchangé.
- Titres « Nom de page — Équinoxe », centralisés dans le template de base, avec prise en charge des pages autonomes de maintenance et de l’administration.
- Contenus en français uniquement, conformément à la consigne complémentaire. Aucune fonctionnalité de traduction ajoutée.

## Fichiers concernés

Dans `app-suivi-reconciliation/` :

- `templates/base.html`, `templates/registration/login.html`, `templates/admin/base_site.html`, `templates/maintenance/access.html`, `templates/maintenance/unavailable.html` : identité navigateur.
- `templates/components/favicon.html`, `static/img/equinoxe-favicon.svg` : favicon.
- `templates/reconciliation/reviews.html`, `templates/components/multifilter.html`, `templates/components/review_filter_help.html` : aides des filtres.
- `templates/components/group_review_panel.html`, `templates/components/atlas_simulation.html`, `templates/help/atlas_proposed_tip.html` : aides des montants proposés.
- `static/css/contextual_help.css` : alignement des pastilles et affichage des paragraphes d’aide.

## Vérifications ciblées

- Vérification Django : aucune anomalie détectée.
- Navigateur Edge, largeurs 1600 et 390 px, sur données synthétiques isolées : alignement des filtres, priorité de la recherche, dimensions des pastilles, absence de débordement des aides et indépendance des clics vérifiés.
- Titres et présence du favicon vérifiés sur connexion, tableau de bord et Envoyé SAGE.
- Aides des parcours individuel et groupe vérifiées ; ouverture sans modification des montants ni prise de focus automatique sur les champs de montant.
- Aide Origine des autres modules conservée. Aucune suite de tests générale lancée.
- Captures et mesures locales : `.work_app/visual-polish-171226/`.

Aucune modification des règles métier, du modèle de données ou des bases métier ; aucune migration.
