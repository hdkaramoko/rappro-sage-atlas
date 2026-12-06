# Validation collective d'un groupe

## Audit et architecture

`ReviewGroup` porte le contexte moteur ; `LineReview` porte la décision individuelle.
`ControlContribution` réserve les montants et références Sage dans les contrôles
de la campagne. Les photographies `CampaignReview` et événements `ReviewEvent`
servent à la conservation entre campagnes, à l'export et à l'audit.

`review.decide` possède déjà le verrou commun de campagne, les droits portefeuille,
les versions, la signature source et les contrôles financiers. `multiple_review`
recharge les candidats, calcule les réservations et contrôle les capacités.
`revision.reopen_review` libère les contributions d'une seule ligne.
`collective_validation` concerne l'activation automatique à l'import ; le nouveau
module `group_review` orchestre la confirmation humaine sans modifier cet import.
Les règles ODS/ODG ne sont pas étendues.

Aucune migration : décisions, affectations, exports et sources gardent leur modèle.
Seules les affectations confirmées sont persistées. Un identifiant commun
`collective_request` dans les événements permet le rejeu idempotent et le
rapprochement des décisions de l'opération ; aucune histoire du brouillon n'est créée.

## Éligibilité et préparation

Campagne v3 publiée courante, groupe `MATCHED`, candidats réels identifiés et
stratégie standard. Les validations obsolètes et décisions refusées exigent une
révision individuelle. L'écran collectif apparaît pour plusieurs lignes ; le
service sait également traiter un groupe d'une seule ligne.

Le montant de référence provient du montant métier Atlas retenu, correction
active comprise, via `business.retained_amount`. Les décisions validées ne
sont jamais remplacées ; leurs écritures sont retirées des disponibilités.
Les réservations hors groupe et liens manuels actifs sont également exclus.

La préparation ne modifie pas la base. Les lignes sont ordonnées par identifiant
Atlas puis clé primaire. Les candidats sont ordonnés par pièce, ligne comptable,
ligne analytique puis référence. Une correspondance individuelle unique et
compatible est proposée ; plusieurs candidats ne sont distribués automatiquement
que s'ils sont équivalents. Les choix en brouillon déjà enregistrés sont conservés.

L'équivalence compare tous les champs métier normalisés et tous les champs
de preuve bruts, en excluant seulement la référence technique et les numéros
de ligne comptable/analytique. Elle conserve notamment projet, exercice,
pièce, date, journal, tiers, devise, libellé, référence BAP et montant.
Le montant seul ne suffit pas. Tiers, pièce, date et BAP Atlas renseignés
contraignent la proposition automatique. Les ambiguïtés restantes sont
présentées sans affectation arbitraire.

## Confirmation, intégrité et calculs

`confirm_group` verrouille campagne puis groupe dans une transaction parente.
La proposition signée couvre les membres, versions, sources, preuves de contrôle,
réservations pertinentes et corrections. Une modification depuis la préparation
rend la proposition obsolète ; les droits et la campagne sont recontrôlés.

Le serveur exige exactement les lignes non validées et recharge les références.
Il refuse les doublons, écarts individuels hors tolérance, sommes incohérentes,
capacités dépassées et partages non autorisés. Les tolérances individuelles
suivent `matching_tolerances` ; le contrôle collectif conserve le seuil financier
de 0,01 €. Aucun écart n'est redistribué automatiquement.

Toutes les contributions sont préparées avant la première décision. Chaque
ligne passe ensuite par `decide` avec une affectation explicite. La confirmation
des avertissements de répartition transitoire utilise le mécanisme individuel
existant après vérification de la répartition complète, sans contourner les
contrôles de références et de capacité. Une erreur de décision, d'audit ou de
recalcul annule toutes les nouvelles écritures, jamais les validations antérieures.

`business.collective_review_changes` conserve l'audit métier individuel et
consolide les clés touchées pour recalculer une seule fois les contrôles et
le cadrage. Le contrôle final de capacité reste dans la transaction.
Les lectures de préparation sont groupées et bornées aux preuves concernées ;
les écritures et événements individuels restent proportionnels au nombre de lignes.

