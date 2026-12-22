# Lot 3A — Étude d’impact de la sélection annuelle Atlas

Étude du 22 décembre 2026. Référence métier : [audit des lots 1–2](audit-selection-annuelle-atlas-2026.md). **Conception uniquement : aucun code applicatif, contrat, modèle, migration ou base existante modifié ; aucun import, nouveau JSONL, rapprochement, déploiement ou nouvelle lecture complète des extractions.** Les noms de champs, capacités et versions ci-dessous sont des propositions pour le lot 3B, pas des éléments déjà implémentés.

## 1. Synthèse et recommandation

**Recommander l’option B dans une variante légère utilisant les JSON déjà présents :**

1. Conserver `fiscal_year` comme **exercice opérationnel de rattachement**, dans les modèles, clés métier et contrôles.
2. Conserver l’« Année » originale dans les sources du JSONL et du JDD retraité ; persister séparément sa valeur normalisée et le critère de rattachement dans `CampaignInventory.data`, puis dans les photographies/provenances concernées.
3. Versionner explicitement cette sémantique dans le contrat. Garder l’enveloppe JSONL v3, ajouter une capacité annuelle obligatoire et un complément JDD v2 ; le lecteur mis à niveau conserve sa branche historique v3/JDD v1. Aucun changement de formule des clés ni réécriture des anciennes campagnes.
4. Réutiliser les contrôles de reprise : même identité ne signifie pas validation automatiquement réutilisable. Un changement d’exercice ne transfère **ni validation, ni correction, ni allocation** automatiquement.

**Aucune migration Django/PostgreSQL n’est nécessaire pour cette solution.** C’est une évolution de normalisation, de contrat et de lecture des JSON, pas l’ajout de colonnes à tous les modèles. Le champ SQL existant reste celui qui doit être indexé et filtré par les modules financiers.

Sur la photographie déjà auditée, les **405 338 lignes actuelles gardent leur exercice et leur clé** ; les **1 821 nouvelles lignes** reçoivent une identité opérationnelle 2026. Leur éventuelle identité/validation dans une ancienne campagne d’un autre exercice n’est pas assimilée à la nouvelle. La stabilité des clés des lignes conservées ne garantit pas la stabilité de tous les contrôles : les 15 076 603,88 € ajoutés peuvent modifier les capacités et les réexamens dans les 321 projets concernés.

Le lot 3A ne permet pas de chiffrer les validations de production effectivement impactées : aucune base de production n’a été interrogée. Il ne faut annoncer ni leur perte ni une reprise automatique intégrale.

## 2. Les trois notions à distinguer

| Notion | Sens recommandé | Persistance proposée | Valeur pour le cas `1524602` |
| --- | --- | --- | --- |
| Année source | Valeur originale du JDD, même différente de l’exercice | `atlas["Année"]` dans le flux ; restitution typée dans `jdd_source` v2 | 2025 |
| Année source normalisée | Entier exploitable ou `null`, sans masquer la valeur brute | `data.annual_attachment.source_year` ; absence historique lue comme l’ancien `fiscal_year` | 2025 |
| Exercice de rattachement | Premier critère temporel exploitable de la cascade | `data.fiscal_year` et colonnes `fiscal_year` existantes | 2026 |
| Critère | `date_comptable`, `piece_sage`, `bap_sage` ou `annee_jdd` | `data.annual_attachment.criterion` et photographies nouvelles | `date_comptable` |
| Politique | Règles d’interprétation et siècle explicites, versionnés | En-tête / `Campaign.metadata`, puis contexte des nouveaux événements | Version annuelle v1, siècle 2000 |

Le calcul porte sur les **données brutes de l’extraction**, jamais sur des corrections utilisateur ou un état effectif de revue. Il intervient à la préparation d’une nouvelle campagne ; ni un GET, ni une correction de montant, ni une validation ne doit déplacer spontanément une ligne vers un autre exercice. Une année valable hors campagne exclut la ligne sans essayer les critères suivants.

Une année source absente ou invalide peut rester absente/invalide si un autre critère suffit. Cela ne doit jamais devenir `0`, 2026 par défaut ou une fausse date. Le complément descriptif doit conserver la valeur brute ; l’exercice opérationnel, lui, reste un entier valide soumis aux contrôles de campagne.

## 3. Cartographie des usages

Les chemins applicatifs abrégés `app/...` désignent `app-suivi-reconciliation/...`. **S** = année source ; **R** = exercice de rattachement. « Vérifier » ne signifie pas modifier systématiquement le fichier : privilégier l’adaptateur commun lorsque ses entrées corrigées suffisent.

