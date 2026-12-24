# Refonte UX du réexamen intercampagnes

Recette du 23 décembre 2026. Implémentation locale, sans déploiement ni modification de production.

## Résultat

Un parcours de réexamen unique réunit l’explication métier, la comparaison des campagnes et trois actions : reprendre la validation précédente, modifier le rapprochement, terminer sans rapprochement. Les champs suivent l’action choisie. La recherche Sage et la correction sont intégrées à la modification.

**16 tests PostgreSQL ciblés réussis en 24,14 secondes**, complétés par une recette Edge des interactions et du rendu à 1 440 et 390 px. Aucune migration nécessaire.

## Analyse préalable

Le parcours concernait principalement :

- `reconciliation/business_views.py` : détail Atlas, recherche Sage, soumissions et contexte d’affichage.
- `reconciliation/reexamination_resolution.py` : formulaire et résolution atomique, avec contrôles, versions, idempotence et audit.
- `reconciliation/reexamination.py` : événements non résolus, périmètre et interdiction des actions ordinaires avant résolution.
- `reconciliation/intercampaign.py`, `business_carry.py`, `carry_compatibility.py` : motifs et photographies enregistrées lors de la reprise.
- `templates/components/reexamination.html`, `templates/reconciliation/inventory_detail*.html` : comparaison, formulaire et coexistence avec la recherche ordinaire.
- Les services existants `business.selection_summary()`, `multiple_review.diagnose_plan()` et les contrôles d’affectation partielle.

Constats :

1. Les motifs techniques de l’import étaient affichés directement.
2. Le tableau utilisait `retained` dans la colonne courante « Correction Atlas », même sans objet de correction.
3. Le formulaire complet présentait simultanément correction, affectation, remplacement et sélection Sage. Un second parcours « Recherche et correction » restait visible.
4. Le choix de reprise était filtré selon le statut et l’historique, sans vérifier au préalable les références Sage et leur disponibilité actuelle.
5. La date affichée était celle de mise à jour, via un filtre de date source sans conversion du fuseau. La nouvelle présentation privilégie la date de validation et utilise le fuseau actif de Django.

Les correctifs P0 et P1 ont été relus. Les gardes de révision P0, les règles d’unicité P1, le moteur AUTO, les statuts, le cadrage et les exports ne sont pas modifiés.

## Cas réel des −124,75 €

Vérification sur **`simulation_work`, PostgreSQL local, port 55453**, dans une transaction explicitement `READ ONLY`.

| Information | Résultat |
|---|---|
| Projet / exercice / ligne Atlas | `23GOV0C080 / 2026 / 1659643` |
| Inventaire précédent / actuel | `278467 / 727837` |
| Montant source précédent / actuel | −124,75 € / −124,75 € |
| Correction précédente dans l’événement | Aucune |
| Objet de correction actuel | Aucun |
| Montant retenu actuel | −124,75 € |
| Montant Sage de la décision précédente | −124,75 € |
| Motif enregistré | `Capacité Sage insuffisante ou contrôle courant ambigu.` |

**Il s’agit d’une erreur de présentation.** Aucun montant corrigé n’a été créé ni matérialisé dans un objet de correction : l’ancien template affichait simplement le montant retenu sous le mauvais intitulé.

Le nouveau contexte, vérifié sur cette même ligne, donne **« Aucune » dans les deux cellules de correction** et affiche −124,75 € sur une ligne distincte « Montant Atlas retenu ». Aucune donnée historique n’a été réparée ou modifiée.

Le motif d’import reste conservé. Son libellé combiné ne permet pas de déduire une cause plus précise. La prévisualisation actuelle autorise la proposition de reprise pour l’utilisateur administrateur de la copie ; cela ne constitue pas une confirmation. La disponibilité est revérifiée au moment de la décision et peut différer des contrôles groupés exécutés lors de l’import.

Diagnostic reproductible : `tools/inspect_ux_reexamen.py`. Résultat local : `.work_app/recette-ux-reexamen/diagnostic.json`.

## Comportement livré

