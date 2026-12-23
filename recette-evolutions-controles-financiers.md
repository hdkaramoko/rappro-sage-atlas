# Recette — évolutions des contrôles financiers

## Analyse de l’existant

- La fiche `global_control_detail` présentait les inventaires Atlas/SAGE et le résultat courant. Le lien Envoyé SAGE quittait la fiche.
- Les services `confirm_workflow`, `correct_inventory` et `confirm_inventory_link` portent déjà les corrections justifiées, les parts signées, les versions, les conflits, l’audit et la reprise intercampagnes.
- La génération ODS repose sur `SalaryAssessment`, `SalaryPreview`, `GeneratedSalaryLine`, `SalaryContribution` et `SalaryEvent`. Ces structures sont réutilisables pour d’autres pièces sans migration.
- Le cadrage et le JDD retraité consomment les contributions générées. Le résultat brut du matching n’inclut pas ces contributions : il reste une preuve source distincte du cadrage.

## Changements réalisés

### Rapprochement intégré

Accordéon fermé par défaut, chargé à l’ouverture. Recherche BAP/tiers/libellé, filtre tiers, pagination serveur de 25 dépenses. Les sélections Atlas et leurs montants sont conservés entre les pages ; les montants sources restent visibles et inchangés.

L’utilisateur choisit les dépenses et les écritures SAGE de la pièce. Une répartition déterministe des parts disponibles, dans l’ordre des lignes, est présentée avant confirmation. Le montant de chaque dépense peut être différent. La justification sert également à justifier les éventuelles corrections.

La confirmation réutilise le workflow existant pour chaque dépense, dans une transaction commune. Une erreur sur une dépense annule aussi les corrections et rapprochements précédents du lot. Les versions, les UUID dérivées et un aperçu signé protègent la fraîcheur et les répétitions. Les décisions déjà établies ne sont pas remplacées implicitement.

### Génération depuis une pièce

La nouvelle fenêtre reste limitée au contrôle, au projet et à la campagne consultés. Elle expose les dates, tiers, références BAP, libellés, natures disponibles et montants. Sélection individuelle ou de toutes les lignes éligibles de la pièce ; une ligne générée par ligne SAGE sélectionnée.

Lorsqu’un contrôle ODS/ODG regroupe plusieurs numéros de pièce, un sélecteur permet de consulter une seule pièce à la fois. Le serveur refuse toute génération mélangeant plusieurs numéros de pièce, même s’ils appartiennent au même contrôle.

Le diagnostic ODS est mutualisé : il peut évaluer la pièce demandée, sans préparer toutes les pièces non ODS du projet. Les consultations sont sans écriture métier. Les lignes réservées, déjà rapprochées ou générées sont exclues. Une correspondance Atlas plausible exige son examen et une confirmation explicite ; l’absence de validation n’est pas assimilée à une absence dans Atlas.

Les transactions, le verrou campagne, la sérialisation SQLite, l’unicité conditionnelle par référence SAGE, l’expiration et le rejeu des aperçus restent ceux de la génération ODS. Les exports utilisent les contributions existantes, sans nouvelle agrégation ni écriture dans Atlas.

Les montants, résultats financiers et tableaux sont actualisés sur place après action, en conservant l’URL, les filtres et la position. Les contributions générées sont visibles avec leur historique et leur annulation. Leurs montants complètent la présentation du résultat financier et les filtres d’état, sans modifier la preuve brute du matching utilisée pour les diagnostics.

## Reprise et prévention des doublons

La reprise existante est conservée : source identique reprise, source disparue suspendue, source SAGE modifiée signalée à réexaminer, correspondance Atlas établie remplaçant la contribution générée.

Une protection supplémentaire est nécessaire pour les générations financières hors ODS : si de nouveaux candidats Atlas apparaissent, alors que le groupe reste en écart, conserver simultanément la génération et ces nouvelles sources pourrait compter deux fois la dépense. Dans ce cas, la contribution générée est **suspendue**, avec un motif explicite. La comparaison porte sur les caractéristiques métier des candidats, et non sur leurs identifiants de campagne. Un nouvel examen via la fiche de l’écriture permet d’appliquer les actions existantes. Cette règle est limitée aux générations hors ODS ; le comportement ODS est conservé.

Une génération active réserve également sa référence contre un rapprochement manuel ultérieur. Il faut d’abord annuler la génération pour confirmer une affectation manuelle sur cette référence.

## Exemples vérifiés

