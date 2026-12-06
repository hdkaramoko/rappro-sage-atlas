# Audit — Persistance des corrections Atlas des lignes Envoyé SAGE

**Date :** 5 décembre 2026. **Révision étudiée :** `157c2cb`.
**Périmètre :** audit statique du code présent, sans implémentation, migration,
modification de configuration ou accès à une base métier.

## 1. Synthèse exécutive

1. **Vérifié — le modèle de correction existe déjà pour ce besoin de base.**
   `AtlasAdjustment` conserve un **montant cible**, indépendant de la sélection
   Sage. `correct_inventory` ne réserve pas cette correction aux seuls
   Comptabilisé incomplets : une ligne Envoyé SAGE du périmètre autorisé peut déjà
   être corrigée par le parcours d'inventaire. Aucun nouveau champ n'est démontré
   nécessaire pour stocker un montant cible EUR à deux décimales. [M-CORR] [B-CORR]
2. **Vérifié — Atlas retenu n'est pas une colonne universelle.** Le montant de
   référence d'une ligne, la référence de revue d'un incomplet, le montant de
   décision et le total Atlas du cadrage sont des valeurs différentes. Un Envoyé
   non confirmé a un `retained_amount` mais ne contribue pas au total Atlas retenu
   du cadrage. Les confondre créerait un changement métier. [B-BASE] [I-REF] [A-CALC]
3. **Vérifié — « Envoyé confirmé » repose sur les affectations validées et
   actuelles**, issues des contributions de revue ou des liens à l'inventaire,
   dont les montants sont confrontés aux preuves Sage. Ce n'est pas une somme
   directe des charges projet source ni des corrections Atlas. [G-CALC] [CONSOL]
4. **Vérifié — un précédent atomique est réutilisable.**
   `incomplete_workflow.confirm_workflow` orchestre déjà correction et
   rapprochement dans une transaction commune avec idempotence et rollback.
   Son garde explicite le réserve aux Comptabilisé incomplets ; il n'est pas
   directement appelable pour Envoyé SAGE sans évolution de périmètre. [I-WORK]
5. **Vérifié — les parcours individuel et collectif ne contrôlent pas exactement
   la même chose.** Le collectif compare chaque somme Sage au montant Atlas
   retenu ; l'individuel historique ne comporte pas ce contrôle général lorsqu'il
   n'existe pas de correction active. Une correction active impose en revanche
   une égalité exacte au montant validé dans `prepare_review_change`. [R-DEC] [B-HOOK] [R-GROUP]
6. **Vérifié — correction et validation sont indépendantes lors d'une révision.**
   Réviser libère les affectations, sans annuler `AtlasAdjustment`. Choisir de
   conserver, d'annuler ou de demander le sort de la correction reste un arbitrage
   métier ; aucune option nouvelle n'est décidée ici. [REV] [B-HOOK]
7. **Vérifié — il existe une reprise automatique conditionnelle entre campagnes.**
   Les bases métier locales sont d'abord invalidées dans la revue, puis
   `carry_business_actions` peut réappliquer correction et lien si sources,
   politiques, droits et capacités conviennent. Un montant source devenu égal
   au montant corrigé est actuellement traité comme une source changée,
   non comme une correction automatiquement absorbée par Atlas. [C-IMPORT] [C-CARRY]
8. **Recommandation — privilégier une orchestration commune des services existants**,
   après arbitrage sur la révision, la reprise et la précision. Ni la création
   d'un second modèle de correction ni le remplacement des formules financières
   ne sont justifiés à ce stade. Une simple levée du blocage frontend serait
   insuffisante. [B-CORR] [I-WORK] [UI]

## 2. Méthode et statut des conclusions

- **Vérifié** : constat de lecture des fonctions et champs cités. Les références
  renvoient aux fichiers, fonctions/classes et lignes de cette révision.
- **Déduction** : conséquence de plusieurs branches du code, sans nouveau test
  exécuté pour cet audit ; ses hypothèses sont précisées.
- **Cible envisageable / recommandation** : proposition non implémentée,
  à valider métier et techniquement.
- Les tests existants ont été **lus**, pas relancés. Aucun résultat de recette
  d'un travail précédent n'est présenté comme une nouvelle preuve d'exécution.
- Seul ce rapport est produit. Le document préparatoire
  `docs/analyse-correction-atlas-validation.md` n'est pas utilisé comme preuve :
  le présent audit précise notamment la reprise réelle par `business_carry.py`.

## 3. Cartographie du modèle de données

### 3.1 Sources, projections de travail et valeurs calculées

| Notion / champ | Modèle et type | Rôle et alimentation | Persisté ? |
|---|---|---|---|
| `total_project_charges` | `ReconciliationTransaction`, Decimal(18,2), nullable | Charges projet canoniques importées ; projection de travail mise à jour par `upsert_group` | Oui, mutable à l'import |
| `total_sage_charges` | Même modèle, Decimal(18,2), nullable | Charges Sage **présentes dans la source Atlas**, pas la preuve du montant d'une écriture Sage | Oui |
| `atlas_amount`, `sage_amount` | Même modèle, Decimal(15,2), nullable | Colonnes historiques ; ne constituent pas le couple de référence du contrôle global courant | Oui |
| `bap_status` | Même modèle, Char(100) | Statut source canonique ; conservé distinct des décisions | Oui |
| `atlas_status_source` | Même modèle, Char(80) | Statut historique ; alimenté notamment depuis `bap_status` dans la projection | Oui |
| `source_id`, `business_key`, projet, exercice | Même modèle, Char(120), Char(255) unique, FK, entier | Identité stable des lignes et recherche de leur projection | Oui |
| `data.total_project_charges`, `data.total_sage_charges`, `data.bap_status`, pièce, date… | `CampaignInventory.data`, JSON | Photographie normalisée de la source **par campagne**, montants sous forme JSON canonique, comparée au précédent import | Oui, source non réécrite par une correction |
| `present`, `change`, `differences` | `CampaignInventory`, bool, Char(16), JSON | Présence et évolution `NEW`, `UNCHANGED`, `CHANGED`, `ABSENT`, `RETURNED` | Oui |
| `control_key`, `ods_scope` | `CampaignInventory`, Char(64) | Index de rattachement financier ; une projection ODG peut déplacer la clé sans modifier le JSON source | Oui |
| `business_version` | `CampaignInventory`, entier positif | Version optimiste des actions métier, incrémentée par `_finish` | Oui |
| `sage_missing_mask` | `CampaignInventory`, petit entier positif | Diagnostic matérialisé des trois manques des Comptabilisé ; le zéro monétaire est une valeur présente | Oui |
| `source_amount(inventory)` | `business.py`, Decimal ou `None` | Sélection dynamique du champ source selon statut/preuves/politique | **Non**, calcul |
| `retained_amount(inventory)` | `business.py`, Decimal ou `None` | Montant métier courant de la ligne, correction et lien d'incomplet compris | **Non**, calcul |
| `comparison_amount(inventory)` | `incomplete_accounting.py`, nombre ou `None` | Référence de revue avec repli projet pour certains incomplets | **Non**, calcul |

**Sources vérifiées :** `ReconciliationTransaction` et ses propriétés [M-SRC],
`CampaignInventory` [M-INV], `normalize_inventory`/`insert_inventory` [C-INV],
`upsert_group` [C-PROJ], fonctions de montant [B-BASE] [I-REF].
La photographie de campagne doit être utilisée pour une lecture historique :
`ReconciliationTransaction` et `LineReview` sont des projections réutilisées entre imports.

### 3.2 Corrections, décisions, réservations et preuves

| Champs | Modèle / types | Fonction et alimentation |
|---|---|---|
| `reason`, `amount`, `active`, `version` | `AtlasAdjustment` : Char(16), Decimal(18,2) nullable, bool, entier | Correction cible `AMOUNT`, ou exclusion `DUPLICATE` dont le montant est nul ; objet courant créé/modifié/annulé par `correct_inventory` |
| `inventory` | `AtlasAdjustment`, OneToOne vers `CampaignInventory` | Une correction courante au plus par observation de campagne, pas un montant global de groupe |
| `comment`, `actor`, `updated_at` | `AtlasAdjustment`, texte, FK utilisateur, date-heure | Dernier état de justification/auteur ; les états antérieurs sont dans les événements |
| `state`, `values` | `LineReview`, Char(16), JSON | Décision `DRAFT`/`VALIDATED`/`REJECTED` et modes `KEEP`/`SET`/`CLEAR` pour statut, pièce, date, **montant Sage affecté** |
| `manual_assignment`, `automatic_assignment` | `LineReview`, JSON liste/dictionnaire | Preuves Sage retenues explicitement ou par moteur ; ne sont pas un champ de correction Atlas |
| `inventory_link`, `adjustment_version` | `LineReview`, FK nullable, entier | Lien vers l'affectation d'inventaire et version de correction reconnue par la décision |
| `source_signature`, `version`, `multiple_context`, `multiple_diagnostic` | `LineReview`, Char(64), entier, JSON | Fraîcheur, concurrence, contexte des contrôles et diagnostic |
| `validation_source`, `auto_validation_rule`, `updated_by`, `validated_at`, `validation_origin` | `LineReview`, Char(6/64), FK, date-heure, FK campagne | Origine MANUAL/AUTO, auteur et provenance de validation |
| `effective(line)` | Valeur calculée depuis `LineReview.values` et la transaction | Résout le statut et les valeurs métier destinées à Atlas ; **ne calcule pas `retained_amount`** |
| `sage_total`, `evidence`, `context_signature`, `version` | `ReviewGroup`, Decimal(18,2), JSON, Char(64), entier | Total et preuves moteur partagés, composition et version ; pas une correction des membres |
| `amount`, `entries`, `line`, `control` | `ControlContribution`, Decimal(18,2), JSON références, deux FK | Réservation par ligne/contrôle, reconstruite par `apply_projection` ou le collectif |
| `amount`, `entry_ref`, `record_id`, `eligible`, `data` | `CampaignSageEntry`, Decimal(25,9), Char(64), Char(64), bool, JSON | Inventaire Sage signé ; montant source, identité technique et contenu canonique `data.entry.amount` |
| `active`, `amount`, `adjustment_version`, `version`, `inventory` | `ManualReconciliation`, bool, Decimal(18,2), entiers, OneToOne | Confirmation manuelle à l'inventaire ; montant de référence retenu lors de la confirmation |
| `entry`, `link`, `amount`, `active` | `ManualAllocation`, FK, FK, Decimal(25,9), bool | Réserve une écriture entière ; unicité SQL conditionnelle d'une réservation active par entrée |

