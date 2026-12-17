# Lot 3A — Simulation de conservation, 14 décembre 2026

1. **Doublons : oui sur les parcours démontrés.** Les nouvelles corrections conservent leurs témoins et se consultent par une requête HTTP neuve sans inventaires historiques. La reprise, le témoin disparu et le retour N+2 identique ou modifié suivent la référence. L’import complet n’est pas déclaré autonome : comparaison des observations et matérialisation des absences peuvent encore relire des sources exactes non projetées.
2. **Restent indispensables** : campagne courante, métadonnées et filiation, actions et preuves, projections de continuité, sources héritées incomplètes, données des imports reprenables et inventaires nécessaires aux écrans/exports historiques. Les FK et les consommateurs non observables bloquent encore la réduction physique.
3. **Coût mesuré** : 81,9 ko de structure initiale ; sur 96 clés AUTO inchangées, environ **294,9 ko supplémentaires par actualisation**, soit **3 072 octets par clé suivie**. Les inventaires représentent environ 272,4 ko par campagne après retrait des pages fixes à vide. Le gain net nominal par rapport au mécanisme antérieur est donc **−22,5 ko**, avec une incertitude élevée : quelques pages suffisent à changer ce faible différentiel. Ce n’est pas une estimation du gain en production.
4. **Compatibilité du pic avec 5 Go : non démontrée**, avec ou sans futur JDD. La cible prudente reste 4 Go. Occupation réelle, largeur des lignes, taux d’actions, autres tables et WAL sont inconnus ; le scénario synthétique fortement validé ne permet aucun feu vert.
5. **Lot 3B : préparer les adaptations, sans autoriser de suppression.** Le diagnostic ne démontre actuellement aucun inventaire historique globalement libérable. Traiter lecteurs historiques, dépendances physiques et croissance des projections/preuves avant un moteur de nettoyage.

## Référence, code et garanties

Branche `dev-feature-export`, HEAD initial `6f33a78e5ce6cddd9384cbcfd80c1e3a392b2613`, arbre initial propre. Rapports des lots 2 et 1 ter et sections pertinentes des audits de conservation/volumétrie lus. La relecture ODG après recalcul et l’ordre métier du lot 1 ter restent intacts. Aucun changement de branche ni modification des événements antérieurs.

`history_duplicates.py` capture le contenu comparé une seule fois par preuve et les identités complètes des témoins, selon la définition existante : même projet/exercice et contenu, hors Id source et BAP de présentation. Une liste vide documente l’absence de témoin et n’autorise pas une reprise. La capture passe par la transaction existante de CampaignAction ; annulations et révisions ont leur propre trace. Les témoins entrent aussi dans les dépendances projetées de retour. `duplicate_witnesses` utilise la preuve figée pour une ancienne source validée et continue de lire les témoins **courants** sur la cible. Aucune réservation SAGE ne découle d’un témoin historique.

Les structures de 0034 sont réutilisées : références optionnelles de preuves dans les contextes/projections, empreintes et validation de cohérence. Les champs inutiles ne sont pas ajoutés aux autres contextes. Le lecteur historique et son template affichent les témoins sans relire l’inventaire. Les anciennes traces incomplètes restent incomplètes ; les sources exactes sont conservées. Aucun backfill exécuté sur une base existante.

Fichiers applicatifs : `reconciliation/history_duplicates.py`, `history.py`, `history_sources.py`, `business_carry.py`, `retention.py`, `management/commands/simulate_campaign_retention.py` et `templates/reconciliation/history_event.html`. Outils : `tools/lot3a_cases.py`, `lot3a_run.py`, `lot3a_report.py`. **Aucune migration supplémentaire** ; 0034 est requise. `makemigrations --check --dry-run` avec SQLite en mémoire ne détecte aucune dérive.

## Utiliser le diagnostic

Depuis `app-suivi-reconciliation`, sur une connexion PostgreSQL déjà vérifiée :

```powershell
python manage.py simulate_campaign_retention
python manage.py simulate_campaign_retention --format json --campaign 42 --timeout-ms 10000
```

