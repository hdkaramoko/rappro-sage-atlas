# Export du JDD corrigé — audit des lots 0 et 1

Audit du 13 décembre 2026. Document préalable à l'implémentation. Aucun import,
réimport, recalcul de cadrage ou déploiement n'est autorisé par cette recette.

## Conclusion fonctionnelle

L'export complet ne peut pas être activé sur le seul contrat JSONL actuel.
Le JDD brut n'est pas reçu par Django ; les photographies d'inventaire perdent
des colonnes présentes dans le fichier brut. Remplir ces colonnes par des blancs
ferait perdre des données sans pouvoir distinguer absence source et perte de transport.
Un XLSX partiel ne doit donc pas être annoncé comme utilisable pour la clôture.

Les questions sur l'enrichissement futur du contrat et sur les références multiples
sont soumises à l'utilisateur. En attendant, les composants indépendants (contrat
des colonnes, sérialisation Excel, vérification de complétude) peuvent être développés.

## Parcours et preuves dans le code

1. `reconciliation/config.py` définit les colonnes typées JDD/ZLISTPJT.
   `reconciliation/exporters/excel.py:canonical_atlas` sélectionne les colonnes
   de restitution moteur ; ce schéma n'est pas le contrat des 31 colonnes demandé.
2. `reconciliation/multiples.py:inventory_rows` photographie 12 champs canoniques
   (dont `sage_label`), avec Decimal à deux décimales pour les charges.
   `reconciliation/exporters/review.py:export_review_bundle` transmet cet inventaire,
   le BAP et trois champs complémentaires `ATLAS_CONTEXT`. Il conserve toutes les
   lignes Atlas du périmètre annuel, indépendamment de leur statut de rapprochement.
3. `reconciliation/campaigns.py:normalize_inventory` côté Django ne conserve que
   les huit champs principaux, les trois champs EXTRA_INVENTORY, le libellé SAGE,
   le BAP et les trois champs ATLAS_CONTEXT. Le JSON immuable est
   `CampaignInventory.data`. Les lignes absentes de la nouvelle extraction sont
   historisées avec `present=False` et ne doivent pas être exportées.
4. L'identité stable est projet/exercice/Id : `inventory_key` et
   `imports_app/services.py:build_business_key`. La contrainte unique porte sur
   campagne/business_key. Ne pas joindre uniquement sur Id entre projets ou exercices.
5. `CampaignReview.source/decision` fige les revues par campagne ; les objets
   `ReconciliationTransaction` et `LineReview` sont des projections courantes mutables.
   `campaigns.py:decision_record` conserve état, fraîcheur, valeurs effectives,
   origine, auteur, version et affectations. `ReviewEvent` conserve l'historique.
6. `review.py:effective` résout KEEP/SET/CLEAR sur les quatre champs décisionnels.
   `review.py:is_current` vérifie la signature. VALIDATED et current sont requis
   conjointement ; DRAFT/REJECTED ne prouvent pas un rapprochement actif.
   `revision.py:reopen_review` repasse explicitement en DRAFT et libère les effets
   via les services existants : ne pas ressusciter une validation ancienne du journal.
7. `business.py:source_amount/retained_amount` applique la politique de campagne,
   les corrections actives et les liens incomplets courants. DUPLICATE retient zéro.
   `business_calculation.py:business_inputs` invalide les affectations périmées.
8. `global_control.py:campaign_controls` travaille par lots, distingue les décisions
   figées et courantes, vérifie les contributions et leurs sommes individuelles.
   `accounting.py:refresh_project` matérialise les agrégats ; ne jamais l'appeler
   depuis un export en lecture. Les `confirmed_allocations` sont des contributions
   individuelles, jamais le total du groupe à répéter.
9. `intercampaign.py` reporte séparément corrections et validations compatibles ;
   une preuve devenue incompatible reste à réexaminer. Ne pas lire une décision
   de la campagne courante pour reconstruire une campagne historique.
