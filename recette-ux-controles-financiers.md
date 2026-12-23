# Recette UX — contrôles financiers

## Modifications

- Action « Générer des écritures Atlas » placée dans l’en-tête du bloc **Écritures SAGE concernées**, avec la pastille et son texte inchangés. Éligibilité et actualisation dynamique conservées.
- Accordéon structuré sur une seule page : sélection Atlas, sélection SAGE, justification et récapitulatif financier. Ouverture différée et fermeture par défaut conservées.
- Filtres alignés, recherche plus large que le champ Tiers, hauteurs homogènes et retour à la ligne sur mobile.
- Tableau Atlas : montants à droite, saisies compactes, compteur de sélection et composant de pagination existant. Sélections, montants et justification conservés entre les pages et les recherches.
- Écritures SAGE présentées dans un tableau compact avec pièce, date, tiers, libellé et montant disponible. Le solde est fourni par `entry_balances`, déjà utilisé par l’aperçu métier, sans modification de ce service. Si aucun contexte de dépense utilisable n’est disponible, le montant reste indéterminé plutôt que d’être présenté comme un solde certain.
- Justification réduite à deux lignes initiales et agrandissable verticalement ; obligation inchangée.
- Récapitulatif à trois montants : SAGE sélectionné, Atlas retenu et écart prévisionnel. La formule existante de l’écart est conservée : **écart courant de la pièce + total Atlas retenu**. Le montant SAGE sélectionné est un indicateur distinct, sans nouvelle ventilation. La couleur et le libellé « Écart nul / Écart résiduel » reflètent uniquement le montant affiché à deux décimales.
- Bouton « Préparer le rapprochement » en bas à droite. Styles limités à cette vue.

## Vérification ciblée

Recette Edge sur une base SQLite isolée, sans donnée métier réelle, en réutilisant les outils de recette précédents : `.work_app/check_financial_ux_browser.py`.

Résultat : **PASS** pour l’accordéon et son chargement différé, les recherches avec et sans résultat, deux dépenses Atlas sélectionnées avec montants modifiés, deux écritures SAGE sélectionnées, le compteur, les totaux, les signes et les deux états visuels de l’écart. Pagination réelle sur 27 dépenses synthétiques : sélection, montants, sélection SAGE et justification préservés.

L’aperçu de rapprochement, la génération effective, l’actualisation de son bouton et l’annulation ont également été vérifiés. Après annulation d’une génération de 100 €, avec une seconde génération de 50 € toujours active, le tableau affiche les disponibles **100 € et 0 €**, conformément au service existant.

Rendu contrôlé à **390, 1024 et 1440 px**, sans débordement horizontal de la page. Captures inspectées visuellement ; `git diff --check` passe. Aucune suite métier générale ni import volumineux lancé.

## Captures avant/après

- [Accordéon avant](.work_app/ux_controles/avant-accordeon.png) / [après](.work_app/ux_controles/apres-accordeon.png)
- [Bouton dans Atlas avant](.work_app/ux_controles/avant-bouton-atlas.png) / [dans SAGE après](.work_app/ux_controles/apres-bouton-sage.png)
- [Recherche sans résultat](.work_app/ux_controles/apres-recherche-vide.png)
- [Récapitulatif après sélection](.work_app/ux_controles/apres-recapitulatif.png)
- [Aperçu du rapprochement](.work_app/ux_controles/apres-apercu-rapprochement.png)
- [Accordéon mobile](.work_app/ux_controles/apres-accordeon-390.png) / [format 1024 px](.work_app/ux_controles/apres-accordeon-1024.png)

## Fichiers concernés

Sous `app-suivi-reconciliation/` : `templates/reconciliation/global_control_detail.html`, `templates/reconciliation/financial_panel.html`, `static/css/financial_control.css`, `static/js/financial_control.js` et `reconciliation/financial_views.py` (alimentation de la présentation des soldes et de la pagination uniquement).

Aucun modèle ni mécanisme métier modifié. Modules ODS et Envoyé SAGE autonomes inchangés. Aucune migration Django ni mise en production.