- Une explication métier et une indication sur les données Atlas remplacent la liste technique des motifs.
- Seules les différences de statut, montants sources, correction et rapprochement sont surlignées, avec une indication textuelle distinguant source et décision.
- Les corrections égales à la source sont présentées comme montant retenu, sans variation financière artificielle. Les exclusions pour doublon restent identifiées comme correction dans le contexte.
- Auteur, date de validation et accès à la décision précédente restent soumis au périmètre historique autorisé.
- La reprise présente Atlas retenu, écritures Sage, montant à rapprocher et écart. Son indisponibilité désactive la carte et oriente vers les autres actions. Une soumission forgée de cette carte est refusée par le formulaire ; les contrôles transactionnels du service restent exécutés.
- La modification propose le choix du montant Atlas, une correction si demandée et une recherche Sage si une nouvelle sélection est souhaitée. Un récapitulatif affiche les montants et l’écart.
- Les montants partiels sont transmis aux services existants, sans arrondi de la saisie exacte. L’argument optionnel est inclus dans la demande historisée et son contrôle d’idempotence. Les anciens appels sans montants explicites gardent leur fonctionnement.
- Une correction seule reste possible en choisissant de ne pas confirmer d’affectation Sage.
- Terminer sans rapprochement lève l’alerte, conserve le montant actuellement retenu, laisse la ligne non rapprochée et historise la décision. La justification reste obligatoire pour les trois actions, conformément au service existant.
- Le consentement au remplacement d’une décision actuelle est demandé uniquement lorsque cette décision ou une association actuelle existe.
- Les champs, commentaires, sélections et montants partiels sont conservés entre actions et pendant les recherches avec JavaScript, y compris entre pages de résultats. Une erreur de soumission conserve aussi les sélections hors de la page actuelle.
- Le parcours ordinaire reste accessible sur les lignes sans réexamen. Sur un réexamen, les formulaires concurrents de recherche, correction et annulation de lien sont masqués.

## Correspondance des motifs

| Motifs techniques existants | Message métier |
|---|---|
| Écriture Sage absente, modifiée, exclue ou ambiguë | L’écriture précédente est absente, modifiée ou ne peut pas être identifiée avec certitude. |
| Écriture déjà affectée ; plusieurs décisions revendiquent la même écriture | L’écriture précédente est utilisée ou demandée par un autre rapprochement. |
| Capacité Sage insuffisante ou contrôle courant ambigu | Les contrôles de cette campagne ne permettent pas la reprise automatique ; vérifier les écritures et les montants disponibles. Aucune cause plus précise n’est inventée. |
| Affectations historiques absentes ; répartition incompatible ; preuve incompatible ; répartition entre pièces modifiée | La correspondance précédente ne peut pas être reconduite automatiquement ; rechercher une correspondance actuelle. |
| Auteur de correction, validation ou rapprochement inactif ou hors portefeuille | Une nouvelle validation par une personne habilitée sur le projet est nécessaire. |
| Autres motifs, dont changement de politique, décision déjà obsolète ou réexamen précédent non résolu | Le rapprochement précédent doit être vérifié dans cette campagne avant d’être confirmé. |

L’indication « Données Atlas inchangées/modifiées » repose sur la comparaison des champs d’identité et de revue utilisés par la compatibilité existante, avec comparaison décimale des montants. Elle est indépendante du message expliquant la non-reprise. Les motifs techniques restent dans l’audit.

Les erreurs techniques de disponibilité ou de preuve sont également reformulées dans la résolution. Les erreurs de saisie et de fraîcheur conservent leurs indications utiles.

## Fichiers modifiés ou ajoutés

Chemins relatifs à `app-suivi-reconciliation/`, sauf indication contraire.

| Fichier | Modification |
|---|---|
| `reconciliation/reexamination_ui.py` | Messages métier, comparaison, dates et prévisualisation de reprise en lecture seule. |
| `reconciliation/business_views.py` | Intégration du contexte, disponibilité, recherche et conservation des sélections. |
| `reconciliation/reexamination_resolution.py` | Traduction des trois actions dans les choix existants ; champs hors action ignorés ; transmission facultative des montants partiels. |
| `templates/components/reexamination.html` | Parcours en trois blocs et cartes d’action accessibles au clavier. |
| `templates/components/reexamination_candidates.html` | Résultats Sage, disponibilité et montants à rapprocher. |
| `templates/reconciliation/inventory_detail.html` | Chargement des styles et du script. |
| `templates/reconciliation/inventory_detail_content.html` | Masquage des parcours concurrents pendant le réexamen. |
| `static/js/reexamination.js` | Affichage progressif, récapitulatif et recherche conservant les saisies. |
| `static/css/reexamination.css` | Cartes, différences discrètes, focus et adaptation mobile. |
| `reconciliation/test_reexamination_ui.py` | Onze scénarios ciblés du nouveau parcours. |
| `reconciliation/test_intercampaign.py` | Adaptation d’une assertion au nouveau libellé. |
| `tools/recette_ux_reexamen.py` à la racine | Lance onze nouveaux scénarios et cinq contrôles intercampagnes existants. |
| `tools/inspect_ux_reexamen.py` à la racine | Diagnostic réel en lecture seule et vérification du plan de migrations. |
| `tools/check_reexamination_browser.py` à la racine | Recette Edge sur le HTML Django capturé, sans base métier. |

