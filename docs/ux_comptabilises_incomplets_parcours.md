# Parcours intégré des Comptabilisés incomplets

## Résultat et périmètre

Les lignes dont le diagnostic métier indique des informations Sage manquantes
bénéficient d'un parcours recherche/sélection → récapitulatif/correction → confirmation.
Les fiches des autres lignes conservent leurs modes et traitements antérieurs.
Les workers, imports, moteur automatique et règles de cadrage ne sont pas modifiés.

## Causes identifiées

- Les liens depuis la liste projet et les sources de contrôle ajoutaient `#search`
  et forçaient le mode recherche. Le navigateur ciblait donc une section intérieure.
- La fiche ouvrait par défaut son panneau tant que la ligne n'était pas confirmée.
- Le POST d'aperçu reconstruisait les cases des candidats sans leur état de sélection.
- Le récapitulatif exigeait de quitter la recherche pour enregistrer séparément
  une correction ; ce détour rechargeait la page et renouvelait les formulaires.

Les ancres des accès aux incomplets ont été retirées. Leur nouvel espace de travail
n'utilise pas les identifiants historiques `search`/`correct` : même un ancien fragment
ne provoque pas de ciblage involontaire. Aucun autofocus ou correctif de scroll
n'est ajouté à l'ouverture. Le retour en haut est réservé au succès de confirmation.

## Interface et état utilisateur

L'avertissement conserve les anomalies et présente la référence et la tolérance
dynamiques. La tolérance est celle de `campaign.metadata.tolerance`, comme dans
`confirm_inventory_link` (repli existant à `0.01`), sans la remplacer par les
`0.05` de l'exemple ni utiliser une tolérance de cadrage.

Les mises à jour utilisent Django, des fragments HTML et `fetch`, sans nouveau
framework. Les recherches remplacent uniquement les résultats ; les aperçus
remplacent uniquement le récapitulatif. Le formulaire de recherche et les modes
restent dans le DOM. Une erreur de correction indépendante remplace seulement
ce formulaire, sans toucher la recherche ou le récapitulatif de l'autre mode.

Une sélection locale à la page est conservée entre recherches, pages et retours.
Les identifiants sont soumis intégralement, avec le plafond métier existant de
100 écritures. Les critères restent dans l'URL ; aucun brouillon n'est sauvegardé
dans le stockage local du navigateur. Les formulaires ordinaires permettent un
repli sans JavaScript, avec rechargements.

Les contrôles sont désactivés pendant l'envoi et un indicateur signale le traitement.
Une réponse échouée ou non vérifiable ne déclenche aucun nouvel envoi automatique.
Le même identifiant de demande reste disponible pour un nouvel essai idempotent.
Après confirmation, le contenu de la fiche est remplacé par sa version relue en
base : contexte, sources, contrôles, décisions, historique et tag courant.

## Persistance et intégrité

`IncompleteWorkflowForm` décrit une correction envisagée et sa justification.
`validate_adjustment`, extraite sans changement des règles de `correct_inventory`,
valide en lecture seule le signe, la précision, le motif et la justification.

`workflow_summary` crée une copie de la ligne et de son cache relationnel en
mémoire, puis appelle `selection_summary` avec une correction simulée.
Il n'effectue aucune écriture, même provisoire ou destinée à être annulée.
La disponibilité présentée est celle des contrôles actuels ; la capacité finale
reste à vérifier après application effective des opérations.

`confirm_workflow` prend les verrous existants et réutilise successivement
`correct_inventory` puis `confirm_inventory_link` dans une transaction commune.
La correction ne persiste donc pas si l'affectation échoue, y compris pour un
commentaire absent, une indisponibilité, une version périmée ou une double affectation.
Les deux services conservent leurs événements d'audit, calculs et contrôles.

L'UUID de correction est dérivée de celle de la demande finale. L'événement LINK
créé dans la transaction porte l'empreinte complète de cette demande, complétée
avant commit : un doublon identique ne réapplique rien, et une UUID réemployée
avec un autre contenu est refusée. Aucun ancien événement d'audit n'est réécrit.

Le mode indépendant conserve son point de persistance explicite et sa possibilité
d'annulation. Le tag de réussite repose sur le lien courant ou la décision
validée actuelle ; il ne supprime aucun défaut de la photographie Atlas.

## Fichiers et composants

- Services : `reconciliation/business.py` (validation pure partagée),
  `reconciliation/incomplete_workflow.py` (simulation et composition atomique).
- Formulaires/vues : `business_forms.py`, `business_views.py`.
- Fiche : `templates/reconciliation/inventory_detail.html` et
  `inventory_detail_content.html` (rendu commun intégral/partiel).
- Composants : `incomplete_workspace.html`, `incomplete_candidates.html`,
  `incomplete_summary.html`, `incomplete_correction.html`.
- Interface : `static/js/incomplete_workflow.js`, `static/css/incomplete_workflow.css`.
- Liens entrants : `incomplete_project.html`, `atlas_control_lines.html`.
- Tests : `test_incomplete_workflow.py`, scénario ajouté à
  `test_incomplete_concurrency.py`, `tests/check_incomplete_workflow_browser.py`.
- Guide : `guide_utilisateur_rapprochements.md`.

Aucune migration, variable d'environnement ou dépendance supplémentaire.
La suppression préexistante de `docs/cadrage_exhaustif_comparaison.json` ne fait
pas partie de cette évolution et a été laissée telle quelle.

## Validation

- Suite élargie : **138 tests exécutés, 137 réussis et un scénario PostgreSQL
  ignoré sous SQLite**, couvrant incomplets, business, revue, navigation, contrôles
  de montants et cadrage.
- Contrôle final ciblé après les ajustements de rendu : **43 tests réussis**.
- Deux scénarios de concurrence réelle sont maintenant prévus pour PostgreSQL :
  réservation concurrente classique et correction/confirmation intégrées, avec
  rollback de la correction du perdant. Ils sont ignorés sous SQLite.
- `makemigrations --check --dry-run` : aucun changement détecté.
- Recette Edge sur données fictives et base SQLite jetable : arrivée en haut,
  panneau fermé, recherche, sélection sur plusieurs pages, retour conservé,
  modes, erreur de correction indépendante, panne réseau et reprise, aperçu sans
  persistance, annulation du brouillon, erreur finale conservant les saisies,
  double soumission et confirmation effective. Tag et anomalies revérifiés après
  rechargement. Rendu contrôlé en 1440 et 390 pixels, sans débordement horizontal
  global ; le tableau des candidats conserve son défilement interne.

Commande ciblée depuis la racine, avec `MATCHING_STORAGE_BACKEND=filesystem` :

```text
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py test reconciliation.test_incomplete_workflow reconciliation.test_incomplete_accounting reconciliation.test_incomplete_v2 reconciliation.test_amount_control_ux --settings=config.import_test_settings --noinput
```

Recette navigateur (Windows avec Edge installé) :

```text
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tests/check_incomplete_workflow_browser.py
```

Les artefacts sont sous `.work_app/incomplete-workflow-*/`, sans lecture ni écriture
de la base utilisateur. Les aperçus et les recherches restent paginés ; aucune
campagne complète n'est chargée côté navigateur.

## Points restant à vérifier en recette

Exécuter les deux tests de concurrence avec PostgreSQL et vérifier le rendu sous
le proxy de déploiement. La composition conserve deux recalculs métier dans une
transaction plus large : contrôler sa durée sur les pièces volumineuses réelles.
Les montants, droits, signatures, unicité des réservations et règles collectives
restent revérifiés par les services existants au moment de la confirmation.
