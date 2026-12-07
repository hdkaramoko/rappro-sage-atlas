# Refonte de l'interface de validation des rapprochements

> Document de recette de la phase de simulation. Le
> [lot 1 de persistance](lot1-correction-envoye-sage-persistance.md) remplace
> désormais les restrictions de validation décrites ici : montants et
> justifications sont transmis et enregistrés avec les rapprochements.

## Périmètre livré

La page de détail dispose d'un espace de décision pleine largeur et de deux
modes exclusifs : validation du groupe et validation individuelle. Les services
de validation, de correction, de révision, de réservation, de cadrage et
d'agrégation sont inchangés. Aucun modèle, migration ou contrat de soumission
des décisions n'a été modifié.

Les corrections Atlas proposées sont uniquement des simulations locales.
Elles n'alimentent ni les décisions, ni les montants retenus, ni les exports.
L'[analyse de leur future prise en charge backend](analyse-correction-atlas-validation.md)
est séparée de cette livraison et ne vaut pas décision de mise en œuvre.

## Audit et choix ergonomiques

L'ancien tableau collectif partageait une colonne étroite avec le formulaire
individuel. Les deux formulaires étaient affichés successivement. Les sélecteurs
natifs multiples avaient leur propre défilement, exigeaient Ctrl/Cmd et rendaient
les écritures difficiles à identifier. La synthèse répétait des paragraphes
financiers et les corrections métier nécessitaient un autre écran.

La nouvelle organisation suit cet ordre : identification de la ligne, données
Atlas et synthèse côte à côte sur grand écran, justificatifs repliables,
décision pleine largeur, historique repliable. La répartition répétée a été
remplacée par le tableau de décision et une synthèse compacte. Les statuts,
avertissements métier, preuves et fonctionnalités de révision restent accessibles.

Les cartes, couleurs, badges, boutons, tables, champs, éléments `details` et
conventions de sélection à cases à cocher proviennent des composants existants.
Aucune bibliothèque frontend n'a été ajoutée. Les listes natives de la partie
collective sont remplacées visuellement par des listes déroulantes à cases à
cocher, avec les mêmes références envoyées au serveur.

## Nouveau parcours

Un groupe éligible s'ouvre en mode collectif ; un groupe partiellement validé
ne propose que les lignes restantes. Une ligne isolée ou un groupe non éligible
s'ouvre en individuel. Une erreur de formulaire individuel maintient ce mode.
Le changement de mode masque les panneaux sans reconstruire les formulaires :
affectations, montants proposés, champs métier et commentaires restent en mémoire.

La synthèse sépare les montants source/actuel/Sage, l'écart global, les nombres
de lignes et d'écritures, la disponibilité Sage et la progression des validations.
L'état des affectations individuelles apparaît séparément dans l'espace de décision.
L'équilibre global ne donne jamais à lui seul un statut « affectations cohérentes ».

Le tableau comprend Atlas initial, Atlas retenu proposé, écritures attribuées,
Sage affecté et écart Sage moins Atlas proposé. Il distingue les lignes validées,
les montants simulés et les écarts hors tolérance. Les totaux portent sur tout
le groupe, même lorsque seules 25 lignes sont visibles. En petit écran, seul
le tableau défile horizontalement ; sa zone de défilement contient aussi les
entêtes et totaux fixes.

Les listes déroulantes affichent les affectations fermées et les détails des
écritures ouvertes : pièce, lignes comptable/analytique, date, tiers, libellé et
montant. Elles distinguent disponibilité, attribution à une autre ligne du
brouillon et indisponibilité persistée. Recherche locale et pagination de
40 options évitent de charger des milliers de cases simultanément, sans retirer
l'accès aux candidats suivants. La recherche globale et les boutons de retrait
par ligne ont disparu. La désélection se fait directement dans la liste.

La permutation de deux affectations compatibles exige une confirmation explicite.
Les affectations multiples restent possibles et les doublons sont signalés.
Les menus disposent d'un état `aria-expanded`, de contrôles étiquetés, d'une
fermeture par Échap et d'un positionnement adapté à la largeur de l'écran.
Les onglets sont utilisables au clavier (flèches, Début, Fin).

## Simulation Atlas et protection de la validation

Le montant proposé est initialisé depuis `retained_amount`, donc depuis une
correction active lorsqu'elle existe. Le montant initial demeure distinct.
Seules les lignes Envoyé SAGE modifiables peuvent simuler une correction ;
les lignes validées et doublons exclus sont protégés.

Saisie et calculs acceptent les montants signés, nuls et décimaux ainsi que la
virgule française. Le calcul utilise des entiers à neuf décimales et l'affichage
au centime avec arrondi pair, sans somme en virgule flottante. Les indicateurs
simulés sont identifiés, y compris si une correction modifie le total du groupe.

