# Audit P0 — Export du JDD corrigé — Dump du 29 décembre 2026

## 1. Synthèse exécutive

**Trois dépenses bloquent la reconstruction sur les 468 231 dépenses présentes de la campagne 5. Une seule appartient aux 160 projets du job en échec.**

| Projet | Id Atlas | Montant retenu | Affectation SAGE | Écart affecté − retenu | Évolution depuis le premier audit |
| --- | --- | ---: | ---: | ---: | --- |
| `23DDU0C023` | `1869567` | 429,44 € | 429,45 € | +0,01 € | Nouveau cas ; bloque le job des 160 projets |
| `23SANIC888` | `1770777` | 209,19 € | 209,20 € | +0,01 € | Ancien cas persistant, hors matrice |
| `24DOP0C284` | `1616878` | 11,43 € | 11,44 € | +0,01 € | Ancien cas persistant, hors matrice |

Le précédent blocage `22GEF0C204 / 1596616` **n’est plus présent** : le nouveau dump contient une correction active et un lien courant à 362,25 €, égal aux parts. Cette correction existait avant l’audit.

La cause reste la divergence entre les parcours métier, qui acceptent un écart de 0,01 €, et l’export, qui exige une égalité exacte. Le nouveau cas a été confirmé directement dans la campagne 5 ; les deux cas persistants ont été repris depuis la campagne 4. Les reprises ne sont donc pas l’unique producteur du problème.

**Audit uniquement : aucune modification applicative, aucune réparation de données et aucune connexion à la base de production active.** Les deux scripts d’audit ont été adaptés pour utiliser un port et un répertoire distincts, enrichir les diagnostics et comparer les deux dumps. Les résultats du premier audit sont conservés.

## 2. Méthodologie et concordance

### Dump et copie isolée

- Fichier : `data/temp/rappro_sage_atlas_prod_audit_export_29122026.dump`.
- Taille : 2 014 059 426 octets.
- SHA-256 : `191a8add86f9d0a7454fad69e5676a251d7565cb5f474e537bf999438246900a`.
- Archive créée le 29/12/2026 à **12:40:53 UTC**, après la fin du job étudié ; 619 entrées de manifeste, format CUSTOM, compression gzip.
- PostgreSQL/pg_dump source annoncés par l’archive : 19.0.
- Conteneur dédié : `equinoxe-audit-export-29122026`, PostgreSQL 18.7, base `audit_export`, port **127.0.0.1:55459**. Le dump est monté en lecture seule.
- Restauration `pg_restore --no-owner --no-privileges -j 4` : code de sortie **0**, journal sans erreur. Statistiques de la copie actualisées par `ANALYZE`.

La différence PostgreSQL source 19/restauration 18.7 reste documentée : les lectures et la reproduction réussissent, sans prétendre reproduire le serveur de production à l’identique.

Les scripts imposent la connexion locale avant l’initialisation Django et exécutent leurs lectures dans une transaction **REPEATABLE READ, READ ONLY**. Aucun worker d’export, migration ou recalcul persistant du cadrage n’a été lancé. Les paramètres de connexion du `.env` applicatif ne sont pas utilisés.

### Campagne, code et job

La campagne courante est la **5**, `Rapprochement 2026 — 2026-12-29`, publiée et intégrale, succédant à la campagne 4 du précédent audit. Son manifeste décrit les 31 colonnes sans conflit d’identité déclaré.

Code local utilisé : `d692b36680a0d26394a6add1e7dbbc65afac83d0`. La branche locale `main`, `b3a52bdbcbd30bda1b57e460c37b51f58fce8c86`, a le même contenu dans `app-suivi-reconciliation` et `reconciliation_contract`. Le moteur `corrected_jdd.py` ne présente pas de différence avec le code du premier audit, `a91f468`. Les 74 migrations de la base sont compatibles avec les migrations locales : aucune migration locale absente du dump.

**Le SHA effectif de l’image du worker de production n’est pas attesté par le dump.** La concordance campagne/job/schéma et la reproduction de l’exception sont établies ; l’identité exacte du binaire déployé reste une limite.

Job étudié : `5d682708-ced4-479a-8507-f28f9ea8b1e6`, campagne 5, état `FAILED`, phase `WRITING` :

