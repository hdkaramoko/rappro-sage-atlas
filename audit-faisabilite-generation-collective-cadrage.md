# Audit de faisabilité — Génération collective depuis le cadrage comptable

Date : 29 décembre 2026. **Verdict : GO sous conditions pour le scénario B. Aucun accord de mise en production à ce stade.**

## 1. Synthèse exécutive

La fonctionnalité est techniquement réalisable en conservant le modèle actuel pour **une dépense générée par écriture SAGE intégralement disponible**. Le code sait déjà identifier chaque écriture analytique, en générer plusieurs dans une même pièce, réserver sa référence, historiser la décision et intégrer sa contribution au cadrage et au JDD corrigé.

L'évolution dépasse toutefois l'ajout d'un tableau : le parcours financier actuel est limité à un contrôle et à un numéro de pièce. Il réutilise des services nommés `salary_*`, dont certains comportements restent spécifiques aux ODS. Le nouveau parcours doit partager un service métier de génération, avec un périmètre explicite de plusieurs contrôles, et garder un écran autonome du focus salarial.

Sur `23DDU0C023`, les **28 groupes CDF en écart** de la sauvegarde contiennent **81 écritures** : 43 déjà rapprochées, 34 potentiellement générables et 4 à vérifier. Les 34 représentent **+14 277,15 € nets / 19 610,65 € absolus**, pour 34 lignes hypothétiques. L'écart CDF passerait de **−19 834,08 € à −5 556,93 €**. Il ne faut pas générer les quatre autres pour forcer le cadrage à zéro.

L'écriture de **17,22 €** de `CDF0126061050` existe bien et n'est pas couverte. La sauvegarde contient aussi une écriture non couverte de **25,83 €** dans cette pièce. Les autres écritures y sont rapprochées : la génération intégrale de la pièce serait incorrecte.

Le montant SAGE global retrouvé est **1 363 586,92 €**. Le montant Atlas et l'écart global sont **indéterminables dans l'état sauvegardé**, à cause d'une source Atlas Comptabilisée sans montant SAGE. L'audit ne remplace pas ce manque par zéro.

## 2. Verdict de faisabilité

| Question | Conclusion |
| --- | --- |
| Techniquement réalisable ? | Oui, avec mutualisation et contrôles au niveau de chaque écriture. |
| Sans migration ? | Oui pour la génération intégrale d'une écriture libre. Aucune nécessité de migration démontrée pour ce périmètre. |
| Sans modifier les données existantes ? | Déploiement possible sans réparation des sources, décisions ou générations existantes. L'usage futur créera des générations/événements et actualisera les projections ; il ne s'agit pas d'une fonctionnalité sans écritures en base. |
| Plusieurs écritures d'une même pièce traitables séparément ? | Oui ; constat dans le modèle, le service de génération et les tests existants. |
| Protections actuelles contre les doublons suffisantes ? | Solides contre une seconde génération de la même référence ; insuffisantes pour prouver l'absence économique de la dépense dans Atlas, ou pour brancher directement un nouveau parcours multi-contrôles. |
| Risque sur les rapprochements/validations ? | Maîtrisable si aucune décision existante n'est remplacée et si les réservations sont revérifiées sous le verrou campagne. Risque P0 en cas de contournement. |
| Risque au changement de campagne ? | Oui : référence absente/modifiée, nouveau candidat Atlas, montant changé et contribution suspendue ; mécanismes existants à conserver et tester. |
| Complexité globale ? | Moyenne à élevée : services, sélection multi-pièces, classification, reprise et recette intégrée. |
| Conditions avant production ? | Politique d'éligibilité validée, confirmation multi-contrôles fraîche et atomique, tests PostgreSQL de concurrence/import, non-régression des exports et de la reprise, recette sur copie représentative. |
| Décision recommandée ? | **GO sous conditions pour B ; NO GO pour une extension purement visuelle sans adaptation des services.** |

## 3. Sources, méthode et cartographie de l'architecture

### Référence de données et garanties

- **Source de référence unique :** `data/temp/rappro_sage_atlas_prod_28122026_investigation.dump`, 1 491 524 614 octets.
- SHA-256 recalculé : `1a6274173d9b2b1fe2b97110d01e64e4fa304bf3ed1ba49addaf05335b6a5fa9`.
- Copie restaurée préexistante : conteneur local `equinoxe-audit-export-28122026`, label `purpose=audit-export-jdd`, base `audit_export`, port local `55458`. Le répertoire contenant le dump est monté en lecture seule. La provenance de cette restauration est documentée dans [l'audit d'export du 28 décembre](audit-p0-export-jdd-corrige.md), section 2 ; son empreinte concorde avec le fichier recalculé ici. Aucune nouvelle restauration n'a été exécutée pour cet audit.
- Campagne courante de cette copie : **4, « Rapprochement 2026 — 2026-12-26 »**, publiée, inventaire intégral. Les campagnes 1 et 3 sont historiques ; la campagne 2 est une archive non publiée.
- Code local examiné : `d692b36680a0d26394a6add1e7dbbc65afac83d0`. L'identité exacte avec l'image déployée en production n'est pas démontrée.
- Connexion imposée à `127.0.0.1`, avec `default_transaction_read_only=on`, puis transaction `REPEATABLE READ, READ ONLY`. `transaction_read_only=on` vérifié par SQL. La configuration de connexion du `.env` métier n'est pas utilisée pour les requêtes.
- Aucun lancement de serveur web, worker, import, migration, génération, validation, suppression ou recalcul persistant. Les vues GET ne sont pas utilisées : certaines peuvent lancer des actualisations techniques.

