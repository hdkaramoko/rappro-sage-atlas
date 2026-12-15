# Lot 4C — Interface et téléchargement du JDD corrigé

Livraison limitée au 4C, le 15 décembre 2026. Branche `dev-feature-export`, HEAD
initial `4f132ed1a91f143a23deef24e6bf041974f9b04c`, arbre initial propre. Contrats et
rapports 4A/4B vérifiés. Les règles comptables et les migrations 0034 à 0038 sont
préservées ; aucune base applicative ni plateforme distante utilisée.

## Parcours livré

Navigation **Exports** → `/rapprochements/exports/`, avec prise en charge du préfixe
de l'application, notamment Onyxia. La page affiche la campagne courante publiée
et intégrale et sa date de référence (`generated_at`, sinon date de création).

L'utilisateur choisit départements et/ou projets, puis **Actualiser le périmètre**.
Les options de projets suivent les départements après cette actualisation.
Les départements couvrent leurs seuls projets autorisés ; une sélection de projets
supplémentaire applique une intersection. Les doublons sont neutralisés.
**Tout mon portefeuille** est un choix explicite. Une sélection vide ne s'élargit
jamais et ne produit aucun téléchargement. Les états sans campagne, sans projets,
sans lignes, en cours et en erreur sont affichés.

Le récapitulatif présente projets, observations Atlas présentes, lignes générées
et total, avec deux agrégats SQL. Aucun second parcours de reconstitution pour
l'aperçu. Les corrections sont appliquées via le 4B lors de la génération.
Une campagne ancienne sans complément reste exportable avec avertissement et
suffixe `_partiel`. Un vide source connu ne rend pas le fichier partiel. Le nombre
de colonnes perdues est indiqué seulement lorsqu'un manifeste le certifie.

La confirmation est un POST protégé par CSRF. Son périmètre est signé pendant
15 minutes, attaché au compte et à la campagne affichée. Les codes soumis doivent
correspondre exactement au périmètre signé ; tout ajout est refusé. Les droits
sont revérifiés au démarrage et avant délivrance, avec les mêmes portefeuilles et
règles d'administration que les consultations des données et commentaires.

Le bouton fonctionne sans JavaScript. Avec JavaScript, il affiche le travail en
cours, le succès ou le message d'erreur, puis redevient disponible. Le navigateur
reçoit un blob borné par la limite du fichier ; aucun HTML d'erreur n'est téléchargé
comme Excel. Les messages sont rendus comme texte.

## Génération et cohérence

`jdd_export.generate` consomme entièrement `reconstruct_jdd(..., batch_size=250)`
dans une transaction cohérente, adapte chaque ligne avec `row.as_source()` et
réutilise `write_corrected_jdd`. Le nombre de lignes est obtenu dans le même
instantané. `summary.finished` et le statut sont contrôlés avant finalisation.

PostgreSQL utilise **REPEATABLE READ, READ ONLY**. SQLite utilise son instantané
transactionnel depuis la première lecture. Les décisions sont celles de cet
instantané ; aucune révision globale fictive ou dépendance au compteur SQLite
n'est introduite pour PostgreSQL. Une correction métier concurrente ne mélange
donc pas deux états dans le flux.

Le garde partagé de conservation 3C est tenu pendant la lecture. Il empêche une
réduction sans prendre un verrou long de publication ni bloquer les corrections.
Une **connexion indépendante** vérifie ensuite campagne courante/publiée/intégrale,
compte actif, rôle administratif actuel ou portefeuille complet, maintenance et
absence de réduction en cours. Elle utilise le même serveur configuré ; ce point
de connexion doit cibler la base primaire, sans retard de réplication.
Une relecture dans le snapshot initial ne remplace jamais ce contrôle.

Le fichier reste un temporaire privé jusqu'à ces vérifications. `FileResponse`
en prend ensuite la fermeture en charge ; les exceptions, interruptions et
blocages tardifs ferment le fichier et nettoient le XML temporaire de l'écrivain.
Les réponses sont privées et `no-store`. Aucun lien public, objet durable partagé,
ZIP, macro, feuille technique ou nouvelle tâche d'import n'est créé.

Le classeur possède une feuille **JDD Retraité**, 31 en-têtes provenant de l'unique
`HEADERS`, ligne figée et filtres. Les contrôles existants de précision numérique,
cellules, textes littéraux et Id sont conservés. Une correction ciblée évite aussi
de supprimer une heure dans C/D/N ; une précision temporelle inférieure à la
milliseconde est refusée plutôt qu'arrondie silencieusement. L'exemple téléchargé
préserve notamment l'heure source en C2 et les zéros initiaux en AE2.

Pour `individual_distribution`, seuls des champs structurés sont ajoutés à
l'exception 4B : Id Atlas, retenu et somme déjà calculée. La vue ne recalcule aucune
part. Le cas synthétique **60,00 € / 59,99 €** affiche projet, Id et les deux montants,
puis refuse le fichier. Les décimales supplémentaires sont visibles si nécessaires
pour distinguer les valeurs. En cas de révocation, aucun diagnostic financier
n'est affiché. Une ventilation inconnue reçoit un message adapté.

## Mode retenu et prérequis

