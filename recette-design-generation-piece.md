# Ajustements UX/UI — génération de pièces

## Modifications

- Correction locale des cases à cocher : les styles génériques `input` imposaient une largeur de 100 %, une hauteur minimale et du padding. Le périmètre financier reprend désormais la taille standard du focus ODS (`1rem`, soit 14 × 14 px dans la recette), avec alignement des cases et libellés. Accordéon et annulation inclus.
- Bouton « Générer des écritures Atlas » déplacé en haut à droite du bloc « Lignes Atlas concernées ». L’accordéon conserve son emplacement et le bouton ses conditions d’éligibilité.
- Pastille réutilisant `help/tip.html`, avec le texte exact demandé.
- Fenêtre harmonisée : titre explicite, fermeture en haut à droite, total retenu et écart prévisionnel mis en évidence, actions en bas à droite. Adaptation aux écrans étroits et défilement horizontal du tableau conservés.
- Adaptation du JavaScript au nouvel emplacement du bouton, y compris après actualisation de la page par les actions existantes.

Fichiers concernés, sous `app-suivi-reconciliation/` :

- `templates/reconciliation/global_control_detail.html`
- `templates/reconciliation/financial_panel.html`
- `templates/reconciliation/financial_confirmation.html`
- `static/css/financial_control.css`
- `static/js/financial_control.js`

## Recette ciblée

Une recette Edge sans interface visible a été exécutée sur une petite pièce synthétique et une base SQLite isolée. Vérifications réussies : emplacement du bouton, texte et ouverture de l’aide, taille des cases, sélection globale, total dynamique, aperçu, confirmation effective, mise à jour de l’éligibilité, annulation et ouverture de l’accordéon.

Rendu contrôlé à **390, 1024 et 1440 px**, sans débordement horizontal de la page ou de la fenêtre. Captures inspectées visuellement. `git diff --check` passe. Aucune suite métier générale relancée pour ces ajustements de présentation.

## Captures

- [Fenêtre avant](.work_app/design_generation/avant-generation.png)
- [Bloc Atlas après](.work_app/design_generation/apres-bloc-atlas.png)
- [Fenêtre après](.work_app/design_generation/apres-generation.png)
- [Confirmation après](.work_app/design_generation/apres-confirmation.png)
- [Mobile, 390 px](.work_app/design_generation/apres-generation-390.png)
- [Format 1024 px](.work_app/design_generation/apres-generation-1024.png)

Script local : `.work_app/check_financial_design_browser.py`. Les données et captures de recette sont conservées sous `.work_app/design_generation/`.

Aucune règle métier, aucun modèle ni service de rapprochement/génération modifié dans cette intervention. Aucun changement CSS global, aucune migration, aucun déploiement en production.
