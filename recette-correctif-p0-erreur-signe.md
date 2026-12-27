# Recette P0 — Erreur de signe

Date : 27 décembre 2026. Branche conservée : `dev-feature-erreur-signe`.

## Verdict

**Prêt pour recette DEV, avec réserves de non-régression préexistantes et vérification visuelle à réaliser.** Le motif `SIGN_ERROR` est implémenté pour les seules Comptabilisées complètes avec preuve SAGE unique. La recette dédiée PostgreSQL passe : **22 tests**, dont concurrence réelle, sept montants de référence, export Excel et reprise historique. Les parcours partagés ont fait l’objet d’une passe complémentaire de **64 tests réussis**.

La passe élargie initiale a exécuté 184 tests : 178 réussites, 4 erreurs de fixtures JDD et 2 échecs de budgets de requêtes. **Les six mêmes échecs sont reproduits sur HEAD, sans le correctif**, dans une seconde base de test. Ils n’ont pas été masqués, désactivés ou corrigés en affaiblissant une protection. La suite élargie n’est donc pas annoncée entièrement verte.

Aucune correction réelle, migration applicative partagée, installation, infrastructure nouvelle, publication, fusion, commit ou push. Les migrations ont été exécutées uniquement par Django dans ses bases de test jetables.

## Éligibilité et comportement implémentés

- Droits, utilisateur actif, campagne courante publiée, présence, version, UUID et verrouillage restent contrôlés par les services existants.
- Ligne Atlas `Comptabilisé`, complète selon `missing_mask`, avec pièce et date valides ; identité standard par pièce. Les groupes ODS/ODG, Envoyés SAGE, incomplets et situations multiples sont exclus du nouveau motif.
- Montant source connu, non nul, dans la capacité du Decimal du modèle et exactement représentable au centime. La cible est `-source_amount(inventory)` ; toute autre cible soumise est refusée. Aucun arrondi correcteur ni conversion ajouté.
- Exactement une ligne Atlas présente sur la clé et une écriture SAGE sur la même campagne/projet/exercice/pièce ; identité comptable cohérente, preuve éligible et montant EUR exactement opposé. Une association manuelle déjà confirmée n’est pas exigée.
- Refus des références SAGE ambiguës, allocations actives, associations manuelles actives, contributions existantes sur la clé, pièces générées consommatrices et disponibilités incompatibles. La contribution naturelle de la ligne Comptabilisé à C n’est pas assimilée à une réservation concurrente.
- Refus d’une correction active d’un autre motif. Commentaire nettoyé obligatoire. Une répétition vise toujours la source et conserve la même cible ; aucune inversion du montant retenu.
- Aucun lien SAGE ni validation créé implicitement, aucune allocation retournée ou réécrite. Source et formule financière conservées ; recalcul des seules clés/projets concernés.

Le périmètre initial est volontairement strict : même une association manuelle active compatible nécessite d’abord son annulation/réexamen. Les cas multiples ne sont pas traités par une sélection automatique de la meilleure égalité de montant.

### Interface

Dans le formulaire existant, le motif n’est proposé que si l’aperçu serveur établit l’éligibilité. La sélection montre Atlas initial, cible calculée, pièce et montant SAGE, écart avant/après ; elle rend le champ montant non modifiable et le commentaire obligatoire. Les refus restent explicites. Le serveur vérifie de nouveau le tout sous verrou, indépendamment du navigateur.

`AMOUNT` conserve son refus des changements de signe. Doublon conserve son exclusion et son annulation. Aucun nouvel écran ou parcours de rapprochement.

## Fichiers et portée

Chemins relatifs au dépôt ; les modules ci-dessous sont dans `app-suivi-reconciliation/`.

| Fichier | Modification |
|---|---|
| `reconciliation/sign_error.py` | Preuve et éligibilité en lecture seule ; contexte de reprise technique. |
| `reconciliation/business.py` | Validation du nouveau motif, empreinte de preuve dans l’audit ; maintien des mécanismes transactionnels et groupés. |
| `reconciliation/models.py` | Nouveau choix `SIGN_ERROR`, documentation du modèle. |
| `reconciliation/migrations/0044_atlasadjustment_sign_error.py` | `AlterField` des choices, dépend de 0043. |
| `reconciliation/business_forms.py` | Filtrage du motif, aperçu, commentaire et cible vérifiés. |
| `reconciliation/business_views.py` | Passe l’inventaire au formulaire pour calculer son éligibilité. |
| `templates/components/sign_error_preview.html` | Aperçu métier source/cible/preuve/écarts. |
| `static/js/sign-error.js` | Montant calculé non modifiable et commentaire requis lors du choix ; initialisation des fragments remplacés. |
| `templates/reconciliation/inventory_detail.html` | Charge le script. |
| `templates/reconciliation/inventory_detail_content.html` | Intègre l’aperçu au formulaire existant. |
| `templates/components/incomplete_correction.html` | Partage le composant ; le motif reste indisponible sur les incomplets. |
| `reconciliation/business_carry.py` | Reprise historique Comptabilisé : comparaison de preuve, politiques et source, provenance/date, événements techniques. |
| `reconciliation/reexamination_resolution.py` | Reconduction de `SIGN_ERROR` revalidée même si l’ancienne cible égale déjà le retenu courant. |
| `reconciliation/salary_assessment.py` | Les témoins utilisent aussi le montant corrigé `SIGN_ERROR`. |
| `reconciliation/test_sign_error.py` | Fixtures minimales et 22 tests dédiés. |
| `tools/run_sign_error_checks.py` | Lanceur local de tests/checks sur le PostgreSQL existant, sans afficher ses secrets ; comparaison HEAD en mémoire. |

