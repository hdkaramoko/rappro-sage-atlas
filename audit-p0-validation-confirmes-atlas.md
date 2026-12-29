# Audit P0 — Validation des « Confirmés dans Atlas »

## 1. Synthèse exécutive

**Cause démontrée : une preuve locale Atlas produit une proposition sans candidate SAGE ; la validation manuelle exige ensuite une écriture SAGE unique, sans proposer de choix lorsque cette unicité échoue.**

Pour les deux lignes `1939341` et `1939339`, SAGE contient **deux écritures distinctes de 6,99 €**, et non une écriture globale de 13,98 €. Les deux écritures satisfont les mêmes critères du résolveur. L’erreur signalée est reproduite en appelant le véritable `confirmed_manual_evidence()` avec les valeurs demandées. Ce contrôle protège une ambiguïté réelle ; le défaut fonctionnel est l’impasse de sélection qui suit.

Une seconde divergence interdit l’automatisme collectif existant : les 12 lignes Atlas de la pièce portent le BAP `BAPPJT261102309`, les 12 écritures SAGE portent `BAPPJT261102659`. Les totaux de pièce sont pourtant égaux : **1 718,21 €** de chaque côté. Le diagnostic reste `PIECE_MISMATCH` sur les identités BAP.

Population : **1 983** propositions confirmées ; **1 917** validées et actuelles ; **66** restantes. Parmi ces 66, **3** reproduisent le message du résolveur : les deux signalées et une ligne de 175 € dont le tiers diffère entre Atlas et SAGE. Les 63 autres passent le résolveur ; leur validation complète n’est pas présumée acquise.

**Aucun correctif applicatif, aucune modification du JSONL, aucune écriture métier ou opération sur la production active.** Seuls des scripts, résultats et ce rapport sont ajoutés au workspace.

## 2. Environnement et données utilisées

