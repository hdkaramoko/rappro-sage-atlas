# Audit de faisabilité — reprise des validations Equinoxe

Date : 17 décembre 2026. Verdict : reprise du travail utilisateur faisable, mais réactivation automatique intégrale non démontrée et incompatible avec les garde-fous actuels. Recommander une reprise traçable, avec réexamen des incompatibilités, sans copie brute de tables.

## Périmètre et méthode

Comparaison ciblée de `main` (`e98c62c5320a759057331b70dd788deff0231540`) et de la branche courante `dev-feature-script-reprise` (`00f4dd6994b2e95b75c2180f1dd9316b4687c87f`). Dumps pré/post restaurés avec succès dans `audit_pre` et `audit_post`, conteneur PostgreSQL 18 `rappro-reprise-audit-17122026`, sans port publié. Fichiers montés en lecture seule. Aucun code applicatif, schéma métier ou donnée métier modifié ; seules restaurations locales, exports temporaires et tables temporaires annulées ont été utilisés.

La source comporte les migrations reconciliation 0001–0029 ; la cible 0001–0039. Aucun lancement de migrations sur la source. Les requêtes d’investigation sont conservées dans `.work_app/audit_reprise_*.sql`. Il s’agit d’un audit statique et SQL, pas d’une simulation de migration par les services Django.

## Constats chiffrés

| Population | Source | Cible |
| --- | ---: | ---: |
| Campagne courante | 2026-11-15 | 2026-12-15 |
| Inventaire Atlas présent | 366 451 | 405 338 |
| Inventaire Sage | 511 927 | 553 756 |
| Validations manuelles | 517 | 0 |
| Validations automatiques | 11 216 | 12 162 |
| Corrections actives AMOUNT | 8 | 0 |
| Liens manuels actifs d’inventaire | 18 | 0 |
| Parts manuelles actives | 19 | 0 |
| Utilisateurs | 43 | 1 |

Les catégories se recouvrent : ne pas additionner validations, liens et corrections pour obtenir un nombre de lignes.

540 lignes distinctes portent une décision humaine non vierge, une correction ou un lien : 517 VALIDATED, 2 REJECTED, 5 DRAFT modifiées et 16 sans photographie de décision. Toutes retrouvent leur clé Atlas en cible ; 509 ont un `data` Atlas strictement identique. Pour les 517 validations seules : 517 sont marquées `current=true` dans le snapshot source, 486 ont un `data` identique en cible, aucune n’est déjà validée en cible. La fraîcheur a été lue dans les snapshots, pas recalculée par Django.

28 lignes sont passées d’Envoyé SAGE à Comptabilisé, avec modification de pièce, date et charges Sage. Elles appartiennent aux validations et n’ont plus de LineReview en cible. Les 3 autres différences de JSON Atlas ne concernent pas les champs significatifs testés par le comparateur standard ; elles ne suffisent pas à conclure à une incompatibilité.

Une des 540 lignes est déjà validée automatiquement dans la cible, hors des 517 validations manuelles sources : elle doit être protégée.

538 enregistrements Sage liés aux contributions humaines ou aux allocations actives ont été comparés sur contenu d’écriture hors `ref`, attributs et éligibilité : 422 correspondances strictes uniques, 116 sans équivalent strict, aucune ambiguïté selon cette empreinte. Les 538 retrouvent cependant un contenu d’écriture identique hors `ref` ; 537 retrouvent aussi la même éligibilité. Les différences portent donc sur attributs et/ou éligibilité, pas nécessairement sur l’écriture comptable elle-même. La comparaison SQL ne remplace pas un dry-run avec `sage_identity`, les collisions d’entry_ref, les réservations et les contrôles financiers.

Les 540 lignes cibles disposent de `jdd_source` non vide. Les validations manuelles ont 16 auteurs distincts. Un seul username source existe en cible, sans égalité simultanée d’email : aucune identité de personne ne doit être déduite des PK ou de cette seule correspondance.

## Cartographie des données et dépendances

