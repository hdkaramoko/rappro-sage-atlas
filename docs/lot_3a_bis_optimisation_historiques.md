# Lot 3A bis — Optimisation des historiques

1. **Poste principal : contenus recopiés**, pas événements AUTO. Sur les mesures 3A, entre campagnes 2 et 4, HistoryEvidence gagne 311 296 octets et HistorySource 278 528 ; ReviewEvent reste stable. Les contenus SAGE identiques et le JSON source Atlas sont désormais partagés, avec identités et états propres à chaque occurrence conservés séparément.
2. **AUTO inchangée, coût marginal historique tous coûts concernés inclus : 3 435 → 1 152 octets par clé et actualisation**, soit −66,5 %. Pente mesurée entre campagnes 2 et 4 sur 192 clés. La référence 3A à 96 clés donnait 3 072 octets : tailles, libellés et allocation de pages diffèrent ; seul le nouvel essai apparié A/B fonde le gain annoncé.
3. **Gain physique cumulé à la quatrième campagne : 1,237 Mo en AUTO, 1,229 Mo en mixte**. Cela représente respectivement **6,6 % et 4,7 % de toutes les tables reconciliation**, ou 41,7 % et 39,4 % des trois tables History*. Le léger surcoût initial de 65 536 octets est amorti dès la deuxième campagne. Les valeurs à 12 campagnes sont des projections ; aucun espace existant n’a été libéré.
4. **Actions humaines et reprises préservées sur le périmètre vérifié** : comparaison individuelle des faits, événements, dates, signatures, montants, parts et cadrage sans écart métier. Le mixte conserve 30 CampaignAction et 193 ReviewEvent dans les deux versions ; les 32 variations SAGE sont détectées dans les deux versions. Aucun événement AUTO supprimé.
5. **Lot 3B toujours bloqué indépendamment du gain** : anciens écrans/exports, FK, contextes hérités incomplets, sources exactes encore nécessaires et consommateurs non observables. Les 4/5 Go ne sont pas garantis faute de socle et de pics réels de la cible. Aucune autorisation de nettoyage.

Mo = 1 000 000 octets ; Go = 1 000 000 000 octets.

## Référence et représentation retenue

Branche `dev-feature-export`, HEAD initial `6f33a78e5ce6cddd9384cbcfd80c1e3a392b2613`. Le lot 3A était **local et non commité** : A est l’archive de ce commit **recouverte de tous ces fichiers locaux**, capturée avant modification. Manifestes et empreintes : `.work_app/lot3abis/reference.json`, sources A sous `.work_app/lot3abis/A`. Le simple HEAD ne constitue pas la référence. Rapports 3A, 2 et 1 ter consultés ; correctifs ODG, ordre des reprises et travaux antérieurs conservés.

Les deux pistes sont retenues sans nouvelle table ni migration. HistoryEvidence reçoit des contenus immuables identifiés par format et empreinte déterministe. Une projection version 2 référence directement ces contenus ; aucune chaîne hebdomadaire supplémentaire à parcourir.

| Partageable | Reste propre à l’occurrence/campagne |
|---|---|
| SAGE : `record_id`, `entry_ref`, `project_code`, `fiscal_year`, `document`, `control_key`, `ods_scope`, `amount`, `eligible`, `data` intégral | PK SAGE dans la clé de la map ; campagne exacte dans la projection signée et vérifiée |
| Atlas : `CampaignInventory.data` intégral, sans filtrer ses valeurs | PK, campagne, clé métier, projet/exercice/Id, présence, changement/différences, version métier, clés de contrôle et masque Sage |
| Contenu strictement égal, formats `sage-content-v1` / `atlas-data-v1` | Corrections, acteurs, commentaires, liens, allocations, événements, réexamens, provenance et filiation |

Tous les champs concrets SAGE sont explicitement répartis ; un champ nouveau non classé entraîne un refus, jamais un abandon silencieux. Le modèle reconstitué retrouve exactement sa PK et sa campagne, même si le contenu est partagé. Chaque occurrence reste distincte ; ni droits, disponibilité, réservation ou décision ne sont mutualisés. Le pool ne repose ni sur le seul numéro de pièce, ni sur le seul montant.

Les empreintes antérieures ne sont pas modifiées. L’égalité JSON exacte est contrôlée avant réutilisation, sans confusion Python entre booléen et nombre ; signes, nulls, chaînes et décimales sont conservés. Une course d’insertion vérifie à nouveau les contenus et réessaie les seuls manquants dans des savepoints bornés. Les producteurs bulk restent transactionnels. Aucun cache global ajouté ; requêtes par lots de 500, sans requête par ligne. Le contrat existant des services de reprise conserve sa matérialisation des sources nécessaires.

Les projections version 1 de 0034, les preuves historiques sans nouveau format et les événements hérités restent lisibles. Un contenu absent, incohérent ou non reconnu impose le repli exact ou le blocage. Le simulateur résout les nouveaux pointeurs et compte toujours chaque relation physique une seule fois. Sa transaction PostgreSQL reste strictement en lecture seule.

## Mesures appariées