| Fichier / fonction ou objet | Usage actuel | Cible | Adaptation / risque |
| --- | --- | --- | --- |
| `reconciliation/main.py`, `build_parser`, `_run` | `--year` passé aux deux loaders | R pour la campagne | Déclarer la politique annuelle et son activation ; SAGE conserve son filtre sur la date réelle. |
| `reconciliation/loaders/atlas.py`, `load_atlas` | Filtre Année avant concaténation et dédoublonnage par Id | S conservée, R calculé | Calculer la cascade avant le filtre ; conserver l’ordre et le dédoublonnage existants. Ne pas remplacer Année en place. |
| `reconciliation/loaders/common.py`, `type_columns` | Année typée en entier, dates invalides coercées | S brute et normalisée distinctes | Vérifier le traitement d’une Année absente/invalide récupérable par la cascade ; ne pas perdre sa valeur source. |
| `reconciliation/transformations/common.py`, `build_canonical` ; `atlas.py`, `transform_atlas` | Conserve les colonnes d’origine, ajoute le canonique | S + colonnes techniques R/critère | Transporter les métadonnées sans collision ni deuxième lecture. Ne pas détourner une colonne utilisateur. |
| `reconciliation/transformations/matching.py`, `prepare_matching` ; `matching/engine.py` | Matching Envoyé SAGE ; groupes projet/tiers/BAP/libellé | R dans les adaptateurs temporels | Les règles/tolérances restent identiques. Vérifier la propagation aux recours ; ne pas envoyer les comptabilisés au matching Envoyé. |
| `reconciliation/multiples.py`, `INVENTORY`, `inventory_rows`, `build_controls` | Année devient `fiscal_year`, contribution comptabilisée aux contrôles | R pour le canonique, S conservée à part | Point central indispensable : sinon les ajouts resteraient dans des contrôles 2025. |
| `reconciliation/piece_coherence.py`, `build_piece_checks` ; `reconciliation_contract/piece_coherence.py`, `atlas_entry` | Lecture d’Année dans des lignes brutes | R pour le diagnostic | Introduire l’adaptateur explicite, sans changer l’Année transportée. |
| `reconciliation_contract/exact_assignment.py`, `exact_bijection` | Compare l’exercice SAGE à `row["Année"]` | R | Adapter cette lecture directe pour les nouveaux flux ; ne pas enlever l’égalité d’exercice de la preuve bijective. |
| `reconciliation_contract/fuzzy_safety.py` ; `matching/residual.py` | Identités/candidats contenant `fiscal_year` | R | Vérifier que les projections canoniques viennent de l’adaptateur annuel ; mêmes règles d’unicité et montants. |
| `reconciliation_contract/__init__.py`, `control_identity`, `entry_from_sage`, `snapshot` | Exercice dans les clés et cohérences pièce/date | R | Formules inchangées. Pour SAGE, R reste déduit de sa date comptable réelle, pas d’Atlas. |
| `reconciliation_contract/sage_inventory.py`, `inventory_record`, `validate_inventory_record` | Identité, contenu et année des écritures SAGE | Exercice réel SAGE | Aucun recalage des références SAGE sur l’Année source Atlas. Préserver toutes les vérifications. |
| `reconciliation_contract/odg.py`, `odg_plan.py` ; `reconciliation/odg_export.py` | Sources Atlas `(projet, exercice, Id)` et plans ODG | R | Vérifier les projections d’entrée ; pas de nouvelle règle de groupe ODG/ODS. |
| `reconciliation/exporters/review.py`, `export_review_bundle` | En-tête, inventaires, propositions, clés de groupes, complément JDD | S pour les sources ; R pour le périmètre et les clés | Émettre le même bloc temporel pour une ligne dans inventaire et propositions. Risque si l’un conserve 2025 et l’autre utilise 2026. |
| `reconciliation_contract/jdd_source.py`, `CANONICAL`, `complement`, `validate_complement`, `read_source` | Année canonique et identité descriptive confondues | S pour la cellule ; R pour l’identité d’observation | Branche JDD v2 explicite, v1 conservée. Le contrôle actuel refuse effectivement S=2025/R=2026. |
| `app/reconciliation/sage_import.py`, `validate_capabilities` | Liste de capacités exacte et v3 obligatoire | Politique/version négociées | Accepter les deux combinaisons prévues, refuser les autres avant staging. L’ancien lecteur refuse la nouvelle capacité. |
| `app/imports_app/resumable.py`, `verify_source`, `create_staging`, `_stage_batch`, `staged_postgres_import` | Valide et matérialise l’inventaire puis publie | R normalisé, S/critère conservés | Même normalisateur que l’import direct ; politique figée avec les checkpoints. Ne pas changer le sens d’un job en cours. |
| `app/reconciliation/campaigns.py`, `normalize_inventory`, `descriptive_inventory`, `inventory_key`, `insert_inventory`, `import_campaign` | Année→FY ; exercice campagne ; différences source | R pour l’import et les colonnes, S/critère en JSON | Garder le contrôle `fiscal_year == campaign.fiscal_year` et comparer les métadonnées selon leur sens. |
| `app/reconciliation/import_batches.py`, `ProposalBatch.load` ; `review_import.py`, `upsert_group` | Prépare transactions, clés et lignes de revue | R | Adapter les deux chemins par lots ; conserver la source originale dans les photographies. |
| `app/imports_app/services.py`, `build_business_key`, `_parse_new` | Clé et import Excel historique basés sur Année | R dans la projection JSONL ; ancienne convention Excel inchangée | Ne pas changer globalement `NEW_COLUMN_MAP` ni la formule de clé. Contextualiser le seul nouveau flux JSONL. |
| `app/reconciliation/models.py`, `Campaign`, `CampaignInventory`, `ReconciliationTransaction`, `CampaignReview` | Exercice, unicités, source/decision JSON | R dans les colonnes ; S dans les snapshots | Structures existantes suffisantes ; l’absence de champ source sur la transaction exige de conserver ses métadonnées de campagne, pas un attribut Python non persisté. |
| `app/reconciliation/accounting.py`, `refresh_project`, `prepare_campaign` ; `accounting_scope.py`, `accounting_oda.py` | Contrôle du périmètre et agrégations | R | Réception de données canoniques cohérentes ; les sommes changent légitimement avec les ajouts. Ne pas relâcher les égalités d’exercice. |
| `app/reconciliation/global_control.py`, `business.py`, `business_calculation.py`, `validation_evidence.py` | Clés projet/exercice/pièce, disponibilité, preuve Confirmé | R | Formules et règles financières inchangées ; tester les effets des nouveaux comptabilisés sur la capacité. |
| `app/reconciliation/incomplete_accounting.py`, `missing_mask`, `comparison_amount` | Date comparée à `inventory.fiscal_year` | R | Pas de date/pièce fabriquée ; FY=source provoquerait un faux incomplet pour le cas 1. |
| `app/reconciliation/campaigns.py`, `source_record`, `save_decision_snapshot` ; `review.py`, `source_snapshot`, `signature` | Sources de revue et fraîcheur | R métier, S/critère en provenance | Ne pas recalculer les preuves anciennes. Ne pas modifier sans nécessité le format des signatures des lignes classiques. |
| `app/reconciliation/carry_compatibility.py`, `compatibility` | Compare identité, champs sources et politiques | R protégé ; S comparée explicitement | Une modification réelle de S ne doit pas devenir invisible parce que R reste identique ; pas de réexamen massif dû au seul nouvel emballage JSON. |
| `app/reconciliation/intercampaign.py`, `_sources`, `carry_decisions`, `_restore_line` ; `business_carry.py`, `carry_business_actions`, `_carry_legacy_actions`, `duplicate_witnesses` | Reprise par clé, repli Id contrôlé, comparaison des données | R pour la décision ; S pour compatibilité source | Attention aux comparaisons de dictionnaires entiers. Conserver les auteurs/dates/origines uniquement quand les conditions métier de reprise restent satisfaites. |
| `app/reconciliation/reexamination_resolution.py`, `resolve_reexamination` | Réemploi explicite d’une correction/sélection précédente | R courant | Ne pas faire du changement d’exercice une autorisation implicite de `KEEP`/`PREVIOUS`. Revalidation sur les preuves du nouvel exercice. |
| `app/reconciliation/history.py`, `attach_contexts` ; `history_sources.py`, `pack`, `capture_campaign` ; `history_content.py` ; `historical_observations.py` | Preuves figées, projection de continuité et certification | R + provenance S/critère sur les nouveaux événements | Enrichir les captures nouvelles et tester la lecture historique ; ne re-signer ni réécrire les preuves/manifeste anciens. |
| `app/reconciliation/salary_models.py`, `salary_assessment.py`, `salary_actions.py` | Année des écritures et lignes générées, contributions par campagne | R financier | Année SAGE des lignes générées inchangée. Ne pas lui appliquer le repli Année JDD d’une ligne Atlas. |
| `app/reconciliation/corrected_jdd.py`, `Reconstruction._atlas_row`, `ReconstructedRow` | Année de l’objet et cellules de source | R pour l’objet/périmètre ; S dans `values` | Séparation indispensable : `ReconstructedRow.fiscal_year` peut être 2026 et sa cellule Année 2025. |
| `reconciliation_contract/corrected_jdd.py`, `typed_row` ; `app/reconciliation/corrected_jdd_excel.py`, `write_corrected_jdd` | Validation et écriture des 31 colonnes | S pour Année | Pas de nouvelle colonne systématique ; ne pas injecter R dans la cellule pour faire correspondre une synthèse. |
| `app/reconciliation/jdd_export.py`, `export_jobs.py`, exports projet/admin | Sélection par campagne/projet, reconstruction et fichier partagé | R pour le périmètre | Même chemin de reconstruction pour sync/async ; pas d’implémentation parallèle du repli d’année. |
| `app/reconciliation/campaign_views.py`, `business_views.py`, `history_views.py`, templates de détail | Le libellé Année désigne parfois FY | S et R explicites si différents | Afficher « exercice de rapprochement » et « année JDD » sans nouvelle requête par ligne. |
| `app/reconciliation/validation_migration.py` | Identités et validations reprises depuis une base de référence | Identités et preuves de l’époque | Ne pas rejouer cet outil pour activer la cascade. Une migration interexercice, si un jour souhaitée, serait une opération distincte avec consentement métier. |