La sélection conserve l’analyse globale, notamment la campagne courante. **Aucun mode d’application.** Moteur non PostgreSQL, transaction englobante, données incohérentes, preuve manquante ou erreur SQL : refus explicite ou diagnostic bloqué/indéterminé. Un échec interrompt la commande sans livrer de verdict partiel positif.

Le contrôleur impose `REPEATABLE READ, READ ONLY` avant les lectures, avec délais SQL/verrou. Il ne lance ni service de recalcul, signal, job, backfill, verrou métier exclusif ou chargement complet d’inventaire. Événements, projections et preuves sont vérifiés par lots de 250 : identité, version, empreinte, références, cohérence des témoins et affectations. HistoryCoverage seul ne suffit pas. La campagne courante est sélectionnée par `published/is_current`, jamais par le plus grand identifiant.

La sortie contient par campagne/famille statut, nombre, estimation, motifs et données à maintenir. Couverture métier, relations Django et FK SQL effectives sont séparées. Campaign, événements, preuves et objets partagés restent durables ; une protection vers Campaign n’est pas assimilée à une protection de tout son inventaire. Les identifiants JSON de provenance, sources et pièces ne disparaissent pas du diagnostic parce qu’ils n’ont pas de FK.

Exemple synthétique abrégé, issu de la fixture :

```json
{
  "mode": "simulation_lecture_seule",
  "active_or_resumable_jobs": 1,
  "consumer_observation": "aucun bail de lecture/export ; absence non démontrable",
  "deletion_authorized": false
}
```

La courante est « à conserver », la préparation et les historiques mobilisables par l’import sont « temporairement nécessaires ». Sans import actif, les anciens inventaires demeurent « bloqués » par les lecteurs/contraintes, même avec couverture métier autonome. Les anomalies de publication sont « indéterminées ». Aucun « candidat théorique » n’est inventé pour satisfaire une catégorie.

Ni commentaire, valeur financière, secret ou identité utilisateur dans la sortie. Les estimations par campagne répartissent la taille physique d’une table au prorata de ses lignes : incertitude forte si leurs largeurs varient. Le total global compte chaque relation et ses index/TOAST une seule fois ; HistoryEvidence est attribuée globalement, sans sommer ses références partagées. Les tailles physiques observées peuvent évoluer concurremment malgré le snapshot logique : elles restent indicatives.

## Dépendances encore bloquantes

| Parcours / objet | Couverture obtenue | Dépendance restante |
|---|---|---|
| Nouvelle correction de doublon et révision | Contexte figé, témoins, auteur, avant/après, justification ; droits actuels côté serveur | FK CampaignAction/AtlasAdjustment/HistorySource vers l’inventaire conservées |
| Reprise et réapparition | Anciennes preuves de doublons projetées ; comparaison et services métier inchangés | Observations non suivies, couverture héritée ou incohérente : repli exact ; disponibilité SAGE contrôlée au présent |
| Historique ancien | Aucune identité ni provenance reconstruite par défaut | Toute trace incomplète bloque ; aucune assimilation rétroactive à un contexte complet |
| Écrans, cadrage, export de campagne | Chemins réels confirmés dans `campaign_views`, `business_views`, `accounting`, `assignment_display`, `salary_views` | Les anciens détails et `campaign_export` utilisent encore inventaires, revues, groupes et contrôles ; aucune adaptation d’export JDD livrée |
| SAGE, affectations et ODS | Preuves conservées, aucune capacité historique réutilisée comme capacité actuelle | ManualAllocation.entry, SalaryContribution.entry et autres relations SQL ; références de pièces et contributions JSON |
| Import interrompu / reprise | MatchingJob actif ou non terminal et campagnes non publiées protégés conservativement | La reprise peut relire staging, previous, identités d’import et sources de fichier ; les fichiers restent hors du diagnostic SQL |
| Lectures différées / exports en cours | Absence de registre constatée, non masquée | Impossible de prouver l’absence de consommateur ; blocage explicite, sans créer de service pour un futur export |

Les FK réelles sont lues dans `pg_constraint` ; PROTECT et NO ACTION SQL ne sont pas confondus. Aucune contrainte affaiblie. Les deux variations collectives non élucidées au lot 1 ter restent réservées ; aucun tri d’événements ou changement de signature pour les faire disparaître.