## Recette ciblée

Commandes exécutées depuis la racine :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe tools/recette_ux_reexamen.py
app-suivi-reconciliation/.venv/Scripts/python.exe tools/inspect_ux_reexamen.py
app-suivi-reconciliation/.venv/Scripts/python.exe tools/check_reexamination_browser.py
```

| Vérification | Résultat |
|---|---|
| Sources Atlas inchangées, motif inconnu et message de repli | Réussi |
| Changement réel de montant, correction distincte et parcours unique | Réussi |
| Reprise autorisée, historique conservé | Réussi |
| Reprise indisponible et soumission forcée | Réussi |
| Nouvelle sélection Sage | Réussi |
| Correction seule | Réussi |
| Correction avec affectation partielle | Réussi |
| Résolution sans rapprochement, justification obligatoire | Réussi |
| Ligne sans réexamen | Réussi |
| Filtres de recherche, erreur de soumission et sélection hors page | Réussi |
| Date UTC convertie en heure de Paris | Réussi |
| Rejeu idempotent, retour arrière atomique, anciennes actions bloquées, confidentialité historique et provenance utilisateur | Cinq tests existants réussis |

Total : **16/16**, transactions de test annulées dans **`audit_reexamen_tests`**, sur PostgreSQL local port 55453. Résultat : `.work_app/recette-ux-reexamen/tests.json`.

La recette Edge confirme les trois boutons, l’affichage progressif, les champs masqués non bloquants, la conservation de la saisie et de la sélection après recherche, ainsi que l’absence de débordement horizontal de la page sur ordinateur et mobile. Les tableaux défilent horizontalement dans leur propre conteneur. Le navigateur utilise une page Django de fixture et un serveur local de fichiers ; les soumissions métier sont vérifiées séparément par les tests HTTP PostgreSQL.

Ruff passe sur les nouveaux modules Python et les trois outils. `git diff --check` ne signale pas d’erreur d’espacement.

## Captures

Captures de la fixture de recette, sans données de production :

- [Comparaison des campagnes](recette-ux-reexamen/comparison-1440.png)
- [Reprise de la validation](recette-ux-reexamen/previous-1440.png)
- [Modification et recherche Sage](recette-ux-reexamen/modify-1440.png)
- [Résolution sans rapprochement](recette-ux-reexamen/none-1440.png)
- [Actions sur mobile](recette-ux-reexamen/modify-390.png)

## Migrations et points de vigilance

**Aucune migration à appliquer** : aucun modèle ni migration n’a changé, et le plan de migrations de la copie réelle est vide. Aucun import, correctif SQL ou changement de données historiques n’est nécessaire.

**Aucune modification de production.** Le diagnostic réel est en lecture seule et les écritures de recette sont annulées dans la base synthétique. Aucun déploiement effectué.

La disponibilité présentée est une prévisualisation ; une autre décision peut rendre une écriture indisponible avant confirmation. Le service reste la source de vérité et contrôle de nouveau les droits, versions, références, montants, affectations et réservations sous transaction.

La recherche conserve les saisies pendant la vie du formulaire avec JavaScript. Un rechargement complet volontaire de la page ne constitue pas une sauvegarde de brouillon. Sans JavaScript, le formulaire HTML reste utilisable, avec affichage non progressif.

La recette est ciblée : elle ne remplace pas un audit complet d’accessibilité, une campagne exhaustive ou une recette sur l’environnement déployé. Les cas de révision obsolète sans événement `CARRY_PENDING` conservent le parcours P0 existant.
