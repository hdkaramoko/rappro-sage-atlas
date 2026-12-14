# Lot 2 — Historiques autonomes

1. **Nouvelles actions : autonomie démontrée sur les parcours testés**, par une nouvelle requête HTTP interdisant toute lecture d’inventaire Atlas/SAGE. Le contexte conserve auteur, source, justification, avant/après et preuves applicables. Les corrections de doublons restent explicitement incomplètes ; aucune autonomie générale n’est revendiquée.
2. **Reprise N+2 conforme à la référence sur les fixtures retenues**, après absence, retour identique puis changement réel. Les décisions, signatures, montants, parts, contributions et dates complètes sont identiques. Les services métier existants continuent de contrôler les droits et la capacité courante.
3. **Le nettoyage reste bloqué** par les relations PROTECT, les sources héritées incomplètes, les témoins de doublons et les parcours non démontrés. Les nouveaux pointeurs de projection et les références JSON doivent aussi être traités au lot 3. Aucune suppression ni commande de purge livrée.

## Référence et réalisation

Référence : branche `dev-feature-export`, commit `b21ee6740362a57a09f2a32562610dba9538d682`, arbre initial propre. Les documents d’audit et des lots 1, 1 bis, 1 ter ont été consultés. La relecture des cibles ODG après recalcul et la reprise ordonnée du lot 1 ter sont présentes et conservées. Aucun changement de branche.

`historical_context` versionné est ajouté aux trois journaux existants : CampaignAction, ReviewEvent et SalaryEvent. Les événements gardent leur identité, multiplicité et chronologie. Le contexte fige l’attribution affichable, les sources utiles, les politiques connues et les références d’origine ; les montants décimaux et microsecondes sont préservés. Une empreinte détecte les incohérences ; elle ne constitue pas une protection contre un administrateur SQL. Les API ORM usuelles refusent la réécriture silencieuse d’un contexte ou de son contenu métier.

HistoryEvidence mutualise les preuves par empreinte. HistorySource est une projection actualisable des dépendances de continuité, pas un second journal. Elle conserve les décisions pertinentes et les observations ultérieures des clés suivies, même absentes ou devenues inactives, afin de ne pas ressusciter une ancienne décision. HistoryCoverage permet de distinguer couverture suffisante et repli nécessaire. Les producteurs individuels et bulk sont raccordés ; écritures et preuves restent dans la transaction métier. Les savepoints dont les erreurs sont rattrapées disposent de files isolées. Les preuves et projections sont traitées par lots de 500 ; le contexte technique n’entre pas dans les signatures métier. Les écritures individuelles conservent leurs accès métier existants ; aucune garantie générale de complexité constante n’est déduite de cette recette.

## Parcours et limites

| Parcours | Source de lecture prioritaire | Preuve obtenue | Héritage incomplet / dépendance restante |
|---|---|---|---|
| Correction et historique | Contexte de l’événement, preuve mutualisée | Correction à zéro et justification ; auteur renommé puis supprimé ; source modifiée ; HTTP neuf sans inventaires ; révocation et accès direct refusés | Les anciens événements sans preuve utilisent leur source exacte ; les doublons requièrent encore leurs témoins |
| N → absence → retour | Projection de la dernière source présente, puis services de reprise existants | Barrière SQL sur les anciens inventaires pendant les vrais imports ; retour identique et changement réel conformes | Une couverture absente, lacunaire ou incohérente réactive le parcours historique exact ; aucune promesse pour toutes les campagnes héritées |
| ODG et lien manuel | Projection des liens, allocations et preuves SAGE | Remplacement manuel protégé avant cascade ; allocations individuelles conformes, sans lecture des anciennes sources | Capacité et disponibilité vérifiées dans la campagne courante ; FK et sources anciennes conservées |
| Collectif et parts | Contexte ReviewEvent, affectations et preuves partagées | Reprise 630/945 €, changement 1 575 → 1 576 €, signatures et réexamen ; refus d’une seule part ; rejeu ; échec du second membre sans événement, preuve ni contribution orpheline | Les deux variations collectives non élucidées du lot 1 ter ne sont pas déclarées résolues ; aucun réordonnancement métier ajouté |
| ODS générée puis supprimée | SalaryEvent et preuves figées | Montant signé à neuf décimales ; rejeu sans doublon ; suppression lisible sans inventaires ; aucune contribution incluse après suppression | Les contributions figées sont explicitement celles observées lors de la trace, avant le rafraîchissement comptable normal ; origine et relations restent conservées |
| Événement ancien | Ancien événement et source historique exacte | Simulation sans écriture ; reprise explicite bornée et idempotente ; attribution impossible laissée inconnue | Le backfill conservateur produit un contexte incomplet, jamais une identité ou un reliquat historique inventé |

Les détails historiques sont accessibles depuis les chronologies existantes et par `historiques/<kind>/<id>/`. L’autorisation est contrôlée côté serveur avec le portefeuille actuel et une campagne publiée. Une attribution ou un département figé n’accorde aucun droit. La consultation du détail historique est autonome pour les traces complètes ; les écrans métier de campagne continuent de s’appuyer sur leur inventaire. Aucun inventaire n’a été supprimé pour effectuer les preuves.

## Fichiers et mise en service