## Mesures physiques et scénarios

Résultats agrégés : [lot_3a_mesures.json](lot_3a_mesures.json). PostgreSQL 18 jetable vérifié, tmpfs, 2 CPU/2 Go ; fichiers synthétiques temporaires, paramètres Cellar vides. Budget cumulé **167,125 s sur 900 s**, préparation et provision conservatrice de 60 s pour le conteneur comprises ; arrêt forcé du processus et de ses descendants à l’échéance. Deux mesures après sont comptées : l’ultime porte sur le producteur compact final, sans refaire la mesure avant.

Avant : copie Git locale `b21ee674…`, avant historiques autonomes. Après : code livré sur base 0034. Producteurs réels, mêmes fixtures : **96 identités Atlas AUTO et 96 SAGE**, quatre mini-campagnes inchangées, une correction humaine, sa reprise puis un collectif de 16 lignes. Maximum **112 identités Atlas distinctes** et 496 écritures SAGE cumulées par jeu ; aucun import complet. Les jeux produisent les mêmes états métier. Une variation d’ordre d’insertion des absences, due au parcours de projection du lot 2, est isolée : leurs photographies sont identiques par campagne/clé métier, hors PK ; aucun événement n’est retrié.

`pg_total_relation_size`, `pg_table_size` et `pg_indexes_size` sont relevées à vide et à chaque phase ; le TOAST, inclus dans la table, n’est pas ajouté une deuxième fois. Le coût ajouté est le différentiel des deux jeux, **pas la totalité des événements déjà présents avant le lot 2**. Les autres tables ont un différentiel physique nul sur ces captures.

| Phase | Avant, Mo | Après, Mo | Surcoût, Mo | Projections | Preuves | ReviewEvent |
|---|---:|---:|---:|---:|---:|---:|
| Vide | 1,401 | 1,483 | 0,082 | 0 | 0 | 0 |
| AUTO, campagne 1 | 4,293 | 5,218 | 0,926 | 96 | 192 | 96 |
| AUTO inchangée, campagne 2 | 5,628 | 6,849 | 1,221 | 192 | 288 | 96 |
| AUTO inchangée, campagne 4 | 8,405 | 10,215 | 1,810 | 384 | 480 | 96 |

**Les événements AUTO ne se multiplient pas dans ce cas**, mais les projections et preuves SAGE oui : les preuves d’écriture incluent leur identité de campagne. En fin de mesure : 608 preuves distinctes pour 608 références, aucune mutualisation effective sur cet échantillon. Le partage est possible et testé séparément avec des événements partageant une même preuve ; il ne suffit pas à réduire cette croissance. Aucune copie permanente de campagne supplémentaire n’est créée par ce lot.

Marges observées : une correction humaine ajoute 65,5 ko de surcoût, sa reprise avec nouvelle campagne 294,9 ko, le collectif final 213,0 ko pour 16 nouveaux événements. Ce sont des écarts de pages/index alloués, avec mises à jour et fragmentation, **pas un tarif universel par action**. L’échantillon est petit et sa densité AUTO élevée ; aucun benchmark général ni extrapolation de temps.

Projection linéaire illustrative sur ce même petit jeu, toutes tables reconciliation comprises ; la réduction suppose une future résolution de tous les blocages et une allocation compacte équivalente :

| Campagnes | Conservation actuelle, Mo | Hypothèse dernier inventaire, Mo | Pic N/N+1, Mo | Pic avec un inventaire supplémentaire retenu, Mo |
|---|---:|---:|---:|---:|
| 1 | 5,218 | 5,218 | 6,902 | 7,174 |
| 4 | 10,269 | 9,452 | 11,135 | 11,407 |
| 12 | 23,736 | 20,740 | 22,424 | 22,696 |

