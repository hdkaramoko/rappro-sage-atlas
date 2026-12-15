# Capacité des exports JDD corrigés — mesures du 15 décembre 2026

## Résultats et plafond proposé

**Proposer 5 000 lignes maximum en génération immédiate**, en conservant les
gardes de **20 secondes** et **32 Mio**. Les 10 000 lignes courantes par projet
dépassent ce plafond : elles justifient un export en arrière-plan, limité à
**une génération active**. La configuration livrée reste à **1 000 lignes** ;
aucun relèvement ni worker n'est implémenté dans cette intervention.

Les mesures suivantes sont celles des générations **menées à terme** dans le
profil isolé `completion`, donc hors plafond de temps et de taille du web :

| Lignes par fichier | Exports simultanés | Durée client par export | RSS web cumulée, pic (Mio) | Privé engagé cumulé, pic (Mio) | Temporaire cumulé, pic (Mio) | XLSX par fichier (Mio) |
| ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 10 000 | 1 | 16,10 s | 104,10 | 761,52 | 15,79 | 1,398 |
| 10 000 | 2 | 21,13 / 21,27 s | 208,39 | 1 523,32 | 30,75 | 1,398 |
| 30 000 | 1 | 46,89 s | 105,18 | 762,60 | 47,98 | 4,203 |
| 30 000 | 2 | 63,30 / 63,47 s | 209,57 | 1 524,59 | 95,21 | 4,203 |
| 300 000, 30 projets | 1 | 441,92 s — 7 min 22 s | 105,93 | 763,15 | 490,80 | 42,209 |
| 300 000, 30 projets | 2 | 635,56 / 635,87 s — 10 min 36 s | 212,43 | 1 527,05 | 980,51 | 42,209 |

Les pics cumulés sont relevés à un même instant, pas obtenus en additionnant
des pics individuels à des instants différents. La mémoire privée engagée
Windows inclut davantage que la mémoire résidente ; lire la méthode ci-dessous.

La vérification du plafond avec **les 20 secondes et les 32 Mio conservés**
donne :

| Lignes | Un export | Deux exports simultanés | Conclusion |
| ---: | --- | --- | --- |
| 1 000, réglages par défaut | 1,88 s, HTTP 200 | 2,24 / 2,24 s, HTTP 200 | Plafond actuel confortable dans ce scénario |
| 5 000, seule limite de lignes levée | 8,32 s, HTTP 200 | 10,54 / 10,60 s, HTTP 200 | Environ 9,4 s, soit 47 %, de marge sur le budget en concurrence |
| 10 000, seule limite de lignes levée | 15,89 s, HTTP 200 | 20,13 / 20,14 s, HTTP 409 | Pas de marge suffisante en concurrence |
| 30 000, seule limite de lignes levée | 20,19 s, HTTP 409 | 20,13 / 20,14 s, HTTP 409 | Génération immédiate refusée |
| 300 000, seule limite de lignes levée | 20,18 s, HTTP 409 | 20,19 / 20,25 s, HTTP 409 | Génération immédiate refusée |

**5 000 est un plafond proposé sur ce scénario, pas une garantie universelle** :
une campagne par configuration, pas de percentile 95 mesuré, pas de proxy ni
d'hébergement Linux testé. Garder les 1 000 actuelles jusqu'à confirmation
sur la cible, puis envisager 5 000 avec les autres gardes inchangés. Ne pas
relever à 10 000 sur la seule réussite d'un export isolé. Des commentaires plus
longs ou un profil métier différent peuvent encore déclencher les gardes.

Les données détaillées et les empreintes des sources sont livrées dans
[lot_4c_mesures_exports.json](lot_4c_mesures_exports.json). **19 cas, 27 demandes,
16 XLSX téléchargés et validés, 1 048 000 lignes de données vérifiées**. Les
refus restants correspondent aux limites testées. Pour chaque volume métier,
le SHA-256 du XML de feuille est identique entre le fichier produit seul et
les deux fichiers produits en parallèle : mêmes cellules et mêmes valeurs,
même si les métadonnées ZIP peuvent varier. Les temporaires sont à zéro après
chaque essai ; le conteneur synthétique a été supprimé.

## Périmètre et protocole

Référence métier : **10 000 lignes par projet**, portefeuille de **30 projets,
soit 300 000 lignes**. Cette intervention livre un banc reproductible et une
proposition de dimensionnement. Elle ne modifie pas les plafonds du service 4C
et ne crée aucun worker applicatif.

