# Correction des pastilles d’information Équinoxe

## Causes confirmées dans le navigateur

La recette utilise une base SQLite synthétique isolée, les vues Django réelles et leurs assets courants, avec Edge invisible à 1600 × 1000 et 390 × 1000 px.

1. **Envoyé SAGE** : l’aide appartient au filtre **Origine**. Son bouton précédait le `<details>` dans `components/multifilter.html` et devenait donc un enfant direct de `.workspace-filter-fields`. Cette grille prévoit six filtres puis une recherche de trois parts : la pastille ajoutait une huitième cellule, s’étirait dans une colonne et poussait Recherche sur la ligne suivante.
2. **Validation métier** : le bouton avait seulement des dimensions minimales. Son `font-size:17px`, la hauteur de ligne héritée et son padding produisaient une hauteur réelle de 32,34 px au lieu des 28 px suggérés par le minimum. Le `legend` du montant grandissait avec lui, alors que celui de Statut BAP restait à 18,59 px : bandeau et champs se décalaient de **13,75 px**.

| Mesure à 1600 px | Avant | Après |
| --- | --- | --- |
| Enfants de la grille de filtres | 8, dont une pastille seule | 7, sans pastille seule |
| Bouton dans les filtres | 132,67 × 32,34 px | 24 × 24 px |
| Largeur Recherche | 132,66 px, deuxième ligne | 398 px, même ligne que les filtres |
| Hauteur du libellé Montant | 32,34 px | 18,59 px, comme Statut BAP |
| Décalage bandeaux/champs entre colonnes | 13,75 px | 0 px |

Sur écran étroit, le retour normal à une colonne est conservé ; la cellule autonome de la pastille disparaît également.

## Correction

- La pastille est intégrée au libellé du filtre dans son `summary`, dans la même cellule. Les textes d’aide sont conservés à l’identique.
- Le composant emploie un vrai bouton de 24 × 24 px et un cercle visuel de 18 px contenant un « i ». Ses dimensions sont fixes, son style est isolé des boutons génériques et ses marges verticales préservent la hauteur normale du libellé. Survol, focus et état ouvert se distinguent sans changement de dimensions. Le formulaire retrouve ainsi son alignement sans modifier sa grille ni imposer une hauteur artificielle aux deux colonnes.
- La fenêtre reprend le titre du champ, possède un bouton de fermeture discret et utilise la couche supérieure native `popover="manual"`. Elle échappe au rognage des tableaux et passe au-dessus des en-têtes fixes. Le positionnement choisit le dessous ou le dessus selon l’espace disponible, tient compte du viewport visible et limite la largeur/hauteur. Le texte peut défiler si nécessaire. Un repli par superposition dans `body` est conservé pour les navigateurs sans API Popover.
- Pendant un défilement, la fenêtre suit son ancre ; elle se ferme si la pastille sort du viewport ou de son conteneur défilant.
- L’activation est interceptée avant les gestionnaires des en-têtes et résumés : aucune ouverture du filtre adjacent, propagation de clic vers l’en-tête ou soumission du formulaire. Le contrôleur des multifiltres ignore explicitement les clics d’aide. La fermeture restitue le focus au bouton quand nécessaire, tout en préservant le focus d’un champ choisi par l’utilisateur.
- Le panneau général Aide conserve son contenu et son comportement.

## Fichiers modifiés

- `app-suivi-reconciliation/templates/help/tip.html` : icône et titre transmis à la fenêtre.
- `app-suivi-reconciliation/templates/components/multifilter.html` : rattachement au libellé.
- `app-suivi-reconciliation/static/css/contextual_help.css` : dimensions, états et fenêtre.
- `app-suivi-reconciliation/static/js/contextual_help.js` : superposition, ancrage et isolation des interactions.
- `app-suivi-reconciliation/static/js/multifilter.js` : exclusion des clics d’aide.
- `app-suivi-reconciliation/tests/check_info_tips_browser.py` : recette avec mesures et captures.
- Ce compte rendu.

## Vérifications réellement effectuées

- Mesures et captures avant puis après, aux mêmes largeurs. Les rectangles des filtres, bandeaux et champs sont comparés avant ouverture, pendant l’affichage et après fermeture : aucune variation.
- Sur ordinateur et mobile : ouverture au clic, au clavier (Espace), au toucher ; fermeture par la pastille, le bouton de fermeture, un clic extérieur et Échap ; retour du focus ; commentaire et recherche non enregistrés conservés ; aucune soumission.
- Multifiltre Origine : la pastille ne change pas l’état ouvert/fermé du menu ; le résumé reste activable et les cases actualisent correctement la sélection.
- Tableau Envoyé SAGE : pastille Règle moteur, défilement horizontal, géométrie des lignes et filtre de colonne adjacent vérifiés. Aucun tri n’est proposé par cet en-tête ; un écouteur témoin confirme que le clic d’aide ne lui est pas propagé.
- Fenêtre près du bord inférieur : placement au-dessus confirmé. Les limites du viewport et la présence réelle au-dessus des autres éléments sont vérifiées par géométrie et `elementFromPoint`.
- Contrôle rapide des pastilles du tableau de bord, des contrôles financiers, des incomplets, du Focus salaire À vérifier et des lignes générées : cercle carré, fenêtre visible et fermeture avec retour du focus.
- Recette existante `tests/check_contextual_help_browser.py` : **OK**, incluant le panneau Aide, les sous-onglets, la conservation de saisie et le remplacement AJAX des fiches.
- `manage.py check` : **OK**. Ruff sur le nouveau fichier Python et `git diff --check` : **OK**.
- Tests Django `test_contextual_help`, `test_column_filters`, `test_group_review`, `test_journey`, `test_salary_ux`, avec `config.import_test_settings` : **59 tests en 26,04 s, 56 réussis, 2 ignorés, 1 échec préexistant**. Il s’agit de `JourneyTests.test_replacement_preview_shows_old_and_new_and_keeps_history` (HTTP 200 au lieu de 302), reproduit avec les fichiers initiaux de HEAD ; journal `.work_app/info-tip-baseline.log`. Aucun changement métier n’a été apporté pour contourner cet échec.

La vérification navigateur principale s’exécute depuis la racine avec :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tests/check_info_tips_browser.py --phase after
```

## Captures et mesures

Les JSON de géométrie et captures complètes sont conservés dans les dossiers suivants :

- Avant : `.work_app/info-tips-before-zaq2639q/`.
- Après : `.work_app/info-tips-after-52b2b29y/`.
- Recette du panneau existant : `.work_app/help-browser-omofvyub/`.

### Filtres sur ordinateur

[Avant](../.work_app/info-tips-before-zaq2639q/filters-1600.png) · [Après](../.work_app/info-tips-after-52b2b29y/filters-1600.png)

### Validation métier sur ordinateur

[Avant](../.work_app/info-tips-before-zaq2639q/fields-1600.png) · [Après](../.work_app/info-tips-after-52b2b29y/fields-1600.png)

### Écran étroit et fenêtres

[Filtres avant](../.work_app/info-tips-before-zaq2639q/filters-390.png) · [Filtres après](../.work_app/info-tips-after-52b2b29y/filters-390.png) · [Fenêtre de montant près du bord inférieur](../.work_app/info-tips-after-52b2b29y/form-popup-390.png) · [Fenêtre dans le tableau défilant](../.work_app/info-tips-after-52b2b29y/table-popup-390.png)