Usages `AMOUNT` examinés sans remplacement général : `revision.py` concerne le parcours Envoyé standard ; `carry_compatibility.py` et `intercampaign.py` gardent leur fonctionnement standard et leur absorption existante de `AMOUNT`. Aucune extension `SIGN_ERROR` ni absorption dédiée n’y a été ajoutée. Les filtres de zéro explicite et les migrations historiques restent inchangés.

Les exports JDD consomment déjà `retained_amount` : aucune réécriture nécessaire. L’extraction SAGE et les synthèses historiques d’import restent intactes. Aucun générateur de sortie X3 LISTPJT spécifique n’a été ajouté.

## Migration et déploiement à prévoir

`SIGN_ERROR` tient dans `max_length=16`. Aucune colonne ni migration de données ajoutée. Le SQL PostgreSQL inspecté pour 0044 est :

```sql
BEGIN;
-- Alter field reason on atlasadjustment
-- (no-op)
COMMIT;
```

La migration versionne l’état Django des choices. Elle a été générée, les migrations historiques n’ont pas été modifiées.

Commandes à prévoir dans le processus de déploiement autorisé, depuis `app-suivi-reconciliation` avec sa configuration habituelle :

```powershell
.venv/Scripts/python.exe manage.py check
.venv/Scripts/python.exe manage.py migrate --plan
.venv/Scripts/python.exe manage.py migrate
.venv/Scripts/python.exe manage.py collectstatic --noinput
```

Ces commandes de migration/collecte n’ont pas été exécutées sur un environnement partagé. La livraison devra inclure le nouveau JavaScript et le gabarit d’aperçu.

## Exemples réellement vérifiés en fixtures

Projet `21PSE0C325`, exercice 2026 et date comptable 15/10/2026. Ces données ont été recréées dans la base de test ; aucune ligne de la campagne réelle n’a été corrigée.

| Pièce | Atlas source EUR conservé | Retenu après correction / SAGE EUR | Écart du contrôle après |
|---|---:|---:|---:|
| ETR0126101115 | 39,21 | −39,21 | 0 |
| ETR0126101200 | 3 670,25 | −3 670,25 | 0 |
| ETR0126101129 | 281,02 | −281,02 | 0 |
| ETR0126101116 | 40,95 | −40,95 | 0 |
| ETR0126101296 | 1 788,07 | −1 788,07 | 0 |
| ETR0126101142 | 1 963,65 | −1 963,65 | 0 |
| ETR0126101141 | 1 619,90 | −1 619,90 | 0 |
| **Total des fixtures** | **9 403,05** | **−9 403,05** | **0** |

La baisse du retenu projet constatée en test est **18 806,10 EUR**. Les sept JSON source restent identiques et aucun lien manuel n’est créé. Un test distinct couvre une pièce **FAC**, un autre l’inversion négatif vers positif. Un autre groupe reste inchangé lors du recalcul ciblé.

L’export a été reconstruit puis écrit et relu avec openpyxl : **−39,21 numérique** dans la colonne charges SAGE, statut Comptabilisé et commentaire présents, source inchangée. Le contrôle comptable nul n’est pas confondu avec la colonne d’écart entre les deux charges du JDD, calculée selon sa règle existante.

Les totaux **1 824 787,62 → 1 805 981,52 EUR** du périmètre local audité sont une projection arithmétique, pas une correction exécutée dans cette campagne. Aucun autre total de campagne n’a été imposé à ces fixtures.

## Reprise historique des Comptabilisées

La reprise réutilise `_carry_legacy_actions`, `correct_inventory` et les contrôles de création. Elle compare la source, l’identité et les politiques, ainsi qu’une empreinte SAGE conservée dans l’audit. Cette empreinte comprend le contenu métier et l’éligibilité, sans dépendre des PK ni de la référence technique renouvelée à l’import.