| Situation | Avant | Après |
| --- | --- | --- |
| Pièce SAGE avec lignes de 100 € et 50 €, aucun Atlas | Atlas 0 €, SAGE 150 €, écart −150 € | Deux lignes générées, Atlas retenu 150 €, écart 0 € ; deux lignes dans le JDD |
| Deux Envoyé SAGE sources de 90 € et 80 €, montants retenus 100 € et 50 € | Aucun montant confirmé sur la pièce SAGE de 150 € | Parts confirmées de 100 € et 50 €, sources inchangées ; rejeu sans doublon |
| Pièce partielle : première ligne SAGE de 100 € déjà rapprochée, seconde de 50 € disponible | Reste 50 € à traiter | Seule la ligne de 50 € est générée ; cadrage équilibré |
| Génération de 100 €, puis vraie source Atlas de 100 € | Contribution générée active | Contribution remplacée ; Atlas total 100 €, jamais 200 € |
| Génération de 100 €, puis nouveau candidat Atlas de 40 €, groupe encore en écart | Risque de total artificiel de 140 € | Génération suspendue ; Atlas retenu 40 €, réexamen demandé |
| Deux dépenses à rapprocher ; seconde modifiée après aperçu | Aperçu devenu périmé | Refus ; aucune correction ni affectation de la première dépense conservée |

## Fichiers et services concernés

- `reconciliation/financial_actions.py` : préparation et confirmation atomique du lot.
- `reconciliation/financial_views.py` : fragments différés et actions limitées à la pièce.
- `reconciliation/global_views.py` : résultat financier enrichi, affichage des contributions et filtres d’état.
- `reconciliation/salary_assessment.py` : diagnostic mutualisé et reprise des contributions financières.
- `reconciliation/salary_actions.py` : confirmation explicite des cas à examiner, revalidation de la pièce.
- `reconciliation/salary_views.py` : maintien du périmètre ODS des listes existantes.
- `reconciliation/partial_allocation.py` : réservation des références déjà générées.
- `reconciliation/urls.py` : point d’entrée des actions financières.
- `templates/reconciliation/global_control_detail.html`, `financial_panel.html`, `financial_confirmation.html`, `financial_generated.html` : interface intégrée ; `salary_detail.html` adapte le titre et le retour pour une écriture hors ODS.
- `static/js/financial_control.js`, `static/css/financial_control.css` : interactions et fenêtre de confirmation.
- `reconciliation/test_financial_actions.py` : tests sur petites pièces synthétiques.

Les chemins ci-dessus sont relatifs à `app-suivi-reconciliation/`.

## Validation

25 tests Django ciblés passent sur SQLite isolé en environ 25 secondes : nouveaux parcours financiers, génération ODS existante, conflits, permissions, campagne close, reprise et reconstruction du JDD. Aucune campagne réelle, aucun import ni export volumineux.

Commande :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py test reconciliation.test_financial_actions reconciliation.test_salary_focus reconciliation.test_salary_evolutions reconciliation.test_corrected_jdd.SalaryReconstitutionTests --settings=config.import_test_settings --noinput --verbosity=1
```

`git diff --check` ne signale pas d’erreur. Les chemins transactionnels reposent sur les mécanismes PostgreSQL/SQLite existants ; aucune exécution PostgreSQL avec deux connexions concurrentes n’a été réalisée dans cette recette.

Un contrôle Edge sans interface visible, sur page synthétique locale et sans connexion métier, valide aussi le chargement différé, la conservation de la précision source, la confirmation, l’actualisation et la sélection de génération. Script de recette local : `.work_app/check_financial_browser.py`.

Après l’ajout de la restriction à un seul numéro de pièce dans les contrôles ODS/ODG, les 7 tests financiers passent à nouveau en environ 7 secondes.

## Limites et déploiement

- Les informations descriptives non transportées par les inventaires ne sont pas inventées ; les conventions de reconstruction ODS du JDD sont réutilisées.
- Les dépenses se rapprochent par lots de cent maximum, conformément aux limites existantes d’affectation SAGE.
- L’aperçu présente la ventilation proposée : il ne remplace pas l’examen métier des dépenses et des candidats plausibles.
- Le diagnostic complet est calculé à l’ouverture de la génération, au périmètre projet ; les dépenses de l’accordéon sont paginées en base.
- Aucune migration Django ni modification de données sources nécessaire. Aucun recalcul global imposé à l’installation.
- Déployer les fichiers applicatifs et collecter les fichiers statiques selon la procédure existante, puis redémarrer les processus applicatifs. Vérifier une pièce pilote en préproduction.
- Aucun déploiement en production effectué.
