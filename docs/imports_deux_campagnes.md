# Import successif de deux campagnes

## Périmètre du correctif

Le scénario de référence importe `data/outputs/campagne_28112026.jsonl`, puis
`data/outputs/campagne_04122026.jsonl`, avec le worker réel et PostgreSQL local.
Chaque fichier contient 396 016 observations Atlas, 544 136 écritures Sage,
13 953 propositions, 331 935 contrôles et 37 678 historiques BAP.

Les observations Atlas, propositions et contrôles sont identiques entre les
deux fichiers. La politique Sage du second exclut le préfixe `CLO`, soit
3 378 écritures dont l'éligibilité et la signature changent. Aucune preuve des
contrôles fournis ne porte ce préfixe. Cette différence est conservée.
Le nom interne du premier fichier indique le 29/11, malgré son nom de fichier
et sa date de référence du 28/11 ; le rejeu conserve son en-tête original.

## Modifications

- Les identités cibles de l'historique BAP sont insérées par lot, avec unicité
  SQL, au lieu d'un `get_or_create` par observation. Leur création reste dans
  la transaction du lot et le checkpoint reste enregistré après les écritures.
- PostgreSQL actualise les statistiques des deux inventaires après le staging,
  puis celles des contrôles et des revues avant le report des validations. Le second
  `ANALYZE` utilise la connexion qui vient d'insérer les contrôles : il voit
  les écritures non encore publiées, contrairement à une connexion externe.
- Les contrôles globaux sont également analysés juste après leur création,
  avant la reprise des actions et la cascade ODG. La seconde campagne du rejeu
  a révélé des lenteurs supplémentaires dans ces phases et dans le cadrage ;
  cette actualisation évite de leur transmettre les estimations de la campagne
  précédente. Le gain sur ces phases n'a pas été remesuré sur le fichier complet.
- La reconstruction des indicateurs de consultation analyse aussi les contextes
  et contrôles globaux nouvellement chargés. Leur mise à jour filtre les
  contrôles par `EXISTS`, puis affecte `has_pending=True`, au lieu de cumuler
  un `IN` et une sous-requête corrélée dans l'affectation. Le contrôle du projet,
  l'effacement des anciennes alertes et les décisions sont conservés.
- Les analyses concernent uniquement les tables ayant reçu au moins
  10 000 lignes pour cette campagne. SQLite les ignore. Un refus de permission
  explicite est journalisé sans invalider la transaction de publication ; les
  autres erreurs conservent le traitement normal des erreurs et des reprises.

Les règles métier et la publication atomique sont conservées. Pas de migration,
de nouvelle dépendance ou de modification de configuration PostgreSQL.
La finalisation reste une transaction longue ; ce correctif ne refond pas
l'abandon ni l'interface de progression.

## Diagnostic et vérifications ciblées

Sur la seconde campagne réelle, avant l'analyse des contrôles, PostgreSQL
estimait une seule ligne pour la campagne nouvellement chargée, contre
331 935 lignes réellement insérées. L'analyse dans la transaction du worker
a pris 0,63 seconde. Le plan de la requête réelle de couverture utilise ensuite
l'index composé `campaign_control_key`, avec un passage au report des
validations sans attente prolongée.

Cette sous-estimation est confirmée. L'attente initiale de 507 secondes et son
plan avec `Materialize` n'ont pas été chronométrés/reproduits avant correction
dans ce rejeu. Les premiers plans de comparaison enregistrés portent sur la
couverture complète ; le plan de la requête réelle avec `LIMIT 1` a été capturé
après analyse. Aucun facteur d'accélération global avant/après n'est annoncé.

Cinq vérifications existantes passent sur PostgreSQL 18.7 : conservation de
la date, de l'auteur et du commentaire des décisions reportées ; invalidation
après changement de montant ; absences et réapparitions ; reprise des sources
optionnelles v3 et de l'historique BAP ; échec de publication avec conservation
du staging et de la campagne précédente. Deux vérifications ciblées passent
également sur SQLite (report des décisions et reprise v3/BAP).

Le rejeu a également identifié une autre requête bloquante lors de la seconde
publication : l'ancienne affectation corrélée de `has_pending` a pris
413,73 secondes. La correction de `control_index.py` a été ajoutée pendant
que cette requête était déjà en cours ; les durées du rejeu initial incluent
donc encore cette ancienne requête.

