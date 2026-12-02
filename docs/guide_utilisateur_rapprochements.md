# Guide utilisateur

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

Un administrateur charge les fichiers depuis **Imports** et consulte immédiatement le bilan détaillé.

La barre latérale se réduit avec le bouton placé près du logo ; ce choix est conservé dans le navigateur. Sur mobile, le bouton de menu ouvre le volet, qui se ferme en touchant le fond ou avec Échap.

Sur le tableau de bord, sélectionner un projet actualise directement les indicateurs.
Dans Envoyé SAGE, le sélecteur **Lignes** règle la taille de page. L'export
**Corrections validées** conserve le périmètre autorisé de la campagne ; il ne
constitue pas une nouvelle synthèse financière des filtres affichés.

### Recherche par projet et filtres de colonnes

Dans **Envoyé SAGE**, la recherche accepte désormais un code projet entier ou
partiel, en plus des libellés, identifiants Atlas, BAP et tiers. La consultation
d'une campagne accepte aussi le code projet dans les deux onglets. La recherche
se combine avec les filtres existants et reste limitée à votre portefeuille.
Un filtre Décision ou Projet déjà sélectionné continue donc de restreindre les résultats.

Cliquez sur **▽** dans un en-tête pour choisir une condition puis **Appliquer** :

- Dans **Envoyé SAGE** : Montant Atlas, Charges SAGE dans Atlas et Date de création du BAP.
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
totaux et écarts de groupe conservent leur périmètre métier ; leurs filtres
numériques seront ajoutés ultérieurement. Les exports de corrections restent
des exports de décisions validées et ne reprennent pas ces critères de colonnes.
