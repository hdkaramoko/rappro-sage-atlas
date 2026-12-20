# JDD corrigé — précision monétaire dans Excel

20 décembre 2026. Modification locale sur la branche courante `main`.

## Correction

L'écrivain commun `write_corrected_jdd()` arrondit désormais chaque valeur
monétaire au centime avec `Decimal.quantize(..., rounding=ROUND_HALF_UP)`,
juste avant le contrôle de compatibilité numérique Excel. La cellule conserve
son type numérique et reçoit le format `0.00`.

Les valeurs positives et négatives suivent la même règle : 100,005 devient
100,01 et -100,005 devient -100,01. Les zéros restent numériques, les valeurs
absentes et chaînes vides conservent leur restitution en cellule vide.

La classification est centralisée dans `MONETARY_COLUMNS` du contrat :

| Colonne Excel | Montant arrondi |
| --- | --- |
| Q | Total charges projet (€) |
| R | Total charges SAGE (€) |
| S | Ecart comptable |
| V | Montant refacturable (€) |
| W | Marge (€) |
| Z | Prix unitaire prévu |

« Nb unités prévues » conserve sa précision et son format antérieurs.
Année, identifiants, MBO et autres champs ne changent pas. `typed_row()` et
la reconstruction ne pratiquent aucun nouvel arrondi : la normalisation
concerne exclusivement les valeurs transmises aux cellules Excel.

Le contexte Decimal local permet l'arrondi sans dépendre de la précision
courante pour les valeurs représentables, tout en bornant la précision de
travail pour les exposants aberrants. Une valeur restant incompatible est
refusée avec `IncompleteJdd` ; elle n'est jamais convertie en texte.

## Fichiers modifiés

- `reconciliation_contract/corrected_jdd.py` : classification des six colonnes.
- `app-suivi-reconciliation/reconciliation/corrected_jdd_excel.py` : arrondi,
  format monétaire et conservation du contrôle Excel après arrondi.
- `app-suivi-reconciliation/reconciliation/test_corrected_jdd_excel.py` : un
  nouveau test matriciel, adaptation du prix unitaire et du test des limites.
- `app-suivi-reconciliation/reconciliation/test_jdd_export_http.py` : seule
  l'attente de précision monétaire du fichier téléchargé est adaptée.
- `docs/export_jdd_correctif_precision_excel.md` : ce rapport.

## Tests

Un petit classeur est réellement généré et relu avec openpyxl : les six colonnes
monétaires sont vérifiées pour précision excessive, signes, mi-centime,
entiers, zéro, très petite valeur, None et chaîne vide. Valeur numérique et
format `0.00` sont contrôlés, ainsi que l'absence de mutation des sources.
Une quantité à 15 chiffres significatifs reste inchangée ; une quantité
dépassant la limite reste refusée. Les montants trop grands ou trop précis
après arrondi restent également refusés.

Première passe : **45 tests** de reconstruction, écriture et HTTP, en 11,811 s.
Seule une assertion HTTP attendant encore 100,123456 au lieu de 100,12 échouait ;
elle a été adaptée à la nouvelle règle. Deux tests PostgreSQL étaient ignorés.
Les tests du récent correctif de statut sont inclus et réussis.

Après cette adaptation : **36 tests, 31 réussis et 5 ignorés**, en 8,867 s,
couvrant l'écrivain, le téléchargement HTTP concerné et la suite asynchrone.
Les cas ignorés nécessitent PostgreSQL. Aucun nouvel échec. Contrôle système
Django, Ruff et `git diff --check` réussis.

Commandes exécutées depuis la racine, SQLite de test isolé :

```powershell
$env:IMPORT_TEST_POSTGRES='0'
$env:MATCHING_STORAGE_BACKEND='filesystem'
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py test reconciliation.test_corrected_jdd_excel reconciliation.test_corrected_jdd reconciliation.test_jdd_export_http --settings=config.import_test_settings --noinput
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py test reconciliation.test_corrected_jdd_excel reconciliation.test_jdd_export_http.ExportHTTPTests.test_authenticated_download_matches_4b_and_delivers_synthetic_example reconciliation.test_export_async --settings=config.import_test_settings --noinput
```

## Limites et déploiement

La précision maximale Excel de quinze chiffres significatifs reste contrôlée ;
l'arrondi au centime ne rend pas représentable tout montant arbitrairement grand.
Chaque montant, y compris l'écart, est arrondi indépendamment : l'export ne
recalcule pas les écarts à partir des autres cellules arrondies.

Le département CHDS n'a pas été réexporté. Aucun montant source ou en base,
calcul métier, statut, tolérance, interface, worker ou infrastructure n'est
modifié. L'écriture progressive et le parcours asynchrone sont conservés.

Après intégration du correctif, déployer la même version sur le web et les
exécuteurs d'export via la procédure habituelle. Aucune migration ni reprise
des données n'est nécessaire. Les fichiers déjà disponibles restent inchangés :
générer un nouvel export pour obtenir les montants arrondis. Aucun déploiement
distant ni benchmark massif n'a été exécuté.
