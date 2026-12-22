# Recette sélection annuelle Atlas — lot 3B

## Décision et réalisation

Le lot 3B remplace l'architecture envisagée au lot 3A : une seule année de travail,
normalisée sur la campagne. Aucun nouveau champ métier, aucune migration, aucune
modification des historiques ou du fichier XLSX source.

La cascade s'applique à toutes les feuilles utiles avant filtrage annuel et avant
la capture `_jdd_source_raw` dans `load_atlas` : date comptable → pièce SAGE → BAP →
Année pour les comptabilisés ; BAP → Année pour les autres statuts. Le premier
critère exploitable tranche même s'il conduit à exclure la ligne. Après sélection,
seul `Année` est modifié, uniquement si nécessaire, puis le pipeline existant
capture le complément descriptif, effectue son typage et conserve le premier Id.
Une ligne classique garde ainsi sa représentation descriptive native.

## Fichiers

- `reconciliation/annual_selection.py` : cascade vectorisée pandas, normalisation,
  trace des seules lignes modifiées et écriture CSV atomique.
- `reconciliation/loaders/atlas.py` : branchement avant capture descriptive,
  dédoublonnage conservé et synthèse dans les logs.
- `reconciliation/main.py` : emplacement du CSV technique, vérification des
  collisions avec les sources et sorties, option `--annual-normalization-output`.
  Cette adaptation hors loader sert seulement à router une restitution technique.
- `tests/test_annual_selection.py` : cascade, intégrité, doublons et capture JDD.
- `app-suivi-reconciliation/reconciliation/test_annual_normalization.py` : flux
  réellement généré par le CLI, imports direct/asynchrone et export Excel.
- `app-suivi-reconciliation/reconciliation/test_campaigns.py` : deux assertions
  renforcent le test existant de séparation des validations par exercice.

Le document préexistant `etude-impact-selection-annuelle-atlas-lot-3A.md` est préservé.

## Interprétation et traçabilité

Les formats validés de l'audit sont repris sans dépendance au script d'audit :
pièces `3 lettres + société sur 2 ou 3 chiffres + YY + MM + séquence sur 4 ou
6 chiffres`, selon les trois combinaisons auditées ; BAP `BAPPJT`, `BAPETR`,
`BAPAVA`, `AVOPJT` ou `AVOETR`, suivis de `YYMM` et de cinq chiffres.
Les expressions sont ancrées, les mois limités à 01–12. La convention de siècle
validée est 2000, indépendante de la campagne ; aucun 2026 n'est codé dans la
logique de production. Une heure seule n'est pas assimilée à la date du jour.

Le CLI produit `atlas_normalisation_annee_<exercice>.csv` auprès du JSONL ou de
l'export principal, à défaut dans `data/outputs`. Il contient les douze colonnes
demandées, UTF-8 BOM, séparateur point-virgule, et seulement les représentants
retenus après dédoublonnage dont l'année change. Une destination explicite est
possible. Le loader appelé directement reste en lecture seule par défaut et
expose sa trace en attribut ; fournir `normalization_output` pour l'écrire.

Les logs agrègent retenues, critères, normalisées, indéterminées et temps de
sélection ; aucune journalisation par ligne. Le temps de sélection couvre la
cascade en mémoire et non la lecture XLSX. Le CSV décrit la préparation, pas la
réussite d'un rapprochement ou d'une publication ultérieurs.

## Vérifications réellement exécutées

- 17 tests ciblés loader/cascade/CLI : succès, 3,05 s. Cas : priorités, critères
  invalides, premier critère hors campagne, non-comptabilisés, aucun critère,
  campagne 2027, source intacte, seul champ Année modifié, ligne classique
  identique, premier doublon conservé et comptabilisé incomplet toujours incomplet.
- Après ajout de la couverture des trois formats de pièce et cinq préfixes BAP,
  les trois tests du nouveau module passent en 1,42 s (18 tests ciblés distincts
  côté moteur au total).
- Microcampagne de deux lignes produite par le CLI existant : import direct et
  staging asynchrone PostgreSQL acceptés sans adaptation des importateurs ;
  source descriptive et inventaire cohérents ; clé `18DDU0C052::2026::1524602`.
- Reconstruction et export Excel existants : deux lignes, 31 colonnes exactes,
  année normalisée 2026 et pièce/montant conservés sur l'exemple de référence.
  Après renforcement des assertions de clé exacte et de capacités JSONL, les
  deux tests de microcampagne repassent en 2,961 s.
- Test existant de reprise corrigée/idempotente : auteur, date et origine de la
  validation conservés. Avec les deux tests d'intégration : 3 succès en 4,746 s.
- Test de séparation annuelle : succès en 1,275 s ; clés distinctes entre années,
  aucune validation de l'autre exercice récupérée et photographie classique
  `UNCHANGED` lors du retour au même exercice.