## 4. Identités et contraintes : ce qui reste stable

### 4.1. Clés recensées

| Identité | Construction actuelle | Choix recommandé / conséquence |
| --- | --- | --- |
| Ligne Atlas opérationnelle | `build_business_key(projet, Id, exercice)` produit `PROJET::EXERCICE::ID` | Même fonction ; exercice R. Les valeurs de clé des 405 338 lignes conservées restent identiques dans l’audit. |
| Transaction courante | `business_key` globalement unique ; unicité `(project, fiscal_year, source_id)` si Id renseigné | Inchangé. Conserver une clé 2025 avec une transaction passée à FY 2026 créerait une incohérence avec les autres constructeurs. |
| Observation de campagne | Unicité `(campaign, business_key)` dans `CampaignInventory` | Inchangé. Une observation historique d’un autre exercice n’est pas écrasée. |
| Photographie de revue | Unicité `(campaign, line)` ; groupe partagé par sa clé | Inchangé ; les reprises ne sont pas un simple upsert d’une décision. |
| Groupe de propositions | Empreinte de `[projet, année de campagne, Id triés]` quand l’année est fournie | Année de campagne = R ; formule inchangée. Groupes ordonnés/séquentiels `ATLAS:n`/`SAGE:n` ne sont pas des identités métier intercampagnes garanties. |
| Contrôle standard | Empreinte de `{strategy: STANDARD_BY_DOCUMENT, parts: [projet, exercice, pièce]}` | R côté Atlas ; vraie année comptable côté SAGE. |
| Contrôle ODS / plan ODG | Projet/exercice et caractéristiques ODS, sources Atlas `(projet, FY, Id)` | R côté Atlas, conservation des règles de groupe, tiers, libellé et allocation. |
| Écriture SAGE `entry_ref` | Empreinte de `[projet, année(date), pièce, journal, ligne, ligne analytique]` | Aucune modification liée à l’année JDD. `record_id` protège aussi l’occurrence/contenu ; ne pas confondre les deux références. |
| Preuve descriptive JDD | Identité d’observation `[projet, fiscal_year, Id]` + valeurs typées | R pour l’identité ; S pour la cellule Année, selon la nouvelle version du complément. |
| Historique et action | PK/UUID et empreintes des contenus figés, provenance de campagne | Jamais recalculés pour convertir les anciennes données. Nouveaux événements append-only. |

Le dédoublonnage du loader reste **premier Id après filtre**, dans l’ordre des feuilles. Il n’est remplacé ni par `(projet, S, Id)`, ni par `(projet, R, Id)`, ni par un rapprochement approximatif. Les contraintes SQL et la détection des collisions à l’import restent actives ; aucune collision ne doit être fusionnée silencieusement.

### 4.2. Préservation et limite de cette préservation

Pour `18DDU0C052 / 1524602`, la nouvelle clé serait `18DDU0C052::2026::1524602`, pas `18DDU0C052::2025::1524602`. Si cette dernière existe dans une autre campagne, il s’agit d’une origine historique à consulter, pas d’une clé à renommer ni d’une validation à copier automatiquement. Aucun inventaire des validations réellement présentes sur ce cas n’a été consulté ici.

Un couple `(projet, Id)` peut aider à **retrouver un candidat historique** ; il n’est pas une nouvelle clé d’unicité ou de dédoublonnage. Une ambiguïté, un changement de projet ou d’exercice interdit une assimilation automatique. La politique de recherche d’une campagne précédente utilise actuellement le même `scope` et le même `fiscal_year` : elle ne retrouve pas systématiquement une décision située dans une autre année. Il faut le dire explicitement, plutôt que promettre un réexamen interexercice déjà disponible.

## 5. Contrat JSONL proposé et rétrocompatibilité

### 5.1. Versionnement borné

