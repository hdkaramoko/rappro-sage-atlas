# Lot 1 ter — Correctifs ciblés, 13 décembre 2026

**A validé et conservé. B conservé uniquement pour l'ordre des reprises démontré instable.** Les deux parcours collectifs restent sans correction : leur déclencheur précis n'est pas établi. Aucun feu vert général de non-régression ou de production.

Référence : état local intégrant le lot 1, HEAD `1339ddd41dc0ff51b4db3a946629c83b1f91a00d`, branche `dev-feature-export`. Travaux précédents préservés ; aucune reprise de l'audit. Les trois fichiers applicatifs du lot 1 gardent leurs empreintes initiales.

## A — Remplacement ODG

Dans `reconciliation/business.py`, `confirm_inventory_link` relit après `_finish` les clés de toutes les écritures sélectionnées, par PK et campagne, sous la transaction et le verrou existants. Deux lectures groupées bornées remplacent l'utilisation d'instances périmées ; aucune requête par ligne. Une écriture manquante, une clé vide ou un contrôle absent entraîne un refus avec rollback. `_assert_capacity` reste exécuté et refuse toujours un contrôle indéterminé ou une surconsommation.

Les deux tests d'origine passent sans modification, sur PostgreSQL et SQLite. Le second atteint N+1 : décision manuelle protégée avant cascade, aucune nouvelle association automatique. Les captures confirment une seule allocation de 100 € par photographie, sur des écritures SAGE distinctes par campagne ; le LINK historique et le CARRY suivant subsistent.

Le témoin HTTP confirme un groupe de 100 € composé de deux écritures de 60 et 40 €. Le témoin de capacité réserve 60 € puis 40 € pour deux utilisateurs différents ; le dernier euro est refusé et tous les objets restent identiques après refus. Un seul cas supplémentaire injecte trois défauts après recalcul (écriture hors campagne, contrôle absent, contrôle indéterminé) : refus et rollback intégral dans chaque sous-cas. Il couvre le risque précis de validation incomplète introduit par la relecture groupée.

Droits, versions, remplacement explicite, seuils, signes, réservations, cascade et transactions inchangés. Le parcours collectif différant le recalcul n'est ni modifié ni testé dans ce lot.

## B — Ordre des reprises et signatures

Dans `reconciliation/intercampaign.py`, `carry_decisions` ordonne le dictionnaire des sources par clé métier complète, avant de construire les plans. La sélection des origines historiques reste inchangée ; la capacité et les conflits restent arbitrés en ensemble, sans gagnant imposé. Le SQL DISTINCT, ses colonnes, la multiplicité et les sommes ne changent pas. Le parcours historique qui donne priorité aux corrections reste intact.

Un cas complémentaire réutilise intégralement le scénario `PartialAllocationTests.test_shared_parts_carry_to_unchanged_campaign`. L'ancien service, extrait de la référence Git locale immuable et vérifié identique au code de départ, produit d'abord une reprise dans l'ordre inverse. Le service corrigé reprend ensuite ces décisions avec deux ordres d'entrée équivalents, sur deux bases fraîches.

**Zéro différence entre les preuves brutes des deux ordres**, sans normalisation des PK, listes, dates, événements ou signatures. Parts exactes 630/945 €, reliquat nul, décisions courantes et historique antérieur inchangé. Le cas change ensuite réellement l'écriture SAGE de 1 575 à 1 576 € : les deux décisions passent à réexaminer, sans allocation active dans la nouvelle campagne. Ce complément couvre spécifiquement compatibilité des anciennes signatures et détection d'un vrai changement après stabilisation.

Les signatures historiques ne sont pas réécrites. Les nouvelles bases de fraîcheur sont produites par les services existants lors de la reprise ; aucune règle d'équivalence de signature n'est ajoutée.

Les deux tests collectifs demandés passent, mais cela ne résout pas leurs variations constatées au lot bis. Les listes de contributions/provenances et les autres lectures DISTINCT peuvent aussi manquer d'ordre ; aucune modification supplémentaire n'est livrée sans preuve de compatibilité. Le gagnant d'une concurrence légitime n'est pas déterminisé.

## Recette et livraison

| Recette finale | Résultat |
|---|---|
| PostgreSQL : deux tests ODG d'origine, trois témoins de sécurité, trois scénarios B demandés | 8 réussis |
| SQLite : les deux seuls tests ODG d'origine | 2 réussis |
| PostgreSQL : compatibilité ancien service, ordre direct puis inverse, vraie invalidation | 1 + 1 réussis |

Aucun ignoré. Un passage intermédiaire A seul a également réussi les huit tests. Les premiers passages ont échoué sur un import Python manquant dans mon correctif ; il a été corrigé puis rejoué, sans changement d'attendu. Journaux conservés sous `.work_app/lot1ter`.

PostgreSQL 18 jetable vérifié, SQLite en mémoire, fichiers/stockage temporaires, DEBUG désactivé ; timeout de processus 180 s et délais SQL/verrou explicites. Le conteneur est supprimé. Aucun benchmark, suite générale, test worker/ODS sans rapport, import réel, base applicative, déploiement, migration, index ou lot 2.

Commandes exécutées depuis la racine avec `app-suivi-reconciliation/.venv/Scripts/python.exe` :

```text
-m tools.lot1ter_run start
-m tools.lot1ter_run test --suite main --name final-main
-m tools.lot1ter_run test --suite odg-sqlite --name odg-sqlite-import-fixed
-m tools.lot1ter_run test --suite order --order forward --name carry-forward
-m tools.lot1ter_run test --suite order --order reverse --name carry-reverse
-m tools.lot1ter_run stop
-m tools.lot1ter_verify
```

Les noms d'exécution existants ne sont pas écrasés. Les labels complets sont dans chaque `command.json` et dans les constantes ODG/TARGETS réutilisées du lot bis. Le vérificateur lit uniquement les artefacts ; il confirme les montants par campagne, l'historique, l'égalité brute et la conservation du lot 1. Ruff passe sur les trois nouveaux outils ; zéro nouveau diagnostic dans les deux fichiers applicatifs (72 et 1 diagnostics préexistants). `git diff --check` passe.

Fichiers du lot : les deux fichiers applicatifs cités ; `tools/lot1ter_run.py`, `tools/lot1ter_cases.py`, `tools/lot1ter_verify.py` ; ce rapport. Aucun test existant modifié. Les témoins historiques de diagnostic, dont celui qui attendait le défaut HTTP, restent intacts ; leurs fixtures sont réutilisées pour vérifier le comportement corrigé.

Retour arrière séparé : patches `.work_app/lot1ter/volet-A.patch` et `volet-B.patch`, à vérifier avec `git apply --reverse --check` avant application inverse. Aucun retour arrière global exécuté.

**Recommandation lot 2 :** le remplacement ODG ne bloque plus les scénarios vérifiés et la reprise ordonnée est compatible avec l'ancien ordre testé. Les réserves sur les collectifs et les variations supplémentaires du lot bis subsistent ; leur arbitrage reste nécessaire avant une clôture sans réserve. Aucun effet de perte de décision existante observé sur ce périmètre, sans extrapolation aux scénarios non testés.
