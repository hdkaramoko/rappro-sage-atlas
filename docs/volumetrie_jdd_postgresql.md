# JDD corrigé : coût PostgreSQL et actualisations hebdomadaires

Étude du 13 décembre 2026, sur les fichiers locaux disponibles. Unités :
**Mo = 1 000 000 octets, Go = 1 000 000 000 octets**. Les plafonds de **5 Go** et
la cible prudente de **4 Go** viennent de la demande ; 4 Go représente une
hypothèse de marge de 20 %, pas une contrainte technique mesurée du fournisseur.

## Décision proposée

1. Pour **405 338 lignes Atlas**, le complément **B ajoute environ 283 Mo par
   nouvelle campagne**, contre **458 Mo pour C**. B économise **175 Mo/campagne**,
   soit **38,3 % du seul surcoût JDD** de C. Ce sont des extrapolations depuis
   des tailles physiques PostgreSQL réellement mesurées sur 10 000 lignes.
2. **Le nombre de campagnes supplémentaires compatible avec les 5 Go réels
   n'est pas encore déterminable** : occupation de Clever Cloud, croissance
   de référence et pics inconnus. Le nettoyage actuel ne supprime pas les
   campagnes publiées. Dans le scénario illustratif « 1 Go occupé, +0,8 Go
   de croissance normale/semaine, 0,25 Go temporaire », B permet **3 campagnes
   supplémentaires sous 5 Go**, ou **2 sous 4 Go** ; C en permet 2 dans les deux
   cas. Ce n'est pas une prévision de l'environnement déployé.
3. Le différentiel des **seules insertions par lots mesurées** représente
   environ **+16 s pour B**, **+24 s pour C** par campagne de cette taille.
   Fourchettes locales appariées : **14,5–15,6 s** et **22,0–29,7 s**. Confiance
   faible pour une transposition temporelle à Clever Cloud : PostgreSQL local
   utilise un tmpfs, sans disque durable représentatif du service distant.
4. **Préférer B à C pour un stockage en base**, avec un manifeste de disponibilité
   et les exceptions de fidélité décrites ci-dessous. **Ne pas conclure que
   l'historisation hebdomadaire durable tient dans 5 Go** avant les relevés cibles.
   Si la marge est faible, étudier un complément compressé privé hors PostgreSQL.

L'étude complète, préparation et répétitions comprises, a consommé **55,790 s
sur 900 s autorisées**. Le superviseur avait un arrêt forcé du processus de mesure
à 880 s, avec une réserve pour détruire le conteneur. **Aucun import complet,
worker d'import, migration applicative, recalcul ou publication n'a été exécuté.**

## Référence réellement observée

L'audit initial `export_jdd_corrige_audit.md` est confirmé : 13 colonnes du contrat
sont transportées parmi 16 champs de l'inventaire actuel, et **18 colonnes du
contrat ne le sont pas**. Libellé ATLAS, Devise et Nombre d'unités expliquent
l'écart entre « 16 champs actuels » et « 13 colonnes demandées ».

Les 13 sont : Code projet, Année, Libellé SAGE, Code tiers SAGE, N° BAP (SAGE),
Statut BAP, Date comptable, N° pièce SAGE, Total charges projet (€), Total charges
SAGE (€), Montant refacturable (€), Prix unitaire prévu et Id. La liste exacte
des 18 absentes est conservée dans le script et le fichier de mesures.
**Nb unités prévues est distinct de Nombre d'unités** et appartient au complément.

Le marqueur final de `data/outputs/campagne_06122026.jsonl` et son en-tête donnent :

|Indicateur|Valeur|Utilisation|
|---|---:|---|
|Inventaire Atlas de l'exercice 2026|405 338 lignes|volume de projection principal|
|Inventaire Sage|553 756 lignes|séparé ; jamais ajouté au nombre de lignes Atlas|
|Lignes Atlas brutes lues par le moteur historique|1 639 422|inclut les exercices exclus ; pas le volume enrichi|
|Atlas hors exercice|1 234 084|exclu de la projection|
|Conflits d'Id signalés par le moteur|0|métadonnée historique, non recalculée|
|JSONL complet existant|1 397,803 Mo|fichier, pas espace PostgreSQL|

La dimension déclarée d'une feuille Excel n'est utilisée nulle part dans les
projections. L'en-tête et le marqueur final sont lus par accès bornés ; le
fichier complet n'est ni régénéré ni importé, et son empreinte globale n'est
pas recalculée.