Une seule régression volumétrique a été ajoutée pour ce défaut : seconde
campagne non commitée, 100 000 contrôles et 10 000 contextes, avec séparation
des projets et suppression d'une alerte devenue orpheline. L'ancien code
échoue sur la limite SQL de 10 secondes. Le code corrigé passe, conserve la
décision et son empreinte ; ce test et la vérification d'idempotence existante
terminent ensemble en 6,67 secondes sur PostgreSQL. L'idempotence passe aussi
sur SQLite (2,19 secondes). Ces durées sont celles des tests, pas un gain
mesuré sur le rejeu complet de production.

Fichiers applicatifs modifiés : `imports_app/resumable.py`,
`reconciliation/campaigns.py`, `reconciliation/control_index.py`,
`reconciliation/test_control_index.py` et le nouveau
`reconciliation/import_statistics.py`, sous `app-suivi-reconciliation/`.
Le lanceur `examples/replay_campaign_pair.py` et le présent guide complètent
le correctif. Aucune migration n'est nécessaire.

## Rejouer le scénario

### Résultat du rejeu complet initial

Les deux jobs se terminent en `SUCCESS`. La seconde campagne référence la
première et devient l'unique campagne courante ; la première reste publiée
en historique. La base temporaire est supprimée en fin de rejeu.

| Mesure | Fichier du 28/11 | Fichier du 04/12 |
| --- | ---: | ---: |
| Durée totale du rejeu initial | 45 min 40 s | 1 h 23 min 43 s |
| Observations Atlas présentes | 396 016 nouvelles | 396 016 inchangées |
| Revues classées CARRIED | 0 | 11 714 |
| Revues classées UNCHANGED | 0 | 3 584 |
| Revues classées CHANGED | 0 | 92 |
| Contrôles globaux | 698,91 s | 863,02 s |
| Cascade ODG | 217,53 s | 847,06 s |
| Reconstruction des indicateurs | 1,14 s | 415,10 s |
| Cadrage comptable | 185,26 s | 1 677,46 s |

Ces durées décrivent le rejeu initial, commencé avant l'ajout des corrections
des indicateurs et des statistiques des contrôles globaux/revues. Elles ne
mesurent pas la durée finale après tous les correctifs. Les derniers correctifs
sont validés par les vérifications ciblées décrites plus haut, sans répéter
les deux imports complets. Le pic mémoire du processus de rejeu est de
2,98 Gio, cumulé sur ses deux imports, distinct de la mémoire PostgreSQL.

Les 92 classements `CHANGED` doivent être examinés si une reprise entièrement
identique est attendue. Leurs motifs détaillés n'ont pas été exportés lors de
ce premier rejeu ; aucune cause précise ne leur est attribuée. Le lanceur
exporte désormais les motifs regroupés lors d'un prochain rejeu. Les tests
ciblés de conservation des décisions manuelles restent réussis.

Le rapport brut local est `.work_app/replay_pair_after.json` (`complete=true`).

### Commande

Avec le PostgreSQL local défini dans `compose.test.yml`, depuis la racine :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe -u -m examples.replay_campaign_pair --first data/outputs/campagne_28112026.jsonl --second data/outputs/campagne_04122026.jsonl --report .work_app/replay_pair_after.json
```

Le lanceur impose PostgreSQL sur `127.0.0.1:55438`, le stockage filesystem
et les paramètres de test locaux. Il crée une base `replay_pair_<identifiant>`
avec les migrations, copie les deux fichiers pour le worker, puis supprime
la base et ces copies en fin d'exécution. Les sources et la base applicative
ne sont pas modifiées. Le rapport reste disponible même en cas d'échec.

Le rapport contient les états des jobs, les durées des phases, la répartition
des comparaisons d'inventaire et des reports de décisions, ainsi que les plans
de couverture avant/après `ANALYZE`. La deuxième campagne doit référencer la
première ; une seule campagne doit être courante après publication.
Il s'agit d'un rejeu fonctionnel, sans répétitions de benchmark.

## Déploiement

Déployer le même code sur le serveur web et le worker, en DEV puis PREPROD
avant PROD, sur Onyxia comme Clever Cloud. Laisser terminer l'import actif
avant de remplacer son worker. Aucune opération SQL manuelle n'est nécessaire.
Le compte PostgreSQL doit pouvoir analyser les tables qu'il importe pour
bénéficier du correctif de statistiques. Les journaux `import_analyze` donnent
la table, le volume importé et la durée de chaque analyse.

Les procédures existantes restent applicables :
[Onyxia/PVC](imports_reprenables_onyxia.md) et
[Clever Cloud/Cellar](imports_clever_cloud.md).
