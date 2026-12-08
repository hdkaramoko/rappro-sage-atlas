# Recette du déplacement de la cascade ODG

## Référence et provenance

Référence figée : `8e5103078a53e7bce605ec47ab0ad8f6529cc312`, extrait dans
`.work_odg/reference`. Les imports de recette utilisent exclusivement des
bases SQLite nommées dans `.work_odg`. La base applicative réelle n'est pas
reconstruite ni importée.

Paramètres : exercice 2026, `atlas-complet`, `total_sage_charges`, tolérance
0,01 EUR, cohérence des pièces `ACTIVE`. Sources communes : `JDD.xlsx`,
`ZLISTPJT.csv`, `ProjetAtlas.xlsx`, `transcodification.xlsx` et
`ExtractionBap.xlsx`, dans `data/inputs`. La recette principale du 4 décembre
utilise les exclusions SAGE `["CLO"]`. Le fichier du 28 novembre déclare `[]`.

Les deux bases de la recette réelle portent le même index physique
campagne/projet/présence avant import (`--project-index`). Le checkout A est
inchangé ; seul cet index de lecture est ajouté à sa base isolée. Les premières
tentatives sans cet index ont été arrêtées avant publication puis reprises
depuis deux nouvelles bases neuves. Les résultats retenus sont ceux de
`A_parity_04122026.sqlite3` et `B_parity_04122026.sqlite3`, avec les journaux
`import_A_indexed.log` et `import_B_indexed.log`.

| Source | SHA-256 |
| --- | --- |
| JDD.xlsx | `a87390a63d984943835284311a06d61d054072b55342f0b82111e5972ba497f9` |
| ZLISTPJT.csv | `33b89fcdfc74d27f224c20fc276065c28ed0e4395a2a6511a1b980c02a680325` |
| ProjetAtlas.xlsx | `984a4ea25b5dc283a27a57574c7f401b40a24d511379c9f1c001c27805076420` |
| transcodification.xlsx | `76a718402977593ef7b8c27e783e4a017a8a82913b6d3ba011ab5d8711ba2cb7` |
| ExtractionBap.xlsx | `a42e344ed7e41f74ebfd4cdc2078630f6b28d77ec05550660d89b531882c4b86` |

Les deux témoins historiques ont une empreinte de flux valide :

- 28 novembre : `a7a044a58ecd17037a16c7245c5f26389bb08ec9719f6ebc0fe144bb9e94e1c9` ;
- 4 décembre : `8b60d9346ca7fc672e3bbf6d54d44f83e512a7067ebe15567186a56381d69ea5`.

Leurs sections Atlas, historique BAP, propositions et données sources SAGE sont
identiques. Pour cette dernière comparaison, seuls éligibilité, motif
d'exclusion et signature d'enregistrement sont écartés. Le nouvel export A
réalisé par le commit de référence reproduit également ces quatre sections.
Cela établit la provenance sémantique des sources disponibles ; les anciens
en-têtes ne permettent pas d'attester le commit exact de leur génération.
Le nom `campagne_28112026.jsonl` identifie le scénario fourni ; son
en-tête indique une génération le 29 novembre 2026 à 23:10:01 UTC.
Le nom de fichier ne constitue donc pas une preuve de date.
Les témoins historiques ne remplacent pas le nouvel export/import A.

La comparaison écriture par écriture confirme exactement 3 378 changements
d'éligibilité, tous sur le préfixe `CLO`, sans différence dans les données
sources SAGE. Le témoin de novembre contient 544 136 écritures éligibles ;
celui de décembre en contient 540 758 éligibles et 3 378 exclues.
Le détail local est `.work_odg/exclusions_comparison.json` ; la commande
`audit` reproduit également les compteurs d'éligibilité et les préfixes exclus
dans `.work_odg/audit_historical_eligibility.json`.

| Population des exports historiques et de l'export A | Nombre |
| --- | ---: |
| Lignes Atlas | 396 016 |
| Écritures SAGE | 544 136 |
| Contextes historiques BAP | 37 678 |
| Propositions, distinctes des lignes Atlas | 13 953 |
| Contrôles sources `MultipleControl` | 331 935 |

Les pièces SAGE sont comptées dans les photographies finales par tuple
projet/exercice/journal/numéro de pièce. Les groupes effectifs sont comptés
séparément des contrôles sources et des écritures. Aucun taux n'utilise un
dénominateur mélangeant ces populations.