**Sources vérifiées :** [M-CORR] [M-REV] [M-GROUP] [M-CONTRIB] [M-SAGE] [M-LINK]
[R-EFF] [R-PROJ]. **Attention de précision :** source Sage et allocations manuelles
ont neuf décimales, corrections et contributions de revue deux. Cette différence
est réelle ; ses effets sur tous les cas de précision doivent être testés avant
de promettre qu'un alignement exact à neuf décimales est persistable sans migration.
Il ne s'agit pas ici d'un incident reproduit en base.

### 3.3 Historisation, résultats matérialisés et champs anciens

| Modèle / champs | Types / fonction |
|---|---|
| `CampaignAction.inventory`, `request_id`, `request_hash`, `kind`, `before`, `after`, `actor`, `created_at` | FK, UUID unique, empreinte Char(64), Char(24), JSON avant/après, FK, date-heure ; audit métier et idempotence correction/lien/reprise |
| `ReviewEvent.line`, `campaign`, `snapshot`, `actor`, `created_at` | FK, FK, JSON, FK, date-heure ; événement de décision individuelle, avec état antérieur et preuves |
| `CampaignReview.source`, `decision`, `fingerprint`, `comparison`, `reasons` | JSON source/décision, empreinte Char(64), Char(24), JSON ; photographie d'une ligne de revue dans une campagne |
| `CampaignGroup.data` | JSON des preuves et du contexte moteur de campagne |
| `CampaignGlobalControl.data`, `state` | JSON et Char(16) du résultat initial de contrôle |
| `current_data`, `current_version`, `current_updated_at`, `current_state` | JSON nullable, entier, date-heure, Char(16) ; résultat courant et index d'état, actualisés après action métier |
| `has_pending`, `sage_incomplete_count`, `odg_rule`, `odg_retired` | Index bool/entier/Char(6)/bool des alertes, incomplets et projections ODG |
| `AccountingGroup.atlas`, `sage`, `gap`, `state`, `data` | Decimal(28,9), Decimal(28,9), Decimal(28,2), Char(16), JSON ; cadrage matérialisé d'un contrôle |
| `AccountingProject.atlas`, `sage`, `gap`, `state`, `data` | Mêmes types ; total et détails du cadrage projet |
| `ReviewControlContext` | FK campagne/revue, projet, clé, bool `pending` ; index de navigation/compteurs, pas une seconde décision financière |
| `Campaign.metadata`, `previous`, `published`, `is_current` | Politique de calcul JSON, filiation, publication et campagne courante |
| `ImportRevision.revision` | Entier positif large ; détection des écritures concurrentes pour la publication SQLite |

Ces valeurs sont alimentées par les services métier, la photographie des décisions,
le calcul global, le cadrage et les imports, pas par les simulations du navigateur.
Sources : [M-AUDIT] [M-GLOBAL] [M-ACCOUNT] [C-SNAP] [INDEX] [PUB-SQLITE].

**Vérifié — ne pas confondre avec l'ancien système de correction.**
`ReconciliationTransaction.correction_total_sage_charges` (Decimal(18,2)),
`correction_bap_status`, pièce/date corrigées, `correction_active` et
`correction_version`, alimentés par `services.apply_correction` et historisés
dans `CorrectionHistory`, concernent l'ancien instantané des valeurs Sage/statut.
Les propriétés `effective_*` du modèle et `amount_difference` les consultent ;
`business.retained_amount` ne les utilise pas. `LineReview.values.amount` est
encore un troisième objet : une valeur de décision Sage. Aucun de ces champs
ne doit être rebaptisé correction Atlas par simple réemploi. [M-SRC] [LEGACY] [R-EFF]

| Champs historiques complémentaires | Type exact / alimentation et fonction |
|---|---|
| `correction_bap_status`, `correction_sage_document_number` | Char(100) ; valeurs de l'ancien `apply_correction`, pas statut/montant source Atlas |
| `correction_accounting_date` | Date nullable ; date de l'instantané historique corrigé |
| `correction_total_sage_charges` | Decimal(18,2) nullable ; cible Sage de l'ancien instantané |
| `correction_active`, `correction_version` | Bool, entier positif ; activation et concurrence de cet ancien parcours |
| `business_status_override`, `business_comment`, `corrected_by`, `corrected_at` | Char(80), texte, FK utilisateur nullable, date-heure nullable ; miroir et auteur de cet ancien parcours |
| `suggestion_bap_status`, `suggestion_sage_document_number`, `suggestion_accounting_date`, `suggestion_total_sage_charges` | Char(100), Char(100), Date nullable, Decimal(18,2) nullable ; suggestions persistées, lues par les propriétés historiques après correction active et avant valeur source selon le champ |
| `CorrectionHistory.old_value/new_value`, `old_snapshot/new_snapshot`, `event_type`, `version`, `changed_by/changed_at` | Char(80), JSON, Char(20), entier, FK/date-heure ; événements de l'ancien service, distincts des `CampaignAction` et `ReviewEvent` |

Ces types et priorités sont définis dans `models.py` ; `services.py` alimente les
corrections historiques et leur journal. La présence d'un champ de suggestion
ne démontre pas qu'il est alimenté par tous les imports : `upsert_group` exclut
explicitement les clés `suggestion_*` de ses valeurs de mise à jour. [M-SRC] [LEGACY] [C-PROJ]

## 4. Mécanismes de correction existants

### 4.1 Enregistrement et restrictions réellement appliquées

**Vérifié — `correct_inventory`, montant cible et transaction.** Le service :

1. recharge l'inventaire et verrouille la campagne puis la ligne ; contrôle
   utilisateur actif, portefeuille, présence, campagne courante et publiée ;
2. contrôle `business_version`, UUID et empreinte de la demande ; un UUID réutilisé
   avec un autre contenu est refusé ;
