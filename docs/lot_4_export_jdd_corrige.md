# Lot 4A — Complément descriptif du JDD

Livraison du 15 décembre 2026, limitée au **4A** sur instruction explicite.
Le JSONL est enrichi, validé, persisté et repris à l'import. Les volets 4B
(reconstitution) et 4C (interface/téléchargement) restent à réaliser.

## État initial et périmètre

Branche conservée : `dev-feature-export`, HEAD initial
`d338b98e1290a6397881693fe6a9532a46e31492`.
La modification locale préexistante de `.gitignore` a été préservée.
Aucun AGENTS.md trouvé dans le dépôt ou ses parents. Lecture des audits export
et volumétrie et des passages pertinents des rapports 1 ter, 2, 3A bis et 3C.
Les migrations 0034 à 0037, signatures, règles comptables et décisions ne sont
pas modifiées. Aucun nettoyage, import réel, import complet ou déploiement.

Parcours confirmé : `reconciliation/loaders/atlas.py` → transformations Atlas →
`exporters/review.py` → validation `sage_import.validate_capabilities` →
import direct `campaigns.import_campaign` ou staging reprenable
`imports_app.resumable` → `CampaignInventory` → publication existante.
Les enregistrements restent dans la section `inventory`, avant les propositions ;
aucune nouvelle section ni duplication du complément dans les propositions.

## Contrat et stockage

Le schéma JSONL reste **v3** avec une extension explicitement versionnée
`jdd_source.version = "jdd-source-b-v1"`. Les 31 intitulés ont une seule définition,
`reconciliation_contract.corrected_jdd.HEADERS`. Aucun XLSM requis à l'exécution.

L'en-tête campagne porte `jdd_source` : version, listes ordonnées `available`
et `unavailable`, `identity_conflicts` et `conflict_scope` (`none` ou `unknown`).
Le complément de chaque enregistrement `inventory` est un champ frère de `atlas` :

```json
{"jdd_source": {
  "version": "jdd-source-b-v1",
  "identity": ["P", 2026, "001"],
  "values": {
    "Commentaires": {"type": "text", "value": "=texte littéral"},
    "Date fin": null,
    "Marge (€)": {"type": "number", "value": "0"}
  }
}}
```

Exemple abrégé : les 18 colonnes supplémentaires déclarées disponibles sont
obligatoires sur chaque observation. Une clé absente du manifeste est
indisponible ; `null` est un vide source connu ; un nombre zéro reste un nombre.
Les types transportés sont `text`, `number`, `date`, `datetime`, avec valeurs
textuelles sans arrondi et dates ISO conservant l'heure. Les nombres sont lus
en Decimal. Le type natif numérique/texte de l'Id et de MBO est conservé.

L'option B réutilise les colonnes suivantes lorsqu'elles restituent exactement
la source. Les autres valeurs de ces mêmes colonnes deviennent des exceptions
dans `values`, sans changer leurs valeurs métier canoniques.

| Colonnes | Champs canoniques réutilisés |
|---|---|
| A, B | `project_code`, `fiscal_year` |
| H, I | `sage_label`, `sage_third_party_code` |
| L, M | `display_bap`, `bap_status` |
| N, O | `accounting_date`, `sage_document_number` |
| Q, R | `total_project_charges`, `total_sage_charges` |
| V, Z | `rebillable_amount`, `planned_unit_price` |
| AE | `source_id` |

Les 18 autres colonnes transportées sont **C, D, E, F, G, J, K, P, S, T, U,
W, X, Y, AA, AB, AC et AD**. V accepte l'alias source existant
`Montant refacturables`. Y reste distinct de `Nombre d'unités` ; P reste distinct
de O. Les exceptions portent notamment la précision perdue de Q et l'Id natif
numérique. Les montants comptables restent arrondis comme avant dans `data`.

La capture précède la conversion en texte, les normalisations et la
déduplication du loader. Une colonne privée `_jdd_source_raw` conserve les
valeurs sources en mémoire jusqu'au générateur ; elle n'est jamais publiée.
Les valeurs invalides que le loader historique sait compter/coercer ne changent
pas son fonctionnement : le générateur enrichi refuse leur restitution certifiée.

La migration additive **0038_campaigninventory_jdd_source** ajoute un JSONField
`CampaignInventory.jdd_source`, distinct de `data`, vide par défaut pour
l'héritage. Le manifeste reste dans `Campaign.metadata`.

Ce choix évite une table et des clés étrangères supplémentaires. Surtout,
`data` est mutualisé intégralement par le lot 3A bis : y insérer le complément
aurait modifié preuves, empreintes et comparaisons. Le transit `_jdd_source`
est retiré avant comparaison, calcul des clés de contrôle et persistance de
`data`. `history_sources.pack` exclut explicitement le nouveau champ des
projections ; les événements utilisent déjà une liste explicite de champs métier.
Les lecteurs historiques v1/v2 et les preuves existantes restent inchangés.
Les observations absentes créées à la campagne suivante ne recopient pas le
complément. Aucun champ métier existant n'est retiré d'une signature.

