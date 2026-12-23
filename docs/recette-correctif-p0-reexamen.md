# Recette du correctif P0 de réexamen

Correctif implémenté sur la branche courante `dev-feature-improve-reexamen`, pour la campagne publiée du **23/12/2026** (nom interne daté du 22/12).

**Résultat : 12 tests ciblés réussis, environ 28 secondes au total.** Les deux cas réels ont parcouru la révision motivée, la sélection Sage, la nouvelle validation humaine et l’export dans la copie locale. Toutes les écritures de recette sont annulées à la fin de chaque test.

## Fichiers modifiés

| Fichier | Modification |
|---|---|
| `app-suivi-reconciliation/reconciliation/journey.py` | Une ligne encore `VALIDATED`, même obsolète, ne propose plus la saisie ordinaire, la recherche ou la correction avant révision. |
| `app-suivi-reconciliation/reconciliation/review_views.py` | L’ancien chemin de soumission exige également la révision d’une ligne `VALIDATED`. Le rejeu des opérations individuelles identifiées reste traité par le service existant. Ajout du contexte d’affichage distinguant une AUTO invalidée après report à sources inchangées. |
| `app-suivi-reconciliation/templates/components/individual_review.html` | Formulaire de révision indépendant de `actions.confirmed`, conditionné par `actions.can_revise`. Pour une décision obsolète, panneau ouvert « Réviser la décision précédente ». |
| `app-suivi-reconciliation/templates/reconciliation/review_detail.html` | Messages d’obsolescence contextualisés, motif conservé, attribution automatique à l’application, auteur humain conservé. Erreurs de soumission visibles même lorsque la validation est obsolète. |
| `tools/recette_reexamen_p0.py` | Recette PostgreSQL ciblée réutilisant les fixtures et les bases de l’audit ; deux modes synthétique/réel. |
| `docs/recette-correctif-p0-reexamen.md` | Présent compte rendu. |

Les outils et rapports de l’audit précédent sont conservés. Aucun modèle, fichier de migration ou service de règle métier n’est modifié par ce correctif.

## Avant / après

| Situation | Avant | Après |
|---|---|---|
| AUTO obsolète, état brut `VALIDATED` | Formulaire de confirmation visible ; révision masquée ; refus backend « Révisez le rapprochement… ». | Révision motivée visible et ouverte ; confirmation ordinaire masquée jusqu’à la réouverture. |
| Soumission ancienne sans `request_id` | Une validation obsolète pouvait emprunter le chemin direct vers `decide()`. | Les actions `DRAFT`, `REJECTED` et `VALIDATED` sont refusées sans révision préalable ; la décision reste intacte. |
| Validation active | Modification soumise à une révision explicite. | Protection conservée ; rejeu identifié d’une confirmation réussi sans nouvel événement. |
| Sources de la ligne inchangées, AUTO refusée par les contrôles | « Les sources ont changé ». | « La validation automatique précédente a été invalidée par les contrôles de la campagne courante », avec le motif réel. |
| Sources ou preuves modifiées | Avertissement générique. | Message de changement des données ou preuves si la photographie porte `CHANGED` ; à défaut, formulation neutre sur le contexte courant. |
| Auteur AUTO absent | « par None ». | « Validation automatique par l'application », date et origine conservées. |
| Auteur humain | Nom de l’utilisateur. | Nom conservé ; repli explicite si l’utilisateur n’est plus disponible. |

L’explication « contrôles AUTO » n’est affichée que pour une AUTO reportée `CARRIED` dont l’empreinte de contexte calculée reste identique à celle de la photographie cible. Le motif détaillé de `CampaignReview.reasons` reste affiché. Aucune signature enregistrée n’est restaurée pour produire cet affichage.

La révision utilise toujours **`reopen_review()`** : motif obligatoire, droits, campagne courante, verrous, versions et signature fraîche du contexte contrôlés ; passage à `DRAFT` avec historisation. L’utilisateur peut ensuite sélectionner les preuves et confirmer normalement. Les contrôles de propriété et de capacité Sage restent exécutés lors de cette confirmation.

Le garde-fou de **`confirm_individual()` est inchangé**. Le parcours collectif dispose déjà de son refus des validations obsolètes dans `prepare_group()` ; il n’est pas modifié. Les règles AUTO, l’unicité bidirectionnelle, `MATCH_WITHOUT_LABEL`, `distinct_accounted`, les règles de reprise et la résolution `CARRY_PENDING` restent inchangés.

## Recette exécutée