Recommandation pour 3B :

- Garder `schema_version: 3` pour éviter de multiplier les branches des contrôles, ODG et politiques de reprise.
- Ajouter une capacité obligatoire proposée `atlas_annual_attachment_v1`, après les deux capacités actuellement obligatoires, et une politique annuelle explicite dans l’en-tête : version, siècle et règles des lots 1–2.
- Exiger un objet technique annuel sur **chaque ligne Atlas** des nouveaux inventaires et propositions. Son emplacement doit être le même dans les deux usages : objet réservé `annual_attachment` à l’intérieur de la ligne `atlas`, sans remplacer les champs français sources.
- Introduire `jdd-source-b-v2` pour la séparation explicite entre identité opérationnelle et Année source ; conserver le lecteur/validateur v1 strict pour les anciennes campagnes.

Exemple conceptuel d’une ligne du nouveau protocole — **pas un JSONL généré** :

```json
{
  "Id": "1524602",
  "Code projet": "18DDU0C052",
  "Année": 2025,
  "Date comptable": "2026-04-27",
  "N° pièce SAGE": "FAF0126041292",
  "N° BAP (SAGE)": "BAPPJT251206726",
  "annual_attachment": {
    "fiscal_year": 2026,
    "criterion": "date_comptable"
  }
}
```

La valeur source normalisée est calculée depuis `Année`, pas envoyée comme une seconde autorité contradictoire. Dans la représentation canonique persistée :

```json
{
  "fiscal_year": 2026,
  "annual_attachment": {
    "source_year": 2025,
    "criterion": "date_comptable"
  }
}
```

Les autres champs canoniques restent présents. La politique/version est figée dans `Campaign.metadata`. La valeur originale et son type restent restituables dans le complément descriptif, y compris si l’année normalisée est `null`. Les objets annuels des propositions et de l’inventaire doivent correspondre pour un même Id.

### 5.2. Contrôles conservés et renforcés sur la bonne notion

Le nouveau lecteur devra vérifier la combinaison exacte enveloppe/capacités/politique/JDD, le domaine des années et critères, puis recalculer le choix de la cascade depuis les champs sources du flux. Il ne fait pas confiance à une année ou un critère simplement déclarés par le producteur. Le calcul peut être partagé avec le moteur via un module pur `reconciliation_contract/annual_attachment.py`, avec les mêmes motifs et priorités que l’audit.

Conserver notamment :

1. `R inventaire == R proposition == exercice campagne` pour les lignes effectivement sélectionnées.
2. Cohérence date/exercice et références des **écritures SAGE réelles** inchangée.
3. Le premier critère valide hors campagne n’autorise pas un repli vers une année favorable.
4. `source_year` égal au résultat de normalisation de la vraie Année source ; absence/invalidité conservée, pas de valeur substituée.
5. Identité du complément JDD cohérente avec l’observation canonique ; sa cellule Année est cohérente avec **S**, pas R, dans la branche v2.
6. Bloc temporel interdit s’il n’est pas annoncé ; bloc obligatoire quand la capacité l’annonce. Version inconnue, politique incohérente, mauvaise identité, doublon ou critère falsifié = refus avant publication.

Le `validate_complement` v1 ne doit pas être « détendu » pour tous les fichiers : il a été vérifié qu’il rejette actuellement le mélange S=2025/R=2026 comme « Identité source contradictoire ». Une nouvelle branche versionnée évite d’affaiblir ce contrôle historique.

### 5.3. Ce que signifie rétrocompatible

| Producteur / lecteur | Comportement prévu |
| --- | --- |
| Ancien v3 actuellement accepté / nouveau lecteur | Même interprétation historique : S=R, critère historique `legacy_jdd`, sans recalcul rétroactif de la cascade. |
| Nouveau v3 + capacité annuelle + JDD v2 / nouveau lecteur | Lecture explicite S/R et validation de la cascade. |
| Nouveau protocole / ancien lecteur | Refus explicite avant écriture ; pas d’acceptation silencieuse avec perte des métadonnées. |
| Version inconnue ou combinaison partielle / nouveau lecteur | Refus explicite. |

L’importeur public actuel impose déjà v3 et les capacités ODG/inventaire ; la présence de branches v1/v2 dans quelques helpers ne signifie pas qu’un ancien v1/v2 est actuellement importable. L’objectif est de **ne pas régresser les fichiers actuellement acceptés**, pas de rouvrir des contrats déjà refusés.

## 6. Django et PostgreSQL : persister sans migration

Utiliser `CampaignInventory.data.annual_attachment` pour S normalisée et critère, la colonne existante `fiscal_year` pour R, et `jdd_source` pour la source typée. Répercuter la provenance dans `CampaignReview.source` et les nouveaux contextes historiques nécessaires. La transaction courante n’a pas de colonne année source : ne pas se contenter d’un attribut Python temporaire qui disparaîtrait après redémarrage.

Pour lire une campagne historique sans capacité annuelle : `source_year = fiscal_year`, critère de présentation `legacy_jdd`. Ce sont des **valeurs de lecture**, pas un backfill des JSON historiques. Une campagne déclarant la nouvelle capacité et dépourvue de ses champs est incohérente : pas de fallback silencieux dans ce cas.

Les filtres/index SQL restent sur R, déjà disponible dans les modèles. S ne sert pas au cadrage ni à une nouvelle contrainte globale : aucun index JSON, nouveau champ Django ou changement d’unicité n’est justifié pour les 1 821 lignes. Le stockage de JSON supplémentaires est compatible PostgreSQL et ne dépend pas d’un PVC. Les métadonnées sources sont préchargées avec l’inventaire/les snapshots par lots, pas recherchées individuellement pour chaque signature ou cellule UI.

**Indispensable :** adapter l’import direct, le staging et la publication avec le même normalisateur ; l’en-tête complet est déjà conservé en `Campaign.metadata`. Préserver les checkpoints et le contrôle de propriété de worker. Un job interrompu commencé avec une autre version de code/politique ne doit pas être repris au milieu avec une nouvelle interprétation ; le terminer sous sa version compatible, ou le recréer après arrêt contrôlé selon la procédure existante.

**Facultatif :** des colonnes/index supplémentaires sur S ou le critère, uniquement si un besoin de requête récurrent et un coût mesuré les justifient ultérieurement. Aucune migration de données des campagnes existantes n’est proposée.