Le complément partage le cycle de vie de son observation : aucune nouvelle
relation CASCADE/PROTECT. Les gardes de réduction 3C s'appliquent toujours à la
même table ; une future réduction pourra enlever le champ avec sa ligne selon
les règles existantes. Aucune réduction n'a été exécutée dans ce lot.

## Validation, intégrité et reprise

Un manifeste invalide ou de version inconnue, un complément absent sur une
campagne enrichie, une colonne descriptive requise perdue, une mauvaise identité,
une date invalide ou un nombre non fini sont refusés. Un complément sans manifeste
est aussi refusé : aucun repli silencieux vers l'ancien format.

L'identité est le triplet projet/exercice/Id normalisé ; le stockage est attaché
à l'observation de la campagne importée et protégé par l'unicité existante
campagne/business_key. La déduplication globale par Id du loader reste en place.
Ses conflits sont déclarés dans le manifeste. Les conflits supplémentaires de
type natif (Id numérique contre texte après normalisation identique) sont
comptés séparément dans `DataFrame.attrs.jdd_identity_conflicts`, sans changer
les compteurs utilisés par les contrôles métier. Leur portée n'étant pas connue,
le lecteur destiné au futur export bloque tout le fichier concerné ; il ne
prétend pas isoler des projets sains.

L'empreinte `stream_sha256` existante couvre les nouveaux octets, manifeste et
compléments compris. Les contrôles de fichier source, taille, marqueur final,
compteurs et doublons restent utilisés. Le staging PostgreSQL valide et écrit
le complément dans la transaction du lot, avec son checkpoint. Une interruption
ne rejoue pas les lots commités ; un lot échoué annule aussi son complément.
La publication préparée relit et valide le flux sans réinsérer les observations.
Le transfert SQLite privé utilise les colonnes de table réelles et transporte
donc aussi le nouveau champ, sans traitement parallèle du complément.

La compatibilité signifie **les formats acceptés avant ce lot** : notamment le
v3 sans `jdd_source`, avec les capacités Sage/ODG déjà requises. Les imports de
nouveaux fichiers v1/v2 et de v3 obsolètes étaient déjà refusés par le lot 1 ;
ils restent refusés. Leurs lecteurs historiques en base sont préservés.

Limite explicite : si des feuilles sources valides exposent des listes de
colonnes JDD différentes, le générateur enrichi bloque avec une erreur de schéma.
Il ne transforme pas les colonnes connues de certaines lignes en blancs certifiés.

## Lecture par le futur service 4B

L'API pure du contrat fournit les valeurs sources, sans appliquer de décision :

```python
from reconciliation_contract.jdd_source import read_source

values, unavailable = read_source(
    observation.data, observation.jdd_source, observation.campaign.metadata
)
```

`values` est un dictionnaire indexé par les intitulés exacts, avec Decimal et
dates typés. Les exceptions sont prioritaires sur les 13 champs canoniques.
`unavailable` est un tuple ordonné des colonnes indisponibles. Une valeur
`values[colonne] is None` est un vide connu et ne rend pas la campagne partielle.
Sur un ancien format, seules les clés canoniques persistées sont utilisables :
les 18 colonnes perdues restent absentes. Pour cet héritage, les champs optionnels
jadis normalisés à null ne prouvent pas à eux seuls leur présence dans le JDD brut.

Le futur service devra lire les observations **présentes de la campagne choisie**,
jamais le complément d'une ancienne décision reprise. Une lecture par lots avec
`only("data", "jdd_source", ...)` et `iterator()` évitera une requête par ligne ;
charger les métadonnées de campagne une seule fois. Un manifeste enrichi incohérent
ou un conflit d'identité lève ValueError et doit bloquer l'export. Le futur service
devra également contrôler l'état intégral de campagne, les droits et la révision.
Le présent lot ne fournit ni reconstitution comptable, ni export téléchargeable.

## Mise en service ultérieure

1. Déployer les nouveaux lecteurs et le contrat partagé sur toutes les instances
   Django et tous les workers ; appliquer `python manage.py migrate`, dont 0038,
   avant de relancer des imports. Coordonner l'arrêt/reprise des workers existants.
2. Vérifier que tous les consommateurs exécutent ce code, puis mettre à jour le
   générateur. Un ancien binaire ne doit pas recevoir un fichier enrichi : il
   pourrait ignorer l'extension. Aucun nouveau service n'est nécessaire pour 4A,
   sur Onyxia comme Clever Cloud.
