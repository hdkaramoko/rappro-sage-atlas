# Future correction effective d'Atlas depuis la validation

## Statut de cette analyse

Ce document prépare un arbitrage ultérieur. Il ne décrit pas une fonctionnalité
backend livrée. La refonte d'interface maintient les propositions de correction
dans la mémoire du navigateur et bloque leur validation effective.

## Définition actuelle d'Atlas retenu

`business.source_amount(CampaignInventory)` détermine le montant source de référence :
charges projet pour les Envoyé SAGE ordinaires ; charges Sage Atlas lorsque les
preuves pièce/date/montant sont présentes ; pour les Comptabilisé, champ défini
par la politique de campagne. Ce choix ne modifie jamais la photographie importée.

`business.retained_amount` applique ensuite la base métier courante : une correction
`AtlasAdjustment` active de type `AMOUNT` fournit son montant ; un `DUPLICATE`
retient zéro. Pour un Comptabilisé incomplet confirmé, un lien manuel courant
peut fournir le montant retenu. Sans correction ni cas particulier, la valeur
provient de `source_amount`. Il ne faut donc pas assimiler systématiquement
Atlas retenu aux charges projet source ou au montant Sage affecté.

## Services et modèles réutilisables

`CampaignInventory` conserve les données source, le rattachement de contrôle et
la version métier. `AtlasAdjustment` conserve le motif, le montant, l'état actif,
la version, le commentaire, l'auteur et la date. Son montant est un Decimal EUR
à deux décimales. `ManualReconciliation` et `ManualAllocation` concernent les
liens explicites à l'inventaire Sage ; ils ne sont pas des propositions de correction.

`validate_adjustment` centralise les motifs et la validité des montants.
`correct_inventory` possède les droits, le verrou de campagne, la version
optimiste, l'idempotence, l'audit et les recalculs. `_finish`, `affected_keys` et
`recalculate` actualisent les cibles concernées et enregistrent les actions métier.

La future évolution devrait orchestrer ces services, sans réécrire leurs règles
dans le navigateur ni traiter un montant proposé comme une source importée.
Les corrections réellement enregistrées par le parcours existant doivent rester
distinctes des simulations locales.

## Validation individuelle et collective

`review.decide` enregistre les décisions individuelles avec versions, signatures,
réservations et audit. `prepare_review_change` contrôle une correction active :
le montant validé doit correspondre au montant métier retenu ; un doublon exclu
ne devient pas validable par simple alignement sur Sage.

`group_review.confirm_group` recontrôle la proposition signée et les disponibilités,
conserve les décisions antérieures, puis appelle `decide` dans une transaction
commune. Les corrections changent la base métier et peuvent invalider les versions
ou signatures. Il serait incorrect d'appeler successivement une API de correction
puis la validation actuelle avec les jetons établis avant cette correction.

À arbitrer : une future opération « corriger et valider » devrait vérifier une
fois les versions initiales sous le verrou commun, appliquer les corrections
autorisées, reconstruire le contexte interne actualisé, puis valider les
affectations individuelles. Toute erreur sur une correction, une décision,
un recalcul ou un audit devrait annuler l'ensemble des nouvelles modifications.
Les validations déjà acquises resteraient protégées par leur révision explicite.

Il faudrait également définir le comportement lorsqu'une partie des corrections
est valide mais qu'une ligne ne peut pas être rapprochée : aucune persistance
partielle implicite ne doit être introduite.

## Contrôles financiers et cadrage

Une correction modifie Atlas retenu, pas la valeur des écritures Sage ni les
données sources. La réservation Sage doit rester égale aux écritures réellement
retenues. Les contrôles doivent comparer ces bases distinctes, avec les mêmes
tolérances, signes, disponibilités et protections contre les doubles affectations.

Les corrections peuvent se compenser, comme dans l'exemple des ±700 €, ou modifier
le total Atlas. Il faut recalculer les écarts individuels et globaux sur les
valeurs effectivement persistées. Un total de groupe inchangé ne dispense pas
des contrôles par ligne.

La future orchestration devrait consolider les clés de contrôle affectées et
les projets de cadrage afin d'éviter un recalcul complet après chaque ligne.
Les compteurs et états matérialisés doivent refléter les nouvelles bases, avec
contrôle final de capacité avant commit, comme dans les services existants.

## Précision et justification

L'inventaire Sage peut conserver neuf décimales, alors que `AtlasAdjustment.amount`
en conserve deux. La simulation actuelle calcule exactement jusqu'à neuf décimales.
La future persistance doit préciser la politique applicable aux propositions
issues de Sage, sans arrondi silencieux ni assouplissement des tolérances.

Il faut également arbitrer les motifs, commentaires et éventuelles obligations
de justification lorsqu'un utilisateur aligne plusieurs montants. Un bouton
d'alignement ne doit pas constituer une justification métier en lui-même.

## Exports, historique et révision

Les exports doivent conserver la distinction entre montant source, montant
Atlas retenu et montant Sage affecté. Les photographies `CampaignReview`, les
événements `ReviewEvent` et les actions `CampaignAction` doivent présenter une
correction et une validation cohérentes, attribuées au même auteur et corrélables
à l'opération lorsqu'elles sont confirmées ensemble.

Une révision individuelle doit libérer les seules réservations de la ligne.
À arbitrer explicitement : une révision du rapprochement conserve-t-elle la
correction Atlas, ou demande-t-elle une annulation distincte ? Le comportement
actuel sépare ces actions ; il ne faut pas le modifier implicitement.

La conservation entre campagnes doit rester conforme aux mécanismes actuels :
les corrections et liens locaux ne doivent pas être reportés silencieusement
comme s'ils provenaient du moteur ou de la nouvelle source. Les changements
de signature et la raison de nouvelle revue doivent rester explicables.

## Migrations et contrat futur

Les structures de correction et d'audit existent déjà ; leur réutilisation peut
éviter une migration pour la seule saisie d'un montant depuis cet écran. Ce point
reste à confirmer selon le contrat d'idempotence, la corrélation des opérations,
la précision requise et l'éventuel besoin de conserver des brouillons.

Un futur contrat devrait porter explicitement les corrections souhaitées,
leurs motifs et les versions attendues, indépendamment des montants Sage.
Il devra refuser toute référence hors portefeuille, toute ligne validée sans
révision, toute campagne close et tout contexte devenu obsolète. Ce contrat,
les migrations éventuelles et leur implémentation ne font pas partie de cette refonte.

## Recette à prévoir après arbitrage

Tests de correction et validation dans une transaction commune ; rollback sur
erreur intermédiaire et sur erreur de recalcul ; concurrence et rejeu PostgreSQL ;
corrections préexistantes ; signes, zéro et précision ; effets sur contrôles,
cadrage, compteurs et exports ; révision isolée et conservation entre campagnes.
Les scénarios doivent inclure des corrections compensées et non compensées,
sans jamais réécrire les données sources Atlas ou Sage.
