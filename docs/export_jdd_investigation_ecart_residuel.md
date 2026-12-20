# Statut exporté et écart résiduel — investigation du 20 décembre 2026

## Conclusion

**Le précédent correctif ajoute une égalité stricte qui peut contredire une
validation métier acquise.** Dans `reconciliation/corrected_jdd.py:314–320`,
une ligne source « Envoyé SAGE » devient « Comptabilisé » uniquement si :

```python
bool(parts) and sum((part["amount"] for part in parts), ZERO) == retained_amount(observation)
```

Cette condition est appliquée après vérification de la validation et des
affectations effectives. Elle ne consulte ni la tolérance ayant permis la
validation, ni son origine automatique/manuelle. Elle réimpose donc une
équivalence monétaire que la décision métier n'exige pas nécessairement.

Le choix était destiné à exclure les validations partielles. Il confond
cependant une couverture réellement partielle et un écart accepté par la
validation. C'est une limite du correctif précédent, pas un défaut démontré
des règles de validation.

## Cas signalés et arrondis

Projet `23REX0C068`, Atlas `1586799` et `1586792` : les montants, la validation
AUTO et sa date du 16/12/2026 sont fournis dans le signalement. Les enregistrements
correspondants n'ont pas été consultés en base ni exportés pendant cet audit.

Le mécanisme vérifié dans le code explique le résultat signalé si le montant
retenu est celui d'Atlas et les affectations validées totalisent 332,66 € :

| Étape | Valeur / comportement |
| --- | --- |
| Montant Atlas source exact | 332,6705 € |
| Inventaire canonique | `normalize_inventory()` dans `campaigns.py:155–163` arrondit les charges au centime : 332,67 €. |
| Montant retenu ordinaire | `business.py:24–60` utilise le montant projet pour une ligne Envoyé SAGE sans références comptables source complètes, sauf correction active. |
| Affectation validée SAGE | 332,66 € dans le scénario signalé. |
| Test du statut | 332,66 == 332,67 est faux ; statut « Envoyé SAGE ». |
| Écart exact | 0,0105 € ; affiché au centime, 0,01 €. |

La comparaison ne part pas directement du montant exact `jdd_source` ni de
l'écart affiché. `money()` conserve le Decimal reçu sans arrondir ; c'est la
normalisation en amont qui arrondit ici l'inventaire. Le test du statut
n'effectue ensuite aucun arrondi supplémentaire. Avec 332,6705 € conservés
comme montant retenu, l'égalité échouerait également.

**Il n'existe pas de condition explicite « écart résiduel nul » dans ce test.**
L'égalité stricte impose néanmoins un résiduel nul entre affectations et montant
retenu. `accounting_state()` arrondit séparément l'écart de restitution ; son
résultat ne pilote pas cette transformation du statut.

Une source possédant déjà pièce/date/montant SAGE peut faire sélectionner le
montant SAGE par `source_amount()`. Une correction active peut aussi changer
le montant retenu. Il faut donc vérifier ces champs et les affectations dans
la campagne concernée avant d'affirmer la cause individuelle des deux lignes.
Le défaut de la condition dans le code, lui, est établi.

## Conditions actuelles, avant le test supplémentaire

`DecisionBatch.effects()` (`corrected_jdd.py:578–669`) distingue deux parcours :

- **Décision de revue :** même campagne, état courant VALIDATED, signature
  actuelle, photographie `CampaignReview.decision` également validée et
  courante, version de correction compatible. Les contributions doivent être
  actives et confirmées dans le cadrage ; les références Sage doivent être
  identifiables, éligibles et du bon projet/campagne. Le total des parts doit
  égaler le montant **de la décision** ; sinon l'export est bloqué.
- **Lien manuel d'inventaire :** lien actif et compatible avec la correction,
  parts totalisant exactement son montant ; pour Envoyé SAGE, confirmation
  effective correspondante dans le cadrage. Le lien peut exister sans proposition.

Une exclusion DUPLICATE ne fournit pas d'effet de rapprochement. Une décision
absente, brouillon, révoquée ou périmée ne fournit pas la preuve nécessaire.
Le statut source seul, y compris une confirmation Atlas, ne suffit pas.

