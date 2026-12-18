# Correction du statut comptable du JDD exporté

18 décembre 2026.

## Cause

Dans `reconciliation/corrected_jdd.py`, la reconstruction ne remplaçait le
statut source que si la décision portait une instruction explicite SET/CLEAR
sur ce champ. Une validation automatique ou manuelle conservant le statut
avec KEEP pouvait donc restituer les montants et pièces validés tout en
laissant « Envoyé SAGE ».

## Correction

Pour une ligne source « Envoyé SAGE », la reconstruction restitue désormais
« Comptabilisé » si les affectations individuelles validées et encore
effectives couvrent exactement le montant retenu de cette ligne.

Le moteur réutilise les preuves déjà contrôlées par `DecisionBatch.effects()` :
validation courante, affectations actives, cohérence des montants et cadrage.
Cela couvre également les liens manuels d'inventaire et les validations
collectives, sans déduire le statut d'une simple validation globale du groupe.

Sans affectation effective, après annulation/révocation ou en cas de couverture
partielle, le statut source « Envoyé SAGE » est conservé. Une décision à zéro
sans écriture affectée ne suffit pas à déclarer la ligne comptabilisée. Les
distributions incohérentes continuent à bloquer l'export selon les gardes
existantes. Les autres statuts suivent leur restitution antérieure.

La modification porte uniquement sur la restitution du statut dans le moteur
commun : sources Atlas inchangées, contrat de 31 colonnes conservé, aucune
modification des rapprochements, validations, montants, workers, interfaces
ou infrastructures. Tous les parcours utilisant ce moteur bénéficient de
la même règle.

## Vérification ciblée

Les tests existants ont été complétés avec les assertions de statut ; un seul
nouveau scénario vérifie une validation de 60 sur une ligne de 100.

- Validation automatique et validation manuelle avec statut KEEP.
- Validation reconduite, réouverture en brouillon et rejet.
- Proposition non validée et validation partielle : statut source conservé.
- Affectations individuelles 60/40 sur plusieurs lignes, puis annulation
  d'une seule ligne ; validation collective et ligne ventilée sur deux pièces.
- Sources `data`/`jdd_source` inchangées ; assertions existantes sur montants,
  pièces, dates, commentaires, précision, restitution Excel et 31 colonnes.
- Aucune requête supplémentaire par ligne dans le test existant.

Commande depuis la racine, SQLite de test isolé :

```powershell
$env:IMPORT_TEST_POSTGRES='0'
$env:MATCHING_STORAGE_BACKEND='filesystem'
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py test reconciliation.test_corrected_jdd.ReconstitutionTests reconciliation.test_corrected_jdd.LinkedReconstitutionTests --settings=config.import_test_settings --noinput
```

**17 tests réussis en 3,979 secondes**, contrôle système Django sans anomalie.
Ruff et `git diff --check` réussis. Aucun benchmark massif ni test des
infrastructures distantes lancé.