## 7. Validations, corrections et historiques

### 7.1. Même exercice, sources inchangées

Les comparaisons doivent utiliser une projection sémantique commune : R, données métier existantes et S normalisée avec son fallback historique. La seule arrivée d’un emballage `annual_attachment` ou le passage du libellé de provenance `legacy_jdd` à `date_comptable` lorsque S=R ne doit pas provoquer des milliers de réexamens.

Points à traiter en 3B :

- `insert_inventory` compare actuellement chaque clé de `data` ; l’objet JSON ajouté marquerait sinon une ligne classique `CHANGED`.
- `_carry_legacy_actions` compare presque tous les dictionnaires sources ; une métadonnée nouvelle ferait croire à un changement métier.
- `duplicate_witnesses` compare aussi ces contenus. Garder S dans la projection source et ne retirer que l’emballage technique/critère non financier : deux sources ayant des années sources différentes ne doivent pas devenir de nouveaux témoins identiques par accident.
- Le chemin rapide `old.fingerprint == fingerprint` de `import_campaign` doit aussi tenir compte d’une modification réelle de S : l’ignorer créerait un raccourci de reprise alors que la donnée source a changé.
- Ne pas ajouter uniformément toute la provenance à `review.source_snapshot` au prix d’une invalidation de toutes les signatures existantes. Garder l’algorithme historique quand sa projection métier est identique ; contrôler S dans la compatibilité d’import/reprise et enregistrer sa provenance dans les nouveaux snapshots. Toute évolution nécessaire du contexte signé doit être explicitement versionnée, jamais re-signer l’existant.

Les règles existantes d’acteur actif, portefeuille, pièces uniques, montants, corrections, droits et disponibilité restent appliquées. `_restore_line` conserve déjà auteur, date et origine d’une reprise admissible ; il ne faut pas remplacer ce comportement par une mise à jour brute d’état.

### 7.2. Même clé mais contexte différent

Une nouvelle année source, une date devenue disponible, une composition de groupe différente, un changement d’exercice de référence ou de capacité doit suivre les comparaisons/revues existantes. La conservation d’une clé ne dispense pas de recalculer les contrôles de la **nouvelle** campagne.

Les nouveaux comptabilisés peuvent consommer des pièces déjà recherchées par des Envoyé SAGE. Certains reports pourront donc légitimement nécessiter réexamen. Ne pas conserver une validation comme « courante » seulement pour éviter un message utilisateur. Les photographies, décisions et commentaires antérieurs restent consultables, même si la nouvelle observation doit être revalidée.

### 7.3. Exercice changé

Exemple : source Année 2024, BAP 2025, puis date comptable 2026. R passe de 2025 à 2026 ; la clé opérationnelle change. Garder l’ancien objet et ses preuves dans leur campagne ; la nouvelle observation est une décision potentiellement nouvelle dans le nouvel exercice. **Aucune réapplication automatique**, même si l’Id et le montant n’ont pas changé.

Le couple projet/Id peut fournir un lien de consultation d’origine, soumis aux habilitations. Un indicateur d’origine interexercice peut être ajouté par recherche groupée ou à la demande ; il est distinct du report automatique actuel qui recherche principalement une campagne du même exercice. Ne pas ouvrir un simple `CARRY_PENDING` générique si ses actions `KEEP`/`PREVIOUS` permettraient de réutiliser une sélection de l’ancien exercice sans garde adaptée. La résolution doit employer les preuves du nouvel exercice et, si une nouvelle validation est nécessaire, l’acteur/date de la nouvelle action, avec référence à l’origine, pas une date rétroactive inventée.

L’interdiction de transfert interexercice est indispensable. L’enrichissement ergonomique du lien d’origine est facultatif ; **aucun élargissement automatique de la recherche/validation à tous les exercices** n’est recommandé.

## 8. Impacts par module

| Module | Classement | Impact / risque maîtrisé attendu |
| --- | --- | --- |
| Envoyé SAGE | Adaptation technique des projections | R choisi par BAP/JDD, mêmes règles de rapprochement. L’audit n’ajoute aucune ligne Envoyé SAGE sur cette extraction, sans garantie pour les futures. |
| Sans rapprochement | Transparence métier après normalisation | Les critères d’absence de correspondance restent identiques ; périmètre annuel correct et provenance affichable. |
| Comptabilisés incomplets | Adaptation de périmètre, pas de complétion | `missing_mask` reçoit R ; les 74 cas de l’audit restent incomplets. BAP n’ajoute ni date ni pièce ni montant SAGE. |
| Contrôle des montants comptabilisés | Impact financier réel | +1 821 sources comptabilisées dans les contrôles 2026 ; ne pas les laisser dans une clé 2025. Pas de nouvelle tolérance. |
| Cadrage comptable | Impact financier réel | Recalcul cohérent des groupes/projets et capacités ; ne pas promettre un écart final de 15,08 M€ sans examiner les regroupements/réservations. |
| Focus salaire / ODS | Vérification technique prioritaire | R des sources Atlas ; année SAGE et `entry_ref` inchangés ; aucune assimilation automatique des lignes générées d’exercices différents. |
| Révisions, annulations, corrections | Règles conservées | Les versions et événements historiques restent la référence. Une correction utilisateur ne recalcule pas l’exercice de la ligne. |
| Réexamens / reprise | Adaptation indispensable des comparaisons | Pas de faux changements dus aux seuls nouveaux JSON ; pas de transfert interexercice ni d’allocation incompatible. |
| Export JDD retraité | Adaptation indispensable du lecteur source | Inclure les nouveaux inventaires du périmètre ; Année originale conservée ; montants et synthèse rapprochés par R. |
| Exports projet / administrateur / async | Adaptateur commun | Même inventaire et même reconstruction ; autorisations, quotas, stockage privé et rétention inchangés. |
| Détails et historiques UI | Adaptation ciblée | Si S≠R, afficher les deux notions ; ne pas continuer à appeler simplement « Année » la valeur R comme si elle venait du JDD. |

## 9. JDD retraité et compatibilité Excel