10. Les ODS générés sont `GeneratedSalaryLine` et `SalaryContribution` : le périmètre
    effectif de campagne est la contribution `included=True`, avec sa ligne active.
    Le `pk` technique et `entry_ref` ne sont pas un Id Atlas.

## Contrat colonne par colonne

Dans ce tableau « absent » signifie absent de l'inventaire canonique actuel, pas
nécessairement absent du JDD brut. `normalize_inventory` est la preuve de
disponibilité en base. Une valeur optionnelle vide est différente d'une clé perdue.
Les tests indiqués constituent la recette attendue, pas des succès déjà exécutés.

|Col.|Intitulé exact|Type Excel|Source/présence en inventaire|Traitement, priorité, manque|Test de recette|
|---|---|---|---|---|---|
|A|Code projet|texte|project_code, oui|source stable, obligatoire|projets distincts|
|B|Année|entier|fiscal_year, oui|exercice source, obligatoire|2026|
|C|Date début|date|absent|source brute requise ; pas de date inventée|date/vide|
|D|Date fin|date|absent|source brute requise|date/vide|
|E|Code ligne budgétaire|texte|absent|source brute requise, préserver 001|zéro initial|
|F|Libellé ligne budgetaire|texte|absent|source brute requise|accents|
|G|Nom du tiers|texte|absent|source brute ; enrichissement Sage seulement certain|tiers multiples|
|H|Libellé SAGE|texte|sage_label, oui v3 récent|source, puis attribut validé certain|divergence|
|I|Code tiers SAGE|texte|sage_third_party_code, oui v3|source, puis attribut validé certain|001|
|J|Nature de dépense (SAGE)|texte|absent|source brute ou Sage validé certain|nature divergente|
|K|Nature de dépense (ATLAS)|texte|absent|source brute requise|pas de copie de J|
|L|N° BAP (SAGE)|texte|display_bap, optionnel|source ; ne pas créer un BAP depuis une pièce|BAP 001|
|M|Statut BAP|texte|bap_status, oui|décision effective explicite avant source ; pas de conversion globale|Envoyé conservé|
|N|Date comptable|date|accounting_date, oui|décision effective ; multiples à arbitrer ; zéro sans preuve ne crée rien|dates multiples|
|O|N° pièce SAGE|texte|sage_document_number, oui|décision effective ; multiples à arbitrer|pièces 30+70|
|P|Pièce comptable justificative|texte|absent|source brute requise ; ne pas confondre avec O|valeurs distinctes|
|Q|Total charges projet (€)|décimal|total_project_charges, oui|source ; champ cible des corrections à confirmer selon politique|60+40|
|R|Total charges SAGE (€)|décimal|total_sage_charges, oui|montant individuel effectif selon règle établie ; zéro numérique|zéro/vide|
|S|Ecart comptable|décimal|absent|source sans traitement ; recalcul Q-R proposé après traitement ; arrondi à arbitrer|Q=100 R=90|
|T|Ecart vérifié|texte|absent|source ; une validation ne vaut pas contrôle explicite de l'écart|validation sans T|
|U|Commentaires sur écart|texte|absent|source préservée + justification, règle d'affectation à confirmer|ne pas écraser|
|V|Montant refacturable (€)|décimal|rebillable_amount, oui|ATLAS_CONTEXT alias Montant refacturables, sans arrondi|six décimales|
|W|Marge (€)|décimal|absent|source brute requise ; aucun calcul implicite|négatif/vide|
|X|MBO|texte proposé|absent|type source à constater ; ne pas convertir implicitement|type brut|
|Y|Nb unités prévues|décimal|absent|source brute distincte de Nombre d'unités/unit_count ; ne pas substituer|deux nombres différents|
|Z|Prix unitaire prévu|décimal|planned_unit_price, oui|sans arrondi automatique|six décimales|
|AA|Commentaires|texte|absent|source brute, distinct de U|U et AA distincts|
|AB|Date d'import|date/heure|absent|date source ; jamais first_imported_at de Django|date historique|
|AC|Modifié par|texte|absent|auteur source ; ne pas substituer silencieusement l'exportateur|auteur source|
|AD|Modifié le|date/heure|absent|date source ; métadonnées décisionnelles à arbitrer|date historique|
|AE|Id|texte|source_id, oui|identité source ; générée sans faux Id Atlas|001, générée|