Deux instances PostgreSQL 18 jetables indépendantes, clusters distincts vérifiés, ports locaux **55442/A et 55443/B**, mêmes paramètres : 2 CPU, 2 Go, tmpfs, délais SQL/verrou, même ordre d’opérations. A et B utilisent chacun une base de test fraîche par profil. Stockage fichier temporaire, accès distants/Cellar désactivés.

Budget de mesure cumulé : **391,938 secondes sur 900**, préparation, tentatives de fixture et provision conteneurs comprises. Les premières variantes de fixture ont rencontré des limites existantes de libellé/contrat/réexamen : seules les données synthétiques ont été corrigées. Tous ces passages sont comptés et conservés. Arrêt forcé des processus à l’échéance et réserve pour B ; les deux conteneurs ont été supprimés.

- **AUTO** : 192 clés, une campagne initiale puis trois inchangées ; pièces et libellés distincts entre écritures. Les 192 événements initiaux restent 192.
- **Mixte** : 256 clés, montants et libellés variés jusqu’à 240 caractères ; 64 sans décision, 152 AUTO stables, 32 SAGE réellement modifiées en campagne 3, 8 corrections humaines dont une annulation avant actualisation. Les 24 autres clés du groupe potentiellement manuel restent AUTO stables. Les proportions sont synthétiques : les agrégats locaux disponibles, notamment le préfixe Atlas de l’étude de volumétrie, ne fournissent pas un taux AUTO représentatif. Le nombre de lignes Atlas n’est pas assimilé à un taux AUTO.

Producteurs applicatifs réels, aucun import complet. Maximum 256 identités Atlas distinctes et 1 024 occurrences SAGE par jeu. Les identifiants ou textes de différentes écritures ne sont pas rendus identiques pour gonfler le partage.

Tailles physiques de **toutes les tables reconciliation**, index et TOAST compris, sans compter le TOAST deux fois :

| Profil / campagne | A, Mo | B, Mo | Gain A−B, Mo |
|---|---:|---:|---:|
| Vide, deux profils | 1,483 | 1,483 | 0 |
| AUTO 1 | 7,971 | 8,036 | −0,066 |
| AUTO 2 | 11,502 | 11,141 | 0,360 |
| AUTO 3 | 15,319 | 14,524 | 0,795 |
| AUTO 4 | 18,727 | 17,490 | **1,237** |
| Mixte 1, avant interventions | 9,437 | 9,503 | −0,066 |
| Mixte 2 | 16,065 | 15,639 | 0,426 |
| Mixte 3 | 20,955 | 20,169 | 0,786 |
| Mixte 4 | 26,001 | 24,773 | **1,229** |

À AUTO 4, le gain vient de HistoryEvidence (**974 848 octets**, dont 98 304 d’index) et HistorySource (**262 144 octets** de table, index identiques). Les relevés `pg_total_relation_size`, `pg_table_size`, `pg_indexes_size`, TOAST, lignes, formats, références et événements sont conservés par table et phase dans [lot_3a_bis_mesures.json](lot_3a_bis_mesures.json) et les captures brutes. Il s’agit d’écarts de nombreuses pages, pas d’une différence d’une seule page.

AUTO 4 : A a 960 preuves distinctes pour 960 références ; B en a 576 pour 1 728 références, dont 192 contenus SAGE et 192 contenus Atlas. Les 768 projections restent présentes. Ce partage réel réduit la croissance mais ne la rend pas nulle. Le coût marginal mixte, comprenant changements/reprises et journaux, passe de 679 936 à 278 528 octets par campagne ; il n’est pas présenté comme un coût par AUTO inchangée.

Durées, requêtes et mémoire sont relevées dans ces mêmes essais, sans benchmark séparé. Après amorçage AUTO : environ 5,85–6,50 s par import pour B, 6,05–6,48 s pour A, **2 829 requêtes dans les deux**. Le mixte cumule 40,10 s en A et 42,34 s en B (+5,6 %), dont huit corrections à 2,16/2,86 s (+0,70 s). Cette petite séquence humaine doit être surveillée ; une observation unique ne permet pas d’attribuer toute variation au code. Aucune forte dégradation globale d’import observée ; les lectures de reprise sont comprises dans ces parcours. Pics RSS du processus : AUTO 135,2/129,5 Mo, mixte 138,0/137,2 Mo. Ces observations locales ne garantissent pas la latence ni la mémoire à grande échelle.

## Projections et capacité

Projection linéaire illustrative du profil AUTO, pente après amorçage, mêmes largeurs et fréquence d’activité ; **12 n’est pas exécuté**. La réduction hypothétique suppose tous les blocages levés et une allocation compacte équivalente, pas un DELETE qui rendrait immédiatement du disque.

| Campagnes | A sans purge, Mo | B sans purge, Mo | B dernier inventaire, Mo | Pic B N/N+1, Mo | Pic avec consommateur supplémentaire, Mo |
|---|---:|---:|---:|---:|---:|
| 1 | 7,971 | 8,036 | 8,036 | 11,211 | 11,698 |
| 4 | 18,809 | 17,560 | 16,097 | 19,272 | 19,759 |
| 12 | 47,710 | 42,955 | 37,593 | 40,767 | 41,255 |

