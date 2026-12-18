# Complément du lot B — Suivi réel et annulation

Livraison du 18 décembre 2026. Les ajouts visuels sont exclusivement dans le
pavé « Suivi de l’export ». Les trois blocs de sélection, leurs dimensions,
leurs couleurs et la disposition responsive du lot B sont conservés.

## Fonctionnalités

- **En attente** : date de création, temps écoulé et message indiquant que la
  génération n'a pas démarré. Après le seuil existant `EXPORT_STALE_SECONDS`,
  avertissement discret de prise en charge tardive, sans conclure à une panne du worker.
- **En cours** : heure effective de démarrage, horloge locale alimentée par la
  durée serveur, lignes écrites/total, pourcentage réel des lignes et barre de
  progression. Étapes : préparation, écriture Excel, finalisation/compression,
  mise à disposition. Le total est calculé dans la photographie transactionnelle
  utilisée par l'export, et non repris d'un aperçu éventuellement ancien.
- **Finalisation** : les lignes peuvent être à 100 % pendant la compression
  ou la publication ; le fichier reste indisponible et l'étape est explicite.
- **Disponible** : présentation précédente complétée par le nombre de lignes
  effectivement exportées et la durée totale, publication comprise.
- **Annulation** : bouton secondaire et confirmation native. « Annulation en
  cours » reste un état transitoire dérivé de la demande d'arrêt ; « Annulé »
  est un nouvel état terminal distinct d'Échec. Une nouvelle demande est possible
  après libération effective du créneau, sous réserve des quotas existants.

L'actualisation serveur reste celle du lot B, toutes les cinq secondes pendant
un traitement actif. L'horloge s'actualise chaque seconde sans requête réseau.
Les timers s'arrêtent aux états terminaux et à la sortie de page ; l'état est
retrouvé après navigation/reconnexion. Aucun pourcentage de durée ou de compression
n'est estimé. Pour les fichiers antérieurs à cette migration, les statistiques
absentes restent non affichées.

## Mécanismes réutilisés et garanties

Le writer signale une ligne seulement après son écriture effective dans la feuille.
Sur PostgreSQL, le compteur reste en mémoire entre deux publications de statistiques :
une écriture avec le heartbeat existant (cinq secondes par défaut), plus les
changements d'étape et les vérifications finales. Il n'y a pas une écriture SQL
par ligne. La connexion indépendante du moniteur publie le suivi hors de la
transaction de lecture cohérente. Un léger retard de remontée des compteurs est
donc normal ; le résultat disponible conserve le compte exact.

La demande d'annulation est sérialisée avec la prise en charge et la publication :

1. En attente, la demande passe immédiatement à Annulé, libère son créneau et
   sa réservation ; elle ne peut plus être prise en charge.
2. En cours, seul `cancel_requested_at` est enregistré. Créneau, réservation et
   verrou restent occupés. Le superviseur détecte la demande à son contrôle
   existant toutes les 0,5 seconde, arrête son sous-processus, attend sa fin et,
   au besoin, force son arrêt après les cinq secondes de grâce existantes.
3. Le contrôle coopératif du générateur reconnaît également l'annulation, y
   compris dans les contrôles d'écriture du ZIP. Avant et après publication,
   la garde interdit de passer à Disponible si une annulation a été acceptée.
4. Après arrêt de la génération et acquisition du verrou global, récupération
   et purge effacent les temporaires et l'éventuel résultat publié partiellement,
   puis marquent Annulé et libèrent le créneau. Si le stockage ne répond pas,
   la réservation est conservée jusqu'au succès d'une purge ultérieure.

Chaque sous-processus reçoit désormais l'UUID exact de la demande à traiter.
Ainsi, un ancien lancement retardé ne peut pas récupérer une nouvelle demande
créée après l'annulation de la précédente. Le superviseur ne signale que le
processus qu'il a lancé, sans PID client ni commande système fournie par l'utilisateur.

Si la publication gagne la course et que le fichier est déjà Disponible,
l'annulation est refusée explicitement. Les téléchargements en cours ne sont
pas concernés ; leur interruption reste une action du navigateur.

Les endpoints restent réservés au propriétaire superadministrateur actif et
protégés par CSRF pour l'annulation. Le statut technique et l'arrêt restent
accessibles à ce propriétaire après un changement de campagne ; les contrôles
complets de campagne et de maintenance restent appliqués à la délivrance du
fichier. Aucun accès aux données n'est ouvert par cette distinction.

## Fichiers et migration

Chemins relatifs à `app-suivi-reconciliation/` :

| Fichiers | Objet |
| --- | --- |
| `reconciliation/export_models.py` | Début/fin, demande d'arrêt, lignes, étape et état Annulé |
| `reconciliation/migrations/0042_remove_exportrequest_export_state_matches_slot_and_more.py` | Six champs, état `CANCELLED` et adaptation de la contrainte du créneau |
| `reconciliation/export_jobs.py` | Statistiques, annulation sérialisée, récupération et nettoyage |
| `reconciliation/jdd_export.py`, `reconciliation/corrected_jdd_excel.py` | Remontée du total cohérent, lignes effectivement écrites et étape de compression |
| `reconciliation/management/commands/export_worker.py`, `run_export.py` | Arrêt du sous-processus et prise en charge ciblée par UUID |
| `reconciliation/export_async_views.py`, `reconciliation/urls.py` | Métadonnées de suivi et `POST /rapprochements/exports/async/<UUID>/cancel/` |
| `reconciliation/export_views.py` | Libellés traduisibles du pavé de suivi |
| `templates/reconciliation/exports.html` | Ajouts uniquement dans le pavé de suivi |
| `static/js/jdd_export.js`, `static/css/jdd_export.css` | Horloge, progression et confirmation ; CSS supplémentaire limité à `.export-tracking` |
| `reconciliation/test_export_progress_cancel.py` | Tests ciblés, concurrence et arrêt réel |
| `tools/check_export_interface_browser.py`, `tools/export_tracking_checks.js` | Comparaison visuelle et captures des états |

