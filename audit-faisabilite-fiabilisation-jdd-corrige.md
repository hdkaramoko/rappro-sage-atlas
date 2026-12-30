# Audit de faisabilité — Fiabilisation du JDD corrigé

Campagne du 29 décembre 2026 — audit et conception exclusivement.

## 1. Synthèse exécutive

**Les deux exports ont été audités intégralement et rapprochés, ligne par ligne, de la copie locale qui les a produits.** Le global comporte 469 215 lignes, dont **1 143 lignes distinctes non conformes à au moins une règle cible**, sur 115 projets. Le fichier matrice comporte 244 065 lignes, dont **698 lignes non conformes**, sur 67 projets.

Trois familles disjointes expliquent les 1 143 lignes :

- **984 dépenses générées** : statut et charge projet vides ; trois ont aussi pièce/date masquées parce que leur contribution est en REVIEW.
- **78 Comptabilisés Atlas incomplets non régularisés** : pièce et date absentes ; 72 ont aussi un montant SAGE absent. Les six montants renseignés valent zéro : quatre doublons neutralisés et deux corrections explicites à zéro.
- **81 Envoyés SAGE** : des informations comptables restent renseignées, contrairement à la nouvelle règle cible.

Le traitement monétaire urgent a résolu les trois écarts du dump du 29 décembre, sans changer les sources ni les affectations. **Son principe est réutilisable, mais son script ne constitue pas un correctif généralisable tel quel.** Les limites à deux décimales, les corrections préexistantes, les signatures et les reprises imposent une conception supplémentaire.

**Recommandation :** séparer le correctif ciblé de restitution des lignes générées, la règle centralisée de statut/complétude, et la cohérence monétaire. Pour couvrir durablement les parts SAGE à neuf décimales et préserver les corrections utilisateur/de signe, privilégier une **extension localisée du contrat référence/montant effectif du lien**. La correction automatique AMOUNT reste une solution plus petite pour le seul sous-ensemble au centime, sous conditions explicites ; ne pas la présenter comme une couverture générale sans migration.

**Les règles cibles ne sont pas satisfaisables sur toutes les données actuelles sans arbitrage.** Pour un doublon neutralisé, un zéro sans preuve ou un Comptabilisé non documenté, on ne peut imposer simultanément deux statuts seulement, des références obligatoires et aucune valeur fictive, sans définir le traitement de ces cas.

Aucune modification du code applicatif, des données métier, des sauvegardes, aucun déploiement, migration, commit ou push effectués pendant cet audit.

## 2. Périmètre, méthode et résultats exhaustifs

Sources analysées : les deux fichiers de `output/export-jdd-urgent/`, leurs empreintes de livraison, le script urgent exécuté, ses corrections et preuves, les audits des dumps des 28 et 29 décembre, ainsi que le code courant du dépôt. Le rapport opérationnel est situé dans `output/export-jdd-urgent/rapport-export.md`.

La base lue est **export_urgent**, campagne **5**, sur **127.0.0.1:55459**. C’est la copie corrigée utilisée pour produire ces fichiers, et non la production active. La base **audit_export**, original restauré du 29 décembre, a également été interrogée en lecture seule pour comparer les états avant/après le traitement urgent. Le dump du 28 décembre est couvert par ses résultats d’investigation conservés ; aucune nouvelle restauration n’était nécessaire à cette phase.

Toutes les connexions d’audit imposent `default_transaction_read_only=on`, puis `REPEATABLE READ, READ ONLY`. Aucun service d’écriture ou recalcul persistant du cadrage n’a été exécuté. Les empreintes des fichiers Excel correspondent à celles de leur livraison.

Le script lit le XML Excel en flux et rapproche chaque ligne avec des curseurs PostgreSQL ordonnés selon le moteur natif : projet, exercice, Id Atlas, puis contributions générées par projet/exercice/identifiant. Les deux flux sont épuisés sans reste. La vérification monétaire des cellules respecte l’arrondi natif au centime : la représentation XML binaire `97.76000000000001` est comparée à 97,76 €, sans modifier les montants stockés ni le fichier. Les montants exacts des contributions sont contrôlés séparément en base.