- Créé le 29/12 à **12:34:55 UTC** ; terminé à **12:37:58 UTC**.
- 160 projets ; **244 060 lignes** enregistrées dans le job ; dernière progression persistée : **120 202 lignes**.
- Reproduction stricte sur l’état du dump : **122 893 lignes émises**, puis `individual_distribution`, observation **1788174**, Atlas **1869567**, projet **23DDU0C023**, retenu **429,44 €**, affecté **429,450000000 €**.

La progression persistée du job est échantillonnée et ne constitue pas le compteur exact à l’exception.

### Écart temporel entre job et dump : cinq lignes supplémentaires expliquées

Le même périmètre contient **244 065 lignes dans le dump**, soit cinq de plus que le compteur du job. Les événements SAGE expliquent cet écart : cinq `GENERATE` du projet `23DDU0C023`, lignes générées 1016 à 1020, après le démarrage du job :

| Événement | Ligne générée | Heure UTC |
| --- | ---: | --- |
| 1024 | 1016 | 12:37:37 |
| 1025 | 1017 | 12:38:12 |
| 1026 | 1018 | 12:38:12 |
| 1027 | 1019 | 12:38:12 |
| 1028 | 1020 | 12:38:38 |

Une création intervient pendant le job et quatre après sa fin, avant le dump. Il ne faut donc pas exiger une égalité entre le compteur historique du job et le flux actuel. La reconstruction est réalisée sur l’état sauvegardé, sans reconstituer artificiellement l’instantané passé. Ces lignes générées passent leurs contrôles et ne sont pas la cause du blocage reproduit.

### Étendue des vérifications

Reproduction avec le véritable `Reconstruction`, puis diagnostic indépendant de chaque dépense avec `DecisionBatch` et `_atlas_row()` inchangés, par lots de 500. Chaque exception est conservée et le diagnostic poursuit les autres dépenses ; aucun JDD partiel n’est publié.

Les projets comportant seulement des lignes générées sont inclus dans la sélection de l’outil d’audit. Les contributions de lignes générées sont vérifiées par `_generated_row()`. Les comparaisons comptables sont réalisées avec `_compare()` pour les projets sans ligne bloquante. Les projets bloqués font l’objet d’une analyse arithmétique séparée, sans neutralisation des contrôles.

Les 456 liens courants, les affectations et les historiques pertinents sont examinés en ensembles. Le contrôle de périmètre des écritures et le prédicat `inactive_assignment` sont également vérifiés indépendamment pour révéler les contrôles masqués par la première exception.

## 3. Résultats quantitatifs

| Périmètre au moment du dump | Projets | Dépenses Atlas présentes | Contributions générées exportables | Total de lignes | Dépenses bloquantes |
| --- | ---: | ---: | ---: | ---: | ---: |
| Projets du job | 160 | 243 469 | 596 | **244 065** | **1** |
| Campagne entière | 1 631 | 468 231 | 984 | **469 215** | **3** |

Les 984 contributions exportables comprennent **981 ACTIVE et 3 REVIEW**. L’état REVIEW est admis par le moteur avec signalement de réexamen ; il ne constitue pas ici un blocage. Les 27 REPLACED, une DELETED et une SUSPENDED sont exclues selon les filtres du véritable moteur.

131 observations supplémentaires, réparties sur 74 projets, sont marquées absentes et n’appartiennent pas au flux exporté. L’examen SQL des liens n’est pas limité aux observations présentes.

| Diagnostic des 456 liens courants | Nombre |
| --- | ---: |
| Somme des parts exactement égale au montant du lien | 453 |
| Écart non nul, dans la tolérance canonique de 0,01 € | 3 |
| Lien courant sans affectation active | 0 |
| Affectation insuffisante ou excédentaire hors tolérance | 0 |
| Incohérence de signe | 0 |
| Écriture hors campagne/projet ou inéligible | 0 |

Les trois exceptions effectives appartiennent à `individual_distribution`. Aucun autre type d’exception n’est survenu sur les autres dépenses ou les lignes générées.

Comparaisons réelles au cadrage : **1 597 projets concordants, 31 comparaisons indisponibles, 3 interrompues par une dépense bloquante**. Aucun `accounting_mismatch` n’a été levé pour les 1 628 projets sans dépense bloquante. L’indisponibilité d’une comparaison ne certifie pas une concordance comptable.

