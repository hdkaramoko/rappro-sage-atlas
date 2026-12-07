# Guide utilisateur

## Corriger un Envoyé SAGE lors du rapprochement

Dans l'espace de décision, sélectionnez les écritures Sage, puis saisissez le
montant **Atlas retenu proposé**, ou utilisez l'alignement sur Sage. Le montant
initial reste visible et inchangé. Justifiez toute modification effective ; en
mode groupe, une justification commune suffit pour les lignes corrigées.

Confirmez le rapprochement pour enregistrer ensemble correction, décision et
affectations. Une erreur annule toute l'opération et conserve les saisies à
l'écran. Les lignes déjà validées restent protégées ; le groupe ne traite que
les lignes restantes. Sans modification du montant retenu, aucune nouvelle
justification de correction n'est requise.

Pour une correction active sur un Envoyé SAGE standard, **Réviser le rapprochement**
propose **Conserver le montant corrigé** par défaut ou **Revenir au montant Atlas
source**. Les deux options libèrent les écritures de cette ligne et exigent un
motif. Les autres rapprochements du groupe sont conservés.

Les corrections sont au centime. Une sélection Sage comportant des fractions de
centime incompatibles avec une correction exacte est refusée explicitement.
Après un conflit de version, actualisez la proposition avant de confirmer.

## Parcours généraux

Connectez-vous, puis ajoutez dans **Mon portefeuille** un code déjà connu.

Dans **Mes rapprochements**, deux vues organisent le travail :

- **Envoyé SAGE** s'ouvre sur les lignes à examiner, propositions moteur d'abord.
  Examinez les preuves puis validez ou refusez avec un commentaire. Pour une ligne
  sans correspondance exploitable, utilisez **Rechercher une correspondance**.
  Corriger un montant Atlas et modifier son association Sage sont deux actions
  différentes ; aucune correction ne vaut validation.
- **Contrôle des montants** donne directement accès aux anomalies des pièces.
  Les montants incluent le Comptabilisé et les Envoyé SAGE confirmés. Vous pouvez
  consulter les réconciliés ou tous les contrôles. La fiche distingue le résultat
  courant du diagnostic initial ; une ambiguïté n'est pas résolue par un écart nul.

Pour contester une validation automatique ou manuelle, ouvrez **Réviser le
rapprochement**. Saisissez le motif et confirmez l'annulation, puis recherchez une
autre écriture. Vous pouvez aussi prévisualiser un remplacement et le confirmer
explicitement. L'ancienne décision et les anciennes écritures restent dans
l'historique ; les sources Atlas/Sage ne changent pas. Une campagne historique
reste en consultation seule.

Les filtres **Projet**, **Règle**, **Décision** et **Origine** acceptent plusieurs
choix. **Toutes**, placé en premier, retire la restriction. **Sans correspondance**
se trouve dans Règle. Le compteur et la pagination suivent les filtres ; le lien
de retour conserve la sélection. **Réinitialiser** remet les défauts de l'onglet
actif. Sans JavaScript, décochez Toutes avant de cocher des choix précis.

Les actions compatibles sont reprises au prochain import d'une nouvelle campagne
sur des sources identiques et uniques ; les changements nécessitent confirmation.
Consultez [le parcours détaillé](parcours_metier_rapprochements.md)
pour les exemples, droits et contrôles de sécurité.

### Traiter une ligne comptabilisée incomplète

Depuis **Contrôle des montants → Comptabilisés incomplets → Examiner**, ouvrez
la ligne à traiter. La fiche commence en haut, avec les informations Atlas et
la liste des anomalies sources. **Recherche de correspondance | Correction**
est repliée à l'arrivée : ouvrez-la pour commencer.

Le montant de référence et la tolérance affichés viennent de la campagne.
La tolérance de ce rapprochement peut différer de celle du cadrage comptable.

1. **Rechercher et sélectionner** : utilisez les critères habituels et cochez
   les écritures Sage. La sélection suit les recherches et les pages du tableau.
   Cliquez sur **Voir le récapitulatif**.