« Aligner les montants proposés sur Sage » n'agit que sur les lignes modifiables
dont les références sont disponibles, complètes et sans doublon. Cette action
est explicite et réversible. « Restaurer les montants actuels » ne modifie pas
les affectations. « Restaurer la proposition initiale » ne touche pas aux montants.
Chaque montant possède également son propre retour à la valeur actuelle.

Les champs proposés n'ont aucun attribut `name` et ne figurent pas dans
`FormData`. Ils restent désactivés tant que les gardes JavaScript ne sont pas
installés. Aucune requête, stockage local ou sauvegarde de simulation n'est ajouté.

Toute proposition différente du montant actuel, y compris dans le mode masqué,
suspend l'enregistrement de décisions et affiche un message explicite. Le garde
est appliqué aux boutons et à la soumission du formulaire, en phase de capture.
La restauration rétablit les actions sous réserve de la validité des affectations
et des contrôles backend existants. Un garde annulant la soumission n'active pas
le mécanisme général de désactivation des boutons.

Les formulaires de révision existants restent indépendants. Les contrôles
financiers du serveur s'appliquent aux montants effectivement enregistrés ;
aucune simulation n'autorise leur contournement.

## Fichiers principaux

- `reconciliation/review_workspace.py` : données de présentation en lecture seule,
  montants actuels, protection des lignes et synthèse ; branchement dans `review_views.py`.
- `templates/reconciliation/review_detail.html` et composants `group_summary`,
  `group_review_panel`, `individual_review`, `atlas_simulation` : nouvelle composition.
- `static/css/review-workspace.css` : disposition, tableau, menus et adaptations écran.
- `static/js/review-money.js`, `review-workspace.js`, `group-review.js` : calcul local,
  garde des simulations, modes, listes et affectations ; `app.js` respecte les
  soumissions déjà annulées.
- `test_review_workspace.py` : tests de présentation, montants préexistants,
  protection des validations, absence de persistance et maintien des contrats.
- Les assertions de `test_review.py` et `test_volet_a.py` ciblent désormais les
  justificatifs repliables, en conservant la vérification des preuves BAP Sage.
- `tools/render_group_review.py`, `check_group_review_browser.py`,
  `review_workspace_checks.js` : recette hors ligne sur données fictives.

## Recette du 5 décembre 2026

- 99 tests PostgreSQL réussis : interface, groupes, parcours, corrections et cadrage,
  y compris la concurrence et le rejeu de la validation collective.
- 29 tests SQLite réussis sur les formulaires individuels, les preuves Sage et
  la nouvelle interface ; les 8 tests spécifiques de présentation passent également seuls.
- 306 assertions navigateur sur neuf cas : 1, 2, 3, 30 et 120 lignes, groupe partiel,
  correction préexistante, montants négatifs, nuls et exemple des écarts de ±700 €.
- 27 vérifications de largeur à 390, 1024 et 1440 px, avec contrôle du menu ouvert.
- Suite globale SQLite exécutée : 690 tests. Deux assertions liées à l'ancien
  titre des justificatifs ont été mises à jour et validées dans les 29 tests ciblés.
  Les deux anomalies backend déjà documentées subsistent : migration historique
  interrogeant `odg_rule` et attente d'une politique d'exclusion vide alors que
  la configuration exclut `CLO`. Elles ne sont pas modifiées par cette refonte.
- Aucune migration détectée ; vérification Ruff des nouveaux modules et
  `git diff --check` effectuées.

Commandes de recette depuis la racine :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py test reconciliation.test_review_workspace --settings=config.import_test_settings --noinput
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tools/render_group_review.py --suite
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tools/check_group_review_browser.py .work_app/group-review-preview.html --suite
```

Le rendu utilise une base SQLite en mémoire, annule chaque scénario et ne touche
aucune base métier. Les captures détaillées des neuf cas sont dans `.work_app/`.

## Captures avant/après

[Avant, desktop](assets/validation-interface/avant-desktop.png) ·
[Après, desktop](assets/validation-interface/apres-desktop.png) ·
[Avant, mobile](assets/validation-interface/avant-mobile.png) ·
[Après, mobile](assets/validation-interface/apres-mobile.png)

## Points restant à arbitrer

La simulation n'est ni conservée après rechargement ni appliquée par le backend.
Une future correction effective doit faire l'objet de l'analyse séparée, notamment
sur la précision des montants et la transaction commune correction/validation.
Les listes ont été testées dans Edge ; une recette sur les autres navigateurs
utilisés par les équipes et avec un lecteur d'écran reste à prévoir.