| Ensemble | Données à conserver ou remapper |
| --- | --- |
| `Campaign`, `Project` | Périmètre, exercice, politiques, origine ; projet par code. Les deux campagnes ont PK=1 dans des bases différentes : collision technique, pas identité commune. |
| `CampaignInventory`, `ReconciliationTransaction` | Identité Atlas, source courante et contexte historique. Retrouver la cible, conserver ses sources et son `jdd_source`. |
| `LineReview`, `CampaignReview` | État, valeurs KEEP/SET/CLEAR, commentaire, origine MANUAL/AUTO, auteur, validated_at, origine, version et photographie de décision. Signatures à reconstruire sur la cible après validation de compatibilité. |
| `ReviewGroup`, `CampaignGroup`, `CampaignSageEntry`, `MultipleControl` | Contexte et preuves ayant justifié la décision. Remapper vers les preuves/contrôles courants, conserver séparément les preuves anciennes. |
| `AtlasAdjustment`, `CorrectionHistory` et champs correction de transaction | Corrections financières locales et, si présentes, corrections historiques de statut/pièce/date/montant. Ne pas confondre ces deux circuits ; le comptage des 8 porte sur AtlasAdjustment. |
| `ManualReconciliation`, `ManualAllocation`, `ControlContribution` | Montant retenu, parts signées, références Sage, versions de correction et activité. Préserver les parts individuelles, pas seulement le total d’une pièce. |
| `ReviewEvent`, `CampaignAction`, `MultipleEvent` | Chronologie, commentaires et justifications, annulations, arbitrages de multiples. Préserver les événements d’origine ; ajouter un événement technique de reprise distinct. |
| `accounts.User`, `ProjectPortfolio` | Correspondance des auteurs et droits courants par projet. Les utilisateurs, groupes et permissions ne se recopient pas par PK. |
| `HistorySource`, `HistoryEvidence`, `HistoryCoverage`, `historical_context` | Nouvelles dépendances de conservation historique en cible ; produire des contextes cohérents, ne pas inventer une couverture complète pour une reprise partielle. |
| Contrôles et cadrage | `CampaignGlobalControl`, `ReviewControlContext`, `AccountingGroup`, `AccountingProject` : projections à recalculer via les services, pas à recopier. |

Clé Atlas : `(project_code, fiscal_year, source_id)` / `business_key`, avec vérification du contenu et du périmètre. Un source_id isolé, un BAP ou un montant ne suffisent pas.

Clé Sage : contenu métier exact de l’écriture, attributs et éligibilité selon `business_carry.sage_identity` ; elle exclut la référence dérivée du fichier. Remapper ensuite `entry_ref`, record_id et PK vers la cible. Refuser toute correspondance multiple et toute référence cible ambiguë.

## Compatibilité et mécanismes métier

`carry_compatibility.compatibility` sépare correction, validation et correction absorbée dans la nouvelle source. Les politiques significatives incluent schéma, champ montant, tolérance, exclusions Sage, politique de validation, tolérances moteur et devise.

Point bloquant avéré : la source n’exclut aucun préfixe de journal ; la cible exclut `CLO`. `sage_exclusions` diffère et déclenche un réexamen dans le comparateur actuel pour les validations standard, même lorsque les preuves sélectionnées paraissent inchangées. La cible ajoute aussi la capacité ODG. Il ne faut ni supprimer ce garde-fou ni assimiler la différence à un simple changement de présentation.

Les services existants sont les références :

- `review.decide` et `multiple_review` : décision, dérogation motivée, preuves, signatures, contributions et audit.
- `business.correct_inventory`, `confirm_inventory_link` et `selection_summary` : correction et parts Sage signées, droits, versions, capacité et idempotence.
- `business_carry`, `intercampaign`, `carry_compatibility` : plan de reprise, compatibilité séparée, réservations en ensemble, provenance et réexamen. Ils existent déjà sur main ; la branche courante ajoute notamment les sources historiques projetées.
- `campaigns.save_decision_snapshot`, `history` et `control_index` : photographie, contexte historique et index de consultation.
- `business.recalculate` puis `accounting.refresh_project` : contrôles courants et cadrage des projets touchés, formule C + E − S conservée.
- `corrected_jdd.reconstruct_jdd` / `DecisionBatch.effects`, puis `jdd_export.generate` : l’export exige une décision courante, une version de correction compatible, des parts attribuables et leur présence effective au cadrage. Mettre seulement VALIDATED ne suffit pas.

Attention : `carry_decisions` est conçu pour la publication d’une campagne, pas pour intervenir tel quel sur une production déjà publiée. Il supprime les contributions des lignes planifiées et peut remettre une ligne en DRAFT. Ne pas l’appeler directement sur la cible ; en réutiliser les contrôles dans un adaptateur de reprise avec protection explicite de tout état cible existant, y compris AUTO.

