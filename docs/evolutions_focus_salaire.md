# Évolutions du focus réaffectations de salaire

Le parcours distingue désormais le rapprochement avec une ligne Atlas existante
de la création d'une ligne Équinoxe. La confirmation du rapprochement réutilise
les allocations manuelles, leurs contrôles de capacité et leur historique.
Le verrou de campagne partagé empêche la génération et le rapprochement de
réussir successivement pour la même écriture.

La sélection propose la page seule ou tous les résultats filtrés, avec exclusions
conservées entre pages. Les filtres de contrepartie et de disponibilité sont
appliqués avant les compteurs et la sélection globale.

La fiche générée permet la modification du montant et la suppression, conserve
la source SAGE et présente un historique métier replié. La saisie accepte les
montants signés, zéro et jusqu'à neuf décimales, avec la limite du champ EUR
existant. Les règles de suspension et de réexamen entre campagnes sont conservées.
Une disponibilité partielle reste bloquée à la génération selon la règle existante.

## Préparation des données existantes

Après déploiement, exécuter depuis `app-suivi-reconciliation` :

```powershell
.venv/Scripts/python.exe manage.py prepare_salary_focus
```

Cette commande existante actualise les évaluations de la campagne courante,
notamment les disponibilités par écriture et les versions des candidates Atlas.
Elle ne réimporte pas les sources et ne recalcule pas les campagnes historiques.

## Vérifications

Les suites salariales, les allocations partielles, le cadrage et la reprise entre
campagnes ont été exécutés sur des bases synthétiques. Le test de concurrence
des allocations exige PostgreSQL et est ignoré sous SQLite ; les deux ordres
de confirmation génération/rapprochement sont vérifiés sous SQLite.

La recette Edge couvre deux pages, les sélections et exclusions, la recherche,
la confirmation, l'annulation au clavier, la fenêtre d'examen et la fiche générée.
Les captures sont enregistrées dans `.work_app/salary-ux-browser`.

La validation métier sur une campagne réelle reste à effectuer, notamment pour
les règles de montant et les cas Atlas refusés par les services existants.
