# Export JDD corrigé : audit et restriction des accès

Audit du 17 décembre 2026. Seule la restriction aux superadministrateurs est
implémentée. Aucune infrastructure ni règle de retraitement n'est modifiée.
Les constats ci-dessous viennent du dépôt ; les environnements déployés n'ont
pas été inspectés. Aucun export massif ni nouveau benchmark n'a été lancé.

## Existant vérifié

| Composant | État constaté et preuve |
| --- | --- |
| Parcours HTTP | Une seule route JDD, `reconciliation:exports`, `/rapprochements/exports/` (`reconciliation/urls.py`). GET sélection/aperçu, POST génération et téléchargement dans la même requête (`export_views.py`). |
| Interface | Template `templates/reconciliation/exports.html`, CSS et JS `jdd_export.*`. Sélection explicite du portefeuille entier, départements, projets ; intersection département/projet ; filtre avec/sans matrice déjà exploité par l'interface. |
| Contrat et reconstruction | Contrat de 31 colonnes dans `reconciliation_contract/corrected_jdd.py`. Reconstruction métier dans `reconciliation/corrected_jdd.py`, sans modification dans cette intervention. Campagnes anciennes : avertissements et export partiel selon les informations disponibles. |
| Lecture | Itérateur SQL, lots par défaut de 250 observations, contexte décisionnel par lot ; lignes générées également parcourues par itérateur. Pas de chargement intégral du JDD. La liste des projets et leurs départements est toutefois chargée pour le formulaire. |
| Excel | `corrected_jdd_excel.py` : `Workbook(write_only=True)`, cellules écrites progressivement ; XML temporaire de feuille puis XLSX final dans `TemporaryFile`. Contrôle du compte exact, du typage et de la précision. |
| Cohérence | `jdd_export.py` : transaction de lecture, PostgreSQL REPEATABLE READ READ ONLY, garde de conservation `retention_gate.consumer`, contrôle final par connexion indépendante. Ne pas remplacer ces mécanismes par une simple lecture paginée sans photographie cohérente. |
| Habilitations et sélection | Sélection signée, liée au compte, à la campagne et aux projets, valable 900 secondes ; CSRF sur POST. Relecture des droits avant génération et juste avant délivrance. |
| Stockage/téléchargement | Fichier privé local temporaire, finalisé avant `FileResponse`, cache `private, no-store`. Fermeture par la réponse après transfert, fermeture sur exception ; nettoyage du XML temporaire dans le writer. Aucun artefact export durable, aucune URL publique. |
| Suivi et erreurs | Erreurs HTTP et messages pour refus métier, capacité, droits et indisponibilité ; journalisation des erreurs inattendues. La synthèse de reconstruction décrit l'état métier, pas la progression persistante d'un job. |
| Asynchrone | Aucun modèle, file ni worker de jobs d'export JDD. Aucun historique, endpoint de progression, annulation, suppression ou reprise d'exports. Une coupure/redémarrage n'offre pas de fichier récupérable ; la demande doit être relancée. |

Le backend dispose donc déjà d'une reconstruction progressive et d'un writer
réutilisables. Aucun moteur asynchrone d'export caché derrière l'interface n'a
été identifié. Les mécanismes asynchrones existants appartiennent aux imports.

## Limite de 1 000 lignes et acquis du lot 4C

`config/settings.py` et `jdd_export.py` fixent les plafonds par défaut à
**1 000 lignes, 20 secondes et 32 Mio**. La durée est bornée à 20 secondes même
si le service reçoit un réglage supérieur ; les settings refusent également
ce dépassement. La taille est contrôlée après finalisation du XLSX, pas avant
la consommation du disque temporaire. Le délai applicatif est coopératif.

La limite est une protection du parcours web synchrone, pas une limite Excel
(1 048 575 lignes de données) ni une pagination de téléchargement. Le refus
intervient dès l'aperçu et est revérifié lors de la génération.

Le document existant [dimensionnement 4C](lot_4c_dimensionnement_exports.md)
rapporte les mesures synthétiques Windows du 15 décembre :

- 300 000 lignes : 441,92 s, XLSX 42,21 Mio, temporaire maximal 490,80 Mio,
  RSS 105,93 Mio ; mémoire privée engagée Windows 763,15 Mio.
- Deux exports de 10 000 lignes dépassent le budget de 20 secondes.
- Le relèvement à 5 000 lignes est une proposition ; il n'a pas été appliqué.

Ces résultats sont des **preuves documentées antérieures**, pas des mesures
rejouées ici ni une certification Onyxia/Clever Cloud. Le pipeline a déjà
produit 300 000 lignes dans le banc adapté ; le service courant les refuse.
Au-delà de 300 000 lignes, temps, disque, distribution des données et transferts
restent à valider. La mémoire bornée par lots ne garantit pas à elle seule une
capacité globale suffisante. Les générations HTTP ne sont pas sérialisées par
un verrou exclusif d'export.