Le banc utilise PostgreSQL 18 jetable, une base exclusivement synthétique,
et les vues HTTP 4C réelles : session authentifiée, aperçu signé, CSRF, POST,
reconstitution 4B, écriture Excel, contrôle final des droits sur une connexion
indépendante et réception intégrale du corps HTTP. Aucun import complet,
aucune connexion aux bases DEV/PREPROD/PROD, aucun déploiement.

Le temps de bout en bout commence avant le GET de sélection et s'arrête après
réception de tous les octets du POST. Le téléchargement est local : il ne mesure
ni latence Internet, ni proxy Onyxia/Clever Cloud, ni transfert vers un stockage
objet. La création de la base, le démarrage du serveur, la chauffe de la page et
la vérification du XLSX sont hors chronométrage. La base est analysée après
préparation ; ce protocole ne constitue pas un essai à cache froid.

Machine : Windows, Intel Core Ultra 7 155H, 16 cœurs / 22 processeurs logiques,
31,46 Gio de RAM. Python 3.12.0, Django 6.1.3, openpyxl 3.1.5, psycopg 3.3.9.
PostgreSQL : conteneur limité à 2 CPU / 4 Gio, stockage temporaire de 3 Gio.
Les processus web partagent les mêmes deux processeurs logiques Windows
(affinité, pas une réservation de deux cœurs physiques), sans plafond RAM
artificiel. Cette machine locale ne représente pas les performances garanties
des offres d'hébergement.

Le portefeuille mesuré est une sélection explicite de `P001` à `P030` ; les
projets auxiliaires de 1 000, 5 000 et 30 000 lignes sont exclus de ce périmètre.
Pour deux exports simultanés, deux utilisateurs et deux processus web distincts
commencent leurs demandes ensemble. Le pic mémoire agrégé correspond au pic
de la somme mesurée au même instant. Le manifeste Onyxia du dépôt lance
Gunicorn sans `--workers`, donc un worker par défaut : deux demandes y seraient
servies en série. L'essai à deux processus caractérise la consommation et la
contention d'un web configuré pour réellement exécuter deux générations à la
fois ; il ne prétend pas mesurer une file Gunicorn ou les proxys de production.

Les sondes natives Windows suivent le PID Python réel, et non son lanceur de
virtualenv : RSS, mémoire privée engagée et temps CPU. Échantillonnage toutes
les 50 ms ; les pics très brefs peuvent être manqués. La mémoire PostgreSQL et
le client de réception sont exclus de la mémoire web. La mémoire privée
engagée Windows ne se convertit pas directement en consommation d'un cgroup
Linux. L'espace temporaire est la somme des tailles apparentes du XML de
feuille et du XLSX privé, hors fichiers téléchargés chez le client.

La fixture contient 60 % de lignes déjà comptabilisées, 30 % de décisions
individuelles validées et effectives, 10 % en attente ; 2 % des lignes ont une
correction à zéro. Les 31 colonnes sont disponibles et largement renseignées,
avec dates/heures, décimales et identifiants texte. Environ 20 % des lignes ont
un commentaire court et 1 % un commentaire peu compressible de 1 024 caractères.
Les preuves et cadrages sont construits avec les contrats applicatifs ; les
résultats téléchargés sont vérifiés après mesure : CRC ZIP, feuille unique,
31 en-têtes exacts, nombre exact de lignes. Cela couvre un scénario synthétique
documenté, pas toutes les distributions réelles ni les salaires générés.

Trois profils isolés :

| Profil | Lignes | Budget applicatif | XLSX final |
| --- | ---: | ---: | ---: |
| `default` | 1 000 | 20 s | 32 Mio |
| `strict` | plafond Excel | 20 s | 32 Mio |
| `completion` | plafond Excel | neutralisé dans le processus du banc | 1 Gio |

Le profil `completion` remplace uniquement l'horloge applicative du module
`jdd_export` en mémoire ; les timeouts SQL et les contrôles métier/droits restent
actifs. Il sert à mesurer le travail terminé, **pas** à valider son admissibilité
dans la requête immédiate. `strict` lève seulement la limite de lignes pour
tester le budget de 20 secondes et la limite de taille. Aucun de ces réglages
n'est appliqué aux fichiers de configuration de l'application.