La base **SQLite locale**, ouverte en lecture seule et sans WAL, contient
**1 campagne publiée**, **366 451 lignes Atlas présentes**, aucune campagne en
staging. Ce n'est ni la campagne du JSONL étudié, ni une mesure de la cible
PostgreSQL. Sa taille n'est pas utilisée pour estimer PostgreSQL. **Le nombre
de campagnes conservées et l'occupation en Go de Clever Cloud restent inconnus.**

## Copies, mutualisation et conservation

Les constats suivants viennent du code actuel, sans exécuter les parcours :

- `reconciliation/campaigns.py:normalize_inventory` conserve le sous-ensemble
  connu dans `CampaignInventory.data`. `insert_inventory` crée de nouvelles
  photographies par campagne ; les anciennes ne sont pas remplacées ni
  mutualisées entre campagnes. Les clés et identifiants sont aussi présents
  dans des colonnes SQL indexées. Les index ne portent pas sur le nouveau bloc.
- `imports_app/resumable.py:create_staging/_stage_batch/staged_postgres_import` insère des
  inventaires persistants invisibles (`published=False`) par lots, puis la
  publication réutilise ces mêmes inventaires. **Ne pas compter une deuxième
  copie complète d'Atlas lors de la publication PostgreSQL.** Les propositions,
  contrôles, décisions, inventaires Sage et identités d'import ont néanmoins
  leurs propres tables et participent à la croissance normale.
- `campaigns.py:add_absences` recopie les observations absentes depuis la campagne
  précédente avec `present=False`. Des lignes absentes peuvent ainsi continuer
  à être présentes physiquement dans chaque campagne suivante. Le nombre
  `inventory_count` du fichier ne chiffre pas ce supplément en base.
- `insert_inventory` compare chaque clé du JSON source et stocke dans
  `differences` les valeurs avant/après des clés modifiées. **Ajouter naïvement
  un bloc JDD peut donc recopier tout ce bloc dans les différences lorsqu'il
  change**, en plus de modifier le diagnostic CHANGED. Les essais ont
  `differences={}` : ce surcoût de modifications hebdomadaires n'est pas mesuré.
  L'intégration future devra isoler les données de restitution des comparaisons
  métier et vérifier où les différences sont conservées.
  Au **premier** enrichissement après une campagne ancienne sans bloc, cette
  nouvelle clé serait considérée comme modifiée sur toutes les lignes : le
  champ `differences` pourrait déjà recopier le complément après un `before=null`.
  Lors d'une modification ultérieure, il pourrait contenir les deux blocs avant
  et après. Les **283/458 Mo sont donc le coût mesuré extrapolé du bloc dans
  data**, pas une borne du coût d'une intégration naïve dans le parcours actuel.
- `CampaignReview.source`, `CampaignGroup.data`, décisions et événements
  conservent d'autres photographies, mais ne recopient pas automatiquement
  tout `CampaignInventory.data` : `campaigns.py:source_record` sélectionne les
  champs du modèle transaction. Le bloc simulé ici est **uniquement dans
  l'inventaire**, pas dupliqué volontairement dans chaque revue ou événement.
- `reconciliation/import_batches.py:ProposalBatch` charge les propositions par
  lots, en réutilisant inventaires et groupes. Il ne justifie pas une nouvelle
  copie persistante du bloc source par ligne Atlas.
- `imports_app/storage.py` conserve le JSONL transféré sur stockage fichier/PVC
  ou S3 Cellar et des fichiers de progression. Les lectures S3 sont bornées ;
  aucune identité de disque partagé entre instances n'est supposée. Les traces
  et rétentions de fichiers sont distinctes de la rétention des campagnes SQL.
- `cleanup_matching_jobs.py` utilise `MATCHING_RETENTION_DAYS` (30 jours par
  défaut) pour les travaux terminaux expirés. Avec `--apply`, il nettoie des
  artefacts/identités et des campagnes **non publiées** associées. Il ne purge
  pas les inventaires des campagnes publiées. La commande est en simulation
  par défaut et n'a pas été lancée ici, même en simulation.
- La préparation SQLite sur copie (`sqlite_staging.py`) a ses propres fichiers
  temporaires. Ce parcours n'a pas été utilisé et ses copies ne sont pas à
  imputer au quota PostgreSQL du parcours étudié.