Commandes locales :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe tools/recette_reexamen_p0.py
app-suivi-reconciliation/.venv/Scripts/python.exe tools/recette_reexamen_p0.py --real
```

| Campagne de tests | Base PostgreSQL locale | Résultat final | Durée enregistrée |
|---|---|---|---:|
| Synthétique ciblée | `audit_reexamen_tests`, port 55453 | **10/10 réussis** | 12,34 s |
| Cas réels du dump et de la simulation | `simulation_work`, port 55453 | **2/2 réussis** | 16,05 s |

Les durées incluent les vérifications finales du runner. Les fichiers de résultat sont `.work_app/recette-reexamen-p0/synthetic-tests.json` et `real-tests.json` ; les journaux sont `.work_app/recette-reexamen-p0-tests.log` et `recette-reexamen-p0-real.log`.

Scénarios vérifiés :

- **Atlas `1892991`, projet `20GDH0C171`** et **Atlas `1711341`, projet `22SAN0C209`** : affichage de la révision et du motif réel ; absence de confirmation ordinaire et de « par None » ; refus du motif vide ; révision HTTP ; nouvelle sélection Sage et validation HTTP ; décision MANUAL courante, contribution cible et présence effective de la ligne dans l’export XLSX filtré par projet.
- **Historique des deux cas réels** : photographies des campagnes closes et événements antérieurs inchangés ; toutes les contributions des autres lignes inchangées ; aucun événement `CARRY_PENDING` existant modifié. Les décisions issues de la recette sont ensuite annulées par rollback.
- **AUTO synthétique obsolète** : formulaire réparable, ancien chemin HTTP sans identifiant refusé pour les trois actions, garde-fou du service maintenu ; révision, nouvelle confirmation, contribution et export rétablis sans altération de l’ancienne campagne.
- **MANUAL obsolète après import** : historique et export conformes ; si un `CARRY_PENDING` existe, la redirection vers sa résolution garde la priorité.
- **MANUAL obsolète sans `CARRY_PENDING`** : variation de source injectée dans la fixture ; auteur humain conservé, message de changement correct, révision accessible, formulaire ordinaire masqué ; révision HTTP réussie.
- **Preuve Sage significativement modifiée** : ancienne décision non reprise comme active, sans contribution cible ni export indu.
- **Validation active** : modification sans révision refusée, historique/contribution préservés, export conservé.
- **Écriture déjà affectée à une autre ligne** : refus « déjà affectée », propriétaire conservé, aucune nouvelle validation enregistrée.
- **Groupe partiellement obsolète** : révision de la seule ligne concernée, contribution, historique et fraîcheur de sa sœur active préservés.
- **`CARRY_PENDING`** : résolution explicite, visibilité et rejeu idempotent ; impossibilité de contourner un réexamen non résolu avec les anciennes actions.
- **Confirmation HTTP identifiée** : correction, validation et rejeu restent fonctionnels et idempotents.

Les premiers essais ont permis d’ajuster deux hypothèses de recette : un changement manuel importé peut légitimement mener à `CARRY_PENDING`, et les contributions doivent être comparées par identifiant, indépendamment de l’ordre des lignes renvoyé par PostgreSQL. Aucun changement de règle métier n’a été introduit pour faire passer ces vérifications.

Pas de suite complète, de test de charge ou de rejeu du JSONL volumineux. Seuls les scénarios synthétiques utilisent de petits imports d’une ou deux lignes.

## Migration, données existantes et limites

**Aucune migration nécessaire pour ce correctif.** Aucun modèle ni migration n’a changé. Sur la copie réelle, `MigrationExecutor.migration_plan()` retourne une liste vide ; aucune migration n’a été appliquée. La base synthétique est une copie de schéma sans historique de migrations : son absence d’enregistrements `django_migrations` n’est pas interprétée comme un besoin de migration de production.

**Aucun nouvel import et aucune réparation SQL nécessaires.** Le correctif s’applique aux décisions déjà publiées. Il rend leur traitement accessible ; il ne valide ni ne rouvre automatiquement les lignes et ne vide pas la file de réexamen.

**Aucune modification de la production.** Les tests réels opèrent dans les transactions annulées du framework sur la seule copie locale `simulation_work`. Les validations présentes avant recette sont conservées. Les compteurs de file de l’audit restent une photographie des copies et ne prétendent pas mesurer une production distante après déploiement.

Le P1 sur les règles d’unicité demeure hors périmètre : pour `1892991`, le contrôle AUTO reste conservateur face au concurrent Atlas identifié dans l’audit. Une nouvelle validation humaine exige toujours une revue explicite des justificatifs. Les autres motifs réels de refus, notamment capacité Sage insuffisante ou écriture réellement réservée, peuvent donc continuer à empêcher une confirmation ; le correctif ne les contourne pas.

Recette réalisée par les vues HTTP et services natifs avec PostgreSQL. Aucun navigateur complet ni déploiement de production exécuté.

## Déploiement et vérification proposés

1. Déployer l’application et ses templates selon la procédure existante, avec renouvellement des processus servant l’ancienne version. Aucun import, script de réparation ou migration supplémentaire spécifique à ce correctif.
2. Sur la campagne publiée, ouvrir les deux fiches avec un utilisateur habilité. Vérifier le motif, l’origine automatique, l’action « Réviser la décision précédente » et l’absence du formulaire de confirmation ordinaire avant révision.
3. Après arbitrage utilisateur, réviser avec un motif, contrôler la sélection Sage, puis confirmer. Vérifier auteur/date de la nouvelle décision, historique précédent conservé, exportabilité retrouvée et absence de modification des autres lignes.
4. Vérifier qu’une validation active exige encore une révision et qu’une ligne `CARRY_PENDING` mène toujours à « Examiner et résoudre ». Les diagnostics en lecture seule de l’audit restent utilisables pour les compteurs.

La file ne doit diminuer qu’au fil des décisions réellement résolues. Le retour arrière du code ne nécessite aucune migration ; il peut rétablir l’ancien défaut d’accès sur les décisions qui restent obsolètes, sans annuler les nouvelles décisions humaines déjà enregistrées.
