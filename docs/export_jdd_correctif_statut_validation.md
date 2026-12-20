# JDD corrigé — statut fondé sur la validation effective

20 décembre 2026. Correctif sur `dev`, sans déploiement distant.

## Correction apportée

La reconstruction ne compare plus le total des affectations SAGE au montant
Atlas retenu pour déterminer le statut. Pour une ligne source « Envoyé SAGE »,
les affectations retournées par `DecisionBatch.effects()` entraînent désormais
la restitution « Comptabilisé ».

Ce service vérifie déjà la validation courante et effective, ou le lien manuel
d'inventaire actif, les réservations confirmées, les références SAGE, leur
périmètre et leur distribution. Sans ces affectations effectives, le statut
source est conservé. Une décision à zéro sans affectation ne suffit pas.

Les validations partielles sont traitées comme les autres décisions acquises :
60 € validés et affectés pour 100 € Atlas donnent « Comptabilisé ». Même résultat
avec un écart positif ou négatif. Aucune tolérance ni nouvelle notion de
complétude n'est ajoutée à l'export.

Les contrôles parts/montant de décision, parts/montant du lien manuel,
fraîcheur, révocation, correction et appartenance à la campagne sont conservés.
La suppression concerne seulement l'égalité supplémentaire Atlas/SAGE.

## Propositions non effectives et sources

Les vérifications ciblées confirment qu'une proposition non validée ou refusée,
une validation révoquée ou périmée n'injecte ni montant, ni pièce, ni date SAGE
dans la restitution. Une confirmation comptable déjà présente dans Atlas, sans
validation Équinoxe, conserve « Envoyé SAGE » et ses informations source.

Le nouveau test compare la ligne complète exportée avant validation avec la
ligne après refus, révocation puis péremption : elles sont identiques, y compris
le montant SAGE initial de 35 €, la pièce `ATLAS-ORIGINE` et sa date.
Aucune anomalie supplémentaire de restitution n'a été identifiée dans ces cas ;
aucune correction de ce parcours n'a donc été nécessaire.

Les tests vérifient également que les données Atlas `data` et `jdd_source`
restent inchangées. Aucun montant ni décision existante en base n'est modifié.

## Fichiers modifiés

- `app-suivi-reconciliation/reconciliation/corrected_jdd.py` : condition du statut.
- `app-suivi-reconciliation/reconciliation/test_corrected_jdd.py` : adaptation du
  test partiel, deux nouveaux tests et assertion de groupe partiellement validé.
- `docs/export_jdd_correctif_statut_validation.md` : ce compte rendu.

## Tests ciblés

Les deux classes existantes de reconstruction couvrent : AUTO avec égalité,
AUTO avec écart accepté, validations manuelles 60/100, 99,99/100 et 120/100,
reprise intercampagnes, groupe avec lignes validées et non validées, annulation,
refus, proposition non validée, péremption, confirmation Atlas seule et
conservation des sources. Les assertions existantes sur montants, pièces,
dates, écarts, commentaires, restitution Excel et contrat de 31 colonnes
restent actives, ainsi que les refus de distributions incohérentes.

Le cas synthétique `23REX0C068`, identifiants `1586799` et `1586792`, utilise
332,6705 € Atlas et 332,66 € SAGE. L'importeur réalise effectivement une
validation AUTO via MATCH_AMOUNT : le montant normalisé de 332,67 € respecte
la tolérance existante de 0,01 €. Aucun seuil ni résultat de validation n'est
simulé. Les deux lignes deviennent « Comptabilisé », avec montant, pièce,
date et écart de 0,01 € vérifiés. Ce scénario ne prétend pas identifier la règle
de validation historique réellement utilisée en production.

Commande depuis la racine, SQLite synthétique isolé :

```powershell
$env:IMPORT_TEST_POSTGRES='0'
$env:MATCHING_STORAGE_BACKEND='filesystem'
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/manage.py test reconciliation.test_corrected_jdd.ReconstitutionTests reconciliation.test_corrected_jdd.LinkedReconstitutionTests --settings=config.import_test_settings --noinput
```

**19 tests réussis en 4,005 secondes.** Après ajout des assertions de péremption
et de groupe mixte, les deux tests concernés ont été rejoués : **2 réussis en
0,813 seconde**. Ruff et `git diff --check` réussis ; contrôle système Django
sans anomalie. Aucun benchmark massif ni export réel lancé.

## Réserves et déploiement

La base réelle des deux lignes signalées n'a pas été consultée. Les plateformes
distantes et la concurrence PostgreSQL n'ont pas été testées pour ce correctif
de restitution. Aucun changement de règle de validation, de tolérance,
d'interface, de worker, d'infrastructure ou de schéma de base n'est nécessaire.

Après intégration et validation, déployer la même version du code sur le web et
les exécuteurs d'export via la procédure habituelle. Aucune migration ni reprise
des validations n'est requise. Les fichiers déjà générés restent inchangés :
il faut générer un nouvel export pour bénéficier du correctif. Aucune de ces
opérations de déploiement n'a été exécutée ici.
