# Correctif P0 — Maîtrise des affectations Atlas/SAGE

Recette du 24 décembre 2026, sur la branche courante. Aucun déploiement en production.

## Résultat

L’aperçu des Contrôles financiers permet maintenant de modifier les associations et les montants affectés lorsque plusieurs écritures SAGE ont été sélectionnées. La ventilation par ordre des identifiants reste uniquement une proposition initiale.

**17 tests ciblés réussis en 7,74 secondes**, auxquels s’ajoute une recette Edge avec confirmation réelle sur une petite base SQLite isolée, à 1 440 et 390 px.

**Aucun JSONL complet ni aucune donnée de production n’a été importé.** Les sept scénarios intercampagnes utilisent chacun deux fichiers synthétiques : **6 à 9 enregistrements JSONL par fichier, moins de 7 Ko**. Le véritable `import_bundle()` et les services natifs d’import, de reprise et de cadrage sont exécutés. Il ne s’agit pas d’une simulation de leurs résultats.

## Comportement livré

- Une seule écriture SAGE : parcours simple conservé, sans éditeur supplémentaire. Une ou plusieurs dépenses Atlas lui sont rattachées selon leurs montants retenus.
- Plusieurs écritures SAGE : dans la fenêtre d’aperçu, chaque dépense affiche son identifiant métier, son libellé et son montant retenu. L’utilisateur choisit les écritures et les montants, ajoute ou retire des affectations.
- Le catalogue SAGE affiche pièce, date, tiers, BAP, libellé, nature lorsqu’elle est disponible, montant source, montant disponible et solde après affectations.
- Les restes Atlas et les soldes SAGE évoluent pendant la saisie. Ces calculs visuels ne remplacent pas les contrôles décimaux du serveur.
- Le bouton « Vérifier les affectations » revalide et signe le plan final côté serveur. Le bouton devient ensuite « Confirmer le rapprochement ».
- Toute nouvelle modification impose une nouvelle vérification. Une confirmation envoyant des champs différents du plan signé est refusée.
- La confirmation transmet les associations signées aux services métier sans recalculer une autre ventilation.

Les champs ajoutés restent limités aux écritures sélectionnées depuis l’accordéon. Pour inclure une autre écriture du contrôle, il faut revenir à cette sélection et préparer un nouvel aperçu.

## Exemple avant / après

Sources Atlas A1 = 90 € et A2 = 210 €. L’utilisateur retient respectivement **100 € et 200 €**. Écritures SAGE S1 = 200 € et S2 = 100 €, toutes deux disponibles.

| Dépense | Ancienne ventilation imposée | Choix final désormais possible |
|---|---|---|
| A1 : 100 € | 100 € sur S1 | **100 € sur S2** |
| A2 : 200 € | 100 € sur S1 + 100 € sur S2 | **200 € sur S1** |

Les parts finales enregistrées correspondent exactement à la dernière colonne. Les sources Atlas restent 90 € et 210 € ; les corrections et les décisions sont enregistrées par les mécanismes existants.

Autres cas vérifiés :

- Trois dépenses retenues à **50 €, 80 € et 170 €** rattachées à une seule écriture SAGE, sans éditeur supplémentaire.
- Une dépense retenue à **−150 €**, répartie explicitement en **−50 € sur une écriture de −200 €** et **−100 € sur une écriture de −100 €**. Le rapprochement partiel conserve un solde de −150 € sur la première écriture.

## Contrôles réutilisés et protections

Les services du parcours autonome restent inchangés :

- `AllocationAmountField` et les vérifications existantes de parts signées, de précision et de disponibilité.
- `entry_balances()` pour les réservations manuelles, les validations et les écritures générées.
- `workflow_summary()` pour prévisualiser une correction et son rapprochement sans écriture.
- `confirm_workflow()` pour enregistrer correction et affectations de façon atomique, avec contrôle des versions, droits et idempotence.
- Le recalcul existant du cadrage et les modèles `ManualReconciliation`, `ManualAllocation`, `AtlasAdjustment` et les événements associés.

Le correctif ajoute dans le seul orchestrateur financier :

