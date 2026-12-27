# Recette P1 — UX de correction financière

Date : 27 décembre 2026. Branche existante conservée : `dev`. État Git initial propre.

## Verdict

**Prêt pour recette DEV**, avec deux erreurs préexistantes de fixtures documentées ci-dessous. Les sept tests UX passent, les 22 tests dédiés P0 passent dans la suite ciblée, et la vérification Edge passe sur cinq états à trois largeurs.

La passe finale PostgreSQL exécute **71 tests : 69 réussites, 2 erreurs préexistantes, aucune assertion en échec**. Aucune modification des règles P0, des calculs financiers ou des reprises intercampagnes. **Aucune migration Django nécessaire.**

## Modifications livrées

### Navigation

- Depuis une ligne ouverte par le contrôle, lien explicite « Retour au contrôle des montants ».
- Lorsque le contrôle provient du cadrage, second lien direct « Retour au cadrage comptable ». Le contrôle lui-même emploie aussi ce libellé de retour.
- Réutilisation des URL `return` déjà imbriquées : projet, exercice, type, filtres multiples, pagination du cadrage et paginations Atlas/SAGE du contrôle sont conservés sans reconstruire leur état.
- Les autres points d’entrée conservent leur retour et leur contexte. Aucun niveau de navigation supplémentaire imposé.
- Chaque niveau est validé par `safe_return` : routes locales autorisées seulement, hôtes/schémas externes et antislashs refusés. Le parcours des retours est borné à deux niveaux.

### Contrôle des montants

- Toutes les colonnes Atlas existantes restent présentes, notamment les charges SAGE source dans Atlas.
- Ajout de **« Atlas retenu »**, calculé par la fonction métier existante `retained_amount`, avec motif discret uniquement si la correction est active. Couverture de `AMOUNT`, `DUPLICATE` et `SIGN_ERROR`.
- Préchargement des relations utilisées pour éviter une requête supplémentaire par ligne ; pagination existante conservée.
- Largeur commune de 160 px pour les colonnes financières, alignement à droite, chiffres tabulaires, libellés d’en-tête pouvant revenir à la ligne. Les petits écrans utilisent le défilement horizontal interne des tableaux.
- Réutilisation du récapitulatif financier sous forme de composant placé avant les tableaux : montants Atlas retenu, SAGE et écart résiduel lus dans `AccountingGroup` déjà préparé. À défaut de ce snapshot, restitution du détail existant Comptabilisé / Envoyé confirmé / SAGE / écart. Aucun nouveau calcul de total ni somme des lignes paginées.

Le bloc inférieur « Résultat du matching » conserve les états, raisons et informations initiales d’import, sans répéter les montants du récapitulatif.

### Confirmation et erreurs

- Après correction ou annulation réussie : redirection POST/GET avec ancre explicite `#inventory-heading`, remplaçant un éventuel `#correct` ou `#search`.
- Réutilisation du mécanisme de focus/défilement existant ; après succès, focus sur le titre et retour à `scrollY = 0`.
- Badge **« Corrigée »** issu du composant `decision.html`, avec coche et présentation existante. Il reflète une correction active, distincte du badge de validation de rapprochement.
- Message explicite : « Correction financière · ne vaut pas validation d’un rapprochement. »
- Après annulation, disparition du badge « Corrigée » et du motif actif dans le tableau ; montant retenu issu à nouveau des mécanismes existants.
- Après erreur, conservation des champs du formulaire lié, maintien du panneau de correction ouvert, alerte près du formulaire et focus/défilement vers cette alerte.
- Les corrections indépendantes des Comptabilisés incomplets bénéficient aussi de la confirmation et du retour en haut via la réponse partielle existante ; elles ne sont pas assimilées à une validation.

## Fichiers concernés

Chemins sous `app-suivi-reconciliation/`, sauf ce rapport.