Les trois écarts sont positifs : **+0,03 € cumulés** entre parts et références. Ce sont trois décisions distinctes ; le faible montant ne permet pas de contourner leurs contrôles.

## 4. Dépenses bloquantes et évolution

| Projet / Atlas | Observation | Lien | BAP | Pièce SAGE affectée |
| --- | ---: | ---: | --- | --- |
| `23DDU0C023 / 1869567` | 1788174 | 1187 | `BAPETR260903375` | `CDF0126091472` |
| `23SANIC888 / 1770777` | 1782341 | 784 | `BAPETR260702764` | `GNN0126070507` |
| `24DOP0C284 / 1616878` | 1778649 | 753 | `BAPPJT260203980` | `CIF0126030660` |

| Id Atlas | Charges projet source exactes | Référence canonique / lien | Affectation active = montant SAGE sélectionné |
| --- | ---: | ---: | ---: |
| 1869567 | 429,445 € | 429,44 € | 429,450000000 € |
| 1770777 | 209,1907 € | 209,19 € | 209,200000000 € |
| 1616878 | 11,4336 € | 11,43 € | 11,440000000 € |

Les trois liens sont actifs et courants, chacun avec une affectation active et aucune inactive. Aucune correction Atlas n’est associée à ces trois cas. Les écritures sont éligibles, du même projet et de la campagne 5. Les références SAGE de ce tableau proviennent des affectations ; les pièces et montants SAGE source d’Atlas sont absents.

### Nouveau cas : 23DDU0C023 / 1869567

Source `Envoyé SAGE`. Lien 1187, affectation 1189 vers l’écriture 2063871. Revue 16254 `VALIDATED` et courante, montant effectif **429,44 €**, origine de validation campagne **5**.

Événement `DECISION` 6300 à 09:57:25 UTC, puis `LINK` **6301 à 09:58:58 UTC**, acteur 1, commentaire « Correspondance de dépense ». La décision et le lien conservent 429,44 €, tandis que la pièce SAGE et la part valent 429,45 €. C’est une confirmation dans la campagne actuelle, pas seulement une anomalie historique réimportée.

### Cas persistant : 23SANIC888 / 1770777

Source `Comptabilisé` incomplète, masque **7** : montant SAGE Atlas, pièce et date comptable source absents ou invalides. Pas de `CampaignReview` associée ; la confirmation d’inventaire sans proposition moteur est un cas applicatif prévu.

Origine du lien en campagne 3 ; nouvelle reprise de campagne 4 vers 5 : `LINK` **4695** à 03:31:23 UTC, puis `CARRY` **4696** à 03:31:24 UTC. Le rejeu conserve 209,19 € contre 209,20 € de parts. Le `LINK` technique de reprise ne constitue pas une décision humaine nouvelle.

### Cas persistant : 24DOP0C284 / 1616878

Source `Comptabilisé` incomplète, masque **7**, sans revue moteur associée. Origine du lien en campagne 3 après réexamen ; nouvelle reprise depuis la campagne 4 : `LINK` **4629** à 03:29:38 UTC, puis `CARRY` **4630** à 03:29:39 UTC. Le même écart de 0,01 € persiste.

### Ancien cas désormais non bloquant : 22GEF0C204 / 1596616

Le nouveau dump contient une correction `AMOUNT` à **362,25 €** et un lien courant **835**, lui aussi à **362,25 €**, égal aux parts actives. Événements de campagne 4 : `CORRECTION` **4555** le 28/12 à 20:25:50 UTC, puis `LINK` **4556** à 20:27:16 UTC ; reprise en campagne 5 par `CARRY` **4944** le 29/12 à 03:32:49 UTC.

Cette dépense a été évaluée sans exception. Son évolution est établie par les données et les preuves, sans intervention de l’audit. Cela ne justifie pas de reproduire automatiquement cette correction sur les trois autres décisions.

## 5. Cause racine et précision

Le chemin démontré reste :

