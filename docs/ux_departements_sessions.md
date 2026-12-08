# Tableau de bord par département et sessions utilisateurs

## Audit et périmètre

Le tableau de bord utilisait un paramètre `project`. Les départements existent
déjà dans `CampaignDepartment`, avec une politique historisée par campagne et
un filtre serveur commun aux listes métier. Les calculs de décisions courantes,
obsolescence et ODG sont conservés.

La session utilisait `SESSION_COOKIE_AGE=600` et `SESSION_SAVE_EVERY_REQUEST=True`.
Chaque requête repoussait donc l'expiration, y compris les actualisations
automatiques de suivi d'import. Aucun avertissement ou mécanisme de synchronisation
des onglets n'existait. Le formulaire de connexion pouvait conserver un ancien
jeton après la rotation CSRF d'une connexion dans un autre onglet.

## Tableau de bord

Le sélecteur remplace les projets par les départements des projets actifs
autorisés. « Tous les départements » est le défaut ; les associations absentes
ou non renseignées produisent « Sans département de rattachement ».
Un département inconnu ou inaccessible répond 404. L'ancien paramètre `project`
du tableau de bord est ignoré ; les autres sélecteurs de projets restent inchangés.

Le filtre partagé `department_filter` est appliqué au portefeuille avant les
indicateurs de décisions, taux, nombre de projets et statistiques ODG.
Les liens de navigation transmettent `department`. Les filtres de destination
réappliquent leurs droits habituels. Les tableaux de bord sans enrichissement
départemental restent utilisables via « Sans département », sans modifier les imports.

Pour éviter une régression, seule `metadata.department_policy` est extraite en SQL ;
les gros JSON de campagne et d'origine ne sont pas chargés par décision.
Les options et sous-requêtes utilisent les associations et index existants.

## Sessions : choix techniques

- Backend : `accounts.session_backend.SessionStore`, dérivé du backend DB Django.
  Table, signatures, cookies de session navigateur, auth et `clearsessions` conservés.
- Source de vérité : `django_session.expire_date`. La sauvegarde des données
  de session ne touche pas l'échéance, même pour des messages ou une réponse tardive.
- Renouvellement : `UPDATE` conditionnel sur une session non expirée, avec
  `Greatest(expire_date, nouvelle_échéance)` pour ne pas annuler une prolongation
  concurrente. Une session supprimée ne peut pas être recréée par une ancienne requête.
- Activité : navigation document réussie et actions métier ; interactions clavier,
  saisie, clics et défilement dans un onglet visible signalés par POST, au plus
  une fois toutes les 30 secondes. Les signaux reçus pendant une vérification sont
  mis en attente. Le choix dans la modale reste explicite.
- Requêtes automatiques : statut, vérification de connexion, appels AJAX et
  actualisation d'import marquée `_session_poll=1` ne renouvellent jamais le délai.
- Onglets : `BroadcastChannel` et événement `localStorage` transmettent des
  notifications, jamais le cookie de session. Un identifiant HMAC de corrélation
  distingue une session remplacée ; un ancien onglet ne peut pas prolonger ou
  déconnecter la nouvelle session avec cet ancien identifiant.
- Le statut serveur est revérifié toutes les 15 secondes dans les onglets visibles,
  au retour au premier plan et à la reprise de page. Les onglets cachés ne produisent
  pas d'activité ; leur minuterie et les notifications restent sans autorité serveur.
- Le compte à rebours combine l'heure serveur, le temps monotone et l'heure locale
  écoulée pour tenir compte de la veille. À zéro, le serveur confirme l'expiration
  avant la redirection vers la connexion ; une prolongation d'un autre onglet est respectée.
- Une panne réseau est affichée sans annoncer une prolongation qui n'a pas eu lieu.
  L'échéance serveur continue de s'appliquer, même si le navigateur est hors ligne.

Les endpoints `/session/statut/` et `/session/connexion/` sont des GET non cachables.
`/session/prolonger/` et `/session/deconnexion/` exigent POST et CSRF. Les URL sont
construites par `reverse`, notamment sous un préfixe de proxy Onyxia.
Pendant une maintenance active, seuls les gestionnaires déjà autorisés au pilotage
peuvent utiliser ces endpoints de session ; les accès métier restent bloqués.
La sonde autonome ne consulte aucune session, même en cas de panne totale de base.

## Connexion et CSRF

Au clic sur « Se connecter », le formulaire récupère un jeton CSRF actuel via une
requête de même origine. Si un autre onglet a déjà établi la session, il rejoint
le parcours habituel de connexion/retour sécurisé sans renvoyer le mot de passe.
Sinon, Django traite le formulaire avec ses vérifications normales.