Les égalités parts/décision et parts/lien vérifient la fidélité de la restitution
aux affectations acquises. Elles sont distinctes de l'égalité supplémentaire
**parts/montant Atlas retenu**, responsable du défaut étudié.

## Automatique, manuel et intercampagnes

| Parcours | Constat vérifié |
| --- | --- |
| Automatique | `auto_validation.py:203–235` vérifie la tolérance de la règle, conserve le statut avec KEEP et affecte le total SAGE comme montant de décision. Un montant Atlas différent peut donc être légitimement validé puis échouer au test strict de l'export. |
| Tolérances / précision | `matching_policy.rule_tolerance()` prévoit 0,01 € par défaut, et 0,05 € pour BAP/Individuel lorsque déclaré. `matching_evidence.source_project_amount()` peut employer la preuve Atlas exacte pour ces règles résiduelles. Le type de match et la politique des deux lignes n'ont pas été vérifiés : 0,0105 € ne doit pas être présenté comme automatiquement admissible sous une tolérance exacte de 0,01 €. |
| Manuel | Les décisions, validations collectives et liens d'inventaire suivent leurs contrôles existants. `group_review.py:282–287` admet la tolérance de règle ; `business.py:534–535` contrôle celle du lien. L'export ne distingue pas MANUAL et AUTO dans son test final. Un lien dont les parts diffèrent de son propre montant est déjà bloqué avant ce test. |
| Intercampagnes | `intercampaign.py` contrôle fraîcheur, compatibilité, références, réservations et distribution historique, puis restaure état, valeurs, origine et date. Certaines AUTO sont réévaluées par le parcours d'import. L'export applique ensuite le même test strict à la décision courante, sans exception pour une validation reprise. Une validation reprise effectivement active peut donc rencontrer la même anomalie. |

La date et l'origine de validation ne permettent pas, à elles seules, de prouver
qu'une décision est encore courante. Une reprise refusée ou laissée à réexaminer
doit continuer à conserver le statut source.

## Correction recommandée — non appliquée

Remplacer le critère d'égalité parts/montant retenu par une preuve que le
rapprochement **de cette ligne** est intégralement validé, actuel et effectif,
en s'appuyant sur les contrôles métier existants. Un écart déjà accepté ne
doit pas être arbitré une seconde fois dans l'export.

Ne pas remplacer simplement `==` par une nouvelle tolérance, ni utiliser
l'écart affiché arrondi : cela rejouerait la validation et pourrait transformer
une couverture partielle en comptabilisation intégrale. Ne pas se limiter non
plus à `line.state == VALIDATED` ou à la validation globale du groupe.

`effects()` fournit aujourd'hui des parts et une décision, mais pas un verdict
explicite « validation intégrale » distinct d'une couverture partielle. Le test
existant `test_partial_validation_preserves_source_status_and_other_exported_values`
illustre une décision VALIDATED de 60 pour une ligne de 100. Il faut conserver
ce cas et identifier une preuve métier existante de complétude, ou expliciter
son contrat avant d'enlever le test strict. Les indicateurs de réservation tels
que `partial_validated` concernent également le partage d'une écriture Sage :
ils ne signifient pas directement qu'une dépense Atlas est partiellement validée.

La correction devra garder les contrôles de fraîcheur, révocation, correction,
références, distribution et effectivité des affectations ; seuls les critères
de restitution du statut sont concernés. Aucun changement de montant, de
tolérance ou de règle de validation n'est recommandé.

Recette ultérieure minimale : écart accepté en AUTO et MANUAL, validation reprise
courante, vraie couverture partielle 60/100, annulation et simple confirmation
Atlas ; vérifier que seul le statut change dans les cas admissibles.

## Vérifications et limites

Lecture ciblée du code et des tests existants ; calcul Decimal isolé confirmant
332,6705 → 332,67, résiduel exact 0,0105 et égalité stricte fausse. Aucun code,
test, montant, source, paramètre ou infrastructure modifié ; seul ce rapport
est ajouté. Aucun export ni benchmark lancé. L'état de la base réelle des deux
lignes et les paramètres de leur validation restent à confirmer par une lecture
ciblée de la campagne concernée.
