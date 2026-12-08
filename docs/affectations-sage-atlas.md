# Affectations Atlas des pièces Sage

## Diagnostic des quatre écritures de 522 €

Vérification en lecture seule de la campagne locale n° 1, projet `15DEC0C115`, exercice 2026. Les quatre écritures et leurs contrôles effectifs sont disponibles ; les tests synthétiques complètent cette vérification.

La formule existante est signée : **disponible = total Sage − total Atlas comptabilisé − total Envoyé SAGE confirmé**. Elle s'applique au contrôle, pas nécessairement à l'écriture affichée.

| Pièce | Périmètre du contrôle | Total Sage | Atlas comptabilisé déduit | Envoyé confirmé déduit | Disponible | Ligne Atlas |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| ODG0126050186 | Groupe ODS/ODG, tiers absent et libellé normalisé BALEA | +522 € | +522 € | 0 € | 0 € | 1708862 |
| ODG0126050187 | Groupe ODS/ODG, tiers absent et libellé normalisé LIEBER | +522 € | +522 € | 0 € | 0 € | 1708864 |
| INV012604000169 | Pièce, projet et exercice | −522 € | −522 € | 0 € | 0 € | 1700676 |
| INV012604000177 | Pièce, projet et exercice | −522 € | −522 € | 0 € | 0 € | 1700677 |

Chaque contrôle possède une seule référence Sage et une seule identité Atlas. Son état comptabilisé est `EQUILIBRE`, avec `auto_validated=true`. Aucun résultat courant ne remplace le résultat initial. Aucune réservation manuelle ni contribution individuelle ou collective n'existe pour ces quatre contrôles ; les allocations Envoyé confirmées sont vides. Les consommations sont les lignes Atlas déjà comptabilisées, automatiquement équilibrées par le contrôle.

Pour les INV, le calcul est `−522 − (−522) − 0 = 0`. Pour les ODG, il est `522 − 522 − 0 = 0`. Les quatre clés de contrôle sont distinctes : aucune compensation entre les INV et les ODG n'intervient dans ce disponible. Les documents d'origine des ODG renvoient bien aux INV correspondantes, mais cela ne constitue pas une affectation compensatoire dans les contrôles effectifs.

L'ancien affichage cherchait exclusivement les réservations manuelles et les contributions de revue. Il omettait les consommations Atlas comptabilisées du contrôle, d'où « Aucune affectation validée » malgré le disponible nul.

## Affichage obtenu

Sous le numéro de pièce, un dépliant natif fermé affiche le nombre de lignes Atlas consultables, puis leurs liens et les montants dont l'imputation est connue. Les quatre pièces ci-dessus affichent chacune « 1 ligne Atlas affectée », avec le numéro et le montant signé de leur ligne Atlas. Les liens ouvrent le détail existant, où les droits et le parcours de révision continuent de s'appliquer.

Une association au contrôle couvrant plusieurs références Sage est explicitement collective : aucune ventilation par écriture n'est inventée. Une allocation manuelle conserve son montant exact ; une contribution de revue ne donne un montant par écriture que si elle porte sur une seule référence. Les confirmations périmées, brouillons, refus et liens annulés restent exclus par les vérifications existantes. Une ancienne association manuelle n'est pas réintroduite comme affectation automatique depuis un contrôle mémorisé.

Le portefeuille filtre les numéros, liens et compteurs avant affichage. Un zéro sans détail consultable donne un message neutre ; « Capacité nette à 0 € » est réservé au cas établi sans consommation. Les lignes disponibles n'affichent plus de message vide répétitif. Le chargement se fait en lot sur les contrôles et les identités des résultats affichés, avec recherche par clé métier indexée.

## Vérification et règle métier

Les tests couvrent les quatre montants signés indépendants, une consommation partielle laissant 200 € sur 522 €, une association collective équilibrée avec plusieurs écritures, un zéro sans affectation, un portefeuille restreint, les décisions périmées et annulées, et un nombre de requêtes constant lorsque le nombre de résultats augmente. Les suites de navigation, de rapprochement collectif et du parcours incomplet sont également exécutées.

La lecture des quatre pièces réelles restitue les quatre liens attendus en quatre requêtes groupées avec un administrateur global. Une prévisualisation locale est vérifiée dans Edge invisible : dépliants fermés, ouverture par Entrée, lien accessible par Tab, sélection conservée et résumé compact aux largeurs 390, 1024 et 1440 pixels. La vérification visuelle est effectuée sur cette prévisualisation, sans modifier la campagne.

Aucune modification de calcul ni migration. Le titre existant « Disponible sur la pièce » reste une simplification : les ODS/ODG partagent parfois un contrôle collectif. Le libellé collectif explicite ce niveau ; une disponibilité réellement calculée par écriture demanderait une décision métier distincte. Un écart global peut aussi subsister alors que des lignes Atlas comptabilisées consomment déjà une partie du contrôle : le dépliant montre ces consommations effectives sans déclarer le contrôle entier équilibré.