1. `confirm_inventory_link()` accepte `abs(reference - parts) <= tolerance`, ici 0,01 €, puis persiste le montant de référence dans le lien et les parts SAGE séparément.
2. `_mirror_link()` peut valider une revue au montant du lien : 429,44 € dans le nouveau cas.
3. `current_manual_link()` contrôle activité, version et concordance avec la référence de comparaison ; il ne garantit pas la somme des allocations.
4. `business_inputs()` considère le lien effectif dans la tolérance et projette les montants réellement affectés dans les contrôles.
5. `DecisionBatch.effects()` exige au contraire **l’égalité exacte** entre parts et montant du lien. L’exception est donc conforme à ce moteur, mais les producteurs autorisent l’état qui la déclenche.

Les montants sont des `Decimal`. Les liens sont à deux décimales, les parts à neuf ; **429,450000000 est exactement différent de 429,44**. Ce n’est pas un bruit de calcul flottant.

L’import canonique quantifie les charges au centime ; `jdd_source` conserve les valeurs exactes. Dans le nouveau cas, 429,445 € devient 429,44 € dans la référence canonique. Le diagnostic distingue explicitement cet arrondi de la différence parts/lien ; aucune tolérance supplémentaire n’est ajoutée à l’export.

Le contrôle strict et un test qui attend son blocage pour une affectation métier tolérée existent depuis décembre, avant le dernier commit `d692b36`. Celui-ci concerne les preuves de validation Confirmé Atlas ; aucune modification de `corrected_jdd.py` n’est présente. L’historique `LINK` démontre le parcours de création du nouveau cas, sans établir une régression spécifique au dernier correctif.

## 6. Parcours fonctionnels examinés

| Parcours | Constat sur le nouveau dump |
| --- | --- |
| Correspondance individuelle | Producteur démontré du nouveau cas : lien confirmé dans la tolérance, parts différentes de la référence. |
| Validation collective | Utilise des `ControlContribution`, distinctes des liens d’inventaire. Trois événements collectifs de campagne 5 sont présents ; aucun des trois blocages n’est attribué à ce parcours. L’incident collectif évoqué précédemment n’est pas identifié ni reproduit. |
| Correction avant/après validation | L’ancien cas 1596616 montre une correction et une reconfirmation cohérentes, conservées lors de la reprise. Aucune correction sur les trois cas encore bloquants. |
| Ventilation du Contrôle financier | Le code construit des parts couvrant le montant saisi et délègue aux services communs. Aucune preuve n’attribue les trois anomalies à cette interface. |
| Affectation partielle | Les contrôles de signe/capacité/précision restent actifs. Les trois cas réels utilisent une écriture entière chacun : pas de partage partiel défectueux démontré. |
| Révision/annulation | Aucun lien courant sans affectation active observé. Les parts inactives sont conservées dans les preuves lorsque présentes. |
| Réexamen | Le cas historique 1616878 avait déjà été confirmé après réexamen ; le rejeu actuel conserve son écart. |
| Reprise intercampagnes | Les deux anciens cas sont repris de campagne 4 vers 5. Les services de reprise conservent ou réappliquent le contrat tolérant, sans garantir l’égalité exigée par l’export. |
| Correction de signe | Aucune `SIGN_ERROR` sur les trois cas. Aucun lien causal démontré. |
| Génération/suppression depuis SAGE | 984 contributions exportables contrôlées sans blocage. Les états exclus restent exclus. Cinq créations expliquent la différence entre le job et le dump. |

Les détails de contrôle et de décisions des lignes sans lien manuel sont également capturés par le script en cas d’exception ; aucune autre famille bloquante n’est apparue dans ce dump.

## 7. Impact comptable et contrôles masqués

### 23DDU0C023 : lien/revue différents des affectations effectives

Le cadrage confirme **429,45 €** sur `inventory:1788174`, alors que le lien et la revue retiennent **429,44 €**. Le prédicat suivant d’`effects()`, `inactive_assignment`, est donc lui aussi faux : **429,45 != 429,44**. Aucun autre lien courant ne présente ce prédicat en échec.

L’addition indépendante des lignes réussies et de la part de 429,45 € retrouve le total Atlas du cadrage : **1 363 560,80 €**. Ce cadrage n’a pas perdu l’affectation. Son écart Atlas/SAGE de −26,12 € n’est pas le contrôle qui bloque ici : le moteur compare sa reconstruction au montant Atlas du cadrage, pas à un écart Atlas/SAGE nul.