Le classeur actuel comporte les **31 colonnes** du contrat, dans un seul onglet de données ; `typed_row` valide déjà Année comme un entier ou une cellule vide. Aucune colonne « critère » ou « exercice de rattachement » n’est indispensable par ligne : l’export concerne une campagne dont R est connu.

Pour la ligne `1524602`, résultat attendu : sélection export 2026, `ReconstructedRow.fiscal_year=2026`, mais **cellule Année = 2025**. Les commentaires, montants et décisions continuent à être reconstitués selon les règles actuelles. `read_source` v2 doit fournir la bonne valeur à l’écrivain sans que ce dernier remplace Année par FY.

Informer dans la page de téléchargement/le libellé de périmètre que l’exercice de rapprochement peut différer de l’année JDD conservée. Un intitulé de fichier ou une propriété du classeur précisant l’exercice est possible sans toucher au modèle de colonnes ; un nouvel onglet ou des colonnes techniques restent facultatifs.

Le JDD retraité reste une restitution, pas le transport du nouveau protocole de campagne. Un éventuel import Excel historique ne doit pas apprendre implicitement une nouvelle sémantique de la colonne Année ; le rattachement explicite est porté par le JSONL versionné. Un aller-retour Excel qui devrait aussi conserver R nécessiterait un besoin et un contrat distincts, pas une interprétation cachée de la cellule source.

**Conséquence externe à valider :** un TCD, une formule ou une macro qui filtre la colonne Année sur 2026 exclurait les lignes source 2025 pourtant légitimement exportées. Ne pas falsifier la cellule pour masquer cet écart ; faire valider les usages Excel en aval et la définition de leurs synthèses.

Cas générique hors des 1 821 lignes connues : si Année contient un texte/fraction invalide mais qu’un autre critère donne R, conserver ce brut dans le complément v2. Le `typed_row` actuel n’autorise pas la restitution de ce texte comme Année valide : proposer un blocage d’export explicite conforme à ses garanties actuelles, pas une substitution par R ou un blanc. Un mode de restitution des valeurs invalides nécessiterait un arbitrage séparé. Une vraie cellule source vide reste vide, ce que l’écrivain sait déjà traiter.

## 10. Comparaison des options

| Critère | A — R seulement en préparation / exceptions | B — Séparation persistante dans les JSON existants **recommandée** | C — Clé source conservée + exercice financier séparé partout |
| --- | --- | --- | --- |
| Principe | Filtre nouveau, FY reste surtout S ; R ajouté aux contrôles nécessaires | FY=R, S/critère persistés et contrat versionné | Clé et/ou FY restent S ; seconde dimension de rattachement pour les modules |
| Complexité | Faible en apparence, forte dès qu’on respecte les contrôles | Moyenne, concentrée aux frontières/projections | Forte, doubles notions dans beaucoup de requêtes/services |
| Composants concernés | Loader puis exceptions dispersées import/contrôle/export | Politique commune, adaptateurs moteur/contrat, deux imports, reprise, source export/UI | Les mêmes, plus les constructeurs de clés et la plupart des filtres financiers |
| JSONL existants | Risque de sémantique implicite si version non déclarée | Branche legacy strictement conservée ; nouveau flux annoncé | Adaptation importante et versionnement inévitable |
| Clés métier | Stables sur S mais incohérentes avec contrôles 2026 si aucun autre changement | Formules inchangées ; clés conservées tant que R ne change pas | Stables sur S, mais constructions usuelles à contourner ; conflits possibles avec la transaction globale |
| Validations | Risque de faux exercice ou de reprise indue | Préservation historique et reprises conditionnelles explicites | Risque élevé d’accrocher une décision ancienne à un nouveau contexte financier |
| Migration Django | Non en version incomplète ; extension probable | **Non nécessaire** | Probable si deuxième exercice doit être indexé dans chaque modèle |
| Export | Risque de mauvaise année ou d’échec du complément | Lecture S distincte de l’objet financier R ; 31 colonnes conservées | Double adaptation de source/périmètre dans tous les lecteurs |
| Régression | Élevée : exceptions faciles à oublier | Maîtrisable par tests de frontières et reprise | Élevée : deux identités opérationnelles concurrentes |
| Performance | Risque de recalculs dispersés / JSON au cas par cas | Colonnes/index financiers inchangés ; métadonnées par lots | Requêtes à réécrire, éventuels nouveaux index |
| Maintenabilité | Faible, sens de FY dépend du module | Bonne si contrat/cascade/lecture legacy sont centralisés | Faible à moyenne ; réconciliation permanente entre deux dimensions |
| Rollback | Trompeusement simple si l’ancien lecteur interprète mal le nouveau flux | Retour au lecteur compatible, génération désactivable | Plus difficile si schéma/identités ont évolué |

L’option B remplit la séparation explicite sans imposer des colonnes SQL supplémentaires. L’option A ne résout pas réellement l’usage de FY dans le cadrage : le cas complet 2026 serait même diagnostiqué incomplet si FY restait 2025. L’option C optimise la conservation d’une ancienne chaîne de caractères de clé au prix d’une ambiguïté financière et d’un risque de reprise plus grands.

## 11. Vérifications ciblées effectuées

Vérifications dans un script de travail isolé, sans configuration ni connexion de base Django, en réutilisant le calcul de l’audit et des fonctions pures actuelles. L’extraction AST de deux helpers a servi à les appeler sans importer les modèles ; les fichiers applicatifs n’ont pas été modifiés. Le cas 1 reprend les valeurs déjà établies par l’audit, les autres sont synthétiques.