La publication garde donc les campagnes historiques, la nouvelle campagne et
les autres tables ; le pic dépend aussi des transactions, lignes mortes, index,
fichiers temporaires et WAL. Les tailles de relation mesurées ne comprennent
ni l'ensemble du cluster ni le WAL. Leur traitement dans le quota fournisseur
reste à confirmer sur la cible ; **aucun volume de WAL n'est inventé**.

## Échantillon, appariement et fidélité

Une seule sélection déterministe : **10 000 identités Atlas distinctes** parmi
les premières lignes du JDD de 2026, lues en flux avec openpyxl, sans chargement
complet par le loader. Le jalon 1 000 a été atteint en premier ; l'ensemble a
ensuite été porté à 10 000. Le test à 1 000 utilise un sous-ensemble de ces mêmes
lignes, stratifié par projet, statut et longueur des commentaires. Aucune
nouvelle population n'a été tirée. L'ordre des lignes est identique entre
variantes à chaque taille ; les tables sont recréées à chaque répétition.

Les correspondances projet/Id sont contrôlées dans le JSONL. Les 16 valeurs
canoniques sont comparées en réutilisant le vrai `normalize_inventory`, avec
l'alias de montant refacturable utilisé par le loader. Résultat : **10 000
correspondances exactes**, aucun conflit ou doublon dans le préfixe retenu,
aucun Id interprojets dans cet échantillon, aucun écart de source. L'identité
d'extraction n'est pas prouvée par une empreinte du JDD, absente du contrat,
mais par cet appariement des lignes et valeurs ; hors échantillon, pas de garantie.

|Caractéristique de l'échantillon|Résultat|
|---|---:|
|Projets distincts|490|
|Comptabilisé|9 988|
|Envoyé SAGE|12|
|Taux de remplissage des 31 colonnes, min / médiane / max|48,4 % / 51,6 % / 93,5 %|
|Longueur cumulée U + AA, médiane / maximum|0 / 94 caractères|
|Colonnes du contrat présentes dans le JDD brut|31 sur 31|
|Lignes dont la restitution B a été contrôlée|10 000 sur 10 000|

**Biais matériel :** ce préfixe contient très peu de commentaires et très peu
d'Envoyé SAGE. Il ne représente pas les projets à longs commentaires ni la
diversité annuelle complète. Les résultats financiers et de conservation
sont donc conditionnels. La lecture `data_only=True` retient les valeurs
Excel mises en cache, sans recalculer les formules du fichier source.

Les variantes simulées sont :

- **A** : le JSON canonique courant, sans changement.
- **B** : A + `jdd_source_v1` avec les 18 colonnes non transportées et les
  exceptions nécessaires à la fidélité stricte du source.
- **C** : A + `jdd_source_v1` avec les 31 valeurs d'origine, doublons compris.

Le manifeste versionné est placé **une seule fois au niveau campagne** : liste
des colonnes présentes et indisponibles. Une colonne disponible à cellule vide
est stockée avec `null` ; une colonne indisponible n'est pas fabriquée et
apparaît dans le manifeste. Le test dédié couvre cette distinction, même si
les 31 colonnes sont toutes disponibles dans cet échantillon réel.

Deux compléments aux « 18 champs » sont retenus dans B mesurée :

1. **Id, sur 10 000 lignes** : la cellule source numérique est devenue texte
   canonique. B conserve aussi le type de la valeur source pour une fidélité
   stricte. C'est un choix conservateur : si le futur contrat convient de
   restituer systématiquement l'Id en texte, cette copie pourrait être évitée
   après preuve de réversibilité. **Cette B plus compacte n'a pas été mesurée.**
2. **Total charges projet, sur 188 lignes** : la source a une précision que
   l'arrondi canonique à deux décimales ne conserve pas. La valeur d'origine
   est ajoutée au complément, sans toucher aux montants métier existants.

B contient donc 19 champs dans le cas général de cet échantillon et un 20e
sur 188 lignes, et non strictement 18. Le contrôle de fidélité compare les
identifiants sans supprimer de zéros/espaces, les dates avec leur heure et les
montants en Decimal sans tolérance d'arrondi ; il ne compare pas les styles
Excel ni les formules d'origine. B et C permettent de retrouver les 31 valeurs
dans ce cadre. A ne le permet pas.

## Mesures physiques PostgreSQL