| Indicateur | Campagne complète | Projets à matrice |
| --- | ---: | ---: |
| Lignes de données | 469 215 | 244 065 |
| Lignes Atlas | 468 231 | 243 469 |
| Lignes générées | 984 | 596 |
| Comptabilisé | 466 077 | 242 186 |
| Envoyé SAGE | 2 154 | 1 283 |
| Statut vide | 984 | 596 |
| Statut inattendu | 0 | 0 |
| Comptabilisé sans pièce | 78 | 31 |
| Comptabilisé sans date | 78 | 31 |
| Comptabilisé avec date renseignée invalide/hors exercice | 0 | 0 |
| Comptabilisé sans montant SAGE | 72 | 27 |
| Envoyé SAGE avec informations comptables | 81 | 71 |
| Générées sans statut Comptabilisé | 984 | 596 |
| Générées avec informations comptables incomplètes | 3 | 3 |
| Charge projet vide | 984 | 596 |
| Montant SAGE renseigné égal à zéro, tous statuts | 1 901 | 703 |
| Montant SAGE absent, tous statuts | 2 145 | 1 239 |
| **Lignes distinctes avec anomalie cible** | **1 143** | **698** |
| Contrôles en échec, avec recouvrements | 3 264 | 1 951 |
| Projets impactés | 115 | 67 |

La différence entre le compteur du job historique, 244 060, et les 244 065 lignes du fichier matrice est déjà expliquée par cinq générations intervenues après le début du job, avant le dump. Ce n’est ni une omission ni une duplication du présent audit.

Le rapprochement exhaustif Excel/base prend environ **82 secondes pour le global et 35 secondes pour la matrice** sur l’environnement local, hors qualifications complémentaires. Ce ne sont pas des mesures de performance d’un correctif futur.

## 3. Typologie et exemples des anomalies de statuts

| Famille dédupliquée | Global | Matrice | Origine démontrée |
| --- | ---: | ---: | --- |
| Générations sans statut/charge projet | 984 | 596 | Construction incomplète de `_generated_row()` |
| Comptabilisés sans pièce/date | 78 | 31 | Sources Atlas incomplètes conservées, sans affectation effective démontrée |
| Envoyés SAGE avec informations comptables | 81 | 71 | Conservation des colonnes source, sans nettoyage selon le nouveau statut cible |

Exemples traçables dans les CSV :

- Génération ODS **1**, projet `17SANAN338`, pièce `ODS012607000344`, montant SAGE **1,46 €** : statut et charge projet vides.
- Génération financière en REVIEW **816**, projet `23EDI0C377`, contribution **4 500 €** : statut, pièce et date exportés vides alors que l’écriture SAGE liée existe.
- Atlas **1699604**, projet `19DDU0C126` : `Envoyé SAGE`, montant SAGE **0**, sans pièce/date. Zéro est bien une information renseignée ; ce cas viole donc aussi la règle cible « champs comptables vides ».
- Atlas **1784999**, projet `20GDH0C171` : Comptabilisé incomplet, un candidat SAGE compatible identifié ; ce candidat ne constitue pas encore une réservation/validation démontrée.
- Atlas **1734866**, projet `22PSE0C169` : doublon neutralisé à zéro, sans référence comptable ; le réaffecter automatiquement sur son candidat SAGE reviendrait à annuler la décision de doublon.

Les comptes de contrôles se recouvrent : une génération peut échouer simultanément sur statut, charge projet et complétude. Les 3 264 échecs ne sont pas 3 264 dépenses.

## 4. Causes racines démontrées et point d’intervention

### Lignes générées

`Reconstruction._generated_row()` initialise les 31 colonnes à `None`, renseigne quelques attributs, puis uniquement la colonne choisie par `amount_field`. Dans cette campagne, cette politique vaut `total_sage_charges` : **R est alimentée, Q ne l’est pas**. Le statut M n’est jamais renseigné. Le commentaire du code confirme que M reste vide.

Pour une contribution REVIEW, le même composant ne renseigne ni date ni pièce, même si les références de l’écriture liée sont disponibles. La sérialisation Excel ne perd pas ces valeurs : elles sont déjà absentes avant écriture.

### Lignes Atlas

`_atlas_row()` part des données source et applique les décisions effectives. Pour une source Envoyé SAGE, il choisit le statut selon les affectations effectives, mais ne vide pas systématiquement les anciennes colonnes comptables lorsque le statut reste Envoyé SAGE. Les 81 cas comportent tous un montant SAGE ; 16 comportent aussi une pièce et une date. Parmi eux : 65 revues UNMATCHED/DRAFT et 16 MATCH_CONFIRMED_ATLAS non validées effectivement, dont une REJECTED.

Une source Comptabilisé incomplète sans preuve effective conserve son statut et ses manques. C’est distinct d’un défaut de mapping.

### Architecture recommandée

Centraliser dans la reconstruction un résultat métier du type : **statut cible, montant effectif, références, preuve d’effectivité, complétude et motifs de réexamen**. Les deux branches Atlas/générée utilisent ce résultat. `corrected_jdd_excel.py` reste responsable de typage/format/arrondis et restitue les valeurs décidées ; il ne choisit pas le statut ni une pièce parmi plusieurs.