Corriger uniquement une part ou supprimer la première exception ne suffit donc pas à garantir l’alignement lien, revue et cadrage.

### Comptabilisés incomplets : divergence de projection persistante

| Projet | Éléments du cadrage sauvegardé | Comparaison indépendante |
| --- | --- | --- |
| `23SANIC888` | `accounted_expected = 816 952,26 €`, `accounted_projected = 816 952,27 €`. Alerte « Projection Atlas contradictoire : total retenu non attribuable aux sources ». | Montants individuels : **1 043 896,65 €** ; `data.totals.atlas` : **1 043 896,66 €** ; écart **−0,01 €**. |
| `24DOP0C284` | `accounted_expected = 119 408,12 €`, `accounted_projected = 119 408,13 €`. Autres alertes de données insuffisantes. | Total Atlas global indisponible et montants indéterminés sur d’autres lignes ; concordance globale non certifiable. |

Ces valeurs proviennent du cadrage persisté : aucun recalcul en écriture effectué. Les totaux explicatifs `data.totals` sont distingués des colonnes synthétiques, qui peuvent être nulles en présence d’alertes.

La divergence de `23SANIC888` est établie arithmétiquement, mais **le véritable moteur n’a pas traversé une seconde exception sur ce projet**, puisqu’il s’arrête d’abord à la distribution. Elle identifie un risque `accounting_mismatch` si l’on contournait le premier contrôle sans rendre les décisions cohérentes. Le résultat après un correctif dépendra du montant effectif arbitré.

Les validations et écritures SAGE n’ont pas été modifiées. Les parts restent égales aux écritures sélectionnées. Le défaut porte sur la coexistence de références/decisions/projections différentes, sans démontrer une erreur dans les écritures SAGE elles-mêmes.

## 8. Risques lors des prochains imports

Le nouveau dump confirme deux risques distincts : **la reprise conserve les anciens écarts et la confirmation individuelle peut en créer de nouveaux**. Réparer seulement les trois lignes actuelles ne prévient donc pas une nouvelle occurrence.

Les deux chemins de reprise, `intercampaign.carry_decisions()` et `business_carry._carry_legacy_actions()`, doivent partager le même contrat avec la confirmation, le miroir de revue, le réexamen et le cadrage. Conserver les protections de droits, versions, capacité, identité SAGE et traçabilité ; ne pas transformer silencieusement les décisions anciennes en décisions invalides.

Les dates des décisions humaines doivent rester distinctes des dates des `LINK` techniques de reprise.

## 9. Recommandations P0/P1/P2 — non appliquées

**P0 — Traitement des trois décisions et cohérence du cadrage.** Arbitrer le sens métier de l’écart accepté. Si l’écart reste autorisé, distinguer explicitement référence Atlas, montant effectif affecté/confirmé et résiduel accepté avec sa preuve ; conserver une vérification d’égalité exacte entre parts et montant effectif démontré. Si la règle exige une couverture exacte de la référence, procéder à une correction/reconfirmation ciblée et approuvée, comme le mécanisme visible sur l’ancien cas résolu, avec conservation des décisions et événements antérieurs.

Ne pas appliquer `link.amount = SUM(parts)` isolément, ne pas augmenter ou diminuer arbitrairement une part SAGE, ne pas arrondir les affectations et ne pas remplacer le contrôle d’export par une tolérance. Un changement du lien seul peut aussi le rendre non courant par rapport à la référence Atlas.

Si une réparation est décidée : prévisualisation des trois identités métier, montants et versions ; validation des preuves ; verrouillage de campagne/objets concernés ; transaction atomique ; clé d’idempotence ; événement correctif distinct avec avant/après et autorisation métier ; aucun écrasement d’historique ; contrôle exact de la revue, des parts et du cadrage avant validation. Tout changement depuis la prévisualisation doit provoquer un abandon.

**P1 — Prévention.** Centraliser le contrat référence/montant effectif/résiduel pour tous les producteurs et les deux reprises. Les nouvelles confirmations doivent produire une preuve exportable selon ce contrat. Préserver les neuf décimales SAGE et expliciter l’usage des montants Atlas canoniques au centime.