3. valide `AMOUNT`/`DUPLICATE`, montant fini de deux décimales au plus et conservation
   du signe (`original * value < 0` interdit ; zéro n'est pas interdit) ;
4. crée ou remplace la correction cible, sans ajouter une variation au montant source ;
5. invalide la fraîcheur d'une revue associée : signature vide, version de ligne
   et version de groupe incrémentées, nouvelle `adjustment_version`, snapshot actualisé ;
6. incrémente la version métier, recalcule les contrôles/cadrages concernés,
   puis écrit l'action `CORRECTION` ou `CORRECTION_CANCEL`. Toute erreur annule tout.

Un montant identique au dernier état actif, avec même motif et commentaire, est
sans nouvelle écriture ; une annulation sans correction active aussi. [B-CORR] [B-LOCK] [B-FINISH]

**Vérifié — restriction de statut.** `correct_inventory` et `validate_adjustment`
n'exigent pas `bap_status == Comptabilisé`. Pour un incomplet, une correction
non annulée exige un commentaire non vide et peut utiliser les charges projet
comme référence de signe si le montant source est absent. Hors incomplet,
le commentaire de correction n'est pas rendu obligatoire par ce service.
La confirmation d'un lien exige, elle, un commentaire. La protection des lignes
déjà validées offerte par l'interface ne signifie pas que ce service interdit
toute correction de leur base : il sait l'invalider explicitement. [B-CORR] [B-HOOK] [FORMS]

### 4.2 Indépendance, annulation et audit

**Vérifié.** Une correction seule ne crée ni affectation Sage ni validation.
L'objet courant est versionné ; `CampaignAction.before/after` conserve ses états
successifs et les contrôles avant/après. Annuler met `active=False`, conserve
l'objet et invalide de nouveau la revue. Un lien antérieur peut rester actif
techniquement mais devenir non courant à cause de sa version de correction.
Les calculs excluent alors sa confirmation et signalent le besoin de revue.
Sources : [B-CORR] [B-SNAPSHOT] [B-CALC] [I-REF].

### 4.3 Précédent des Comptabilisé incomplets

**Vérifié.** `missing_mask` ne concerne que le statut source Comptabilisé :
montant Sage Atlas absent/invalide, pièce absente, date absente/invalide/hors exercice.
`comparison_amount` peut utiliser les charges projet pour préparer une revue,
sans inventer un montant source comptable. `workflow_summary` simule une correction
sur une copie d'objet ; aucun écrit n'est nécessaire pour cet aperçu. [I-REF] [I-WORK]

`confirm_workflow` est déjà un exemple concret de persistance conjointe :
transaction extérieure, vérification de la demande complète, UUID dérivé pour
la correction, `correct_inventory`, puis `confirm_inventory_link` avec la version
métier actualisée. L'événement LINK reçoit l'empreinte complète de l'opération.
Une erreur du lien annule la correction. Son garde `if not missing_labels(...)`
refuse toutefois Envoyé SAGE ; il ne faut ni le contourner ni considérer cette
extension de périmètre comme déjà acquise. [I-WORK]

**Déduction architecturale.** Le stockage et les primitives sont réutilisables
pour Envoyé SAGE. Une nouvelle orchestration ou une généralisation contrôlée est
nécessaire pour le nouveau parcours ; un nouveau modèle de montant corrigé ne
l'est pas pour le seul besoin d'un montant cible à deux décimales.

## 5. Règles exactes de détermination des montants

### 5.1 Référence source et montant retenu d'une ligne

**Vérifié — traduction directe de `business.py`.** [B-BASE]

```text
source_amount(i) = money(i.data[field])
field = total_project_charges
si statut source == Comptabilisé :
    field = metadata.amount_field ou total_sage_charges
sinon si pièce ET date présentes ET total_sage_charges numérique :
    field = total_sage_charges

retained_amount(i) =
    0                         si correction DUPLICATE active
    correction.amount         si correction AMOUNT active
    lien.amount               si Comptabilisé incomplet et lien manuel courant
    source_amount(i)          sinon
```

L'exception pièce/date/montant n'est pas une recherche de preuve dans Sage :
elle lit les champs de la source Atlas. La fonction ne vérifie pas à elle seule
la validité métier de la pièce/date. Une valeur absente reste `None`.

**Vérifié — référence de revue des incomplets.** [I-REF]

```text
comparison_amount(i) = correction active (0 pour DUPLICATE, montant sinon)
                      ou source_amount(i)
                      ou total_project_charges, seulement si incomplet et source_amount absent
```

Un `current_manual_link` doit être actif, reconnaître la version de correction,
ne pas être exclu comme doublon et avoir un montant égal à `comparison_amount`.
La vue SQL des incomplets reproduit ces conditions avec le masque et les versions.
Un repli « référence de revue » ne doit pas être additionné comme une source
comptable certaine avant résolution. [I-REF] [I-VIEW]

### 5.2 Décision Sage et statut métier retenu

**Vérifié.** `review.FIELDS['amount']` vaut `total_sage_charges`.
`effective(line)` résout chaque champ : `KEEP` lit la transaction source,
`CLEAR` donne `None`, `SET` fournit la valeur décidée. `effective()['status']`
peut être Comptabilisé alors que le statut source demeure Envoyé SAGE.
Ni `decide` ni `_mirror_link` ne changent pour cela `CampaignInventory.data.bap_status`.
[R-EFF] [R-DEC] [B-LINK]

### 5.3 Différences selon les populations et les vues

| Situation | Montant de référence de ligne | Contribution aux contrôles/cadrage |
|---|---|---|
| Comptabilisé complet | Champ de politique source, puis correction active | Population `atlas` comptabilisée ; correction appliquée au champ de politique |
| Comptabilisé incomplet sans lien courant | Référence de revue éventuellement fondée sur charges projet ; `retained_amount` peut rester absent | Source incomplète signalée ; aucune affectation certaine inventée |
| Comptabilisé incomplet avec lien courant | Correction active ou montant du lien reconnu | Projection sur les écritures sélectionnées ; l'initial absent n'est pas fabriqué |
| Envoyé SAGE non validé, sans correction | `source_amount`, souvent charges projet | Pas d'Envoyé confirmé ; montant absent du total Atlas retenu de cadrage |
| Envoyé SAGE corrigé, non confirmé | Cible de correction | Même exclusion des confirmations ; correction seule ne remplit pas le cadrage |
| Envoyé SAGE confirmé par revue | Référence de ligne inchangée sauf correction ; décision Sage via `effective` | Contribution Sage validée, actuelle et prouvée, pas somme directe du retenu de ligne |
| Envoyé SAGE confirmé par inventaire | Correction/source retenue pour le lien ; somme des écritures comme preuve | `ManualAllocation` projetées dans Envoyé confirmé ; anciennes contributions retirées |
| Groupe validé collectivement | Référence calculée pour chaque ligne | Mêmes décisions et contributions individuelles ; pas de correction globale nouvelle |
| ODS manuel | Même base de montant ; identité composite spéciale | Projection explicite du lien vers les clés réelles, avec garde ODS |
| ODG automatique comptabilisé | Charges Sage Atlas dans la cascade dédiée | Projection de groupe spécifique ; aucun Envoyé confirmé collectif implicite |

Sources : [B-BASE] [B-CALC] [G-CALC] [R-GROUP] [ODG] [CONSOL].

**Vérifié — divergences à rendre explicites dans la future UX/export.**

- `review_workspace` affiche une somme de `retained_amount` des membres ;
  `group_review.global_gap` utilise Atlas moins Sage, alors que le tableau frontend
  simule Sage moins Atlas. L'orientation doit être nommée, pas déduite d'un titre
  « écart » générique. [UI] [R-GROUP]
- `selection_summary.gap` = référence Atlas moins somme Sage. [B-LINK]
- Le cadrage « Atlas retenu » = Comptabilisé projeté + Envoyé confirmé, avec exclusions
  et réintégrations décrites ci-dessous ; ce n'est pas la somme de toutes les
  références métier de ligne. [A-CALC]
- Les propriétés historiques `amount_difference`/`effective_total_sage_charges`
  du modèle ne représentent pas cette chaîne de calcul actuelle. [M-SRC]

## 6. Validations individuelle et collective

### 6.1 Individuel : contrôles réellement présents

**Vérifié.** `decide` verrouille campagne, groupe et ligne ; vérifie visibilité,
versions et signature ; résout les valeurs ; impose les champs nécessaires à une
validation ; vérifie la répartition Sage du groupe et les pièces/dates des preuves.
Les dérogations à certains avertissements exigent confirmation et commentaire.
Les sélections explicites sont rechargées et leur somme doit correspondre au
montant décidé ; les écritures hors projet/exercice ou hors candidats sont refusées.
`apply_projection` gère réservations, capacités, liens d'inventaire concurrents
et événements/snapshot restent dans la même transaction. [R-DEC] [R-PROJ]

**Vérifié — asymétrie importante.** Sans correction active, ce parcours ne contient
pas une comparaison générale `total_project_charges == montant Sage affecté`.
Une validation Sage de 2 000 peut donc être recevable alors que les charges projet
source valent 2 200, sous les autres conditions du service. Cela ne crée pas une
correction Atlas de −200. Avec une correction active, `prepare_review_change`
impose `money(resolved.amount) == retained_amount(inventory)` exactement ; il ne
remplace pas cette égalité par la tolérance de matching. [R-DEC] [B-HOOK]

### 6.2 Collectif : contraintes supplémentaires

**Vérifié.** `prepare_group` exige campagne courante publiée, preuves v3, groupe
MATCHED, stratégie standard ; les refus et validations obsolètes bloquent sa
préparation. `_reference_amounts` lit `retained_amount` des inventaires, avec
repli à la charge projet de transaction en l'absence d'inventaire correspondant.
Les lignes déjà validées sont fixes. [R-GROUP]

`confirm_group` vérifie le jeton signé de composition/versions/preuves/réservations/
corrections, puis exactement les membres à traiter. Pour chacun : somme Sage,
compatibilité de signe et écart à la référence retenue dans la tolérance déclarée
de la règle. Le total de toutes les nouvelles et anciennes décisions doit
correspondre à `ReviewGroup.sage_total` à 0,01 € près. Il prépare les réservations,
diagnostique leur ensemble, puis appelle `decide` pour chaque ligne. Les événements
portent la même empreinte `collective_request`. Un rejeu exact n'ajoute pas de
décision ; une révision ultérieure le rend non rejouable. [R-GROUP]

**Vérifié — deux tolérances ne sont pas interchangeables.** Les règles résiduelles
peuvent déclarer 0,05 € dans `matching_tolerances`; le total de groupe reste à
0,01 €. Une correction active reste soumise à l'égalité exacte du hook individuel.
Un futur service doit satisfaire toutes ces conditions, pas supprimer la plus
stricte sous prétexte d'alignement. [TOL] [R-GROUP] [B-HOOK]

### 6.3 Intégration future sans duplication

**Déduction.** Appeler `correct_inventory` puis envoyer le jeton collectif actuel
échouerait normalement : la correction change versions, signature et base signée.
Corriger une ligne déjà VALIDATED peut en outre laisser une validation obsolète
que `prepare_group` exige de réviser. L'orchestration future devra contrôler les
versions **avant** les mutations, protéger les décisions acquises et reconstruire
un plan interne autorisé après correction, dans la même transaction. [B-CORR] [R-GROUP]

**Recommandation.** Réutiliser les validateurs, les réservations et `decide` ;
prendre `confirm_workflow` comme précédent de transaction/idempotence, sans
en supprimer son garde de statut de façon opportuniste. Inclure les corrections,
motifs, versions et affectations dans l'empreinte de la demande complète.
La fraîcheur initiale ne doit jamais être contournée en régénérant simplement
un jeton après un conflit de version. [I-WORK] [R-GROUP]

## 7. Contrôles financiers : sources, formules et double comptabilisation

### 7.1 Chemin de calcul réel

**Vérifié.** `global_control.campaign_controls` charge les sources Comptabilisé,
preuves Sage et contributions par lots. Les décisions viennent des snapshots ;
la campagne courante ajoute le contrôle de fraîcheur de la revue. La somme des
contributions d'une ligne doit égaler le montant effectif validé. `business_inputs`
projette corrections et liens avant l'appel à `consolidate`. [G-CALC] [B-CALC]

**Vérifié — formules de `consolidate`, par clé financière standard/composite.**
[CONSOL]

```text
C = somme des montants du champ de politique des sources Comptabilisé projetées
E = somme des allocations Envoyé SAGE validées, actuelles, admises sur preuves
S = somme des montants Sage du contrôle
écart comptabilisé = C - S
écart consolidé    = C + E - S
```

Une allocation n'alimente E que si son **statut source** est Envoyé SAGE.
Les références doivent exister, être distinctes, non déjà consommées ; l'identité
de ligne ne peut être répétée dans le contrôle. Le montant doit égaler la somme
des preuves, sauf cas partiel individuel et tolérance attestée explicitement
prévus par le code. L'état est INDETERMINE si des raisons bloquantes existent,
sinon EQUILIBRE lorsque l'écart absolu est dans la tolérance, sinon ECART ; les
groupes entièrement exclus donnent EXCLU. Les sommes consolidées sont signées.

**Vérifié — origine de « Envoyé confirmé ».**

- Revue : `ControlContribution.amount`, admissible via `CampaignReview.decision`,
  avec source Envoyé SAGE et preuve de montant ; ce montant vient de la décision
  Sage/réservation. [G-CALC]
- Inventaire manuel : somme des écritures effectivement sélectionnées dans
  `ManualAllocation`, projetée par `business_inputs`; le lien doit reconnaître
  correction, référence et tolérance. Ce montant n'est pas systématiquement
  `ManualReconciliation.amount` lorsque la tolérance autorise un écart. [B-CALC]
- Une correction Envoyé SAGE seule ne crée aucune allocation E. Une modification
  de correction rend les anciennes allocations non courantes jusqu'à confirmation.
  Il ne faut donc pas remplacer E par une somme de `AtlasAdjustment.amount`. [B-CALC]

### 7.2 Mise à jour et statut source

**Vérifié.** `recalculate` conserve `CampaignGlobalControl.data` initial et écrit
le résultat courant dans `current_data`, avec version/date ; `save()` maintient
les index d'état et ODG. La vue choisit le résultat courant par `Coalesce`.
`ReviewControlContext` maintient l'indicateur d'actions en attente, distinct des
sommes financières. [B-RECALC] [M-GLOBAL] [G-VIEW] [INDEX]

**Vérifié — protections contre le double comptage.**

1. Les sources C sont filtrées par statut source Comptabilisé ; les allocations E
   sont filtrées par statut source Envoyé SAGE, indépendamment du statut décidé.
   Une ligne Envoyé validée avec statut retenu Comptabilisé n'est pas ajoutée à C.
2. Un lien manuel miroir supprime les anciennes `ControlContribution`; sa projection
   n'est donc pas additionnée à une ancienne contribution de revue.
3. Pour un Comptabilisé lié manuellement, la source est retirée de son ancien
   poste et projetée sur les cibles réelles. Elle ne devient pas un Envoyé confirmé.
4. À l'import d'un statut source devenu Comptabilisé, la nouvelle source relève
   de C ; l'ancienne décision Envoyé ne doit pas être reportée dans E. L'import
   n'accepte d'ailleurs comme propositions de revue que des sources Envoyé SAGE.

Sources : [G-CALC] [CONSOL] [B-LINK] [B-CALC] [C-IMPORT].

**Recommandation.** Garder ces filtres fondés sur le statut source et une seule
voie de réservation par décision. Toute future sémantique voulant que E représente
le montant Atlas corrigé, même différent du Sage affecté, serait un changement
métier explicite, à ne pas introduire comme simple branchement de l'interface.

## 8. Cadrage comptable et agrégations

### 8.1 Formules réellement matérialisées

**Vérifié — `refresh_project`.** Le Sage de cadrage provient de `sage_scope` :
toutes les écritures éligibles du projet, rapprochées ou non, avec neutralisation
des seules copies techniques strictement identiques reconnues. Les exclusions
et références ambiguës sont documentées séparément. Ce périmètre n'est pas
identique au simple `sage_total` d'un contrôle entièrement ou partiellement exclu.
[A-CALC] [A-SCOPE]

```text
Atlas initial projet = Σ source_amount(i), sources présentes Comptabilisé ou Envoyé SAGE
Comptabilisé attendu = Σ retained_amount(i), seules sources Comptabilisé
Envoyé confirmé      = Σ confirmed_sent_total des contrôles courants
Atlas retenu groupe  = C + E - montant Atlas hors périmètre, lorsque le groupe est rattaché
Atlas retenu projet  = Σ Atlas retenu des postes, après réintégration de résidu comptabilisé
Sage retenu projet   = Σ Sage éligible, y compris sans proposition Atlas
Écart cadrage        = quantize(Atlas retenu - Sage retenu, 0.01)
```

Les absences ne sont pas transformées en zéro certain : le code peut utiliser
zéro pour accumuler, puis positionner les totaux affichés à `None` si l'information
manque. `restore_unprojected` conserve notamment un retenu Comptabilisé devenu
non projeté après péremption d'un lien, sans inventer d'affectation Sage. [A-CALC] [A-SCOPE]

**Vérifié — indicateur « ajustements ».** Ce total vaut dans le code :

```text
accounted_expected + confirmed - accounted_initial - confirmed_initial
```

Il mélange donc la différence de base Comptabilisé et la différence entre
confirmations Sage et sources Envoyé confirmées. Ce n'est pas la somme des seuls
objets `AtlasAdjustment`. Une correction de 200 n'est pas nécessaire pour que
cet indicateur varie de 200 lors d'une validation individuelle Sage différente
de la source Envoyé. [A-CALC]

### 8.2 Statuts et recalcul

**Vérifié.** `accounting_state` donne INSUFFISANT en cas de périmètre insuffisant
ou montant indéterminé, CADRE si l'écart **arrondi au centime est zéro**, NON_CADRE
sinon. Ce critère diffère de `abs(gap) <= tolerance` dans les contrôles financiers.
Un écart de 0,01 € peut donc être accepté dans un contrôle et rester non cadré.
Les anomalies individuelles n'entraînent pas toutes un cadrage insuffisant :
le code distingue les diagnostics des impossibilités de déterminer le périmètre.
Une branche spéciale marque CADRE un groupe ODG auto-validé sans manque local ;
elle ne change pas la formule générale du statut projet. [A-CALC]

**Vérifié.** Une correction appelle `_finish → recalculate`; une décision appelle
`after_review_change`; une révision passe par `decide(DRAFT)`. Le recalcul met à
jour les clés sources et cibles, puis les `AccountingProject` **déjà préparés**
des projets touchés. Il ne prépare pas d'office tous les projets absents et est
suspendu pendant les auto-validations d'import. `prepare_campaign` intervient
en fin d'import ; les vues de cadrage lisent les agrégats matérialisés. [B-FINISH]
[B-RECALC] [B-HOOK] [A-CALC] [A-VIEW]

**Déduction — correction Envoyé SAGE.** Avant confirmation, elle est bien visible
dans la référence de la ligne, mais ne s'ajoute pas au total Atlas retenu projet.
Après confirmation actuelle, le cadrage prend le montant de confirmation Sage ;
il ne lit pas directement la correction Envoyé pour ce poste. Réutiliser les
services entraîne déjà ces recalculs ; faire compter une correction non confirmée
dans le cadrage nécessiterait de modifier la règle, pas seulement le cache.

### 8.3 Mailles, matérialisations et coût

| Maille | Calcul / actualisation à préserver |
|---|---|
| Ligne | Référence retenue, version de correction, décision effective et fraîcheur |
| Pièce / clé composite | C, E, S, capacités, `current_data`, état et alertes |
| Groupe moteur | Répartition de ses lignes et total Sage ; sa frontière ne remplace pas celle d'un contrôle financier |
| Projet | Reconstruction `AccountingGroup` et `AccountingProject`, avec Sage exhaustif et résidus |
| Vue filtrée | `accounting_totals.filtered_totals` additionne les agrégats autorisés, avant pagination, avec sommes décimales exactes et signalement des absences |

Sources : [B-RECALC] [R-GROUP] [A-CALC] [A-SUM]. Il n'y a pas de cache de navigateur
à promouvoir en vérité comptable : les matérialisations doivent être recalculées
dans la transaction métier. **Point de performance vérifié :**
`collective_review_changes` consolide les hooks de décision, mais **ne diffère
pas `_finish` de `correct_inventory`**. Une boucle naïve de N corrections puis
N décisions peut donc relancer N cadrages de projet. Le traitement groupé des
corrections devra être étudié sans désactiver audit, fraîcheur et capacité. [B-HOOK] [B-FINISH]

## 9. Révision d'une ligne corrigée

**Vérifié.** `reopen_review` impose une validation existante, un motif, les droits,
versions et signature, puis appelle `decide(DRAFT)`. `apply_projection` enlève
les contributions de la ligne ; `prepare_review_change` annule un éventuel lien
actif et ses allocations. Aucun appel n'annule `AtlasAdjustment` : la correction
reste indépendante. Les autres lignes ne sont pas rouvertes par cette fonction.
[REV] [R-PROJ] [B-HOOK]

| Option future — aucun arbitrage effectué | Effets métier et techniques |
|---|---|
| Conserver la correction | Conforme au comportement actuel ; référence corrigée conservée pour la recherche suivante ; l'Envoyé révisé ne contribue plus aux confirmations |
| Annuler la correction avec la révision | Retour à la base source, nouvelle version de correction et audit d'annulation ; opération composée à rendre atomique ; invalide le contexte de validation et peut modifier des contrôles au-delà du seul lien |
| Demander explicitement à l'utilisateur | Clarifie l'intention ; nécessite un choix métier enregistré et testé dans la demande idempotente ; il faut définir son défaut et ce qui se passe si l'utilisateur ne choisit pas |

Une révision ne doit pas imposer l'annulation des décisions valides voisines.
Les dépendances ODG demandent toutefois un traitement de groupe spécifique,
distinct du collectif standard décrit ici. [R-GROUP] [ODG]

## 10. Conservation entre campagnes et imports résumables

### 10.1 Deux mécanismes complémentaires, pas une seule règle de report

**Vérifié.** `import_campaign` compare les sources et signatures, protège les
photographies historiques et invalide d'abord les bases locales de correction/lien
dans `LineReview`. Une validation ordinaire inchangée et courante peut être CARRIED.
Une base métier locale n'est pas rendue courante par cette seule comparaison.
Après initialisation des contrôles, `carry_business_actions` examine les actions
actives et propositions de reprise de la campagne précédente. [C-IMPORT] [C-CARRY]

Conditions vérifiées de la reprise métier automatique : sources Atlas strictement
identiques hors `display_bap`, identité projet/exercice/Id identique, politiques
`amount_field`/`tolerance`/`sage_exclusions` identiques ; témoin identique pour un
doublon ; auteur actif avec droits courants ; pour un lien, contenu Sage retrouvé
de façon univoque, version de correction cohérente, capacités et unicité admises.
Les services normaux réappliquent correction puis lien dans une transaction par
ligne. Échec : `CARRY_PENDING`, sans correction partiellement reprise. [C-CARRY]

**Nuance vérifiée :** une correction seule peut être reprise ; cela ne revalide
pas automatiquement une ancienne décision de revue. Un lien repris passe, lui,
par `confirm_inventory_link` et son miroir de décision. Les propositions non
résolues peuvent être propagées lorsque les sources restent présentes et sans
nouvelle action métier. Les annulations ne sont pas réactivées. [C-CARRY] [C-IMPORT]

### 10.2 Matrice des situations demandées

| Situation à N+1 | Comportement actuel vérifié / déduit | Risque ou arbitrage pour l'évolution |
|---|---|---|
| Montant et autres sources inchangés | Reprise de correction possible si toutes les conditions ci-dessus passent ; le lien nécessite aussi la même preuve Sage | Ne pas confondre reprise de correction et reprise de validation collective |
| Source devient égale à la cible corrigée | Les JSON Atlas diffèrent : CARRY_PENDING ; aucune reconnaissance spéciale « correction intégrée dans Atlas » | Éviter de réappliquer aveuglément une correction ancienne ; décider si et comment la déclarer absorbée |
| Source devient une autre valeur | Reprise suspendue ; la référence courante repart de la nouvelle source et la proposition de reprise reste consultable | Nouvelle confirmation nécessaire, sans écrasement silencieux de la source |
| Statut source Envoyé → Comptabilisé | Source changée ; plus de proposition Envoyé acceptée pour cette observation ; la nouvelle source relève de C et non de E | Éviter double comptage et reconduction d'une ancienne décision portant sur un autre statut |
| Sage absent, modifié ou ambigu | Pour un lien manuel, reprise empêchée par `sage_identity`, unicité, capacités ; pour une revue, contexte/preuves peuvent invalider sa signature | Une correction seule peut rester valable malgré un changement Sage : ce sont deux décisions distinctes |
| Ligne absente | `add_absences` crée une observation `present=False`, avec données source ; ne copie pas correction/lien dans cette observation | Ne pas interpréter l'absence comme une annulation métier ni une nouvelle validation |
| Ligne réapparaît après absence | `insert_inventory` peut marquer RETURNED ; `carry_business_actions` examine les sources **présentes de la campagne immédiatement précédente**, donc pas de récupération automatique de sa correction depuis l'observation absente | Déduction : une recherche dans un historique plus ancien serait une fonctionnalité nouvelle, à définir |

Sources : [C-INV] [C-ABS] [C-IMPORT] [C-CARRY]. L'historique ancien n'est pas effacé,
mais sa simple existence ne garantit ni réapplication ni proposition automatiquement
retrouvée après une absence.

### 10.3 Compatibilité des publications

**Vérifié — PostgreSQL.** Les inventaires de staging sont cachés et checkpointés.
La publication reprend `import_campaign` dans une transaction avec verrou de
tables `SHARE ROW EXCLUSIVE` sur les modèles reconciliation/projects ; les
projections métier ne sont pas publiées au fil des lots. Les contrôles de
propriétaire/annulation encadrent la publication et une campagne déjà publiée
ne doit pas être rejouée. [PUB-PG]

**Vérifié — SQLite sur disque.** Calcul sur copie privée, détection par révision,
écriture de résultats cachés par lots, puis transfert final des projections et
bascule de campagne sous transaction `BEGIN IMMEDIATE`. Les projections incluent
déjà corrections, liens, allocations et événements. Les triggers de la migration
0020 incrémentent la révision sur ces écritures métier. [PUB-SQLITE] [M-TRIGGER]

**Recommandation.** Garder les corrections futures dans les services et tables
protégés par ces protocoles ; vérifier les versions de la campagne courante sous
le verrou partagé avec l'import. Un nouveau stockage ou un chemin d'écriture
hors protocole nécessiterait de revoir triggers, projections transférées et
tests de publication ; sa compatibilité n'est pas automatique.

## 11. Impacts complémentaires

### Tableau de bord et compteurs

**Vérifié.** Le tableau de bord compte DRAFT/VALIDATED/REJECTED et les décisions
devenues périmées, dans la campagne et le portefeuille autorisés ; son taux est
`validated / total`, son attente `draft + stale`. Une correction invalidant une
revue peut donc faire passer une validation dans « périmé » sans changer son
état brut VALIDATED. Les compteurs ODG utilisent leurs contrôles et sources dédiés.
Les alertes financières en attente viennent de `ReviewControlContext` et
`has_pending`, les incomplets du masque matérialisé. [DASH] [INDEX] [I-VIEW]

### Exports et matrices de clôture

**Vérifié.** L'export XLSX de campagne filtre les décisions VALIDATED et actuelles,
lit `CampaignReview.decision.effective` et exporte notamment le statut métier et
« Total charges SAGE (€) ». Il exporte preuves/allocations et provenance, mais
n'a pas de colonne dédiée « montant Atlas corrigé » alimentée par
`AtlasAdjustment.amount`. Une correction sans reconfirmation exclut la décision
de cet export. L'export JSON administratif contient les tables, donc corrections
et historique, mais n'est pas un export fonctionnel de clôture. [EXPORT] [DB-EXPORT]

**Limite vérifiée de périmètre.** Aucun générateur explicitement désigné comme
« matrice de clôture » n'a été identifié dans les fichiers Python de l'application
et du moteur recherchés. Les classeurs du moteur sont produits séparément depuis
ses données d'entrée, sans lecture des corrections Django par l'exporteur consulté.
Le contrat réel des matrices en aval reste une **hypothèse à documenter** auprès
du métier, pas une garantie de prise en compte des nouvelles corrections. [ENGINE-EXPORT]

**Recommandation.** Définir les colonnes attendues et leur sémantique : Atlas source,
Atlas corrigé/retention, Sage affecté, statut source, statut retenu, campagne et
provenance. Ne pas remplacer sous le même intitulé un montant Sage par un montant
Atlas. Vérifier les consommateurs existants avant d'ajouter un format de sortie.

### Historique, droits et performances

**Vérifié.** Événements de correction et de validation sont distincts ; les
modifications de fraîcheur et les snapshots ne doivent pas être remplacés par
un simple changement visuel. Les droits sont appliqués par portefeuille aux
inventaires/revues/export, puis recontrôlés dans les services. Le collectif exige
la visibilité de tous ses membres. Les auteurs de reprises automatiques doivent
encore être actifs et autorisés. [B-LOCK] [R-GROUP] [C-CARRY] [EXPORT]

**Recommandation.** Précharger inventaires/corrections/écritures, consolider les
recalculs, conserver l'ordre de verrouillage campagne → groupe/ligne et limiter
les transactions aux données du groupe. Les appels unitaires métier restent
nécessaires pour certains contrôles/audits, mais leurs agrégations lourdes ne
doivent pas être répétées inutilement. Mesurer le coût sur pièces partagées et
groupes volumineux avant toute généralisation. [B-HOOK] [B-RECALC] [G-CALC]

### ODS et ODG

**Vérifié.** ODS utilise une identité projet/exercice/tiers/libellé et des gardes
particuliers ; la sélection manuelle d'inventaire peut produire une projection
ODS explicite. Le collectif humain standard refuse les stratégies ODS/ODG.
La cascade ODG ne concerne que les sources Comptabilisé ODG, sous politique
compatible ; elle protège les lignes déjà touchées par une action humaine.
Une action humaine sur un groupe ODG peut libérer **le groupe entier** et
réindexer sources/écritures avant recalcul, sans réactivation implicite.
Il ne faut pas transposer la révision indépendante d'une ligne standard à cette
cascade sans étudier cette dépendance. [B-CALC] [R-GROUP] [ODG] [ODG-CONTRACT]

## 12. Cas pratiques A à E

**Hypothèses communes de lecture :** montants EUR, sources présentes Envoyé SAGE,
pièces standard, preuves Sage complètes, ni autre Comptabilisé ni réservation
concurrente dans les exemples chiffrés. « Atlas initial » désigne ici la référence
de `source_amount` annoncée dans le cas. Si Atlas possède déjà pièce/date et une
charge Sage différente, cette fonction peut choisir cette charge plutôt que le
montant projet : il faut d'abord vérifier les colonnes réelles. Les résultats
ci-dessous sont des **déductions du code**, pas de nouvelles exécutions.

### A — 2 200 source, 2 000 Sage, cible 2 000

**Actuel.** La simulation ne persiste rien et bloque la soumission tant qu'elle
diffère du montant courant. Le collectif sans correction enregistrée refuse
l'écart individuel de 200. L'individuel peut, sous ses autres contrôles,
accepter une décision Sage à 2 000 sans créer une correction Atlas ; la référence
de ligne reste alors 2 200, tandis que E et le cadrage utilisent 2 000. [UI] [R-DEC] [R-GROUP]

Le parcours d'inventaire existant peut déjà enregistrer une correction cible
2 000 puis confirmer le lien. Avant confirmation, E=0 ; après confirmation valide,
E=2 000, C=0, S=2 000, écart consolidé=0. L'initial reste 2 200. [B-CORR] [B-LINK] [CONSOL]

**Cible envisageable.** Une opération explicite « corriger à 2 000 et valider »
persisterait correction et décision ensemble, sans modifier la source ni inférer
une variation à reconduire. Aucun succès de correction seul en cas d'échec du lien.

### B — 26 161 / 140 Atlas, 25 461 / 840 Sage

**Actuel.** L'égalité des totaux 26 301 ne rend pas les affectations collectives
valides : les écarts individuels de −700/+700 sont bloquants. L'alignement frontend
produit des références proposées 25 461 et 840 et des écarts simulés nuls, mais
reste non enregistrable. Des corrections cibles peuvent être enregistrées par
les services existants avant une nouvelle validation, avec nouvelles versions.
Un appel extérieur séparé par ligne ne garantit pas à lui seul un résultat
collectif tout-ou-rien. [UI] [R-GROUP] [B-CORR]

**Cible envisageable.** Deux corrections explicites et deux décisions dans une
transaction commune : initial 26 301 inchangé, références corrigées 25 461/840,
E=26 301 après validation, pas de répartition automatique des 700 entre lignes.

### C — total source 10 200, Sage et cibles 10 000

**Actuel.** Modifier localement les montants change le total simulé, pas les
agrégats. Les corrections seules ne créent pas E. Après corrections et
confirmations valides via les parcours existants, E peut atteindre 10 000 ;
Atlas initial reste 10 200 et le cadrage peut retenir 10 000 face à Sage 10 000.
La seule connaissance des totaux ne suffit pas à démontrer la validité des
affectations individuelles ou la répartition des corrections. [R-GROUP] [A-CALC]

**Cible envisageable.** Demander les cibles par ligne et une justification selon
la politique à arbitrer ; contrôler les nouvelles bases et leur total. Ne pas
exiger artificiellement que les corrections se compensent, ni répartir les 200
sans décision explicite.

### D — N : source 2 200 corrigée 2 000 ; N+1 : source 2 000

**Actuel.** Le nouvel import observe un changement Atlas et ne réapplique pas
automatiquement la correction : proposition CARRY_PENDING. La référence source
est déjà 2 000 ; cela n'écrit pas un historique « correction absorbée ».
Un ancien lien n'est pas reconduit automatiquement au titre d'une stricte identité
des sources, même si sa preuve Sage vaut toujours 2 000. Une éventuelle nouvelle
auto-validation relève de ses propres gardes, pas d'une absorption de correction
démontrée par `business_carry`. [C-CARRY] [C-IMPORT]

**Cibles envisageables, à arbitrer :** reconnaître explicitement la correction
comme intégrée et garder sa provenance ; ou maintenir une reconfirmation.
Comparer uniquement le nouveau montant à la cible serait insuffisant : il faut
aussi contrôler identité, statut, autres champs et preuves Sage. Comme il s'agit
d'un montant cible, la correction n'est pas « −200 à appliquer une seconde fois » ;
le risque de double application apparaît surtout si une future implémentation
introduit une variation au lieu de réutiliser cette cible.

### E — révision d'une ligne corrigée après validation collective

**Actuel.** Le collectif ne crée pas lui-même la correction ; le cas suppose donc
une correction préexistante enregistrée par l'inventaire, ou la future orchestration.
La révision rouvre une seule ligne, libère sa réservation et laisse sa correction
active ; les autres validations restent en place. Le rejeu de l'ancienne demande
collective est refusé. [REV] [B-HOOK] [R-GROUP]

**Exemple déduit à partir de B :** si la ligne à 25 461 est révisée, E passe de
26 301 à 840, S reste 26 301 et l'écart consolidé devient −25 461. La référence
Atlas corrigée de la ligne révisée reste pourtant 25 461. La synthèse des références
du groupe peut donc toujours être équilibrée, alors que les confirmations et le
cadrage ne le sont plus. Cette différence doit rester visible.

**Cibles envisageables :** les trois options de la section 9, sans annuler les
décisions voisines ni supprimer les événements antérieurs. Aucun choix n'est fait
automatiquement par cet audit.

## 13. Stratégies architecturales envisageables

| Critère | A — correction séparée puis validation | B — orchestration atomique des services de revue | C — orchestration autour des liens d'inventaire |
|---|---|---|---|
| Réemploi | `correct_inventory`, puis validation existante | Correction, validateurs/plans, `decide`, principe de `confirm_workflow` | Correction + `confirm_inventory_link`, précédent incomplets |
| Modèle de correction | `AtlasAdjustment` existant | Identique | Identique |
| Champs/migration pour la cible à 2 décimales | Aucun démontré nécessaire | Aucun démontré nécessaire | Aucun démontré nécessaire |
| Atomicité correction/affectation | Non entre deux requêtes ; correction peut rester sans validation | Oui, transaction commune et demande idempotente complète | Oui, transaction commune autour correction/lien |
| Services à faire évoluer | Branchement UX, rafraîchissement du contexte après correction | Nouveau service d'orchestration, contrat de demande et préparation réutilisable ; finalisation groupée des corrections à étudier | Généralisation contrôlée du workflow et adaptation de l'écran moteur vers les entrées d'inventaire |
| Agrégations | Hooks actuels ; pas de changement de formule par défaut | Hooks consolidés, audit préservé ; garder C/E/S et périmètre du cadrage | Projection `business_inputs` déjà prévue, retrait des anciennes contributions |
| Reprise entre campagnes | Correction et décision de revue suivent leurs mécanismes distincts | Même point ; préciser la politique de reprise des décisions corrigées | Reprise correction/lien déjà codée ensemble, sous conditions strictes |
| Avantages | Évolution limitée ; préserve l'indépendance actuelle | Cohérente avec l'UX collective ; tout-ou-rien ; mêmes preuves moteur et révisions | Réemploi fort du parcours incomplets et de la reprise des liens |
| Inconvénients | Ne satisfait pas la promesse « corriger et valider ensemble » | Gestion délicate des versions, des no-op, des corrections antérieures et du coût des hooks | Change la voie de réservation/provenance ; recherche limitée à 100 entrées par sélection et règles de liens ; intégration aux candidats moteur à vérifier |
| Risque de régression | Modéré : attente UX et fraîcheur | Significatif mais circonscrit à l'orchestration ; concurrence, audit et recalcul à tester | Significatif : double réservation, historique, export et ODS/ODG |
| Complexité relative | Faible à moyenne | Moyenne à élevée | Moyenne à élevée selon compatibilité des candidats/inventaires |

Cette comparaison est une **recommandation d'architecture**, pas l'annonce de
services déjà disponibles. Références de réemploi : [B-CORR] [R-DEC] [R-GROUP]
[I-WORK] [B-LINK] [C-CARRY].

### Recommandation argumentée

**Privilégier B** si l'objectif retenu est bien « corriger et valider ce groupe
en une seule opération ». Elle conserve la granularité actuelle et la provenance
moteur des affectations, en réemployant la correction existante plutôt qu'en
créant un montant corrigé supplémentaire. Le précédent incomplets apporte une
solution déjà lisible au problème de l'idempotence d'une opération composée.

Déroulement proposé, non implémenté :

1. Recevoir cibles explicites, motifs, commentaires, versions initiales,
   affectations et identifiant d'opération ; aucune confiance dans les totaux du navigateur.
2. Verrouiller le périmètre commun avec l'import ; vérifier la demande initiale
   et les décisions protégées avant toute correction.
3. Valider toutes les corrections et sélections avec les règles existantes ;
   traiter explicitement les corrections déjà présentes et les propositions inchangées.
4. Appliquer les changements autorisés et établir le nouveau plan interne sans
   neutraliser les contrôles de conflit initial.
5. Enregistrer les décisions et réservations individuelles ; finaliser audit,
   snapshots, index et recalculs une fois par périmètre utile ; vérifier la capacité finale.
6. Commit commun ou rollback de toutes les nouvelles corrections/décisions.
   Le rejeu doit reconnaître l'opération complète et ne pas doubler les audits.

**Migrations : conclusion conditionnelle.** Aucun besoin structurel nouveau n'est
établi pour les montants cibles au centime, motifs, auteurs et historique.
Une migration pourrait devenir nécessaire pour changer la précision des montants,
introduire une opération groupée durable distincte des JSON d'événements ou
conserver des brouillons. Ces besoins ne doivent pas être présumés avant arbitrage.
Le format existant possède déjà des UUID d'actions et une empreinte collective,
mais leurs règles de rejeu doivent être composées, pas simplement juxtaposées.

## 14. Arbitrages métier et techniques restant nécessaires

| Question | Pourquoi une décision explicite est nécessaire |
|---|---|
| La correction Atlas doit-elle rester une action indépendante ou être obligatoirement liée à une validation ? | Change le sort d'une correction lorsque le rapprochement échoue ou est révisé |
| Conserver, annuler ou demander le sort de la correction lors d'une révision ? | Le comportement actuel la conserve ; aucune nouvelle option ne peut être déduite de l'alignement Sage |
| Autoriser la reprise automatique des décisions de revue corrigées lorsque les sources sont identiques ? | La reprise actuelle des bases locales et celle des liens ne sont pas équivalentes |
| Reconnaître qu'une correction est intégrée dans une nouvelle source Atlas ? | Aujourd'hui CARRY_PENDING ; définir preuves, provenance et statut de l'ancienne correction |
| Quel commentaire/motif pour chaque correction, y compris un alignement groupé ? | Le service générique est plus permissif que le workflow incomplets sur ce point |
| Conserver le signe, autoriser zéro, traiter DUPLICATE séparément ? | Les règles actuelles distinguent déjà ces cas ; une égalité de montant ne vaut pas exclusion |
| Quelle précision de persistance et quelles tolérances cumulées ? | Sage à neuf décimales, correction/contribution au centime, tolérances de matching et égalité exacte de correction différentes |
| Quelle définition de « Atlas retenu » dans chaque écran/export ? | Référence de ligne, confirmation et cadrage projet ne sont pas une même somme |
| Faut-il modifier les formules de clôture ou seulement mieux exporter leurs bases ? | Les consommateurs de matrices aval ne sont pas identifiés dans ce dépôt |
| Quel sort après disparition/réapparition, changement de statut ou perte des droits de l'auteur ? | La reprise actuelle est bornée à la campagne précédente et aux sources compatibles |
| Inclure ODS/ODG dans le nouveau périmètre ? | Le collectif standard les exclut et une intervention ODG peut libérer tout un groupe |

## 15. Plan prévisionnel de tests et non-régression

Ces tests sont un **plan**, pas du code ajouté ou exécuté pendant l'audit.

| Axe | Vérifications attendues |
|---|---|
| Sources et modèle | JSON Atlas/Sage inchangés ; cible et initial distincts ; aucune variation appliquée deux fois ; migration absente si aucun nouveau besoin |
| Référence source | Comptabilisé selon `amount_field`, Envoyé ordinaire et avec preuve locale, montant absent, zéro, politique historique |
| Incomplets | Repli de revue distinct de l'initial ; correction déjà active ; lien courant/périmé ; commentaire requis ; défauts de pièce/date conservés |
| Validation individuelle | Avec/sans correction active ; égalité exacte du hook ; cas A ; comparaison avec le comportement historique sans correction |
| Validation collective | Cas B/C ; total inchangé ou modifié ; plusieurs écritures par ligne ; décisions antérieures fixes ; total de groupe et tolérances individuels |
| Transaction | Échec de la 2e correction, 2e décision, audit, snapshot, recalcul ou capacité finale : aucune modification nouvelle partielle |
| Concurrence PostgreSQL | Deux validations, deux corrections, correction contre révision, validation contre import, même écriture revendiquée par deux lignes |
| Idempotence | Rejeu exact ; UUID réutilisé avec autre montant/motif/sélection ; correction no-op ; rejeu après révision ; absence de double événement |
| Précision et signes | Décimales françaises ; source Sage à neuf décimales ; sommes tolérées mais non égales ; montants négatifs, zéro, changement de signe, charges/avoirs mixtes |
| Contrôles globaux | C/E/S, statut source/retained différents, une seule réservation, correction seule sans E, invalidation des anciennes confirmations |
| Cadrage | Initial conservé, Atlas retenu confirmé, Sage exhaustif et exclusions ; centime accepté dans le contrôle mais non nul au cadrage ; résidu Comptabilisé |
| Révision | Cas E avec chacune des politiques retenues ; correction et validation auditées ; voisins préservés ; montants libérés une seule fois |
| Campagnes | Sources identiques, cible intégrée à la source, autre valeur, Envoyé → Comptabilisé, Sage modifié/collision, absence/réapparition, droits retirés |
| Import résumable | Arrêt avant publication ; correction concurrente pendant staging ; rollback publication ; révision SQLite détectée ; aucune campagne cachée visible |
| Exports et clôture | Snapshot historique stable ; décision périmée exclue ; colonne Atlas corrigé éventuelle distincte du Sage ; matrices aval conformes au contrat décidé |
| ODS/ODG | Clés composites, sélection explicite, groupe ODG protégé/libéré, absence de réactivation automatique après intervention humaine |
| Droits | Portefeuille par ligne, projet/exercice/campagne des écritures, campagne close, comptes inactifs, export administratif distinct |
| Performances | 1/30/120/plusieurs centaines de lignes ; même pièce et plusieurs pièces ; nombre de recalculs borné ; durée de verrou et lectures sans N+1 inutiles |

**Couverture existante consultée :**

- `test_incomplete_workflow.py` : `test_atomic_confirmation_and_identical_retry_preserve_source_and_audit`
  (ligne 99), `test_failure_after_correction_rolls_back_amount_version_controls_and_audit`
  (129), `test_stale_version_invalid_draft_and_scope_are_rejected_without_writes` (151).
- `test_incomplete_concurrency.py` : `test_integrated_correction_is_rolled_back_for_the_losing_confirmation` (65).
- `test_business.py` : précision/signe (196), invalidation export (456), correction
  non réactivée en AUTO (497), reprise identique (524), Atlas changé (536), annulations
  non reprises (551), droits (573), rejeu (582), Sage changé/collision (593/609),
  correction et lien repris ensemble (624), rollback de reprise (637).
- `test_accounting.py` : confirmation comptée une seule fois (52), correction/
  doublon/annulation (80), annulation de lien (125), compensation des écarts locaux (155).
- `test_group_review.py` : tests de rejeu, rollback, groupes partiels, correction
  retenue, révision, conservation et concurrence ; `test_review_workspace.py`
  vérifie que les simulations ne créent pas de correction effective.

Ces fichiers sont des points de départ de la future recette, pas la preuve que
toutes les combinaisons envisagées ci-dessus sont déjà couvertes.

## 16. Références de code

Les liens indiquent le début de la classe ou fonction ; les numéros correspondent
à la révision auditée. Préfixe applicatif : `app-suivi-reconciliation/`.

| Référence | Fichier, classe/fonction et ligne |
|---|---|
| [M-SRC] | `reconciliation/models.py` : `ReconciliationTransaction` 23, champs 35/73/85/100, propriétés 128–192 |
| [M-GROUP] | `reconciliation/models.py` : `ReviewGroup` 219 |
| [M-REV] | `reconciliation/models.py` : `LineReview` 233, `ReviewEvent` 270 |
| [M-INV] | `reconciliation/models.py` : `CampaignInventory` 365, `CampaignGroup` 396, `CampaignReview` 409 |
| [M-CONTRIB] | `reconciliation/models.py` : `MultipleControl` 444, `ControlContribution` 478 |
| [M-SAGE] | `reconciliation/models.py` : `CampaignSageEntry` 500 |
| [M-GLOBAL] | `reconciliation/models.py` : `CampaignGlobalControl` 531 et `save` 554 |
| [M-CORR] | `reconciliation/models.py` : `AtlasAdjustment` 605 |
| [M-LINK] | `reconciliation/models.py` : `ManualReconciliation` 627, `ManualAllocation` 644 |
| [M-AUDIT] | `reconciliation/models.py` : `CampaignAction` 661, `Campaign` 291, `ImportRevision` 494 |
| [M-ACCOUNT] | `reconciliation/accounting_models.py` : `AccountingProject` 6, `AccountingGroup` 29 |
| [B-BASE] | `reconciliation/business.py` : `source_amount` 24, `retained_amount` 40, `contribution_is_current` 69 |
| [B-LOCK] | `reconciliation/business.py` : `_locked_inventory` 159, `_request` 178 |
| [B-SNAPSHOT] | `reconciliation/business.py` : `_snapshot` 200, `manual_link_snapshot` 226 |
| [B-CORR] | `reconciliation/business.py` : `validate_adjustment` 261, `correct_inventory` 285 |
| [B-FINISH] | `reconciliation/business.py` : `_finish` 244 |
| [B-RECALC] | `reconciliation/business.py` : `affected_keys` 101, `recalculate` 114 |
| [B-LINK] | `reconciliation/business.py` : `selection_summary` 368, `_mirror_link` 414, `_assert_capacity` 452, `confirm_inventory_link` 470, `cancel_inventory_link` 537 |
| [B-HOOK] | `reconciliation/business.py` : `prepare_review_change` 561, `collective_review_changes` 598, `after_review_change` 636 |
| [B-CALC] | `reconciliation/business_calculation.py` : `business_inputs` 13 |
| [I-REF] | `reconciliation/incomplete_accounting.py` : `missing_mask` 14, `comparison_amount` 40, `current_manual_link` 57 |
| [I-WORK] | `reconciliation/incomplete_workflow.py` : `workflow_summary` 22, `confirm_workflow` 49 |
| [I-VIEW] | `reconciliation/incomplete_views.py` : `incomplete_rows` 21 |
| [FORMS] | `reconciliation/business_forms.py` : `AdjustmentForm` 23, `IncompleteWorkflowForm` 56 |
| [R-EFF] | `reconciliation/review.py` : `FIELDS` 16, `source_snapshot` 23, `effective` 96 |
| [R-DEC] | `reconciliation/review.py` : `decide` 115 |
| [R-PROJ] | `reconciliation/multiple_review.py` : `selection_values` 195, `allocation_plan` 249, `diagnose_plan` 331, `apply_projection` 387 |
| [R-GROUP] | `reconciliation/group_review.py` : `_basis` 49, `_reference_amounts` 94, `prepare_group` 132, `confirm_group` 261 |
| [REV] | `reconciliation/revision.py` : `reopen_review` 26 |
| [G-CALC] | `reconciliation/global_control.py` : `campaign_controls` 17, `initialize_controls` 160 |
| [G-VIEW] | `reconciliation/global_views.py` : `global_controls_for` 16 |
| [CONSOL] | `reconciliation_contract/sage_inventory.py` : `consolidate` 107, filtres 173, sommes 199, résultat 209 |
| [A-CALC] | `reconciliation/accounting.py` : `accounting_state` 19, `refresh_project` 36, calculs 109–272, `prepare_campaign` 276 |
| [A-SCOPE] | `reconciliation/accounting_scope.py` : `sage_scope` 62, `restore_unprojected` 115 |
| [A-SUM] | `reconciliation/accounting_totals.py` : `filtered_totals` 58 |
| [A-VIEW] | `reconciliation/accounting_views.py` : `accounting_list` 64, `accounting_detail` 108 |
| [C-INV] | `reconciliation/campaigns.py` : `normalize_inventory` 104, `insert_inventory` 179 |
| [C-PROJ] | `reconciliation/review_import.py` : `upsert_group` 18 |
| [C-SNAP] | `reconciliation/campaigns.py` : `decision_record` 273, `save_decision_snapshot` 308 |
| [C-ABS] | `reconciliation/campaigns.py` : `add_absences` 379 |
| [C-IMPORT] | `reconciliation/campaigns.py` : `import_campaign` 421, reprise 730–825, finalisation 875–917 |
| [C-CARRY] | `reconciliation/business_carry.py` : `sage_identity` 16, `duplicate_witnesses` 27, `carry_business_actions` 40 |
| [PUB-PG] | `imports_app/resumable.py` : `publication_lock` 271, `staged_postgres_import` 291, publication 363 |
| [PUB-SQLITE] | `imports_app/sqlite_staging.py` : tables projetées 29, `write_batch` 90, `make_snapshot` 131, `stage_and_publish` 209 |
| [M-TRIGGER] | `reconciliation/migrations/0020_lot2_business_actions.py` : `install_business_revision` 18 |
| [INDEX] | `reconciliation/control_index.py` : `context_values` 25, `refresh_pending` 32, `sync_review` 47 |
| [DASH] | `dashboard/views.py` : `index` 18, compteurs 54–66 |
| [EXPORT] | `reconciliation/campaign_views.py` : `campaign_export` 201 ; `review_views.py` : `conservation_export` 395 |
| [DB-EXPORT] | `reconciliation/database_export.py` : `json_chunks` 24, `database_export` 51 |
| [ENGINE-EXPORT] | `reconciliation/exporters/excel.py` : `export_reconciliation` 126, moteur indépendant de Django |
| [LEGACY] | `reconciliation/services.py` : `apply_correction` 45, `cancel_correction` 90 |
| [ODG] | `reconciliation/odg.py` : `apply_odg_cascade` 25, `release_groups` 153 |
| [ODG-CONTRACT] | `reconciliation_contract/odg.py` : `group_result` 162 |
| [TOL] | `reconciliation_contract/matching_policy.py` : `rule_tolerance` 14 |
| [UI] | `reconciliation/review_workspace.py` : `workspace_context` 9 ; `static/js/review-workspace.js` : garde de simulation ; `templates/components/atlas_simulation.html` et `group_review_panel.html` : champs sans `name` |

[M-SRC]: ../app-suivi-reconciliation/reconciliation/models.py#L23
[M-GROUP]: ../app-suivi-reconciliation/reconciliation/models.py#L219
[M-REV]: ../app-suivi-reconciliation/reconciliation/models.py#L233
[M-INV]: ../app-suivi-reconciliation/reconciliation/models.py#L365
[M-CONTRIB]: ../app-suivi-reconciliation/reconciliation/models.py#L478
[M-SAGE]: ../app-suivi-reconciliation/reconciliation/models.py#L500
[M-GLOBAL]: ../app-suivi-reconciliation/reconciliation/models.py#L531
[M-CORR]: ../app-suivi-reconciliation/reconciliation/models.py#L605
[M-LINK]: ../app-suivi-reconciliation/reconciliation/models.py#L627
[M-AUDIT]: ../app-suivi-reconciliation/reconciliation/models.py#L661
[M-ACCOUNT]: ../app-suivi-reconciliation/reconciliation/accounting_models.py#L6
[B-BASE]: ../app-suivi-reconciliation/reconciliation/business.py#L24
[B-LOCK]: ../app-suivi-reconciliation/reconciliation/business.py#L159
[B-SNAPSHOT]: ../app-suivi-reconciliation/reconciliation/business.py#L200
[B-CORR]: ../app-suivi-reconciliation/reconciliation/business.py#L261
[B-FINISH]: ../app-suivi-reconciliation/reconciliation/business.py#L244
[B-RECALC]: ../app-suivi-reconciliation/reconciliation/business.py#L114
[B-LINK]: ../app-suivi-reconciliation/reconciliation/business.py#L368
[B-HOOK]: ../app-suivi-reconciliation/reconciliation/business.py#L561
[B-CALC]: ../app-suivi-reconciliation/reconciliation/business_calculation.py#L13
[I-REF]: ../app-suivi-reconciliation/reconciliation/incomplete_accounting.py#L14
[I-WORK]: ../app-suivi-reconciliation/reconciliation/incomplete_workflow.py#L49
[I-VIEW]: ../app-suivi-reconciliation/reconciliation/incomplete_views.py#L21
[FORMS]: ../app-suivi-reconciliation/reconciliation/business_forms.py#L23
[R-EFF]: ../app-suivi-reconciliation/reconciliation/review.py#L96
[R-DEC]: ../app-suivi-reconciliation/reconciliation/review.py#L115
[R-PROJ]: ../app-suivi-reconciliation/reconciliation/multiple_review.py#L249
[R-GROUP]: ../app-suivi-reconciliation/reconciliation/group_review.py#L261
[REV]: ../app-suivi-reconciliation/reconciliation/revision.py#L26
[G-CALC]: ../app-suivi-reconciliation/reconciliation/global_control.py#L17
[G-VIEW]: ../app-suivi-reconciliation/reconciliation/global_views.py#L16
[CONSOL]: ../reconciliation_contract/sage_inventory.py#L107
[A-CALC]: ../app-suivi-reconciliation/reconciliation/accounting.py#L36
[A-SCOPE]: ../app-suivi-reconciliation/reconciliation/accounting_scope.py#L62
[A-SUM]: ../app-suivi-reconciliation/reconciliation/accounting_totals.py#L58
[A-VIEW]: ../app-suivi-reconciliation/reconciliation/accounting_views.py#L64
[C-INV]: ../app-suivi-reconciliation/reconciliation/campaigns.py#L179
[C-PROJ]: ../app-suivi-reconciliation/reconciliation/review_import.py#L18
[C-SNAP]: ../app-suivi-reconciliation/reconciliation/campaigns.py#L273
[C-ABS]: ../app-suivi-reconciliation/reconciliation/campaigns.py#L379
[C-IMPORT]: ../app-suivi-reconciliation/reconciliation/campaigns.py#L421
[C-CARRY]: ../app-suivi-reconciliation/reconciliation/business_carry.py#L40
[PUB-PG]: ../app-suivi-reconciliation/imports_app/resumable.py#L271
[PUB-SQLITE]: ../app-suivi-reconciliation/imports_app/sqlite_staging.py#L209
[M-TRIGGER]: ../app-suivi-reconciliation/reconciliation/migrations/0020_lot2_business_actions.py#L18
[INDEX]: ../app-suivi-reconciliation/reconciliation/control_index.py#L25
[DASH]: ../app-suivi-reconciliation/dashboard/views.py#L18
[EXPORT]: ../app-suivi-reconciliation/reconciliation/campaign_views.py#L201
[DB-EXPORT]: ../app-suivi-reconciliation/reconciliation/database_export.py#L24
[ENGINE-EXPORT]: ../reconciliation/exporters/excel.py#L126
[LEGACY]: ../app-suivi-reconciliation/reconciliation/services.py#L45
[ODG]: ../app-suivi-reconciliation/reconciliation/odg.py#L25
[ODG-CONTRACT]: ../reconciliation_contract/odg.py#L162
[TOL]: ../reconciliation_contract/matching_policy.py#L14
[UI]: ../app-suivi-reconciliation/reconciliation/review_workspace.py#L9