## Arbitrages indispensables

|Sujet|Exemple et impact|Options|Recommandation proposée|
|---|---|---|---|
|Perte des colonnes|Date début et commentaires présents en JDD mais non transmis : blancs impossibles à certifier|enrichir futures campagnes ; reprise depuis source contrôlée ; export incomplet|enrichissement versionné, blocage explicite des anciennes campagnes ; aucune réimportation|
|Pièces et dates multiples|une ligne 100 = pièce A 30 au 01/01 + B 70 au 02/01|bloquer ; champs divergents vides et détail en U ; concaténer|champs divergents vides avec références détaillées en U, uniquement après accord|
|Q/R et correction|Q=120, R=100, correction retenue 90 avec politique total_sage_charges|changer R seul ; changer Q et R ; appliquer champ selon statut|suivre le champ métier réellement corrigé, conserver l'autre source ; confirmer le contrat Q/R|
|Écart|Q=100 R=90 : +10 ou -10 ; R absent : 100 ou vide|Q-R arrondi ; source ; autre convention|Q-R au centime HALF_EVEN comme accounting_state ; vide si un opérande manque ; confirmation requise|
|T et commentaires|rapprochement validé de 100 sans contrôle explicite d'écart|T inchangé ; T Oui automatique|T source inchangé ; justification en U et AA source inchangé|
|Ligne générée|ODS 100 sans Id Atlas|AE vide ; identifiant artificiel|AE vide ; convention à confirmer avant activation|
|Révision|validé 100 puis DRAFT : l'ancien 100 est dans ReviewEvent mais libéré du cadrage|restaurer ancienne validation ; revenir à source|suivre l'effet réel du cadrage, source et éventuelle correction indépendante encore active|

## Habilitations et exploitation

`campaign_views.py:projects_for/inventory_for` centralise les portefeuilles.
L'export doit refuser toute sélection vide ou hors droits, et une sélection
« tout » doit être explicite. Revalider compte actif et portefeuille au lancement,
à la génération et avant délivrance. Les filtres Département utilisent les
`CampaignDepartment` historisés ; un chevauchement ne doit pas dupliquer les projets.

`imports_app/storage.py` fournit stockage privé local/PVC ou S3 Cellar, avec budgets
de reprise. Ce service appartient aux imports : ne pas saturer leur worker avec
des exports. Aucune file d'export dédiée constatée. Le mode synchrone ou différé
doit être décidé après mesures représentatives ; aucun disque local partagé
supposé entre instances. PostgreSQL doit utiliser une lecture cohérente ou le
verrou campagne partagé avec les écritures ; SQLite nécessite une photographie
transactionnelle. Le compteur ImportRevision est maintenu par des triggers SQLite,
ce n'est pas une garantie portable à lui seul.

Le fichier devra être temporaire privé, finalisé avant délivrance, supprimé sur
échec/interruption et invalide en cas de révision incohérente. Maximum : 1 048 575
lignes de données, sans découpe et sans troncature. Pas de dépendance XLSM.

## Comparaison au cadrage

Ne pas comparer directement la somme R de toutes les lignes au total Sage exhaustif :
les écritures uniquement Sage ne figurent pas dans un JDD reconstitué, les Envoyé non
validés ne sont pas confirmés et des lignes Atlas exclues du cadrage restent présentes.
`accounting.py` expose `unattached_sage`, `excluded_sage`, `outside_atlas`,
`pending_initial` et `generated_salary`. La recette doit expliquer ces postes par
projet et campagne/révision identiques, sans tolérance masquant une erreur de restitution.

## Recette et état d'exécution