- Sauvegarde fournie : `data/temp/rappro_sage_atlas_prod_28122026_investigation.dump`, 1 491 524 614 octets.
- SHA-256 recalculé : `1a6274173d9b2b1fe2b97110d01e64e4fa304bf3ed1ba49addaf05335b6a5fa9`.
- Réutilisation de la restauration isolée de cette sauvegarde, déjà documentée dans [l’audit export](audit-p0-export-jdd-corrige.md#2-méthodologie-et-concordance) : conteneur `equinoxe-audit-export-28122026`, base `audit_export`, `127.0.0.1:55458`, dump monté en lecture seule. Pas de nouvelle restauration ni de modification de cette copie pendant cet audit.
- PostgreSQL local 18.7. Le manifeste du dump annonce 19.0 selon l’audit de restauration existant ; cette différence reste une limite de fidélité d’environnement.
- Connexion imposée localement, `default_transaction_read_only=on`, puis `REPEATABLE READ, READ ONLY`. Aucun `.env` de production utilisé. Pas de migration, worker ou recalcul persistant.
- Campagne courante **4**, « Rapprochement 2026 — 2026-12-26 », publiée, inventaire intégral ; importée le 28/12. Historique 1 → 3 → 4 (15/12, 22/12, 26/12).
- Code analysé : `a91f4685627d45398736d7c86eac2091833befab`. Aucun écart de contenu avec la branche locale `main` pour `app-suivi-reconciliation` et `reconciliation_contract`.
- **Version binaire exacte déployée non prouvée** : ni digest d’image ni SHA du worker en production fournis. Le schéma, les instantanés, le JSONL et le message observé concordent avec ce code. La correspondance n’est pas une certification du SHA déployé.
- JSONL retrouvé sous un nom trompeur : `data/outputs/campagne_25122026.jsonl`. Son SHA-256 **`60f19fd4548d974e20ad8447e29563f39eebe3f97cc232f8905ccd3ca78f295e`** égale exactement `Campaign.file_hash` ; ses métadonnées identifient le 26/12. Il s’agit donc bien du fichier importé, indépendamment de son nom.

Preuves : [environment.json](output/audit-confirmes-atlas/environment.json), [jsonl_provenance.json](output/audit-confirmes-atlas/jsonl_provenance.json), [migrations.json](output/audit-confirmes-atlas/migrations.json).

## 3. Reconstitution du cas signalé

| Source Atlas | Libellé | Ligne applicative | Projet | Montant | État |
|---|---|---:|---|---:|---|
| 1939341 | Forfait 3 | 9 | 24DDU0C314 | 6,99 € | DRAFT, version 0 |
| 1939339 | Forfait 1 | 11 | 24DDU0C314 | 6,99 € | DRAFT, version 0 |

Même pièce `FAF0126111155`, même date `2026-11-23`, même tiers `PASQUIER_LAURE`, même BAP Atlas `BAPPJT261102309`. Aucune décision antérieure validée sur ces deux lignes : instantanés des campagnes 1, 3 et 4 en DRAFT ; aucune `ReviewEvent` ni `CampaignAction` associée retrouvée. Les campagnes 3 et 4 les classent `UNCHANGED`, avec motif « Pièce non réconciliée : aucune validation collective ».

Les 12 écritures de cette pièce sont présentes dans l’inventaire SAGE de la campagne 4, toutes éligibles, sur le même projet. Aucune écriture de cette pièce trouvée sur un autre projet dans cet inventaire. Leurs montants sont : 1 500,00 ; 6,99 ; 0,94 ; 6,99 ; 37,70 ; 29,29 ; 39,07 ; 35,01 ; 28,28 ; 5,66 ; 13,20 ; 15,08 €.

Les deux écritures de 6,99 € ont le même journal `ACHAT`, la même ligne comptable `3`, le même compte `626200`, mais des lignes analytiques **1 et 3** et des références techniques distinctes :

- `1e4a8455d2018f60c44d396efdb2d31448f2443046a69bdb71fc1bca7f4b9679` — analytique 1.
- `cd58d7a3b322dfd814533e51d884625ad6ceef1ec812308d26ebe129f2467406` — analytique 3.

Le libellé SAGE commun est « Perdiem Rodrigues nov26 » ; le BAP SAGE commun est `BAPPJT261102659`. Aucune contribution de validation et aucune allocation manuelle sur la pièce dans la campagne 4 : les écritures ne sont pas déjà réservées par ces mécanismes applicatifs. Cela ne prouve pas une absence d’utilisation extérieure à Équinoxe.

Une autre observation Atlas porte le BAP `BAPPJT261102659` : `1941868`, Comptabilisé, 35,00 €, sur **une autre pièce**, `FAF0126111766`. Ce fait ne permet pas de décider quel BAP doit être corrigé.

Preuves intégrales : [targets.json](output/audit-confirmes-atlas/targets.json), [sage_document_all_campaigns.json](output/audit-confirmes-atlas/sage_document_all_campaigns.json), [piece_detail.json](output/audit-confirmes-atlas/piece_detail.json), [inventory_history.json](output/audit-confirmes-atlas/inventory_history.json), [reservations.json](output/audit-confirmes-atlas/reservations.json), [allocations.json](output/audit-confirmes-atlas/allocations.json).

## 4. Cause racine démontrée

Trois comportements s’enchaînent :

1. **Confirmation locale et individuelle intentionnelle.** `confirmed_atlas_mask()` vérifie seulement pièce/date/montant renseignés dans Atlas. `confirmed_result()` produit `MATCHED`, confiance 1 et un groupe `ATLAS_CONFIRMED:<position>`, sans revendiquer d’écriture SAGE. Les lignes sortent de la cascade ordinaire de matching. Le regroupement individuel n’est donc pas une perte à l’import.
2. **Automatisme collectif correctement refusé.** La pièce a 12 lignes Atlas et 12 écritures SAGE, sommes égales, mais les BAP diffèrent. `check_piece()` exige les multisets tiers/BAP/montants compatibles ; `prepare_piece()` refuse `PIECE_MISMATCH`. Il ne faut pas activer cet automatisme en ignorant le BAP.
3. **Résolution manuelle et écran incompatibles dans ce cas.** `confirmed_manual_evidence()` tolère un BAP différent après décision humaine, mais exige une seule entrée complète de même projet/exercice/pièce/date/tiers/montant signé. Ici `len(matches) == 2`. Il réclame une sélection ; `candidates_for()` lit exclusivement `group.evidence`, vide par construction pour ces propositions. Aucune sélection n’est possible dans ce parcours.

L’ambiguïté est réelle, mais les deux identités analytiques SAGE sont distinctes et disponibles dans l’inventaire importé. Un choix explicite peut être proposé sans inventer ni reconstruire une écriture. L’audit ne déduit pas de lien certain « Forfait 1 → analytique 1 » sur la seule similarité des noms.

## 5. Code et flux de données

| Étape | Référence précise | Comportement |
|---|---|---|
| Éligibilité locale | `reconciliation/matching/exact.py:10`, `confirmed_atlas_mask` | Pièce/date/montant non nuls ; pas de recherche SAGE |
| Priorité de cette règle | `reconciliation/matching/engine.py:55` | Sources Envoyé SAGE ; Confirmé extrait avant les autres règles |
| Groupe individuel | `reconciliation/matching/results.py:21`, `confirmed_result` | Un ID Atlas ; montant SAGE copié de `confirmed_amount` Atlas |
| Export proposition | `reconciliation/exporters/review.py:268-284` | Evidence issue des candidate IDs ; vide ici ; `sage_total` conservé |
| Autorisation AUTO | `reconciliation/exporters/review.py:319-326` | En mode actif, retrait de l’AUTO si pièce non réconciliée |
| Persistance | `app-suivi-reconciliation/reconciliation/review_import.py:20`, `upsert_group` | Recopie règle/statut/total/evidence, sans reconstruire de candidats |
| Validation | `app-suivi-reconciliation/reconciliation/review.py:144`, `decide`, condition vers 238 | Sous politique v3 `confirmed-exact-v2`, MANUAL VALIDATED sans sélection appelle le résolveur |
| Erreur | `app-suivi-reconciliation/reconciliation/validation_evidence.py:9`, condition 37-38 | Refus si nombre de matches différent de 1 ou références en collision |
| Choix affichés | `app-suivi-reconciliation/reconciliation/multiple_review.py:71`, `candidates_for` | Seulement les vraies lignes dans `group.evidence` |
| Contrôle collectif | `reconciliation_contract/piece_coherence.py:43`, `check_piece` ; `collective_validation.py:35`, `prepare_piece` | Totaux et multiplicités tiers/BAP signés, puis dates et réservations |
| Intégrité finale | `multiple_review.py:272/354/410` | `allocation_plan`, `diagnose_plan`, `apply_projection` : montant, capacité, références réservées, partage de pièce |

Les chemins courts dans les deux dernières lignes sont sous `app-suivi-reconciliation/reconciliation/`, sauf le contrat explicitement nommé.

Pour ces deux sources, propositions du JSONL aux lignes **1 146 750** et **1 146 752** : `evidence=[]`, `sage_total=6.99`, diagnostic `PIECE_MISMATCH`. Les instantanés et les groupes courants conservent ces informations : **aucune perte de candidate démontrée entre JSONL et base**. L’inventaire SAGE est un flux séparé, disponible pour la recherche ; son existence ne remplit pas automatiquement `evidence`.

L’écran mélange deux niveaux de preuve :

| Information affichée | Provenance |
|---|---|
| Confirmé dans Atlas | Libellé de la règle dans `presentation.py` |
| Correspondance trouvée | `group.match_status == MATCHED`, `templates/components/group_summary.html:4` |
| Montant SAGE 6,99 € | `group.sage_total`, provenant du montant renseigné **dans Atlas** |
| Écart nul | Différence total Atlas / total proposé ; `review_views.py:179`, `review_workspace.py:64` |
| 1 Atlas / 0 SAGE | Groupe individuel et nombre de candidates importées, `review_workspace.py:68-71` |
| Aucune candidate disponible | `individual_review.html:10` et `candidates_for()` |

L’affichage est explicable techniquement mais trompeur fonctionnellement : zéro candidate ne signifie pas zéro écriture dans l’inventaire ; « correspondance trouvée » ne distingue pas la preuve locale de la correspondance vérifiée avec SAGE.

L’historique Git situe le dernier changement des services concernés au commit `7445b7d` du 14/12, antérieur à la campagne active. Les deux lignes étaient déjà DRAFT dans la campagne 1. Les éléments observés ne démontrent donc pas une régression introduite par les évolutions du 27/12 sur les erreurs de signe ou l’optimisation d’import. Aucun bisect de versions historiques ni rejeu complet de leur environnement n’a été réalisé.

## 6. Investigations SQL et reproductions

Requêtes exactes paramétrées : [sql_queries.json](output/audit-confirmes-atlas/sql_queries.json) et [checks_sql.json](output/audit-confirmes-atlas/checks_sql.json). Le SQL compilé des principales lectures ORM est également fourni dans [orm_queries.json](output/audit-confirmes-atlas/orm_queries.json). Les paramètres sont fournis séparément. Scripts reproductibles : [audit_confirmes_atlas.py](tools/audit_confirmes_atlas.py), [audit_confirmes_atlas_detail.py](tools/audit_confirmes_atlas_detail.py), [audit_confirmes_atlas_checks.py](tools/audit_confirmes_atlas_checks.py). Les lectures ORM, leurs filtres et le prédicat de classement sont dans le premier script.

Exemple SQL de contrôle indépendant du périmètre :

```sql
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT g.data->>'rule' AS rule, count(*)
FROM reconciliation_campaignreview r
JOIN reconciliation_campaigngroup g ON g.id = r.group_id
WHERE r.campaign_id = 4
GROUP BY 1;

SELECT project_code, document, amount, eligible, entry_ref, data
FROM reconciliation_campaignsageentry
WHERE campaign_id = 4 AND document = 'FAF0126111155';
ROLLBACK;
```

Le décompte indépendant sur les photographies de campagne donne bien 1 983 Confirmés, identique à la projection courante analysée. La classification utilise exactement les critères d’identité et montant du résolveur, pas une simple égalité de total de pièce.

**Reproductions réellement exécutées :** résolveur applicatif sur 200 lignes (les 66 restantes et les 134 déjà validées avec ambiguïté individuelle) : 137 refus avec le message exact, 63 preuves uniques résolues. Parmi les 137 refus théoriques en revalidation manuelle, 134 concernent des décisions AUTO collectives actuelles ; seuls 3 sont des lignes restantes. `prepare_piece()` appelé sur les 12 membres de la pièce signalée refuse également avec « Pièce non réconciliée : aucune validation collective ».

**Limite de reproduction :** pas d’appel persistant à `decide()` ni de soumission navigateur. Ce service utilise des verrous et des écritures ; l’audit READ ONLY s’arrête au contrôle pur responsable de l’erreur, appelé avec les valeurs métier demandées. Les 63 réussites du résolveur ne valent pas 63 validations de bout en bout réussies.

## 7. Quantification globale

| Catégorie | Lignes | BAP | Projets | Atlas € | SAGE pièce €¹ | Validées actuelles | Restantes |
|---|---:|---:|---:|---:|---:|---:|---:|
| Total | 1983 | 986 | 326 | 1 063 403,67 | 1 061 778,24 | 1917 | 66 |
| Une correspondance individuelle | 1846 | 977 | 321 | 1 000 911,60 | 1 022 516,16 | 1783 | 63 |
| Plusieurs correspondances individuelles | 136 | 45 | 31 | 62 317,07 | 114 617,64 | 134 | 2 |
| Pièce présente, aucune correspondance individuelle | 1 | 1 | 1 | 175,00 | 175,00 | 0 | 1 |
| Aucune écriture de la pièce dans le contrôle | 0 | 0 | 0 | 0,00 | 0,00 | 0 | 0 |

Ces quatre classes individuelles sont exclusives. Une correspondance signifie ici compatible avec le prédicat du résolveur, avant les contrôles finaux de capacité et de partage.

| Catégorie | Lignes | BAP | Projets | Atlas € | SAGE pièce €¹ | Validées actuelles | Restantes |
|---|---:|---:|---:|---:|---:|---:|---:|
| Même pièce partagée entre lignes | 1447 | 450 | 188 | 190 798,06 | 189 304,51 | 1401 | 46 |
| Aucune candidate dans la proposition | 1983 | 986 | 326 | 1 063 403,67 | 1 061 778,24 | 1917 | 66 |
| Correspondance possible réservée ailleurs² | 139 | 48 | 35 | -536 636,55 | -486 040,21 | 139 | 0 |
| Résolveur manuel non unique / absent | 137 | 46 | 32 | 62 492,07 | 114 792,64 | 134 | 3 |
| Déjà validées avec plusieurs correspondances | 134 | 44 | 31 | 62 303,09 | 112 899,43 | 134 | 0 |

Les catégories de cette seconde table **se recouvrent** ; ne pas les additionner. ¹ Le montant SAGE est celui de **l’ensemble des écritures des pièces concernées**, dédupliquées par référence technique dans chaque catégorie, et non le montant arbitrairement affectable à chaque ligne. Les pièces peuvent contenir d’autres montants ; les totaux SAGE de classes différentes peuvent donc se recouvrir. Ces sommes ne constituent pas un rapprochement global Atlas/SAGE.

Toutes les 1 983 propositions ont zéro candidate dans `evidence`. Cela n’empêche pas 1 917 validations actuelles par les voies existantes.

**² Conflits :** le prédicat exploratoire `conflict` du fichier population repère **139 lignes** dont au moins une correspondance possible est réservée ailleurs ; il inclut les alternatives déjà prises par des pairs AUTO légitimes et **ne démontre pas 139 doubles affectations**. La vérification des références effectivement réservées sur les 14 469 contributions de campagne ne trouve aucune référence commune à deux contributions. Après rapprochement avec les 229 allocations manuelles actives sur liens actifs, **aucune ligne Confirmé ne porte de référence effectivement réservée par plusieurs propriétaires**. Pour cette catégorie de conflit matériel de références sur Confirmé : 0 ligne, 0 BAP, 0 projet, 0 € ; 0 validée / 0 restante. Cela ne certifie pas tous les contrôles de capacité et de fraîcheur du système.

Un partage de référence entre deux liens d’inventaire existe hors de cette population ; le modèle permet des parts d’écriture. Ce constat isolé n’est pas qualifié de double comptabilisation par cet audit.

Les **134** Confirmés validés avec plusieurs correspondances individuelles sont tous `AUTO`, avec affectation automatique et diagnostic `PIECE_RECONCILED`. Ils bénéficient d’une bijection collective vérifiée ; il faut préserver ces décisions. Une nouvelle validation manuelle sans réutiliser cette preuve pourrait les faire retomber dans le refus individuel.

Exemples issus de la base :

- `1582322` / `23DDU0C391` / `AVOPJT260102844` : unique, Atlas -228,08 €, décision VALIDATED.
- `1813636` / `22PSE0C169` / `BAPPJT260801413` : unique, Atlas 4 117,25 €, décision DRAFT.
- `1583301` / `24PSE0C309` / `BAPPJT260103216` : multiple, Atlas 1 300,00 €, décision VALIDATED.
- `1583300` / `24PSE0C309` / `BAPPJT260103216` : multiple, Atlas 1 300,00 €, décision VALIDATED.
- `1591564` / `24EDI0C192` / `BAPPJT260201459` : no_individual_match, Atlas 175,00 €, décision DRAFT.

Le troisième refus restant est `1591564` / projet `24EDI0C192` / BAP `BAPPJT260201459` / pièce `NDF0126020497` : Atlas attend le tiers **808734792**, SAGE porte **M80146**, montant 175 €, date 17/02/2026. La pièce existe, mais aucune entrée ne satisfait le tiers requis. C’est une divergence d’identité, distincte du cas des deux montants identiques.

Motifs persistés sur les 66 restantes (non exclusifs, reproduits tels quels) :

- 31 lignes : Capacité Sage insuffisante ou contrôle courant ambigu..
- 24 lignes : Pièce non réconciliée : aucune validation collective.
- 11 lignes : Motif antérieur : Capacité Sage insuffisante ou contrôle courant ambigu..
- 11 lignes : Réexamen précédent non résolu..

Liste exhaustive avec projets, BAP, montants, états et références : [population.json](output/audit-confirmes-atlas/population.json). Résultats des appels : [resolver_probes.json](output/audit-confirmes-atlas/resolver_probes.json). Agrégats et exemples : [summary.json](output/audit-confirmes-atlas/summary.json).

## 8. Analyse des impacts

| Domaine | Conséquence et exigence de correction |
|---|---|
| Individuel | Choix explicite nécessaire lorsque plusieurs références réelles satisfont l’identité ; message actionnable si divergence d’identité |
| Collectif | Ne pas relâcher silencieusement le critère BAP ; conserver les bijections existantes sur pièces réconciliées |
| Ventilation | Réserver chaque référence réelle avec son montant signé ; contrôler le solde de l’écriture sous verrou de campagne |
| Montants | L’écart d’écran nul n’est pas une preuve d’affectation ; préserver égalité des montants sélectionnés et règles de tolérance applicables |
| Cadrage projet | Sans décision nouvelle, les 12 lignes restent Envoyé SAGE ; une validation doit apporter seulement sa contribution réelle et déclencher le recalcul métier habituel |
| Export JDD | Sans validation, conserver le statut source ; après validation, contrôler référence et montant affectés via le moteur d’export, sans contourner ses contrôles |
| Campagne suivante | Ne pas persister un choix par rang d’écran ; reprendre une décision uniquement si sources et preuve SAGE restent compatibles |
| Réexamen | Changement de tiers/BAP, retrait d’écriture ou capacité consommée doit invalider ou soumettre à réexamen selon les règles existantes |
| Doubles comptes | Deux lignes de 6,99 € doivent consommer deux références distinctes ; jamais deux fois la même, ni le total 1 718,21 € pour chaque ligne |

Les effets comptables chiffrés d’une réparation ne sont pas simulés comme acquis : aucun scénario de décision n’a été persisté ni exporté. Il faudra comparer le cadrage et le JDD avant/après sur une copie jetable lors de la recette du correctif.

## 9. Recommandations priorisées

### P0 — Rendre le choix manuel réalisable sur l’inventaire existant

**Cause traitée :** résolveur non unique et liste de choix vide. Aujourd’hui le service réclame une sélection que le formulaire ne peut pas offrir. Cible : proposer les écritures SAGE importées éligibles de la pièce, avec identité technique, montant, date, tiers, BAP et disponibilité. Distinguer strictement ces choix de l’ancienne `evidence` moteur, qui doit rester immuable.

Fichiers/fonctions à étudier : `validation_evidence.confirmed_manual_evidence`, `multiple_review.candidates_for/selected_entries/allocation_plan/apply_projection`, `review.decide`, `review_views.review_detail`, formulaire de sélection et `templates/components/individual_review.html`. Le serveur recharge et valide la sélection ; il refuse référence hors périmètre, collision, montant différent, capacité consommée ou référence déjà réservée. Afficher et tracer explicitement l’écart de BAP ; ne pas le masquer dans le choix.

**Migration :** potentiellement aucune si les champs d’affectation et événements existants portent la provenance inventaire ; à confirmer à la conception. Si un nouveau format signé est nécessaire, versionner le contrat et préserver les décisions antérieures. **JSONL / réimport :** aucun besoin démontré pour cette campagne, l’inventaire complet est déjà importé. **Campagne actuelle :** correction possible via une décision métier normale après livraison et validation du parcours, sans nouvel import ; pas de patch SQL des groupes ou décisions. **Risques :** concurrence entre les deux lignes, confusion d’analytique, réservation en double et réexamen intercampagne. Tests détaillés en section 11.

### P0 — Faire arbitrer les divergences BAP et tiers

Le BAP source correct pour la pièce `FAF0126111155` ne peut pas être déduit de l’égalité des sommes. Faire confirmer le rattachement par le métier/comptabilité, puis sélectionner les écritures explicitement ou corriger les sources dans leur système légitime. Pour les 175 €, faire confirmer le lien éventuel entre `808734792` et `M80146` : ne pas supprimer le contrôle de tiers.

Fichiers concernés si le parcours doit porter cet arbitrage : `validation_evidence.py`, `review.py`, `history.py`, `business.py`, mécanismes de correction et de réexamen. Pas de migration certaine, pas de réimport nécessaire pour un rattachement manuel à l’inventaire existant ; si une source amont est corrigée, suivre le flux d’import normal. Le choix métier reste requis avant une réparation de ces identités.

### P1 — Sécuriser les confirmations et leur reprise

Cible : un diagnostic commun qui distingue preuve locale Atlas, preuve SAGE unique, choix multiple, divergence d’identité et indisponibilité. Réutiliser les contrôles de capacité et les événements existants ; préserver les 134 affectations collectives démontrées. Ne pas reconstruire leur affectation en prenant « la première écriture ».

Fichiers : `collective_validation.prepare_piece`, `piece_coherence.verified_assignment/compatible_piece_peer`, `auto_validation`, `multiple_review`, `intercampaign`, `reexamination`, `corrected_jdd` et calcul de cadrage. Migrations seulement si nouvelle provenance/signature persistée ; aucun réimport de principe. Risques : modification de signature qui rendrait massivement périmées des validations légitimes, différence entre validation humaine et AUTO, anciennes références absentes de la campagne suivante. Prévoir compatibilité explicite et tests de reprise avant déploiement.

### P2 — Corriger la présentation et les messages

Afficher « Informations comptables présentes dans Atlas » pour la preuve locale ; réserver « Écriture SAGE vérifiée » à une preuve réellement retrouvée. Distinguer montant déclaré Atlas, montant SAGE retrouvé et montant affecté. Afficher séparément « 0 candidate moteur » et « 12 écritures de pièce dans l’inventaire ». Si le choix est indisponible, expliquer la divergence réelle et l’action requise.

Fichiers : `presentation.py`, `review_workspace.workspace_context`, `review_views`, `group_summary.html`, `individual_review.html`, `piece_coherence.html`. Aucune migration, régénération JSONL ou réparation de données nécessaire. Risque limité aux libellés, mais harmoniser détail, liste, validation collective et aides.

## 10. Stratégie de correction de la campagne actuelle et exemples

1. Faire valider les conclusions et le parcours cible ; conserver le dump et les preuves.
2. Développer et recetter P0 sur une copie jetable, avec deux sessions concurrentes.
3. Recontrôler disponibilités et versions dans la campagne active au moment de la décision.
4. Après arbitrage métier, affecter chaque ligne de 6,99 € à une référence distincte ; conserver pièce/date et tracer BAP divergent et auteur. Une décision par référence, avec contrôle atomique et audit.
5. Vérifier cadrage projet, export JDD, puis répétition et reprise intercampagne. Aucun nouvel import n’est requis uniquement pour rendre ces deux choix possibles.

| Cas | Avant | Cible après décision autorisée |
|---|---|---|
| Forfait 3, 1939341 | 6,99 €, DRAFT, zéro candidate, deux matches serveur | Choix métier explicite d’une des deux références ; 6,99 € réservés ; Comptabilisé seulement si tous les contrôles passent |
| Forfait 1, 1939339 | Même impasse | Choix de l’autre référence disponible ; refus si reprise de la première |
| Pièce entière / BAP signalé | 12 Atlas et 12 SAGE, 1 718,21 € chacun, BAP différents, collectif refusé | Écart BAP arbitré et tracé ; ne pas déclarer la pièce automatiquement réconciliée en modifiant seulement son statut |
| Ligne 1591564, 175 € | Pièce trouvée mais tiers différent | Identité clarifiée ; aucun rapprochement automatique fondé uniquement sur 175 € |
| 134 AUTO collectives légitimes | Déjà validées, références distinctes, pièce réconciliée | Décisions préservées, pas de revalidation manuelle forcée |

Une réparation de données seule dans les tables signées n’est pas recommandée : `CampaignGroup`, contrôles et signatures décrivent l’import d’origine. Modifier `evidence` en place masquerait la provenance et pourrait casser reprise et audit. Préférer un nouveau choix applicatif traçable sur les données déjà disponibles.

## 11. Plan de tests et de non-régression

- Rejouer les deux lignes : deux références de 6,99 €, zéro candidate moteur, choix distincts possible ; vérifier signature, événement, montant et statut final.
- Deux sessions choisissent la même référence : une seule réservation acceptée ; aucune écriture partielle conservée après refus.
- BAP divergent explicitement présenté et audité ; le collectif standard reste refusé sans preuve compatible. Pièce équilibrée en somme mais incompatible en identités toujours refusée.
- Même pièce/date/tiers et montants identiques mais références analytiques distinctes ; collision de référence, tiers différent, date différente, signe inversé, capacité déjà consommée, écriture inéligible ou absente : contrôles maintenus.
- Une seule correspondance : conservation du parcours serveur existant ; absence de correspondance : explication exacte, aucun statut Comptabilisé implicite.
- Les 134 AUTO collectives gardent leur bijection et fraîcheur ; vérifier sélection manuelle, validations historiques et réexamen sans écrasement.
- Correction puis nouvelle campagne : reprise avec mêmes preuves, mise à revoir si preuve retirée ou identité changée ; pas d’affectation héritée sans contrôle.
- Cadrage et JDD avant/après : seulement 6,99 € par ligne, pas de duplication du total de pièce ; cohérence des montants à la précision requise et export effectif sans désactivation de contrôle.
- Interfaces individuelle et collective, droits d’accès, versions concurrentes et retour navigateur : statut Envoyé SAGE conservé tant que non validé, message et choix cohérents avec les données réellement disponibles.

Ces tests sont proposés pour le correctif futur. Cet audit a exécuté les lectures, classifications et appels purs décrits en section 6 ; il n’a pas implémenté ni recetté un correctif inexistant.

## 12. Limites et décisions nécessaires

**Faits démontrés :** import exact identifié par hash ; deux références SAGE de 6,99 € ; divergence BAP sur toute la pièce ; absence de réservations sur celle-ci ; zéro candidate par construction ; erreur reproduite au résolveur ; population et décisions AUTO vérifiées.

**Hypothèse à ne pas transformer en fait :** Forfait 1 correspondrait à l’analytique 1 et Forfait 3 à l’analytique 3. Le métier doit confirmer les liens. L’étiquette du forfait ne constitue pas seule une preuve d’identité comptable.

**À vérifier avant mise en production :** SHA/digest du code déployé, choix du BAP de référence, équivalence éventuelle des tiers de la ligne à 175 €, comportement transactionnel et complet du correctif, effets chiffrés sur cadrage/JDD et règles exactes de reprise après nouveau format d’affectation. L’absence de candidate est établie sur les propositions, pas une absence d’écriture dans la comptabilité externe.

**Aucune mise en œuvre à ce stade.** Les recommandations et les arbitrages métier doivent être validés avant toute modification applicative ou réparation de données.