L'union des clés SAGE et des clés Atlas comptabilisées comporte 343 907 clés
sources applicatives ; ce compteur est distinct des 331 935 preuves
`MultipleControl` exportées. Le nouveau parcours diffère 14 930 clés ODG
dédiées et initialise donc 328 977 clés à l'étape préalable aux reprises.
Le comptage est conservé dans `.work_odg/source_controls_expected.json`.

## Tests exécutés

- Suite Python complète : **355 réussis, 2 ignorés**.
- Suite Django complète : **733 tests exécutés, 689 réussis, 41 ignorés,
  2 échecs et 1 erreur préexistants**, en 410 secondes. Journal local :
  `.work_odg/tests_complete_final.log`.
- `manage.py check` : aucune anomalie.
- `manage.py makemigrations --check --dry-run` : aucun écart de migration.
- `git diff --check` : aucun écart de format.

Commandes de vérification, depuis la racine du dépôt :

```powershell
.venv/Scripts/python.exe -m pytest -q
Push-Location app-suivi-reconciliation
.venv/Scripts/python.exe manage.py test --noinput --verbosity 1
.venv/Scripts/python.exe manage.py check
.venv/Scripts/python.exe manage.py makemigrations --check --dry-run
Pop-Location
git diff --check
```

Les tests couvrent les règles collectives et individuelles R1/R2/R3,
montants signés et tolérances, résiduels, alias, clés partagées ODS/ODG,
ambiguïtés et double affectation, liens/corrections repris, révision des
groupes, refus des anciens fichiers et des références corrompues, rollback
de publication, reprise du staging après un plan, idempotence d'import et
changement d'unicité après réservation d'un concurrent non groupé.

Trois anomalies existantes ont été reproduites sur le commit de référence :

- `ControlIndexTests.test_count_and_pagination_do_not_read_json_or_correlated_subqueries` : trois requêtes d'options au lieu d'une ;
- `AmountControlUXTests.test_state_filter_does_not_load_json_for_count_or_page` : même attente de comptage ;
- `IncompleteMigrationTests.test_current_only_backfill_preserves_sources_and_results` : le test rétrograde le schéma à 0026 puis appelle le modèle courant, qui attend `odg_rule`.

Les migrations d'une base neuve passent. Les anomalies ci-dessus ne sont pas
corrigées par ce chantier. Les fixtures d'import des autres scénarios ont été
adaptées au contrat requis ; aucun convertisseur ancien/nouveau n'est livré
dans le parcours de production. Les scénarios PostgreSQL nécessitant un
serveur dédié ne sont pas exécutés localement ; la sélection CI les conserve
et inclut les nouveaux tests ODG.

## Deux campagnes avec décisions identiques

Quatre exports synthétiques réels, deux imports par version, par la commande
habituelle `import_review_bundle` et son protocole SQLite de copie/publication.
Les deux bases sont initialement neuves. Après la première campagne, le même
utilisateur de recette réserve S1 à la ligne H par un lien manuel. La deuxième
campagne conserve ce lien ; A est alors affectée à S2 en R2.

| Mesure après la deuxième campagne | A, référence | B, nouveau contrat |
| --- | ---: | ---: |
| Lignes Atlas | 2 | 2 |
| Écritures / pièces SAGE | 2 / 2 | 2 / 2 |
| Groupes effectifs | 2 | 2 |
| Groupes ODG R2 | 1 | 1 |
| Différences de composition, décisions, affectations et cadrage | 0 | 0 |

Le nouveau parcours indique `replayed_projects: ["P"]` ; l'export initial
portait R1 sur S1. Les photographies incluent identités métier, membres
effectifs, réservations, états, motifs, traces et cadrage par groupe/projet.
Le diff est `.work_odg/history_diff.json`.

Les validations automatiques actuelles refusent les affectations Envoyé SAGE
vers les contrôles ODG. Cette règle est conservée et testée. La prise en
compte d'une contribution créée à l'étape de validation du premier import est
testée par injection explicite à la frontière de cette étape ; ce résultat
ne doit pas être décrit comme une validation automatique ODG réelle réussie.
Les validations automatiques standard restent couvertes par les imports réels
et les scénarios existants. La base applicative locale a été inspectée en
lecture seule : son unique campagne porte
`generated_at: 2026-11-15T17:00:40.727557+00:00`, avec des actions sur six
projets. Il ne s'agit pas de l'historique de la campagne du 4 décembre ; la
reprise de cet historique réel n'est donc pas revendiquée. Cette base n'a été
ni migrée ni modifiée.