Génération **immédiate**, limitée par défaut à **1 000 lignes**, **20 secondes** de
budget applicatif coopératif et **32 Mio** de XLSX final. Les requêtes PostgreSQL
ont un timeout de 20 s ; la vérification indépendante borne connexion/requêtes à
3 s. Le budget est vérifié entre les lignes et après finalisation : ce n'est pas
un mécanisme de préemption d'un processus ni un timeout dur de compression.
La capacité est refusée dès l'aperçu et revérifiée au POST. Le plafond Excel absolu
reste 1 048 575 lignes ; aucun découpage silencieux.

Réglages : `JDD_EXPORT_MAX_ROWS`, `JDD_EXPORT_MAX_SECONDS` (maximum 20),
`JDD_EXPORT_MAX_BYTES`, validés au chargement des settings. L'essai ciblé à la
borne de 1 000 lignes synthétiques d'un projet prend environ **1,4 s / 101 ko**
sur PostgreSQL local et **1,25 s** sur SQLite. Ces observations ne dimensionnent
pas un portefeuille réel avec de nombreux projets ou longs commentaires.

Sur **Onyxia et Clever Cloud** : aucun nouveau service, migration, worker d'export
ou accès Cellar requis. Il faut déployer le code, collecter les statiques,
disposer d'un répertoire temporaire privé accessible au processus web et vérifier
les délais HTTP/proxy, l'espace temporaire et la connexion de base indépendante.
Le fichier est généré et lu par le même processus : aucun disque local partagé
entre instances n'est supposé. Les prérequis n'ont **pas été vérifiés sur les cibles**.

Les gros portefeuilles dépassant le mode immédiat doivent être réduits par filtres.
Aucun exécuteur d'export différé fiable identifié dans l'existant n'est réutilisé
artificiellement ; aucune tâche ne reste en attente d'un import. Un traitement
différé et son stockage partagé exigeraient une intervention distincte.

## Recette exécutée et livrables

- **10 tests HTTP réussis sur PostgreSQL 18.7 jetable**, plus deux témoins ciblés
  4A/4B : génération-source réelle et arbitrage des parts. Total 12/12, aucun ignoré.
- Sur SQLite : **8 tests HTTP réussis**, les deux scénarios concurrents PostgreSQL
  sont explicitement ignorés ; **8 tests d'écrivain Excel réussis**. Les corrections
  de date ont aussi été revérifiées avec l'écrivain et le téléchargement PostgreSQL
  (9/9). Le diagnostic précis et le POST CSRF valide ont été rejoués seuls ensuite.
- Les tests comparent les 31 valeurs au contrat 4B, ouvrent le XLSX authentifié,
  vérifient unions/intersections et refus, avertissement et blancs hérités,
  limite sans fichier géant et nettoyage après émission d'une première ligne.
- Le scénario PostgreSQL commit réellement une nouvelle campagne depuis une autre
  connexion : le snapshot lit encore l'ancienne comme courante, tandis que le
  contrôle indépendant refuse la délivrance. La révocation du portefeuille pendant
  la génération ferme également le fichier finalisé. L'exclusion de conservation
  est vérifiée par un vrai essai de verrou exclusif concurrent refusé.
- **Edge sans fenêtre, 390 et 1440 px** : filtres, libellés accessibles, absence de
  débordement, données CSRF/projets, état occupé, téléchargement et erreur vérifiés
  sur la page synthétique rendue. Le transport du navigateur est simulé dans ce
  contrôle ; le téléchargement HTTP authentifié est testé séparément avec Django.
- Ruff ciblé, vérification des migrations sans modification et `git diff --check`
  réussis. Aucun import complet, benchmark général, suite exhaustive ou déploiement.

L'exemple **`examples/lot4c/JDD_corrige_P_20261215.xlsx`** est le vrai corps reçu
par le parcours HTTP authentifié sur les données synthétiques 4A, après le correctif
de fidélité des dates. Ce fichier peut être ouvert sans l'application.

Reproduction depuis la racine avec le Python applicatif et le runner existant :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe tools/lot1_import_runner.py start --output .work_app/lot4c
app-suivi-reconciliation/.venv/Scripts/python.exe tools/lot1_import_runner.py test reconciliation.test_jdd_export_http reconciliation.test_corrected_jdd.LinkedReconstitutionTests.test_tolerated_assignment_difference_is_an_explicit_arbitration reconciliation.test_jdd_source.SourceTransportTests.test_real_generator_persistence_and_fidelity --output .work_app/lot4c --log postgres-final
app-suivi-reconciliation/.venv/Scripts/python.exe tools/lot1_import_runner.py test reconciliation.test_corrected_jdd_excel reconciliation.test_jdd_export_http --engine sqlite --output .work_app/lot4c --log sqlite-final-dates
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tools/check_jdd_export_browser.py .work_app/lot4c/preview.html
app-suivi-reconciliation/.venv/Scripts/python.exe tools/lot1_import_runner.py stop --output .work_app/lot4c
```

Journaux des essais sous `.work_app/lot4c` : erreurs intermédiaires de fixture
et de fermeture SQLite corrigées ; le rendu navigateur hors ligne a été adapté
au préfixe `/proxy/8000/`. Docker arrêté initialement a été démarré avec autorisation
pour la recette jetable. Aucune donnée ni configuration métier réelle modifiée.

## Mesures de capacité complémentaires

La campagne à 10 000, 30 000 et 300 000 lignes, seule puis à deux exports
simultanés, et la proposition de traitement différé sont documentées dans
[le dimensionnement des exports](lot_4c_dimensionnement_exports.md), avec
[les mesures détaillées](lot_4c_mesures_exports.json). Aucun worker n'est
implémenté par cette étude ; les plafonds de configuration restent inchangés.