- Une vérification d’égalité exacte entre montant retenu et somme des affectations de chaque dépense.
- Une vérification du total partagé par écriture, pour éviter que plusieurs dépenses consomment ensemble plus que le disponible.
- Une sélection bornée aux dépenses et écritures de l’aperçu signé, du projet et du contrôle autorisés.
- Le refus des décisions existantes nécessitant une révision et des réexamens non résolus.
- La conservation de la date limite initiale de l’aperçu : une modification ne prolonge pas les 30 minutes.
- Une photographie du solde disponible et de l’identité d’enregistrement des écritures SAGE. Un changement impose un nouvel aperçu, même si le solde restant suffirait encore.

Le verrou de campagne et la transaction couvrent toute la confirmation. L’échec d’une affectation annule les corrections et affectations déjà exécutées dans ce lot. Le rejeu exact conserve les garanties d’idempotence des services existants.

## Recette fonctionnelle ciblée

Commande depuis la racine :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe tools/recette_ventilation_financiere.py
```

Le runner crée une base SQLite de test en mémoire, indépendante des connexions métier. Il sélectionne explicitement les deux nouvelles classes de tests et quatre scénarios existants utiles au correctif.

| Scénario | Résultat |
|---|---|
| Une dépense / une écriture ; trois dépenses / une écriture | Conforme aux montants saisis, sources conservées |
| Deux dépenses / deux écritures, associations croisées | Parts exactes enregistrées et rejeu sans doublon |
| Modification envoyée directement à la confirmation sans revalidation | Refus explicite |
| Une dépense / plusieurs écritures, montants négatifs et affectation partielle | Parts choisies et solde signés conservés |
| Somme Atlas incorrecte, signe incorrect, cible hors sélection | Refus sans enregistrement |
| Dépassement collectif d’une écriture | Refus sans enregistrement |
| Solde modifié entre aperçu et confirmation, même avec assez de disponible restant | Refus de l’aperçu obsolète |
| Échec forcé de la deuxième affectation après exécution de la première | Annulation de tout le lot, corrections comprises |
| Expiration de l’aperçu | Refus |
| Régressions ciblées : correction multiple, version obsolète, génération, ODS et permissions | Quatre tests existants réussis |

Les sept scénarios intercampagnes ci-dessous complètent ces vérifications pour un total de **17 tests**. Les premiers essais ont corrigé des fixtures incohérentes, notamment des preuves de proposition qui n’avaient pas été mises à jour après changement SAGE. Une découverte de tests trop large a été interrompue ; le runner final utilise une liste explicite. Aucun import de production n’a été lancé.

## Recette d’import et de reprise intercampagnes

Dans les six premiers scénarios, la campagne 1 enregistre **A1 → S2 : 100 €** et **A2 → S1 : 200 €**, avec un écart comptable initial nul. Chaque scénario construit sa propre campagne 2, par le pipeline natif.

| Campagne 2 | Résultat des associations et réexamens | Écart du projet après import |
|---|---|---:|
| Sources Atlas et SAGE inchangées | Les deux associations croisées et montants 100/200 sont conservés ; aucun réexamen | 0 € |
| Enregistrements Atlas/SAGE inversés et nouveaux identifiants internes | Même résultat ; aucune ventilation réintroduite selon les nouveaux identifiants | 0 € |
| Source A1 passe de 90 à 95 € | A1 à réexaminer, montant retenu courant 95 € ; A2 → S1 et sa correction à 200 € restent conservés | −100 € |
| S1 passe de 200 à 205 € | A2 à réexaminer, sans nouvelle affectation active ; A1 → S2 reste conservé | −205 € |
| S1 disparaît | A2 à réexaminer, sans nouvelle affectation active ; A1 → S2 reste conservé | 0 € |
| Une nouvelle S3 de 50 € apparaît sur la même pièce | A1 → S2 et A2 → S1 restent inchangés ; aucune part n’est affectée automatiquement à S3 | −50 € |
| Une véritable dépense Atlas de 200 € remplace une écriture générée | Contribution générée `REPLACED`, exclue du cadrage ; le JDD contient la dépense réelle et zéro ligne générée | Pas de double comptabilisation |

Un écart comptable nul, comme dans le scénario de disparition SAGE, ne lève pas le réexamen de la dépense concernée.

Pour les reprises sans changement, les tests comparent les parts par référence SAGE stable, les montants retenus, l’auteur et la date de validation. Ils vérifient également le changement effectif des identifiants internes. Pour chaque scénario, les événements historiques de la première campagne restent inchangés.

Le JDD retraité est réellement reconstruit en mémoire, sur quelques lignes, sans export volumineux. Ses comparaisons au cadrage doivent être `matched`, y compris quand une décision nécessite un réexamen. Les montants retenus en réexamen ne sont pas assimilés à des rapprochements confirmés.

Dans le scénario de remplacement d’une génération, le projet contient aussi une ligne témoin indépendante de 1 €. Le montant Atlas restitué et cadré reste **201 € avant/après**, et non 401 €. Le nombre de lignes générées restituées passe de **1 à 0**.

Les JSONL synthétiques utilisés et les résultats avant/après sont conservés dans `.work_app/ventilation-financiere/` : `unchanged`, `reordered`, `atlas-changed`, `sage-changed`, `sage-missing`, `sage-added`, `generated-takeover`. Les paires `*-1.jsonl` / `*-2.jsonl` permettent de constater directement leur faible volumétrie. Journal : `.work_app/ventilation-tests.log`.

## Recette visuelle

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe tools/check_ventilation_financiere_browser.py
```

