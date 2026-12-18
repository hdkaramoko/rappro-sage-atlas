# Export JDD : simplification et dimensionnement

Étude du 18 décembre 2026, sans implémentation, test ni nouveau benchmark.
Sources : [audit des accès](export_jdd_audit_acces_20261217.md),
[dimensionnement 4C](lot_4c_dimensionnement_exports.md),
[mesures détaillées](lot_4c_mesures_exports.json), code et manifests du dépôt.
Les configurations réellement déployées n'ont pas été inspectées.

## Décision proposée

**Retenir un export asynchrone minimal commun aux deux plateformes.**
Le synchrone est envisageable sur Onyxia après configuration et vérification
de toute la chaîne HTTP ; il ne convient pas à Clever Cloud avec son proxy standard.
La documentation Clever Cloud annonce un délai de **180 secondes** pour les
opérations backend et propose un worker ou un load balancer personnalisé pour
les opérations longues. Aucun réglage applicatif ne relève cette limite du
proxy mutualisé. L'exception commerciale est possible, mais ajoute une
dépendance d'infrastructure sans simplifier le parcours.
[Source Clever Cloud](https://www.clever.cloud/developers/doc/find-help/troubleshooting/#network).

La génération actuelle n'envoie le fichier qu'une fois le XLSX finalisé :
300 000 lignes ont déjà demandé 442 secondes dans le banc 4C. Le blocage
Clever Cloud existe donc avant même l'objectif de 30 minutes. Ajouter des
octets de maintien de connexion au téléchargement XLSX n'est pas une solution
compatible avec le parcours actuel et sa validation avant délivrance.

Cette recommandation remplace la cible plus riche de l'audit précédent :
**aucun archivage, versionnement, historique utilisateur ou calcul
d'obsolescence métier à construire**. Les contrôles existants de campagne,
maintenance et droits restent obligatoires.

## Limites et modifications nécessaires

| Couche | Constat et nature | Modification ou réserve |
| --- | --- | --- |
| Application | `config/settings.py` : 1 000 lignes, 20 s, 32 Mio. Le service `reconciliation/jdd_export.py` impose aussi `min(20, réglage)`. Configurable pour lignes/taille ; modification de code nécessaire pour durée. | Cible : 1 048 575 lignes de données, 500 000 000 octets (500 Mo décimaux), 1 800 s de génération. Retirer les deux contraintes à 20 s. |
| Excel | Une feuille, 31 colonnes ; contrat et writer imposent 1 048 575 lignes de données plus l'en-tête. | Conserver cette limite technique, sans plafond intermédiaire à 300 000 lignes. Le support de plusieurs feuilles serait une évolution de contrat hors étude. |
| Writer | `write_only=True`, XML temporaire puis ZIP final. Taille contrôlée seulement après compression ; délai coopératif entre lignes et après sauvegarde. | Contrôler espace libre et budget disque pendant la fabrication ; borner aussi compression et transfert stockage. Prévoir un arrêt supervisé du processus si le délai coopératif ne suffit pas. |
| Django / HTTP | `FileResponse` intervient après génération ; Django n'ajoute pas ici de plafond global à 20 s. Le flux WSGI occupe un worker pendant le transfert. | Séparer génération et téléchargement ; garder le transfert en flux, sans chargement du fichier entier en mémoire. |
| Gunicorn Onyxia | Dockerfile et manifests : `--timeout 600`, aucun nombre/classe de workers explicite. À défaut de surcharge, un worker `sync`. | Pour du synchrone : délai supérieur à génération + transfert + marge et plusieurs workers dimensionnés. Pour l'asynchrone : génération hors Gunicorn ; vérifier seulement le budget du téléchargement. |
| Ingress Onyxia | Les trois ingress ont `proxy-read-timeout=600`, `proxy-send-timeout=600`. Réglages configurables sous réserve des politiques du contrôleur. | Le délai de lecture doit dépasser l'attente silencieuse avant le premier octet si synchrone, par exemple 2 100 s pour une génération de 1 800 s. Vérifier tout proxy amont et le délai vers le client. |
| Taille HTTP | `proxy-body-size=5121m` limite le corps des requêtes entrantes. | Ce réglage ne limite pas la taille du fichier téléchargé. Vérifier buffering, éventuel disque du proxy et débit sortant séparément. |
| Clever Cloud | La commande web documentée dans `imports_clever_cloud.md` ne précise pas `--timeout` : défaut Gunicorn de 30 s sauf surcharge distante. Proxy standard : 180 s documentés. | Relever Gunicorn seul est insuffisant. Asynchrone pour la génération ; vérifier le comportement du proxy pendant les gros téléchargements. |
| PostgreSQL | `coherent_read()` fixe `statement_timeout=20s` et garde la transaction ouverte jusqu'à la fin du XLSX. | 20 s concerne chaque instruction SQL, pas le total : ne pas relever automatiquement à 30 min. Vérifier `transaction_timeout`, `idle_in_transaction_session_timeout` et tout pooler ; adapter uniquement la session export si nécessaire. |
| Arrêts | Onyxia : grâce du pod de 90 s ; les exports ne survivent pas au remplacement du processus. | Un délai HTTP supérieur ne protège pas d'un déploiement. Arrêter proprement, nettoyer et marquer la demande interrompue ; régénération complète sur relance. |

Les délais NGINX de lecture/envoi sont des délais **entre opérations**, pas
une durée totale de téléchargement. Les délais de silence Gunicorn et sa
grâce d'arrêt sont distincts. Django ferme automatiquement le fichier de
`FileResponse`, mais une fin de réponse serveur ne prouve pas l'enregistrement
du fichier sur le poste utilisateur.
[NGINX](https://kubernetes.github.io/ingress-nginx/user-guide/nginx-configuration/configmap/#proxy-read-timeout),
[Gunicorn](https://gunicorn.org/reference/settings/),
[Django](https://docs.djangoproject.com/en/dev/ref/request-response/#fileresponse-objects).

La sélection signée valable 900 s est contrôlée au POST : elle n'interrompt
pas une génération déjà acceptée. En différé, valider cette sélection à la
création, puis conserver les paramètres et recontrôler les droits à l'exécution.
La session d'inactivité vaut 1 800 s dans les manifests ; prévoir une reconnexion
pour retrouver la demande en cours, sans allonger les sessions par principe.

## Dimensionnement initial

Mesure 4C isolée à 300 000 lignes : **441,92 s, 401,48 secondes CPU**, XLSX
42,21 Mio, temporaire maximal 490,80 Mio, RSS 105,93 Mio et mémoire privée
engagée Windows 763,15 Mio. Cela représente environ 0,91 cœur occupé en moyenne
pour le processus export, hors PostgreSQL. La génération paraît surtout
consommer un cœur ; ajouter des CPU ne garantit pas une accélération linéaire.

| Ressource | Proposition de départ pour un seul export actif |
| --- | --- |
| CPU export | 1 vCPU réservé, plafond 2 vCPU ; conserver les ressources propres au web et aux imports. |
| RAM export | Réservation 1 Gio, limite 2 Gio ; hypothèse Linux à confirmer, pas conversion directe de la mémoire Windows. |
| Temporaire de fabrication | 10 Gio sur disque, dédiés aux exports, avec quota et contrôle d'espace libre. Éviter un `tmpfs` de cette taille. |
| Résultat en attente | 2 Gio réservés sur PVC ou stockage privé, avec admission bornée : un résultat non consommé au maximum, en plus de la fabrication et des transferts en cours. |
| Temps | 1 800 s pour fabriquer le fichier, distinct du transfert vers le stockage et du téléchargement ; borner aussi ces étapes séparément. |

Extrapolations indicatives, **pas garanties de capacité** :

- À distribution identique, la limite Excel demanderait environ **25 min 45 s**,
  produirait **148 Mio** et mobiliserait **1,67 Gio** de temporaire. La marge de
  30 minutes est faible sur un CPU moins rapide ou une base chargée.
- Le rapport temporaire/XLSX mesuré est de **11,63**. Appliqué à 500 Mo,
  il donne environ **5,82 Go** de temporaire : 10 Gio fournit une marge initiale,
  sans borne universelle puisque la compressibilité varie.
- Extrapoler le temps selon les seuls octets donnerait environ **83 minutes**
  pour 500 Mo avec ce profil. Ce volume exigerait aussi plus de lignes que la
  feuille unique n'en autorise ; un XLSX de 500 Mo avec moins de lignes implique
  un autre profil de cellules, non mesuré.

**500 Mo est une limite de fichier acceptée, pas la promesse de produire tout
fichier de cette taille en 30 minutes.** Supporter l'intégralité de la capacité
Excel avec un budget fixe ne peut pas être certifié par les mesures existantes.
En cas de dépassement, l'export échoue explicitement, sans troncature.
L'ancien budget de disque temporaire de 2 Gio n'est plus adapté à la nouvelle cible.

## Exécution minimale et nettoyage

1. POST authentifié/CSRF : valider la sélection et créer une demande technique
   PostgreSQL. Admission bornée : refuser une nouvelle demande si une génération
   est active ou un résultat attend son téléchargement. Aucune file illimitée.
2. Un exécuteur dédié prend la demande atomiquement et détient un verrou
   **de session PostgreSQL propre aux exports**, partagé entre toutes les
   instances d'un environnement. Un mutex Python ou `replicas: 1` ne suffit
   pas pendant les redéploiements. Ne pas utiliser les clés des imports/rétention.
   Une perte de session de verrou doit arrêter le travail avant publication.
3. Réutiliser reconstruction, snapshot `REPEATABLE READ READ ONLY`, garde de
   rétention, typage et contrôle indépendant final. Reprendre uniquement les
   primitives utiles des imports : claim, heartbeat, SIGTERM et stockage privé.
   Ne pas placer les exports dans la file métier `MatchingJob` ; pas de Redis
   ou Celery nécessaire. Un fichier interrompu se régénère depuis le début.
4. Conserver seulement propriétaire, paramètres, état technique
   (attente/en cours/prêt/échec), heartbeat, emplacement, taille et échéance de
   purge. Afficher l'état courant et le téléchargement après reconnexion.
   Aucun historique ni progression détaillée requis.
5. Onyxia : exécuteur séparé avec ressources et temporaire propres ; PVC privé
   partagé avec le web pour le résultat. Un sidecar peut utiliser le même PVC
   RWO, comme les imports ; un autre pod exige de vérifier son montage.
   Clever Cloud : processus export distinct du worker d'import, résultat dans
   Cellar privé ; disque local réservé à la fabrication. Les workers numérotés
   permettent plusieurs commandes, mais partagent les ressources de l'instance :
   dimensionner le total ou isoler l'exécuteur dans une application dédiée si
   nécessaire. Chaque instance lance sa copie ; le verrou global reste requis.
   [Workers Clever Cloud](https://www.clever.cloud/developers/doc/manage/workers/).
6. Livrer via une route contrôlant le superadministrateur actif et les gardes
   existantes avant ouverture, en flux et avec `private, no-store`. Supprimer
   le résultat à la fermeture du transfert serveur ; si le client coupe, il
   devra éventuellement relancer. Une URL S3 présignée seule ne permet pas de
   garantir la suppression immédiate après transfert ni la révocation immédiate.
7. XML et XLSX de fabrication dans un répertoire privé par tentative, contrôlé
   par `TMPDIR`/`tempfile`, pas seulement `FILE_UPLOAD_TEMP_DIR` (qui concerne
   les uploads Django). Nettoyage en `finally` et sur arrêt coopératif ; purge
   au démarrage puis périodique des tentatives abandonnées et résultats non pris.
   Supprimer aussi les objets privés publiés avant une panne de mise à jour DB.

Proposition technique de secours : purge toutes les 15 minutes et suppression
des résultats non consommés après 1 heure. Ce délai sert uniquement au nettoyage,
sans obsolescence métier. Ne jamais purger une génération ou un transfert actif :
utiliser heartbeat/prise de téléchargement et délai maximal de transfert.
Prévoir un ordonnanceur de secours indépendant du traitement long, des retries
de suppression et une alerte en cas d'échec. La suppression le jour même suppose
que l'exécuteur ou la purge ait accès au stockage ; une indisponibilité complète
ne permet pas cette garantie absolue.

## Effets sur le service et vérifications restantes

Le synchrone avec un seul worker peut indisponibiliser le web pendant la
fabrication et le téléchargement. L'asynchrone supprime cette occupation longue,
mais pas la concurrence CPU, disque et PostgreSQL avec les imports. Le manifeste
prod réserve actuellement 500 mCPU/1 Gio au web et 500 mCPU/2 Gio aux imports,
avec des limites respectives de 2 CPU/4 Gio et 2 CPU/8 Gio : le budget export est
**additionnel**, sous réserve des quotas du cluster. Le PVC d'import ne constitue
pas un quota export dédié.

Une transaction longue conserve des versions visibles et peut retarder le
nettoyage VACUUM, même en lecture seule. La compression finale allonge ici la
transaction. Le verrou partagé de rétention exclut la réduction, pas tous les
imports : une nouvelle campagne publiée peut faire refuser le résultat au
contrôle final. Conserver cette garantie ; signaler le refus et demander une
relance. Éviter les gros exports pendant les imports est une règle opérationnelle
simple avant d'ajouter un mécanisme d'exclusion supplémentaire.
[PostgreSQL](https://www.postgresql.org/docs/18/runtime-config-client.html).

Avant ouverture, vérifier uniquement les inconnues de déploiement :

- commandes et variables Gunicorn réellement actives, contrôleur ingress et
  proxies amont, quotas CPU/RAM/disque, montage temporaire et ordonnanceur de purge ;
- limites de session/transaction PostgreSQL et éventuel pooler : les verrous de
  session demandent une connexion stable, incompatible avec un pooling de
  transaction utilisé sans adaptation ;
- téléchargement Clever Cloud : préciser avec la plateforme si les 180 s
  concernent le silence ou la durée totale dans ce cas. À 500 Mo, 180 s impose
  déjà environ 22,2 Mbit/s utiles si le délai est total. Prévoir alors des
  transferts authentifiés par plages HTTP/reprise ou une adaptation du proxy ;
  l'asynchrone seul ne résout pas une limite de transfert ;
- comportement Linux au-delà de 300 000 lignes, délai et disque sur données
  représentatives, arrêt et purge, lors d'une recette ciblée ultérieure.

Aucune capacité de production n'est certifiée par cette étude. Aucun test,
benchmark, accès aux environnements ou changement applicatif n'a été effectué.