| Fichier | Rôle |
|---|---|
| `reconciliation/inventory_navigation.py` | Deux niveaux de retour sécurisés et redirection après correction/annulation. |
| `reconciliation/business_views.py` | Messages de résultat, contexte de navigation, état visuel de correction, indicateur de succès dans la réponse partielle. |
| `reconciliation/global_views.py` | Montant retenu de chaque ligne, relations préchargées et contexte de retour. |
| `templates/reconciliation/inventory_detail_content.html` | Liens de retour, badge et messages distincts de la validation, alerte locale. |
| `templates/reconciliation/global_control_detail.html` | Retour au cadrage et placement du récapitulatif. |
| `templates/components/atlas_control_lines.html` | Source conservée, nouvelle colonne retenue et motif actif. |
| `templates/components/sage_control_lines.html` | Classe commune de présentation financière. |
| `templates/components/control_amounts.html` | Récapitulatif des montants déjà disponibles. |
| `templates/components/correction_error.html` | Alerte accessible près du formulaire. |
| `templates/components/incomplete_correction.html` | Réutilisation de cette alerte. |
| `static/css/workspace.css` | Alignements, largeurs financières et liens de retour. |
| `static/js/partial-allocation.js` | Réutilisation du défilement de succès ; focus sur l’erreur de correction. |
| `static/js/incomplete_workflow.js` | Retour en haut après correction dans le parcours partiel existant. |
| `reconciliation/test_financial_correction_ux.py` | Sept tests ciblés et export facultatif des pages de fixtures. |
| `tools/check_financial_correction_browser.py` | Vérification Edge/CDP réutilisant le navigateur des outils existants, sans nouvelle dépendance. |

Les fichiers `business.py`, `business_carry.py`, `sign_error.py`, `models.py` et les migrations ne présentent aucune modification dans le diff de cette livraison.

## Recette exécutée

### PostgreSQL et contrôles Django

Utilisation du lanceur existant `tools/run_sign_error_checks.py`, du conteneur PostgreSQL local existant et de bases de test jetables. Aucune lecture ou correction de campagne réelle nécessaire.

Dans les commandes ci-dessous, `P` désigne exactement :

```text
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tools/run_sign_error_checks.py
```

Pour exporter les pages synthétiques, variable de processus utilisée :

```powershell
$env:P1_UX_SNAPSHOTS = Join-Path (Get-Location) '.work_app/p1-financial-correction'
```

| Commande après P | Résultat |
|---|---|
| `test reconciliation.test_financial_correction_ux reconciliation.test_sign_error reconciliation.test_navigation_ux reconciliation.test_accounting_ux reconciliation.test_volet_a reconciliation.test_incomplete_v2 --noinput --verbosity 1` | Première passe : 71 tests, 68 OK, une assertion de libellé de retour manquant et deux erreurs de fixtures. Journal `.work_app/p1-ux-tests.log`. |
| `test reconciliation.test_financial_correction_ux --noinput --verbosity 2` | Après correction du libellé/lien : **7 tests OK**. Journal `.work_app/p1-ux-targeted.log`. |
| `test --baseline reconciliation.test_navigation_ux.AssignmentAndIncompleteNextTests.test_exact_entry_current_confirmation_and_constant_batch_queries reconciliation.test_incomplete_v2.IncompleteV2Tests.test_multiple_controls_still_count_one_inventory_line --noinput --verbosity 2` | Les deux erreurs se reproduisent avec le chargeur HEAD du lanceur. Journal `.work_app/p1-ux-baseline.log`. |
| `test reconciliation.test_financial_correction_ux reconciliation.test_sign_error reconciliation.test_navigation_ux reconciliation.test_accounting_ux reconciliation.test_volet_a reconciliation.test_incomplete_v2 --noinput --verbosity 1` | Passe finale : **69 réussites sur 71**, seulement les deux erreurs connues. Journal `.work_app/p1-ux-final.log`. |
| `test reconciliation.test_financial_correction_ux.FinancialCorrectionUXTests.test_failed_correction_preserves_fields_and_focus_target --noinput --verbosity 1` | **1 test OK**, complété ensuite pour vérifier explicitement les erreurs des deux motifs AMOUNT et SIGN_ERROR. Journal `.work_app/p1-ux-errors.log`. |
| `check` | Aucun problème Django. |
| `makemigrations --check --dry-run` | `No changes detected`. |