`jdd_export.py` orchestre la photographie cohérente, l’autorisation, les limites et la génération ; `export_jobs.py` assure la vie du job et le diagnostic. Aucun des deux ne doit réparer les données à la volée.

## 5. Dépenses générées, conservation des montants et partage des pièces

Le global contient **822 générations ODS et 162 financières hors ODS**. Les 984 contributions exportables sont **981 ACTIVE et 3 REVIEW**.

Mesures exactes sur les données :

- **984 contributions pour 984 écritures SAGE distinctes**.
- Somme des contributions : **790 474,13 €** ; somme des écritures SAGE correspondantes : **790 474,13 €**.
- Aucun montant différent de sa source SAGE dans ce jeu de données, aucune inversion de signe, aucun dépassement du montant source.
- Aucun chevauchement avec une affectation manuelle active sur les mêmes écritures.
- **14 couples projet/pièce regroupent 40 lignes générées** : plusieurs lignes comptables d’une même pièce sont légitimes. Le numéro de pièce seul ne doit pas servir de clé de déduplication.

Le correctif proposé doit renseigner **Q et R avec la contribution effective**, pas avec le total de toute la pièce, et M avec Comptabilisé lorsque la contribution est effective et la preuve complète. Il ne faut pas copier cette règle sur une écriture entière si une contribution future n’en représente qu’une part.

L'assessment et la contribution ne sont pas interchangeables : **969 ACTIVE ont un assessment READY ; 12 ACTIVE ont un assessment REVIEW et une génération vérifiée ; trois contributions sont elles-mêmes REVIEW et vérifiées historiquement**. Exclure tous les assessments REVIEW retirerait donc aussi 12 générations déjà confirmées. La règle doit porter sur l'effet de contribution et sa fraîcheur, pas sur un seul libellé interne.

Les mesures d'identité/somme excluent un doublon de génération sur la même écriture et un chevauchement avec les parts manuelles actives. Elles ne suffisent pas à exclure tout recouvrement économique avec Atlas : les trois REVIEW signalent justement des contreparties plausibles. Leur rapprochement et leur effectivité doivent être arbitrés avant de certifier cette absence au sens métier.

**Attention aux totaux de colonnes lors de la recette :** compléter Q ajouterait **790 474,13 €** à son total affiché si les 984 contributions restent incluses, alors que ces montants existent déjà dans les contributions et le cadrage. Vider R sur les 81 Envoyés SAGE retirerait **1 012 487,43 €** de valeurs source non restituables sous le nouveau statut (**1 005 601,85 €** sur la matrice). Ce sont des changements de restitution explicitement demandés, pas des changements d'affectations. La conservation doit être vérifiée sur le registre des montants effectifs ; promettre simultanément une somme brute Q/R historique inchangée et ces nouvelles règles serait contradictoire.

Les trois REVIEW sont :

| Projet | Génération | Contribution |
| --- | ---: | ---: |
| `23EDI0C377` | 816 | 4 500,00 € |
| `23EDI0C378` | 532 | 22 155,00 € |
| `25EDI0C033` | 486 | 45,18 € |

Leur source comptable initiale et l’entrée SAGE actuelle sont identiques ; les montants sont égaux. Le motif d’assessment concerne une contrepartie Atlas plausible/un groupe en écart. **Les références sont techniquement déterminables**, mais le caractère effectif d’une contribution incluse en REVIEW doit être explicitement confirmé dans la règle cible. Recommandation : conserver le signal de réexamen séparément du statut comptable lorsque la dernière contribution confirmée reste incluse au cadrage. Ne pas décider que REVIEW signifie automatiquement Envoyé SAGE, ni la supprimer silencieusement.

## 6. Comptabilisés incomplets et affectations multiples

### Les 138 sources incomplètes ne sont pas toutes des anomalies exportées

Les **138 sources Comptabilisé incomplètes**, dont **52 dans la matrice**, ont toutes le masque 7 : montant SAGE, pièce et date source absents/invalides.

- **60 sont régularisées par un lien courant et effectif**, avec une part et une référence complète ; 21 sont dans la matrice. Leur export est complet : la source immuable demeure incomplète sans que la restitution le soit.
- **78 restent incomplètes dans l’export**, dont 31 dans la matrice.

Recherche ensembliste de preuves, sur projet/exercice et référence disponible (pièce ou BAP), puis compatibilité identité/date/tiers/montant :