Reproduction depuis la racine du dépôt, sur Windows avec l'image locale
`postgres:18` et Docker disponible :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe tools/measure_jdd_export_capacity.py --output .work_app/jdd-capacity-nouvelle-mesure --projects 30
```

Le dossier de sortie doit être nouveau. Les traces détaillées et les XLSX sont
conservés sous `.work_app`, hors versionnement ; les cookies des comptes
strictement synthétiques ne sont pas publiés. Le conteneur propre au banc est
supprimé à la fin, y compris sur erreur. Un contrôle préalable réduit à 100 lignes
par projet a vérifié le parcours et les sondes ; ses durées ne servent pas au
dimensionnement.

## Constats sur les limites actuelles

Le plafond de 1 000 lignes provoque un refus HTTP 409 dès l'aperçu pour les
trois volumes métier. Aucun fichier temporaire n'est alors produit. Après
relèvement isolé de cette seule limite, 10 000 lignes passent en export seul
(15,89 s), mais deux demandes simultanées sont refusées à 20,13 et 20,14 s.
30 000 et 300 000 lignes dépassent également le budget de 20 secondes.

Le budget est **coopératif** : des contrôles entre lignes et après compression
refusent le résultat, sans préempter le processus à exactement 20,000 s.
Le temps client inclut aussi l'aperçu et le transport. Le timeout Gunicorn de
600 secondes présent dans les manifests ne relève pas ce budget applicatif.

Les **32 Mio limitent le XLSX final, pas la mémoire du processus web**. Le
classeur de 300 000 lignes mesuré pèse 44 259 687 octets, soit 42,21 Mio : il
dépasserait ce plafond même avec suffisamment de temps. La taille n'est
contrôlée qu'après finalisation du classeur, d'où la nécessité de dimensionner
aussi le XML temporaire, beaucoup plus volumineux.

Le contrôle ciblé HTTP
`ExportHTTPTests.test_default_byte_budget_refuses_oversized_file_before_download`
est **réussi** : après production d'un petit classeur réel, son temporaire est
artificiellement allongé à **33 554 433 octets**, soit 32 Mio + 1. Le service
répond HTTP 409, sans `Content-Disposition` ni réponse de fichier, et ferme le
temporaire. Ce contrôle exerce la garde de taille réelle ; ce n'est pas une
mesure de génération d'un gros classeur. Il utilise uniquement la mini-fixture
et une base SQLite de test en mémoire, après la campagne de performance.

```powershell
$env:IMPORT_TEST_POSTGRES='0'
$env:MATCHING_STORAGE_BACKEND='filesystem'
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py test reconciliation.test_jdd_export_http.ExportHTTPTests.test_default_byte_budget_refuses_oversized_file_before_download --settings=config.import_test_settings
```

## Dimensionnement proposé pour un export différé à la fois

L'export seul de 300 000 lignes demande **441,92 s de bout en bout**, dont
**401,48 secondes CPU**, un pic **RSS de 105,93 Mio**, **763,15 Mio de mémoire
privée engagée Windows**, **490,80 Mio de temporaire** et un XLSX de
**42,21 Mio**. L'écriture par lots maintient la mémoire résidente presque
constante dans ce scénario. Doubler les vCPU ne diviserait pas nécessairement
le temps d'un générateur Python essentiellement séquentiel.

| Ressource | Proposition initiale | Justification |
| --- | --- | --- |
| Générations actives | 1 au total | Verrou global, y compris pendant les déploiements |
| CPU utile | 1 vCPU réservé, limite 2 vCPU sur Onyxia | Environ 401 s CPU pour le portefeuille ; marge pour les opérations annexes |
| RAM du conteneur export | Réservation 1 Gio, limite 2 Gio | Budget prudent au-delà des 763 Mio engagés observés sous Windows ; à confirmer sous Linux |
| Disque temporaire | 2 Gio dédiés et bornés, hors RAM | Environ 4 fois le pic de 491 Mio ; XML et XLSX coexistent pendant la compression |
| Stockage durable initial | 10 Gio par environnement | 100 portefeuilles conservés représentent environ 4,12 Gio ; marge supérieure à 2 |
| Connexions PostgreSQL | Budget de 3 connexions pour l'export | Lecture cohérente, suivi/heartbeat et contrôle final indépendant |
| Volume accepté initialement | 300 000 lignes exportées | Plus gros volume intégralement mesuré ; inclure les lignes générées dans le comptage |
| Taille finale du job | 64 Mio maximum | Environ 1,5 fois le XLSX mesuré ; ne pas conserver le plafond immédiat de 32 Mio |
| Budget d'exécution | 15 min par job, attente en file exclue | Environ deux fois les 7 min 22 s locales, publication incluse avec budget réseau propre |

Ces valeurs sont un **budget de départ**, pas une certification sur les
hébergements : le banc est Windows, à deux processeurs logiques partagés, et
le transfert Cellar n'y est pas inclus. Prévoir une recette Linux sur chaque
cible avant ouverture. À débit de traitement identique au banc, compter
environ **8 portefeuilles par heure** ; pour la planification prudente avec un
budget de 15 minutes, **4 par heure**. Deux demandes en file n'augmentent pas
la RAM ni le disque de génération : la seconde attend, puis s'exécute.
Le nombre d'exports demandés par jour n'est pas connu : les 10 Gio sont une
enveloppe proposée pour 100 portefeuilles conservés, pas un besoin déduit des
seuls 30 projets. Pour l'ajuster, prendre environ
`2 × nombre de fichiers conservés × taille du XLSX`, puis arrondir au palier
de stockage disponible et prévoir la purge horaire.

Sur Onyxia, ajouter un conteneur d'export au pod existant avec les ressources
ci-dessus, un temporaire disque `emptyDir` borné et un PVC de résultats de
10 Gio, distinct de celui des imports. L'incrément de réservation serait
**1 CPU / 1 Gio**, avec plafond **2 CPU / 2 Gio** ; vérifier le quota du namespace
et le budget du pod complet. Aucun de ces manifests n'est modifié ici.

Sur Clever Cloud, proposer une **application d'exécution dédiée de taille S,
2 vCPU / 2 Gio**, pour isoler l'export du web et du worker d'import existant.
Le disque local doit offrir au moins 2 Gio libres pour ce travail ; ce point
reste à vérifier sur l'instance cible. Ne pas écraser la commande du worker
d'import. [Tailles d'instances Clever Cloud](https://www.clever.cloud/developers/doc/manage/scaling/).

Le budget de génération du futur worker devra être distinct de celui du web :
`generate()` borne aujourd'hui explicitement son délai à 20 secondes, même si
l'on augmente une variable d'environnement. Réutiliser la reconstitution, le
writer et leurs contrôles de cohérence/droits, avec une orchestration de job
adaptée ; **ne pas reprendre la neutralisation d'horloge du banc en production**.
La limite de taille finale n'empêche pas un XML temporaire trop gros : quota
disque, contrôle d'espace libre et arrêt propre restent nécessaires.

## Retrouver un export différé : proposition fonctionnelle

La page « Exports JDD » conserverait une rubrique « Mes exports » en base,
avec périmètre, campagne, demandeur, date, état « En attente / En cours / Prêt /
Échec / Obsolète / Expiré », taille et échéance. Fermer l'onglet n'annulerait pas la demande.
Après reconnexion, l'utilisateur retrouverait la même liste et le bouton
« Télécharger ». Le suivi automatique ne prolongerait pas sa session inactive.
La demande serait créée par POST avec CSRF ; un identifiant opaque ne
constituerait jamais une autorisation de lecture. Aucun envoi de mail n'est
nécessaire à cette proposition.

La demande enregistrerait l'identité, les codes exacts, la campagne et sa
révision, les métadonnées des colonnes disponibles, l'état, les dates,
l'emplacement privé, la taille et le SHA-256 du résultat. Le fichier ne serait
déclaré prêt qu'après finalisation complète, vérification métier et contrôle
des droits. Une interruption laisserait un échec reprenable par nouvelle
génération, jamais un fichier partiel annoncé comme prêt.

Avant la prise en charge, avant la publication et à **chaque téléchargement**,
relire en base l'utilisateur actif, le propriétaire de la demande, les droits
sur **tous** les projets, la campagne encore admissible et l'absence de
maintenance/réduction incompatible. Une perte de droit sur un seul projet
refuserait le fichier complet. La proposition conserve la règle actuelle de
campagne courante : publication d'une nouvelle campagne ou changement de
révision rendrait le résultat obsolète et imposerait une régénération.
Le suivi de révision pertinent pour les exports devra être défini dans le
futur lot : `Campaign` ne porte pas aujourd'hui de compteur couvrant toutes
les mutations des décisions. Le compteur `ImportRevision` destiné à la
préparation SQLite ne constitue pas cette garantie sur PostgreSQL.

Le téléchargement passerait par une vue Django authentifiée, qui ouvre et
transmet en flux le fichier ou l'objet privé après contrôle frais ; `private, no-store`.
Pas d'URL publique ni de lien S3 signé durable qui continuerait à fonctionner
après révocation des droits. Le contrôle porte sur l'ouverture du flux ; les
octets déjà reçus ne peuvent pas être révoqués.

## Stockage et durée de conservation proposés

Conserver le **fichier 24 heures après sa disponibilité**, échéance visible dans
l'interface. Après expiration, refuser immédiatement tout téléchargement,
même si le nettoyage physique n'a pas encore eu lieu. Purge horaire des objets
et temporaires orphelins, avec alerte sur échec ; effacement physique visé avant
25 heures. Métadonnées de suivi sans contenu du JDD : 30 jours proposés, puis
purge. Ces durées sont une proposition propre aux exports ; elles ne reprennent
pas implicitement la rétention des imports.

| Plateforme | Résultat durable proposé | Temporaire de génération |
| --- | --- | --- |
| Onyxia | Nouveau PVC privé dédié aux exports, monté dans le même pod par le web et un sidecar d'export ; `/var/lib/rappro/exports/files/<job-uuid>.xlsx` | Volume de travail disque distinct et borné du sidecar |
| Clever Cloud | Bucket Cellar privé par environnement, préfixe `exports/<environnement>/<job-uuid>/result.xlsx` | Disque local éphémère du worker ; suppression après publication ou échec |

Sur Onyxia, cette proposition reprend le modèle du dépôt : un pod web avec
des sidecars et un volume RWO partagé dans le même pod. Le PVC d'exports serait
**nouveau**, distinct de celui des imports, conservé lors des remplacements de
pods, monté en lecture seule côté web et en écriture côté export. Le worker
d'import reste inchangé. Le chemin privé ne serait jamais servi par les routes
de fichiers statiques. Les manifests actuels n'ont pas encore ce volume ni ce
sidecar d'export.

Un worker dans un Deployment séparé ou plusieurs réplicas web demanderaient
un stockage réellement partagé : S3 privé ou PVC avec un mode d'accès adapté.
Ne pas supposer qu'un PVC RWO peut être monté sur un autre nœud. La variante
S3 placerait les résultats dans `exports/<environnement>/<job-uuid>/result.xlsx`.
Il faudrait alors provisionner le bucket et l'identité technique : les profils
personnels de l'explorateur ne prouvent pas l'existence d'un stockage applicatif
partagé. [Documentation S3 Onyxia](https://docs.onyxia.sh/admin-doc/s3-configuration).

Cellar est le stockage objet S3 compatible de Clever Cloud. Proposer un bucket
privé dédié, ou un préfixe séparé et une politique adaptée dans le bucket
applicatif existant ; ni ACL publique ni politique de lecture anonyme.
[Documentation Cellar](https://www.clever.cloud/developers/doc/deploy/storage/cellar/).
Le disque local du worker sert uniquement à fabriquer le fichier, pas à le
retrouver après remplacement d'instance.
[Stockage et instances éphémères Clever Cloud](https://www.clever.cloud/developers/doc/deploy/storage/).

Le worker et le web auraient des droits techniques distincts : écriture et
purge pour le worker, lecture du volume ou du préfixe pour le web. La base conserverait le
backend, chemin ou bucket/clé, et empreinte ; aucune clé d'accès n'apparaîtrait dans les
liens utilisateur. La purge applicative resterait la référence ; une règle de
cycle de vie objet pourrait compléter celle-ci après vérification de sa prise
en charge par le stockage retenu.

## Garantir un seul export en arrière-plan

Une file persistée PostgreSQL et un verrou global de génération limiteraient
l'ensemble des instances à **un export actif**, indépendamment du nombre de
processus ou d'un chevauchement de déploiement. Claim atomique, heartbeat,
prise en compte de SIGTERM, reprise des tâches abandonnées et publication
idempotente seraient nécessaires. Une lecture cohérente conserverait les
gardes de rétention ; une génération longue ne doit pas produire un mélange
de révisions. Une maintenance peut donc attendre la fin d'un export ou
l'annuler proprement : ce choix devra être explicite lors de l'implémentation.

Clever Cloud lance une copie de chaque worker par instance et peut faire
coexister anciennes et nouvelles instances pendant un déploiement : configurer
« un worker » par instance ne suffit pas à garantir l'unicité globale.
[Documentation des workers](https://www.clever.cloud/developers/doc/manage/workers/).

Le worker d'import existant n'est pas réaffecté. Une exécution d'export dédiée
isolerait le web et les imports, avec une seule génération et une file bornée.
Deux demandes utilisateur resteraient possibles : la seconde attendrait en
base, sans consommer une seconde génération ni immobiliser une requête HTTP.

La génération resterait en lecture seule sur les données métier : aucun
réexamen, aucune décision changée par un export. Les avertissements de JDD
partiel et les colonnes indisponibles resteraient ceux retournés par le
service 4B, avec le nom de fichier et l'information utilisateur adaptés.
