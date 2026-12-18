# Lot B — Interface d'export du JDD corrigé

Livraison du 18 décembre 2026. La page Export est raccordée au moteur
asynchrone du lot A et conserve l'accès exclusif aux superadministrateurs actifs.

## Parcours livré

- Quatre sections : périmètre, options, synthèse et génération, suivi et téléchargement.
  Deux colonnes sur grand écran, une colonne sur mobile.
- Choix de tous les projets ou d'un périmètre personnalisé. Menus compacts à
  cases natives, recherche insensible aux accents, sélection des résultats
  visibles, effacement et réinitialisation. Les combinaisons et intersections
  départements/projets restent calculées par le backend.
- Filtre matrice inchangé, format Excel fixe et campagne avec date de référence.
- Aperçu via `GET preview/`, différé de 300 ms après modification ; les anciennes
  réponses sont annulées/ignorées. Comptages réels des projets et lignes, indication
  des campagnes partielles, aucun pronostic de taille ou de durée.
- Création via `POST requests/`, CSRF conservé et doubles soumissions bloquées.
  Les refus d'occupation et de capacité sont affichés explicitement. Une réponse
  réseau ambiguë impose de retrouver l'état serveur avant de permettre une relance.
- Suivi des quatre états, indicateur animé indéterminé, actualisation toutes les
  cinq secondes pendant l'attente/la génération seulement. Arrêt des requêtes
  périodiques aux états terminaux, suspension en onglet masqué et arrêt à la sortie.
- Récupération de la dernière demande par `GET current/` à l'arrivée, notamment
  après reconnexion ; suivi par `GET <UUID>/`. Gestion des droits révoqués, erreurs,
  fichiers expirés/supprimés et possibilité de refaire une demande.
- Fichier disponible : nom, périmètre, taille réelle, date de génération et
  échéance ; téléchargement natif vers `GET <UUID>/download/`, après vérification
  du statut. Aucun `Blob` de plusieurs centaines de Mo dans le navigateur.
  Les téléchargements répétés restent possibles selon la conservation du lot A.

Le nombre de lignes est affiché avant génération. Il n'est pas persisté dans la
demande du lot A et n'est donc pas inventé dans la fiche d'un fichier retrouvé
après reconnexion. Aucun historique, archivage, annulation ou pilotage technique
du worker n'a été ajouté.

## Réutilisation et fichiers

Les variables de couleur, cartes, boutons, badges, navigation, icônes SVG et
styles de filtres d'Équinoxe sont réutilisés. Les sélecteurs emploient `details`,
`summary` et cases natives, avec fermeture extérieure/Échap et focus clavier.
Les animations respectent la préférence de réduction du mouvement. Les libellés
utilisent les traductions Django et les nombres/dates les formats de la langue
de la page ; les rafraîchissements automatiques ne prolongent pas la session.

Chemins relatifs à `app-suivi-reconciliation/` :

| Fichiers | Modification |
| --- | --- |
| `templates/reconciliation/exports.html` | Nouvelle page et raccordement aux URLs asynchrones |
| `templates/reconciliation/export_picker.html` | Sélecteur multiple recherchable |
| `static/css/jdd_export.css` | Mise en page responsive et états visuels, styles limités à Export |
| `static/js/jdd_export.js` | Aperçu, création, suivi, erreurs, expiration et téléchargement |
| `reconciliation/export_views.py` | Messages traduisibles, choix initiaux et aperçu GET au plafond asynchrone |
| `reconciliation/export_async_views.py` | Métadonnées du résultat et avertissement de campagne partielle |
| `reconciliation/export_jobs.py` | Horodatage exact de fin de génération/publication |
| `reconciliation/test_export_async.py`, `reconciliation/test_jdd_export_http.py` | Tests du raccordement et adaptation de l'attente sur l'aperçu GET |
| `tools/check_export_interface_browser.py`, `tools/export_interface_checks.js` | Recette Edge locale reproductible et captures |

