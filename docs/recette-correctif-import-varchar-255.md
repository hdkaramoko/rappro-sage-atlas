# Recette du correctif d'import varchar(255)

22 décembre 2026. Implémentation et vérifications locales ; aucun déploiement
ni accès à une base DEV/PREPROD/PROD distante pendant cette mission.

## Cause racine

L'audit complet du fichier `data/outputs/campagne_test_22122026_1.jsonl` identifie
**un seul dépassement** dans les destinations varchar examinées :

| Élément | Valeur |
|---|---|
| Table | `reconciliation_reconciliationtransaction` |
| Colonne | `budget_line_code` |
| Champ JSONL | `proposal.atlas[].Code ligne budgétaire` |
| Ligne physique JSONL, base 1 | **1 074 669** |
| Offset du début de cette ligne | **1 322 552 725 octets** |
| Projet | `23SAN0C279` |
| Id Atlas | `1959959` |
| Clé métier construite | `23SAN0C279::2026::1959959` |
| Longueur observée / limite | **313 / 255 caractères** |

La valeur commence par `[A.1.1.2] Activity 1.1.2.` et contient la description
développée d'une activité budgétaire, des retours de ligne et des séquences
source `_x000d_`. Ce n'est pas une concaténation de clés réalisée lors de la
publication. Le générateur conserve cette colonne ; aucune règle ne justifie
d'en extraire arbitrairement le seul préfixe ou d'en supprimer les caractères.
Le contenu intégral est donc conservé, sans correction de montants ou de statuts.

Le modèle et la migration `0019_widen_budget_line_fields` fixaient explicitement
ce champ à 255 caractères. Le staging conserve les champs descriptifs dans du
JSON et ne crée pas encore la transaction de travail. C'est
`ProposalBatch.load` → `_parse_new` → `ReconciliationTransaction.bulk_create`
qui projette ce texte dans le varchar à la publication. Le chemin d'upsert
individuel utilise le même champ. Les insertions ORM ne déclenchent pas
automatiquement `full_clean`, et les lots ne contrôlaient pas cette projection.

Le défaut est reproduit sur PostgreSQL avec le schéma précédent, puis résolu
par la migration réelle. **L'attribution à la base DEV distante est fortement
étayée par cette reproduction et l'unique dépassement du fichier, mais son
schéma et sa trace SQL n'ont pas été consultés directement.** La commande de
contrôle fournie ci-dessous permet de vérifier les divergences au déploiement.
L'ancien incident d'espace disque est distinct : agrandir le PVC ne change pas
la contrainte varchar.

## Audit exhaustif en streaming

Outil : `tools/audit_jsonl_lengths.py`. Lecture ligne par ligne, mémoire limitée
à l'enregistrement courant, compteurs par champ et cinq exemples maximum par
destination. Aucune réécriture du JSONL, aucun chargement global en mémoire.

Le script examine les champs texte destinés aux modèles des campagnes,
départements, historiques BAP, inventaires SAGE, plans ODG, contrôles et
projections de propositions. Il contrôle aussi les alias construits `label`,
`reference`, `atlas_status_source`, les clés métier et les codes `Project`.
Les textes restant exclusivement en JSON ou dans des `TextField` ne sont pas
assimilés à des varchar(255).

| Enregistrements | Nombre |
|---|---:|
| En-tête | 1 |
| Inventaire Atlas | 421 018 |
| Historique BAP | 38 889 |
| Inventaire SAGE | 606 468 |
| Plans ODG | 985 |
| Propositions | 15 881 |
| Contrôles | 354 278 |
| Marqueur final | 1 |
| **Total** | **1 437 521** |

Taille : **1 915 169 713 octets**, exactement l'offset indiqué dans l'incident.
Le fichier comprend donc un en-tête puis 1 437 520 autres enregistrements,
cohérents avec les compteurs communiqués.

SHA-256 :
`0a129b17aad5e69e7ef3af95471844fbeaadca0a32f6c8aa7d2360d1f7b4ba2c`.

Deux passages d'audit en lecture seule ont la même empreinte ; le second
complète les contrôles de destinations et enregistre l'offset de l'exemple.
Le passage final prend **24,65 s**. Aucun rapprochement ni génération de campagne.

| Destination | Limite avant | Maximum observé | Occurrences contrôlées | Dépassements |
|---|---:|---:|---:|---:|
| `budget_line_code` | 255 | 313 | 17 632 | **1** |
| `label`, alias de Libellé ATLAS | 255 | 42 | 17 632 | 0 |
| `atlas_label` | 500 | 42 | 17 632 | 0 |
| `reference`, alias de Id | 100 | 7 | 17 632 | 0 |
| `Project.code` | 50 | 15 | 1 045 278 | 0 |
| `CampaignBapHistory.bap_created_by` | 255 | 42 | 38 889 | 0 |