**Réussie dans Edge**, sur un serveur local et une base SQLite synthétique distincte : ouverture de l’accordéon, montants 100/200, sélection de deux écritures, modification des associations croisées, ajout/retrait, nouvelle vérification obligatoire et confirmation effective. La fenêtre reste dans le viewport à 1 440 et 390 px.

- [Proposition initiale modifiable](ventilation-financiere/preview-proposition-1440.png)
- [Associations croisées vérifiées](ventilation-financiere/preview-crossed-1440.png)
- [Fenêtre mobile](ventilation-financiere/preview-crossed-390.png)

## Fichiers concernés

Sous `app-suivi-reconciliation/` :

| Fichier | Modification |
|---|---|
| `reconciliation/financial_actions.py` | Lecture et révision du plan signé, contrôles exacts et confirmation sans nouvelle ventilation |
| `reconciliation/financial_views.py` | Contexte de l’éditeur, action de revalidation et contrôle des champs avant confirmation |
| `templates/reconciliation/financial_confirmation.html` | Éditeur conditionnel, catalogue SAGE et étapes vérifier/confirmer |
| `static/js/financial_control.js` | Ajout/retrait, soldes visuels et invalidation de la confirmation après modification |
| `static/css/financial_control.css` | Présentation compacte et mobile des affectations |
| `reconciliation/test_financial_allocation.py` | Recette fonctionnelle et sept scénarios d’import synthétique |

À la racine : `tools/recette_ventilation_financiere.py`, `tools/check_ventilation_financiere_browser.py`, ce rapport et ses captures.

Aucun changement du parcours autonome Envoyé SAGE, des services ODS/génération, des règles de cadrage, d’export ou de reprise intercampagnes, ni des correctifs P0/P1 de ces mécanismes.

## Migrations, déploiement et limites

**Aucune migration Django nécessaire** : aucun modèle ni fichier de migration n’est modifié. Les migrations existantes sont seulement appliquées lors de la création des bases jetables de recette.

Après validation du correctif, le déploiement applicatif habituel devra inclure les templates et les fichiers statiques mis à jour. Aucun réimport complet, réparation des données ou recalcul global n’est nécessaire. **Aucun déploiement en production effectué.**

La recette vérifie la logique applicative et les imports sur SQLite isolé ; elle ne prétend pas constituer un test de concurrence PostgreSQL avec plusieurs processus. Le verrou et les transactions PostgreSQL existants restent utilisés par le code. L’obsolescence est vérifiée par une décision intercalée entre aperçu et confirmation.

Les modifications d’affectation sont possibles dans le catalogue SAGE sélectionné au départ. Les protections existantes peuvent toujours bloquer une correction ou une confirmation non autorisée ; ce correctif n’introduit aucune dérogation métier.