## Sécurisation réalisée

- Menu latéral : lien « Exports » rendu uniquement sous `user.is_superuser`.
- Vue GET/POST : compte actif et `is_superuser=True` obligatoires ; refus 403
  pour un utilisateur connecté non autorisé, redirection login pour un anonyme.
- Service `authorize()` : relit en base le compte actif et superadministrateur
  avant la reconstruction ; un appel direct au générateur ne contourne pas la règle.
- `final_authorization()` : contrôle indépendant du compte actif et du statut
  superadministrateur avant la délivrance, y compris si le statut a été révoqué
  pendant la génération. Le contrôle final de portefeuille devenu inaccessible
  aux non-superusers est retiré ; les superusers ont déjà un périmètre global.
- Les protections de campagne, maintenance, capacité, sélection et CSRF restent
  actives. Aucun décorateur générique ni `projects_for()` n'a été modifié.

La route unique couvre toutes les actions JDD existantes. Aucune action
asynchrone fictive n'a été ajoutée pour sécuriser un mécanisme inexistant.
Les exports de campagne, audit, conservation et base JSON sont des routes
distinctes ; leurs permissions ne sont pas modifiées. Les futurs exports de
matrices ne sont pas soumis à cette restriction par un mécanisme commun.

## Compatibilité multi-environnements : constat et cible proposée

Le parcours synchrone dépend de Django, de la base et d'un temporaire local ;
il n'assure pas la persistance des fichiers après redémarrage. La restriction
des accès ne dépend d'aucune plateforme.

Les imports disposent déjà de `MatchingJob`, de `imports_app/jobs.py`, de la
commande `matching_worker` et de `imports_app/storage.py` : verrou de session
PostgreSQL, heartbeat, tentatives, reprise et gestion SIGTERM ; stockage
filesystem/PVC ou S3 Cellar avec retries bornés. Ces composants sont couplés au
cycle de vie des imports : leur réutilisation exige une extraction ciblée des
primitives techniques, pas l'ajout d'exports à leur file métier.

| Commun à réutiliser/construire | Onyxia : adaptation proposée | Clever Cloud : adaptation proposée |
| --- | --- | --- |
| Même reconstruction et writer ; même modèle de job d'export persistant en PostgreSQL | Les manifests `k8s/{dev,preprod,prod}/deployment.yaml` utilisent déjà un sidecar `matching-worker` et un PVC d'imports partagé avec le web. Ajouter plus tard un exécuteur d'export isolé. | `docs/imports_clever_cloud.md` décrit `MATCHING_JOB_RUNNER=supervised` et `CC_WORKER_COMMAND` pour les imports. Prévoir un exécuteur dédié sans remplacer cette commande. |
| Interface de stockage privée : publier, ouvrir en flux, supprimer ; reprendre les primitives S3/retries existantes en séparant les espaces imports/exports | PVC durable dédié partagé web/export dans le même pod ; hors pod, vérifier le mode d'accès ou utiliser S3 partagé. Temporaire disque borné distinct. | Résultats durables dans Cellar privé ; disque local réservé à la fabrication. Backend et clé enregistrés par job, indépendants du processus et des redémarrages. |
| Claim atomique, verrou global propre aux exports, heartbeat, publication idempotente et purge | Ressources CPU/RAM, quota `emptyDir`, montage PVC et variables export à prévoir dans les manifests | Ressources de l'exécuteur, accès Cellar et variables export à prévoir dans la configuration de l'application dédiée |

Aucune configuration distante n'a été vérifiée : la présence d'un manifeste
ou d'une procédure ne prouve pas l'état du déploiement. Aucun fichier
d'infrastructure ni variable d'environnement déployée n'est modifié ici.

## Architecture cible recommandée — non implémentée

1. Conserver les filtres existants et moderniser le parcours avec les composants
   visuels d'Équinoxe. POST crée une demande ; historique consultable après
   reconnexion avec périmètre, campagne, date, progression, échéance et résultat.
2. Ajouter un job d'export avec états attente, en cours, prêt, échec, annulé,
   obsolète, expiré ; propriétaire, paramètres figés, tentative, heartbeat,
   progression, backend/clé, taille et empreinte. Définir une révision métier
   couvrant les changements pertinents : le compteur d'import ne suffit pas.
3. Exécuter un seul export globalement, avec un verrou distinct de celui des
   imports ; file bornée et worker dédié. Réutiliser la reconstruction, le writer
   et les gardes de cohérence/droits, avec des budgets propres au différé.
   Ne pas relever seulement le plafond du service HTTP actuel.
