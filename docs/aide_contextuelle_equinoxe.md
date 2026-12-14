# Aide contextuelle Équinoxe

## Intégration

Un bouton Aide unique ouvre un panneau non modal, replié à chaque arrivée sur un écran. Les pastilles s’ouvrent au clic, au toucher et avec les commandes natives du clavier. Échap ferme d’abord la pastille, puis le panneau, et restitue le focus au déclencheur. Les fenêtres restent dans la zone visible ; le panneau défile si nécessaire. Les boutons sont de type `button` pour préserver les formulaires.

La sélection du contenu utilise l’état de navigation rendu par Django : `active_view`, `control_channel`, `salary_state`, les états `readonly`/`confirmed` et les actions métier. La fiche des incomplets transporte sa source d’aide dans son fragment HTML : le remplacement AJAX actualise le panneau, le replie et ferme les pastilles obsolètes. Le mode Correction utilise des consignes distinctes de la recherche.

Aucune règle métier, migration, dépendance ou requête réseau supplémentaire. Les nouveaux textes emploient les mécanismes de traduction Django. Aucune maquette PDF trouvée dans le dépôt.

## Écrans couverts et adaptations

- Tableau de bord : l’application n’affiche pas d’onglet « Synthèse » ; le panneau désigne le tableau de bord. Chaque carte possède sa pastille.
- Envoyé SAGE : panneau d’examen et pastille Règle moteur, y compris sans correspondance. Le filtre Date de création du BAP existe dans l’en-tête du tableau.
- Détail Envoyé SAGE : comparaison, correction justifiée, répartition collective ; texte adapté après confirmation et en lecture seule. La pastille d’affectation utilise les libellés existants : Sage affecté, Montant à affecter (€), Total à affecter et Part SAGE affectée.
- Comptabilisés incomplets : aide au niveau des projets, des lignes du projet et de la fiche. Pastille du filtre Traitement. Le parcours réel termine par « Confirmer définitivement le rapprochement » ; l’aperçu peut être actualisé après correction. Une correction seule n’est jamais présentée comme une association SAGE.
- Contrôles financiers : panneau et pastilles Origine / Écart consolidé. La description mentionne aussi le contrôle par groupe ODS/ODG, conformément au calcul réel.
- Focus salaire : introduction commune ; consignes distinctes À générer / À vérifier ; introduction seule dans Toutes et Lignes générées. Pastilles Contrepartie Atlas et Ligne générée.
- Cadrage comptable : panneau et pastille Données insuffisantes ; libellé réel « Sage retenu ».

## Unités des cartes

Tous les compteurs suivent le portefeuille autorisé et le département sélectionné.

| Carte | Mesure réelle |
| --- | --- |
| Projets | Projets actifs, y compris sans proposition. |
| Lignes Atlas | Lignes de revue visibles, avec proposition importée ; tous statuts BAP, dans la campagne courante lorsqu’elle existe. |
| Validées | Lignes Atlas dont la validation est à jour. |
| Refusées | Lignes Atlas dont le refus est à jour. |
| À examiner | Lignes Atlas en brouillon ou dont la décision n’est plus à jour. |
| Décisions à réexaminer | Lignes d’inventaire présentes dans la campagne courante, visées par un événement de réexamen non résolu ou une ancienne validation/un ancien refus devenu incompatible. |

## Fichiers

- Composant : `templates/help/{content,shell,tip}.html`, `reconciliation/templatetags/contextual_help.py`.
- Interactions et style : `static/js/contextual_help.js`, `static/css/contextual_help.css`.
- Intégration : `templates/base.html`, `templates/dashboard/index.html` ; templates reconciliation `reviews`, `inventory_detail_content`, `global_controls`, `accounting_list`, `salary_workspace`, `salary_generated` ; composants `kpi`, `multifilter`, `individual_review`, `group_review_panel`, `partial_candidates`, `manual_summary`.
- Documentation : `README.md` de l’application et ce compte rendu.
- Vérification : `reconciliation/test_contextual_help.py`, `tests/check_contextual_help_browser.py`.

## Vérifications exécutées

- `manage.py check` : OK.
- Compilation de tous les templates, sélection du contenu sur URL commune, états de détail et consignes des sous-onglets salaire : 5 tests OK, sans accès à la base.
- Tests ciblés dashboard, contextual_help, accounting_ux, salary_ux, group_review : 41 tests, OK, dont 2 ignorés.
- Recette Edge sur base synthétique isolée : OK en 1440 et 390 px ; ouverture au clavier et au toucher, Échap et retour du focus, pastilles, limites du viewport, navigation et sous-onglets, préservation des champs, filtrage AJAX, changement Recherche / Correction et remplacement du fragment de détail. Captures dans `.work_app/help-browser-e2f_o1dc/`.
- Premier passage élargi : 55 tests, 2 échecs et 2 erreurs, tous reproduits sans ces modifications : deux attentes du contrôle financier (URL de réinitialisation et nombre de requêtes) et deux confirmations des incomplets rejetées par la protection de l’historique. Journal de comparaison : `.work_app/help-baseline-tests.log`.
- Ruff sur les trois nouveaux fichiers Python : OK. Ruff global signale des défauts existants dans le dépôt ; journal `.work_app/help-full-lint.log`.
- Suite complète depuis le répertoire de l’application, avec `config.import_test_settings` : 847 tests en 436,814 s ; 18 échecs, 8 erreurs, 46 ignorés. Journal `.work_app/help-full-tests.log`. Les résultats concernent notamment des contraintes d’historique, des affectations partielles, des attentes de requêtes et des tests de migration/import SQLite. Les quatre anomalies du passage ciblé ont été reproduites sur HEAD ; l’origine préexistante des autres anomalies globales n’a pas été vérifiée individuellement. La suite globale ne peut donc pas être déclarée verte.

La recette navigateur vérifie le remplacement de fragment et la recherche sans enregistrer de décision réelle. Les validations de confirmation des incomplets restent limitées par les deux erreurs préexistantes décrites ci-dessus.