| Qualification des 138 sources | Nombre |
| --- | ---: |
| Lien manuel effectif existant | 60 |
| Candidat compatible unique, pas une preuve validée | 56 |
| Candidats présents mais compatibilité complète non établie | 17 |
| Aucune candidature par les références disponibles | 4 |
| Plusieurs candidats compatibles | 1 |

**Les 56 candidats uniques comprennent quatre doublons neutralisés.** Ils ne doivent pas être réactivés. Restent **52 candidats uniques hors décisions neutralisées**, susceptibles d’une régularisation après vérification de capacité, de réservation, de fraîcheur et de la décision. Ce nombre n’est pas un nombre de réparations automatiques déjà prouvées.

Parmi les 78 non régularisés, **quatre DUPLICATE et deux corrections explicites à zéro** ont un montant exporté égal à zéro, mais aucune pièce/date. Les deux zéros sont Atlas `1587122` / `23PSE0C318` et `1709649` / `24DDU0C258`, reconnus par `zero_incomplete.explicit_zero()`.

Ne pas rétrograder ces cas en Envoyé SAGE, fabriquer une pièce/date, ni annuler leur décision. Il faut arbitrer entre une exception documentée à la complétude pour les neutralisations, un statut/une représentation distincte, ou une annexe explicite avec conservation exhaustive des lignes et montants. Ces choix changent le contrat cible et ne sont pas implémentés ici.

### Affectations multiples et partages

- Les 456 liens manuels n’ont chacun qu’une part dans ce dump ; **deux écritures sont partagées entre deux liens**, avec sommes exactes de **362,24 €** et **297,25 €**. Le montant entier de l’écriture ne doit pas être dupliqué sur chaque dépense.
- L’examen natif de **19 revues à références multiples** confirme 18 lignes avec deux parts et une avec quatre parts. Dans les 19 cas, les parts partagent **une même pièce et une même date** : le format scalaire actuel suffit.
- Pour plusieurs pièces ou dates distinctes, `apply_references()` vide la référence scalaire ambiguë et conserve les détails des parts dans les commentaires. Ce comportement préserve les preuves mais entrerait en conflit avec la nouvelle obligation de pièce/date scalaires. Aucun choix arbitraire de « première pièce » n’est acceptable. Une représentation structurée/annexe ou une ventilation à conservation stricte des montants doit être arbitrée avant de couvrir ce cas futur.

## 7. Faisabilité de la correction monétaire automatique

### Ce que démontre le traitement urgent

Sur la base originale du 29 décembre : **456 liens, trois sommes non exactes**. Sur la copie ayant produit les fichiers : **456 liens, zéro somme non exacte**, mêmes affectations. Il y a sept liens négatifs et deux écritures partagées ; toutes les sommes manuelles observées sont au centime. Les liens avec correction active passent de 157 à 160.

Le script urgent a utilisé `correct_inventory()`, puis un alignement autonome du lien conservant les PK/activité des allocations, `_mirror_link()`, `_finish()` et `collective_review_changes()`. Les services natifs ont recalculé le cadrage et vérifié la capacité. **4 322 autres lignes des projets concernés sont restées identiques** avant/après. Cette preuve porte sur trois cas sans correction préexistante à préserver.

### Limites démontrées

| Composant | Précision actuelle |
| --- | --- |
| `AtlasAdjustment.amount` | 2 décimales |
| `ManualReconciliation.amount` | 2 décimales |
| `ControlContribution.amount` | 2 décimales |
| `ManualAllocation.amount` / inventaire SAGE | 9 décimales |
| `SalaryContribution.amount` | 9 décimales exactes, stockées en texte |
| Écrivain Excel, colonnes monétaires | Arrondi explicite au centime, ROUND_HALF_UP |

Une vérification pure du service existant, sans écriture, démontre : **100 → 99,999** est admissible sous une tolérance de 0,01 €, mais `validate_adjustment(AMOUNT)` le refuse car la cible a plus de deux décimales. Les cas 100 → 99,99 ; 100 → 100,01 ; −100 → −99,99 sont acceptés par la correction AMOUNT. Une inversion 100 → −99,99 est refusée.

Donc une promesse de conservation exacte à neuf décimales jusqu’au fichier ne peut être assurée par le simple correctif AMOUNT : les champs et l’écrivain imposent une politique de précision différente. La précision Excel de quinze chiffres significatifs reste également une limite à traiter explicitement pour les grands montants.

### Intégration sûre d’une adaptation automatique

La tolérance doit être évaluée **une seule fois sur la référence métier avant adaptation**, jamais recalculée après avoir déplacé cette référence. La somme effective est calculée en Decimal sur les parts admissibles ; pas d’arrondi artificiel des écritures.