4. Après interruption, supprimer le temporaire et régénérer depuis le début
   avec une nouvelle photographie cohérente ; ne pas prétendre reprendre un ZIP
   Excel partiel. Détecter les jobs abandonnés et borner les nouvelles tentatives.
   Annulation coopérative et contrôle de session/verrou avant publication.
5. Publier uniquement un fichier final vérifié sur stockage durable privé.
   Recontrôler le superuser actif à la prise en charge, à la publication et à
   chaque consultation/téléchargement/annulation/suppression. Refuser un résultat
   devenu obsolète. Le téléchargement Django doit contrôler les droits avant
   ouverture du flux ; les octets déjà transmis ne sont pas révocables.
6. Proposition de rétention : fichier 24 h, refus immédiat après expiration,
   purge horaire et métadonnées 30 jours. Quotas, erreurs de purge et temporaires
   orphelins doivent être suivis. Durées à valider.

Le budget initial déjà proposé par le lot 4C (une génération, limite mémoire
2 Gio, disque temporaire 2 Gio, stockage durable 10 Gio, délai 15 min et fichier
64 Mio) constitue une hypothèse de départ. Le support de **plus de 300 000
lignes** exige une recette dédiée sur les deux cibles avant ouverture ; ne pas
présenter le volume précédemment mesuré comme un nouveau plafond fonctionnel.

## Prochains lots proposés

| Lot | Résultat et critère de validation |
| --- | --- |
| A — Jobs et cohérence | Modèle export, révision pertinente, file bornée, claim/verrou, heartbeat, annulation et reprise par régénération ; droits testés à chaque action. |
| B — Exécution et stockage | Worker export séparé, extraction minimale des primitives communes aux imports, adaptateurs PVC/Cellar, publication atomique du résultat, purge et quotas ; reprise après redémarrage testée. |
| C — Interface | Sélection existante modernisée, historique, progression et téléchargement ; cohérence graphique Équinoxe et contrôle d'accès complet. |
| D — Déploiement et capacité | Adaptations propres à chaque plateforme puis recette Linux au-delà de 300 000 lignes, concurrence, disque plein, perte réseau et SIGTERM ; vérifier que les imports restent disponibles. |

Ces lots nécessitent la validation préalable prévue par le prompt.

## Vérification

Les nouveaux tests couvrent les profils ordinaire/staff/superuser avec ou sans
staff, le menu depuis le cadrage comptable, GET/POST directs, les anonymes,
la relecture des droits en base, le compte inactif et la fermeture du temporaire
après révocation. Les tests existants de révocation utilisent désormais la
perte du statut superuser plutôt que la perte d'un portefeuille.

Le scénario SQLite de révocation après écriture neutralise uniquement la
transaction de photographie pour permettre l'écriture simulée ; il vérifie
le contrôle indépendant final et le nettoyage. Les deux tests de concurrence
réelle PostgreSQL sont conservés, mais ignorés dans cette recette SQLite.

Commandes depuis la racine, base SQLite synthétique isolée :

```powershell
$env:IMPORT_TEST_POSTGRES='0'
$env:MATCHING_STORAGE_BACKEND='filesystem'
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py test reconciliation.test_jdd_export_http reconciliation.test_corrected_jdd_excel reconciliation.test_database_export reconciliation.test_matrix --settings=config.import_test_settings --noinput
app-suivi-reconciliation/.venv/Scripts/ruff.exe check app-suivi-reconciliation/reconciliation/export_views.py app-suivi-reconciliation/reconciliation/jdd_export.py app-suivi-reconciliation/reconciliation/test_jdd_export_http.py
git diff --check
```

Résultat final ciblé : **36 tests découverts, 33 réussis et 3 ignorés**
(préconditions PostgreSQL), aucun échec ; contrôle système Django sans anomalie.
Ruff et `git diff --check` réussis. Les exports de test restent limités aux
petites fixtures synthétiques et au test existant de frontière de 1 000 lignes.

Les suites élargies révèlent deux échecs hors parcours export, à conserver comme
réserves de validation :

- `CampaignTests.test_absences_are_reported_by_batch_without_reusing_previous_metadata` :
  présence d'une requête `COUNT` interdite par l'assertion ; reproduit seul.
- `AccountingTests.test_list_cost_and_pagination_on_large_materialized_campaign` :
  15 requêtes pour une assertion strictement inférieure à 15.

Ces tests et leur code métier n'ont pas été modifiés. Leur cause n'est pas
attribuée à cette restriction sans investigation supplémentaire. Aucun test
des plateformes réelles ni concurrence PostgreSQL n'est revendiqué.