**Mesuré :** PostgreSQL **18.7**, image locale `postgres:18` déjà présente,
64 bits Debian, pages de **8 192 octets**, compression par défaut **pglz**.
Conteneur dédié, 2 CPU, 1 Gio RAM, données en tmpfs de 512 Mio, aucune donnée
persistante montée. La version, compression, configuration et taille des
pages des cibles Clever Cloud/Onyxia ne sont pas connues ; ces résultats ne
sont pas des mesures d'une instance distante.

Les tables de test ont été créées par `schema_editor.create_model` depuis
**le vrai modèle CampaignInventory**, avec ses types JSONB/varchar/bigint et
**11 index** PostgreSQL effectifs, dont les index implicites Django. Aucune
migration n'a été exécutée. Une table campagne minimale ne sert qu'à la clé
étrangère et au manifeste : les autres tables applicatives ne sont pas simulées.

Le coût à vide est soustrait par variante : **98 304 octets**, dont **90 112
d'index** et **8 192 de table/TOAST**. Les tailles ci-dessous sont celles de la
relation Atlas, pas de la base entière ; les trois répétitions donnent les
mêmes tailles physiques.

|Variante, 10 000 lignes|Table, TOAST inclus (octets)|Index (octets)|Total brut (octets)|Total net après retrait du vide (octets)|Octets nets/ligne|
|---|---:|---:|---:|---:|---:|
|A|6 963 200|5 586 944|12 550 144|12 451 840|1 245,184|
|B|13 926 400|5 595 136|19 521 536|19 423 232|1 942,323|
|C|18 210 816|5 636 096|23 846 912|23 748 608|2 374,861|

|Écart à 10 000 lignes|Octets/ligne|Pourcentage physique|
|---|---:|---:|
|B − A|+697,139|+55,99 % de A|
|C − A|+1 129,677|+90,72 % de A|
|C − B|+432,538|+22,27 % de B|

Le total utilise `pg_total_relation_size`, la table `pg_table_size` et les
index `pg_indexes_size`. La relation TOAST obtenue via `reltoastrelid` vaut
**8 192 octets à vide comme après insertion**, dans les trois variantes :
aucun supplément de TOAST externe n'est observé. **Cette part est déjà dans
la table et n'est jamais ajoutée une deuxième fois.** Une compression de
valeurs en ligne reste possible ; elle n'est pas mesurée séparément.

|Taille de `data` via pg_column_size, 10 000 lignes|Min|Moyenne|Médiane|P95|Max|
|---|---:|---:|---:|---:|---:|
|A|447|482,576|475|533|566|
|B|1 002|1 062,529|1 033|1 242|1 632|
|C|1 293|1 482,168|1 447|1 690|1 857|

Cette distribution du seul JSONB ne remplace pas la mesure des pages et index.
Les différences d'occupation et de remplissage expliquent que le rapport
de taille JSONB ne soit pas le rapport physique de la relation complète.

|Taille de test|A, octets nets/ligne|B|C|B − A|C − A|
|---|---:|---:|---:|---:|---:|
|1 000, sous-ensemble stratifié|1 433,600|2 113,536|2 662,400|679,936|1 228,800|
|10 000, échantillon entier|1 245,184|1 942,323|2 374,861|697,139|1 129,677|

La variation reflète à la fois le remplissage des pages/index et la composition
du sous-ensemble à 1 000. Ce ne sont pas deux tirages indépendants. Appliquer
les deux différentiels au volume d'une campagne donnerait **276–283 Mo pour B**,
**458–498 Mo pour C** : cette plage est une sensibilité à ces deux essais,
**pas un intervalle de confiance couvrant les lignes à longs commentaires**.
Le franchissement de seuils de compression/TOAST sur une autre population peut
changer les ratios. Les tables sont neuves : vieillissement, fragmentation,
autovacuum et lignes mortes de la base réelle ne sont pas reproduits.

Le manifeste campagne est inséré dans une table parent distincte ; son coût
physique différentiel n'est pas isolé dans ces résultats Atlas. Il n'est pas
répliqué 405 338 fois. Les séquences et le reste du catalogue ne sont pas des
postes récurrents par ligne Atlas et ne sont pas extrapolés comme tels.

## Durées des seules étapes bornées