- Source et preuve inchangées : même motif, cible, commentaire, auteur de correction et date d’origine ; provenance dans l’événement de reprise. Les événements techniques de correction repris ont un acteur technique nul et une origine explicite, distincts d’un nouvel acte humain.
- Plusieurs reprises successives et rappel du service : cible et date stables, pas d’événement supplémentaire en double.
- Source modifiée, y compris source égale à l’ancienne cible : `CARRY_PENDING`, sans nouvelle correction active ni absorption automatique.
- Identité projet/exercice changée : si l’identifiant Atlas permet un rattachement unique, le nouveau dossier est mis en réexamen ; aucune reprise automatique. Sans identité retrouvée sans ambiguïté, aucune correction n’est fabriquée sur une ligne arbitraire.
- SAGE absent, contenu modifié, ambigu ou réservé : réexamen ; aucune validation silencieuse.
- Correction annulée : non réactivée.
- Réexamen explicite : KEEP préserve le motif et repasse par l’éligibilité. Si la source est déjà devenue égale à l’ancienne cible, KEEP est refusé ; choisir explicitement SOURCE permet de clore le réexamen sans correction redondante.

Les dates et auteurs sont conservés sans nouvelle colonne. L’empreinte est aussi écrite pour les corrections effectuées dans une opération groupée de réexamen.

## Commandes de recette et résultats

Toutes les commandes suivantes ont été exécutées depuis la racine du dépôt. Le lanceur utilise le conteneur PostgreSQL existant `equinoxe-local-postgres-1`, port 55432, et laisse Django créer/supprimer uniquement `test_equinoxe_sign_error_p0` ou, pour la comparaison, `test_equinoxe_sign_error_baseline`. Aucun service n’a été provisionné. Aucune base SQLite applicative n’a été ouverte pour cette implémentation.