Une ligne devenue Comptabilisé doit contribuer au C de sa source courante ; son ancienne confirmation Envoyé ne doit pas ajouter E. Conserver la décision historique et proposer un réexamen plutôt que recréer artificiellement une revue manquante. Les populations multiples/ODS/ODG et Comptabilisé incomplet exigent leurs services spécifiques.

## Stratégie recommandée pour une future commande

1. Source dédiée en lecture seule, empreinte du dump, version de code et schéma enregistrées. Extraire seulement le travail humain et les preuves nécessaires ; conserver aussi rejets, brouillons modifiés, annulations et commentaires dans l’historique.
2. Construire un paquet de reprise à identités d’origine séparées. Ne pas recopier tous les inventaires ni rattacher artificiellement la campagne source à `previous` de la cible. Conserver l’origine dans un espace historique explicitement remappé, sans modifier `is_current` ou les sources cibles.
3. Établir une table explicite de correspondance utilisateurs. Pour les comptes absents, prévoir des comptes d’archive sans droit de connexion ou la restauration contrôlée des comptes utiles ; ne pas recopier automatiquement mots de passe et privilèges. Préserver l’auteur historique même s’il ne dispose plus des droits permettant une réactivation. Les services courants peuvent imposer un réexamen tant que les droits ne sont pas satisfaits.
4. Planifier les actions par ligne et par ensemble de références Sage : compatible, correction seule/absorbée, à réexaminer, état cible protégé, preuve absente/ambiguë, conflit de capacité ou auteur non résolu. Aucun arbitrage selon l’ordre de traitement.
5. Prévoir `--source`, `--target-campaign`, `--user-map`, `--dry-run`, `--apply` et un manifeste de plan. Dry-run par défaut, sans écriture métier ni simulation par inserts annulés ; résultat détaillé et compteurs. Le plan doit exposer toutes les incompatibilités de politique sans les neutraliser.
6. Application dans une transaction cible, sous verrou Campaign et verrous métier dans l’ordre existant, avec revalidation des signatures, versions et réservations après acquisition. Aucune transaction d’écriture source. Conserver dates/auteurs d’origine comme provenance ; l’événement de reprise porte sa date réelle et un acteur technique distinct. Les champs auto_now et contextes historiques immuables imposent un chemin explicite de conservation, pas des réécritures après scellement.
7. Idempotence durable par empreinte source, identité d’origine, campagne cible et type d’objet ; même clé/autre contenu = conflit. Un nouveau passage ne duplique ni événement, ni part, ni correction. Le seul request_id du service interactif ne suffit pas à identifier tout le lot interbases.
8. Recalculer les contrôles et projets touchés, synchroniser snapshots/index, vérifier l’export corrigé ; toute anomalie annule le lot. Aucun remplacement de décision existante, même automatique. Les conflits sont listés pour examen humain.

## Limites, validations futures et informations à fixer

Cet audit ne chiffre pas un nombre final réactivable : politiques différentes, droits non reconstitués, attributs Sage divergents et capacité globale non simulée. Il ne qualifie pas exhaustivement tous les anciens circuits de corrections ou arbitrages de multiples. Les 517 snapshots courants ne prouvent pas à eux seuls leur fraîcheur recalculée.

Avant implémentation : confirmer que la branche courante est bien la version déployée cible ; arrêter la politique de restauration des utilisateurs/portefeuilles et la correspondance avec l’unique compte cible ; préciser si rejets/brouillons doivent seulement être archivés ou également réappliqués ; prévoir l’identité historique de la campagne source, puisque PK=1 existe déjà en cible. Les dumps suffisent pour poursuivre la conception sans identifiants de production.

Avant application réelle : fournir les connexions source/cible avec droits adaptés, vérifier l’actualité du dump cible, sauvegarder la cible et définir la fenêtre d’exécution. Une nouvelle sauvegarde impose une revalidation du plan.

La recette d’implémentation devra comparer une validation UI et sa reprise sur le même scénario : décision, contributions, contrôle, cadrage et JDD ; vérifier un second passage sans effet, un rollback, un conflit AUTO protégé, des parts partagées, une source modifiée et un passage à Comptabilisé. Aucun test de mutation métier n’a été exécuté pendant cet audit.