La transaction de confirmation existante constitue le bon point d’intégration : droits et campagne verrouillés, versions/UUID vérifiés, capacité SAGE contrôlée, parts connues, puis publication cohérente du lien, de la revue, du cadrage et de l’historique. Aucun bouton ou confirmation supplémentaire ne doit être ajouté pour le cas automatique défini.

Ne pas réappeler aveuglément `confirm_inventory_link(replace_existing=True)` : il désactive les parts existantes et en crée de nouvelles. Ne pas appeler `correct_inventory()` après validation sans resynchroniser versions et signatures : il rend la revue obsolète. La future primitive partagée doit faire ces opérations ensemble et publier l’audit après l’état final.

Une somme exacte ne doit créer aucune correction supplémentaire. Une correction utilisateur ne doit pas être effacée ou son commentaire remplacé par un texte technique. Une SIGN_ERROR doit conserver sa preuve et son rôle ; l’écraser par AMOUNT peut être refusé par le contrôle de signe source et perdrait sa sémantique. Les sept corrections de signe actives ne sont pas liées aux trois cas urgents : leur traitement combiné reste un cas à concevoir et tester.

## 8. Comparaison des options et recommandation

Les complexités ci-dessous sont relatives, pas un engagement de délai.

| Critère | A — Correction automatique AMOUNT existante | B — Référence et montant effectif distincts, extension localisée |
| --- | --- | --- |
| Complexité | Faible à moyenne sur les seuls cas au centime ; plus forte si généralisée | Moyenne, contrat explicite et nombre limité de modèles/services |
| Réutilisation | Forte : correction, miroir, recalcul, audit | Forte : mêmes verrous, preuves, contrôles et export strict |
| Migration | Non pour le sous-ensemble centime ; requise pour étendre la précision/provenance | Oui : précision du montant effectif et référence/version de confirmation ; contributions à examiner |
| Corrections humaines/de signe | Risque de substitution/surcharge du même objet | Référence corrigée et preuve de signe conservées séparément de l’affectation effective |
| Reprise | Réutilisable sous conditions, avec risques d’absorption/dates | Compatibilité à adapter explicitement sur référence et effet, sans réinterprétation de décision |
| Précision > 2 décimales | Non couverte sans extension et arbitrage Excel | Stockage exact possible ; arbitrage Excel toujours nécessaire |
| Historiques | Réparation ciblée possible mais risque de redater/requalifier | Backfill ciblé avec provenance ; anciennes preuves intactes |
| Performance | Somme des parts déjà chargées, coût limité | Même coût asymptotique ; colonnes supplémentaires sans requête par ligne |
| Retour arrière | Code plus simple, mais données adaptées déjà présentes | Migration additive et transition de lecture ; retour sans suppression de données |
| Maintenabilité | Bonne si le périmètre reste strictement défini ; confusion si correction sert à plusieurs motifs | Meilleure séparation référence/correction utilisateur/effet comptable |

**Recommandation pour l’ensemble des invariants demandés : B localisée**, en conservant l’automatisation transparente de l’alignement au moment de la confirmation. Il ne s’agit pas d’une refonte de l’application : faire évoluer le contrat du lien et les fonctions partagées, puis adapter les deux reprises. Les contrôles stricts d’export restent actifs.

Schéma conceptuel : conserver la référence source et la correction utilisateur comme base métier ; enregistrer la référence utilisée à la confirmation avec sa version ; retenir comme montant effectif la somme exacte des parts. `current_manual_link()` vérifie la référence/version, plutôt qu’une égalité confondant référence et effet. `business_inputs()`, le miroir de revue et le cadrage utilisent le même effet. `effects()` conserve l’égalité exacte entre parts et montant effectif.

**Alternative de livraison minimale A :** acceptable pour les cas au centime sans conflit de correction, après validation explicite de ce périmètre. Elle résout les cas observés mais ne satisfait pas, à elle seule, une garantie générale sur tous les parcours actuellement capables de porter neuf décimales. Ne pas modifier silencieusement leur admissibilité pour éviter une migration.

## 9. Validations historiques et régularisation des données existantes

Séparer trois groupes : décisions exactes inchangées ; régularisations déterministes avec preuve effective et versions concordantes ; décisions nécessitant un arbitrage (correction de signe/utilisateur incompatible, preuve ambiguë, capacité non démontrée, source réellement modifiée).

La réparation doit être une opération dédiée avec prévisualisation, PK/identité métier, montants exacts, versions/signatures, justification et résultat attendu. Verrouillage de campagne, transaction atomique, UUID stable, absence d’effet au rejeu, nouvelle preuve technique distincte et conservation de l’acteur/date de la décision humaine d’origine. Ne jamais réécrire les événements scellés ; `HistoricalEvent` contrôle déjà leur immutabilité.