Ces tests Django utilisent exclusivement une base de test créée puis supprimée
sur le conteneur PostgreSQL local `equinoxe-history-conflict-test`, paramètres
`config.import_test_settings`. Aucun accès à une base de production.

Le contrat reste JSONL v3, capacités `sage_inventory_v1` et
`odg_initial_groups_v1`, complément JDD existant ; les validateurs réellement
appelés par les imports acceptent le flux. Aucune modification du contrat,
des modèles, des mécanismes de reprise, du moteur ou de l'export.

## Comparaison réelle aux lots 1 et 2

Une unique lecture du loader de production modifié sur
`data/inputs/JDD.xlsx` (extraction du 6 décembre 2026) a été exécutée, sans moteur
de rapprochement ni import applicatif du portefeuille réel. Les ensembles
d'identifiants du résultat concordent exactement avec ceux de l'audit conservé
dans le cache SQLite en lecture seule ; l'ancienne sélection provient de cet
audit et n'a pas nécessité une deuxième lecture Excel.

| Indicateur | Attendu audit | Vérifié |
|---|---:|---:|
| Ancienne sélection | 405 338 | 405 338 |
| Nouvelle sélection | 407 159 | 407 159 |
| Supplémentaires, toutes comptabilisées | 1 821 | 1 821 |
| Anciennes lignes perdues | 0 | 0 |
| Charges SAGE supplémentaires | 15 076 603,88 € | 15 076 603,88 € |
| Charges projet supplémentaires, convention audit | 15 157 751,03 € | 15 157 751,03 € |
| Projets concernés | 321 | 321 |

Toutes les années de travail du résultat sont 2026. La synthèse du loader donne
390 755 rattachements par date, 16 402 par BAP, 2 par Année, aucun par pièce et
aucun indéterminé. Le CSV contient exactement les 1 821 identifiants ajoutés.
La ligne `1524602`, projet `18DDU0C052`, y porte 2025 → 2026, date comptable
27/04/2026, pièce `FAF0126041292`, BAP `BAPPJT251206726` et 188 438,29 €.

Durée observée du chargement complet : environ **576 s**, dont **14,363 s** de
cascade vectorisée. Les logs signalent aussi la feuille vide Sheet3 ignorée et
les coercitions existantes de 21 dates de début et 14 dates de fin invalides.

Le SHA-256 avant et après lecture est identique :
`773da11c191c1089db6c5e12d581208c43e713457127df9d62d88aa2f4c13479`.

Écart dans le script de recette, corrigé sans relire Excel : sa première
assertion additionnait les montants projet en précision source, soit
15 157 751,1001 €, au lieu d'appliquer l'arrondi au centime **par ligne** de
l'audit, qui donne bien 15 157 751,03 €. Les règles financières de production et
la précision des données n'ont pas été modifiées. Après l'arrêt de ce premier
script sur cette assertion, les sommes ont été revérifiées sur le CSV produit,
ainsi que ses identifiants, projets, valeurs de référence et le SHA du source.
L'assertion descriptive spécifique à la ligne réelle, placée après cet arrêt,
n'a pas été exécutée ; la capture descriptive normalisée est effectivement
vérifiée par les tests du loader et la microcampagne importée/exportée.

Pièces locales de recette :

- `.work_app/lot3b-real-selection.log` : logs du chargement réel.
- `.work_app/lot3b/atlas_normalisation_annee_2026.csv` : restitution réelle.
- `.work_app/lot3b/real-selection-results.json` : compteurs et contrôles finaux.
- `.work_app/lot3b_real_selection.py` et `.work_app/lot3b_verify_trace.py` : scripts
  de vérification locaux, hors production.

## Limites et mise en service

La conservation de toutes les situations métier non testées est déduite de la
limitation des modifications à la préparation ; elle n'est pas certifiée par
une suite complète. Les disponibilités SAGE et preuves réellement modifiées
continuent à être contrôlées par les mécanismes existants, sans contournement.
La lecture XLSX historique reste le coût principal ; aucune refonte générale
du loader ni nouvelle dépendance n'a été introduite.

Mise en service minimale : livrer les trois fichiers de production, conserver
les sources brutes, lancer le CLI habituel avec `--year <exercice>`, contrôler la
synthèse et le CSV puis appliquer la procédure habituelle de recette/import.
Aucune migration. Pour revenir au comportement précédent, rétablir les deux
fichiers existants modifiés et retirer le module ajouté ; régénérer les flux
depuis les mêmes sources. Un retour du code ne réécrit pas les campagnes déjà
publiées : toute publication reste soumise à la procédure habituelle.

Aucun déploiement, aucune suite complète, aucun rapprochement du portefeuille réel.