Un POST de connexion périmé reste rejeté avec un statut 403, mais présente un
formulaire frais et un message explicite. Aucun mot de passe n'est réaffiché ou
rejoué. Les autres erreurs CSRF et le contrôle d'origine restent inchangés.
Cette correction couvre les formulaires anciens ; elle ne remplace pas la bonne
configuration de `CSRF_TRUSTED_ORIGINS` et du proxy sur les environnements déployés.

## Configuration et déploiement

| Paramètre | Valeur | Usage |
| --- | --- | --- |
| `SESSION_IDLE_TIMEOUT_SECONDS` | `1800` | Variable d'environnement, entier strictement positif |
| `SESSION_IDLE_WARNING_SECONDS` | `120` | Réglage Django de l'avertissement, borné à la durée totale |
| `SESSION_ENGINE` | `accounts.session_backend` | Backend DB réutilisant les sessions existantes |
| `SESSION_SAVE_EVERY_REQUEST` | `False` | Les requêtes automatiques ne repoussent pas l'expiration |
| `SESSION_EXPIRE_AT_BROWSER_CLOSE` | `True` | Politique de cookie navigateur conservée |

`.env.example` et les manifests Kubernetes dev/préprod/prod exposent la durée.
Clever Cloud utilise la même variable, sans adaptation du worker ou du stockage S3.
Déployer le même code et la même configuration sur toutes les instances web ;
éviter une coexistence durable avec l'ancien backend qui renouvelait chaque requête.
Les sessions existantes restent lisibles et leur prochain renouvellement reconnu
applique la nouvelle durée. Aucune migration ni modification d'import n'est nécessaire.

## Fichiers principaux

- Tableau de bord : `dashboard/views.py`, `dashboard/tests.py`, `templates/dashboard/index.html`.
- Sessions : `accounts/session_backend.py`, `session_idle.py`, `session_views.py`, `accounts/tests.py`.
- Routage/configuration : `config/settings.py`, `config/urls.py`, `.env.example`, manifests Kubernetes.
- Interface : `templates/accounts/session_dialog.html`, `base.html`, `admin/base_site.html`,
  `registration/login.html`, `static/js/session_idle.js`, `session_login.js`, `static/css/session.css`.
- Polling existant : `static/js/workspace.js`, ajout du marqueur sans modification des imports.
- Tests existants : attente de filtre départemental dans `test_review.py` ; champs
  déjà requis ajoutés au faux job de `imports_app/test_progress.py`, sans changer le worker.
- Recette navigateur : `tests/check_session_browser.py` ; données fictives et SQLite isolé
  sous `.work_app`, sans accès à la base utilisateur.

## Validation et limites

Les tests serveur couvrent les indicateurs et droits départementaux, l'absence
d'information, les liens, l'obsolescence, la pagination et les parcours métier ;
les sessions couvrent l'expiration, le renouvellement, le polling, les écritures
tardives, le logout partagé, le refus après expiration et la protection CSRF.
Les horloges sont simulées, sans attente de 30 minutes.

La recette de non-régression couvre aussi les parcours de revue, filtres,
inventaires, cadrage, maintenance et actions/suivi des imports.
Résultat : **128 tests de non-régression réussis** sous SQLite. Après le dernier
ajustement ciblé du traitement CSRF, les **13 tests d'authentification** passent
également (cette suite recouvre une partie de la précédente).

Commande de non-régression depuis la racine, avec
`MATCHING_STORAGE_BACKEND=filesystem` dans l'environnement :

```text
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py test accounts.tests dashboard.tests maintenance.tests reconciliation.test_review reconciliation.test_journey reconciliation.test_column_filters reconciliation.test_incomplete_v2 reconciliation.test_accounting_ux reconciliation.test_inventory_projects imports_app.test_progress imports_app.test_job_actions --settings=config.import_test_settings --noinput
```

La recette Edge utilise une durée de 15 secondes et un avertissement à 5 secondes :
deux onglets, formulaire de connexion ancien, activité clavier réelle, modale,
prolongation sans perte de saisie, expiration sans réponse, logout réel, actualisation
automatique non renouvelante et reprise d'un onglet gelé. Captures en 1440 et 390 pixels.
Tous ces scénarios sont réussis. Lancer la recette avec
`app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tests/check_session_browser.py`
sur Windows avec Edge installé. Le contrôle de migrations ne détecte aucun changement.

SQLite est testé ici. Les requêtes ORM utilisées sont compatibles PostgreSQL,
mais une recette multi-instance PostgreSQL/Clever Cloud reste nécessaire.
Chaque navigation reconnue renouvelle la ligne de session ; les contrôles de statut
ne font que la lire. L'affinité de serveur n'est pas nécessaire puisque l'échéance
reste en base partagée. Les imports, règles de validation, verrous et agrégats métier
ne sont pas modifiés.