Les 52 candidats uniques d’incomplets non neutralisés ne sont pas assimilables aux trois anomalies monétaires du traitement urgent : certains n’ont aucune affectation validée. Créer une allocation serait une décision métier supplémentaire, pas un simple alignement de montant.

Le moteur d’export ne doit devenir ni un réparateur de base, ni un validateur implicite de propositions non confirmées.

## 10. Reprises intercampagnes

`intercampaign.carry_decisions()` restaure correction/lien/parts et `_restore_line()` conserve l’origine de validation et, sous ses conditions, sa date. `business_carry._carry_legacy_actions()` rejoue les services de correction/confirmation ; `_mirror_link()` peut alors fixer une nouvelle date/origine. Ne pas supposer que les deux chemins garantissent déjà la même conservation des métadonnées historiques.

Pour A : vérifier reprise de la correction automatique, absence de double application et absorption éventuelle lorsque la nouvelle source reflète la correction. Préserver la distinction auteur humain/auteur technique. Pour B : reprendre la référence de confirmation, l’effet et les versions comme un ensemble ; garder l’égalité exacte des parts à l’effet.

Les sources inchangées et les preuves SAGE identiques ne doivent pas recréer l’écart ni déclencher un réexamen technique injustifié. Un changement réel de source, de politique, de droits ou de preuve doit conserver les réexamens légitimes. L’absorption existante d’une correction ne doit pas être généralisée à des changements non démontrés.

## 11. Risques d’intégrité et arbitrages indispensables

1. **Précision** : définir l’exactitude exigée en base et dans Excel ; les neuf décimales admises ne sont pas représentées exactement par les champs/arrondis actuels.
2. **78 incomplets, dont six neutralisations** : aucun reclassement automatique ni référence fictive. Décider le contrat de restitution si aucun des deux statuts complets ne peut être honnêtement produit.
3. **REVIEW inclus** : confirmer si l’effet comptable conservé peut être rendu Comptabilisé avec un signal séparé de réexamen ; trois cas réels documentés.
4. **Références multiples distinctes** : définir une représentation fidèle avant d’imposer une pièce/date scalaires obligatoires.
5. **Correction utilisateur/de signe** : ne pas confondre la correction de la référence et l’effet d’une affectation ; ne pas remplacer silencieusement un motif existant.
6. **Annulation** : définir explicitement si une adaptation automatique cesse avec le lien. Une correction technique ne doit pas survivre comme une correction humaine si le rapprochement est annulé ; ne pas annuler une correction humaine avec lui.
7. **Concurrence** : tous les producteurs utilisent le verrou campagne, les versions et la réservation exacte. Le précontrôle n’est pas une autorisation durable ; revalidation sous verrou à la confirmation.

## 12. Performance et précontrôle

Le précontrôle proposé réutilise la même règle centrale et les chargements `DecisionBatch`, avec une photographie cohérente, des lots bornés et une collecte exhaustive des motifs. Pas de requête par dépense et pas de recalcul complet de campagne à chaque clic. L’alignement du montant réutilise les parts déjà chargées.

Mesurer séparément CPU, requêtes, durée de confirmation, calcul de cadrage, génération XLSX, mémoire et import. Les temps d’audit XML ne sont pas un budget d’exécution du moteur. Une extension de contrat correctement chargée ne justifie pas une dégradation asymptotique ; ce point reste à vérifier par recette après implémentation.

## 13. Migrations

Le correctif de restitution des générations et la centralisation des statuts peuvent être conçus **sans migration** si le contrat conserve les colonnes existantes. Ajouter une provenance structurée/annexe peut en nécessiter une selon l’arbitrage.

Une simple AMOUNT automatique sur les trois cas centime n’exige pas de migration, comme le démontre le traitement urgent. La couverture générale à neuf décimales exige au minimum un examen de `ManualReconciliation`, `AtlasAdjustment` si cette option est retenue, et `ControlContribution`. L’option B requiert une migration additive et un backfill classé par déterminabilité, jamais une mise à jour aveugle de toutes les décisions.

Conserver temporairement les deux lectures compatibles, vérifier le schéma effectif avant déploiement et traiter la politique d’arrondi Excel séparément. Ne pas promettre « sans migration » pour la solution générale tant que ces points ne sont pas arbitrés.

## 14. Recommandations priorisées et observabilité