| Cas | Observation vérifiée maintenant | Comportement recommandé pour 3B |
| --- | --- | --- |
| 1 — `18DDU0C052 / 1524602` | S=2025 ; date 27/04/2026 ; pièce `FAF0126041292` ; BAP `BAPPJT251206726` ; montant 188 438,29 €. Le calcul existant de l’audit choisit 2026 par date. `control_identity` utilise bien 2026 quand on lui fournit la projection attendue. | Canonique FY 2026, clé `18DDU0C052::2026::1524602`, JDD Année 2025. Le validateur JDD v1 actuel refuse le mélange : nouvelle branche nécessaire. |
| 2 — classique | S=R=2026 ; égalité exacte des clés produites par le helper actuel, avant/après projection attendue. | Identité et règles inchangées ; pas de faux CHANGED dû au seul bloc de provenance. |
| 3 — incomplet | S=2025, BAP 2026, date/pièce/montant SAGE absents : R=2026 ; les champs absents restent absents ; masque existant égal à 7. | Retenir dans le périmètre, conserver le parcours incomplet et sa référence de revue. |
| 4 — non comptabilisé | Année JDD 2025, BAP 2026 : R=2026 par BAP. | Adaptateur de proposition/transaction sur R, sans changer la source. Cas synthétique, pas une occurrence prétendue trouvée dans l’extraction. |
| 5 — validation historique | Clé synthétique `P::2026::VALIDATED` stable ; objet auteur/date/commentaire inchangé par les projections pures. Lecture de `_restore_line` : champs d’origine et date déjà pris en charge pour les reprises admissibles. | Maintien sous les conditions actuelles de source/preuve/capacité ; aucun service de reprise ni validation de production exécuté ici. |
| 6 — nouvelle date, nouvel exercice | S=2024 inchangée ; BAP 2025 donne d’abord R=2025 ; date devenue 27/04/2026 donne ensuite R=2026. Les clés `P::2025::MOVING` et `P::2026::MOVING` diffèrent. | Ancienne preuve conservée, aucune copie automatique de décision/allocation ; consulter l’origine puis valider sur le nouvel exercice si nécessaire. |

Constats techniques supplémentaires réellement vérifiés :

- Le validateur de capacités actuel accepte sa combinaison v3 historique et refuse l’ajout d’une capacité annuelle inconnue.
- Le complément JDD v1 produit « Identité source contradictoire » pour la séparation 2025/2026 envisagée.
- `typed_row` conserve bien une cellule source Année valide égale à 2025.
- `missing_mask` sur une ligne pourtant complète datée 2026 vaut **4** si on lui donne FY 2025, contre **0** avec FY 2026 : laisser FY sur S n’est pas transparent.
- Les dictionnaires sources du contrôle restent inchangés ; aucun écrivain, moteur de rapprochement ou importateur de campagne appelé.

Dernier passage : environ **1,6 seconde de processus**, dont **0,0322 seconde** pour les assertions après imports. Aucun test applicatif complet, benchmark, Docker, nouvelle campagne ou lecture du JDD de 1,6 million de lignes. La persistance et la compatibilité du **futur** contrat ne sont pas déclarées testées : elles ne sont pas implémentées à ce stade. Traces locales : `.work_app/lot3a_checks.py` et `lot3a_checks_results.json`.

## 12. Performance et environnements

Les lots 1–2 ont mesuré une lecture de 1 639 422 lignes en 368,859 s, environ 41 s de dérivation vectorisée, et un pic observé de lecteur proche de 396 Mio. Cette étude ne répète pas ces mesures et ne les présente pas comme un benchmark de l’import Django.

Le futur chemin devra :

- Calculer la cascade dans le passage de préparation déjà nécessaire, par lots/vectorisation ; partager les constantes/règles avec un validateur pur, sans recopier la logique dans chaque module.
- Capturer la source avant toute coercition ; ne pas relire le XLSX pour reconstruire une année perdue.
- Transporter quelques valeurs scalaires par ligne dans les JSON existants ; ne pas recopier le JDD complet une deuxième fois par ligne pour cet objectif.
- Normaliser les records pendant les lots d’import existants ; aucune requête SQL par ligne pour récupérer S, recalculer R ou comparer une ancienne validation.
- Conserver les prédicats/index financiers sur le champ `fiscal_year` existant ; pas de filtre métier permanent recalculé par extraction JSON.
- Précharger la provenance avec les inventaires/revues déjà lus. Tout lien d’origine interexercice reste à recherche groupée ou à la demande, jamais un scan d’historique pour chacune des 407 159 lignes.

La charge augmente légèrement par le nombre de lignes et de métadonnées ; aucune absence de dégradation mesurée n’est affirmée sans implémentation. Ces choix sont indépendants du stockage filesystem/Cellar : mêmes règles et contrats sur Onyxia et Clever Cloud, mêmes verrous/transactions, aucun service ou paquet supplémentaire.

## 13. Fichiers prévisionnels pour 3B

### Indispensables, par groupe de modification

1. **Politique partagée** : nouveau `reconciliation_contract/annual_attachment.py` ; adaptateur batch dans `reconciliation/loaders/atlas.py` et transport de ses colonnes techniques, avec `reconciliation/config.py` / `main.py` pour l’activation explicite.
2. **Projections et flux** : `reconciliation/multiples.py`, `exporters/review.py`, `piece_coherence.py` ; `reconciliation_contract/exact_assignment.py`, `piece_coherence.py` pour les lectures directes d’Année. Vérifier `transformations/matching.py`, `matching/residual.py`, `fuzzy_safety.py`, `odg.py`, `odg_plan.py`, `odg_export.py` ; ne les modifier que si la projection commune ne suffit pas.
3. **Contrat descriptif** : `reconciliation_contract/jdd_source.py` pour les branches v1/v2 ; conserver les 31 en-têtes et les validations Excel existantes de `corrected_jdd.py`.
4. **Entrée Django** : `app/reconciliation/sage_import.py`, `campaigns.py`, `review_import.py`, `import_batches.py`, `app/imports_app/resumable.py`. Adapter la frontière vers `_parse_new`, sans modifier globalement l’import Excel historique ni la formule de `build_business_key`.
5. **Compatibilité et provenance** : `app/reconciliation/carry_compatibility.py`, `business_carry.py`, `intercampaign.py`, captures dans `campaigns.py` / `history.py`. Vérifier `history_sources.py`, `history_content.py`, `historical_observations.py`, `reexamination_resolution.py` ; garder les formats et protections anciens lorsqu’un transport JSON enrichi suffit.
6. **Restitution** : `app/reconciliation/corrected_jdd.py`, vues de détail `campaign_views.py`, `business_views.py`, `history_views.py`, et composants `templates/components/inventory_source_identity.html`, `templates/reconciliation/inventory_detail_content.html`, `campaign_review.html` concernés par le libellé d’année.
7. **Tests ciblés** : compléter les fichiers de tests existants du loader, contrat, campagnes/staging, intercampagnes, incomplets et reconstruction JDD ; privilégier de petits jeux partagés.