Les fonctions `normalize_inventory`, `inventory_key`, `control_identity`,
`digest`, `ods_scope`, `missing_mask` et le vrai `bulk_create` Django sont
réutilisés. La lecture XLSX est une lecture en flux du seul préfixe, et non
`load_atlas` sur toutes les feuilles. Le JSONL existant est parcouru pour
apparier les clés, sans importer ses lignes. Aucune fonction d'import de
campagne ou de préparation globale n'est appelée.

Les objets CampaignInventory sont construits avec `present=True`, `change=NEW`,
`differences={}` : **la comparaison à une campagne précédente, la fabrication
du complément et les mécanismes de publication sont hors de la durée mesurée
d'insertion**. Le complément est calculé une fois lors de la préparation de
l'échantillon. La préparation des objets modèle est mesurée séparément.

La configuration par défaut `MATCHING_IMPORT_BATCH_SIZE=500` et la constante
`campaigns.BATCH_SIZE=500` sont vérifiées dans le code ; le protocole utilise
des lots de 500. La valeur effective sur la cible n'a pas été relevée. Les
ordres de test sont ABC, BCA, CAB, sur tables fraîches et mêmes lignes. La
durée d'écriture inclut l'adaptation JSON côté Django, les index et la **validation
de transaction** ; elle ne se limite pas à l'envoi SQL.

|10 000 lignes, 3 répétitions|Préparation des objets, médiane (s)|Insertion+commit, médiane (s)|Min–max insertion (s)|Débit médian (lignes/s)|Écart insertion/A|
|---|---:|---:|---:|---:|---:|
|A|0,184|0,901|0,869–0,926|11 099|—|
|B|0,174|1,285|1,247–1,286|7 784|+42,6 %|
|C|0,202|1,500|1,470–1,634|6 665|+66,5 %|

Les différences de quelques centièmes sur la préparation sont bruitées, en
particulier la construction de C entre 0,178 et 0,348 s. Elles ne prouvent pas
qu'ajouter un complément ne coûte rien. Les 27,522 s de lecture XLSX et 3,119 s
d'appariement JSONL sont des préparations uniques de l'étude, pas un surcoût
hebdomadaire à multiplier par le nombre de lignes.

Pour 405 338 lignes, le différentiel de la **seule insertion+commit** est :

|Projection locale|Médiane extrapolée|Plage des différentiels appariés par répétition|
|---|---:|---:|
|B − A|+15,55 s|+14,54 à +15,62 s|
|C − A|+24,29 s|+22,05 à +29,72 s|

La construction du complément n'est pas chronométrée séparément de la lecture/
normalisation d'échantillon. La vérification complète du flux, les reprises
de décisions, les lectures S3, le rapprochement, les validations collectives,
le cadrage, les attentes de verrou et la publication sont exclus. **Il n'y a
donc pas d'estimation validée du délai total d'un import enrichi sur Clever Cloud.**
Les journaux locaux consultés contiennent surtout des microcampagnes de tests,
pas une référence de campagne entière comparable ; ils ne sont pas utilisés
comme multiplicateur d'une durée historique complète.

## JSONL, compression et stockage hors base

Une simulation JSONL normalisée côté Django a été sérialisée en mémoire,
sur les mêmes 10 000 lignes. Elle ne modifie pas le contrat moteur actuel et
ne régénère aucun JSONL complet.

|Variante|JSONL simulé 10 000 lignes (Mo)|Gzip du même flux (Mo)|Sérialisation JSONL (s)|Surplus JSONL/campagne extrapolé (Mo)|Surplus gzip/campagne extrapolé (Mo)|
|---|---:|---:|---:|---:|---:|
|A|5,014|0,220|0,057|0|0|
|B|10,722|0,472|0,109|231,36|10,22|
|C|14,612|0,651|0,160|389,05|17,48|

Les extrapolations gzip sont particulièrement sensibles aux répétitions et
longueurs des commentaires. Elles ne démontrent ni la taille d'un objet réel
à produire ni la consommation de PostgreSQL. Le surplus de sérialisation JSONL
seul serait environ 2,10 s pour B ou 4,18 s pour C au volume de campagne, sous
hypothèse linéaire locale ; ce n'est pas une mesure de transformation complète.
La sérialisation SQL JSON dans bulk_create est déjà incluse dans l'insertion
et ne doit pas être ajoutée une deuxième fois à cette étape.

