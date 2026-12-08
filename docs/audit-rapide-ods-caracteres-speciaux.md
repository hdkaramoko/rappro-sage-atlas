# Audit rapide ODS — 8 décembre 2026

**Gain potentiel identifié : 3 lignes Atlas sur 3 pièces ODS distinctes, sans ambiguïté ni conflit détecté.** Les trois cas comportent un caractère de remplacement `U+FFFD` côté Atlas. Le fuzzy ne trouve aucun gain supplémentaire dans ce périmètre.

## Périmètre et méthode

Base locale, campagne publiée n° 1 : **Rapprochement 2026 — 2026-11-15**, générée le 15 novembre 2026. La base contient 366 451 lignes Atlas et 511 927 écritures Sage, cohérentes avec les volumes de l'en-tête d'import.

Les numéros de pièce commençant par ODS représentent **44 107 lignes Atlas** et **75 718 écritures Sage**. Parmi les lignes Atlas, 44 084 appartiennent à des contrôles comptabilisés équilibrés ou à des liens manuels actifs. Restent **23 lignes sur 14 pièces, réparties en 13 groupes de contrôle non équilibrés**. « Non équilibré » ne signifie pas absence totale de correspondance : 20 de ces lignes appartiennent à des groupes ayant déjà des écritures Sage, avec un écart de montant.

L'audit utilise les contrôles effectifs importés et les groupes collectifs complets. Présélection par projet, exercice, tiers et somme signée avec la tolérance existante de 0,01 €. Les références de pièces citées dans les libellés doivent être identiques lorsqu'elles sont présentes des deux côtés. Les groupes Sage déjà consommés, réservés, partiellement disponibles ou incomplets sont exclus par prudence. Seulement trois paires passent les critères structurés ; aucune comparaison exhaustive entre les sources.

## Comparaison

Les nombres ci-dessous sont des gains potentiels par rapport à la situation actuelle, pas des gains à additionner entre scénarios.

| Simulation | Lignes supplémentaires | Pièces distinctes | Groupes ambigus / en conflit | Groupes sans candidat |
| --- | ---: | ---: | ---: | ---: |
| Normalisation déjà utilisée | 0 | 0 | 0 | 13 |
| Réparation réversible d'encodage | 0 | 0 | 0 | 13 |
| `�` traité comme un caractère inconnu, reste du texte identique | **3** | **3** | **0** | **10** |
| Similarité textuelle ≥ 98 % | 0 | 0 | 0 | 13 |
| Similarité textuelle ≥ 95 % | 3 | 3 | 0 | 10 |
| Similarité textuelle ≥ 90 % | 3 | 3 | 0 | 10 |
| Même pièce et critères structurés, sans égalité du libellé | 3 | 3 | 0 | 10 |

**Gain cumulé sans doublons : 3 lignes**, toutes déjà retrouvables par leur pièce et les critères structurés. Apport propre du fuzzy au-delà du traitement ciblé : **0**. Les dix autres groupes représentent les vingt lignes avec écarts de montant ; cet audit ne propose pas de les résoudre en assouplissant le texte.

## Les trois correspondances

| Ligne Atlas | Projet | Pièce des deux côtés | Montant signé | Différence de libellé | Similarité normalisée |
| --- | --- | --- | ---: | --- | ---: |
| 1751247 | 20SSE0C106 | ODS012605001318 | −2 115,12 € | `ODASA ODS012605001286 extourn�` / `ODASA ODS012605001286 extourné` | 96,67 % |
| 1751246 | 24GOV0C054 | ODS012605001317 | −2 115,12 € | `ODASA ODS012605001070 extourn�` / `ODASA ODS012605001070 extourné` | 96,67 % |
| 1782373 | 20DDU0C063 | ODS012607000016 | −643,57 € | `REAFF PREV 22-28/09/23�80%` / `REAFF PREV 22-28/09/23 80%` | 96,15 % |

Les trois paires ont été examinées : même projet, tiers, exercice, pièce et montant ; références citées identiques pour les deux extournes. En simulant uniquement le remplacement du libellé Atlas par celui du candidat Sage, **le contrat de contrôle existant retourne `EQUILIBRE` et `auto_validated=true` pour les trois cas**. Aucune validation n'a été exécutée. Aucun faux positif n'est apparu parmi ces trois candidats ; cet échantillon ne démontre pas la sûreté générale d'un seuil fuzzy.

## Normalisation existante et diagnostic

`reconciliation_contract.label()` harmonise déjà Unicode, casse, accents et espaces. `atlas_control_label()` utilise le champ `sage_label` pour un Atlas comptabilisé au nouveau format. `control_identity()` construit alors une clé ODS par **projet / exercice / tiers / libellé normalisé**, indépendamment du numéro de pièce. La normalisation des transformations (`reconciliation/transformations/common.py`, `normalize_text`) nettoie aussi les espaces, sans réparer les caractères perdus.

Pour `1751247`, la base stocke effectivement `U+FFFD`, tandis que Sage conserve `é`. Après normalisation, `extourn�` et `extourne` restent différents. Le contrôle Atlas indique donc « Aucune écriture SAGE résolue », malgré le numéro `ODS012605001318` identique. La référence `ODS012605001286` est une référence citée dans le texte, conservée à l'identique, pas la pièce à rapprocher.

Le moteur dispose par ailleurs d'une preuve Atlas structurée (`confirmed_atlas_mask` dans `reconciliation/matching/exact.py`), mais cette preuve n'équilibre pas à elle seule le contrôle comptabilisé ODS : son contrat conserve la clé par libellé. La simulation par pièce montre que ces trois cas peuvent être proposés sans comparaison floue générale ; elle ne prétend pas qu'ils sont déjà validés par le contrôle existant.

## Recommandation et limites

Privilégier un traitement ciblé des libellés dégradés, corroboré par la pièce, le tiers, le montant signé et l'unicité. Un seuil fuzzy de 95 % apporte ici le même résultat et aucune ligne de plus. Le caractère d'origine d'un `U+FFFD` reste inconnu : le candidat fournit une hypothèse corroborée, pas une réparation certaine du texte source.

Cet audit rapide est réalisé sur les données importées, sans remonter le fichier Excel original cellule par cellule ni déterminer à quelle étape le caractère s'est dégradé. Les fichiers sources existent localement ; cette recherche d'origine reste à faire si nécessaire. Les corrections métier actives ou groupes partiellement disponibles ne sont pas rejoués pour rechercher des gains supplémentaires. Le résultat est une estimation prudente du gain lié aux libellés, sur les contrôles ODS actuels, pas un audit complet des propositions Envoyé SAGE ni des ODG.

## Reproduction

Depuis la racine du dépôt :

```powershell
app-suivi-reconciliation/.venv/Scripts/python.exe app-suivi-reconciliation/tools/audit_ods_labels.py --output .work_app/audit-ods-labels.json
```

Le script ouvre SQLite avec `mode=ro` et `query_only=ON`. Seul le fichier JSON de résultats est écrit ; les données et les règles de rapprochement restent inchangées.