`git diff --check` a également réussi.

### Scénarios couverts

- Cadrage projet → lien réel « Voir le contrôle » → lien de ligne Atlas → correction → retour direct au cadrage ou au contrôle.
- Conservation du type ETR, des filtres du cadrage, du projet/exercice dans le contexte et des paramètres imbriqués de pagination ; conservation des opérateurs et valeurs des filtres financiers Atlas/SAGE.
- Montants source et retenu affichés avant/après les trois motifs et après leur annulation. Aucun INSERT/UPDATE/DELETE sur les tables métier lors de la consultation du contrôle.
- Aucune association ni allocation implicite ; badge de correction séparé d’une validation.
- Champs liés conservés sur erreur, panneau correct actif, alerte accessible présente.
- Refus des retours externes directs et imbriqués ; autres menus conservés.
- Confirmation partielle sur ligne incomplète sans validation implicite.
- Les 22 tests P0, dont concurrence PostgreSQL, export et reprise intercampagnes, passent dans la suite finale.

### Deux erreurs préexistantes

| Test | Cause reproduite |
|---|---|
| `AssignmentAndIncompleteNextTests.test_exact_entry_current_confirmation_and_constant_batch_queries` | `DataError: value too long for type character varying(64)` lors de la construction de fixture. |
| `IncompleteV2Tests.test_multiple_controls_still_count_one_inventory_line` | La fixture tente de confirmer une écriture de montant zéro, refusée par le contrôle existant des allocations signées. |

Ces erreurs surviennent hors des parties UX modifiées et se reproduisent avec les modules de référence chargés par le lanceur. Aucune longueur de modèle ni règle d’allocation n’a été assouplie. La suite de 71 tests n’est pas déclarée intégralement verte.

### Navigateur réel Edge

Commande finale :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tools/check_financial_correction_browser.py .work_app/p1-financial-correction > .work_app/p1-ux-browser.log
```

**Résultat : cinq états OK à 390, 1024 et 1440 px**, soit quinze captures :

- `before` : passage interactif AMOUNT ↔ SIGN_ERROR, montant calculé non modifiable et commentaire requis seulement pour SIGN_ERROR.
- `corrected` : ancien hash remplacé visuellement par le retour en haut, focus sur le titre, badge Corrigée présent, absence de badge de rapprochement validé.
- `cancelled` : retour en haut et disparition du badge de correction.
- `error` : panneau de correction visible malgré un hash de recherche, focus sur l’alerte dans le viewport, commentaire et montant AMOUNT saisis conservés.
- `control` : largeurs et alignements identiques des trois colonnes financières, sans débordement horizontal de la page ; défilement interne des tableaux sur petit écran.

Les captures sont dans `.work_app/p1-financial-correction/`. Les vues `corrected-390.png` et `control-1440.png` ont aussi été inspectées visuellement pendant la recette.

Le navigateur ouvre les HTML réellement rendus par les fixtures avec les ressources statiques locales. Les POST et la navigation serveur sont vérifiés par le client Django ; **aucun POST navigateur sur une application réelle** n’a été effectué. Cette distinction évite de présenter cette recette comme une validation sur un environnement partagé.

Les premiers essais du contrôle navigateur ont nécessité de corriger le chemin statique des snapshots, puis d’attendre la transition existante du menu lors des changements de largeur. La commande finale réussit sans installer Playwright/Selenium ni modifier cette transition applicative.

## Migration, limites et passation

**Pas de migration Django ni de migration de données** : aucun modèle ou schéma modifié, cohérence vérifiée par `makemigrations --check --dry-run`.

La recette sur une application DEV connectée reste à faire avant un déploiement. Elle doit notamment confirmer la navigation avec le proxy et les ressources statiques de cet environnement. Les deux erreurs de fixtures ci-dessus restent à traiter séparément.

Aucun import complet, aucune reconstruction de campagne réelle, aucun déploiement, aucune correction de données réelles et aucune installation de dépendance. Aucun commit, push ou changement de branche. Les modifications et ce rapport restent dans l’arbre de travail sur `dev`.

Mission arrêtée à la remise de ce rapport.