Les ajustements backend se limitent au raccordement : statut enrichi de
`filename`, `projects`, `generated_at` ; aperçu enrichi de `partial` et refus
métier présentés sans trace technique. `generated_at` réutilise `heartbeat_at`,
désormais fixé à la publication réussie. Aucune migration nécessaire.

La nouvelle interface n'appelle plus le parcours de génération synchrone.
L'ancien POST reste compatible pour les appels historiques et leurs tests,
avec ses protections propres ; ses limites ne figurent plus dans la page.
Les paramètres du lot A, notamment **700 Mo**, et le contrat de 31 colonnes
n'ont pas changé. Les imports et les autres modules n'ont pas été modifiés.

## Validation ciblée

**41 scénarios automatisés distincts vérifiés : 34 réussis et 7 ignorés**,
répartis entre les suites HTTP existantes et le module asynchrone. Les sept
scénarios ignorés nécessitent PostgreSQL : ils avaient été validés au lot A
et n'ont pas été rejoués pour ce lot d'interface. Les suites lourdes et les
benchmarks n'ont pas été lancés.

Les nouveaux contrôles couvrent le rendu, les intersections et le filtre
matrice via l'API, la création et le contenu du véritable XLSX sélectionné,
les métadonnées et la récupération après reconnexion. Le test historique qui
attendait un refus de l'aperçu au plafond synchrone a été adapté : l'aperçu de
la page accepte désormais le plafond asynchrone, l'ancien POST reste borné.

La recette Edge utilise la véritable page rendue par Django, avec des réponses
API synthétiques hors connexion : **14 contrôles réussis à chacune des deux
largeurs 1 440 et 390 px**. Recherche, regroupement des requêtes, synthèse,
réinitialisation, double soumission/CSRF, quatre états, lien de téléchargement,
expiration, refus de stockage et absence de débordement sont vérifiés.
Les captures ont été inspectées visuellement, y compris les menus ouverts.
Les fichiers et les téléchargements réels sont vérifiés côté HTTP ; le navigateur
de recette ne se connecte à aucune base ou application déployée.

Ruff et `git diff --check` passent. Les tests utilisent uniquement des petites
fixtures ; les dépassements de seuil et erreurs sont simulés.

Pour reproduire la recette visuelle après génération de sa fixture :

```text
python app-suivi-reconciliation/manage.py test reconciliation.test_export_async.ExportAsyncTests.test_interface_renders_async_controls_and_visual_fixture --settings=config.import_test_settings --noinput
python app-suivi-reconciliation/tools/check_export_interface_browser.py .work_app/export-lot-b/interface.html docs/screenshots
```

Utiliser `IMPORT_TEST_POSTGRES=0` et `MATCHING_STORAGE_BACKEND=filesystem` pour
cette fixture SQLite isolée. La seconde commande utilise Edge local en mode
invisible, sans dépendance de navigateur supplémentaire.

## Captures et prérequis du lot C

Captures avec données synthétiques :

- [Page et fichier disponible — grand écran](screenshots/export-lot-b-1440.png).
- [Page et fichier disponible — mobile](screenshots/export-lot-b-390.png).
- [Sélecteur ouvert — grand écran](screenshots/export-lot-b-filters-1440.png).
- [Sélecteur ouvert — mobile](screenshots/export-lot-b-filters-390.png).

Le lot C doit appliquer la migration du lot A, démarrer le worker séparé,
configurer le stockage privé partagé, les ressources et la purge indépendante.
Sans worker, une demande reste en attente : l'interface ne lance aucun calcul
dans le processus web.

Les transferts volumineux via le proxy Clever Cloud, le stockage Cellar réel,
les arrêts/redéploiements et la capacité Linux restent à vérifier au lot C.
Le téléchargement natif peut encore rencontrer une erreur de transfert après
la vérification du statut ; le fichier reste retéléchargeable jusqu'à son échéance.
Aucun déploiement, service distant ou réglage d'infrastructure n'a été modifié.