La pente est estimée entre les campagnes 2 et 4 ; 12 est projeté, pas exécuté. Les pages fixes à vide ne sont ni multipliées ni présentées comme libérables. Le grossissement conditionnel à 405 338 Atlas / 553 756 SAGE est livré dans le JSON, avec l’hypothèse explicite de même densité AUTO et mêmes largeurs/pages par ligne. **Ce scénario intensif dépasse 4/5 Go ; il n’est ni une prévision de production ni une borne statistique.** Les autres applications, le WAL et l’occupation de la cible ne sont pas inclus.

Le futur complément **JDD B reste séparé** : 283 Mo par campagne au volume cible, soit 283/1 132/3 396 Mo pour 1/4/12 campagnes conservées. Avec réduction effective : 283 Mo en régime stable, 566 Mo au pic N/N+1 et 849 Mo avec une ancienne campagne supplémentaire retenue. Aucun champ JDD ni stockage de ce complément n’est implémenté.

Une quantité logiquement retirable ne garantit ni pages immédiatement réutilisables ni restitution au système : aucune suppression, VACUUM ou réécriture de table effectuée pour mesurer un gain. Pour conclure sur la cible, il manque au minimum `pg_database_size(current_database())`, les trois tailles par table, les proportions d’AUTO/actions humaines/clés suivies, `n_live_tup/n_dead_tup`, les pics d’import et la définition du quota/WAL du fournisseur. Ces relevés doivent rester en lecture seule ; Cellar et PVC ne sont pas assimilés à PostgreSQL.

## Recette, reproduction et conditions du lot 3B

**Sept tests ciblés distincts réussis**, quatre parcours métier également capturés sur la référence du lot 2. Comparaison exacte des quatre états dédiés et comparaison individuelle des objets/événements : identités, dates complètes, signatures, montants, parts et contributions conformes. Seuls UUID de transport, empreinte de fichier et date technique du générateur synthétique sont normalisés séparément ; les captures brutes subsistent. La fixture du simulateur enrichie a ensuite rejoué **ses deux seuls tests**, sans relancer les parcours métier.

Les barrières SQL interdisent les anciens inventaires pendant la reprise métier du doublon et tous les inventaires pendant son HTTP historique. Elles ne masquent aucun service métier. Le test de rollback collectif existant passe ; le rollback de correction conserve exactement les nombres d’événements, preuves et projections. Le simulateur est exécuté deux fois : requêtes réellement émises limitées aux lectures/configurations transactionnelles, état identique avant/après, sélection non restrictive, héritage incomplet, preuve partagée, import reprenable, preuve manquante malgré marqueur complet et publication ambiguë. Une tentative d’écriture injectée est **refusée par PostgreSQL** et ne modifie rien ; interruption sans verdict positif.

Depuis la racine, avec `app-suivi-reconciliation/.venv/Scripts/python.exe` :

```text
-m tools.lot3a_run prepare
-m tools.lot3a_run start
-m tools.lot3a_run test --reference --name reference-paired
-m tools.lot3a_run test --name candidate-final
-m tools.lot3a_run test --simulation-only --name simulation-verified
-m tools.lot3a_run measure --name storage
-m tools.lot3a_run measure --variant after --name storage-final
-m tools.lot3a_run stop
-m tools.lot3a_report --candidate candidate-final --reference reference-paired
```

Les répertoires de résultat ne sont jamais écrasés. Les jonctions `.venv` des copies locales pointent vers l’environnement existant. Journaux, commandes, captures brutes, budget et comparaisons : `.work_app/lot3a`. Le conteneur a été supprimé. Ruff et `git diff --check` passent. Aucun accès à une base applicative ou distante, aucune opération Onyxia/Clever Cloud/Cellar/PVC, aucun déploiement, push ou changement de conservation.

**Conditions bloquantes pour le lot 3B** : définir le contrat des anciens écrans/exports ; traiter les dépendances SQL et JSON sans perte d’action ; lever ou conserver explicitement les lacunes héritées ; identifier les consommateurs au moment de l’opération ; prévoir une sauvegarde dont la restauration est éprouvée ; revérifier après publication et empêcher les modifications concurrentes ; mesurer une population représentative et la cible réelle. La croissance des projections/preuves mérite une optimisation étudiée séparément avant d’attendre un gain durable. Aucun périmètre de suppression n’est autorisé par ce rapport.