- Nouveau socle : `reconciliation/history.py`, `history_base.py`, `history_models.py`, `history_sources.py`, `history_views.py`.
- Migration additive : `reconciliation/migrations/0034_historycoverage_historyevidence_and_more.py` : trois champs JSON et trois tables. Aucun remplissage de données en migration.
- Raccordements : modèles des événements, `campaigns`, `intercampaign`, `business_carry`, `business`, `review`, `group_review`, `review_operation`, `auto_validation`, `collective_validation`, lecteurs métier/salaires, présentation, URL et quatre templates d’historique.
- Reprise explicite : `reconciliation/management/commands/backfill_history_context.py`.
- Recette : `tools/lot2_cases.py`, `lot2_run.py`, `lot2_verify.py` ; réutilisation des fixtures et outils de diagnostic existants.

Depuis `app-suivi-reconciliation`, sur une base neuve comme existante : `python manage.py migrate`, avec les réglages de la cible préalablement vérifiés. **Aucune migration sur une base existante n’a été exécutée pendant cette intervention.** Les événements anciens peuvent rester sans contexte ; leur lecture compatible subsiste.

Recensement facultatif, en lecture seule par défaut :

```powershell
python manage.py backfill_history_context --campaign 42 --kind action --after 0 --limit 500 --batch-size 100
```

Choisir `action`, `review` ou `salary`. `--apply` est le seul mode écrivant ; il n’a été testé que sur données synthétiques. Reprendre avec `--after <last_id>` ; chaque lot est transactionnel. Le bilan distingue complets, incomplets, ambigus et déjà présents. Aucun remplissage automatique ni reconstruction massive des projections héritées.

Retour arrière applicatif : conserver la migration 0034, ses colonnes et ses données. On peut revenir aux lecteurs historiques et désactiver la préférence de projection en conservant les producteurs de contexte. Pour revenir entièrement à l’ancien binaire, suspendre les écritures métier : celui-ci ne produit pas de contexte pour les nouvelles actions. Ne pas inverser la migration ni supprimer les preuves ; une reprise ultérieure n’inventera pas les faits manquants.

## Recette exécutée

PostgreSQL 18 local jetable, nom et étiquette vérifiés avant écriture, stockage tmpfs, fichiers temporaires, paramètres Cellar vides. Limites : 2 CPU, 2 Go, requête 20 s, verrou 10 s et processus 300 s. Aucun worker, benchmark, suite générale, import complet ou service distant.

Depuis la racine, avec le Python de l’environnement du projet :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot2_run test --suite final --reference --name reference-safe
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot2_run test --suite final --name delivered
app-suivi-reconciliation/.venv/Scripts/python.exe -m tools.lot2_verify .work_app/lot2/reference-safe .work_app/lot2/delivered
```

Ces commandes supposent la référence préparée avec `lot2_run prepare` et le conteneur lancé avec `lot2_run start`. La fixture d’affectation existante utilise `.venv/Scripts/python.exe` à la racine de la copie de référence : une jonction locale vers l’environnement existant a été créée pour cette recette. Les noms de résultats doivent être nouveaux pour préserver les captures. `lot2_run stop` retire uniquement le conteneur jetable vérifié.

**13 tests passent côté candidat et référence** : les six scénarios `tools.lot2_cases`, les trois cibles conservées de `lot1bis_diagnostic.TARGETS`, le rejeu de confirmation groupée, le refus partiel, le rollback collectif du second membre et le rollback d’une confirmation de groupe. Journaux, ordre d’exécution, captures brutes et comparaison sont dans `.work_app/lot2/{reference-safe,delivered}`. Le conteneur jetable a été supprimé après cette dernière validation.

Comparaison hors ligne : les quatre états métier dédiés et les onze profils comparables sont conformes. Les événements et objets existants sont comparés individuellement dans l’ordre capturé, sans trier leurs événements ni réécrire leurs signatures. L’UUID de transport de l’aperçu ODS varie ; son contenu est comparé séparément. La normalisation technique existante couvre aussi les identifiants de transport et mesures non déterministes. Les PK de CampaignAction et AccountingGroup sont décalées après le scénario candidat qui consomme des séquences dans un rollback supplémentaire : seules ces PK sont écartées dans une comparaison secondaire distincte ; tous leurs autres champs sont comparés. Les écarts bruts restent disponibles. Les deux tests qui suppriment volontairement un auteur ou enrichissent un ancien événement ne sont pas comparés à un état final identique de l’ancienne version.

Le rollback collectif partiel et le rollback de groupe laissent **zéro contexte, preuve et projection de source**, sans contribution ; seul le marqueur de couverture de campagne demeure. Contrôles supplémentaires : Ruff sur les nouveaux modules, `makemigrations --check --dry-run` avec SQLite en mémoire (aucune dérive) et `git diff --check`.

Stockage logique ajouté, calculé hors ligne sur ces mêmes captures : environ **6,8 ko** pour génération/suppression ODS, **14,8 ko** pour le scénario ODG et **25,7 ko** pour le scénario de reprise partielle, contextes et preuves/projections compris. Ce sont des octets JSON UTF-8, hors lignes PostgreSQL, index, TOAST et historique futur. Aucune extrapolation à 5 Go ni mesure de performance nouvelle.

Toutes les campagnes, leurs données, la chaîne `previous` et les protections existantes sont conservées. Les nouvelles FK HistorySource et HistoryCoverage sont elles-mêmes PROTECT. Aucune opération sur la recette utilisateur, Onyxia, Clever Cloud, Cellar ou PVC ; aucun déploiement, push, changement d’export JDD ou activation de rétention.
