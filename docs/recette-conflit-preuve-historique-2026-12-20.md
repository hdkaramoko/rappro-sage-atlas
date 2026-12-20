# Correction du conflit de première preuve historique — 20 décembre 2026

## Résultat et cause racine

Le défaut est dans `confirm_workflow`, commun aux Comptabilisés incomplets et aux Envoyé SAGE. Après la création de l'événement `LINK` par `confirm_inventory_link` / `_finish`, le workflow ajoute `workflow_request_hash` dans `after` et appelle `save`. Or `HistoricalEvent.save` a déjà attaché et scellé le contexte lors du premier insert. Cette seconde écriture modifie le contenu protégé et déclenche légitimement « Conflit avec la première preuve historique ».

Il ne faut donc pas qu'une preuve ancienne existe : la preuve en conflit est celle créée quelques instants auparavant, dans la même transaction. Le fait que la transaction ne soit pas encore publiée ne rend pas cet événement modifiable. Ce n'est pas une collision de clés ni une anomalie des montants. Le défaut d'ordre d'enregistrement empêche aussi l'enregistrement de la clé permettant les répétitions idempotentes.

Reproduction avant correction : le test existant `IncompleteWorkflowTests.test_atomic_confirmation_and_identical_retry_preserve_source_and_audit` échoue exactement sur la seconde sauvegarde de `after`, dans `history_base.py`.

## Ce que protège la première preuve

`HistoricalEvent` est commun à `CampaignAction`, `ReviewEvent` et `SalaryEvent`. À la création, `attach_contexts` enregistre un contexte versionné contenant l'identité et la date de l'événement, l'auteur, la campagne et sa provenance, les données Atlas, les références aux preuves SAGE, le périmètre et les politiques applicables. Des empreintes permettent de vérifier la cohérence du contexte et du contenu de l'événement. Les preuves mutualisées sont conservées dans `HistoryEvidence` ; les sources historiques et la couverture sont maintenues par les services d'historisation.

Lors d'une sauvegarde ultérieure, la protection refuse une modification du contexte, du corps de l'événement, de la date, de l'auteur ou des rattachements campagne/ligne/inventaire. Les protections des écritures en masse restent également actives. Une action nouvelle doit créer un événement distinct ; elle peut faire évoluer l'état métier courant sans réécrire l'histoire.

## Cas fourni : copie locale, consultation seule

Base consultée par SQLite en mode `mode=ro` et `query_only=ON` : `app-suivi-reconciliation/db.sqlite3`. Il s'agit d'une photographie locale, pas d'une vérification de l'état actuel de production.

- Campagne 1 : « Rapprochement 2026 — 2026-12-15 ».
- Inventaire 399706 : projet `20GDH0C171`, exercice 2026, source `1752094`, BAP `BAPPJT260602119`, tiers `EBENYX_TECHNOLO`.
- Charges projet : `10720.00`. Montant SAGE Atlas, pièce et date comptable absents : la ligne est bien incomplète. La référence de revue utilise les charges projet en repli.
- Écriture SAGE 31690 : pièce `CIF0126061512`, montant `10720`.
- Aucun `CampaignAction` existant pour cet inventaire dans cette copie.

Les données confirment la concordance des montants et l'absence de preuve antérieure. La disponibilité actuelle de production n'a pas été recalculée. La tentative de confirmation n'a pas été exécutée sur cette base métier : la reproduction et la validation utilisent des données synthétiques isolées, dont une confirmation exacte de 10 720 €.

## Portée et lien avec la migration

| Parcours | Conclusion de lecture du code |
| --- | --- |
| Comptabilisés incomplets, confirmation avec ou sans correction | Directement concerné par la seconde sauvegarde de LINK |
| Envoyé SAGE, confirmation via le workflow, avec ou sans correction | Même service, directement concerné |
| Rapprochement manuel direct des lignes sans correspondance | Création de LINK sans cette seconde sauvegarde |
| Révision / validation et opérations de revue | Historisation commune ; pas de seconde sauvegarde de `after` identifiée dans ces services |
| Focus salaire ODS | Protection historique commune, mais pas de passage identifié par l'écriture fautive |
| Réexamens et reprise intercampagnes | Créent leurs événements ; pas de seconde sauvegarde de `after` identifiée |
| Migration des validations | Pas la cause de cette écriture ; les lignes migrées qui utilisent ensuite le workflow rencontrent le même défaut |

Comptage en lecture seule sur la campagne courante de la copie locale : **74 inventaires présents avec `sage_missing_mask > 0`**, et **16 330 inventaires présents au statut Envoyé SAGE**. Ce sont des populations potentiellement exposées, pas un nombre d'échecs constatés ni de rapprochements immédiatement possibles.