### Commandes de gestion

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tools/run_sign_error_checks.py makemigrations reconciliation --name atlasadjustment_sign_error
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tools/run_sign_error_checks.py check
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tools/run_sign_error_checks.py makemigrations --check --dry-run
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tools/run_sign_error_checks.py sqlmigrate reconciliation 0044
git diff --check
```

Résultats : migration 0044 créée, check sans erreur, aucune migration manquante, SQL no-op confirmé, aucun défaut d’espacement signalé. Check et vérification de migrations répétés après les dernières modifications.

Le premier essai de génération a échoué avant génération sur un mauvais ordre de `sys.path` dans le lanceur local (`reconciliation.models` introuvable). Cet ordre a été corrigé ; la génération a ensuite réussi. Les premiers journaux PowerShell classaient la sortie stderr normale de Django comme `NativeCommandError` ; le lanceur normalise désormais stderr vers stdout. Les résultats des suites ci-dessous reposent sur leurs résumés Django, pas sur cette seule classification PowerShell.

### Passes exécutées

Dans les commandes ci-dessous, `P` désigne exactement :

```text
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tools/run_sign_error_checks.py
```

| Commande après P | Résultat et journal |
|---|---|
| `test reconciliation.test_sign_error --noinput --verbosity 1` | Première version : 14 tests OK, dont concurrence. |
| `test reconciliation.test_sign_error reconciliation.test_business reconciliation.test_business_concurrency reconciliation.test_partial_allocation reconciliation.test_partial_retouches reconciliation.test_accounting reconciliation.test_corrected_jdd reconciliation.test_intercampaign reconciliation.test_incomplete_workflow reconciliation.test_review_operation reconciliation.test_salary_focus reconciliation.test_odg --noinput --verbosity 1` | 184 tests, 178 OK, 2 failures et 4 errors. `.work_app/sign-error-tests.log`. |
| `test reconciliation.test_sign_error --noinput --verbosity 2` | Passe intermédiaire de 21 tests : deux échecs corrigés, décrits ci-dessous. Le journal intermédiaire a ensuite été remplacé par la passe partagée suivante. |
| `test --baseline reconciliation.test_business.BusinessTests.test_duplicate_excludes_only_one_source_without_deleting_it reconciliation.test_business.BusinessTests.test_duplicate_witness_must_still_exist reconciliation.test_business.BusinessTests.test_same_entry_cannot_be_confirmed_by_another_line reconciliation.test_business.BusinessTests.test_large_unrelated_inventory_does_not_expand_confirmation_queries reconciliation.test_accounting.AccountingTests.test_list_cost_and_pagination_on_large_materialized_campaign reconciliation.test_business_concurrency --noinput --verbosity 2` | Les six échecs se reproduisent sur HEAD : 2 failures, 4 errors. `.work_app/sign-error-baseline.log`. |
| `test reconciliation.test_sign_error reconciliation.test_intercampaign reconciliation.test_incomplete_workflow reconciliation.test_review_operation --noinput --verbosity 1` | 64 tests OK après correction du réexamen. `.work_app/sign-error-p0-final.log`. |
| `test reconciliation.test_sign_error --noinput --verbosity 2` | Dernière passe complète dédiée : **22 tests OK**, 11,655 s, PostgreSQL, concurrence exécutée. `.work_app/sign-error-targeted.log`. |
| `test reconciliation.test_sign_error.SignErrorTests.test_existing_other_correction_and_multiple_atlas_are_refused reconciliation.test_sign_error.SignErrorTests.test_rights_and_closed_campaign --noinput --verbosity 1` | **2 tests OK** après complément des scénarios Doublon, groupe et campagne non publiée ; `.work_app/sign-error-extra.log`. |

Les journaux locaux de ces commandes ont été redirigés vers les fichiers indiqués (`*>` pour les premiers, puis `>` après normalisation du lanceur). La comparaison HEAD charge les versions de référence des modules modifiés en mémoire ; elle ne remplace pas les fichiers de travail et ne change pas de branche.

### Échecs corrigés pendant l’implémentation

1. KEEP sautait la validation lorsque l’ancienne cible était déjà égale au retenu source : correction de `reexamination_resolution.py` pour réappliquer l’éligibilité `SIGN_ERROR`. Les tests KEEP refusé et SOURCE explicite passent.
2. Une comparaison de snapshots de fixtures dépendait de l’ordre physique des lignes après UPDATE PostgreSQL : ajout de `order_by('pk')` aux deux lectures comparées, sans modifier l’assertion sur les contenus. Le test des sept sources passe.

### Six échecs préexistants confirmés sur HEAD

| Test | Constat identique avec et sans correctif |
|---|---|
| `BusinessTests.test_duplicate_excludes_only_one_source_without_deleting_it` | Fixture refusée par le contrat : complément JDD absent ou invalide. |
| `BusinessTests.test_duplicate_witness_must_still_exist` | Complément JDD d’une autre observation. |
| `BusinessTests.test_same_entry_cannot_be_confirmed_by_another_line` | Complément JDD absent ou invalide. |
| `BusinessConcurrencyTests.test_only_one_conflicting_confirmation_can_commit` | Fixture refusée avant la concurrence : complément JDD absent ou invalide. |
| `BusinessTests.test_large_unrelated_inventory_does_not_expand_confirmation_queries` | 163 requêtes après décompte, plafond attendu strictement inférieur à 92. |
| `AccountingTests.test_list_cost_and_pagination_on_large_materialized_campaign` | 19 requêtes après décompte, plafond attendu strictement inférieur à 15. |

Les trois suites concernées ne sont pas déclarées entièrement validées. Le nouveau test de concurrence `SignConcurrencyTests` a réellement exécuté deux connexions PostgreSQL : un succès, un conflit de version, une seule correction et aucun retournement supplémentaire.

## Limites et travaux restants

- Vérification visuelle et interaction JavaScript en navigateur réel non exécutées : Playwright et Selenium ne sont pas installés dans le venv. Le rendu HTML et le POST français sont testés par le client Django ; la bascule interactive reste à contrôler en recette DEV, sans installation de dépendance pendant cette mission.
- Les six échecs préexistants restent à traiter séparément. La suite élargie n’a pas été relancée intégralement après les dernières adaptations : les parcours modifiés ont été revérifiés dans les 64 tests partagés puis les 22 dédiés et les deux tests complétés.
- La recette n’est pas une preuve du signe de l’extraction brute Atlas. L’origine amont reste celle non démontrée par l’audit ; aucune correction automatique n’en est déduite.
- Aucun test massif, campagne réelle reconstruite, import complet ou test SQLite de ce correctif. Les petites campagnes des suites sont synthétiques. Les verrous sont testés sur PostgreSQL, pas simulés par SQLite.
- Les montants des sept pièces sont une référence de fixtures, pas une autorisation d’appliquer ces corrections en production. La campagne et les preuves courantes devront être vérifiées dans la recette DEV.

## État final et passation

Travaux terminés : motif et migration, contrôles serveur, aperçu dans le formulaire, reprise historique pérenne, audit de provenance, prise en compte des témoins salariaux, sécurisation du réexamen, export vérifié et recette ciblée PostgreSQL.

Le rapport d’audit présent avant intervention est conservé. Les changements applicatifs, nouveaux fichiers et ce rapport restent dans l’arbre de travail sur `dev-feature-erreur-signe`, sans commit. Aucun travail existant écrasé et aucune branche changée.

Prochaine étape : recette DEV sur les écrans et le périmètre métier autorisé, puis décision de déploiement distincte. Mission arrêtée à la remise de ce rapport ; aucune correction réelle appliquée.