| Priorité / recommandation | Complexité | Composants | Risque | Dépendances |
| --- | --- | --- | --- | --- |
| P0 — Précontrôle descriptif exhaustif et diagnostic opérateur | Faible/moyenne | reconstruction, export_jobs, diagnostics autorisés | Faible si lecture seule ; élevé si bloquant activé trop tôt | Aucun correctif monétaire requis pour mesurer |
| P0 — Compléter les générations ACTIVE : M/Q/R et références de la contribution | Faible | `_generated_row()`, règle de restitution | Moyen : conservation des montants et absence de doublons | Arbitrage REVIEW pour inclure les trois cas |
| P0 — Statut/complétude centralisés et nettoyage des Envoyés dans la seule restitution | Moyenne | `_atlas_row()`, `_generated_row()`, effets | Moyen | Arbitrages zéros/incomplets/références multiples avant publication stricte |
| P1 — Contrat monétaire référence/effet, ou A limitée explicitement validée | Moyenne/élevée selon couverture | business, modèles, incomplets, cadrage, revue | Élevé : références, signes, versions | Décision précision et modèle |
| P1 — Régularisation historique et reprises cohérentes | Moyenne/élevée | deux reprises, services et historique | Élevé si acteur/date ou décision réécrits | Contrat monétaire validé |
| P2 — Mesures et affichage de réexamen séparé du statut comptable | Moyenne | diagnostics/export/écrans autorisés | Faible/moyen | Définition d’effectivité REVIEW |

Les dix invariants du prompt doivent être contrôlés : deux statuts autorisés et non vides, complétude des Comptabilisés, vide comptable des Envoyés, générations effectives comptabilisées, montants exacts, absence d’omission/doublon et concordance au cadrage quand déterminable.

**Ne pas activer un nouveau blocage strict sur l’historique sans traitement préalable : il ferait échouer l’export global sur 1 143 lignes et le périmètre matrice sur 698 lignes.** Piloter d’abord le précontrôle en mode diagnostic, résoudre/arbitrer, puis activer le contrat strict de manière maîtrisée.

Pour `ReconstructionBlocked`, journal structuré : job, campagne, projet, identité Atlas/générée, code stable, champs manquants, référence de support. Les montants/pièces/commentaires restent réservés aux opérateurs habilités. Le logger actuel ne sérialise pas automatiquement les attributs de l’exception et le job conserve un message générique ; un `extra=` seul ne suffit pas avec le formateur textuel courant. Le message utilisateur ne doit pas exposer un autre portefeuille.

## 15. Découpage proposé

1. Règle centrale/précontrôle et observabilité en lecture seule, sans nouveau blocage en production.
2. Restitution ciblée des générations et séparation statut comptable/réexamen, après arbitrage des trois REVIEW ; autonome par rapport au changement monétaire.
3. Projection Atlas des statuts et champs associés ; traitement explicite des incomplets/neutralisations et références multiples avant activation stricte.
4. Contrat monétaire et migration éventuelle, confirmation atomique et cadrage ; les deux reprises font partie du même lot de compatibilité.
5. Régularisation historique prévisualisée puis recette sur les deux dumps ; activation des nouveaux contrôles seulement après mesure.

Pas de refonte générale ni de chantier futur de génération collective imposé. Ce futur parcours devra simplement utiliser le même contrat et les mêmes contrôles, plutôt qu’une autre règle de statut/montant.

## 16. Plan de tests et de recette après validation

**Monétaire :** somme exacte sans correction parasite ; ±0,01 € ; hors tolérance ; montants négatifs ; parts > 2 décimales ; capacités et parts multiples/partielles ; partage d’écriture ; correction humaine préexistante ; SIGN_ERROR ; confirmation/remplacement/révision/annulation/réexamen ; double soumission et concurrence ; signatures/versions ; origine/date et deux reprises successives.

**Statuts :** Envoyé sans rapprochement ; proposition non validée ; Confirmé Atlas non validé, rejeté ou obsolète ; rapprochement effectif ; Comptabilisé source complet ; incomplet régularisé/non régularisé ; zéro réellement renseigné ; pièce/date absentes ; doublon neutralisé ; zéro explicite sans preuve ; générations ODS/financières ACTIVE/REVIEW, annulées, supprimées, suspendues ou remplacées ; pièce à plusieurs lignes, partages, références/dates distinctes.

**Données réelles :** restaurations isolées des dumps des 28 et 29 décembre, sans toucher aux sauvegardes. Avant/après : compte et identité de chaque ligne, sommes exactes et affichées selon la politique arbitrée, références, statuts, affectations et réservations, décisions historiques, lignes initialement cohérentes, imports successifs, durée/requêtes/mémoire. Inclure les deux écritures manuelles partagées, les 19 revues multiples et les 14 pièces générées multilignes.