Le [script d'audit](tools/audit_generation_cadrage.py) n'ajoute que des fichiers d'investigation hors code applicatif. Il appelle `refresh_assessments(..., persist=False)` après lecture du code de cette fonction ; aucune branche persistante n'est exécutée. Les lectures de fraîcheur des réservations et le générateur de lignes d'export sont également consultatifs. La simulation additionne les montants éligibles en mémoire ; elle n'appelle jamais `preview`, `confirm`, `sync_contributions` ou `refresh_project`.

### Preuves produites

| Fichier | Contenu |
| --- | --- |
| [provenance.json](output/audit-generation-cadrage/provenance.json) | Campagne, métadonnées, version PostgreSQL, commit, index réellement présents. |
| [summary.json](output/audit-generation-cadrage/summary.json) | Synthèses, source Atlas manquante, diagnostics d'export, collisions, cas complémentaires. |
| [23DDU0C023-CDF.json](output/audit-generation-cadrage/23DDU0C023-CDF.json) | Tous les groupes en écart, écritures, identités, allocations, réservations, candidats et raisons. |
| [ecritures.csv](output/audit-generation-cadrage/ecritures.csv) | Détail individuel exploitable, séparateur `;`, montants signés, identifiants et classement. |
| Autres fichiers `PROJET-TYPE.json` du même répertoire | Cas complémentaires décrits en section 7. |

### Composants existants

Les chemins courts ci-dessous sont relatifs à `app-suivi-reconciliation/`, sauf indication contraire. Les numéros sont ceux du code audité.

| Fonction | Références précises | Réutilisation / limite |
| --- | --- | --- |
| Identité d'écriture | `reconciliation_contract/__init__.py:112`, `entry_from_sage` ; `reconciliation_contract/sage_inventory.py:42`, `inventory_record` | Contrat partagé ; distinct du numéro de pièce et du contenu de la photographie. |
| Inventaire SAGE | `reconciliation/models.py:519`, `CampaignSageEntry` | Écriture analytique, montant signé, éligibilité et identité. |
| Contrôle collectif | `reconciliation/global_control.py:59`, `campaign_controls` ; `reconciliation_contract/sage_inventory.py`, `consolidate` | Preuves de rapprochement et allocations ; ne pas créer un second moteur. |
| Cadrage projet/groupes | `reconciliation/accounting.py:36`, `refresh_project` ; `accounting_scope.py:62`, `sage_scope` ; `accounting_models.py`, `AccountingProject` et `AccountingGroup` | Projections reconstruites ; toutes les écritures éligibles participent au SAGE retenu. `refresh_project` écrit : non exécuté. |
| Navigation du cadrage | `reconciliation/accounting_views.py:112`, `accounting_detail` ; `templates/reconciliation/accounting_detail.html` | Point d'insertion sous « Groupes et pièces ». Séparer pagination des groupes et pagination des écritures. |
| Résultat financier avec générations | `reconciliation/global_views.py:36`, `financial_result` | Ajoute les contributions à la présentation sans altérer la preuve source du contrôle. |
| Présélection des écritures | `reconciliation/financial_views.py:22`, `generation_candidates` ; `:37`, `generation_rows` | Exclut générations et réservations ; indisponibilité partielle exclue conservatoirement. |
| Diagnostic et candidats Atlas | `reconciliation/salary_assessment.py:25`, `refresh_assessments` | Déjà utilisable hors ODS avec `control_key`, mais repli approximatif par libellé spécifique aux ODS. |
| Génération depuis un contrôle | `reconciliation/financial_views.py:51`, `control_actions`, branches `generate_preview` / `generate_confirm` ; `templates/reconciliation/financial_panel.html` | Limite explicite à un contrôle et un document. Accepte `REVIEW` après confirmation explicite ; ce choix ne doit pas devenir une permission collective implicite. |
| Rapprochement financier | `reconciliation/financial_actions.py:26`, `prepare_matching` ; `:74`, `confirm_matching` | Parts signées et services de confirmation existants ; ne pas détourner ce parcours pour générer une pièce entière. |
| Génération, idempotence, droits | `reconciliation/salary_actions.py:23`, `authorize` ; `:30`, `lock_current` ; `:39`, `preview` ; `:63`, `confirm` | Service métier déjà commun aux parcours financiers/salariaux ; adapter le périmètre, pas dupliquer. |
| Ergonomie collective | `reconciliation/salary_views.py:66`, `workspace` ; `salary_ux.py:71`, `posted_selection` ; `:90`, `resolve_selection` ; `templates/reconciliation/salary_workspace.html` | Sélection figée, exclusions, filtres et aperçu réutilisables techniquement ; ne pas réutiliser le filtrage métier ODS du workspace. |
| Générations/historique | `reconciliation/salary_models.py`, `GeneratedSalaryLine`, `SalaryPreview`, `SalaryContribution`, `SalaryEvent` | Modèles déjà employés pour des pièces non salariales malgré leurs noms. |
| Modification/confirmation/suppression | `reconciliation/salary_actions.py:129`, `change_line` ; `:173`, `delete_line_record` ; `salary_deletion.py`, `preview_deletion` / `confirm_deletion` | Montants exacts, jetons de version, suppression logique et audit. Ne supprime aucune source Atlas. |
| Capacités et parts | `reconciliation/partial_allocation.py:12`, `entry_balances` ; `:101`, `assigned_amounts` ; `business.py:416`, `selection_summary` ; `:525`, `confirm_inventory_link` | Réservations signées et plafond exact sous verrou campagne ; la génération n'est pas aujourd'hui une génération du reliquat d'une allocation. |
| Reprise | `reconciliation/salary_assessment.py:141`, `sync_contributions` ; `business_carry.py:18`, `sage_identity` ; `:44`, `carry_business_actions` ; `campaigns.py:553` et préparation finale du cadrage | Les générations actives vivent au-delà de leur campagne d'origine ; leurs contributions sont rediagnostiquées. Les liens manuels ont une reprise distincte. |
| JDD corrigé | `reconciliation/corrected_jdd.py:102`, `Reconstruction` ; `:365`, `_generated_row` ; `:499`, `DecisionBatch` ; `corrected_jdd_excel.py` | Une ligne par contribution incluse ; vérification d'identité, signes conservés et comparaison au cadrage lorsqu'il est calculable. |

**Trois niveaux distincts :** les règles de génération/capacité sont des services métier à partager ; sélection, aperçu, jetons et pagination sont des mécanismes techniques à mutualiser ; les onglets et l'organisation du focus salarial sont une inspiration ergonomique. Le nouveau parcours ne doit dépendre ni de ses filtres ODS ni de ses routes pour son fonctionnement métier.

## 4. Granularité des écritures SAGE

### Identités et contraintes

`entry_ref` est le condensat de **projet + exercice + numéro de pièce + journal + ligne comptable + ligne analytique**. Le montant, le libellé et le tiers n'entrent pas dans cette référence. Deux lignes analytiques d'une même pièce sont donc distinguées. Un changement de montant peut conserver la référence ; une renumérotation peut la changer.

Le PK `CampaignSageEntry.id` est local à une campagne. `record_id` signe le contenu et l'empreinte source ; la contrainte `campaign_sage_record` porte sur `(campaign, record_id)`. L'unicité `(campaign, entry_ref)` n'est volontairement pas imposée : des contenus contradictoires peuvent être conservés et rendus non générables. La requête de regroupement sur la campagne 4 ne retrouve **aucune référence répétée**.

La contrainte partielle **`one_active_salary_ref`** porte sur `GeneratedSalaryLine.entry_ref WHERE active` ; elle permet plusieurs générations pour une même pièce, mais une seule génération active pour chaque écriture, tous parcours confondus. Son existence réelle dans PostgreSQL est conservée dans `provenance.json`.

`SalaryContribution` lie une génération et une campagne à une écriture précise ; unicité `salary_contribution_campaign` sur `(campaign, line)`. Les événements conservent preuves, auteur et changements. `ManualAllocation` réserve une part signée sur un PK d'écriture, avec une seule part active par `(link, entry)` (`one_active_link_entry`). La capacité cumulée n'est pas une simple contrainte SQL : elle dépend des services sous verrou campagne.

| Capacité demandée | État actuel |
| --- | --- |
| Identité individuelle stable | Oui si les coordonnées techniques restent stables ; pas une identité économique universelle. |
| Plusieurs écritures d'une pièce | Oui, ligne comptable et analytique. |
| Identifier un rapprochement / une allocation partielle | Oui par contributions, allocations et preuves collectives ; un groupe équilibré seul ne prouve pas une ventilation individuelle. |
| Identifier une génération existante | Oui par référence active et contribution de campagne. |
| Générer uniquement une écriture / plusieurs dans une pièce | Oui ; sélection des écritures puis création d'une ligne par référence. |
| Montants négatifs | Oui, `Decimal` signé jusqu'à neuf décimales ; pas de conversion en valeur absolue. |
| Conservation entre campagnes | Oui par référence et diagnostic ; absence/collision/changement déclenchent suspension ou revue selon le cas. |
| Générer le reliquat d'une écriture partiellement allouée | **Non dans le parcours actuel** : toute réservation partielle bloque la génération intégrale. |

**Aucune migration indispensable pour le scénario B limité aux écritures entièrement libres.** Autoriser plusieurs générations par écriture ou une génération partielle demanderait une étude structurelle distincte : montant réservé commun aux allocations/générations, capacité signée, reprise et unicités. Ne pas supprimer l'unicité active pour contourner cette limite.

## 5. Règles d'éligibilité et fiabilité

Le diagnostic natif consulte toutes les dépenses présentes du projet, pas uniquement les Comptabilisées : pièce/exercice, clé de contrôle et référence BAP. Les corrections de montant et de signe sont prises en compte ; les doublons explicitement exclus sont ignorés. Pour les ODS, un repli recherche un libellé proche dans le même périmètre tiers, avec montant proche ou date identique.

Les contrôles source équilibrés avec Atlas produisent `COVERED`. Une allocation, une réservation de contribution validée ou une affectation confirmée bloque la génération. Sinon, candidats Atlas, décision en attente ou groupe bilatéral conduisent à `REVIEW`. L'absence de tels indices conduit à `READY`, après validation des identités et des données indispensables.

| Situation | Politique recommandée |
| --- | --- |
| Pièce sans Atlas identifié, identité complète, écriture libre | « À générer », sous la politique de recherche validée. Absence de candidat ≠ preuve absolue d'absence. |
| Pièce partiellement rapprochée | Distinguer chaque référence ; conserver les couvertes, vérifier les libres s'il reste des indices Atlas. |
| Écriture partiellement allouée | Non générable intégralement ; afficher le reliquat à titre informatif, sans bouton de génération. |
| Dépense Atlas existante non rapprochée ou dans un autre groupe | « À vérifier » ; proposer le rapprochement existant. |
| Dépense « Envoyé SAGE » ou plusieurs candidats | « À vérifier », même si le montant SAGE Atlas est absent. |
| Atlas net à zéro / montants compensés | Examiner les lignes et statuts ; le net nul ne prouve aucune absence. |
| Génération active existante | « Lignes générées », avec état inclus/suspendu/remplacé ; pas une nouvelle génération. |
| Écriture négative / annulation | Préserver le signe ; vérifier la cohérence de la charge/annulation et soumettre la politique collective au métier. |
| Exclusion, identité ambiguë, exercice incorrect, montant absent | Non éligible, avec motif. |
| Montant nul | Pas de génération automatique utile ; décision à expliciter, car le diagnostic natif ne l'exclut pas explicitement. |
| Données insuffisantes ou ambiguïté significative | « À vérifier » si l'examen peut conclure, sinon indisponible ; jamais « À générer » par défaut. |

### Recherche hors groupe

Le repli ODS n'est pas un moteur générique de recherche inter-pièces : pour les pièces standard, une dépense dont la pièce, la clé et le BAP diffèrent peut échapper aux candidats natifs. C'est une **limite constatée dans le code**, pas un doublon de données démontré.

L'audit a ajouté une recherche consultative sur tout le projet : même tiers et (montant proche ou date identique), ou même libellé normalisé et montant proche. Ces indices supplémentaires ne créent aucun rapprochement et orientent uniquement vers la revue. Ils ne déclassent aucun des 34 `READY` CDF du cas principal. Deux dépenses DEC sont ainsi signalées autour de l'écriture CDF de 85,12 €, déjà classée à vérifier. La règle « même tiers/date » peut être très large : elle n'est pas proposée telle quelle comme moteur définitif.

**Faux positifs :** BAP regroupant de nombreuses lignes, tiers fréquent et date commune, candidats déjà rapprochés, groupe bilatéral empêchant de conclure sur une seule écriture. Le cas à 17,22 € illustre ce conservatisme : 30 candidats natifs pour la pièce, sans preuve individuelle suffisante.

**Faux négatifs :** pièce/BAP erroné, tiers absent, libellé différent, montant réparti sur plusieurs lignes, avoirs compensés, dépense apparue dans une extraction future. La recherche d'indices de l'audit n'est pas exhaustive pour ces situations. Aucun taux de précision/rappel n'est affirmé sur cet échantillon.

## 6. Simulation — `23DDU0C023`

### Concordance avec les observations du prompt

| Indicateur | Interface décrite dans le prompt | Sauvegarde de référence |
| --- | ---: | ---: |
| SAGE retenu global | 1 363 586,92 € | 1 363 586,92 € dans `data.totals.sage` |
| Atlas retenu global | 1 339 316,29 € | Indéterminable (`NULL`) |
| Écart global | −24 270,63 € | Indéterminable (`NULL`) |
| Écart CDF | −14 251,29 € | −19 834,08 € |
| Groupes CDF en écart | 25 | 28 sur 456 groupes CDF |
| `CDF0126061050` : Atlas | 4 345,05 € | 4 319,22 € |
| `CDF0126061050` : SAGE | 4 362,27 € | 4 362,27 € |
| `CDF0126061050` : écart | −17,22 € | −43,05 € |

`AccountingProject.sage` est lui aussi `NULL` car la synthèse globale est insuffisante ; le sous-poste SAGE complet de `data.totals` reste connu. Ce détail évite de confondre absence de cadrage certifiable et absence du montant SAGE.

La source Atlas **1984420**, PK **1321546**, est Comptabilisée, sans pièce SAGE ni montant SAGE, avec charges projet **5 428,76 €**. Elle constitue un candidat de `CDF0126122012` et explique l'indétermination du total Atlas. Ses charges projet sont une référence de revue, pas une autorisation à remplacer automatiquement son montant SAGE absent. Les divergences de validations avec l'interface ne sont pas réparées ni attribuées à une cause historique non démontrée.

### Bilan individuel, catégories disjointes

| Classe | Nombre | Montant signé | Somme des valeurs absolues |
| --- | ---: | ---: | ---: |
| Déjà rapprochées, donc exclues de la génération | 43 | +7 590,07 € | 7 590,07 € |
| Potentiellement générables sans examen de candidat identifié | 34 | +14 277,15 € | 19 610,65 € |
| À vérifier | 4 | +5 556,93 € | 5 556,93 € |
| Autres non éligibles, hors rapprochements déjà comptés | 0 | 0,00 € | 0,00 € |
| Déjà générées dans ces 28 groupes | 0 | 0,00 € | 0,00 € |
| **Total analysé** | **81** | **+27 424,15 €** | **32 757,65 €** |

Les 43 réservations sont rattachées à des contributions validées ; leur fraîcheur a été vérifiée par `business.contribution_is_current` : **43 courantes sur 43**. Elles sont `BLOCKED` dans le diagnostic de génération ; ce code ne signifie pas ici « rapprochement invalide ». Les allocations manuelles actives dans ces 28 groupes sont absentes. Le nombre total non générable par consommation existante est donc 43, sans les recompter dans une autre catégorie.

Le projet contient 2 614 écritures SAGE tous types, dont 680 CDF. Le détail JSON distingue cet inventaire de l'échantillon de 81 écritures dans les groupes en écart. Le périmètre principal est **exhaustif pour les groupes CDF à écart numérique non nul**, pas pour tous les groupes équilibrés ou insuffisants.

### Résultat par pièce

`G` = nombre potentiellement générable ; `V` = à vérifier ; `R` = déjà réservé/rapproché. Les montants sont signés. Les identifiants et montants individuels de chaque écriture figurent dans le CSV ; les candidats et preuves source complets sont dans le JSON.

| Pièce | Atlas retenu | SAGE retenu | Écart | G / V / R |
| --- | ---: | ---: | ---: | ---: |
| CDF0126010062 | 0,00 | 77,03 | −77,03 | 3 / 0 / 0 |
| CDF0126010061 | 0,00 | 15,07 | −15,07 | 1 / 0 / 0 |
| CDF0126010064 | 0,00 | 198,52 | −198,52 | 1 / 0 / 0 |
| CDF0126010054 | 0,00 | 15,05 | −15,05 | 1 / 0 / 0 |
| CDF0126121931 | 0,00 | 5 475,96 | −5 475,96 | 1 / 0 / 0 |
| CDF0126010038 | 0,00 | 4 408,58 | −4 408,58 | 1 / 0 / 0 |
| CDF0126010067 | 0,00 | 95,03 | −95,03 | 2 / 0 / 0 |
| CDF0126061050 | 4 319,22 | 4 362,27 | −43,05 | 0 / 2 / 28 |
| CDF0126010039 | 0,00 | 5 178,66 | −5 178,66 | 1 / 0 / 0 |
| CDF0126071252 | 0,00 | 263,02 | −263,02 | 1 / 0 / 0 |
| CDF0126010066 | 0,00 | 258,93 | −258,93 | 1 / 0 / 0 |
| CDF0126091472 | 3 270,85 | 3 355,97 | −85,12 | 0 / 1 / 15 |
| CDF0126010074 | 0,00 | 168,31 | −168,31 | 1 / 0 / 0 |
| CDF0126010075 | 0,00 | 77,48 | −77,48 | 1 / 0 / 0 |
| CDF0126010065 | 0,00 | 159,64 | −159,64 | 1 / 0 / 0 |
| CDF0126122012 | 0,00 | 5 428,76 | −5 428,76 | 0 / 1 / 0 |
| CDF0126010003 | 0,00 | −1 533,47 | +1 533,47 | 2 / 0 / 0 |
| CDF0126010060 | 0,00 | 35,17 | −35,17 | 1 / 0 / 0 |
| CDF0126010058 | 0,00 | 108,61 | −108,61 | 1 / 0 / 0 |
| CDF0126010077 | 0,00 | 64,73 | −64,73 | 1 / 0 / 0 |
| CDF0126010055 | 0,00 | 11,51 | −11,51 | 1 / 0 / 0 |
| CDF0126010076 | 0,00 | 92,20 | −92,20 | 1 / 0 / 0 |
| CDF0126010057 | 0,00 | 1,76 | −1,76 | 1 / 0 / 0 |
| CDF0126010053 | 0,00 | 182,30 | −182,30 | 1 / 0 / 0 |
| CDF0126010004 | 0,00 | −1 133,28 | +1 133,28 | 2 / 0 / 0 |
| CDF0126010063 | 0,00 | 8,66 | −8,66 | 1 / 0 / 0 |
| CDF0126010056 | 0,00 | 4,60 | −4,60 | 5 / 0 / 0 |
| CDF0126010059 | 0,00 | 43,08 | −43,08 | 1 / 0 / 0 |

Les sept exemples de pièces sans rattachement du prompt sont retrouvés avec les montants annoncés. `CDF0126010067` a deux écritures, `CDF0126010056` en a cinq : une ligne par pièce perdrait la granularité demandée.

### Vérification des 17,22 €

La pièce contient **30 écritures**, pour 4 362,27 €. Vingt-huit sont réservées par des validations courantes et représentent 4 319,22 €. Les deux restantes sont :

| PK SAGE | Ligne comptable | Ligne analytique | Montant | Référence technique |
| --- | --- | --- | ---: | --- |
| 1425738 | 2 | 8 | 17,22 € | `1a39349f84e5d12fc817c71f96841aed67a8352a6e4cdc98fa07d761b5d1d99b` |
| 1425754 | 2 | 24 | 25,83 € | `e813d687ba5c5bc461b4864b060578c72e6d19afeeae51c2eb0c289fb770d1cd` |

Ces deux lignes n'ont ni allocation manuelle active, ni contribution réservante, ni génération active. Le BAP propose néanmoins 30 candidats Atlas « Envoyé SAGE » pour chacune : elles restent **à vérifier**. L'hypothèse métier d'une écriture de 17,22 € isolée au sein d'une pièce partiellement rapprochée est confirmée ; son unicité comme cause de l'écart ne l'est pas dans cet état de sauvegarde.

### Avant / après hypothétique

| Indicateur | Avant | Après les 34 générations hypothétiques |
| --- | ---: | ---: |
| Atlas retenu CDF | 843 943,56 € | 858 220,71 € |
| SAGE retenu CDF | 863 777,64 € | 863 777,64 € |
| Écart CDF, Atlas − SAGE | −19 834,08 € | **−5 556,93 €** |
| Écart global du projet | Indéterminable | Indéterminable |
| Nouvelles lignes | 0 | 34 |

Parmi les 34, 30 écritures positives totalisent **16 943,90 €** et quatre négatives **−2 666,75 €**. La somme absolue n'est donc pas le montant ajouté à Atlas. Si le métier exclut temporairement les négatives du collectif, seules 30 lignes seraient concernées, pour +16 943,90 €, et l'écart CDF deviendrait **−2 890,18 €** : ce scénario ne constitue pas un meilleur rapprochement, seulement un autre périmètre d'éligibilité.

## 7. Autres cas représentatifs

L'échantillon complémentaire comprend sept périmètres, 15 groupes et 15 écritures. Il est déterministe, non statistique : premiers groupes en écart de chaque périmètre retenu, complétés par l'écriture ciblée négative, partiellement allouée ou déjà générée. Les écarts de type après simulation ne concernent que les écritures de cet échantillon, pas une investigation exhaustive du type.

| Projet / type | Groupes / écritures | Classement | Enseignement |
| --- | ---: | --- | --- |
| 21SAN0C248 / CDF | 3 / 3 | 3 potentiellement générables, +49 027,72 € | Le cas de pièce absente se retrouve sur un autre projet ; écart du type −79 210,76 € → −30 183,04 €. |
| 16DDU0C206 / ODS | 1 / 1 | 1 à vérifier, +1 001,08 € | Conservation du diagnostic salarial prudent ; aucune génération simulée. |
| 15DEC0C102 / ODG | 2 / 2 | 2 potentiellement générables, −836,75 € | Des générations négatives peuvent diminuer Atlas ; écart du type +836,75 € → 0,00 €, sans recherche artificielle de compensation. |
| 16DDU0C206 / ODA | 3 / 3 | 3 potentiellement générables, +188,87 € nets / 531,87 € absolus | Signes mixtes entre écritures ; conserver le diagnostic ODA spécifique pour les rapprochements. |
| 13SSE0C2 / INV | 1 / 1 | 1 couverte, −390,00 € | Une écriture négative déjà couverte ne redevient pas générable. |
| 19DDU0C041 / GNF | 4 / 4 | 2 potentiellement générables, +966,87 € ; 1 à vérifier, −25 232,00 € ; 1 bloquée, +1 393,63 € | L'écriture `GNF0126011329` a 1 393,56 € alloués, reliquat arithmétique 0,07 €. Le reliquat n'est pas générable par le service actuel. L'écart du type augmenterait : aucune sélection visant à réduire le net n'est appliquée. |
| 17SANAN338 / ODS | 1 / 1 | 1 déjà générée, +1,46 € | Génération existante retrouvée ; aucune nouvelle ligne simulée, aucune double contribution. |

Les 441 générations actives de la sauvegarde sont toutes ODS ; leurs 441 contributions courantes sont `ACTIVE`. Le mécanisme non salarial est présent dans le code et les tests, mais **son usage réel en production n'est pas représenté par ces générations existantes**.

La lecture du moteur d'export a validé les invariants de `_generated_row` pour **441 contributions sur 441**. Sur le projet principal, le flux existant produit en mémoire **2 332 lignes : 2 310 Atlas et 22 générations ODS**. Aucun fichier JDD ni job n'a été créé. Le moteur annonce une comparaison comptable `unavailable`, conformément au montant Atlas manquant : exporter les données disponibles ne certifie pas un cadrage global.

## 8. Matrice des risques

P0 : intégrité comptable ou accès ; P1 : décision/contribution incorrecte ou indisponibilité majeure ; P2 : performance/ergonomie ; P3 : mineur. **C** = comportement/protection constaté dans le code ; **D** = situation retrouvée dans la sauvegarde ; **T** = défaillance envisagée mais non reproduite. La criticité vise l'impact potentiel ; elle ne prétend pas qu'un incident s'est produit. Le risque résiduel suppose les protections complémentaires effectivement réalisées et testées.

| Risque | Criticité / preuve | Protection actuelle | Insuffisance | Protection complémentaire nécessaire | Résiduel |
| --- | --- | --- | --- | --- | --- |
| Double comptabilisation d'une dépense | P0 C/T | Diagnostic, réservations, unicité active | Identité SAGE ≠ identité économique Atlas | Recherche générique prudente et revalidation | P1, qualité des sources |
| Générer une dépense présente dans Atlas | P0 C/D | Pièce/clé/BAP, revue si candidat | Pièce erronée ou informations manquantes | Indices hors groupe, revue obligatoire si doute | P1 |
| Générer une pièce partiellement rapprochée en entier | P0 D | Génération par référence, blocage des réservées | Nouveau collectif peut agréger à tort par pièce | Sélection individuelle, jamais bouton fondé sur le seul écart | P3 |
| Modifier un rapprochement existant | P0 C/T | Génération crée une ligne distincte | Risque si nouveau service remplace des décisions | Interdire remplacement automatique ; vérifier état avant/après | P3 |
| Double consommation SAGE | P0 C/T | Verrou campagne, capacités, référence active | Sûreté conditionnée au passage par tous les services | Même verrou et même politique tous parcours | P3 |
| Dépasser le montant disponible | P0 C/D | Allocations signées ; génération bloquée si part réservée | Générer un reliquat n'est pas pris en charge | Exclure les partielles du périmètre initial | P3 |
| Signes et annulations mal traités | P0 D | Decimal signé, neuf décimales | La politique d'annulation n'est pas déduite du signe | Totaux net/absolu séparés ; recette charge/avoir | P2 |
| Cadrage incompatible avec allocations | P0 C/T | Projections et services partagés | Nouveau moteur ou calcul local divergent | Recalcul canonique une fois par projet, contrôles exacts | P3 |
| Doublon entre contrôle financier et cadrage | P0 C/T | `one_active_salary_ref` global | Nouveau parcours doit conserver ce registre | Même service et même modèle, test croisé | P3 |
| Sélection obsolète | P1 C/T | Empreintes, aperçu expirant à 30 min | Réévaluation actuelle limitée au contrôle de l'aperçu | Recalcul de chaque clé figée avant création | P3 |
| Deux utilisateurs concurrents | P0 C/T | `select_for_update` campagne et unicité SQL | Non rejoué ici ; contention possible | Tests PostgreSQL simultanés et ordre de verrou unique | P3 |
| Double clic / répétition | P1 C/T | Aperçu `completed`, résultat mémorisé | Nouvelle requête ≠ même aperçu | Unicité conservée et réponse explicite aux rejets | P3 |
| Échec partiel d'un lot | P1 C/T | Transaction atomique ; refus métier par ligne | Rejets partiels intentionnels différents d'une panne | Contrat clair : panne annule tout, obsolètes détaillées | P3 |
| Supprimer des lignes préexistantes | P0 C/T | Suppression logique limitée aux générations | Sélection « toutes » mal contextualisée possible | Périmètre figé et résumé des seules générations ciblées | P3 |
| Contournement des droits projet | P0 C/T | Filtrage portefeuille + `authorize` confirmation | Nouvelle route doit intersecter tous les IDs | Contrôles serveur, y compris droits révoqués | P3 |
| Incohérence entre écrans | P1 C | `financial_result`, projections partagées | Noms/filtres salariaux et diagnostics divergents | Un diagnostic métier commun, mêmes compteurs et totaux | P2 |
| Non-reprise d'une génération | P1 C/T | Ligne persistante et contribution de campagne | Source absente/collision : suspension | Afficher les suspendues et expliquer la non-inclusion | P2 |
| Reprise sur mauvaise écriture | P0 C/T | Référence composée, ambiguïtés bloquées | Renumérotation ou réemploi de coordonnées | Contrôle du contenu et revue des changements ; pas de lien par montant seul | P1 |
| Apparition ultérieure de la dépense Atlas | P0 C/T | `COVERED` → `REPLACED` ; nouveau candidat financier → suspension | La détection reste limitée par la recherche candidate | Reprise utilisant les mêmes indices génériques validés | P1 |
| Changement d'identité / montant SAGE | P1 C/T | Source absente suspendue ; montant différent à revoir | Certains états REVIEW conservent la dernière contribution confirmée | Rendre cette conservation visible et la tester | P2 |
| Import pendant le collectif | P0 C/T | Publication verrouille la campagne courante | Pas de test multi-pièces réel exécuté ici | Test interleaving import/aperçu/confirmation | P3 |
| Réapparition parmi les générables | P1 C/T | Filtre référence active, même après suspension | Une renumérotation change la référence | Détection des sources remplacées ; revue plutôt que nouvelle génération aveugle | P1 |
| Lignes JDD exportées en double | P0 C/T | Une contribution par campagne/ligne ; filtre actif/inclus | Un second registre contournerait la protection | Conserver le flux canonique unique | P3 |
| Mauvaise ventilation JDD | P0 C/T | `DecisionBatch`, parts explicites | Reliquat généré demanderait un nouveau contrat | Ne pas activer les reliquats ; recette multi-lignes/parts | P3 |
| Omission des générations dans le JDD | P1 C/D | Flux des contributions incluses ; 441 contrôlées | Suspendues volontairement absentes, à expliquer | Comparaison liste/cadrage/export et états visibles | P3 |
| Montants JDD / cadrage différents | P0 C/D | Comparaison exacte si calculable | Ici comparaison globale indisponible | Afficher l'indétermination ; ne jamais certifier zéro | P2 |
| Régression d'un correctif existant | P1 C/T | Suites financiers/salaires/JDD/parts existantes | Extraction transversale sensible | Exécuter les suites et cas de tolérance/arrondis avant production | P3 |
| Contention / lenteur du collectif | P2 C | Index campagne/projet/clé, lots SQL | Répéter le diagnostic par pièce recharge tout le projet | Évaluation multi-clés en un passage, lots bornés | P2 |
| Montant nul généré sans intérêt | P2 C/T | Champ exact rejette valeurs invalides | Zéro n'est pas explicitement rejeté dans la génération | Règle explicite d'inéligibilité ou justification métier | P3 |
| Modification manuelle d'une génération au-delà de la source | P1 C/T | Version/jeton ; capacité de la référence réservée | `EDIT` valide la précision, pas un plafond égal au montant SAGE | Arbitrer correction vs consommation ; recette dépassement/signe | P2 |

La génération automatique de la pièce entière serait un risque démontré par la présence de rapprochements partiels ; **aucune corruption ni génération en double n'a été provoquée ou constatée par cet audit**. Les faiblesses de recherche générique et du rafraîchissement multi-contrôles sont des constats de code ; leurs conséquences en production restent des risques à prévenir.

## 9. Comparaison des scénarios techniques

Estimations indicatives en jours ouvrés d'une personne connaissant le dépôt, hors disponibilité des arbitrages et déploiement. Ce ne sont pas des mesures issues de l'exécution de cet audit.

| Critère | A — Extension légère | B — Services métier communs | C — Évolution structurelle |
| --- | --- | --- | --- |
| Faisabilité | Oui comme accès groupé à des actions mono-pièce ; insuffisant pour le collectif demandé | Oui, recommandé pour écritures entièrement libres | Oui, pertinent si génération de reliquats ou identités multiples exigée |
| Complexité | Faible en interface, forte dette de sécurité | Moyenne à élevée | Élevée |
| Composants | Vue/template cadrage, liens vers `control_actions` | Diagnostic, aperçu/confirmation, vues financières et cadrage, sélection commune ; façades salariales | Modèles/contraintes, capacités, services, reprise, cadrage, export |
| Migration | Non | Non requise pour le périmètre retenu | Probable, avec contraintes et reprise des réservations |
| Données existantes | Pas de réparation nécessaire | Compatibilité des références et événements à préserver ; projections techniques actualisées à l'usage | Conversion/réconciliation des états existants à concevoir |
| Régression | Modérée si simple navigation, inacceptable si collectif improvisé | Modérée, bornable par façades et tests communs | Forte, sur tous les flux |
| Performance | Diagnostic répété par pièce | Chargement par projet et plusieurs clés, recalcul unique | Potentiellement meilleure capacité analytique, coût de migration |
| Maintenabilité | Couplage financier/salarial conservé | Meilleure séparation métier/interface | Plus complexe, justifiable par un besoin nouveau |
| Implémentation indicative | 2–4 jours pour accès/navigation, sans satisfaire tout le besoin | 8–15 jours | 20–35 jours |
| Recette indicative | 3–5 jours, insuffisante pour combler les limites structurelles | 5–8 jours, dont concurrence PostgreSQL et reprise | 10–15 jours, plus répétition de migration |
| Retour arrière | Retrait de l'interface ; lignes déjà créées conservées | Désactivation de la nouvelle route et maintien des services compatibles ; aucune suppression automatique | Plan de migration inverse ou restauration contrôlée, plus délicat |

**Pourquoi A ne suffit pas :** `financial_views.control_actions` refuse plusieurs numéros de pièce et rattache l'aperçu à un seul contrôle. Dans `salary_actions.confirm`, le recalcul hors ODS s'appuie sur le seul `scope.financial_control`. Réutiliser un aperçu multi-pièces sans transmettre et vérifier toutes les clés pourrait laisser des évaluations hors ODS anciennes en base. L'API du workspace salarial ne résout pas cela : son périmètre visible est volontairement ODS. Cette limite est établie par lecture, sans exécuter de scénario d'écriture.

## 10. Architecture cible recommandée

1. **Service de diagnostic commun par campagne, projet et ensemble de clés.** Conserver les règles de référence, disponibilité, candidats et reprise ; exposer des résultats immuables par écriture. Les spécificités ODS/ODG/ODA restent explicites dans les politiques, sans élargissement silencieux.
2. **Service commun d'aperçu et confirmation.** L'aperçu fige acteur, campagne, projet, type, clés, références et empreintes. La confirmation verrouille la campagne, revérifie les droits et réévalue toutes les écritures de toutes les clés avant insertion dans le registre existant. Un aperçu collectif ne peut contenir que `READY`. La revue reste explicite et individuelle.
3. **Réutilisation des modèles existants.** `GeneratedSalaryLine` et ses événements restent le registre unique. Conserver leurs noms de table évite une migration uniquement cosmétique ; les façades métier peuvent porter des noms génériques.
4. **Cadrage et export canoniques.** Recalculer une fois par projet après les créations du lot, pas une fois par pièce. Utiliser les mêmes contributions pour les listes, le cadrage et le JDD.
5. **Bloc autonome dans le cadrage.** Projet et type sélectionné déterminent le périmètre, indépendamment de la page actuelle de groupes. Pagination propre des écritures ; groupement visuel par pièce ; compteurs sur le périmètre complet ; sélection « toutes » figée côté serveur avec exclusions.
6. **États de génération visibles.** L'onglet « Lignes générées » distingue active incluse, à revoir, suspendue, remplacée et annulée selon l'historique choisi. « Toutes » doit afficher les états et expliquer pourquoi certaines écritures ne sont pas sélectionnables.

Le périmètre métier ne doit pas dépendre du filtre visuel « groupes en écart » : un groupe au net nul peut contenir des cas à examiner, mais cela ne justifie jamais d'en déduire une ventilation individuelle. Le bloc doit lire l'inventaire dans le projet/type et classifier, sans calculer des « lignes manquantes » à partir de la seule différence comptable.

### Performance

Le diagnostic principal a été évalué séparément pour 28 contrôles ; chaque appel recharge notamment des informations du projet. Les durées locales par appel sont conservées dans le JSON, généralement de quelques dixièmes de seconde. La passe d'audit complète est de l'ordre de 30 secondes, incluant les cas complémentaires et l'export existant ; **ce n'est pas une mesure de temps de réponse de la future interface**.

Éviter une boucle d'appels mono-contrôle pour des centaines de pièces : indexer une seule fois les candidats du projet, charger les réservations en ensemble, évaluer toutes les clés sélectionnées, paginer ensuite les résultats. Borner la taille des lots selon des mesures réelles ; la sélection UX actuelle tolère jusqu'à 100 000 identifiants, ce qui ne constitue pas une garantie de performance sous verrou campagne. Aucun besoin d'index supplémentaire n'est démontré sans benchmark du service cible.

## 11. Impacts sur les données et migrations

Pour B, aucune migration, réécriture des inventaires, reconstitution d'identités ou annulation de validation n'est nécessaire pour introduire le parcours. La classification persistée est une projection technique existante ; ne pas la confondre avec une décision utilisateur. La rendre disponible pour plusieurs types peut nécessiter un rafraîchissement contrôlé à l'usage, pas une réparation des données sources.

Les créations futures utilisent la même référence active et le même historique que le contrôle des montants. Elles ne doivent ni corriger la source Atlas 1984420 ni modifier les 43 rapprochements CDF existants. Les montants inconnus restent inconnus.

Si le métier demande la génération des reliquats, une génération multiple pour une seule référence, ou un rapprochement automatique entre identités renumérotées, revenir au scénario C. Ce sont des changements de contrat de réservation et de reprise ; leur faisabilité sans migration n'est pas établie par cet audit.

## 12. Stratégie de tests à prévoir

Les tests existants ont été lus, **pas exécutés** : leurs fixtures/imports/générations écrivent dans des bases de test. L'audit demandé reste une investigation sans écriture métier. Leur présence n'est donc pas présentée comme une réussite de recette du code courant.

| Sujet | Tests existants réutilisables dans `reconciliation/` | Compléments nécessaires |
| --- | --- | --- |
| Génération unitaire et plusieurs lignes d'une pièce | `test_financial_actions.py:49`, `test_multi_line_generation_retry_financial_totals_and_ods_unchanged` | Lot de plusieurs pièces et clés, positives et négatives, retour à la bonne page/type |
| Pièce partiellement rapprochée | `test_financial_actions.py:81`, `test_partial_piece_excludes_reserved_line_and_reviews_candidates` | Fixture des deux écritures libres 17,22 / 25,83 €, conservation stricte des 28 autres |
| Candidats multiples, revue et sélection | `test_salary_evolutions.py:89`, `test_multiple_candidates_require_explicit_choice_and_stale_review_is_refused` | Candidat standard dans une autre pièce, sans BAP partagé ; Atlas compensé et données insuffisantes |
| Disponibilité partielle et signes | `test_partial_allocation.py:89`, partage ; `:144`, capacité exacte ; `:335`, parts négatives | Reliquat non sélectionnable en génération ; montant nul et annulation ; signe du montant modifié |
| Aperçu obsolète / idempotence | `test_financial_actions.py:132`, aperçus concurrents ; `test_salary_focus.py:158`, preuves/droits ; `:217`, unicité | Changement d'un candidat ou d'une allocation sur une deuxième clé entre aperçu et confirmation |
| Concurrence réelle | `test_partial_allocation.py:369`, `ConcurrentPartialAllocationTests` ; `test_intercampaign_concurrency.py` | Deux générations multi-pièces, génération vs rapprochement, publication vs confirmation, PostgreSQL avec connexions distinctes |
| Panne et rejets partiels | `test_financial_actions.py:114`, rollback d'un rapprochement collectif | Injecter une panne après la première insertion du lot de génération : ni ligne ni événement ni projection partiels ; distinguer rejet métier |
| Modification et suppression | `test_salary_evolutions.py:35` ; `test_salary_deletion.py:29` et `:90` | Générations CDF visibles dans leur parcours, suppression limitée à la sélection, sources Atlas intactes |
| Intercampagnes | `test_financial_actions.py:148`, reprise/remplacement/disparition ; `test_salary_focus.py:179` | Plusieurs pièces, changement de montant, nouvelle référence, collision, nouveau candidat hors groupe |
| Cadrage/JDD | `test_corrected_jdd.py:500`, parts ; `:605`, tolérance explicite ; `:633`, générations ; `test_corrected_jdd_excel.py` | Montants exacts et nombres de lignes avant/après lot, comparaison indisponible explicitée, précision et charges signées |
| Non-régression des parcours | `test_salary_focus.py`, `test_salary_ux.py`, `test_salary_evolutions.py`, `test_financial_actions.py`, tests `accounting_*` | Compteurs/listes/selection/export alignés entre contrôle financier, focus ODS et nouveau bloc ; droits révoqués après aperçu |

Critères minimaux : aucun rapprochement ou validation préexistants modifié ; aucune référence consommée deux fois ; allocations et contributions cohérentes ; un clic répété ne crée rien de plus ; montant ajouté égal à la somme signée des seules écritures créées ; export et cadrage concordants lorsque calculables ; aucun montant inconnu remplacé par zéro. Exécuter ensuite une recette représentative sur copie dédiée avec écritures autorisées, distincte de cet audit.

## 13. Plan d'implémentation proposé

1. Valider le périmètre initial et les arbitrages de section 14 ; figer des cas de recette anonymisés tirés des constats, sans réparer la sauvegarde d'audit.
2. Extraire une façade métier générique de diagnostic/génération ; conserver les modèles, services de capacité et façades existantes. Ajouter un périmètre multi-clés vérifié à l'aperçu et à la confirmation.
3. Définir et tester la recherche de candidats hors groupe ; orienter les ambiguïtés vers la revue. Préserver la politique salariale existante jusqu'à sa recette de non-régression.
4. Créer le bloc du cadrage : onglets, filtres projet/type, pagination indépendante, sélection figée, récapitulatif signé et motifs d'inéligibilité.
5. Relier modifications/suppressions et états intercampagnes aux mêmes services et contributions ; vérifier le JDD et la cohérence des montants.
6. Exécuter les tests automatisés, tests PostgreSQL de concurrence et recette métier ; mesurer contention et taille de lot. Corriger les écarts avant toute activation.
7. Préparer une activation contrôlée et un retour arrière par désactivation du nouveau parcours. Conserver les générations et événements déjà créés, avec annulation métier explicite si nécessaire ; aucune suppression de masse pour revenir en arrière.

**Ce plan n'est pas exécuté dans le présent audit.**

## 14. Arbitrages métier nécessaires

- Le collectif initial couvre-t-il uniquement les écritures entièrement libres ? Recommandation : oui ; pas de génération du reliquat de 0,07 €.
- Les écritures négatives et annulations sont-elles acceptées directement ou soumises d'abord à revue ? Leur exclusion change les totaux simulés et doit être explicite.
- Quels indices hors groupe imposent une revue ? Comment traiter les tiers fréquents, BAP partagés et informations Atlas absentes ?
- Une seule case de vérification peut-elle autoriser plusieurs écritures ambiguës ? Recommandation : conserver un examen explicite par écriture, sans inclure les `REVIEW` dans « Tout générer ».
- En cas de sélection partiellement obsolète, traiter les seules lignes encore admissibles avec compte rendu, ou annuler tout le lot ? Le service actuel admet des rejets métier par ligne, tout en restant transactionnel face à une panne.
- En cas de nouveau montant SAGE, conserver temporairement la dernière contribution confirmée à revoir ou suspendre ? Le comportement existant doit rester visible et accepté.
- Le montant d'une génération peut-il être corrigé au-delà du montant source ou changer de signe ? Clarifier ce droit et son articulation avec la réservation intégrale de la référence.
- « Lignes générées » et « Toutes » incluent-elles les suspendues, remplacées et annulées ? Recommandation : rendre les suspendues/remplacées accessibles, avec état et historique, pour expliquer les écarts.

## 15. Limites et vérifications non réalisées

- Données exclusivement issues du dump expressément indiqué. Aucune connexion à la production active ; aucun autre dump utilisé pour les résultats de cette simulation.
- La provenance de la restauration est reprise du dossier d'audit existant et confrontée au hash du fichier et à la campagne interrogée. Le serveur local est PostgreSQL 18.7 ; l'archive était annoncée issue d'un environnement 19.0 dans la provenance antérieure. La concordance d'un binaire de production et le comportement sous sa version exacte restent à vérifier sans toucher à la production.
- La simulation mesure une **capacité potentielle selon les règles examinées**, pas la réussite effective de 34 créations. Les transactions, événements, projections et reprises après ces créations n'ont pas été exécutés.
- Aucune migration, import, fonction de génération/confirmation/suppression ou recalcul persistant exécuté. Les tests existants et les essais de concurrence nécessitant des écritures sont réservés à une future recette autorisée.
- La recherche hors groupe consultative réduit certains angles morts sans prouver l'absence économique d'une dépense. Les dépôts de pièces et justificatifs comptables ne sont pas examinés.
- Les 28 groupes CDF à écart numérique non nul sont couverts exhaustivement ; les groupes CDF équilibrés et insuffisants ne sont pas tous rediagnostiqués individuellement. Les autres projets/types sont un échantillon de faisabilité, pas un audit complet de la campagne.
- Le total Atlas global du projet principal reste inconnu. Ni l'écart global annoncé dans l'interface ni un écart global « après » ne peuvent être certifiés pour cet état de sauvegarde.
- Les 441 générations existantes sont salariales : la robustesse réelle des générations non ODS lors de futurs changements de campagne doit encore être validée par la recette.
- Les temps observés sont locaux, en lecture seule ; ils ne dimensionnent pas la charge concurrente future.

**Décision finale : GO sous conditions pour une mutualisation des services existants, sans migration pour les écritures intégralement libres. Aucune implémentation engagée. La validation des conclusions et des arbitrages métier reste nécessaire avant de développer.**
