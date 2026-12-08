# Comptabilisés incomplets corrigés à zéro

Évolution réalisée sur `dev-feature-mise-a-zero`, sans déploiement.

## Comportement

Une correction active de motif `AMOUNT`, de montant explicitement égal à zéro et accompagnée d'un commentaire peut traiter une ligne Comptabilisée incomplète sans correspondance Sage connue. Le détail affiche uniquement le badge vert **✓ Traité**, au-dessus du contenu, avec le style `badge success`. Le diagnostic source reste visible et la correction reste révisable par le formulaire existant.

Le montant retenu est déjà fourni par `retained_amount()` à partir d'`AtlasAdjustment`. Le cadrage accepte désormais ce zéro explicite malgré le montant Sage source absent. Le traitement ne lève aucun autre blocage : une autre ligne incomplète dans le même contrôle conserve l'insuffisance ; un autre écart Sage conserve le projet Non cadré. Un zéro source, une valeur absente présentée comme zéro ou une exclusion DUPLICATE ne produisent pas ce badge.

Aucune écriture Sage, affectation, validation ou nouvelle décision de revue n'est créée. Les sources et l'historique de correction ne sont pas modifiés. Les informations sources manquantes restent manquantes dans les totaux initiaux : le zéro porte sur le montant retenu.

## Parcours et reprise

Le formulaire existant appelle `correct_inventory()`, qui valide et enregistre la correction, puis appelle `_finish()` et `recalculate()`. Ce dernier actualise déjà les synthèses de cadrage préparées des projets touchés. L'interface de correction progressive renvoie le détail complet après succès : le badge apparaît sans confirmation de rapprochement supplémentaire.

`zero_incomplete.py` fournit la décision commune au badge et au cadrage. La correspondance Sage est vérifiée à partir des clés de contrôle existantes et des véritables références candidates des propositions moteur photographiées dans `CampaignGroup` / `CampaignReview`. Ces références sont recoupées avec les écritures Sage éligibles de la campagne. Une proposition ambiguë suffit à demander une revue ; aucune nouvelle heuristique par libellé, tiers ou montant n'est ajoutée.

Les Comptabilisés incomplets utilisent principalement `_carry_legacy_actions()` ; les réapparitions historiques peuvent aussi passer par `carry_decisions()`. Les deux circuits contrôlent en lot les correspondances après disponibilité des inventaires et propositions de la nouvelle campagne. Si Sage apparaît, la correction zéro n'est pas restaurée, un événement `CARRY_PENDING` rend la ligne À revoir et la correction antérieure reste consultable. En l'absence de correspondance, les règles existantes d'identité, de contenu source et de droits restent nécessaires à la reprise. Aucun contrôle de recherche par ligne n'est ajouté au lot d'import.

## Anciennes corrections et migration

**Aucune migration de schéma nécessaire.** La décision utilise les modèles existants et reconnaît les anciennes corrections immédiatement dans le détail, sans nouvelle saisie.

Pour les anciens agrégats, le JSON de calcul porte désormais `zero_incomplete_version: 1`. À la première consultation du cadrage ou du détail projet, seuls les projets déjà préparés, autorisés et contenant une ancienne correction zéro sont recalculés. Les lectures suivantes conservent les projections existantes. Cette actualisation peut donc écrire les seuls agrégats de cadrage pendant la première consultation ; elle ne change pas les données sources ni les décisions. La commande existante `prepare_accounting` permet également une préparation explicite.

## Recette

La ligne locale `1754921` du projet `22SSE0C103` est présente avec des charges projet source de −4 800,75 €, sans montant Sage, pièce ni date. La base locale consultée ne contient toutefois pas la correction zéro annoncée dans le prompt. Le cas est donc reproduit avec cette identité et ce montant dans la base de test, sans modifier la campagne locale.

Treize tests spécifiques couvrent : zéro source sans correction, correction explicite, formulaire réel et réponse progressive, ancienne correction avec ancien cadrage pré-calculé, révision, retrait, autre écart bloquant, autre incomplet dans le même contrôle, correspondance Sage existante, reprise sans changement, apparition d'un candidat moteur, changement de source, droits et lectures groupées. Le cas `1754921` est aussi reproduit explicitement.

Commande des vérifications de régression :

```powershell
cd app-suivi-reconciliation
.venv/Scripts/python.exe manage.py test reconciliation.test_zero_incomplete reconciliation.test_incomplete_accounting reconciliation.test_incomplete_workflow reconciliation.test_intercampaign reconciliation.test_accounting reconciliation.test_accounting_ux reconciliation.test_accounting_totals reconciliation.test_business imports_app.test_resumable --noinput
```

Résultat : **155 tests, 133 réussis et 22 ignorés**, ces derniers exigeant un PostgreSQL réel. Les scénarios locaux d'import résumable passent. Ruff passe sur les deux nouveaux modules ; `makemigrations --check --dry-run` ne détecte aucune migration. Le test de performance existant du cadrage passe avec 120 projets et 12 000 groupes, sans charger leurs inventaires dans le parcours courant. La navigation dans un navigateur n'a pas été rejouée pour cette évolution ; le rendu HTML, le formulaire HTTP et les réponses progressives sont vérifiés par les tests Django.

## Fichiers

- `reconciliation/zero_incomplete.py` : décision commune et actualisation des anciennes projections.
- `reconciliation/accounting.py` : effet ciblé sur le cadrage, marqueur de version.
- `reconciliation/accounting_views.py` : actualisation autorisée des anciennes synthèses aux deux points d'entrée.
- `reconciliation/business_views.py` et `templates/reconciliation/inventory_detail_content.html` : badge dérivé de la même décision.
- `reconciliation/business_carry.py` et `reconciliation/intercampaign.py` : reprise conditionnée aux correspondances de la nouvelle campagne.
- `reconciliation/test_zero_incomplete.py` : recette ciblée et régressions.

Les chemins ci-dessus sont relatifs à `app-suivi-reconciliation/`.