|Poste|Traitement dans le budget|
|---|---|
|Tables/index/TOAST PostgreSQL|mesurés, puis extrapolés ci-dessus|
|JSONL source en Cellar ou sur PVC|fichier séparé ; surplus logique indicatif ci-dessus|
|Fichier source temporaire de transfert et éventuelle copie locale|stockage fichier ; coexistence à vérifier selon runner/configuration, pas quota de relations SQL|
|Préparation SQLite privée|hors parcours PostgreSQL, non mesurée|
|Autres tables persistantes et différences avant/après|dans la croissance de référence ou un supplément à relever, pas oubliées dans un total annoncé|
|WAL, fichiers temporaires et marges fournisseur|non mesurés ; ne pas assimiler aux tailles des relations|

## Projections hebdomadaires

**Extrapolations**, pour un nombre Atlas constant de 405 338 et la population
mesurée. Les anciennes campagnes sont laissées inchangées : seul chaque nouvel
inventaire reçoit le supplément.

|Nouvelles campagnes hebdomadaires conservées|Surcoût B seul (Mo)|Surcoût C seul (Mo)|Gain B par rapport à C (Mo)|
|---|---:|---:|---:|
|1|282,58|457,90|175,32|
|4|1 130,31|1 831,60|701,30|
|8|2 260,62|3 663,21|1 402,59|
|12|3 390,92|5 494,81|2 103,89|

Ces chiffres ne sont pas la taille totale de la base. Pour calculer celle-ci :

`D_v(n) = S + n × (g + delta_v) + E(n)`

où S est l'occupation de la base cible existante, g la croissance normale d'une
campagne complète actuelle (Atlas, Sage, revues, contrôles et index inclus),
delta vaut 0 / 0,282577 / 0,457901 Go pour A/B/C et E couvre les compléments
non mesurés, notamment absences et différences recopiées s'ils ne sont pas déjà
dans g. Pour le pic de la n-ième campagne : `D_v(n) + P(n)` ; P est uniquement
l'excédent temporaire **non déjà compris dans la nouvelle campagne comptée**.

Exemple conditionnel : **S=1 Go, g=0,8 Go/semaine, P=0,25 Go, E=0**. Ces trois
valeurs sont des hypothèses illustratives, pas des mesures PostgreSQL cibles.

|Semaines|A total final / pic (Go)|B total final / pic (Go)|C total final / pic (Go)|
|---|---:|---:|---:|
|1|1,80 / 2,05|2,08 / 2,33|2,26 / 2,51|
|4|4,20 / 4,45|5,33 / 5,58|6,03 / 6,28|
|8|7,40 / 7,65|9,66 / 9,91|11,06 / 11,31|
|12|10,60 / 10,85|13,99 / 14,24|16,09 / 16,34|

Dans cet exemple, B et C dépassent déjà 5 Go à 4 actualisations conservées.
La croissance de référence seule dépasse la cible prudente de 4 Go à ce stade.

Si S, g, delta et P sont constants et E=0, le nombre maximal de nouvelles
campagnes compatibles avec un plafond L, en contrôlant le pic de chaque import,
est `max(0, floor((L − S − P) / (g + delta)))`.

|Hypothèses S / g / P (Go)|A : campagnes sous 4 / 5 Go|B : sous 4 / 5 Go|C : sous 4 / 5 Go|
|---|---:|---:|---:|
|1 / 0,8 / 0,25|3 / 4|2 / 3|2 / 2|
|2 / 1,2 / 0,5|1 / 2|1 / 1|0 / 1|

Les maxima réels peuvent être inférieurs : campagnes plus grosses, corrections,
différences et longues observations absentes, tables vieillies. Le code actuel
ne fait pas décroître la rétention des campagnes publiées après 30 jours.
Une politique de conservation différente nécessiterait un arbitrage distinct ;
aucune purge n'est proposée à l'exécution ni réalisée ici.

## Relevés manquants et alternative hors base

Le fichier `tools/jdd_postgresql_readonly.sql` fournit les requêtes à lancer
séparément sur chaque environnement cible : version, compression, taille de
base, tailles de relations et index, nombre de campagnes, lignes présentes/
absentes par campagne et taille JSONB d'un échantillon de pages. Transaction
READ ONLY, délais SQL de 15 s et verrou de 2 s. **Ce SQL n'a pas été exécuté
sur Clever Cloud ou Onyxia.** Il faut aussi relever le quota effectif et le
stockage libre du service, les paramètres de rétention effectivement appliqués,
ainsi que la croissance et le pic entre deux actualisations comparables.