Avant utilisation, arrêter les anciens workers d'export, appliquer
`python app-suivi-reconciliation/manage.py migrate --noinput`, puis lancer web
et worker d'export avec la même version. Les commandes de worker et de purge
du lot A sont conservées. Aucune infrastructure n'a été modifiée dans ce lot.

Les règles de reconstruction, la lecture par lots, le contrat Excel de 31 colonnes,
les protections de cohérence, les adaptateurs de stockage, les paramètres de
dimensionnement (dont **700 Mo**) et le worker d'import ne sont pas modifiés.

## Tests et recette

- **SQLite : 42 tests, 34 réussis et 8 ignorés**, en environ 11 secondes hors
  création de la base. Suites export asynchrone, nouveau suivi/annulation et writer.
- **PostgreSQL 18 jetable : 34 tests réussis**, en environ 41 secondes hors
  création de la base, dont les tests de verrouillage existants et les nouvelles
  courses annulation/prise en charge et annulation/publication.
- Vérifications complémentaires réussies : suivi/annulation après changement
  de campagne sur PostgreSQL ; réservation conservée en cas d'échec du nettoyage
  puis libérée après purge sur SQLite. La fixture de la page a également été régénérée.
- Le test d'arrêt réel lance le vrai superviseur et son vrai sous-processus sur
  la base PostgreSQL isolée, avec une pause artificielle dans l'écriture puis
  dans la finalisation. Il vérifie que le processus est terminé avant le résultat
  terminal, que le créneau et la réservation sont libérés et que les fichiers
  ont disparu. Aucune génération massive n'est nécessaire.
- Contrôles de propriétaire, révocation, CSRF, annulation idempotente, refus sur
  fichier déjà disponible, compteurs exacts, étapes, reconnexion, nouveau lancement
  et interdiction de reprendre une demande annulée.
- Ruff, `makemigrations --check --dry-run` et `git diff --check` réussis.

Recette Edge hors connexion sur la page Django réelle, avec données de suivi
synthétiques : **11 contrôles réussis à 1 440 px et à 390 px**. Les coordonnées
et dimensions des trois sections de gauche sont comparées à la page d'avant
modification : égalité constatée sur les deux résolutions. Les captures des
différents états ont été inspectées visuellement. Les requêtes réelles, compteurs
et processus sont vérifiés par les tests serveur ; cette recette visuelle ne se
connecte à aucun environnement déployé.

## Captures

| État | Ordinateur | Mobile |
| --- | --- | --- |
| En attente, avertissement | [Capture](screenshots/export-b-bis/tracking-waiting-1440.png) | [Capture](screenshots/export-b-bis/tracking-waiting-390.png) |
| Écriture et progression | [Capture](screenshots/export-b-bis/tracking-running-1440.png) | [Capture](screenshots/export-b-bis/tracking-running-390.png) |
| Finalisation à 100 % des lignes | [Capture](screenshots/export-b-bis/tracking-finalizing-1440.png) | [Capture](screenshots/export-b-bis/tracking-finalizing-390.png) |
| Mise à disposition | [Capture](screenshots/export-b-bis/tracking-publishing-1440.png) | [Capture](screenshots/export-b-bis/tracking-publishing-390.png) |
| Annulation en cours | [Capture](screenshots/export-b-bis/tracking-cancelling-1440.png) | [Capture](screenshots/export-b-bis/tracking-cancelling-390.png) |
| Annulé | [Capture](screenshots/export-b-bis/tracking-cancelled-1440.png) | [Capture](screenshots/export-b-bis/tracking-cancelled-390.png) |
| Disponible et statistiques | [Capture](screenshots/export-b-bis/tracking-ready-1440.png) | [Capture](screenshots/export-b-bis/tracking-ready-390.png) |
| Échec | [Capture](screenshots/export-b-bis/tracking-failed-1440.png) | [Capture](screenshots/export-b-bis/tracking-failed-390.png) |

Comparaison de la page entière : [avant ordinateur](screenshots/export-lot-b-1440.png),
[après ordinateur](screenshots/export-b-bis/export-b-bis-1440.png),
[avant mobile](screenshots/export-lot-b-390.png),
[après mobile](screenshots/export-b-bis/export-b-bis-390.png).

## Réserves

Les validations PostgreSQL et l'arrêt du processus ont été exécutés localement.
La recette Linux/Onyxia/Clever Cloud, Cellar réel et les arrêts lors d'un
redéploiement restent au lot C. Une perte complète du superviseur, de la base
ou du stockage peut différer la confirmation et le nettoyage jusqu'au retour
du worker ou de la purge indépendante ; l'interface ne déclare pas l'arrêt acquis
sur la seule demande de l'utilisateur.

Les versions web/worker doivent être déployées ensemble : un ancien worker
ne connaît pas cette demande d'annulation. Aucun benchmark massif ni changement
des imports ou des infrastructures n'a été réalisé.