3. Produire un nouveau fichier depuis les extractions avec la commande habituelle :

```powershell
python -m reconciliation.main --atlas JDD.xlsx --sage SAGE.csv --year 2026 --review-output campagne_enrichie.jsonl
```

Le générateur v3 active l'enrichissement depuis la capture du loader. Une
construction directe depuis un DataFrame sans cette capture garde le contrat
historique et ne prétend pas disposer des 31 colonnes. Charger ensuite la nouvelle
campagne par le parcours existant. Ne pas réimporter ni compléter les anciennes
campagnes pour bénéficier de cette migration.

## Recette ciblée et mesures

Fixtures strictement synthétiques : deux observations pour les 31 valeurs,
cinq pour les lots reprenables. Les fichiers d'exemple sous `examples/lot4a/`
contiennent le mini-JDD **source**, son JSONL enrichi et les valeurs attendues ;
le XLSX n'est pas un JDD corrigé produit par 4B. Reproduction :
`python -m tools.lot4a_fixtures <répertoire-existant>`.

Résultats finaux : **16 tests moteur réussis**, **5 tests Django réussis sur
PostgreSQL 18.7 jetable**, recette SQLite en mémoire réussie et publication
SQLite sur disque privé réussie. La chaîne réelle source XLSX → loader → matching
→ générateur → JSONL → import → relecture des 31 valeurs passe. Sont aussi
couverts : zéro/vide/indisponible, Id texte à zéros initiaux et Id numérique,
précision Q, dates avec heure, texte `=`, P/O distincts, schéma/empreinte invalides,
ancien v3 sans complément, conflit interprojets en amont et rollback/reprise.

Ancien format → enrichi → commentaire modifié : observation UNCHANGED,
différences vides, signature et valeurs décisionnelles identiques, validation
reprise CARRIED et preuve Atlas mutualisée sans nouveau contenu descriptif.
Un changement financier Atlas puis SAGE invalide toujours la fraîcheur métier.

Commandes exécutées depuis la racine (Python applicatif sauf pytest) :

```powershell
.venv/Scripts/python.exe -m pytest tests/test_atlas_loader.py tests/test_review_bundle.py tests/test_jdd_source_transport.py -q
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot1_import_runner start --output .work_app/lot4a
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot1_import_runner test reconciliation.test_jdd_source --engine sqlite --output .work_app/lot4a --log sqlite-complete
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot1_import_runner test reconciliation.test_jdd_source --output .work_app/lot4a --log final-postgresql
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot4a_fixtures .work_app/lot4a/sample
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot1_import_runner stop --output .work_app/lot4a
```

Depuis `app-suivi-reconciliation` :
` .venv/Scripts/python.exe manage.py makemigrations --check --dry-run --settings=config.import_test_settings`
→ aucune dérive de migration. Ruff sur les nouveaux fichiers avec la configuration
applicative et contrôle F sur les fichiers modifiés hors modèles : réussis.
Les 12 réexports de modèles signalés F401 dans `models.py` sont préexistants et
conservés. `git diff --check` : réussi.

Les essais intermédiaires ont corrigé des erreurs de fixture (collision des deux
packages Python `reconciliation`, comparaison textuelle de décimaux égaux) et
préservé la tolérance historique du loader aux valeurs invalides. Une première
découverte de tests avait aussi collecté la classe importée CampaignTests : un
ancien contrôle de comptage SQL y échouait. Cette découverte involontaire a été
supprimée ; ce test hors périmètre n'a pas été modifié ni déclaré validé.
Journaux des recettes PostgreSQL/SQLite sous `.work_app/lot4a`.

Sur les **deux seules lignes synthétiques**, le complément persistant représente
2 176 octets JSON UTF-8 ; `sum(pg_column_size(jdd_source))` vaut 2 428 octets,
contre 920 octets pour `data`. Ces tailles de valeurs ne sont pas celles de la
relation, des index ou du WAL. Le JSONL synthétique complet fait 10 146 octets.
Le complément n'est pas recopié dans les preuves, projections ou absences ; le
JSONL source et le staging privé constituent les copies temporaires normales.
La capture complète des valeurs existe aussi en mémoire du générateur avant
compactage B. Aucun benchmark général ni projection à 405 338 lignes effectués.
L'estimation antérieure de 283 Mo n'est pas une garantie de stockage ; aucune
compatibilité avec le quota de 5 Go n'est déduite de cette recette.

Aucune base existante ou plateforme distante utilisée. Les migrations ont été
appliquées uniquement aux bases jetables ; le stockage de recette est local et
temporaire. Restent à vérifier avant production : marge de stockage réelle,
déploiement coordonné des lecteurs, puis recettes et choix propres à 4B/4C.