Le rapport du 17 décembre signalait déjà le garde-fou. Son test `test_historical_details_are_hidden_outside_authorized_portfolio` modifiait lui aussi un événement scellé, mais pour fabriquer sa fixture de confidentialité : même exception, appelant différent. La fixture est désormais préparée avant la création et le scellement de `CARRY_PENDING`, sans changement de la protection ni des assertions de confidentialité.

Le mécanisme de protection est présent dans l'historique Git depuis `7445b7d` (14 décembre). La migration n'est pas nécessaire à la reproduction : le test synthétique de confirmation échoue sans données migrées. Une amplification quantitative attribuable à la migration n'a pas été établie.

## Correction et fichiers

- `app-suivi-reconciliation/reconciliation/business.py` : paramètre optionnel interne `workflow_request_hash`, transmis jusqu'à `_finish` et intégré à `after` **avant** la création de LINK, y compris dans la branche collective.
- `app-suivi-reconciliation/reconciliation/incomplete_workflow.py` : transmet l'empreinte dès la confirmation et supprime la sauvegarde ultérieure de l'événement.
- `app-suivi-reconciliation/reconciliation/test_incomplete_workflow.py` : scénarios supplémentaires de confirmation exacte 10 720 €, conservation d'une preuve précédente, refus de réécriture et annulation après écriture d'audit.
- `app-suivi-reconciliation/reconciliation/test_intercampaign.py` : corrige la construction de la fixture historique de confidentialité.

Les auteurs, dates, commentaires, preuves antérieures et règles de disponibilité restent gérés par les services existants. La transaction et les verrous existants sont conservés. Le hash de requête LINK et celui du workflow conservent leurs rôles respectifs. Aucun changement de schéma ni choix d'architecture requis. Le fichier `notes-mise-en-prod.md`, déjà modifié au début de l'intervention, n'a pas été édité.

## Validation courte

- Avant correction : reproduction sur le test existant de confirmation atomique.
- Premier lot SQLite : 69 tests en 10,558 s, 12 erreurs et 15 ignorés. Plusieurs parcours HTTP utilisent `JSONField.contains`, non pris en charge par SQLite ; le test intercampagnes conserve alors sa fixture fautive. Ce lot n'est pas déclaré vert.
- Premier lot PostgreSQL isolé : 90 tests en 60,288 s ; une seule erreur, celle de la fixture intercampagnes chargée avant sa correction. Les autres tests couvrent workflow incomplet, opérations de revue, migration des validations, focus salaire et comptabilisés incomplets.
- Deuxième lot PostgreSQL : 83 tests en 72,843 s, 79 réussites. Tous les tests workflow, intercampagnes (dont la fixture corrigée) et affectations partielles passent. Dans `test_business`, trois erreurs indiquent « Complément JDD absent ou invalide » pendant l'import de fixtures ; le test de budget SQL échoue avec 162 requêtes pour un seuil strictement inférieur à 92. Ces quatre échecs restent ouverts ; ce lot élargi n'est pas déclaré vert. Le correctif n'ajoute pas de requête à la confirmation : il supprime la relecture et la seconde sauvegarde de LINK.
- Dernier lot court PostgreSQL : **17 tests réussis en 6,857 s**, couvrant tout `test_incomplete_workflow`, la confidentialité intercampagnes et le téléchargement JDD synthétique `test_authenticated_download_matches_4b_and_delivers_synthetic_example`. Ce dernier produit deux lignes en 0,140 s (6 095 octets). Le test de rollback final déclenche explicitement l'erreur après création du LINK scellé, après la correction éventuelle.
- `git diff --check` : réussi.

La recette utilise un conteneur local `equinoxe-history-conflict-test` et les paramètres explicites `config.import_test_settings`, sans réutiliser les connexions métier. Pas de suite globale ni de test de charge prolongé.

## Déploiement, données et limites

Aucun déploiement, aucune modification directe de production et aucune réparation de données métier effectués. Le défaut observé se produit dans une transaction atomique : une tentative échouée doit être annulée, ce que le test après écriture d'audit vérifie. Il n'y a pas d'indication imposant une réparation historique pour ce défaut ; ne pas recalculer ni réécrire les preuves existantes.

Après déploiement selon la procédure habituelle, refaire l'aperçu puis la confirmation du cas fourni avec un état et une disponibilité SAGE actualisés. Les anciennes validations ne doivent pas être rejouées en masse. En cas d'échec persistant, analyser l'exception et les données de cette nouvelle tentative plutôt que modifier les preuves.

Les contrôles de montants, de capacité, les recalculs comptables et les allocations empruntent les mêmes services ; seule la construction initiale de l'audit change. L'export JDD corrigé n'est pas modifié ; son téléchargement synthétique est vérifié, sans recette exhaustive de cet export dans cette intervention courte. Les quatre échecs du lot élargi restent des limites à examiner avant de déclarer une non-régression globale. Les résultats locaux ne remplacent pas une recette sur l'état courant de production.