Les mesures réelles, commandes exécutées et tests des composants indépendants
seront consignés à la fin de ce document. L'activation complète reste conditionnée
aux arbitrages ci-dessus et à la disponibilité démontrée des colonnes sources.

### Constat sur les fichiers disponibles

`tools/audit_jdd_export.py` a lu les seuls en-têtes et la première ligne
d'inventaire du JSONL, sans afficher de données individuelles. Le JDD fourni a
trois feuilles, dont la première déclare 1 000 002 lignes et 47 colonnes ; cette
dimension Excel ne prouve pas le nombre de lignes métier non vides. Les 31
intitulés du contrat figurent dans son en-tête. Le JSONL du 06/12/2026 est v3,
avec inventaire Sage et plans ODG ; sa politique est `total_sage_charges`.
Il transmet 16 champs Atlas, dont Libellé ATLAS, Devise et Nombre d'unités qui
ne remplacent aucune des colonnes perdues du contrat. Il conserve donc 13 des
31 colonnes demandées ; 18 ne sont pas transportées. Notamment **Nb unités
prévues** et **Nombre d'unités** existent séparément dans le fichier brut.

`loaders/atlas.py:load_atlas` conserve les colonnes brutes en mémoire mais
déduplique globalement par Id (premier conservé), avant l'identité plus précise
de Django. Un Id contradictoire interprojets ne peut pas être récupéré depuis
le JSONL. Les conflits sont comptés dans `metadata.load_quality.atlas.conflicting_ids` :
ils doivent bloquer un export certifié, sans changement silencieux du loader.

Les champs supplémentaires présents dans `CampaignReview.source` ne suffisent
pas à réparer le problème : ils ne couvrent que les lignes avec proposition,
et non toutes les lignes du JDD. Leur utilisation comme repli doit être prouvée
colonne par colonne et ne peut pas créer des informations perdues en amont.

Pour les ODS historiques, `salary_assessment.py:sync_contributions` conserve les
contributions figées. Il faut donc respecter la photographie de campagne, sans
réinterpréter un historique à partir de la seule activité actuelle de la ligne.
L'état REVIEW peut garder une contribution dans le cadrage : son effet est à
exposer, et non à transformer en nouvelle validation.

### Modification minimale proposée, non appliquée sans arbitrage

Ajouter un bloc source versionné dédié aux 31 colonnes à chaque ligne
d'inventaire JSONL, avec un manifeste indiquant les colonnes réellement
présentes dans le JDD brut. Le stocker dans `CampaignInventory.data`, sans
modifier les signatures de rapprochement, clés, calculs, différences métier
ou données sources. Une clé absente exprime une perte ou une indisponibilité ;
une clé présente avec null exprime une cellule vide connue. Une campagne
ancienne sans bloc est explicitement non exportable dans ce mode.
Un enrichissement parallèle de l'inventaire ne nécessite pas de migration SQL,
mais nécessite une adaptation coordonnée exporteur/validation/import et des
tests de reprise. Aucun fichier existant ni campagne existante n'est modifié.

## Livraison intermédiaire et recette reproductible

Les règles non arbitrées ne sont pas implémentées. Aucun onglet de téléchargement
incomplet n'est activé. Le service de reconstruction et le parcours HTTP restent
à développer après les réponses métier et la validation de la voie d'enrichissement.
Les composants indépendants suivants sont disponibles :

|Fichier ajouté|Rôle|
|---|---|
|`docs/export_jdd_corrige_audit.md`|rapport préalable, couverture et arbitrages|
|`tools/audit_jdd_export.py`|inspection des schémas réels sans données individuelles|
|`reconciliation_contract/corrected_jdd.py`|31 en-têtes exacts, typage, contrôle des colonnes perdues|
|`app-suivi-reconciliation/reconciliation/corrected_jdd_excel.py`|écrivain séquentiel indépendant des modèles et HTTP|
|`app-suivi-reconciliation/reconciliation/test_corrected_jdd_excel.py`|sept tests de restitution et d'échec|
|`app-suivi-reconciliation/tools/measure_corrected_jdd_excel.py`|exemple synthétique et mesure reproductible|