2. **Récapituler et corriger si nécessaire** : comparez la référence Atlas, la
   somme Sage, l'écart et les disponibilités actuelles. Le bouton de retour
   retrouve la recherche et les sélections. Si le montant doit être corrigé,
   cochez l'option de correction et renseignez le montant ainsi qu'une justification
   distincte. **Utiliser le montant Sage sélectionné** propose ce montant uniquement
   sur votre demande, lorsque les règles le permettent. **Actualiser l'aperçu**
   recalcule l'écart ; **Annuler la correction envisagée** revient à la référence
   enregistrée, en conservant la sélection. Ces aperçus n'enregistrent aucune correction.
3. **Confirmer** : expliquez le rapprochement et confirmez-le explicitement.
   Si un rapprochement existe déjà, son remplacement exige la case dédiée.
   La correction éventuelle et l'affectation Sage sont enregistrées ensemble.
   En cas de refus, aucune de ces deux opérations ne persiste et vos champs restent
   disponibles pour corriger ou réessayer.

Après succès, la fiche revient en haut, affiche **Rapprochement validé** et replie
l'espace de travail. Les montants, contrôles et historique sont actualisés ;
les anomalies des données sources Atlas restent visibles. Le tag reflète le lien
réellement enregistré et reste présent lors d'une nouvelle consultation tant que
ce rapprochement est courant.

Le mode **Corriger la ligne** conserve la possibilité d'enregistrer une correction
indépendante. Le bouton indique explicitement cet enregistrement : cette opération
ne confirme aucun rapprochement et peut rendre une ancienne association à réexaminer.
En cas d'erreur de saisie dans ce mode, la recherche et le brouillon de rapprochement
restent disponibles dans l'autre mode.

Les mises à jour intermédiaires se font sans rechargement complet avec JavaScript.
Une panne de réseau affiche une erreur et conserve le contexte. Évitez de changer
de page avec un brouillon non confirmé ; il n'est pas enregistré automatiquement.

Un administrateur charge les fichiers depuis **Imports** et consulte immédiatement le bilan détaillé.

La barre latérale se réduit avec le bouton placé près du logo ; ce choix est conservé dans le navigateur. Sur mobile, le bouton de menu ouvre le volet, qui se ferme en touchant le fond ou avec Échap.

Sur le tableau de bord, **Votre périmètre** sélectionne un département de rattachement.
**Tous les départements** est le choix initial ; **Sans département de rattachement**
apparaît si nécessaire. Tous les indicateurs, l'avancement et les liens vers les
rapprochements suivent ce choix. Seuls les projets de votre portefeuille sont inclus.
Les sélecteurs de projets des autres écrans restent disponibles.
Dans Envoyé SAGE, le sélecteur **Lignes** règle la taille de page. L'export
**Corrections validées** conserve le périmètre autorisé de la campagne ; il ne
constitue pas une nouvelle synthèse financière des filtres affichés.

### Session et onglets

Votre session expire après **30 minutes sans activité reconnue** par défaut.
La navigation, les clics, le clavier et la saisie dans un onglet actif renouvellent
le délai. La consultation passive, un onglet simplement ouvert ou le suivi
automatique d'un import ne le prolongent pas. Une activité dans un onglet bénéficie
aux autres onglets de la même session.

Deux minutes avant l'expiration, une fenêtre affiche le temps restant.
**Prolonger ma session** renouvelle le délai dans tous les onglets, sans recharger
la page ni effacer les saisies. **Se déconnecter** ferme la session commune.
Sans réponse, les onglets retournent à la connexion lorsque le serveur confirme
l'expiration. Un onglet suspendu ou un ordinateur en veille vérifie la session
à son retour ; une session expirée nécessite une nouvelle authentification.

Si une page de connexion a été ouverte avant une connexion dans un autre onglet,
l'application vérifie la session avant d'envoyer le formulaire. Un ancien formulaire
refusé pour CSRF présente également une nouvelle page de connexion utilisable ;
le mot de passe n'est jamais renvoyé automatiquement.

### Recherche par projet et filtres de colonnes