Les fichiers actuels et CSV sont les témoins d’audit, pas une recette réussie du futur correctif. Aucune implémentation ou simulation de migration/réparation n’a été faite ici. Les vérifications pures du validateur et la lecture native des effets ont servi à démontrer les limites, sans écriture.

## 17. Déploiement et retour arrière proposés

Valider d’abord les arbitrages, le contrat et le périmètre de migration. Recetter en environnement isolé sur les deux dumps ; rapprocher tous les résultats ; contrôler l’impact des nouveaux blocages et les performances avant promotion. Prévisualiser les réparations historiques et disposer d’un état avant/après conservé.

Pour une évolution de schéma, privilégier l’ajout compatible puis le backfill validé ; ne pas supprimer l’ancien champ ni les preuves au premier déploiement. Le code de repli doit comprendre les décisions déjà produites par le nouveau contrat. Une migration inverse ou restauration de production n’est pas un retour arrière anodin et doit faire l’objet d’une procédure distincte.

Un lot de restitution sans migration peut être réversible par code, mais ne constitue pas un motif pour activer des contrôles historiques encore non arbitrés. Les adaptations de données doivent conserver leur journal et ne pas être annulées en écrasant les décisions utilisateurs.

## 18. Arbitrages restants, preuves et reproduction

Décisions à valider avant implémentation :

- A limitée au centime ou B localisée pour la couverture générale ; précision exacte attendue dans Excel.
- Traitement des 78 Comptabilisés non régularisés, notamment quatre doublons et deux zéros sans preuve.
- Effectivité des trois REVIEW inclus et séparation du signal de réexamen.
- Représentation de plusieurs références/dates distinctes.
- Cycle de vie d’un ajustement automatique en présence d’une correction utilisateur/de signe, et lors de l’annulation/reprise.
- Conditions de passage du précontrôle descriptif au blocage de publication.

Faits établis : statistiques des deux fichiers, identité Excel/base, causes de construction, preuves SAGE disponibles, contrôles natifs sur **238 observations** (219 cas liés aux anomalies/incomplets et 19 répartitions multiples), limites du validateur et différences de précision. Hypothèses/choix restant à valider : portée générale des réparations, effet métier de REVIEW, contrat de neutralisation et précision Excel, absence de régression du futur correctif et performances après modification.

Livrables dans `output/audit-fiabilisation-jdd/` :

- [Anomalies exhaustives dédupliquées](output/audit-fiabilisation-jdd/anomalies-statuts-jdd.csv) — 1 143 lignes, avec indicateur de périmètre matrice.
- [Synthèse globale et matrice](output/audit-fiabilisation-jdd/synthese-statuts-jdd.json).
- [Anomalies des générations](output/audit-fiabilisation-jdd/anomalies-depenses-generees.csv) — 984 lignes.
- [Comptabilisés source incomplets, régularisés ou non](output/audit-fiabilisation-jdd/comptabilises-incomplets.csv) — 138 lignes.
- [Mesures des deux bases](output/audit-fiabilisation-jdd/faisabilite-mesures-sql.json), [effets natifs et limites pures](output/audit-fiabilisation-jdd/decisions-natives-et-limites.json), [preuves des générations](output/audit-fiabilisation-jdd/depenses-generees-preuves.json).
- [Journal d’audit](output/audit-fiabilisation-jdd/execution.log) et [intégrité du code](output/audit-fiabilisation-jdd/verification-code.json).
- [Contrôles de livraison de l’audit](output/audit-fiabilisation-jdd/validation-audit.json) : déduplication, cohérence des comptes, empreintes des Excel et des 529 fichiers applicatifs inchangées. Les CSV présentent les dates en ISO et les montants selon le format monétaire natif ; les valeurs XML brutes restent dans des colonnes de preuve.

Reproduction depuis la racine du dépôt, sur les mêmes fichiers et copies locales :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe output/audit-fiabilisation-jdd/auditer_exports.py
app-suivi-reconciliation/.venv/Scripts/python.exe output/audit-fiabilisation-jdd/auditer_faisabilite_sql.py
app-suivi-reconciliation/.venv/Scripts/python.exe output/audit-fiabilisation-jdd/qualifier_decisions.py
app-suivi-reconciliation/.venv/Scripts/python.exe output/audit-fiabilisation-jdd/finaliser_preuves.py
```

Les quatre scripts sont autonomes, placés dans le répertoire dédié, et n’exécutent aucune écriture métier. **Aucune implémentation à engager avant validation des conclusions et arbitrages.**