**P2 — Observabilité.** `ReconstructionBlocked` porte les identifiants et montants en attributs, mais `logger.exception()` ne les sérialise pas et le job conserve un message générique pour cette exception. Ajouter un événement structuré corrélé au job et à la campagne ; détails financiers réservés aux opérateurs habilités ; message utilisateur avec code de support. Le formateur textuel actuel doit également être adapté pour rendre les champs structurés visibles. La différence entre instantané du job et instantané du dump doit être indiquée lors d’un diagnostic historique.

## 10. Vérifications et plan de non-régression

Vérifications utiles réalisées : restauration sans erreur, contrôle READ ONLY, concordance campagne/job/schéma, explication des cinq créations intercalées, reproduction stricte, évaluation exhaustive des 468 231 dépenses et des 984 contributions exportables, comparaison au cadrage, contrôles indépendants des liens et comparaison avec les preuves du premier audit. Aucune suite de tests générale lancée.

Après validation d’un correctif :

- Reprendre les trois cas réels et l’ancien cas résolu ; vérifier les valeurs exportées, les références et le cadrage.
- Couvrir somme exacte, résiduel accepté et précision source à plus de deux décimales, y compris les Comptabilisés incomplets sans revue moteur.
- Vérifier correction/reconfirmation, annulation et les deux chemins de reprise, sans perte de réservation ni réécriture de preuve.
- Reconstruire strictement les 160 projets sur une copie cohérente, puis la campagne entière ; comparer les totaux disponibles au cadrage.
- Vérifier le contexte d’erreur dans le diagnostic autorisé et l’absence de fuite financière dans le message utilisateur.

## 11. Limites et livrables

Le SHA du worker déployé n’est pas attesté ; la restauration utilise PostgreSQL 18.7 alors que l’archive annonce 19.0. Le dump est postérieur au job et contient cinq créations supplémentaires démontrées. Les 31 comparaisons indisponibles et les autres données insuffisantes de `24DOP0C284` empêchent un quitus comptable global. Aucun Excel corrigé ni réparation n’a été exécuté ; les contrôles masqués sont diagnostiqués indépendamment, sans prétendre avoir réussi un export après correction.

Livrables locaux, dans un répertoire distinct du premier audit :

- [CSV exhaustif des trois dépenses bloquantes](output/audit-p0-export-jdd-29122026/anomalies-export-jdd.csv).
- [Comparatif des anciens et nouveaux blocages](output/audit-p0-export-jdd-29122026/evolution-blocages.csv).
- [Anomalies détaillées et historiques](output/audit-p0-export-jdd-29122026/anomalies.json), [456 liens examinés](output/audit-p0-export-jdd-29122026/manual-links.json), [comparaisons par projet](output/audit-p0-export-jdd-29122026/project-comparisons.json).
- [Provenance](output/audit-p0-export-jdd-29122026/provenance.json), [complément SQL, chronologie et événements de génération](output/audit-p0-export-jdd-29122026/sql-details.json).
- [Empreinte du dump](output/audit-p0-export-jdd-29122026/dump-sha256.txt), [manifeste](output/audit-p0-export-jdd-29122026/dump-toc.txt), [journal de restauration](output/audit-p0-export-jdd-29122026/restore.log).
- [Vérifications finales des comptages](output/audit-p0-export-jdd-29122026/validation-summary.json), [empreintes du code exécuté](output/audit-p0-export-jdd-29122026/code-sha256.json), [empreintes des livrables antérieurs conservés](output/audit-p0-export-jdd-29122026/previous-artifacts-sha256.json).
- [Script principal](tools/audit_p0_export_jdd.py) et [complément SQL paramétrable](tools/audit_p0_export_jdd_sql.py).

Après restauration de la copie locale sur le port 55459, depuis la racine du dépôt :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe tools/audit_p0_export_jdd.py --port 55459 --job 5d682708-ced4-479a-8507-f28f9ea8b1e6 --output output/audit-p0-export-jdd-29122026
app-suivi-reconciliation/.venv/Scripts/python.exe tools/audit_p0_export_jdd_sql.py --port 55459 --output output/audit-p0-export-jdd-29122026 --previous output/audit-p0-export-jdd
```

Le conteneur isolé et les résultats sont conservés pour revue. Les recommandations ne sont pas mises en œuvre avant validation des conclusions.