Commandes exécutées depuis la racine, sauf la commande manage.py exécutée depuis
`app-suivi-reconciliation` :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe tools/audit_jdd_export.py
.venv/Scripts/python.exe manage.py test reconciliation.test_corrected_jdd_excel --settings=config.import_test_settings --noinput
app-suivi-reconciliation/.venv/Scripts/ruff.exe check reconciliation_contract/corrected_jdd.py app-suivi-reconciliation/reconciliation/corrected_jdd_excel.py app-suivi-reconciliation/reconciliation/test_corrected_jdd_excel.py app-suivi-reconciliation/tools/measure_corrected_jdd_excel.py tools/audit_jdd_export.py
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tools/measure_corrected_jdd_excel.py
```

Résultats : lecture des schémas réussie ; **7 tests réussis**, aucun problème au
contrôle système Django ; Ruff réussi. Les tests sont des SimpleTestCase et
n'ouvrent aucune base métier. Une première exécution de six tests puis de sept
tests avant le dernier ajustement avait également réussi. La première tentative
d'inspection via `python -c` a échoué sur les guillemets PowerShell ; elle a été
remplacée par le script reproductible ci-dessus. Les lectures exploratoires
`rg`/`Get-Content` et `git status/check-ignore` ont servi à l'audit ; les chemins
supposés inexistants ont été corrigés sans effet sur les sources.

L'écrivain vérifie la limite avant de consommer l'itérateur et contrôle le compte
final ; il ferme le temporaire en cas d'erreur ou d'interruption. Les chaînes
restent littérales. Les nombres dépassant la précision Excel de quinze chiffres
significatifs ou ses limites d'exposant sont refusés explicitement. Les cellules
sources ne sont jamais modifiées ; le test vérifie l'égalité avant/après.

Le script de mesure produit l'exemple
`.work_app/jdd-export/JDD_corrige_synthetique_20261213.xlsx` et les mesures dans
`.work_app/jdd-export/writer-measurement.json`. Le premier passage de 10 000 lignes
a mesuré 15,323 s avec tracemalloc, un pic des allocations Python de 473 926 octets,
un XLSX de 535 562 octets et 10 000 lignes relues. Ces mesures concernent uniquement
l'écrivain, sans SQL : elles ne permettent pas de choisir le mode de génération
de la fonctionnalité complète. Le script a été relancé après le contrôle de
précision ; la mesure finale est consignée ci-dessous.

Mesure finale : **10 000 lignes en 16,250 s**, tracemalloc activé ; pic des
allocations Python **460 096 octets**, taille XLSX **535 561 octets** ;
**10 000 lignes relues**, aucune requête SQL. Le pic mémoire total du processus
n'est pas mesuré. `git diff --check` a également réussi (les ajouts sont encore
non indexés ; cette commande ne vérifie pas leur contenu).

Recette locale : exécuter les tests puis le script de mesure ; ouvrir l'exemple
et vérifier la feuille unique, A1:AE1, les trois lignes synthétiques et les Id
à zéros initiaux. Pour la future recette métier, reprendre les six groupes de
tests obligatoires du prompt : décisions/révisions/reprises, affectations 60+40
et 30+70, droits et révocation, relecture du classeur, rapprochement expliqué
au cadrage, volumétrie et concurrence. **Ces tests métier, HTTP et plateformes
ne sont pas encore exécutés pour cet export.**

Aucune migration, installation, réimportation, écriture métier ou déploiement.
Pas de dépendance ajoutée ; openpyxl déjà utilisé. Aucun XLSM constaté dans les
fichiers du dépôt inventoriés : les en-têtes proviennent de l'annexe du prompt.
PostgreSQL, Onyxia et Clever Cloud restent à tester après le choix du parcours
de génération, de son stockage et de sa cohérence transactionnelle.