La pente et la granularité des pages expliquent l’écart entre le modèle à quatre campagnes et la taille effectivement mesurée. Les scénarios mixtes détaillés figurent dans le JSON. Aucun solde « inventaires retirables − surcoût historique depuis avant 0034 » n’est recalculé : l’ancienne mesure à 96 clés n’est pas une référence pré-0034 appariée aux nouveaux profils. Le gain réel annoncé est uniquement **A moins B**.

Le futur **JDD B** reste isolé et non implémenté : 283 Mo/campagne pour 405 338 Atlas ; 283/1 132/3 396 Mo pour 1/4/12 campagnes conservées, 283 Mo en régime réduit, 566 Mo au pic et 849 Mo avec un inventaire supplémentaire retenu.

Pour un nombre réel `M` de clés AUTO suivies inchangées, l’ordre de grandeur local de croissance historique devient `1 152 × M` octets/actualisation, hors autres familles. Ce n’est pas un taux AUTO appliqué par défaut aux 405 338 lignes. Pour juger 4 ou 5 Go, il faut vérifier : **occupation réelle + croissance avant libération éventuelle + pic de publication + consommateurs + éventuel JDD + marge** sous le plafond. Socle, autres applications, WAL, largeurs et taux réels manquent. Aucune capacité garantie et aucun espace effectivement libéré.

## Recette et reproduction

Neuf tests ciblés B passent, cinq parcours également exécutés sur A ; le seul cas de compatibilité est ensuite rejoué avec le contenu Atlas partagé manquant. Les deux profils mesurés passent aussi sur A et B. Comparaisons des objets/événements et des restitutions de chaque campagne : **zéro écart métier**, sans tri des événements ni modification des signatures/attendus. Les seules normalisations secondaires concernent les identifiants de transport et métadonnées techniques non déterministes ; les preuves brutes sont conservées.

Cas couverts : chaîne version 1 puis 2 ; restitution SAGE exacte par PK/campagne ; changement réel et annulation humaine ; N→absence→retour identique/modifié ; HTTP neuf, auteur figé et révocation ; doublons ; ODG ; rejeu ; rollback collectif et de correction ; deux créations concurrentes avec contenu commun et contenus distincts ; simulateur toujours en lecture seule et couverture refusée si une preuve manque. Aucun inventaire n’est supprimé pour établir l’autonomie.

Depuis la racine, avec `app-suivi-reconciliation/.venv/Scripts/python.exe`, commandes exécutées :

```text
-m tools.lot3abis_run prepare
-m tools.lot3abis_run start --variant A
-m tools.lot3abis_run start --variant B
-m tools.lot3abis_run test --variant B --name candidate-2
-m tools.lot3abis_run measure --variant A --profile auto --name paired
-m tools.lot3abis_run measure --variant B --profile auto --name paired
-m tools.lot3abis_run measure --variant A --profile mixed --name mixed-final
-m tools.lot3abis_run measure --variant B --profile mixed --name mixed-final
-m tools.lot3abis_run test --variant A --name reference
-m tools.lot3abis_run test --variant B --compat-only --name compat-final
-m tools.lot3abis_run stop --variant A
-m tools.lot3abis_run stop --variant B
-m tools.lot3abis_report
```

`prepare` a été exécuté **avant l’optimisation** : préserver cet instantané A ; ne pas le reconstruire depuis B. Pour rejouer ici, réutiliser A et choisir de nouveaux noms de sortie. Le rapport accepte `--auto-stem`, `--mixed-stem`, `--reference-tests`, `--candidate-tests`. Pour une autre copie de travail, partir du même état 3A complet puis appliquer le diff B après préparation. Résultats/empreintes/isolation/budget : `.work_app/lot3abis`. Les répertoires d’exécution existants ne sont pas écrasés.

Code applicatif retenu : `history_content.py` et raccordements dans `history.py`, `history_sources.py`, `campaigns.py`, `retention.py`. Le helper `tools/lot3a_run.py` reçoit seulement un paramètre optionnel de runner, avec comportement antérieur par défaut. Nouveaux outils : `lot3abis_run.py`, `lot3abis_runner.py`, `lot3abis_cases.py`, `lot3abis_report.py`. **Aucune migration**, 0034 requise ; contrôle de dérive, Ruff et `git diff --check` passent.

Retour arrière sans perte de lecture : repasser les producteurs à la représentation version 1 **en conservant les lecteurs v1/v2 et les résolveurs dans reprises, absences et simulateur**. Ne pas revenir au binaire 3A seul pour lire les nouveaux contenus sans repli. Aucun besoin de convertir ou réécrire les anciennes preuves.

Avant le lot 3B restent nécessaires : contrat des anciens écrans/exports, traitement des protections SQL et références JSON, couverture héritée, observation des consommateurs, sauvegarde restaurable, contrôle après publication et exclusion des modifications concurrentes. Aucune purge, conversion massive, modification d’export/JSONL/interface, base applicative ou service distant ; aucun push ni déploiement. L’optimisation ne change aucune politique de conservation.