La mesure de tables neuves locales ne remplace pas ces relevés. Le matériel,
la version majeure, les pages, les index, TOAST, le volume de commentaires,
les absences et le taux de modification conditionnent la transférabilité.

Si la marge est insuffisante, un **complément B compressé et privé par campagne
dans Cellar/PVC**, référencé et signé depuis la campagne, évite sa répétition
dans PostgreSQL. Il implique une disponibilité conjointe de l'objet et de la
base, une vérification d'intégrité et de version, des habilitations contrôlées
au téléchargement, une expiration alignée sur la conservation de la campagne
et une gestion explicite des fichiers absents. Un PVC n'est partagé que si
son montage et son mode d'accès le garantissent ; ne pas compter sur un disque
local entre instances. **Cette solution n'est pas développée dans l'étude.**

## Reproduction, contrôles et fichiers livrés

Commandes exécutées depuis la racine du dépôt :

```powershell
docker ps --format '{{.Names}} {{.Image}} {{.Ports}}'
docker image ls postgres --format '{{.Repository}}:{{.Tag}} {{.ID}}'
app-suivi-reconciliation/.venv/Scripts/python.exe tools/measure_jdd_postgresql.py --help
app-suivi-reconciliation/.venv/Scripts/python.exe tools/measure_jdd_postgresql.py --docker
docker ps --filter label=purpose=jdd-volume-disposable --format '{{.Names}}'
app-suivi-reconciliation/.venv/Scripts/python.exe tools/summarize_jdd_postgresql.py .work_app/jdd-volume-20261213/results.json --output .work_app/jdd-volume-20261213/summary.json --evidence-output docs/volumetrie_jdd_postgresql_mesures.json
app-suivi-reconciliation/.venv/Scripts/python.exe -m unittest discover -s tests -p test_jdd_volume_study.py
app-suivi-reconciliation/.venv/Scripts/ruff.exe check tools/measure_jdd_postgresql.py tools/summarize_jdd_postgresql.py tests/test_jdd_volume_study.py
```

Les consultations `rg`, `Get-Content` et `git status` ont servi à l'audit du
code et des journaux, sans exécuter les imports trouvés. Docker a d'abord refusé
l'accès depuis le bac à sable ; les consultations puis le protocole ont été
exécutés après autorisation. Des erreurs de syntaxe/formatage du nouveau script
ont été corrigées avant les mesures ; **un seul protocole de performance a été
lancé, sans réinitialisation de compteur**.

Résultats : **18 mesures PostgreSQL réussies** (A/B/C × 2 tailles × 3 répétitions),
10 000 vérifications de fidélité réussies, **4 tests unitaires réussis**. Le
conteneur de test a été détruit ; la vérification Docker filtrée ne retourne
plus aucun conteneur de l'étude. Le résultat agrégé et son budget unique sont
archivés dans `docs/volumetrie_jdd_postgresql_mesures.json`, sans lignes,
identifiants de personnes, codes projet ou montants individuels.
Le contrôle Ruff final réussit. `git diff --check` ne signale rien, mais les
fichiers ajoutés ne sont pas indexés : ce dernier contrôle ne remplace donc
pas Ruff et les tests sur leur contenu.

Le script `tools/measure_jdd_postgresql.py` supervise la durée globale et
refuse de relancer une étude dans un dossier contenant déjà `budget.json`.
Le worker utilise des délais SQL de 10 s, de verrou de 2 s et de transaction
de 30 s. Il ne peut être utilisé pour publier une campagne. Sans `--docker`
ou si le conteneur est indisponible, il livre uniquement la sérialisation et
indique l'absence de mesure physique. Une nouvelle étude future doit utiliser
un nouveau dossier explicitement choisi, et son propre budget autorisé ;
aucun nouvel essai n'a été lancé ici après la fin des 55,790 s.

Fichiers ajoutés par cette étude : ce rapport, les mesures JSON agrégées,
`tools/measure_jdd_postgresql.py`, `tools/summarize_jdd_postgresql.py`,
`tools/jdd_postgresql_readonly.sql` et `tests/test_jdd_volume_study.py`.
Les fichiers du lot d'export antérieur sont conservés sans modification.
**Aucune dépendance installée, migration, modification du moteur, base métier
modifiée, réimportation, purge applicative ou déploiement.**