Les listes organisationnelles suivent maintenant l'ordre **Département → Pôle → Projet**
dans Envoyé SAGE, Comptabilisés incomplets, Contrôles financiers et Cadrage comptable.
Choisir un département actualise immédiatement les pôles et projets proposés ;
choisir un pôle restreint les projets. Plusieurs départements ou pôles sont possibles.
Les listes suivent les associations réelles : un pôle peut couvrir plusieurs départements.

Les sélections encore compatibles sont conservées. Les choix devenus incompatibles
sont retirés avec un message discret. **Toutes** dans un parent restaure ses options
en tenant compte des autres sélections. Vous pouvez toujours choisir directement un
projet sans sélectionner de département ou pôle. **Le tableau reste inchangé tant que
vous ne cliquez pas sur Appliquer.** Seuls les projets de votre portefeuille sont proposés.

Dans **Envoyé SAGE**, la recherche accepte désormais un code projet entier ou
partiel, en plus des libellés, identifiants Atlas, BAP et tiers. La consultation
d'une campagne accepte aussi le code projet dans les deux onglets. La recherche
se combine avec les filtres existants et reste limitée à votre portefeuille.
Un filtre Décision ou Projet déjà sélectionné continue donc de restreindre les résultats.

Cliquez sur **▽** dans un en-tête pour choisir une condition puis **Appliquer** :

- Dans **Envoyé SAGE** : Montant Atlas, Charges SAGE dans Atlas et Date de création du BAP.
- Dans **Envoyé SAGE** : également Dernière modification du BAP, cumulable avec la date de création.
- Dans **Contrôles financiers** : Écart consolidé, calculé sur l'ensemble du contrôle.
- Dans **Contrôle des montants → Comptabilisés incomplets → Examiner** : Référence Atlas,
  correspondant à la référence courante affichée, correction éventuelle comprise.
- Dans la fiche d'un contrôle financier : Charges Sage dans Atlas et Montant des charges Sage.

Les montants acceptent `>`, `≥`, `<`, `≤`, une égalité, un intervalle inclusif et
un seuil en valeur absolue. Par exemple, un seuil absolu de `100` conserve les
montants strictement inférieurs à `-100` ou strictement supérieurs à `100`.
Vous pouvez saisir les décimales avec une virgule ou un point.

Pour la date de création du BAP, utilisez le calendrier : une date précise,
avant, après ou entre deux dates. « Avant » et « Après » excluent le jour saisi ;
les deux jours de l'intervalle sont inclus. La date utilisée est celle de
l'historique métier Atlas de la campagne, selon son jour source, sans conversion
de fuseau. Les BAP sans date ne correspondent à aucun critère de date.

Un bouton bleu et un récapitulatif signalent les filtres actifs. La croix efface
un seul critère ; **Effacer les filtres de colonnes** les retire ensemble en
conservant les autres critères. Les filtres se cumulent et suivent la pagination
et les liens de retour. Appliquer ou effacer un critère ramène à la première page.
Une saisie invalide affiche une erreur et aucun résultat jusqu'à sa correction.
Les montants absents sont exclus d'un filtre numérique, même d'une égalité à zéro.

Ces filtres concernent uniquement l'affichage des lignes. Les agrégats de cadrage,
totaux et écarts de groupe conservent leur périmètre métier. Le nouveau filtre
sur l'écart consolidé sélectionne des contrôles déjà calculés, sans toucher leurs
écritures constitutives. Un tiret signifie un écart absent ou non calculable ;
il ne correspond pas à zéro. Les exports de corrections restent
des exports de décisions validées et ne reprennent pas ces critères de colonnes.

Dans **Contrôles financiers**, les raccourcis **Tous**, **Pièces dans Atlas uniquement**,
**Pièces dans SAGE uniquement** et **Pièces communes** appliquent immédiatement
le filtre Origine, en conservant les autres critères du formulaire et en revenant
à la première page. Le raccourci actif est mis en évidence. Le menu Origine et
les raccourcis sont synchronisés ; une sélection multiple ne correspondant à aucun
raccourci ne laisse aucun raccourci actif. **Tous** ne réinitialise que l'origine.