Les occurrences sont des passages de champs, pas un nombre d'identités uniques.
Le bilan de **tous** les champs contrôlés, maxima, occurrences et exemples est
conservé dans `docs/audit-import-varchar-255-mesures.json`. Ce bilan utilise les
limites du modèle avant migration ; relancer l'outil après correction considère
le code budgétaire comme un texte non borné.

## Correction retenue et fichiers

**Aucun fichier `_corrige.jsonl` n'est créé : la donnée est conservée et c'est
le schéma restrictif qui doit être corrigé.** Cela évite de changer l'empreinte,
les signatures, les offsets, le contenu des lots déjà validés et leur association
au job. Identifiants, montants, statuts et rapprochements sont inchangés.

- `reconciliation/models.py` : `budget_line_code` devient un `TextField`, comme
  son libellé. Ce champ n'a ni index, ni contrainte d'unicité, ni clé étrangère ;
  les clés métier et les identifiants restent inchangés.
- Migration **`0043_budget_line_code_text`**, après `0042` : élargissement vers
  `text`, sans transformation des valeurs. Les protections de révision SQLite
  sont réinstallées après l'éventuelle reconstruction de table, dans les deux
  sens, comme dans les migrations existantes. PostgreSQL conserve ses mécanismes.
- `imports_app/services.py` : `_parse_new` valide les longueurs des destinations
  réelles du modèle, **y compris les alias construits**, avant écriture. Les
  erreurs indiquent ligne, champ, maximum, longueur et Id limité, sans libellé.
- `imports_app/resumable.py` : les propositions sont également vérifiées pendant
  la validation de chaque lot, avant le checkpoint du lot et la publication.
  Protocole, empreintes, identité du staging et règles de reprise inchangés.
- `reconciliation_contract/projection_lengths.py` et `exporters/review.py` :
  garde de compatibilité des colonnes bornées à l'émission des propositions,
  sans modifier les données ni le contrat JSONL. Un échec laisse la sortie
  précédente intacte et annule le temporaire. Le code budgétaire n'est pas limité.
- `reconciliation/management/commands/check_import_schema.py` : comparaison
  **en lecture seule** des colonnes texte PostgreSQL aux modèles chargés,
  avec identification des divergences de table/colonne/type/longueur.
- `imports_app/test_projection_lengths.py` et `tests/test_projection_lengths.py` :
  tests ciblés, décrits ci-dessous.
- `tools/audit_jsonl_lengths.py` : audit réutilisable, sans Django ni SQL.

## Tests réellement exécutés

### PostgreSQL local isolé

La base de test est créée puis détruite dans le conteneur local
`equinoxe-history-conflict-test`, avec `config.import_test_settings` ; aucune
base applicative existante n'est modifiée.

Trois tests ciblés : **succès en 1,553 s**, hors création du schéma :

1. Code budgétaire de 313 caractères conservé ; libellé de 255 accepté et de
   256 refusé avec un message exploitable, sans exposer son contenu.
2. Application du schéma réel `0042`, import de deux lignes synthétiques avec
   code de 313 caractères : staging complet, puis erreur PostgreSQL
   `character varying(255)` pendant la publication. Vérification du rollback :
   aucune campagne publiée et aucune transaction de travail créée.
   Application de la vraie migration `0043`, contrôle du schéma sans divergence,
   reprise du **même job et du même fichier** : succès. `_stage_batch` est
   remplacé pendant cette reprise par une fonction qui échouerait si appelée :
   aucun lot n'est rejoué. Offset, ligne, nombre de lots et empreinte restent
   identiques ; deux transactions seulement, texte intégral, une seule campagne.
   Une tentative de republication est refusée sans duplication.
3. Libellé invalide de 256 caractères détecté pendant le staging des propositions,
   sans publication ni transaction de travail.

Le premier passage de recette a également exécuté les scénarios existants de
reprise/rollback du module de fixtures : 15 tests au total en 20,212 s, réussis.
L'import du module de fixtures a ensuite été ajusté pour que les exécutions
suivantes ne découvrent que les trois cas ciblés.

### Autres contrôles ciblés

- 12 tests pytest : seuils, intégrité de la donnée longue, refus du générateur
  sans remplacement d'une sortie existante, non-régression des exports et recours
  de rapprochement ; **succès en 2,44 s**.
- Recette existante d'import d'une microcampagne normalisée et export Excel à
  31 colonnes sur une base SQLite de test : **succès en 2,014 s**.