Le rejeu exact retrouve les événements sous le verrou commun, sans nouvelle
réservation ni décision. Après révision d'une ligne, ce rejeu est refusé.
L'ajout de nouveaux rapprochements exige une proposition actualisée.

## Interface et limites des services existants

Le tableau est intégré à la décision métier et accessible depuis toute ligne
du groupe, y compris une ligne déjà validée. Les choix restent locaux jusqu'à
confirmation. Écarts et synthèse sont recalculés sans rechargement, en entiers
à neuf décimales côté navigateur. Les erreurs serveur conservent les sélections
encore affichables et le commentaire. La permutation de deux choix est explicite.

Pagination de 25 lignes et chargement des options au focus ou à la recherche,
borné à 100 candidats plus les choix sélectionnés, pour limiter le DOM.
La confirmation porte sur toutes les pages. Le retour après succès recharge
les états réels et affiche le nombre et le montant nouvellement validés.
Le statut du groupe est recalculé depuis les états individuels, y compris après révision.

La sélection existante sait réserver plusieurs écritures entières pour une ligne.
Elle ne permet pas de fractionner explicitement une même écriture entre plusieurs
lignes ; ce parcours collectif ne crée pas ce nouveau modèle. Les corrections
partielles par pièce restent disponibles dans le parcours individuel existant.
Pour une sélection portant sur plusieurs pièces/dates, la pièce/date principale
déjà résolue doit appartenir aux candidats ; sinon le parcours individuel est requis.
Les signes mixtes restent soumis au blocage des contrôles existants.

## Fichiers et vérification

- `group_review.py`, `review_views.py`, `business.py` : préparation, orchestration,
  confirmation et recalcul consolidé.
- `components/group_review.html`, `review_detail.html`, `static/js/group-review.js` :
  tableau, choix, permutation, synthèse et pagination.
- `test_group_review.py` : déterminisme, absence d'écritures avant confirmation,
  ambiguïtés, rollback, droits, fraîcheur, rejeu, révision, conservation entre campagnes,
  signes, correction métier, plusieurs écritures par ligne et concurrence PostgreSQL.
- `.github/workflows/imports-postgresql.yml` : ajout de la nouvelle suite à la
  matrice PostgreSQL 16/18 existante.
- `tools/render_group_review.py`, `tools/check_group_review_browser.py` : recette
  navigateur sur données fictives et base SQLite en mémoire.

Commandes depuis la racine du dépôt :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py test reconciliation.test_group_review --settings=config.import_test_settings --noinput
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tools/render_group_review.py
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tools/check_group_review_browser.py .work_app/group-review-preview.html
```

Le lancement de la suite complète doit se faire depuis `app-suivi-reconciliation`
pour éviter l'homonymie avec le paquet moteur `reconciliation` à la racine.
La recette n'utilise aucune donnée métier et ne lance aucun import en production.

## Résultats de recette (5 décembre 2026)

- Nouvelle suite : 17 tests réussis sur PostgreSQL 18, y compris les deux accès
  concurrents ; sur SQLite, les deux tests de verrous PostgreSQL sont ignorés.
- Préparation d'un groupe de 120 lignes : nombre de requêtes borné (14 au maximum).
- Non-régression PostgreSQL : 136 tests puis 77 tests ciblés réussis sur les services
  de validation, campagnes, contrôles, décisions métier, parcours et cadrage.
- Recette Edge : 9 vérifications d'interaction réussies sur 30 lignes, sans
  débordement de page aux largeurs 390 et 1440 px.
- Suite complète SQLite : 679 tests exécutés, 640 réussis, 37 ignorés, deux anomalies
  préexistantes reproduites avec `business.py` et `review_views.py` d'origine :
  `test_current_only_backfill_preserves_sources_and_results` interroge la colonne
  `odg_rule` absente à son étape historique de migration ;
  `test_policy_history_and_old_campaign_unavailable` attend une exclusion vide
  alors que la configuration moteur contient `CLO`.
- `makemigrations --check --dry-run` : aucune migration ; Ruff sur les nouveaux
  services/tests et `git diff --check` : réussis.

La suite globale a précédé l'ajout des derniers tests ciblés (cardinalité multiple,
correction et préparation volumineuse), exécutés ensuite séparément avec succès.