## Campagne réelle du 4 décembre

Les exports A et B ont été régénérés depuis les mêmes extractions et paramètres.
Le fichier B contient 996 plans de projet et les compositions initiales suivantes :

| Règle à l'export B | Groupes | Lignes Atlas affectées |
| --- | ---: | ---: |
| R1 | 12 872 | 25 919 |
| R2 | 176 | 179 |
| R3 | 802 | 840 |
| Total | 13 850 | 26 938 |

Population Atlas ODG comptabilisée : 27 189 lignes, dont 251 résiduelles et
aucune protégée par une clé partagée dans ce jeu. Les résiduels SAGE ODG
comprennent 1 808 écritures, éligibles ou exclues ; il ne s'agit pas d'un
nombre de pièces. Ces chiffres décrivent l'export et ne préjugent pas du
résultat après décisions applicatives.

### Résultat après publication

**Parité métier sur les 1 636 projets comparés.** Le comparateur relève zéro
différence. Les deux bases SQLite contiennent chacune une campagne publiée et
courante dont le SHA-256 du fichier importé concorde avec l'audit A ou B.
Les récapitulatifs des photographies concordent avec les journaux de fin
d'import. La photographie A existante a été réutilisée et celle de B a été
générée en lecture seule avec les mêmes champs, sans nouvel export ni import.

| Règle | Groupes A / B | Lignes Atlas A / B | Écritures SAGE A / B |
| --- | ---: | ---: | ---: |
| R1 | 12 872 / 12 872 | 25 919 / 25 919 | 133 899 / 133 899 |
| R2 | 176 / 176 | 179 / 179 | 319 / 319 |
| R3 | 802 / 802 | 840 / 840 | 842 / 842 |
| Total ODG | 13 850 / 13 850 | 26 938 / 26 938 | 135 060 / 135 060 |

Aucun groupe apparu, disparu ou recomposé. Les IDs Atlas, références SAGE,
montants signés, états, motifs et traces résiduelles concordent. Les 251 lignes
Atlas ODG résiduelles sont les mêmes. Les affectations et l'éligibilité des
écritures SAGE restantes concordent aussi. Les 330 554 contrôles hors groupes
de cascade ODG et les décisions photographiées sont identiques.

Sur les 344 404 contrôles effectifs, les deux parcours donnent 333 812
équilibrés, 7 021 en écart, 260 indéterminés et 3 311 exclus. Les montants
Atlas et SAGE, les écarts et les états de cadrage concordent pour chaque
projet, avec 1 096 projets cadrés, 502 non cadrés et 38 insuffisants.
B a appliqué les groupes exportés sur les 996 projets ODG, sans rejeu.

B a terminé avec une version antérieure au dernier correctif de performance.
Cette version recalculait les contrôles déjà présents avant d'ignorer le
résultat. Le code courant sélectionne en base
uniquement les clés manquantes et écarte les clés ODG différées avant leur
calcul initial. En lecture seule sur la base de recette A publiée, la
finalisation courante a pris 2,65 secondes pour vérifier les clés d'une
campagne avec 358 900 contrôles stockés, sans aucun recalcul. Les 11 tests
Django ciblés passent. Cette mesure isole la sélection en fin d'import.
La durée complète d'un import avec le correctif reste à mesurer.

Artefacts locaux : `A_04122026.jsonl`, `B_04122026.jsonl`, bases et photographies
correspondantes dans `.work_odg`, journaux `export_A.log`, `export_B.log`,
`import_A_indexed.log`, `import_B_indexed.log`, audits `audit_A.json`,
`audit_B.json` et `provenance.json`. La comparaison repose sur
`A_04122026_snapshot.jsonl` et `B_04122026_snapshot_final.jsonl`.
Résultats dans `diff_04122026.json`, `diff_04122026.csv` (projet et règle)
et `diff_04122026_cadrage.csv` (montants, écarts et états par projet).
Les fichiers volumineux et données de projet ne sont pas
ajoutés au dépôt.

Les commandes reproductibles et l'ordre de mise en service sont décrits dans
[le contrat](contrat_groupes_odg_jsonl.md).