Les modèles, migrations, fonctions de construction des clés et services financiers **ne sont pas à réécrire par défaut** : ils doivent recevoir R correctement et être vérifiés. La liste est un périmètre prévisionnel, pas l’annonce que chaque fichier devra changer.

### Facultatifs et hors modification minimale

Colonnes/index SQL supplémentaires sur l’année source, filtres UI par critère, enrichissement de la recherche d’origine interexercice, nouvelle feuille Excel/colonnes techniques, migration des campagnes existantes, généralisation de tout le pipeline XLSX au lecteur d’audit. Aucun de ces points n’est nécessaire pour intégrer les 1 821 lignes identifiées ; ne pas les embarquer implicitement.

## 14. Plan 3B et non-régression nécessaire

**3B ne commence qu’après validation explicite de cette architecture.** Ordre proposé :

1. Figer les invariants S/R, la version de politique et le protocole ; constituer les petits fixtures legacy/nouveaux à partir des six cas.
2. Livrer le parseur/choix annuel partagé, les normalisations et le lecteur rétrocompatible, sans activer la génération de nouvelles sélections.
3. Adapter simultanément les deux chemins d’import, les comparaisons source/reprise et la lecture JDD. Vérifier les projections SAGE/ODS sans modifier leurs règles.
4. Exécuter les vérifications minimales ci-dessous ; la décision de migration SQL reste « aucune » sauf découverte documentée d’un besoin non couvert par les JSON existants.
5. Déployer d’abord le lecteur compatible et vérifier qu’aucun ancien worker ne consomme le nouveau format ; activer ensuite la génération de la nouvelle sélection, selon une recette et une publication autorisées séparément.

| Vérification 3B indispensable | Périmètre court |
| --- | --- |
| Cascade et validation | Priorités, année valide hors cible, formats du lot 2, année source absente/invalide, aucune fabrication de date ; équivalence batch/fonction pure. |
| Protocole | Ancien v3 inchangé ; nouveau cohérent ; capacité/version inconnue, bloc absent, critère erroné et mélange S/R rejetés. JDD v1 toujours strict. |
| Clés et doublons | Ligne classique : clés identiques ; cas 1 : R 2026 ; premier Id inchangé ; incohérence inventaire/proposition et collision toujours refusées. |
| Import direct / staging | Même résultat sur quelques lignes ; reprise sans changement de politique en cours de job ; échec sans publication partielle. Un passage PostgreSQL isolé suffit, pas de matrice volumétrique. |
| Validations existantes | Legacy→nouveau classique sans faux CHANGED ; auteur/date/commentaire/origine préservés si reprise admissible ; changement réel de S/R/preuve/capacité imposant le bon réexamen ; aucun report automatique entre exercices. |
| Montants / ODS / incomplets | Cas récupéré contribue aux contrôles 2026 ; capacité revérifiée ; un cas ODS et un incomplet restant incomplet ; aucune modification de tolérance. |
| Exports | Petit export réel : cellule Année 2025, objet/périmètre 2026, ordre/types des 31 colonnes conservés, source vide préservée, synthèse financière sur R ; vérifier le chemin partagé utilisé par l’asynchrone. |
| Historique / rollback | Preuve scellée ancienne inchangée et toujours protégée ; nouvelle provenance lisible ; lecteur compatible capable de lire les deux générations avec producteur désactivé. |

Pas de nouvelle campagne complète de production, pas de benchmark de 1,6 million de lignes ni de suite globale demandés pour cette validation technique. Un contrôle borné d’absence de N+1 peut compléter les tests par lots si une modification introduit de nouveaux accès ORM.

## 15. Déploiement, rollback et arbitrages

### Déploiement futur

Prévoir un point de reprise **R0 lecteur compatible** : code capable de lire les anciennes campagnes et le nouveau protocole, mais producteur/cascade non activé. Sauvegarder base et fichiers selon la procédure d’exploitation, arrêter/synchroniser les versions web et workers avant la mise à jour, gérer les jobs en cours sous leur version compatible. Ne pas laisser un ancien consommateur prendre un nouveau fichier en file d’attente.

Après validation du lecteur, activer explicitement le nouveau producteur et publier une campagne selon les autorisations habituelles. La politique est figée dans chaque campagne. Le drapeau global ne doit jamais recalculer l’exercice d’une campagne existante à la lecture.

### Rollback réaliste

Avant toute nouvelle importation, désactiver le producteur suffit à revenir à la génération antérieure. **Après import d’un nouveau flux**, la cible de rollback de code est R0, pas un ancien lecteur ignorant JDD v2 : ce dernier pourrait bloquer la reconstruction/export de la campagne courante.

Désactiver la génération ne retire pas rétroactivement les 1 821 lignes de la campagne publiée. Une nouvelle campagne de périmètre ancien changerait à nouveau le cadrage et les présences ; elle doit être décidée, pas présentée comme une simple option d’affichage. Ne pas supprimer/re-signer les nouvelles preuves, modifier directement les clés ou basculer seulement `is_current` en SQL : la projection courante des transactions/revues doit rester cohérente.

Un rollback de données exige la procédure de restauration/publication validée, après sauvegarde des éventuelles actions utilisateur postérieures. L’absence de migration de schéma n’élimine pas ce besoin. Les anciennes validations restent archivées ; rien ne doit être effacé pour « revenir à l’année précédente ».

### Décisions à faire valider avant 3B

- Option B légère : FY=R, source Année conservée et provenance en JSON, sans migration/backfill.
- Versions/capacité proposées : enveloppe v3, capacité annuelle v1, complément JDD v2, siècle explicite ; lecteur legacy maintenu.
- Conservation conditionnelle des validations dans le même exercice et **interdiction** du report automatique interexercice ; modification réelle de l’année source visible dans la compatibilité.
- Année Excel toujours source, information de campagne distincte et validation des traitements aval ; blocage explicite d’un export dont la cellule source Année est réellement invalide, sans substitution silencieuse.
- Acceptation d’un diagnostic d’origine interexercice d’abord consultatif/à la demande, sans élargir automatiquement les règles de reprise.

La pertinence de la cascade métier est déjà validée ; ces points portent sur sa traduction technique et ses garanties. **Le lot 3A s’arrête à ce rapport. Aucun élément du lot 3B n’a été implémenté.**