- `makemigrations --check --dry-run` avec paramètres de test : **aucun changement
  manquant** entre modèles et migrations.

Aucune campagne complète n'a été exécutée pour tester le correctif.

## Reprise de l'import actuel : conclusion

**La reprise sans rejouer les lots de staging est compatible avec le correctif**,
si les vérifications DEV ci-dessous confirment l'état communiqué.
La migration ne modifie ni fichier, ni en-tête, ni protocole, ni checkpoint.
Lorsque `checkpoint.section == "complete"`, `staged_postgres_import` saute les
lots et reprend la publication. La vérification des empreintes relit le fichier,
et la publication relit son flux : il ne s'agit pas d'éviter toute relecture,
mais d'éviter la reconstruction des lots déjà validés.

L'atomicité existante annule les écritures métier d'une publication échouée et
préserve la campagne précédemment visible et les décisions. Le test PostgreSQL
le reproduit sur un petit jeu ; l'état réel du staging et des historiques DEV
reste à vérifier sur l'environnement concerné.

## Procédure DEV après livraison du correctif

Depuis le conteneur applicatif DEV correctement configuré, remplacer `UUID_JOB`
par l'UUID réel. Ne pas supprimer le job, ses identités ou son staging ; ne pas
remplacer son fichier source. Coordonner les commandes avec le worker existant
afin qu'une seule reprise soit active.

1. Identifier le job et vérifier sa source avec la commande existante :

   ```sh
   python manage.py matching_job_status UUID_JOB --verify-source
   ```

   Exiger `source_verified=true`, la taille **1915169713**, l'empreinte donnée
   ci-dessus et un état reprenable. Vérifier `checkpoint.section=complete`,
   `offset=1915169713`, `line=1437521` et les **2876 lots** attendus. Vérifier
   l'absence de demande d'abandon ou de worker encore actif. En cas d'écart,
   conserver l'état et investiguer ; ne pas forcer de nouveaux offsets.

2. Livrer le code corrigé et appliquer les migrations sur **DEV**, avec les
   procédures de sauvegarde et de déploiement existantes :

   ```sh
   python manage.py showmigrations reconciliation
   python manage.py migrate --plan
   python manage.py migrate
   python manage.py check_import_schema
   ```

   Exiger `0043_budget_line_code_text` appliquée et `differences=[]`. L'altération
   attendue porte sur `budget_line_code` vers `text`. Le contrôle compare aussi
   les autres champs texte et signale une éventuelle divergence déjà déployée.

3. Reprendre manuellement le même import, sans nouvel upload :

   ```sh
   python manage.py run_matching_job UUID_JOB --resume
   python manage.py matching_job_status UUID_JOB
   ```

   La reprise explicite par UUID est distincte du plafond des tentatives
   automatiques ; les quatre tentatives antérieures ne nécessitent pas de
   remettre le compteur à zéro. Le worker renouvelle son jeton normalement.

4. Attendre `SUCCESS` / « Publication terminée », vérifier les compteurs finaux
   et la campagne visible. Si la reprise échoue, conserver l'erreur précise et
   le staging ; ne pas modifier le fichier ni la base manuellement pour contourner
   la validation. Le contrôle de schéma et l'empreinte sont des conditions de la
   procédure, pas des vérifications distantes déjà effectuées par cette mission.

Un nouveau JSONL différent exigerait un nouvel import : changer les octets sous
un checkpoint existant serait refusé par SHA/taille et pourrait invalider offsets,
preuves et signatures. Cette opération est inutile pour le défaut identifié.

## Risques, PREPROD/PROD et rollback

La donnée budgétaire longue est conservée ; aucune clé SQL n'est élargie et
aucune migration d'historiques n'est réalisée. Les nouveaux contrôles refusent
plus tôt des entrées qui échoueraient déjà sur les colonnes bornées ; ils ne
normalisent ni ne tronquent les données. Le garde du générateur doit rester
cohérent avec les limites applicatives en cas de future évolution du schéma.

Le passage vers `text` nécessite un verrou de schéma ; durée et disponibilité
sur la base distante ne sont pas mesurées ici. Aucun déploiement distant n'a été
effectué. Après validation DEV, appliquer la même livraison et le contrôle de
schéma en PREPROD, puis suivre la procédure habituelle de recette PROD. Ne pas
transposer un checkpoint ou une empreinte d'un environnement à un autre.

Pour un rollback applicatif, conserver de préférence la colonne `text`, compatible
avec les anciens accès. **Ne pas rétrécir à 255 tant que des valeurs longues
existent**, et ne jamais les tronquer pour rendre le rollback possible. Conserver
les fichiers et états de reprise ; aucun reset d'historiques ou de validations.
